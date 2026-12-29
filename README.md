# OpenWorld

A Windows desktop OSINT and network-intelligence workstation built with Python, PySide6, Qt WebEngine, HTML, CSS and JavaScript.

## Current capabilities

- Domain DNS, RDAP registration data, HTTP response headers and full-URL inspection
- Same-origin URL crawling through three link levels, with a 40-page cap and collected HTML
- Case-level pinned words and phrases, retroactive page matching, highlighted HTML/text and map nodes
- IP address RDAP enrichment and reverse lookup
- TLS certificate collection on TCP/443, including fingerprint, subject, issuer, validity dates, SANs, negotiated protocol and system-trust verification status
- Passive subdomain discovery through Certificate Transparency
- MX, SPF/TXT and DMARC DNS record checks
- Ping, NSLookup and traceroute
- Nearby Wi-Fi access-point inventory
- Authorized, bounded SQL injection indicator checks for one supplied GET endpoint
- Investigation cases, saved findings, table-first case explorer, optional relationship graph and HTML report export
- Case evidence vault with compressed immutable snapshots, SHA-256 integrity checks, source metadata and collection timestamps
- Automatic case entity register for domains, IP addresses, URLs and email addresses, with evidence-linked relationships and an activity audit trail
- Dedicated Entity Intelligence workspace with searchable entity and relationship registers, direct evidence provenance drill-down and focused one-hop graph exploration
- Entity verification states (unverified, confirmed, disputed) with investigator notes and review timestamps; relationship verification, manual evidence-backed linking and soft removal
- Duplicate review suggestions for highly similar domain names and email addresses; suggestions never trigger automatic merges
- Reversible same-type entity merges that retain source aliases and evidence, rewire or coalesce relationships, preserve merge audit records and require newer merges to be undone first
- Historical Change Detection timeline comparing successive DNS, subdomain, HTTP header, page-crawl and TLS certificate snapshots
- Added, modified and no-longer-observed event classifications with evidence-linked side-by-side snapshot inspection
- Entity observation counts and supporting-evidence links, including a compatibility backfill for evidence collected before this update
- URL hand-offs between Lookup, the persistent Chromium Browser and SQLi, including page-level actions from saved crawl results
- Native, tabbed Chromium browser with its own persistent OpenWorld profile, bookmarks, history, downloads and find-in-page
- Browser DOM inventory for forms and controls, plus case-pinned word highlighting and linked-URL inspection
- Optional local Tor SOCKS proxy configuration for onion addresses in the native browser
- Background process monitor for OpenWorld jobs, including cooperative cancellation
- Background job execution with bounded I/O and browser worker pools
- SQLite job persistence, progress, cancellation requests, recovery after restart and a live in-app process list
- Requirements and informational version checks

## Run from source

1. Install Python 3.10 or newer.
2. Open the repository root: the folder that directly contains both app_shell.html and main.py. A GitHub ZIP extracts into an outer openworld-main folder; open that inner folder, not its parent.
3. Install dependencies: python -m pip install -r requirements.txt.
4. Run python main.py. The launcher resolves its own folder, so it can also be started from a shortcut or another working directory.
5. The visible Browser uses Qt WebEngine's Chromium engine bundled with PySide6. SQLi form inventory uses a separate, isolated Chromium instance managed by Playwright; on first inspection OpenWorld installs that Chromium runtime if missing. Both in-app browser paths use Chromium, while bounded SQLi probe requests remain isolated from page cookies and browser authentication.

`app_shell.html` is the canonical application shell loaded by Qt. `index.html` is retained as a tiny redirect for older installed launchers that still validate that legacy filename; it is not loaded by the current desktop host.

Job and case databases are stored under the current user's application-data directory (`%LOCALAPPDATA%/OpenWorld` on Windows). The first run copies a legacy `cases.sqlite3` beside the project into this durable location after an SQLite integrity check. The Windows updater also preserves that legacy database before replacing the application folder. Subsequent app updates therefore do not replace or delete case data.

## Case evidence and entity intelligence

## Entity verification and correlation

Automatically extracted entities and relationships start as **Unverified**. Investigators can mark entities and relationships **Confirmed** or **Disputed**, attach notes, and review the timestamp of the last status change. The entity register can be filtered by review state. Status changes, manual links, removals, restores, merges and merge undo operations are recorded in the case activity log.

Possible duplicate pairs are suggestions only. Current similarity suggestions are limited to domain names and email addresses with a high textual similarity and a shared parent-domain grouping. OpenWorld does not merge candidates automatically. Review both entities and their evidence before choosing a merge direction; merges are restricted to the same entity type.

A manual relationship must connect two different, unmerged entities and cite a verified evidence snapshot from the active case. It is created as a manually added, confirmed relationship. Automatically inferred relationships remain unverified until reviewed. Removed relationships are retained as inactive records rather than deleted.

Merging retains the original source entity as an alias, transfers its evidence-observation links to the canonical entity, and re-associates or coalesces evidence-backed relationships. Original evidence and relationship records remain available. The merge audit records the data changes required for an undo. Merges involving the same canonical entity must be undone in reverse order, and a canonical entity that already has aliases cannot be merged away until those prior merges are undone. New observations of a merged alias are associated with its canonical entity.

