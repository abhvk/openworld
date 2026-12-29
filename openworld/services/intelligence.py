import ipaddress
import json
import socket
import urllib.request

def ip_rdap(target):
    address = ipaddress.ip_address(target)
    if getattr(address, "scope_id", None):
        raise ValueError("Scoped IPv6 addresses cannot be queried through public RDAP.")
    request = urllib.request.Request(
        "https://rdap.org/ip/" + address.compressed,
        headers={"User-Agent": "OpenWorld/0.3", "Accept": "application/rdap+json"},
    )
    with urllib.request.urlopen(request, timeout=25) as response:
        data = json.load(response)
    lines = [
        "IP address: " + address.compressed,
        "Network name: " + str(data.get("name") or "Not supplied"),
        "Handle: " + str(data.get("handle") or "Not supplied"),
        "Type: " + str(data.get("type") or "Not supplied"),
        "Country: " + str(data.get("country") or "Not supplied"),
        "Start address: " + str(data.get("startAddress") or "Not supplied"),
        "End address: " + str(data.get("endAddress") or "Not supplied"),
        "Parent handle: " + str(data.get("parentHandle") or "Not supplied"),
    ]
    for event in data.get("events", []):
        if event.get("eventAction") and event.get("eventDate"):
            lines.append(f"{event['eventAction']}: {event['eventDate']}")
    try:
        hostname, aliases, _ = socket.gethostbyaddr(address.compressed)
        lines.append("Reverse DNS: " + ", ".join([hostname] + aliases))
    except (OSError, socket.herror):
        pass
    return "\n".join(lines)
