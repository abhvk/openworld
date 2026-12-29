"""Passive, public-source domain and IP enrichment."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any

from openworld.config import HTTP_TIMEOUT_SECONDS, MAX_HTTP_RESPONSE_BYTES, USER_AGENT


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read_limited(response, limit: int = MAX_HTTP_RESPONSE_BYTES) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Response exceeded the {limit // (1024 * 1024)} MB safety limit")
    return data


def _get_json(url: str, timeout: int = HTTP_TIMEOUT_SECONDS) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as response:
        raw = _read_limited(response)
    return json.loads(raw.decode("utf-8", errors="replace"))


def _get_text(url: str, timeout: int = HTTP_TIMEOUT_SECONDS) -> tuple[int, str, dict[str, str]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as response:
        return response.status, response.geturl(), {k: v for k, v in response.headers.items()}


def clean_domain(value: str) -> str:
    value = str(value or "").strip().lower().rstrip(".")
    if not value or "://" in value or "/" in value or "@" in value:
        raise ValueError("Enter a domain only, for example example.com")
    try:
        ipaddress.ip_address(value)
        raise ValueError("This looks like an IP address. Use IP intelligence instead.")
    except ValueError as exc:
        if "Use IP intelligence" in str(exc):
            raise
    try:
        value = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("The domain name is not valid") from exc
    if len(value) > 253 or "." not in value:
        raise ValueError("Enter a fully qualified domain name")
    labels = value.split(".")
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
        raise ValueError("The domain name contains invalid characters")
    if any(len(label) > 63 for label in labels):
        raise ValueError("A domain label is too long")
    return value


def clean_ip(value: str) -> str:
    try:
        return str(ipaddress.ip_address(str(value or "").strip()))
    except ValueError as exc:
        raise ValueError("Enter a valid IPv4 or IPv6 address") from exc


def _resolve_dns(domain: str, context=None) -> dict[str, list[str]]:
    output: dict[str, list[str]] = {"A": [], "AAAA": [], "MX": [], "NS": [], "TXT": [], "CAA": [], "SOA": []}
    try:
        import dns.resolver  # type: ignore
        resolver = dns.resolver.Resolver()
        resolver.lifetime = 5
        for record_type in output:
            if context:
                context.check_cancelled()
            try:
                answers = resolver.resolve(domain, record_type, raise_on_no_answer=False)
                if answers.rrset:
                    output[record_type] = [str(item).strip('"') for item in list(answers)[:30]]
            except Exception:
                pass
    except ImportError:
        try:
            for family, label in ((socket.AF_INET, "A"), (socket.AF_INET6, "AAAA")):
                try:
                    rows = socket.getaddrinfo(domain, None, family, socket.SOCK_STREAM)
                    output[label] = sorted({row[4][0] for row in rows})
                except OSError:
                    pass
        except Exception:
            pass
    return output


def _rdap_domain(domain: str) -> dict:
    data = _get_json(f"https://rdap.org/domain/{urllib.parse.quote(domain, safe='.-')}")
    events = [
        {"action": item.get("eventAction"), "date": item.get("eventDate")}
        for item in data.get("events", [])
    ]
    nameservers = [item.get("ldhName") for item in data.get("nameservers", []) if item.get("ldhName")]
    statuses = data.get("status", [])
    registrar = None
    contacts = []
    for item in data.get("entities", []):
        roles = item.get("roles", [])
        vcard = item.get("vcardArray", [])
        name = None
        if len(vcard) > 1:
            for field in vcard[1]:
                if len(field) >= 4 and field[0] in ("fn", "org"):
                    name = field[3] if isinstance(field[3], str) else ", ".join(field[3]) if isinstance(field[3], list) else None
                    if name:
                        break
        if name and "registrar" in roles and not registrar:
            registrar = name
        if name and any(role in roles for role in ("registrar", "technical", "administrative")):
            contacts.append({"name": name, "roles": roles})
    return {
        "handle": data.get("handle"),
        "ldh_name": data.get("ldhName"),
        "unicode_name": data.get("unicodeName"),
        "status": statuses,
        "events": events,
        "nameservers": nameservers,
        "registrar": registrar,
        "contacts": contacts,
        "secure_dns": data.get("secureDNS"),
        "notices": [item.get("title") for item in data.get("notices", []) if item.get("title")],
        "raw_summary": {k: data.get(k) for k in ("port43", "objectClassName", "rdapConformance") if k in data},
    }


def _certificate_transparency(domain: str, context=None) -> dict:
    query = urllib.parse.quote(f"%.{domain}", safe="")
    url = f"https://crt.sh/?q={query}&output=json"
    data = _get_json(url, timeout=25)
    names: set[str] = set()
    certificates = []
    for item in data[:10000] if isinstance(data, list) else []:
        if context:
            context.check_cancelled()
        raw_names = str(item.get("name_value") or "").splitlines()
        for name in raw_names:
            cleaned = name.strip().lower().lstrip("*.").rstrip(".")
            if cleaned == domain or cleaned.endswith("." + domain):
                names.add(cleaned)
        if len(certificates) < 100:
            certificates.append({
                "id": item.get("id"),
                "issuer": item.get("issuer_name"),
                "common_name": item.get("common_name"),
                "not_before": item.get("not_before"),
                "not_after": item.get("not_after"),
            })
    return {"unique_names": sorted(names), "name_count": len(names), "sample_certificates": certificates, "records_returned": len(data) if isinstance(data, list) else 0}


def run_domain_investigation(payload: dict, context) -> dict:
    domain = clean_domain(payload.get("target", ""))
    context.progress(5, "Resolving DNS records")
    dns_records = _resolve_dns(domain, context)

    context.progress(25, "Querying public RDAP registration data")
    rdap = None
    errors = []
    try:
        rdap = _rdap_domain(domain)
    except Exception as exc:
        errors.append({"source": "RDAP", "error": str(exc)[:500]})

    context.progress(45, "Checking certificate transparency records")
    certs = None
    try:
        certs = _certificate_transparency(domain, context)
    except Exception as exc:
        errors.append({"source": "Certificate Transparency", "error": str(exc)[:500]})

    context.progress(75, "Retrieving public HTTPS response metadata")
    http = None
    try:
        status, final_url, headers = _get_text(f"https://{domain}/")
        http = {"status": status, "final_url": final_url, "headers": headers}
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        errors.append({"source": "HTTPS", "error": str(exc)[:500]})

    ip_values = sorted(set(dns_records.get("A", []) + dns_records.get("AAAA", [])))
    names = sorted(set([domain] + (certs or {}).get("unique_names", [])))
    entities = [{"type": "domain", "value": name, "metadata": {"discovered_from": "certificate transparency" if name != domain else "input"}} for name in names]
    entities += [{"type": "ip", "value": ip, "metadata": {"discovered_from": "DNS A/AAAA"}} for ip in ip_values]
    relationships = [{"source_type": "domain", "source": domain, "target_type": "domain", "target": name, "type": "certificate-san"} for name in names if name != domain]
    relationships += [{"source_type": "domain", "source": domain, "target_type": "ip", "target": ip, "type": "resolves-to"} for ip in ip_values]
    context.progress(100, "Domain investigation complete")
    return {
        "kind": "domain-investigation",
        "collected_at": utc_now(),
        "primary_entity": {"type": "domain", "value": domain},
        "domain": domain,
        "dns": dns_records,
        "rdap": rdap,
        "certificate_transparency": certs,
        "https": http,
        "errors": errors,
        "entities": entities,
        "relationships": relationships,
        "source_urls": [f"https://rdap.org/domain/{domain}", f"https://crt.sh/?q=%25.{domain}", f"https://{domain}/"],
        "scope": "Passive public-source enrichment. No port scan, authentication attempt or intrusive probing was performed.",
    }


def _rdap_ip(address: str) -> dict:
    data = _get_json(f"https://rdap.org/ip/{urllib.parse.quote(address, safe=':')}")
    events = [{"action": x.get("eventAction"), "date": x.get("eventDate")} for x in data.get("events", [])]
    return {
        "name": data.get("name"),
        "handle": data.get("handle"),
        "type": data.get("type"),
        "country": data.get("country"),
        "start_address": data.get("startAddress"),
        "end_address": data.get("endAddress"),
        "ip_version": data.get("ipVersion"),
        "parent_handle": data.get("parentHandle"),
        "status": data.get("status", []),
        "events": events,
        "entities": [{"handle": e.get("handle"), "roles": e.get("roles", [])} for e in data.get("entities", [])],
        "port43": data.get("port43"),
    }


def run_ip_investigation(payload: dict, context) -> dict:
    address = clean_ip(payload.get("target", ""))
    context.progress(15, "Checking reverse DNS")
    reverse = None
    try:
        host, aliases, addresses = socket.gethostbyaddr(address)
        reverse = {"hostname": host, "aliases": aliases, "addresses": addresses}
    except OSError as exc:
        reverse = {"error": str(exc)}

    context.progress(45, "Querying public IP RDAP data")
    rdap = None
    errors = []
    try:
        rdap = _rdap_ip(address)
    except Exception as exc:
        errors.append({"source": "RDAP", "error": str(exc)[:500]})

    context.progress(100, "IP investigation complete")
    entities = [{"type": "ip", "value": address, "metadata": {"version": ipaddress.ip_address(address).version}}]
    if reverse and reverse.get("hostname"):
        entities.append({"type": "domain", "value": reverse["hostname"], "metadata": {"discovered_from": "reverse DNS"}})
    relations = []
    if reverse and reverse.get("hostname"):
        relations.append({"source_type": "ip", "source": address, "target_type": "domain", "target": reverse["hostname"], "type": "reverse-dns"})
    return {
        "kind": "ip-investigation",
        "collected_at": utc_now(),
        "primary_entity": {"type": "ip", "value": address},
        "ip": address,
        "ip_version": ipaddress.ip_address(address).version,
        "reverse_dns": reverse,
        "rdap": rdap,
        "errors": errors,
        "entities": entities,
        "relationships": relations,
        "source_urls": [f"https://rdap.org/ip/{address}"],
        "scope": "Public RDAP and reverse-DNS enrichment only. No port scan or active probing was performed.",
    }


def run_page_links(payload: dict, context) -> dict:
    domain = clean_domain(payload.get("target", ""))
    context.progress(10, "Starting browser worker")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed. Install requirements and run: playwright install msedge") from exc

    browser = None
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel="msedge", headless=True)
            except Exception:
                browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"https://{domain}/", wait_until="domcontentloaded", timeout=30000)
            context.progress(70, "Extracting public page links")
            links = page.eval_on_selector_all("a[href]", "els => els.map(a => ({text:(a.innerText||'').trim().slice(0,200), href:a.href}))")
            result = {
                "kind": "page-links",
                "collected_at": utc_now(),
                "domain": domain,
                "title": page.title(),
                "final_url": page.url,
                "links": links[:1000],
                "primary_entity": {"type": "domain", "value": domain},
                "entities": [{"type": "domain", "value": domain, "metadata": {"title": page.title()}}],
                "relationships": [],
                "scope": "Links visible on the public landing page; no login or access-control bypass was attempted.",
            }
            context.progress(100, "Page link collection complete")
            return result
    finally:
        if browser:
            try:
                browser.close()
            except Exception:
                pass
