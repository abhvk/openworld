# Changelog

## 0.3.0 — Background execution and IP intelligence

- Added a modular application package with per-user configuration and persistent SQLite job storage.
- Added bounded background I/O and browser worker pools, job status, progress, cancellation requests and restart recovery.
- Moved long-running lookups off the UI thread while preserving the existing workstation layout and visual styling.
- Added IP RDAP enrichment and reverse lookup.
- Strengthened host validation and HTTP request metadata/timeouts.
- Kept case tracking and the existing case database intact.
- Renamed the Wi-Fi Explorer navigation item to Networks and identified Wi-Fi as its workstation.
- Disabled the misleading updater action; version checking remains informational until a safe installer/updater exists.

## 0.2.0 — Case tracking and network lookups

- Added investigation cases, saved findings, a relationship map and HTML report export.
- Added passive Certificate Transparency subdomain lookup and email DNS record checks.

## Unreleased — Optional Holehe Email Intelligence

- Added Holehe as an optional external plugin with its own per-user virtual environment; the base OpenWorld Python environment is unchanged.
- Added an Email Intelligence view with plugin status, installation, single-address checks, authorization acknowledgement, progress and cancellation.
- Runs the upstream Python API in an isolated child process, avoiding Holehe CLI self-update behavior.
- Saves completed checks to the selected investigation case and presents possible account signals, rate limits and service errors separately.
- Excludes Holehe password-recovery modules where supported and limits per-run service concurrency.
