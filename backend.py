import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import hashlib
import subprocess
import time
import threading
import urllib.request
from urllib.parse import urlsplit
import webbrowser
from importlib import metadata
from pathlib import Path
from xml.etree import ElementTree

from cases import Cases
from openworld.jobs import JobManager
from openworld.services.intelligence import ip_rdap
from openworld.services.validation import clean_target
from openworld.services.browser import PlaywrightBrowser
from openworld.services.sqli import redact_url as redact_sqli_url, scan_sql_injection, validate_scan_url
from openworld.services.url_crawler import crawl_site, normalize_http_url, parse_lookup_input

DATA = Path(__file__).resolve().parent.parent
REPO = "abhvk/openworld"
COMMANDS = {"ping": ["ping", "-n", "4"], "nslookup": ["nslookup"], "tracert": ["tracert", "-d"]}
JOB_TOOLS = {"dns", "whois", "headers", "page", "ping", "nslookup", "tracert", "subdomains", "mail", "ip", "tls"}

def inspect_app_layout(project_root):
    """Report the resolved project root and the two application entry files."""
    root = Path(project_root).resolve()
    files = {
        "app_shell.html": (root / "app_shell.html").is_file(),
        "main.py": (root / "main.py").is_file(),
    }
    return {
        "root": str(root),
        "files": files,
        "ready": all(files.values()),
    }

def read_local_revision(project_root, state_paths=()):
    """Return the installed Git commit or a valid local state marker, if available."""
    project_root = Path(project_root)
    git_entry = project_root / ".git"
    git_dir = None
    try:
        if git_entry.is_dir():
            git_dir = git_entry
        elif git_entry.is_file():
            pointer = git_entry.read_text(encoding="utf-8").strip()
            if pointer.lower().startswith("gitdir:"):
                candidate = Path(pointer.split(":", 1)[1].strip())
                git_dir = candidate if candidate.is_absolute() else (project_root / candidate).resolve()
    except OSError:
        git_dir = None

    if git_dir and git_dir.is_dir():
        try:
            head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
            revision = head
            if head.startswith("ref: "):
                ref = head[5:].strip()
                ref_file = git_dir / ref
                if ref_file.is_file():
                    revision = ref_file.read_text(encoding="utf-8").strip()
                else:
                    packed_refs = git_dir / "packed-refs"
                    if packed_refs.is_file():
                        for line in packed_refs.read_text(encoding="utf-8").splitlines():
                            if line.startswith(("#", "^")):
                                continue
                            parts = line.split()
                            if len(parts) == 2 and parts[1] == ref:
                                revision = parts[0]
                                break
            if re.fullmatch(r"[0-9a-fA-F]{7,40}", revision):
                return revision.lower()
        except OSError:
            pass

    for state_path in state_paths:
        try:
            state = json.loads(Path(state_path).read_text(encoding="utf-8"))
            revision = str(state.get("sha", "")).strip().lower()
            if re.fullmatch(r"[0-9a-f]{7,40}", revision):
                return revision
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return ""


def clean(target):
    return clean_target(target)

