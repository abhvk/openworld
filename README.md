# OpenWorld OSINT Workstation — 0.2.0

A local-first Windows desktop OSINT workstation built with Python, pywebview, HTML/CSS/JavaScript and SQLite.

## What's included

- Persistent local investigations, entities, relationships and evidence observations.
- Background job manager with separate I/O, browser and CPU worker pools, progress reporting and cancellation requests.
- Passive domain enrichment: DNS A/AAAA/MX/NS/TXT/CAA/SOA (when `dnspython` is available), domain RDAP, certificate-transparency names and HTTPS response metadata.
- Passive IP enrichment: IP RDAP allocation data and reverse DNS.
- Public landing-page link collection through Playwright.
- Networks → **Wi-Fi Workstation**: nearby SSIDs and BSSIDs, signal percentage, radio type, channel, inferred/reported band, authentication, encryption and rates; current wireless connection; saved profile names; adapter/driver information; wireless settings and filters; adapter advanced properties; DNS server and Windows network profiles; IP configuration; IPv4/IPv6 routes; IPv4 ARP and IPv6 neighbor cache.
- Existing DNS, RDAP/WHOIS-style, HTTPS headers, page links, ping, nslookup and traceroute tools remain accessible from the Network diagnostics screen.
- Local data is stored outside the source folder under `%LOCALAPPDATA%\OpenWorld` on Windows.

## Install and run (Windows)

1. Install Python 3.10 or newer.
2. Extract/replace the project files in your OpenWorld source folder.
3. Open Command Prompt or PowerShell in that folder.
4. Install the Python packages:

   ```powershell
   python -m pip install -r requirements.txt
   ```

5. Install a Playwright browser for the page-link worker fallback:

   ```powershell
   python -m playwright install chromium
   ```

   Microsoft Edge is used when available; Chromium is the fallback.

6. Start OpenWorld:

   ```powershell
   python main.py
   ```

## Project structure

```text
openworld/
  config.py             App paths and worker limits
  db.py                 SQLite schema and persistence
  jobs.py               Persistent background job manager
  services/
    networks.py         Windows Wi-Fi/network inventory
    osint.py            Passive domain/IP enrichment
  workers/
    tasks.py            Registered background tasks
backend.py              pywebview API facade
main.py                 Desktop entry point
index.html               Desktop UI
app.js                   UI and job polling
style.css                UI styling
requirements.txt         Runtime dependencies
tests/                   Parser and validation tests
```

## Data and job behavior

- The SQLite database and logs are created in the per-user OpenWorld data directory. They are not stored in the repository.
- Jobs are persisted. Jobs that were running when the app closed are marked interrupted on next startup; queued jobs are resumed where a worker is registered.
- Network and browser work runs outside the UI event path. CPU correlation tasks use a process pool.
- A user cancellation is recorded and checked between collection stages. A currently executing operating-system command or HTTP request may need to finish or time out before cancellation takes effect.
- Attach a job to an investigation to automatically store its result as an observation and ingest returned entities and relationships.

## Wi-Fi workstation scope

Windows `netsh`, PowerShell networking cmdlets and the local ARP/routing tables are read for inventory purposes. The UI shows all information returned by the local Windows environment. Some fields depend on adapter/driver support, Windows version, permissions and language settings. Frequency band is marked as inferred when `netsh` does not directly report it. Saved Wi-Fi profile names may be shown; passwords, keys and stored credentials are never read.

The workstation does not connect to nearby access points, deauthenticate clients, perform password recovery, probe other devices or scan external networks.

## OSINT scope

Domain and IP investigation modules use passive public sources. They do not perform port scanning, brute force, authentication attempts, exploitation or access-control bypass. Use public-source data in accordance with source terms, rate limits and applicable law.

## Run tests

From the project folder:

```powershell
python -m unittest discover -s tests -v
```

## Important limitations

- This is a local desktop app, not a distributed cluster. Worker concurrency is deliberately conservative and configurable in `openworld/config.py`.
- The version screen checks the repository commit but does not perform automatic self-updates. Review and replace files manually.
- Public-source APIs can rate-limit or change response formats; a failed source is recorded independently and does not necessarily fail the whole investigation.
- `netsh` output may be localized. Raw command output is retained in the workstation view when parsers cannot interpret a field.
