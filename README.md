# OpenWorld

A Windows desktop OSINT and network-intelligence workstation built with Python, pywebview, HTML, CSS and JavaScript.

## Current capabilities

- Domain DNS, RDAP registration data, HTTP response headers and full-URL inspection
- Same-origin URL crawling through three link levels, with a 40-page cap and collected HTML
- Case-level pinned words and phrases, retroactive page matching, highlighted HTML/text and map nodes
- IP address RDAP enrichment and reverse lookup
- Passive subdomain discovery through Certificate Transparency
- MX, SPF/TXT and DMARC DNS record checks
- Ping, NSLookup and traceroute
- Nearby Wi-Fi access-point inventory
- Authorized, bounded SQL injection indicator checks for one supplied GET endpoint
- Investigation cases, saved findings, table-first case explorer, optional relationship graph and HTML report export
- Playwright browser with a persistent OpenWorld profile, optional visible Chrome session, and navigation diagnostics
- Browser DOM inventory for forms, inputs, visibility and control metadata, plus active-case pinned-word and linked-URL side panel
- Background process monitor for OpenWorld jobs, including cooperative cancellation
- Background job execution with bounded I/O and browser worker pools
- SQLite job persistence, progress, cancellation requests, recovery after restart and a live in-app process list
- Requirements and informational version checks

## Run from source

1. Install Python 3.10 or newer.
2. Open the repository root: the folder that directly contains both index.html and main.py. A GitHub ZIP extracts into an outer openworld-main folder; open that inner folder, not its parent.
3. Install dependencies: python -m pip install -r requirements.txt.
4. Run python main.py. The launcher resolves its own folder, so it can also be started from a shortcut or another working directory.
5. On first browser use, OpenWorld installs the Playwright Chromium runtime if it is missing. This requires an internet connection.

The application stores job data under the current user's local application-data directory. Case findings continue to use the existing cases.sqlite3 database beside the project, so existing investigations are retained.

## Background execution

Network lookups run in a bounded I/O pool. Depth-limited URL crawling runs in a separate, smaller pool so page retrieval does not block DNS and RDAP tasks. Jobs are persisted before execution. On normal application exit, queued/running jobs receive a persistent interruption record and their cancellation events are set; startup never silently requeues them. The app asks whether to resume each task individually or resume all. Resuming replays a task from the beginning, not from a mid-request checkpoint. Individual network operations use explicit timeouts. Cancellation is cooperative: a currently executing operating-system or network call may finish or time out before cancellation is acknowledged.

## Safety and scope

Use the application for public information and systems you own or are explicitly authorized to assess. Collection is passive by default; the app does not attempt credential extraction, authentication bypass or exploitation. Results depend on public registries, DNS resolvers, network configuration and source availability.

## Browser sessions

The Browser tab uses a dedicated persistent profile under the OpenWorld application data directory. It does not reuse the user's everyday Chrome profile. For pages that require a normal interactive sign-in or verification step, enable **Use visible Chrome window**; OpenWorld prefers installed Google Chrome and falls back to its Playwright Chromium build. Sign in or complete any challenge manually. Cookies and session state in this dedicated profile persist between OpenWorld launches. Sites may still deny automated browser sessions; use **Open externally** when a site blocks Playwright. OpenWorld does not bypass sign-in, rate limits or access checks.

Browser diagnostics show the main document's HTTP status plus selected request failures and page errors. Query values are redacted in displayed network URLs.

## SQL injection testing

The SQLi Tester requires an explicit authorization acknowledgement and accepts an HTTP(S) page URL with or without query parameters. Use **Load & inspect** to open the page in Playwright and inventory its forms and controls before testing. The inventory reports form count, method, action, input count, visible and hidden inputs, input type, labels, required/disabled flags and whether a field is eligible for testing. Field values are not read or displayed.

URL query parameters can be tested directly. For a page without query parameters, the user may select up to five visible, named fields from one same-origin GET form. OpenWorld constructs requests with neutral placeholders; it does not reuse the live values typed into the page. POST forms, cross-origin forms, hidden fields, sensitive token/session/password fields and unsupported input types remain inventory-only. No form is submitted by the SQLi scanner. If no query parameters or eligible GET fields are selected, the scan is accepted and performs only a baseline GET request.

Requests are GET-only, bounded by response-size and timeout limits, and do not use cookies or authentication headers. Use a read-only endpoint: an application that performs state changes on GET requests could still have side effects. The scanner does not crawl, bypass access controls, change data, or extract database contents. URLs saved into case labels have query values redacted.

A reported indicator is not proof of exploitability; confirm it manually in a controlled test environment. A scan with no indicators does not establish that the endpoint is secure. Do not include credentials, session identifiers, API keys or other secrets in the URL. Use only endpoints you own or are explicitly authorized to assess.

## URL lookup and case watchwords

The Lookup field accepts a domain, IP address or full HTTP(S) URL, including a path and all query parameters. OpenWorld splits the URL into scheme, host, port, path and query values. Domain/IP tools use the hostname; HTTP headers and URL crawling use the complete URL. URL crawling follows same-origin HTML links to a maximum depth of three and a maximum of 40 pages. It is GET-only, does not submit forms or use authentication, and does not follow links to other origins. Some sites assign side effects to GET URLs, so crawl only systems you are authorized to inspect.

Each case can store pinned words or phrases. Open the **Pinned words** item in the left sidebar (or use the panel at the top of Case map), select an active case, enter a word or phrase and choose **Pin word**. OpenWorld checks these against the saved HTML source and extracted page text for all crawled pages in that case. Adding a new pinned term rechecks existing crawls; matching pages are highlighted in the case page list and on the relationship map. Pinned terms and page HTML remain in the existing case database. Case exports include highlighted matches.

## Updates

For a Git checkout, OpenWorld reads the installed commit from `.git`; a valid `state.json` commit marker is used as a fallback. If neither is available, the installed revision is shown as unknown and the app suppresses the update warning rather than repeatedly reporting a false positive. Windows Setup installations can use **Update now** in the New version tab: the app signals its installed launcher to download and validate the latest repository archive, replace the application folder with rollback protection, and restart.

