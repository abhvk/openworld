# Changelog

## 0.2.0 — OSINT workstation architecture

- Replaced the single synchronous backend with a small service-oriented Python package.
- Added SQLite persistence for investigations, entities, relationships, observations and jobs.
- Added I/O, browser and CPU worker pools with persistent job records, progress, cancellation requests and restart recovery.
- Added passive domain enrichment using DNS, RDAP, certificate transparency and HTTPS metadata.
- Added IP RDAP and reverse-DNS enrichment.
- Added a Networks workspace with a Wi-Fi Workstation, expanded local adapter/configuration inventory and network diagnostics.
- Renamed the former Wi-Fi Explorer navigation item to Networks.
- Kept the original DNS, WHOIS/RDAP, HTTP headers, page links, ping, nslookup and traceroute features accessible.
- Moved local database storage to the current user's application data directory.
- Removed the previous placeholder updater action; version checking is informational until a safe updater is implemented.

## Version-check reliability fix

- Version checks now use the GitHub commits Atom feed first, avoiding dependence on the unauthenticated REST API for normal checks.
- GitHub REST API remains a fallback.
- The latest successful version result is cached in the user's OpenWorld data directory and shown with a warning when live endpoints are unavailable or rate-limited.
- HTTP 403 rate-limit responses now produce a clear explanation. The version check remains informational and does not install updates automatically.
