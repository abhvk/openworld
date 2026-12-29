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

