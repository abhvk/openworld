"""Bounded, non-destructive SQL injection indicators for authorized endpoint testing."""

from __future__ import annotations

import difflib
import hashlib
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
BASELINE_STABILITY_THRESHOLD = 0.96
_TIMESTAMP_VALUE = re.compile(
    r"(?<!\d)20\d{2}-\d{2}-\d{2}(?:[T ][0-2]\d:[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-][0-2]\d:?\d{2})?)?(?!\d)"
)
_VOLATILE_VALUE = re.compile(
    r"""(?ix)(["']?(?:csrf(?:[_-]?token)?|xsrf(?:[_-]?token)?|nonce|session(?:_?id)?|request_?id|trace_?id|correlation_?id|authenticity_?token)["']?\s*(?:=|:)\s*["'])[^"']*(["'])"""
)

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
        headers = response.headers
        charset = headers.get_content_charset() if headers else None
        return {
            "status": int(response.code),
            "body": raw.decode(charset or "utf-8", errors="replace"),
            "content_type": headers.get_content_type() if headers else "",
            "truncated": truncated,
        }
    finally:
        response.close()


def _error_signatures(body: str) -> set[str]:
    return {name for name, pattern in _ERROR_PATTERNS if pattern.search(body or "")}


def _normalise_response_body(body: str, content_type: str = "") -> str:
    """Normalize common response volatility without dropping application content."""
    text = str(body or "")
    if "json" in str(content_type or "").lower():
        try:
            parsed = json.loads(text)

            def clean(value, key=""):
                if key and _SENSITIVE_PARAMETER.search(key):
                    return "<dynamic>"
                if isinstance(value, dict):
                    return {name: clean(child, str(name)) for name, child in value.items()}
                if isinstance(value, list):
                    return [clean(child) for child in value]
                if isinstance(value, str):
                    return _TIMESTAMP_VALUE.sub("<timestamp>", value)
                return value

            return json.dumps(clean(parsed), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            pass

    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(
        r"""(?ix)(<[^>]+?\bname\s*=\s*["'](?:csrf(?:[_-]?token)?|xsrf(?:[_-]?token)?|nonce|session(?:_?id)?|authenticity_?token)["'][^>]*?\bvalue\s*=\s*["'])[^"']*(["'])""",
        r"\1<dynamic>\2",
        text,
    )
    text = _VOLATILE_VALUE.sub(r"\1<dynamic>\2", text)
    text = _TIMESTAMP_VALUE.sub("<timestamp>", text)
    return " ".join(text.split())


def _response_comparison(reference: dict, candidate: dict) -> dict:
    """Compare response metadata and normalized body without retaining response text."""
    left = _normalise_response_body(reference.get("body", ""), reference.get("content_type", ""))
    right = _normalise_response_body(candidate.get("body", ""), candidate.get("content_type", ""))
    left_type = str(reference.get("content_type") or "").split(";", 1)[0].strip().lower()
    right_type = str(candidate.get("content_type") or "").split(";", 1)[0].strip().lower()
    return {
        "status_match": int(reference.get("status", 0)) == int(candidate.get("status", 0)),
        "content_type_match": left_type == right_type,
        "similarity": _similarity(left, right),
        "normalized_equal": left == right,
        "length_delta": abs(len(left) - len(right)),
        "reference_sha256": hashlib.sha256(left.encode("utf-8", errors="replace")).hexdigest(),
        "candidate_sha256": hashlib.sha256(right.encode("utf-8", errors="replace")).hexdigest(),
        "complete": not bool(reference.get("truncated") or candidate.get("truncated")),
    }


def _baseline_stability(first: dict, repeat: dict) -> dict:
    comparison = _response_comparison(first, repeat)
    stable = (
        comparison["complete"]
        and comparison["status_match"]
        and comparison["content_type_match"]
        and comparison["similarity"] >= BASELINE_STABILITY_THRESHOLD
    )
    return {**comparison, "stable": stable}


def _similarity(left: str, right: str) -> float:
    return difflib.SequenceMatcher(None, left, right, autojunk=False).ratio()


def _boolean_signal(baseline: dict, true_response: dict, false_response: dict) -> tuple[bool, float, float]:
    """Require the true condition to resemble baseline and false condition to differ materially."""
    baseline_type = str(baseline.get("content_type") or "").split(";", 1)[0].strip().lower()
    if not (
        baseline.get("status") == true_response.get("status") == false_response.get("status")
        and baseline_type == str(true_response.get("content_type") or "").split(";", 1)[0].strip().lower()
        and baseline_type == str(false_response.get("content_type") or "").split(";", 1)[0].strip().lower()
        and not baseline.get("truncated")
        and not true_response.get("truncated")
        and not false_response.get("truncated")
    ):
        return False, 0.0, 0.0
    original = _normalise_response_body(baseline.get("body", ""), baseline.get("content_type", ""))
    true_body = _normalise_response_body(true_response.get("body", ""), true_response.get("content_type", ""))
    false_body = _normalise_response_body(false_response.get("body", ""), false_response.get("content_type", ""))
    if len(original) < 32:
        return False, 0.0, 0.0
    true_ratio = _similarity(original, true_body)
    false_ratio = _similarity(original, false_body)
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
    request_count = 0
    verification_request_budget = 0

    def send(target):
        nonlocal request_count
        request_count += 1
        return fetch(target, cancelled)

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

    tested = len(test_indices)
    emit("Sending baseline GET request (no cookies or authentication headers).", 4)
    baseline = send(url)
    emit(
        f"Baseline GET returned HTTP {baseline['status']} · {len(baseline['body'])} response characters.",
        6,
    )
    findings = []
    observations = []
    comparisons = []
    baseline_repeat = None
    baseline_comparison = None
    if tested and not cancelled.is_set():
        emit("Collecting a second baseline to check response stability.", 8)
        try:
            baseline_repeat = send(url)
            baseline_comparison = _baseline_stability(baseline, baseline_repeat)
            if baseline_comparison["stable"]:
                emit(
                    f"Baseline is stable · normalized similarity {baseline_comparison['similarity']:.0%}.",
                    10,
                )
            else:
                observations.append(
                    "Baseline responses were not sufficiently stable after normalization "
                    f"(similarity {baseline_comparison['similarity']:.0%}); boolean-differential "
                    "conclusions will be suppressed."
                )
        except Exception as exc:
            observations.append(
                "The repeat baseline could not be collected (" + type(exc).__name__ +
                "); boolean-differential conclusions will be suppressed."
            )
    baseline_responses = [baseline] + ([baseline_repeat] if baseline_repeat else [])
    baseline_errors = set().union(*(
        _error_signatures(item.get("body", "")) for item in baseline_responses
    ))
    baseline_stable = bool(baseline_comparison and baseline_comparison.get("stable"))
    if skipped:
        observations.append(
            "Sensitive parameter names were excluded from probes: " + ", ".join(skipped[:5]) + "."
        )
    completed = 0
    emit(f"Baseline received HTTP {baseline['status']}. Testing {tested} selected parameter(s).", 11)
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
            quote_response = send(_replace_parameter(url, index, value + "'"))
        except Exception as exc:
            observations.append(f"{safe_name}: quote variation could not be completed ({type(exc).__name__}).")
        if quote_response:
            emit(f"{safe_name}: quote variation returned HTTP {quote_response['status']}.",
                 12 + int(78 * ordinal / max(1, tested)))
            quote_comparison = _response_comparison(baseline, quote_response)
            new_errors = _error_signatures(quote_response["body"]) - baseline_errors
            if new_errors and quote_comparison["complete"]:
                db_name = ", ".join(sorted(new_errors))
                verification_request_budget += 1
                verification_state = "inconclusive"
                verification_similarity = None
                verification_repeat_hash = None
                verification_samples = 1
                repeated_errors = set()
                try:
                    quote_repeat = send(_replace_parameter(url, index, value + "'"))
                    verification_samples = 2
                    repeat_comparison = _response_comparison(quote_response, quote_repeat)
                    repeated_errors = _error_signatures(quote_repeat.get("body", "")) - baseline_errors
                    verification_similarity = repeat_comparison["similarity"]
                    verification_repeat_hash = repeat_comparison["candidate_sha256"]
                    corroborated = (
                        baseline_stable
                        and repeat_comparison["complete"]
                        and repeat_comparison["status_match"]
                        and repeat_comparison["content_type_match"]
                        and verification_similarity >= BASELINE_STABILITY_THRESHOLD
                        and bool(new_errors.intersection(repeated_errors))
                    )
                    if corroborated:
                        verification_state = "verified_indicator"
                    else:
                        observations.append(
                            f"{safe_name}: database error signature did not reproduce consistently; "
                            "the candidate remains inconclusive."
                        )
                except Exception as exc:
                    observations.append(
                        f"{safe_name}: database error repeat check could not be completed "
                        f"({type(exc).__name__}); the candidate remains inconclusive."
                    )
                findings.append({
                    "parameter": safe_name,
                    "type": "Database error disclosure",
                    "severity": "Medium",
                    "confidence": "Medium" if verification_state == "verified_indicator" else "Low",
                    "evidence": (
                        f"A database error signature ({db_name}) appeared in both quote-variation "
                        "responses; this is a repeatable indicator, not proof of exploitable SQL injection."
                        if verification_state == "verified_indicator" else
                        f"A database error signature ({db_name}) appeared once or did not meet repeat "
                        "consistency checks; manual verification is required."
                    ),
                    "verification": {
                        "state": verification_state,
                        "samples": verification_samples,
                        "baseline_stable": baseline_stable,
                        "matching_signatures": sorted(new_errors.intersection(repeated_errors)),
                        "normalized_similarity": verification_similarity,
                        "repeat_sha256": verification_repeat_hash,
                    },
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
            true_response = send(_replace_parameter(url, index, true_value))
            emit(f"{safe_name}: true-condition variation returned HTTP {true_response['status']}.",
                 14 + int(78 * ordinal / max(1, tested)))
            if cancelled.is_set():
                break
            false_response = send(_replace_parameter(url, index, false_value))
            emit(f"{safe_name}: false-condition variation returned HTTP {false_response['status']}.",
                 16 + int(78 * ordinal / max(1, tested)))
        except Exception as exc:
            observations.append(f"{safe_name}: boolean comparison could not be completed ({type(exc).__name__}).")
            completed += 1
            continue

        quote_comparison = _response_comparison(baseline, quote_response) if quote_response else None
        true_comparison = _response_comparison(baseline, true_response)
        false_comparison = _response_comparison(baseline, false_response)
        comparisons.append({
            "parameter": safe_name,
            "baseline_stable": baseline_stable,
            "baseline_similarity": baseline_comparison["similarity"] if baseline_comparison else None,
            "quote_similarity": quote_comparison["similarity"] if quote_comparison else None,
            "true_similarity": true_comparison["similarity"],
            "false_similarity": false_comparison["similarity"],
            "quote_status_match": quote_comparison["status_match"] if quote_comparison else None,
            "true_status_match": true_comparison["status_match"],
            "false_status_match": false_comparison["status_match"],
            "content_type_match": (
                true_comparison["content_type_match"] and false_comparison["content_type_match"]
            ),
            "responses_complete": (
                true_comparison["complete"] and false_comparison["complete"]
                and (quote_comparison["complete"] if quote_comparison else True)
            ),
        })
        signal, true_ratio, false_ratio = _boolean_signal(baseline, true_response, false_response)
        signal = bool(signal and baseline_stable)
        if signal:
            verification_request_budget += 2
            repeated_true = None
            repeated_false = None
            repeat_true_ratio = 0.0
            repeat_false_ratio = 0.0
            true_repeat_similarity = None
            false_repeat_similarity = None
            verification_state = "inconclusive"
            try:
                repeated_true = send(_replace_parameter(url, index, true_value))
                if not cancelled.is_set():
                    repeated_false = send(_replace_parameter(url, index, false_value))
            except Exception as exc:
                observations.append(
                    f"{safe_name}: boolean indicator repeat check could not be completed "
                    f"({type(exc).__name__}); the candidate remains inconclusive."
                )
            if repeated_true is not None and repeated_false is not None:
                repeat_signal, repeat_true_ratio, repeat_false_ratio = _boolean_signal(
                    baseline, repeated_true, repeated_false
                )
                true_consistency = _response_comparison(true_response, repeated_true)
                false_consistency = _response_comparison(false_response, repeated_false)
                true_repeat_similarity = true_consistency["similarity"]
                false_repeat_similarity = false_consistency["similarity"]
                corroborated = (
                    baseline_stable
                    and repeat_signal
                    and true_consistency["complete"]
                    and false_consistency["complete"]
                    and true_consistency["status_match"]
                    and false_consistency["status_match"]
                    and true_consistency["content_type_match"]
                    and false_consistency["content_type_match"]
                    and true_repeat_similarity >= BASELINE_STABILITY_THRESHOLD
                    and false_repeat_similarity >= BASELINE_STABILITY_THRESHOLD
                )
                if corroborated:
                    verification_state = "verified_indicator"
                else:
                    observations.append(
                        f"{safe_name}: the boolean response differential did not reproduce consistently; "
                        "the candidate remains inconclusive."
                    )
            findings.append({
                "parameter": safe_name,
                "type": "Boolean response differential",
                "severity": "Medium",
                "confidence": "Medium" if verification_state == "verified_indicator" else "Low",
                "evidence": (
                    f"Initial true/false similarities were {true_ratio:.0%}/{false_ratio:.0%}; "
                    f"repeat similarities were {repeat_true_ratio:.0%}/{repeat_false_ratio:.0%}. "
                    + (
                        "The response pattern reproduced; this remains an indicator, not proof of exploitability."
                        if verification_state == "verified_indicator" else
                        "The repeat did not corroborate the first pair; manual verification is required."
                    )
                ),
                "verification": {
                    "state": verification_state,
                    "samples": 2 + int(repeated_true is not None) + int(repeated_false is not None),
                    "corroborating_pairs": 2 if repeated_true is not None and repeated_false is not None else 1,
                    "baseline_stable": baseline_stable,
                    "repeat_true_similarity": repeat_true_ratio if repeated_true is not None and repeated_false is not None else None,
                    "repeat_false_similarity": repeat_false_ratio if repeated_true is not None and repeated_false is not None else None,
                    "true_repeat_similarity": true_repeat_similarity,
                    "false_repeat_similarity": false_repeat_similarity,
                },
            })
        elif not baseline_stable:
            observations.append(
                f"{safe_name}: baseline instability prevented a reliable boolean-differential conclusion."
            )
        elif true_response["status"] != baseline["status"] or false_response["status"] != baseline["status"]:
            observations.append(f"{safe_name}: boolean variations changed HTTP status; no SQL injection conclusion was made.")
        elif not true_comparison["complete"] or not false_comparison["complete"]:
            observations.append(f"{safe_name}: truncated response; boolean-differential conclusion suppressed.")
        elif not true_comparison["content_type_match"] or not false_comparison["content_type_match"]:
            observations.append(f"{safe_name}: response content type changed; boolean-differential conclusion suppressed.")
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
        "requests_planned_max": (2 if tested else 1) + 3 * tested + verification_request_budget,
        "requests_sent": request_count,
        "baseline": {
            "samples": len(baseline_responses),
            "stable": baseline_stable if tested else None,
            "similarity": baseline_comparison["similarity"] if baseline_comparison else None,
            "status_match": baseline_comparison["status_match"] if baseline_comparison else None,
            "content_type_match": baseline_comparison["content_type_match"] if baseline_comparison else None,
            "normalized_sha256": (
                baseline_comparison["reference_sha256"] if baseline_comparison else
                hashlib.sha256(_normalise_response_body(
                    baseline.get("body", ""), baseline.get("content_type", "")
                ).encode("utf-8", errors="replace")).hexdigest()
            ),
        },
        "comparisons": comparisons,
        "findings": findings,
        "observations": observations,
        "limitations": (
            "This bounded check tests only supplied URL query parameters or explicitly selected same-origin GET-form fields. "
            "It inventories form metadata separately and does not submit POST forms, use cookies or authentication, "
            "bypass access controls, or extract database data. If no parameters are selected, it sends only a baseline GET request. "
            "Potential indicators are repeated once using the same bounded GET variations; a repeatable indicator is not "
            "proof of exploitability. Inconclusive repeats are shown with low confidence. No indicators does not prove "
            "the endpoint is secure; verify findings manually in an authorized test environment and review "
            "application/database logs."
        ),
    }
    return json.dumps(result, ensure_ascii=False, indent=2)
