import html, json, re, sqlite3, subprocess, urllib.parse, urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "cases.sqlite3"   # outside the app folder, survives updates
NAME = re.compile(r"\b(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[a-z0-9-]+\.)+[a-z]{2,})\b", re.I)

def query(sql, args=()):
    with closing(sqlite3.connect(DB)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        db.execute("CREATE TABLE IF NOT EXISTS findings(id INTEGER PRIMARY KEY, case_id INT, tool TEXT, target TEXT, output TEXT, found TEXT)")
        rows = db.execute(sql, args).fetchall()
        db.commit()
        return rows

def related(tool, target, output):
    if tool in ("dns", "subdomains"):
        lines = output.splitlines()
    elif tool == "whois":
        lines = [l for l in output.splitlines() if l.startswith("nameserver:")]
    elif tool == "mail":
        lines = [l for l in output.splitlines() if "exchanger" in l]
    else:
        return []
    found = {m.lower() for l in lines for m in NAME.findall(l)}
    if tool == "dns":                      # IPv6 addresses
        found |= {l for l in lines if ":" in l}
    return sorted(found - {target.lower()})[:40]

class Cases:
    def subdomains(self, target):
        from backend import clean
        domain = clean(target)
        url = "https://crt.sh/?output=json&q=" + urllib.parse.quote("%." + domain)
        with urllib.request.urlopen(url, timeout=60) as r:
            data = json.load(r)
        names = {n.lower().removeprefix("*.") for row in data for n in row["name_value"].split("\n")}
        return "\n".join(sorted(n for n in names if n.endswith("." + domain))) or "None found"

    def mail(self, target):
        from backend import clean
        domain, out = clean(target), []
        for kind, name in (("mx", domain), ("txt", domain), ("txt", "_dmarc." + domain)):
            done = subprocess.run(["nslookup", f"-type={kind}", name], capture_output=True, encoding="oem",
                                  errors="replace", timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            out.append(f"--- {kind.upper()} {name} ---\n{done.stdout.strip()}")
        return "\n\n".join(out)

    def cases(self):
        return [{"id": i, "name": n} for i, n in query("SELECT id, name FROM cases ORDER BY name")]

    def new_case(self, name):
        name = name.strip()[:80]
        if not name:
            raise ValueError("Enter a case name")
        query("INSERT OR IGNORE INTO cases(name) VALUES (?)", (name,))
        return query("SELECT id FROM cases WHERE name=?", (name,))[0][0]

    def save(self, case_id, tool, target, output):
        query("INSERT INTO findings(case_id, tool, target, output, found) VALUES (?,?,?,?,?)",
              (case_id, tool, target, output, datetime.now().isoformat(sep=" ", timespec="seconds")))

    def case(self, case_id):
        rows = query("SELECT tool, target, output, found FROM findings WHERE case_id=? ORDER BY id DESC", (case_id,))
        links = sorted({(t.lower(), r) for tool, t, out, _ in rows for r in related(tool, t, out)})
        return {"findings": [dict(zip(("tool", "target", "output", "found"), r)) for r in rows], "links": links[:80]}

    def export(self, case_id):
        name = query("SELECT name FROM cases WHERE id=?", (case_id,))[0][0]
        body = "".join(f"<h2>{html.escape(f['tool'])}: {html.escape(f['target'])}</h2><p>{f['found']}</p>"
                       f"<pre>{html.escape(f['output'])}</pre>" for f in self.case(case_id)["findings"])
        folder = Path.home() / "Downloads"
        folder.mkdir(exist_ok=True)
        path = folder / f"OpenWorld-case-{case_id}-{datetime.now():%Y%m%d-%H%M%S}.html"
        path.write_text(f"<!doctype html><meta charset='utf-8'><title>{html.escape(name)}</title>"
                        f"<h1>{html.escape(name)}</h1>{body}", encoding="utf-8")
        return str(path)