def launcher_managed_install(data_root, project_root):
    """Return true only when this app folder belongs to the Windows setup launcher."""
    root = Path(data_root)
    app_root = Path(project_root).resolve()
    try:
        state = json.loads((root / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False

    revision = str(state.get("sha", "")).strip().lower()
    return (
        state.get("repo") == REPO
        and bool(re.fullmatch(r"[0-9a-f]{40}", revision))
        and (root / "app").resolve() == app_root
        and (app_root / "main.py").is_file()
        and (app_root / "app_shell.html").is_file()
    )


class Api(Cases):
    def __init__(self):
        self._closing = False
        self._child_lock = threading.RLock()
        self._child_processes = {}
        self.browser = PlaywrightBrowser()
        self.jobs = JobManager(self._run_job)
        self._window = None

    def shutdown(self):
        with self._child_lock:
            self._closing = True
        self.jobs.close()
        with self._child_lock:
            children = list(self._child_processes.values())
        for child in children:
            if child.poll() is None:
                try:
                    child.terminate()
                    child.wait(timeout=1)
                except Exception:
                    try:
                        child.kill()
                    except Exception:
                        pass
        self.browser.shutdown()

    def _run_job(self, tool, target, case_id, cancelled, report=None):
        if cancelled.is_set():
            return ""
        scan_target = target
        if tool == "sqli":
            try:
                spec = json.loads(target) if str(target).lstrip().startswith("{") else {"url": target}
            except (TypeError, ValueError):
                spec = {"url": target}
            scan_target = validate_scan_url(spec.get("url", ""))
            result = scan_sql_injection(
                scan_target,
                cancelled,
                report=report,
                parameter_indexes=spec.get("parameter_indexes"),
            )
        elif tool == "page":
            terms = self.pinned_terms(case_id) if case_id else []
            result = crawl_site(target, cancelled, report=report, pinned_terms=terms)
        elif tool in COMMANDS:
            result = self.command(tool, target, cancelled=cancelled)
        else:
            result = getattr(self, tool)(target)
        if cancelled.is_set():
            return ""
        if case_id:
            saved_target = redact_sqli_url(scan_target) if tool == "sqli" else target
            self.save(case_id, tool, saved_target, result)
        return result

    def submit_job(self, tool, target, case_id=0):
        if tool not in JOB_TOOLS:
            raise ValueError("This lookup tool is not available.")
        parts = parse_lookup_input(target)
        host = parts["host"]
        target = parts["url"] if tool in ("page", "headers") else host
        try:
            ipaddress.ip_address(host)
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

    def background_processes(self, limit=80):
        """Return sanitized metadata for OpenWorld-owned jobs only."""
        rows = self.jobs.list(limit)
        fields = (
            "id", "tool", "target", "case_id", "status", "progress",
            "created_at", "updated_at", "error",
        )
        result = []
        for row in rows:
            item = {key: row.get(key) for key in fields}
            if row.get("tool") == "sqli":
                try:
                    spec = json.loads(row.get("target") or "{}")
                    item["target"] = redact_sqli_url(spec.get("url", "SQL injection test"))
                except (TypeError, ValueError):
                    item["target"] = "SQL injection test"
            item["interrupted"] = self.jobs.is_interrupted(row["id"])
            result.append(item)
        return result

    def interrupted_jobs(self, limit=80):
        """List jobs stopped by an application exit and awaiting explicit user choice."""
        rows = self.jobs.interrupted(limit)
        result = []
        for row in rows:
            item = dict(row)
            item.pop("output", None)
            if item.get("tool") == "sqli":
                try:
                    spec = json.loads(item.get("target") or "{}")
                    item["target"] = redact_sqli_url(spec.get("url", "SQL injection test"))
                except (TypeError, ValueError):
                    item["target"] = "SQL injection test"
            item["interrupted"] = True
            result.append(item)
        return result

    def resume_background_process(self, job_id):
        return self.jobs.resume(str(job_id))

    def resume_interrupted_processes(self, limit=80):
        return self.jobs.resume_all(limit)

    def stop_background_process(self, job_id):
        """Request cancellation of one job owned by this JobManager."""
        job_id = str(job_id or "").strip()
        if not job_id:
            raise ValueError("A background job ID is required.")
        job = self.jobs.get(job_id)
        if not job:
            raise ValueError("That OpenWorld background job no longer exists.")
        if job["status"] not in ("queued", "running", "cancelling"):
            return {
                "id": job_id,
                "status": job["status"],
                "requested": False,
                "message": "This job has already finished.",
            }
        updated = self.jobs.cancel(job_id)
        return {
            "id": job_id,
            "status": updated["status"] if updated else "unknown",
            "requested": True,
            "message": (
                "Stop requested. The current network operation may finish or time out."
                if updated and updated["status"] == "cancelling"
                else "The queued task was stopped."
            ),
        }

    def open_external_url(self, raw_url):
        """Open only a validated HTTP(S) URL in the user's default browser."""
        url = normalize_http_url(str(raw_url or "").strip())
        webbrowser.open(url, new=2, autoraise=True)
        return {"opened": True, "url": url}

    def prepare_sqli(self, target):
        """Open a page in isolated Chromium and return a structured DOM/request inventory."""
        target = validate_scan_url(target)
        return self.browser.navigate(target)

    def submit_sqli(self, target, authorized=False, case_id=0, selected_fields=None):
        if authorized is not True:
            raise ValueError("Confirm that you own this endpoint or have explicit authorization to test it.")
        target = validate_scan_url(target)
        active = [
            job for job in self.jobs.list(100)
            if job["tool"] == "sqli" and job["status"] in ("queued", "running", "cancelling")
        ]
        if active:
            raise RuntimeError("A SQL injection test is already running. Stop or wait for it before starting another.")

        parameter_indexes = None
        scan_url = target
        if selected_fields:
            plan = self.browser.prepare_sqli_scan(target, selected_fields)
            scan_url = validate_scan_url(plan["url"])
            parameter_indexes = plan["parameter_indexes"]
        elif not urlsplit(target).query:
            parameter_indexes = []

        # Persist the exact scan plan so a deliberate resume replays it consistently.
        spec = json.dumps(
            {"url": scan_url, "parameter_indexes": parameter_indexes},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return self.jobs.submit("sqli", spec, int(case_id or 0))

    def browser_set_visible_mode(self, enabled):
        """Switch between headless inspection and a visible, persistent browser session."""
        return self.browser.set_visible_mode(bool(enabled))

    def browser_snapshot(self):
        return self.browser.snapshot()

    def browser_navigate(self, target):
        return self.browser.navigate(target)

    def browser_back(self):
        return self.browser.back()

    def browser_forward(self):
        return self.browser.forward()

    def browser_reload(self):
        return self.browser.reload()

    def browser_click(self, x, y, width, height):
        return self.browser.click(x, y, width, height)

    def browser_interact(self, actions):
        return self.browser.interact(actions)

    def browser_scroll(self, delta_x=0, delta_y=500):
        return self.browser.scroll(delta_x, delta_y)

    def browser_press(self, key):
        return self.browser.press(key)

    def browser_type(self, value):
        return self.browser.type_text(value)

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
        url = normalize_http_url(target)
        request = urllib.request.Request(url, headers={"User-Agent": "OpenWorld/0.5"})
        with urllib.request.urlopen(request, timeout=25) as response:
            return f"status: {response.status}\nfinal URL: {response.url}\n{response.headers}"


    def tls(self, target):
        """Collect verified peer-certificate metadata for a host on TCP/443."""
        host = clean(target)
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=10) as raw_socket:
            with context.wrap_socket(raw_socket, server_hostname=host) as connection:
                certificate = connection.getpeercert()
                der_certificate = connection.getpeercert(binary_form=True)
                if not certificate or not der_certificate:
                    raise RuntimeError("The TLS peer did not provide a decodable certificate.")
                subject_alt_names = sorted(
                    [[str(kind), str(value)] for kind, value in certificate.get("subjectAltName", [])]
                )
                payload = {
                    "host": host,
                    "port": 443,
                    "verified": True,
                    "verification": "Certificate chain and hostname validated by the system trust store.",
                    "protocol": connection.version() or "",
                    "cipher": (connection.cipher() or [""])[0],
                    "certificate": {
                        "sha256": hashlib.sha256(der_certificate).hexdigest(),
                        "serial_number": str(certificate.get("serialNumber") or ""),
                        "subject": certificate.get("subject", []),
                        "issuer": certificate.get("issuer", []),
                        "not_before": str(certificate.get("notBefore") or ""),
                        "not_after": str(certificate.get("notAfter") or ""),
                        "subject_alt_names": subject_alt_names,
                    },
                }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    def command(self, name, target, cancelled=None):
        if name not in COMMANDS:
            raise ValueError("Unsupported system command.")
        command = COMMANDS[name] + [clean(target)]
        # Register under the same lock used by shutdown so a command cannot
        # escape the shutdown sweep between Popen and registry insertion.
        if not hasattr(self, "_child_lock"):
            self._child_lock = threading.RLock()
            self._child_processes = {}
            self._closing = False
        with self._child_lock:
            if self._closing or (cancelled is not None and cancelled.is_set()):
                return ""
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="oem",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self._child_processes[process.pid] = process

        try:
            deadline = time.monotonic() + 90
            output = ""
            while True:
                try:
                    output, _ = process.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if self._closing or (cancelled is not None and cancelled.is_set()):
                        try:
                            process.terminate()
                            output, _ = process.communicate(timeout=1)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            output, _ = process.communicate()
                        break
                    if time.monotonic() >= deadline:
                        process.kill()
                        process.communicate()
                        raise TimeoutError("The system command exceeded its 90-second limit.")
            if self._closing or (cancelled is not None and cancelled.is_set()):
                return ""
            return (output or "").strip() or (
                f"Command completed with exit code {process.returncode} and no output."
            )
        finally:
            with self._child_lock:
                self._child_processes.pop(process.pid, None)

    def requirements(self):
        def library(name):
            try:
                return metadata.version(name)
            except metadata.PackageNotFoundError:
                return None
        rows = [
            ("PySide6", "Desktop application and native Chromium browser", library("PySide6"), "python -m pip install PySide6"),
            ("playwright", "Isolated form inspection for SQLi Tester", library("playwright"), "python -m pip install playwright && python -m playwright install chromium"),
            ("FFmpeg", "Optional media tooling", shutil.which("ffmpeg"), "winget install Gyan.FFmpeg"),
        ]
        rows += [(n, "Windows network utility", shutil.which(n), "") for n in ("ping", "nslookup", "tracert")]
        return [{"name": n, "use": u, "found": f, "fix": x} for n, u, f, x in rows]

    def version(self):
        project_root = Path(__file__).resolve().parent
        layout = inspect_app_layout(project_root)
        current = read_local_revision(project_root, (DATA / "state.json", project_root / "state.json"))
        request = urllib.request.Request(
            f"https://github.com/{REPO}/commits.atom",
            headers={"User-Agent": "OpenWorld/0.6", "Accept": "application/atom+xml"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            entry = ElementTree.fromstring(response.read()).find("{http://www.w3.org/2005/Atom}entry")
        if entry is None:
            raise RuntimeError("GitHub did not return a latest commit entry.")
        latest_id = entry.findtext("{http://www.w3.org/2005/Atom}id") or ""
        latest = latest_id.rsplit("/", 1)[-1].strip().lower()
        if not re.fullmatch(r"[0-9a-f]{7,40}", latest):
            raise RuntimeError("GitHub returned an unrecognised commit identifier.")
        notes = entry.findtext("{http://www.w3.org/2005/Atom}title") or "No release notes supplied."
        update = bool(current and current[:7] != latest[:7])
        return {
            "current": current[:7],
            "latest": latest[:7],
            "notes": notes.strip(),
            "update": update,
            "installed_known": bool(current),
            "app_root": layout["root"],
            "entrypoints": layout["files"],
            "app_ready": layout["ready"],
            "can_update": launcher_managed_install(DATA, project_root),
        }

    def request_update(self):
        project_root = Path(__file__).resolve().parent
        if not launcher_managed_install(DATA, project_root):
            raise RuntimeError(
                "One-click updates require an application installed by the OpenWorld Windows Setup."
            )
        if self._window is None:
            raise RuntimeError("The desktop window is not available for restart.")

        flag = DATA / "update.flag"
        temporary = DATA / "update.flag.tmp"
        DATA.mkdir(parents=True, exist_ok=True)
        temporary.write_text("update requested from New version tab", encoding="utf-8")
        temporary.replace(flag)

        # Let the JS bridge return its response before closing the window.
        closer = threading.Timer(0.45, self._window.destroy)
        closer.daemon = True
        closer.start()
        return {"requested": True}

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
