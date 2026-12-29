"""Bounded, non-destructive SQL injection indicators for authorized endpoint testing."""

from __future__ import annotations

import difflib
import ipaddress
import json
import re
import urllib.error
import urllib.request
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from threading import Event

from openworld.services.validation import clean_target

MAX_URL_LENGTH = 2048
MAX_PARAMETERS = 5
MAX_RESPONSE_BYTES = 512 * 1024
_SENSITIVE_PARAMETER = re.compile(
    r"(?:csrf|xsrf|nonce|token|session|password|passwd|secret|authorization|(?:^|[_-])auth(?:$|[_-])|api.?key|cookie|captcha|signature)",
    re.I,
)
REQUEST_TIMEOUT = 7

_ERROR_PATTERNS = (
    ("MySQL", re.compile(r"SQL syntax.*MySQL|mysql_fetch_|mysqli?_", re.I)),
    ("PostgreSQL", re.compile(r"PostgreSQL.*ERROR|pg_query\(\)|unterminated quoted string", re.I)),
    ("Microsoft SQL Server", re.compile(r"Unclosed quotation mark|SQL Server.*Driver|ODBC SQL Server", re.I)),
    ("SQLite", re.compile(r"SQLite/JDBCDriver|sqlite3?\.OperationalError|near .{1,40}: syntax error", re.I)),
    ("Oracle", re.compile(r"ORA-\d{5}|Oracle.*error", re.I)),
    ("Generic SQL", re.compile(r"SQL syntax error|database query failed|SQLSTATE\[", re.I)),
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_scan_url(value: str) -> str:
    """Validate one HTTP(S) page or GET endpoint; a page with no query is valid for inspection."""

    if not isinstance(value, str):
        raise ValueError("Enter the full HTTP(S) endpoint URL, including query parameters.")
    value = value.strip()
    if not value or len(value) > MAX_URL_LENGTH or any(ord(char) < 32 or char.isspace() for char in value):
        raise ValueError("Enter a valid endpoint URL without spaces or control characters (maximum 2048 characters).")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("The endpoint URL or port is invalid.") from exc
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("Only HTTP and HTTPS endpoint URLs are supported.")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("The endpoint must have a hostname and must not contain credentials.")
    if parsed.fragment:
        raise ValueError("Remove the URL fragment; it is not sent to the server.")
    try:
        host = parsed.hostname
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if host.lower() != "localhost":
                clean_target(host)
    except ValueError as exc:
        raise ValueError("The endpoint hostname is invalid.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("The endpoint port is outside the valid range.")
    parameters = parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=MAX_PARAMETERS + 1) if parsed.query else []
    if len(parameters) > MAX_PARAMETERS:
        raise ValueError(f"For safety, a single scan can test at most {MAX_PARAMETERS} query parameters.")
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, parsed.path or "/", parsed.query, ""))


def redact_url(url: str) -> str:
    """Mask query values before a URL is displayed or saved as a case label."""
    parsed = urlsplit(url)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path,
                       urlencode([(key, "[redacted]") for key, _ in pairs]), ""))


def _replace_parameter(url: str, index: int, value: str) -> str:
    parsed = urlsplit(url)
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    key, _ = pairs[index]
    pairs[index] = (key, value)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(pairs), ""))


def _fetch(url: str, cancelled: Event) -> dict:
    if cancelled.is_set():
        raise RuntimeError("Scan cancelled.")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "OpenWorld-SQLi-Tester/0.4",
            "Accept": "text/html,application/json,text/plain;q=0.9,*/*;q=0.5",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        response = opener.open(request, timeout=REQUEST_TIMEOUT)
    except urllib.error.HTTPError as exc:
        response = exc
    try:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        truncated = len(raw) > MAX_RESPONSE_BYTES
        raw = raw[:MAX_RESPONSE_BYTES]
        charset = response.headers.get_content_charset() if response.headers else None
        return {
            "status": int(response.code),
            "body": raw.decode(charset or "utf-8", errors="replace"),
            "truncated": truncated,
        }
    finally:
        response.close()


def _error_signatures(body: str) -> set[str]:
    return {name for name, pattern in _ERROR_PATTERNS if pattern.search(body or "")}


def _similarity(left: str, right: str) -> float:
    return difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()


def _boolean_signal(baseline: dict, true_response: dict, false_response: dict) -> tuple[bool, float, float]:
    """Require the true condition to resemble baseline and false condition to differ materially."""
    if not (baseline["status"] == true_response["status"] == false_response["status"]):
        return False, 0.0, 0.0
    original = baseline["body"]
    if len(original) < 32:
        return False, 0.0, 0.0
    true_ratio = _similarity(original, true_response["body"])
    false_ratio = _similarity(original, false_response["body"])
    return true_ratio >= 0.96 and false_ratio <= 0.82, true_ratio, false_ratio