## Historical change detection

Open **Change history** with an active case selected. OpenWorld compares each new successful DNS, Certificate Transparency subdomain, HTTP header, URL crawl and TLS certificate snapshot against the latest earlier successful comparable snapshot for the same case, source and target. An initial collection establishes a baseline; a second collection is required before differences can be reported. Failed, cancelled, malformed or incomplete collections are skipped as comparison baselines.

The timeline classifies differences as **Newly observed**, **Modified** or **No longer observed**. "No longer observed" is intentionally not labelled as deletion: DNS answers, subdomain sources and response headers can vary or be temporarily unavailable. Crawl comparison reports page-level changes and does not infer that a page has been deleted merely because it was not reached in a later bounded crawl. Each change row links to the previous and current evidence records for side-by-side inspection. Target grouping keeps public query parameters but replaces known sensitive query values with a redaction marker; the timeline also redacts sensitive URL query values in displayed targets.

The TLS Certificate lookup connects to TCP port 443 and validates the certificate chain and hostname using the operating system's trust store. It records the leaf fingerprint, serial number, subject, issuer, validity dates, subject alternative names and negotiated TLS protocol/cipher. Certificates that fail trust or hostname validation are not silently marked verified; the collector reports the connection failure rather than storing a successful snapshot.


Each saved case finding creates an evidence record with a stable reference such as `OW-E12`, source module, target, collection timestamp, content type, original byte length and SHA-256 digest. Evidence snapshots are compressed in SQLite and are not overwritten by later collections. The Case Explorer can inspect a snapshot and verifies its digest against the stored payload. The HTML report includes evidence references, hashes, integrity status, entity inventory and relationships.

OpenWorld currently extracts domains, IP addresses, URLs and email addresses from lookup results and crawled pages. It indexes observations per case and records explicit relationships such as `resolves_to`, `has_subdomain`, `links_to`, `hosted_on`, `uses_nameserver`, `has_mx` and `mentions_email`, each linked to the evidence record that supports it. The entity register is a correlation aid, not identity attribution: automatically extracted relationships should be reviewed against their underlying evidence before drawing conclusions.

The case activity list records case creation, evidence collection and pinned-term changes. Evidence content remains local to the user's computer; this release does not upload case records to a remote service or encrypt the SQLite database.

## Background execution

Network lookups run in a bounded I/O pool. Depth-limited URL crawling runs in a separate, smaller pool so page retrieval does not block DNS and RDAP tasks. Jobs are persisted before execution. On normal application exit, queued/running jobs receive a persistent interruption record and their cancellation events are set; startup never silently requeues them. The app asks whether to resume each task individually or resume all. Resuming replays a task from the beginning, not from a mid-request checkpoint. Individual network operations use explicit timeouts. Cancellation is cooperative: a currently executing operating-system or network call may finish or time out before cancellation is acknowledged.

## Safety and scope

Use the application for public information and systems you own or are explicitly authorized to assess. Collection is passive by default; the app does not attempt credential extraction, authentication bypass or exploitation. Results depend on public registries, DNS resolvers, network configuration and source availability.

## Native browser

The Browser workspace is an OpenWorld-owned Qt WebEngine/Chromium browser, rendered in the central workspace while the left OpenWorld navigation and case panel remain visible. It does not launch the user's default browser and does not use screenshots for page interaction. The Browser toolbar can send the current HTTP(S) page to Lookup or SQLi; Lookup and SQLi can in turn open a URL in this Chromium workspace. It supports multiple tabs, selectable address-bar search engines, bookmarks, history, downloads, find-in-page, zoom, and a live DOM inspector. The search-engine selector supports DuckDuckGo, Google, Bing, Brave and Startpage. The browser settings button immediately left of Go controls same-host filtering, URL sorting, a 50–500 page search limit and optional bounded parallel link search. Enter text in the Search linked pages box in the inspector to search page content across discovered links; when parallel mode is enabled, up to eight pages are loaded concurrently through the browser profile and matching snippets are listed. Browser cookies and storage are held in a dedicated OpenWorld profile, separate from the application shell and the user's everyday browser profiles.

Only the local application shell receives the Python bridge. Remote pages in the native browser use a separate WebEngine profile and do not receive the privileged application bridge. The SQLi Tester still uses Playwright for bounded, isolated form inventory; it no longer displays screenshots.

### Onion addresses and Tor

The native browser can open `.onion` addresses when a Tor client is already running locally and OpenWorld is configured to use its SOCKS proxy. Open **Tor settings**, enable the proxy, and choose the local SOCKS endpoint. A Tor service commonly listens on `127.0.0.1:9050`; Tor Browser commonly uses `127.0.0.1:9150` while Tor Browser is running. Restart OpenWorld after changing the setting.

