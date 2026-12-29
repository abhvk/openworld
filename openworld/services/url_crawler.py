"""Bounded same-origin HTTP(S) page crawler for URL lookups."""

from __future__ import annotations

import ipaddress
import json
import time
from collections import deque
from html.parser import HTMLParser
from threading import Event
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from openworld.services.validation import clean_target

MAX_URL_LENGTH = 4096
MAX_DEPTH = 3
MAX_PAGES = 40
MAX_LINKS_PER_PAGE = 100
MAX_RESPONSE_BYTES = 512 * 1024
MAX_STORED_HTML = 180 * 1024
MAX_TEXT = 16000
REQUEST_TIMEOUT = 10
TOTAL_BUDGET_SECONDS = 150


def normalize_http_url(value: str) -> str:
    """Normalize a host or full URL to a credential-free HTTP(S) URL."""
    if not isinstance(value, str):
        raise ValueError("Enter a domain, IP address, or full HTTP(S) URL.")
    raw = value.strip()
    if not raw or len(raw) > MAX_URL_LENGTH or any(ord(ch) < 32 or ch.isspace() for ch in raw):
        raise ValueError("Enter a valid URL without spaces or control characters (maximum 4096 characters).")
    if raw.startswith("//"):
        raw = "https:" + raw
    elif "://" not in raw:
        try:
            bare_host = clean_target(raw)
            authority = f"[{bare_host}]" if ":" in bare_host else bare_host
            raw = "https://" + authority
        except ValueError:
            raw = "https://" + raw
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("The URL or port is invalid.") from exc
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("Only HTTP and HTTPS URLs are supported.")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("The URL must have a hostname and must not contain credentials.")
    hostname = parsed.hostname.rstrip(".").lower()
    if not hostname:
        raise ValueError("The URL hostname is missing.")
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        if hostname != "localhost":
            hostname = clean_target(hostname)
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("The URL port is outside the valid range.")
    host_part = f"[{hostname}]" if ":" in hostname else hostname
    netloc = host_part + (f":{port}" if port is not None else "")
    # Fragments are browser-only and are not sent to an HTTP server.
    return urlunsplit((scheme, netloc, parsed.path or "/", parsed.query, ""))


def parse_lookup_input(value: str) -> dict:
    """Split a pasted URL into its URL for page tools and host for domain tools."""
    url = normalize_http_url(value)
    parsed = urlsplit(url)
    return {
        "url": url,
        "host": parsed.hostname or "",
        "scheme": parsed.scheme,
        "port": parsed.port,
        "path": parsed.path or "/",
        "query": parsed.query,
    }


def _origin(value: str) -> tuple[str, str, int]:
    parsed = urlsplit(value)
    scheme = parsed.scheme.lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, (parsed.hostname or "").lower(), port


class _SameOriginRedirect(HTTPRedirectHandler):
    def __init__(self, origin: tuple[str, str, int]):
        super().__init__()
        self.origin = origin

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        resolved = urljoin(req.full_url, newurl)
        try:
            if _origin(resolved) != self.origin:
                return None
        except ValueError:
            return None
        return super().redirect_request(req, fp, code, msg, headers, resolved)


class _DocumentParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.text_parts = []
        self.title_parts = []
        self.in_title = False
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = dict(attrs)
        if tag in ("script", "style", "noscript", "svg", "template"):
            self.skip_depth += 1
        if tag == "title":
            self.in_title = True
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("script", "style", "noscript", "svg", "template") and self.skip_depth:
            self.skip_depth -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        value = " ".join(data.split())
        if not value:
            return
        if self.in_title:
            self.title_parts.append(value)
        if not self.skip_depth:
            self.text_parts.append(value)


