"""Passive parameter discovery for the authorized SQLi workspace.

This module inventories parameter *names and locations* only. Values, cookies and
authorization material are never retained. Discovery performs no HTTP requests.
"""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from openworld.services.url_crawler import normalize_http_url

MAX_ENDPOINTS = 120
MAX_NAMES_PER_ENDPOINT = 80
MAX_LINKS = 200
MAX_BODY_BYTES = 8192

SENSITIVE_NAME = re.compile(
    r"(?:csrf|xsrf|nonce|token|session|password|passwd|secret|authorization|"
    r"(?:^|[_-])auth(?:$|[_-])|api.?key|cookie|captcha|signature|credential)",
    re.I,
)


def _same_origin(left: str, right: str) -> bool:
    try:
        a, b = urlsplit(left), urlsplit(right)
        def origin(value):
            scheme = value.scheme.lower()
            return (
                scheme,
                (value.hostname or "").lower(),
                value.port or (443 if scheme == "https" else 80),
            )
        return origin(a) == origin(b)
    except ValueError:
        return False


def _names_from_url(value: str) -> tuple[list[str], int]:
    try:
        pairs = parse_qsl(urlsplit(value).query, keep_blank_values=True, max_num_fields=200)
    except (TypeError, ValueError):
        return [], 0
    names, sensitive = [], 0
    for name, _value in pairs:
        name = str(name or "").strip()[:120]
        if not name:
            continue
        if SENSITIVE_NAME.search(name):
            sensitive += 1
        if name not in names:
            names.append(name)
    return names[:MAX_NAMES_PER_ENDPOINT], sensitive


def _json_keys(value, depth=0):
    if depth > 4:
        return []
    names = []
    if isinstance(value, dict):
        for key, child in list(value.items())[:100]:
            if isinstance(key, str) and key.strip():
                names.append(key.strip()[:120])
            names.extend(_json_keys(child, depth + 1))
    elif isinstance(value, list):
        for child in value[:40]:
            names.extend(_json_keys(child, depth + 1))
    return names


def _body_parameter_names(content_type: str, body: str) -> list[str]:
    """Extract form/JSON keys without retaining submitted values."""
    body = str(body or "")[:MAX_BODY_BYTES]
    if not body:
        return []
    kind = str(content_type or "").lower()
    names = []
    try:
        if "application/json" in kind:
            names = _json_keys(json.loads(body))
        elif "application/x-www-form-urlencoded" in kind:
            names = [name for name, _value in parse_qsl(body, keep_blank_values=True, max_num_fields=100)]
    except (ValueError, TypeError):
        return []
    return list(dict.fromkeys(
        name[:120] for name in names
        if isinstance(name, str) and name.strip()
    ))[:MAX_NAMES_PER_ENDPOINT]


def observed_request_metadata(
    raw_url: str,
    method: str,
    content_type: str = "",
    body: str = "",
    scope_url: str = "",
    header_names: list | None = None,
) -> dict | None:
    """Return a same-origin request descriptor containing names, never values."""
    try:
        url = normalize_http_url(str(raw_url or ""))
        scope = normalize_http_url(str(scope_url or ""))
        if not _same_origin(scope, url):
            return None
        parts = urlsplit(url)
    except (ValueError, TypeError):
        return None
    endpoint = urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))
    query_names, sensitive_query_count = _names_from_url(url)
    body_names = _body_parameter_names(content_type, body)
    sensitive_body_count = sum(1 for name in body_names if SENSITIVE_NAME.search(name))
    return {
        "method": str(method or "GET").upper()[:12],
        "endpoint": endpoint,
        "query_parameters": query_names,
        "body_parameters": body_names,
        "header_parameters": list(dict.fromkeys(
            str(name).strip()[:120] for name in (header_names or [])
            if isinstance(name, str) and name.lower().startswith("x-")
        ))[:MAX_NAMES_PER_ENDPOINT],
        "sensitive_count": sensitive_query_count + sensitive_body_count,
    }