OpenWorld does not bundle or start Tor. The proxy setting applies to the native Qt WebEngine browser only; Lookup, SQLi automation, crawlers and Python background requests do not use Tor. OpenWorld checks that the local service responds to a SOCKS5 handshake; this still does not prove that Tor has bootstrapped or that traffic is anonymous. Ordinary Chromium through Tor is not equivalent to Tor Browser and does not provide Tor Browser's anti-fingerprinting protections. Do not treat this mode as a guarantee of anonymity. For anonymity-sensitive browsing, use the official Tor Browser.

## SQL injection testing

The SQLi Tester requires an explicit authorization acknowledgement and accepts an HTTP(S) page URL with or without query parameters. Use **Load & inspect** to open the page in its isolated Chromium inspection context and inventory its forms and controls before testing. The page URL can also be sent to the persistent Browser or back to Lookup. The inventory reports form count, method, action, input count, visible and hidden inputs, input type, labels, required/disabled flags and whether a field is eligible for testing. Field values are not read or displayed. It also builds a passive parameter inventory from the current page URL, same-origin links, form actions and same-origin document/XHR/fetch requests observed while the page loads. GET and POST form/request parameter names are listed, including JSON and URL-encoded body keys. Cookie names and custom X-* request-header names are catalogued as inventory-only metadata. Submitted values, cookie values and header values are never retained. Sensitive names such as session, CSRF, password and API-token fields are marked excluded from automatic GET candidates. Same-origin GET candidates can be loaded with neutral placeholder values for review, while POST/body, cookie and header parameters remain inventory-only in this milestone. Discovery itself sends no test variations.

URL query parameters can be tested directly. For a page without query parameters, the user may select up to five visible, named fields from one same-origin GET form. OpenWorld constructs requests with neutral placeholders; it does not reuse the live values typed into the page. POST forms, cross-origin forms, hidden fields, sensitive token/session/password fields and unsupported input types remain inventory-only. No form is submitted by the SQLi scanner. If no query parameters or eligible GET fields are selected, the scan is accepted and performs only a baseline GET request.

Requests are GET-only, bounded by response-size and timeout limits, and do not use cookies or authentication headers. When eligible parameters are selected, the scanner collects a second baseline response before testing and compares status, content type and normalized response content. Common dynamic CSRF/nonce values, JSON token fields, HTML comments and ISO timestamps are normalized; the comparison stores similarity metrics and SHA-256 fingerprints, not response bodies. A baseline must reach at least 96% normalized similarity with matching status and content type to enable boolean-differential conclusions. Unstable or truncated baselines suppress those conclusions rather than treating ordinary page variation as a signal. A parameterized scan plans two baseline GET requests plus up to three initial checks per parameter; only a candidate indicator receives a repeat pass, adding up to three checks for that parameter. Baseline-only inspection still sends one GET. Use a read-only endpoint: an application that performs state changes on GET requests could still have side effects. The scanner does not crawl, bypass access controls, change data, or extract database contents. URLs saved into case labels have query values redacted.

A reported indicator is not proof of exploitability; confirm it manually in a controlled test environment. A scan with no indicators does not establish that the endpoint is secure. Do not include credentials, session identifiers, API keys or other secrets in the URL. Use only endpoints you own or are explicitly authorized to assess.

Potential SQLi indicators receive one bounded repeat check using the same GET variation. Database-error candidates must reproduce the same signature with matching response metadata and normalized content; boolean-differential candidates must reproduce both the true-like and false-like response pattern. Findings are labelled **Verified indicator** or **Inconclusive** and include sample counts. Verification does not prove exploitability. The scanner continues to avoid cookies, authentication, POST submissions, redirects, access-control bypass and database extraction; repeat checks only run for candidates already observed during the initial bounded pass.

## URL lookup and case watchwords

The Lookup field accepts a domain, IP address or full HTTP(S) URL, including a path and all query parameters. OpenWorld splits the URL into scheme, host, port, path and query values. Domain/IP tools use the hostname; HTTP headers and URL crawling use the complete URL. URL crawling follows same-origin HTML links to a maximum depth of three and a maximum of 40 pages. It is GET-only, does not submit forms or use authentication, and does not follow links to other origins. Some sites assign side effects to GET URLs, so crawl only systems you are authorized to inspect.

Each case can store pinned words or phrases. Open the **Pinned words** item in the left sidebar (or use the panel at the top of Case map), select an active case, enter a word or phrase and choose **Pin word**. OpenWorld checks these against the saved HTML source and extracted page text for all crawled pages in that case. Open **Entity Intelligence** to review the case's entities and evidence-backed relations in searchable tables. Select an entity to inspect its supporting snapshots and connected evidence; the graph shows only that entity's direct neighbours, with zoom controls. The entity and relationship tables remain the primary view for large investigations. Adding a new pinned term rechecks existing crawls; matching pages are highlighted in the case page list and on the relationship map. Pinned terms and page HTML remain in the existing case database. Case exports include highlighted matches.

## Updates

For a Git checkout, OpenWorld reads the installed commit from `.git`; a valid `state.json` commit marker is used as a fallback. If neither is available, the installed revision is shown as unknown and the app suppresses the update warning rather than repeatedly reporting a false positive. Windows Setup installations can use **Update now** in the New version tab: the app signals its installed launcher to download and validate the latest repository archive, replace the application folder with rollback protection, and restart.
