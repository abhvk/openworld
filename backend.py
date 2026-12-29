import json, re, socket, subprocess, urllib.request

COMMANDS = {"ping": ["ping", "-n", "4"], "nslookup": ["nslookup"], "tracert": ["tracert", "-d"]}

def clean(target):
    target = target.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,252}", target):
        raise ValueError("Enter a domain or IP, like example.com")
    return target

class Api:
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
