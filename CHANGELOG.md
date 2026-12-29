# Changelog

## Unreleased — Durable evidence vault and case entity intelligence

- Moved case records to the per-user application-data directory and added a one-time integrity-checked legacy database migration.
- Updated the Windows launcher to preserve the old in-install case database before replacing application files.
- Added compressed evidence snapshots with stable case references, source metadata, collection timestamps and SHA-256 verification.
- Added automatic indexing for domains, IPs, URLs and email addresses, plus evidence-linked relationship records.
- Added a case activity log and expanded HTML case exports with evidence, entities and relationship tables.
- Added direct entity-to-evidence observation links with a backfill for existing case records.
- Added the table-first Entity Intelligence workspace, searchable entity and relationship filters, entity evidence drill-down and focused one-hop relationship graph with zoom controls.
- Added URL hand-offs among Lookup, the embedded Chromium Browser and the SQLi workspace, including page-level and saved-case actions.
- Added Browser toolbar actions to send the current page to Lookup or SQLi.
- Added historical snapshot comparisons for DNS addresses, subdomains, HTTP headers, crawled pages and TLS certificate metadata.
- Added a case-scoped change timeline with filters, evidence-linked side-by-side snapshot inspection and conservative "not observed" semantics.
- Added a verified TLS certificate lookup for leaf fingerprint, identity, validity, SANs and negotiated connection metadata.
- Added entity verification states and investigator notes, including case-scoped review and relationship status controls.
- Added manually created evidence-backed relationships and a high-similarity duplicate review queue for domain and email entities.
- Added reversible entity merges with provenance transfer, relationship rewiring/coalescing, merge audit history and order-aware undo.
- Preserved source aliases and routed subsequent observations to their canonical entity after merge.
- Added migration for stable evidence target grouping keys so prior saved snapshots can participate in comparisons.
- Added passive SQLi parameter discovery across page URLs, same-origin links, GET/POST forms, and observed document/XHR/fetch requests.
- Added name-only JSON and URL-encoded body parameter inventory, sensitive-name exclusions, bounded same-origin filtering, and one-click inspection of neutral GET candidates.
- Added inventory-only cookie names and custom X-* request-header names; their values are never retained.
- Added repeat-baseline calibration, dynamic response normalization, status/content-type-aware response comparison, per-parameter similarity metrics and SHA-256 response fingerprints.
- Suppressed boolean-differential conclusions for unstable or truncated responses and added a baseline/comparison panel to SQLi results.
- Fixed SQLi URL normalization by using a defined local HTTP(S) normalizer with fragment and length validation.
- Added one bounded repeat-verification pass for candidate database-error and boolean-differential indicators, with verified/inconclusive states, corroborating sample counts and response evidence fingerprints.

## 0.5.0 — Full URL lookup, depth-limited crawl and case watchwords

- Lookup accepts a complete HTTP(S) URL and routes its hostname to DNS/RDAP/domain checks while preserving path and query for HTTP tools.
- Replaced single-page browser inspection with a bounded same-origin crawler (maximum depth 3, 40 pages, GET-only).
- Added persistent case-level pinned words and phrases, including retroactive matching against saved page HTML and extracted text.
- Added highlighted page-source results and matched URL nodes on the case relationship map.
- Removed the no-longer-needed Playwright and Edge requirements for URL crawling.

## 0.4.0 — Authorized SQL injection indicator testing

- Added a native SQLi Tester for one explicitly authorized HTTP(S) GET endpoint.
- Added bounded quote and true/false response-differential checks with request, parameter, timeout and response-size limits.
- Added cancellation, live job progress, structured evidence, and case saving with query-value redaction.
- Kept testing non-destructive: no crawling, authenticated requests, access-control bypass, or database data extraction.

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

