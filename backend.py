"""Thin pywebview API facade. Long-running work is submitted to JobManager."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import urllib.request
from importlib import metadata
from pathlib import Path

from openworld.config import APP_ROOT, DATABASE_PATH, DATA_DIR, REPOSITORY, USER_AGENT
from openworld.db import Database
from openworld.jobs import JobManager
from openworld.services.networks import collect_wifi_workstation
from openworld.services.osint import clean_domain, clean_ip, _get_text, _rdap_domain


COMMANDS = {
    "ping": ["ping", "-n", "4"],
    "nslookup": ["nslookup"],
    "tracert": ["tracert", "-d"],
}


def clean_host(value: str) -> str:
    value = str(value or "").strip()
    try:
        return clean_ip(value)
    except ValueError:
        return clean_domain(value)


class Api:
    def __init__(self):
        self._db = Database(DATABASE_PATH)
        self._jobs = JobManager(self._db)

    # ---------- Application / dashboard ----------
    def app_info(self) -> dict:
        return {
            "name": "OpenWorld",
            "version": "0.2.0",
            "architecture": "pywebview + Python services + persistent SQLite + background worker pools",
            "data_directory": str(DATA_DIR),
            "database_path": str(DATABASE_PATH),
        }

    def dashboard(self) -> dict:
        return {
            "stats": self._db.dashboard_stats(),
            "recent_jobs": self._db.list_jobs(8),
            "recent_investigations": self._db.list_investigations()[:6],
        }

    # ---------- Investigations / evidence ----------
    def create_investigation(self, title: str, summary: str = "") -> dict:
        title = str(title or "").strip()[:160]
        summary = str(summary or "").strip()[:4000]
        if not title:
            raise ValueError("Enter an investigation title")
        return self._db.create_investigation(title, summary)

    def list_investigations(self) -> list[dict]:
        return self._db.list_investigations()

    def get_investigation(self, investigation_id: str) -> dict | None:
        return self._db.get_investigation(str(investigation_id))

    def delete_investigation(self, investigation_id: str) -> bool:
        return self._db.delete_investigation(str(investigation_id))

    def export_investigation(self, investigation_id: str) -> dict | None:
        return self._db.export_investigation(str(investigation_id))

    # ---------- Background jobs ----------
    def start_domain_investigation(self, target: str, investigation_id: str | None = None) -> dict:
        # Validation happens before enqueueing to give immediate feedback.
        target = clean_domain(target)
        return self._jobs.submit("domain.investigate", {"target": target}, investigation_id or None)

    def start_ip_investigation(self, target: str, investigation_id: str | None = None) -> dict:
        target = clean_ip(target)
        return self._jobs.submit("ip.investigate", {"target": target}, investigation_id or None)

    def start_page_links(self, target: str, investigation_id: str | None = None) -> dict:
        target = clean_domain(target)
        return self._jobs.submit("page.links", {"target": target}, investigation_id or None)

    def start_wifi_scan(self) -> dict:
        return self._jobs.submit("wifi.scan", {})

    def start_network_inventory(self) -> dict:
        return self._jobs.submit("network.inventory", {})

    def start_correlation(self, items: list[str]) -> dict:
        if not isinstance(items, list) or len(items) > 100000:
            raise ValueError("Provide a list of up to 100,000 values")
        safe_items = [str(value)[:1000] for value in items]
        return self._jobs.submit("data.correlate", {"items": safe_items})

    def get_job(self, job_id: str) -> dict | None:
        return self._jobs.get(str(job_id))

    def list_jobs(self, limit: int = 100) -> list[dict]:
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            limit = 100
        return self._jobs.list(limit)

    def cancel_job(self, job_id: str) -> bool:
        return self._jobs.cancel(str(job_id))

    # ---------- Legacy direct lookups (kept for compatibility) ----------
    def dns(self, target: str) -> str:
        host = clean_host(target)
        found = socket.getaddrinfo(host, None)
        return "\n".join(sorted({item[4][0] for item in found}))

    def whois(self, target: str) -> str:
        domain = clean_domain(target)
        data = _rdap_domain(domain)
        lines = [f"registrar: {data.get('registrar') or 'Not published'}"]
        lines.extend(f"status: {status}" for status in data.get("status", []))
        lines.extend(f"{event.get('action')}: {event.get('date')}" for event in data.get("events", []))
        lines.extend(f"nameserver: {server}" for server in data.get("nameservers", []))
        return "\n".join(lines) or "No details returned"

    def headers(self, target: str) -> str:
        domain = clean_domain(target)
        status, final_url, headers = _get_text(f"https://{domain}/")
        return f"status: {status}\nfinal URL: {final_url}\n" + "\n".join(f"{key}: {value}" for key, value in headers.items())

    def page(self, target: str) -> str:
        """Compatibility method; new UI should use start_page_links for long work."""
        domain = clean_domain(target)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = None
            try:
                try:
                    browser = p.chromium.launch(channel="msedge", headless=True)
                except Exception:
                    browser = p.chromium.launch(headless=True)
                tab = browser.new_page()
                tab.goto(f"https://{domain}/", wait_until="domcontentloaded", timeout=30000)
                links = tab.eval_on_selector_all("a[href]", "a => a.map(x => x.href)")
                return f"title: {tab.title()}\nfinal URL: {tab.url}\n\n" + "\n".join(sorted(set(links))[:100])
            finally:
                if browser:
                    browser.close()

    def command(self, name: str, target: str) -> str:
        if name not in COMMANDS:
            raise ValueError("Unsupported network command")
        host = clean_host(target)
        kwargs = {"capture_output": True, "text": True, "encoding": "oem", "errors": "replace", "timeout": 90, "check": False}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        completed = subprocess.run(COMMANDS[name] + [host], **kwargs)
        output = (completed.stdout or "") + (completed.stderr or "")
        if completed.returncode and not output.strip():
            raise RuntimeError(f"{name} returned exit code {completed.returncode}")
        return output.strip()

    def wifi(self) -> dict:
        """Compatibility endpoint; prefer the background start_wifi_scan endpoint."""
        return collect_wifi_workstation()

    # ---------- Requirements / updates ----------
    def requirements(self) -> list[dict]:
        def library(name: str):
            try:
                return metadata.version(name)
            except metadata.PackageNotFoundError:
                return None

        edge_candidates = []
        for variable in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            root = os.environ.get(variable)
            if root:
                edge_candidates.append(Path(root) / "Microsoft/Edge/Application/msedge.exe")
        edge = next((str(path) for path in edge_candidates if path.exists()), None)
        rows = [
            ("pywebview", "Desktop application", library("pywebview"), "pip install pywebview"),
            ("dnspython", "MX / NS / TXT / CAA / SOA lookups", library("dnspython"), "pip install dnspython"),
            ("psutil", "Adapter and system inventory", library("psutil"), "pip install psutil"),
            ("playwright", "Browser-based public page link collection", library("playwright"), "pip install playwright"),
            ("Microsoft Edge", "Preferred browser worker", edge, "winget install Microsoft.Edge"),
            ("FFmpeg", "Optional media metadata tools", shutil.which("ffmpeg"), "winget install Gyan.FFmpeg"),
        ]
        rows += [(name, "Windows network command", shutil.which(name), "Included with Windows") for name in ("ping", "nslookup", "tracert", "netsh")]
        return [{"name": name, "use": use, "found": found, "fix": fix} for name, use, found, fix in rows]

    def version(self) -> dict:
        request = urllib.request.Request(
            f"https://api.github.com/repos/{REPOSITORY}/commits/HEAD",
            headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                latest = json.loads(response.read(1024 * 1024).decode("utf-8"))
            latest_sha = latest.get("sha", "")
            return {
                "current": "0.2.0 (local files)",
                "latest": latest_sha[:7],
                "notes": latest.get("commit", {}).get("message", ""),
                "url": f"https://github.com/{REPOSITORY}/commits/main",
                "update_available": False,
                "note": "This build checks the repository commit only. Automatic replacement/update is intentionally not enabled; update files manually after reviewing changes.",
            }
        except Exception as exc:
            return {"current": "0.2.0", "latest": "Unavailable", "notes": "", "update_available": False, "error": str(exc)}

    def shutdown(self) -> None:
        self._jobs.shutdown()
