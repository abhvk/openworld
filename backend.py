import json, os, re, shutil, socket, subprocess, urllib.request
from importlib import metadata
from pathlib import Path
from xml.etree import ElementTree
from cases import Cases

DATA = Path(__file__).resolve().parent.parent
REPO = "abhvk/openworld"

COMMANDS = {"ping": ["ping", "-n", "4"], "nslookup": ["nslookup"], "tracert": ["tracert", "-d"]}

def clean(target):
    target = target.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", target):
        raise ValueError("Enter a domain or IP, like example.com")
    return target

class Api(Cases):
    def dns(self, target):
        found = socket.getaddrinfo(clean(target), None)
        return "\n".join(sorted({item[4][0] for item in found}))

    def whois(self, target):
        with urllib.request.urlopen(f"https://rdap.org/domain/{clean(target)}", timeout=20) as r:
            data = json.load(r)
        lines = [f"{e['eventAction']}: {e['eventDate']}" for e in data.get("events", [])]
        lines += [f"nameserver: {n.get('ldhName')}" for n in data.get("nameservers", [])]
        return "\n".join(lines) or "No details returned"

    def headers(self, target):
        with urllib.request.urlopen(f"https://{clean(target)}", timeout=20) as r:
            return f"status: {r.status}\n{r.headers}"

    def page(self, target):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            tab = browser.new_page()
            tab.goto(f"https://{clean(target)}", timeout=30000)
            links = tab.eval_on_selector_all("a[href]", "a => a.map(x => x.href)")
            text = f"title: {tab.title()}\nfinal URL: {tab.url}\n\n" + "\n".join(sorted(set(links))[:100])
            browser.close()
            return text

    def command(self, name, target):
        done = subprocess.run(COMMANDS[name] + [clean(target)], capture_output=True, encoding="oem",
                              errors="replace", timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        return done.stdout + done.stderr

    def requirements(self):
        def library(name):
            try:
                return metadata.version(name)
            except metadata.PackageNotFoundError:
                return None
        edge = next((str(p) for p in (Path(os.environ.get(v, "")) / "Microsoft/Edge/Application/msedge.exe"
                     for v in ("PROGRAMFILES(X86)", "PROGRAMFILES")) if p.exists()), None)
        rows = [("pywebview", "App window", library("pywebview"), ""),
                ("playwright", "Page links", library("playwright"), ""),
                ("Microsoft Edge", "Page links", edge, "winget install Microsoft.Edge"),
                ("FFmpeg", "Media tools (optional)", shutil.which("ffmpeg"), "winget install Gyan.FFmpeg")]
        rows += [(n, "Network tool", shutil.which(n), "") for n in ("ping", "nslookup", "tracert")]
        return [{"name": n, "use": u, "found": f, "fix": x} for n, u, f, x in rows]

    def version(self):
        state = DATA / "state.json"
        current = json.loads(state.read_text())["sha"] if state.exists() else ""
        request = urllib.request.Request(f"https://github.com/{REPO}/commits.atom",
                                         headers={"User-Agent": "OpenWorld"})
        with urllib.request.urlopen(request, timeout=20) as r:
            entry = ElementTree.fromstring(r.read()).find("{http://www.w3.org/2005/Atom}entry")
        latest = entry.findtext("{http://www.w3.org/2005/Atom}id").rsplit("/", 1)[1]
        notes = entry.findtext("{http://www.w3.org/2005/Atom}title").strip()
        return {"current": current[:7], "latest": latest[:7], "notes": notes, "update": current != latest}

    def update(self):
        import webview
        (DATA / "update.flag").touch()
        webview.windows[0].destroy()

    def wifi(self):
        done = subprocess.run(["netsh", "wlan", "show", "networks", "mode=bssid"], capture_output=True,
                              encoding="oem", errors="replace", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        if done.returncode:
            raise RuntimeError(done.stdout.strip() or "Wi-Fi scan failed")
        return parse_wifi(done.stdout)


def parse_wifi(text):
    rows, name, security, row = [], "", "", None
    for line in text.splitlines():
        key, _, value = (part.strip() for part in line.partition(":"))
        if re.fullmatch(r"SSID \d+", key):
            name, security = value or "(hidden)", ""
        elif key == "Authentication":
            security = value
        elif re.fullmatch(r"BSSID \d+", key):
            row = {"name": name, "security": security, "bssid": value, "signal": 0, "channel": "", "band": ""}
            rows.append(row)
        elif row and key == "Signal":
            row["signal"] = int(value.rstrip("%") or 0)
        elif row and key in ("Channel", "Band"):
            row[key.lower()] = value
    return sorted(rows, key=lambda r: -r["signal"])