def scan_sql_injection(
    url: str,
    cancelled: Event,
    report=None,
    fetcher=None,
    parameter_indexes: list[int] | None = None,
) -> str:
    """Run bounded, non-destructive GET checks; an unparameterized page receives baseline-only inspection."""
    url = validate_scan_url(url)
    fetch = fetcher or _fetch

    def emit(message: str, progress: int):
        if report:
            report(message, progress)

    parsed = urlsplit(url)
    parameters = parse_qsl(parsed.query, keep_blank_values=True)
    if parameter_indexes is None:
        test_indices = [
            index for index, (name, _) in enumerate(parameters)
            if not _SENSITIVE_PARAMETER.search(name)
        ][:MAX_PARAMETERS]
        skipped = [
            re.sub(r"[^A-Za-z0-9_.-]", "_", name)[:64]
            for name, _ in parameters if _SENSITIVE_PARAMETER.search(name)
        ]
    else:
        skipped = []
        test_indices = []
        for raw_index in parameter_indexes:
            index = int(raw_index)
            if index < 0 or index >= len(parameters):
                raise ValueError("A selected form parameter is no longer present in the test URL.")
            if index not in test_indices:
                test_indices.append(index)
        if len(test_indices) > MAX_PARAMETERS:
            raise ValueError(f"For safety, a single scan can test at most {MAX_PARAMETERS} parameters.")

    emit("Sending baseline GET request (no cookies or authentication headers).", 4)
    baseline = fetch(url, cancelled)
    emit(
        f"Baseline GET returned HTTP {baseline['status']} · {len(baseline['body'])} response characters.",
        7,
    )
    baseline_errors = _error_signatures(baseline["body"])
    findings = []
    observations = []
    if skipped:
        observations.append(
            "Sensitive parameter names were excluded from probes: " + ", ".join(skipped[:5]) + "."
        )
    tested = len(test_indices)
    completed = 0
    emit(f"Baseline received HTTP {baseline['status']}. Testing {tested} selected parameter(s).", 8)
    if not tested:
        observations.append(
            "The page was loaded successfully, but no query parameters or eligible GET-form fields were selected. "
            "This was a baseline-only inspection; no injection variations were sent."
        )

    for ordinal, index in enumerate(test_indices):
        name, value = parameters[index]
        if cancelled.is_set():
            break
        safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", name)[:64] or f"parameter_{index + 1}"
        emit(f"Testing parameter {ordinal + 1}/{tested}: {safe_name}", 10 + int(84 * ordinal / max(1, tested)))

        quote_response = None
        try:
            quote_response = fetch(_replace_parameter(url, index, value + "'"), cancelled)
        except Exception as exc:
            observations.append(f"{safe_name}: quote variation could not be completed ({type(exc).__name__}).")
        if quote_response:
            emit(f"{safe_name}: quote variation returned HTTP {quote_response['status']}.",
                 12 + int(78 * ordinal / max(1, tested)))
            new_errors = _error_signatures(quote_response["body"]) - baseline_errors
            if new_errors:
                db_name = ", ".join(sorted(new_errors))
                findings.append({
                    "parameter": safe_name,
                    "type": "Database error disclosure",
                    "severity": "Medium",
                    "confidence": "High",
                    "evidence": f"A database error signature ({db_name}) appeared only after a quote variation.",
                })
            elif quote_response["status"] >= 500 and baseline["status"] < 500:
                observations.append(
                    f"{safe_name}: quote variation changed HTTP status from "
                    f"{baseline['status']} to {quote_response['status']}; this alone is inconclusive."
                )

        if cancelled.is_set():
            break
        numeric = bool(re.fullmatch(r"\s*-?\d+(?:\.\d+)?\s*", value))
        if numeric:
            true_value, false_value = value + " AND 1=1", value + " AND 1=2"
        else:
            true_value = value + "' AND '1'='1"
            false_value = value + "' AND '1'='2"
        try:
            true_response = fetch(_replace_parameter(url, index, true_value), cancelled)
            emit(f"{safe_name}: true-condition variation returned HTTP {true_response['status']}.",
                 14 + int(78 * ordinal / max(1, tested)))
            if cancelled.is_set():
                break
            false_response = fetch(_replace_parameter(url, index, false_value), cancelled)
            emit(f"{safe_name}: false-condition variation returned HTTP {false_response['status']}.",
                 16 + int(78 * ordinal / max(1, tested)))
        except Exception as exc:
            observations.append(f"{safe_name}: boolean comparison could not be completed ({type(exc).__name__}).")
            completed += 1
            continue

        signal, true_ratio, false_ratio = _boolean_signal(baseline, true_response, false_response)
        if signal:
            findings.append({
                "parameter": safe_name,
                "type": "Boolean response differential",
                "severity": "Medium",
                "confidence": "Medium",
                "evidence": (
                    f"True-condition response similarity to baseline: {true_ratio:.0%}; "
                    f"false-condition similarity: {false_ratio:.0%}."
                ),
            })
        elif true_response["status"] != baseline["status"] or false_response["status"] != baseline["status"]:
            observations.append(f"{safe_name}: boolean variations changed HTTP status; no SQL injection conclusion was made.")
        completed += 1

    state = "cancelled" if cancelled.is_set() else ("potential_indicators" if findings else "no_indicators")
    if not findings and not observations and not cancelled.is_set():
        observations.append("No SQL injection indicators were observed in the tested parameters.")
    emit("Scan cancelled." if cancelled.is_set() else "Endpoint checks completed.", 100 if not cancelled.is_set() else 95)

    result = {
        "tool": "OpenWorld SQL Injection Tester",
        "target": redact_url(url),
        "method": "GET",
        "status": state,
        "parameters_tested": completed,
        "requests_planned_max": 1 + 3 * tested,
        "findings": findings,
        "observations": observations,
        "limitations": (
            "This bounded check tests only supplied URL query parameters or explicitly selected same-origin GET-form fields. "
            "It inventories form metadata separately and does not submit POST forms, use cookies or authentication, "
            "bypass access controls, or extract database data. If no parameters are selected, it sends only a baseline GET request. "
            "No indicators does not prove the endpoint is secure; verify findings manually in an authorized "
            "test environment and review application/database logs."
        ),
    }
    return json.dumps(result, ensure_ascii=False, indent=2)
