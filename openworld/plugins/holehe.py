"""External Holehe plugin management and process isolation."""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Thread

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


def _run_process(command: list[str], cancelled: Event, timeout: int, *, on_output=None):
    """Run a child process while draining merged output and checking cancellation."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        command,
        cwd=str(PROJECT_ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=flags,
        bufsize=1,
    )
    output_queue = queue.Queue()

    def drain():
        try:
            for line in iter(process.stdout.readline, ""):
                output_queue.put(line.rstrip("\r\n"))
        finally:
            output_queue.put(None)

    reader = Thread(target=drain, name="holehe-output", daemon=True)
    reader.start()
    chunks = []
    finished_reading = False
    started = time.monotonic()

    while process.poll() is None or not finished_reading:
        if cancelled.is_set():
            process.terminate()
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=4)
            reader.join(timeout=2)
            return None
        if time.monotonic() - started > timeout:
            process.kill()
            process.wait(timeout=4)
            reader.join(timeout=2)
            while True:
                try:
                    item = output_queue.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    finished_reading = True
                    break
                chunks.append(item)
            detail = "\n".join(chunks)[-1200:]
            raise RuntimeError(f"External tool timed out after {timeout} seconds. {detail}")
        try:
            item = output_queue.get(timeout=0.15)
        except queue.Empty:
            continue
        if item is None:
            finished_reading = True
            continue
        if item:
            chunks.append(item)
            if on_output:
                on_output(item)

    output = "\n".join(chunks)
    if process.returncode != 0:
        detail = output.strip()[-1800:] or f"Exit code {process.returncode}"
        raise RuntimeError(detail or f"External process failed with exit code {process.returncode}.")
    return output


def install(cancelled: Event, report=None) -> str:
    """Install a pinned Holehe release and stream subprocess output to the job log."""
    def emit(message: str, progress=None):
        if report and message:
            report(str(message)[:1600], progress)

    def relay(line: str):
        cleaned = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", str(line))
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", cleaned).strip()
        if cleaned:
            emit(cleaned)

    if sys.version_info < (3, 10):
        raise RuntimeError("Holehe installation requires Python 3.10 or newer.")
    emit("Preparing the isolated plugin directory...", 3)
    PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
    interpreter = python_path()
    if not interpreter.is_file():
        emit("Creating the dedicated Python virtual environment...", 8)
        created = _run_process(
            [sys.executable, "-m", "venv", str(ENV_DIR)],
            cancelled, 180, on_output=relay,
        )
        if created is None or cancelled.is_set():
            emit("Installation cancelled while creating the virtual environment.")
            return ""
    interpreter = python_path()
    emit(f"Installing Holehe {HOLEHE_VERSION} and its dependencies with pip...", 15)
    installed = _run_process(
        [str(interpreter), "-m", "pip", "install", "--disable-pip-version-check",
         "--no-input", "--no-color", "--progress-bar", "raw", f"holehe=={HOLEHE_VERSION}"],
        cancelled, 900, on_output=relay,
    )
    if installed is None or cancelled.is_set():
        emit("Installation cancelled.")
        return ""
    emit("Verifying the isolated installation...", 95)
    checked = status()
    if not checked["installed"]:
        raise RuntimeError(checked.get("error") or "Holehe installation could not be verified.")
    message = f"Holehe {checked['version']} installed in its isolated OpenWorld environment."
    emit(message, 100)
    return message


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
