"""External Holehe plugin management and process isolation."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from threading import Event

from openworld.config import DATA_DIR

HOLEHE_VERSION = "1.61"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLUGIN_DIR = DATA_DIR / "plugins" / "holehe"
ENV_DIR = PLUGIN_DIR / "venv"
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def validate_email(value: str) -> str:
    """Accept exactly one conventional email address; never accept a list."""
    email = str(value or "").strip()
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        raise ValueError("Enter one valid email address.")
    local, domain = email.rsplit("@", 1)
    if (len(local) > 64 or len(domain) > 253 or ".." in email
            or local.startswith(".") or local.endswith(".")):
        raise ValueError("Enter one valid email address.")
    return email


def python_path() -> Path:
    if os.name == "nt":
        return ENV_DIR / "Scripts" / "python.exe"
    return ENV_DIR / "bin" / "python"


def status() -> dict:
    """Inspect the isolated environment without importing it into OpenWorld."""
    interpreter = python_path()
    base = {"installed": False, "version": None, "python": str(interpreter), "directory": str(ENV_DIR)}
    if not interpreter.is_file():
        return base
    try:
        done = subprocess.run(
            [str(interpreter), "-c", "import importlib.metadata as m; print(m.version('holehe'))"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        version = done.stdout.strip() if done.returncode == 0 else ""
        if version:
            base.update(installed=True, version=version)
        elif done.stderr:
            base["error"] = done.stderr.strip()[-1200:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        base["error"] = str(exc)
    return base


def _run_process(command: list[str], cancelled: Event, timeout: int, *, quiet: bool = False):
    """Run an external process with bounded runtime and cooperative cancellation."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        command,
        cwd=str(PROJECT_ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL if quiet else subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
    )
    started = time.monotonic()
    while process.poll() is None:
        if cancelled.is_set():
            process.terminate()
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=4)
            process.communicate()
            return None
        if time.monotonic() - started > timeout:
            process.kill()
            stdout, stderr = process.communicate()
            detail = (stderr or stdout or "").strip()[-1200:]
            raise RuntimeError(f"External tool timed out after {timeout} seconds. {detail}")
        time.sleep(0.2)
    stdout, stderr = process.communicate()
    if process.returncode != 0:
        detail = (stderr or stdout or f"Exit code {process.returncode}").strip()[-1800:]
        raise RuntimeError(detail or f"External process failed with exit code {process.returncode}.")
    return stdout or ""


def install(cancelled: Event) -> str:
    """Install a pinned Holehe release in OpenWorld's per-user plugin venv."""
    if sys.version_info < (3, 10):
        raise RuntimeError("Holehe installation requires Python 3.10 or newer.")
    PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
    interpreter = python_path()
    if not interpreter.is_file():
        created = _run_process([sys.executable, "-m", "venv", str(ENV_DIR)], cancelled, 180)
        if created is None or cancelled.is_set():
            return ""
    interpreter = python_path()
    installed = _run_process(
        [str(interpreter), "-m", "pip", "install", "--disable-pip-version-check", "--no-input",
         "--quiet", f"holehe=={HOLEHE_VERSION}"],
        cancelled, 900, quiet=True,
    )
    if installed is None or cancelled.is_set():
        return ""
    checked = status()
    if not checked["installed"]:
        raise RuntimeError(checked.get("error") or "Holehe installation could not be verified.")
    return f"Holehe {checked['version']} installed in its isolated OpenWorld environment."


def run_check(email: str, cancelled: Event) -> str:
    """Run one authorized email check through the isolated plugin interpreter."""
    email = validate_email(email)
    checked = status()
    if not checked["installed"]:
        raise RuntimeError("Holehe is not installed. Open Email Intelligence and install the plugin first.")
    completed = _run_process(
        [str(python_path()), "-m", "openworld.plugins.holehe_runner", email],
        cancelled, 240,
    )
    if completed is None or cancelled.is_set():
        return ""
    try:
        payload = json.loads(completed)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Holehe returned an unreadable result. " + completed[-1200:]) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise RuntimeError("Holehe returned an unexpected result format.")
    return json.dumps(payload, ensure_ascii=False, indent=2)