def _fetch_document(url: str, cancelled: Event, origin: tuple[str, str, int]) -> dict:
    if cancelled.is_set():
        raise RuntimeError("Crawl cancelled.")
    request = Request(
        url,
        headers={
            "User-Agent": "OpenWorld-URL-Crawler/0.5 (+same-origin; depth-limited)",
            "Accept": "text/html,application/xhtml+xml;q=0.9",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    opener = build_opener(_SameOriginRedirect(origin))
    try:
        response = opener.open(request, timeout=REQUEST_TIMEOUT)
    except HTTPError as exc:
        response = exc
    try:
        final_url = normalize_http_url(response.geturl())
        if _origin(final_url) != origin:
            raise RuntimeError("The endpoint redirected outside the starting origin; redirect was not followed.")
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        truncated = len(raw) > MAX_RESPONSE_BYTES
        raw = raw[:MAX_RESPONSE_BYTES]
        headers = response.headers
        content_type = headers.get_content_type() if headers else ""
        charset = headers.get_content_charset() if headers else None
        body = raw.decode(charset or "utf-8", errors="replace")
        return {
            "url": final_url,
            "status": int(response.code),
            "content_type": content_type,
            "body": body,
            "truncated": truncated,
        }
    finally:
        response.close()


def _same_origin_link(base_url: str, href: str, origin: tuple[str, str, int]) -> str | None:
    href = (href or "").strip()
    if not href or href.startswith("#"):
        return None
    candidate = urljoin(base_url, href)
    try:
        candidate = normalize_http_url(candidate)
        if _origin(candidate) != origin:
            return None
    except (ValueError, TypeError):
        return None
    return candidate


def crawl_site(start_url: str, cancelled: Event, report=None, fetcher=None,
               pinned_terms=None, max_depth: int = MAX_DEPTH, max_pages: int = MAX_PAGES) -> str:
    """Crawl same-origin anchors up to depth 3 using bounded GET-only requests."""
    start_url = normalize_http_url(start_url)
    depth_limit = max(0, min(int(max_depth), MAX_DEPTH))
    page_limit = max(1, min(int(max_pages), MAX_PAGES))
    origin = _origin(start_url)
    fetch = fetcher or (lambda url, event: _fetch_document(url, event, origin))
    terms = [str(term).strip() for term in (pinned_terms or []) if str(term).strip()]
    terms = terms[:100]
    queue = deque([(start_url, 0)])
    queued = {start_url}
    visited = set()
    pages = []
    edges = set()
    started = time.monotonic()

    def emit(message: str):
        if report:
            progress = min(95, int(95 * len(pages) / page_limit))
            report(message, progress)

    while queue and len(pages) < page_limit:
        if cancelled.is_set():
            break
        if time.monotonic() - started >= TOTAL_BUDGET_SECONDS:
            emit("Total crawl time budget reached.")
            break
        url, depth = queue.popleft()
        if url in visited:
            continue
        visited.add(url)
        emit(f"Fetching depth {depth}: {url[:220]}")
        try:
            document = fetch(url, cancelled)
            if cancelled.is_set():
                break
            if not isinstance(document, dict):
                raise RuntimeError("Crawler returned an invalid document.")
            page_url = document.get("url") or url
            if _origin(normalize_http_url(page_url)) != origin:
                raise RuntimeError("Cross-origin page response rejected.")
            status = int(document.get("status", 0))
            content_type = str(document.get("content_type") or "")
            body = str(document.get("body") or "")
            if content_type not in ("text/html", "application/xhtml+xml"):
                pages.append({
                    "url": url, "depth": depth, "status": status,
                    "content_type": content_type, "title": "", "text": "",
                    "html": "", "links": [], "truncated": False,
                    "error": "Response was not an HTML document.",
                })
                continue
            parser = _DocumentParser()
            parser.feed(body)
            text = " ".join(parser.text_parts)[:MAX_TEXT]
            links = []
            if depth < depth_limit:
                for href in parser.links:
                    link = _same_origin_link(page_url, href, origin)
                    if link and link != page_url and link not in links:
                        links.append(link)
                    if len(links) >= MAX_LINKS_PER_PAGE:
                        break
                for link in links:
                    edges.add((page_url, link))
                    if link not in queued and len(queued) < page_limit * MAX_LINKS_PER_PAGE:
                        queued.add(link)
                        queue.append((link, depth + 1))
            page = {
                "url": page_url,
                "depth": depth,
                "status": status,
                "content_type": content_type,
                "title": " ".join(parser.title_parts)[:300],
                "text": text,
                "html": body[:MAX_STORED_HTML],
                "links": links,
                "truncated": bool(document.get("truncated") or len(body) > MAX_STORED_HTML),
                "error": "",
            }
            searchable = (page["text"] + " " + page["html"]).casefold()
            page["matches"] = [term for term in terms if term.casefold() in searchable]
            pages.append(page)
        except Exception as exc:
            if cancelled.is_set():
                break
            pages.append({
                "url": url, "depth": depth, "status": 0,
                "content_type": "", "title": "", "text": "",
                "html": "", "links": [], "truncated": False,
                "error": f"{type(exc).__name__}: {exc}"[:500],
            })

    state = "cancelled" if cancelled.is_set() else "completed"
    result = {
        "tool": "OpenWorld URL Crawler",
        "start_url": start_url,
        "origin": f"{origin[0]}://{origin[1]}:{origin[2]}",
        "max_depth": depth_limit,
        "max_pages": page_limit,
        "pages_crawled": len(pages),
        "edges": [[source, target] for source, target in sorted(edges)],
        "pages": pages,
        "status": state,
        "pinned_terms": terms,
        "matched_pages": sum(1 for page in pages if page.get("matches")),
        "limitations": (
            "Only same-origin HTML links were followed. Crawling is GET-only, depth-limited and page-limited. "
            "No forms, scripts, authentication, POST requests, or cross-origin links are followed. "
            "Some GET links may still have application side effects; use only sites you are authorized to inspect."
        ),
    }
    if report:
        report("Crawl cancelled." if cancelled.is_set() else f"Crawl complete: {len(pages)} page(s) visited.", 100)
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))
