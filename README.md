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

## Optional Holehe plugin

Email Intelligence can use [Holehe](https://github.com/megadose/holehe) as a separately installed command-line/Python tool. OpenWorld does not vendor or copy Holehe's source into the application. When the user chooses **Install Holehe**, OpenWorld creates a dedicated virtual environment under the user's application-data directory and installs the pinned upstream release there. The base OpenWorld requirements remain unchanged.

The adapter calls Holehe's Python API in a child process rather than launching its CLI. This avoids the CLI's automatic self-update behavior and keeps the plugin isolated from OpenWorld's Python dependencies. Checks run through the persistent background job queue, are limited to one email address per job, and can be cancelled. The adapter uses Holehe's no-password-recovery selection where supported and limits concurrent service requests.

Use Email Intelligence only for an address you own or are explicitly authorized to investigate. Running a check sends requests to third-party services. Results can be incomplete, stale or rate-limited: a positive result is not proof of identity or account ownership, and a negative result is not proof that an account does not exist. Selecting an active case saves the result in that case's findings.

Holehe is GPL-3.0 and remains a separate external dependency. Review its upstream license and terms before redistributing or bundling it with any OpenWorld package.