def build_parameter_inventory(
    page_url: str,
    links: list | None = None,
    forms: list | None = None,
    observed_requests: list | None = None,
    cookie_names: list | None = None,
) -> list[dict]:
    """Build a bounded, deduplicated inventory from DOM and observed same-origin requests."""
    try:
        page = normalize_http_url(str(page_url or ""))
    except (ValueError, TypeError):
        return []

    entries: dict[tuple[str, str], dict] = {}

    def add(source, method, raw_endpoint, names, sensitive_count=0, form_index=None, eligible_fields=None, query_names=None):
        try:
            endpoint_url = normalize_http_url(str(raw_endpoint or page))
            if not _same_origin(page, endpoint_url):
                return
            parts = urlsplit(endpoint_url)
        except (ValueError, TypeError):
            return
        endpoint = urlunsplit((parts.scheme, parts.netloc, parts.path or "/", "", ""))
        verb = str(method or "GET").upper()[:12]
        key = (verb, endpoint)
        item = entries.get(key)
        if item is None:
            if len(entries) >= MAX_ENDPOINTS:
                return
            item = {
                "method": verb,
                "endpoint": endpoint,
                "sources": [],
                "parameters": [],
                "query_parameters": [],
                "sensitive_count": 0,
                "eligible_fields": [],
            }
            entries[key] = item
        if source not in item["sources"]:
            item["sources"].append(source)
        item["sensitive_count"] += max(0, int(sensitive_count or 0))
        for name in names or []:
            value = str(name or "").strip()[:120]
            if not value:
                continue
            existing = next((p for p in item["parameters"] if p["name"] == value), None)
            if existing is None and len(item["parameters"]) < MAX_NAMES_PER_ENDPOINT:
                item["parameters"].append({
                    "name": value,
                    "sensitive": bool(SENSITIVE_NAME.search(value)),
                })
        for name in query_names or []:
            value = str(name or "").strip()[:120]
            if value and not SENSITIVE_NAME.search(value) and value not in item["query_parameters"]:
                item["query_parameters"].append(value)
        if form_index is not None:
            item["eligible_fields"].extend(
                field for field in (eligible_fields or [])
                if field not in item["eligible_fields"]
            )

    # Cookie names are metadata only; cookie values are never inspected or retained.
    safe_cookie_names = [str(name).strip()[:120] for name in (cookie_names or []) if str(name).strip()]
    if safe_cookie_names:
        add("Cookie", "COOKIE", page, safe_cookie_names,
            sum(1 for name in safe_cookie_names if SENSITIVE_NAME.search(name)))

    # Current page URL query parameters.
    page_names, page_sensitive = _names_from_url(page)
    if page_names:
        add("Page URL", "GET", page, page_names, page_sensitive, query_names=page_names)

    # Same-origin links, with URL values discarded immediately.
    for link in (links or [])[:MAX_LINKS]:
        raw = link.get("href") if isinstance(link, dict) else link
        try:
            href = normalize_http_url(str(raw or ""))
            if not _same_origin(page, href):
                continue
        except (ValueError, TypeError):
            continue
        names, sensitive = _names_from_url(href)
        if names:
            add("Link", "GET", href, names, sensitive, query_names=names)

    # Form action query keys and control names. Only existing safe GET fields are eligible.
    for form in (forms or [])[:60]:
        if not isinstance(form, dict):
            continue
        method = str(form.get("method") or "GET").upper()
        action = form.get("action") or page
        action_names, action_sensitive = _names_from_url(str(action))
        fields = [
            field for field in (form.get("fields") or [])[:120]
            if isinstance(field, dict) and str(field.get("name") or "").strip()
        ]
        names = action_names + [str(field.get("name")).strip()[:120] for field in fields]
        eligible = [
            {"form_index": form.get("index"), "field_index": field.get("field_index")}
            for field in fields if field.get("testable")
        ]
        add(
            "Form",
            method,
            action,
            names,
            action_sensitive + sum(1 for field in fields if SENSITIVE_NAME.search(str(field.get("name") or ""))),
            form.get("index"),
            eligible,
            query_names=action_names,
        )

    # Requests observed during this page session, including XHR/fetch API traffic.
    for request in (observed_requests or [])[:240]:
        if not isinstance(request, dict):
            continue
        endpoint = request.get("endpoint") or ""
        names = list(request.get("query_parameters") or []) + list(request.get("body_parameters") or [])
        if request.get("header_parameters"):
            add("Observed header", "HEADER", endpoint, request["header_parameters"],
                sum(1 for name in request["header_parameters"] if SENSITIVE_NAME.search(str(name))))
        if names:
            add(
                "Observed request",
                request.get("method"),
                endpoint,
                names,
                request.get("sensitive_count", 0),
                query_names=request.get("query_parameters") or [],
            )

    result = []
    for item in entries.values():
        names = item["parameters"]
        safe_query_names = list(item["query_parameters"])
        # Only GET query parameters can be handed to the existing GET-only scanner.
        candidate_url = ""
        if item["method"] == "GET" and safe_query_names:
            parts = urlsplit(item["endpoint"])
            candidate_url = urlunsplit((
                parts.scheme,
                parts.netloc,
                parts.path or "/",
                urlencode([(name, "OpenWorldProbe") for name in safe_query_names]),
                "",
            ))
        has_safe_form_fields = bool(item["eligible_fields"])
        eligible = bool(item["method"] == "GET" and (safe_query_names or has_safe_form_fields))
        if item["method"] != "GET":
            reason = "Inventory only · active scanner currently supports GET."
        elif item["sensitive_count"] and not safe_query_names and not has_safe_form_fields:
            reason = "Sensitive parameters excluded."
        elif eligible:
            reason = "Eligible GET input · discovery did not send test requests."
        else:
            reason = "No eligible parameters identified."
        result.append({
            "method": item["method"],
            "endpoint": item["endpoint"],
            "sources": item["sources"],
            "parameters": names,
            "parameter_count": len(names),
            "sensitive_count": item["sensitive_count"],
            "eligible": eligible,
            "reason": reason,
            "candidate_url": candidate_url,
            "eligible_fields": item["eligible_fields"],
        })
    result.sort(key=lambda row: (
        not row["eligible"],
        row["method"],
        row["endpoint"],
    ))
    return result
