import html, json, re, sqlite3, subprocess, urllib.parse, urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "cases.sqlite3"
NAME = re.compile(r"\b(?:\d{1,3}(?:\.\d{1,3}){3}|(?:[a-z0-9-]+\.)+[a-z]{2,})\b", re.I)

def query(sql, args=()):
    with closing(sqlite3.connect(DB, timeout=15)) as db:
        db.execute("PRAGMA busy_timeout=15000")
        db.execute("CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY, name TEXT UNIQUE)")
        db.execute("CREATE TABLE IF NOT EXISTS findings(id INTEGER PRIMARY KEY, case_id INT, tool TEXT, target TEXT, output TEXT, found TEXT)")
        rows = db.execute(sql, args).fetchall()
        db.commit()
        return rows

def related(tool, target, output):
    if tool in ("dns", "subdomains"):
        lines = output.splitlines()
    elif tool == "whois":
        lines = [line for line in output.splitlines() if line.startswith("nameserver:")]
    elif tool == "mail":
        lines = [line for line in output.splitlines() if "exchanger" in line.lower()]
    else:
        return []
    found = {match.lower() for line in lines for match in NAME.findall(line)}
    if tool == "dns":
        found |= {line.strip() for line in lines if ":" in line}
    return sorted(found - {target.lower()})[:40]

class Cases:
    def subdomains(self, target):
        from backend import clean
        domain = clean(target)
        url = "https://crt.sh/?output=json&q=" + urllib.parse.quote("%." + domain)
        request = urllib.request.Request(url, headers={"User-Agent": "OpenWorld/0.3"})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)
        names = {name.lower().removeprefix("*.") for row in data for name in row.get("name_value", "").split("\n")}
        return "\n".join(sorted(name for name in names if name.endswith("." + domain))) or "None found"

    def mail(self, target):
        from backend import clean
        domain, out = clean(target), []
        for kind, name in (("mx", domain), ("txt", domain), ("txt", "_dmarc." + domain)):
            done = subprocess.run(
                ["nslookup", f"-type={kind}", name], capture_output=True, encoding="oem",
                errors="replace", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            output = (done.stdout or "") + (done.stderr or "")
            out.append(f"--- {kind.upper()} {name} ---\n{output.strip()}")
        return "\n\n".join(out)

    def cases(self):
        return [{"id": row[0], "name": row[1]} for row in query("SELECT id, name FROM cases ORDER BY name")]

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
        links = sorted({(target.lower(), related_target) for tool, target, output, _ in rows
                        for related_target in related(tool, target, output)})
        return {"findings": [dict(zip(("tool", "target", "output", "found"), row)) for row in rows],
                "links": links[:80]}

    def export(self, case_id):
        found = query("SELECT name FROM cases WHERE id=?", (case_id,))
        if not found:
            raise ValueError("The selected case no longer exists.")
        name = found[0][0]
        body = "".join(
            f"<h2>{html.escape(item['tool'])}: {html.escape(item['target'])}</h2>"
            f"<p>{html.escape(item['found'])}</p><pre>{html.escape(item['output'])}</pre>"
            for item in self.case(case_id)["findings"]
        )
        folder = Path.home() / "Downloads"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"OpenWorld-case-{case_id}-{datetime.now():%Y%m%d-%H%M%S}.html"
        path.write_text(
            f"<!doctype html><meta charset='utf-8'><title>{html.escape(name)}</title>"
            f"<h1>{html.escape(name)}</h1>{body}", encoding="utf-8"
        )
        return str(path)
