import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import urllib.request
from importlib import metadata
from pathlib import Path
from xml.etree import ElementTree

from cases import Cases
from openworld.jobs import JobManager
from openworld.services.intelligence import ip_rdap
from openworld.services.validation import clean_target
from openworld.plugins.holehe import (
    install as install_holehe_tool,
    run_check as run_holehe_check,
    status as holehe_plugin_status,
    validate_email,
)

DATA = Path(__file__).resolve().parent.parent
REPO = "abhvk/openworld"
COMMANDS = {"ping": ["ping", "-n", "4"], "nslookup": ["nslookup"], "tracert": ["tracert", "-d"]}
JOB_TOOLS = {"dns", "whois", "headers", "page", "ping", "nslookup", "tracert", "subdomains", "mail", "ip"}

def clean(target):
    return clean_target(target)

class Api(Cases):
    def __init__(self):
        self.jobs = JobManager(self._run_job)

    def shutdown(self):
        self.jobs.close()

    def _run_job(self, tool, target, case_id, cancelled, report=None):
        if cancelled.is_set():
            return ""
        if tool == "holehe_install":
            result = install_holehe_tool(cancelled, report=report)
        elif tool == "holehe":
            result = run_holehe_check(target, cancelled)
        else:
            result = self.command(tool, target) if tool in COMMANDS else getattr(self, tool)(target)
        if cancelled.is_set():
            return ""
        if case_id and tool != "holehe_install":
            self.save(case_id, tool, target, result)
        return result

    def submit_job(self, tool, target, case_id=0):
        if tool not in JOB_TOOLS:
            raise ValueError("This lookup tool is not available.")
        target = clean(target)
        try:
            ipaddress.ip_address(target)
            is_ip = True
        except ValueError:
            is_ip = False
        if tool == "ip" and not is_ip:
            raise ValueError("IP RDAP requires an IPv4 or IPv6 address.")
        if tool in ("whois", "subdomains", "mail") and is_ip:
            raise ValueError("This lookup requires a domain name.")
        return self.jobs.submit(tool, target, case_id)

    def job_status(self, job_id):
        return self.jobs.get(str(job_id))

    def job_list(self, limit=50):
        return self.jobs.list(limit)

    def cancel_job(self, job_id):
        return self.jobs.cancel(str(job_id))

    def holehe_status(self):
        return holehe_plugin_status()

    def install_holehe(self):
        state = holehe_plugin_status()
        if state["installed"]:
            raise ValueError(f"Holehe {state['version']} is already installed.")
        active = [job for job in self.jobs.list(100)
                  if job["tool"] == "holehe_install" and job["status"] in ("queued", "running", "cancelling")]
        if active:
            raise RuntimeError("A Holehe installation is already in progress.")
        return self.jobs.submit("holehe_install", "Holehe", 0)

    def submit_holehe(self, email, authorized=False, case_id=0):
        if authorized is not True:
            raise ValueError("Confirm that you own this address or have explicit authorization to investigate it.")
        target = validate_email(email)
        if not holehe_plugin_status()["installed"]:
            raise RuntimeError("Holehe is not installed. Install the plugin before running a check.")
        active = [job for job in self.jobs.list(100)
                  if job["tool"] == "holehe" and job["status"] in ("queued", "running", "cancelling")]
        if active:
            raise RuntimeError("A Holehe check is already running. Wait for it to finish before starting another.")
        return self.jobs.submit("holehe", target, int(case_id or 0))

    def dns(self, target):
        found = socket.getaddrinfo(clean(target), None)
        return "\n".join(sorted({item[4][0] for item in found}))

    def whois(self, target):
        request = urllib.request.Request(
            f"https://rdap.org/domain/{clean(target)}",
            headers={"User-Agent": "OpenWorld/0.3", "Accept": "application/rdap+json"},
        )
        with urllib.request.urlopen(request, timeout=25) as response:
            data = json.load(response)
        lines = [f"{e.get('eventAction')}: {e.get('eventDate')}" for e in data.get("events", [])]
        lines += [f"nameserver: {n.get('ldhName')}" for n in data.get("nameservers", [])]
        lines += [f"status: {s}" for s in data.get("status", [])]
        return "\n".join(lines) or "No registration details returned."

    def ip(self, target):
        return ip_rdap(clean(target))

    def headers(self, target):
        request = urllib.request.Request(f"https://{clean(target)}", headers={"User-Agent": "OpenWorld/0.3"})
        with urllib.request.urlopen(request, timeout=25) as response:
            return f"status: {response.status}\nfinal URL: {response.url}\n{response.headers}"

    def page(self, target):
        from playwright.sync_api import sync_playwright
        browser = None
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge")
                tab = browser.new_page()
                tab.goto(f"https://{clean(target)}", wait_until="domcontentloaded", timeout=30000)
                links = tab.eval_on_selector_all("a[href]", "a => a.map(x => x.href)")
                return f"title: {tab.title()}\nfinal URL: {tab.url}\n\n" + "\n".join(sorted(set(links))[:150])
        finally:
            if browser:
                browser.close()

    def command(self, name, target):
        if name not in COMMANDS:
            raise ValueError("Unsupported system command.")
        done = subprocess.run(
            COMMANDS[name] + [clean(target)], capture_output=True, encoding="oem",
            errors="replace", timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = (done.stdout or "") + (done.stderr or "")
        return output.strip() or f"Command completed with exit code {done.returncode} and no output."

    def requirements(self):
        def library(name):
            try:
                return metadata.version(name)
            except metadata.PackageNotFoundError:
                return None
        edge_paths = (Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe"
                      for v in ("PROGRAMFILES(X86)", "PROGRAMFILES"))
        edge = next((str(p) for p in edge_paths if p.exists()), None)
        rows = [
            ("pywebview", "Desktop application", library("pywebview"), "python -m pip install pywebview"),
            ("playwright", "Browser-based page inspection", library("playwright"), "python -m pip install playwright"),
            ("Microsoft Edge", "Page inspection browser", edge, "winget install Microsoft.Edge"),
            ("FFmpeg", "Optional media tooling", shutil.which("ffmpeg"), "winget install Gyan.FFmpeg"),
        ]
        plugin = holehe_plugin_status()
        rows.append((
            "Holehe (optional plugin)",
            "Email account-presence intelligence",
            f"Installed · {plugin['version']}" if plugin["installed"] else None,
            "" if plugin["installed"] else "Open Email Intelligence and install Holehe",
        ))
        rows += [(n, "Windows network utility", shutil.which(n), "") for n in ("ping", "nslookup", "tracert")]
        return [{"name": n, "use": u, "found": f, "fix": x} for n, u, f, x in rows]

    def version(self):
        state = DATA / "state.json"
        current = ""
        try:
            current = json.loads(state.read_text(encoding="utf-8")).get("sha", "")
        except (OSError, ValueError, AttributeError):
            pass
        request = urllib.request.Request(
            f"https://github.com/{REPO}/commits.atom",
            headers={"User-Agent": "OpenWorld/0.3", "Accept": "application/atom+xml"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            entry = ElementTree.fromstring(response.read()).find("{http://www.w3.org/2005/Atom}entry")
        if entry is None:
            raise RuntimeError("GitHub did not return a latest commit entry.")
        latest_id = entry.findtext("{http://www.w3.org/2005/Atom}id") or ""
        latest = latest_id.rsplit("/", 1)[-1]
        notes = entry.findtext("{http://www.w3.org/2005/Atom}title") or "No release notes supplied."
        return {"current": current[:7], "latest": latest[:7], "notes": notes.strip(), "update": bool(latest and current != latest)}

    def update(self):
        raise RuntimeError("Automatic installation is not enabled yet. Download and review updates from the official GitHub repository.")

    def wifi(self):
        done = subprocess.run(
            ["netsh", "wlan", "show", "networks", "mode=bssid"],
            capture_output=True, encoding="oem", errors="replace", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if done.returncode:
            raise RuntimeError(done.stdout.strip() or done.stderr.strip() or "Wi-Fi scan failed.")
        return parse_wifi(done.stdout)

def parse_wifi(text):
    rows, name, security, row = [], "", "", None
    for line in text.splitlines():
        key, _, value = (part.strip() for part in line.partition(":"))
        if re.fullmatch(r"SSID \d+", key):
            name, security, row = value or "(hidden)", "", None
        elif key == "Authentication":
            security = value
        elif re.fullmatch(r"BSSID \d+", key):
            row = {"name": name, "security": security, "bssid": value, "signal": 0, "channel": "", "band": ""}
            rows.append(row)
        elif row and key == "Signal":
            try:
                row["signal"] = int(value.rstrip("%") or 0)
            except ValueError:
                row["signal"] = 0
        elif row and key in ("Channel", "Band"):
            row[key.lower()] = value
    return sorted(rows, key=lambda item: -item["signal"])
