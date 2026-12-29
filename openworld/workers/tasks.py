"""Worker task registry. Worker functions are kept module-level for testability."""
from __future__ import annotations

from collections import Counter

from openworld.services.networks import collect_network_inventory, collect_wifi_workstation
from openworld.services.osint import run_domain_investigation, run_ip_investigation, run_page_links


def run_wifi_scan(payload: dict, context) -> dict:
    return collect_wifi_workstation(context)


def run_network_inventory_task(payload: dict, context) -> dict:
    return collect_network_inventory(context)


def run_correlation(payload: dict) -> dict:
    """CPU-worker example: normalize and correlate a supplied public-data list."""
    rows = payload.get("items", [])
    normalized = [str(item).strip().lower() for item in rows if str(item).strip()]
    counts = Counter(normalized)
    return {
        "input_count": len(rows),
        "unique_count": len(counts),
        "duplicate_count": len(normalized) - len(counts),
        "duplicates": [{"value": key, "count": value} for key, value in counts.items() if value > 1],
    }


TASKS = {
    "domain.investigate": (run_domain_investigation, "io"),
    "ip.investigate": (run_ip_investigation, "io"),
    "page.links": (run_page_links, "browser"),
    "wifi.scan": (run_wifi_scan, "io"),
    "network.inventory": (run_network_inventory_task, "io"),
    "data.correlate": (run_correlation, "compute"),
}
