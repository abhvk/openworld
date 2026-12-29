# OpenWorld

A Windows desktop OSINT and network-intelligence workstation built with Python, pywebview, HTML, CSS and JavaScript.

## Current capabilities

- Domain DNS, RDAP registration data, HTTP response headers and page-link collection
- IP address RDAP enrichment and reverse lookup
- Passive subdomain discovery through Certificate Transparency
- MX, SPF/TXT and DMARC DNS record checks
- Ping, NSLookup and traceroute
- Nearby Wi-Fi access-point inventory
- Investigation cases, saved findings, relationship map and HTML report export
- Background job execution with bounded I/O and browser worker pools
- SQLite job persistence, progress, cancellation requests and recovery after restart
- Requirements and informational version checks

## Run from source

1. Install Python 3.10 or newer.
2. Install dependencies: python -m pip install -r requirements.txt.
3. Install Microsoft Edge for browser-based page inspection.
4. Run python main.py.

The application stores job data under the current user's local application-data directory. Case findings continue to use the existing cases.sqlite3 database beside the project, so existing investigations are retained.

## Background execution

Network lookups run in a bounded I/O pool. Browser inspection runs in a separate, smaller pool so slow page loads do not block DNS and RDAP tasks. Jobs are persisted before execution and queued/running jobs are recovered on application restart. Individual network operations use explicit timeouts. Cancellation is cooperative: a currently executing operating-system or network call may finish or time out before cancellation is acknowledged.

## Safety and scope

Use the application for public information and systems you own or are explicitly authorized to assess. Collection is passive by default; the app does not attempt credential extraction, authentication bypass or exploitation. Results depend on public registries, DNS resolvers, network configuration and source availability.

## Updates

Version checks are informational. Automatic replacement of application files is intentionally disabled until a signed, rollback-capable updater is implemented. Review source changes before installing them.

