"""Windows network and Wi-Fi workstation inventory.

Only reads information exposed by Windows networking tools/APIs. It does not
connect to access points, recover credentials, deauthenticate clients or scan
other hosts. Saved Wi-Fi profile names are shown; passwords are never read.
"""
from __future__ import annotations

import json
import os
import platform
import re
import subprocess
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(args: list[str], timeout: int = 20) -> dict[str, Any]:
    if os.name != "nt":
        return {"available": False, "output": "Windows-only command", "error": "This data source is available only on Windows."}
    try:
        completed = subprocess.run(
            args, capture_output=True, text=True, encoding="oem", errors="replace",
            timeout=timeout, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = (completed.stdout or "") + (completed.stderr or "")
        return {"available": completed.returncode == 0, "output": output.strip(), "error": None if completed.returncode == 0 else output.strip()[:1000]}
    except FileNotFoundError:
        return {"available": False, "output": "", "error": f"Command not found: {args[0]}"}
    except subprocess.TimeoutExpired:
        return {"available": False, "output": "", "error": f"Command timed out after {timeout} seconds."}
    except Exception as exc:
        return {"available": False, "output": "", "error": str(exc)}


def _parse_key_values(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip():
            values[key.strip()] = value.strip()
    return values


def _infer_band(channel: str | int | None, reported: str | None = None) -> str:
    if reported:
        return reported
    try:
        ch = int(str(channel).strip())
    except (TypeError, ValueError):
        return "Not reported"
    if 1 <= ch <= 14:
        return "2.4 GHz (inferred from channel)"
    if 32 <= ch <= 177:
        return "5 GHz (inferred from channel)"
    if 178 <= ch <= 233:
        return "6 GHz candidate (channel inference)"
    return "Unknown"


def parse_wifi_networks(text: str) -> list[dict[str, Any]]:
    """Parse English netsh wlan show networks mode=bssid output."""
    networks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_bssid: dict[str, Any] | None = None

    def finish() -> None:
        nonlocal current, current_bssid
        if current:
            if current_bssid:
                current["access_points"].append(current_bssid)
            for ap in current["access_points"]:
                ap["band"] = _infer_band(ap.get("channel"), ap.get("reported_band"))
            networks.append(current)
        current = None
        current_bssid = None

    for raw_line in text.splitlines():
        key, sep, value = raw_line.strip().partition(":")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        if re.fullmatch(r"SSID\s+\d+", key, re.I):
            finish()
            current = {"ssid": value or "(Hidden network)", "network_type": None, "authentication": None,
                       "encryption": None, "access_points": []}
            continue
        if current is None:
            continue
        if re.fullmatch(r"BSSID\s+\d+", key, re.I):
            if current_bssid:
                current["access_points"].append(current_bssid)
            current_bssid = {"bssid": value, "signal_percent": None, "radio_type": None, "channel": None,
                             "basic_rates": None, "other_rates": None, "reported_band": None}
            continue
        destination = current_bssid if current_bssid is not None else current
        field_map = {
            "Network type": "network_type", "Authentication": "authentication", "Encryption": "encryption",
            "Signal": "signal_percent", "Radio type": "radio_type", "Channel": "channel",
            "Basic rates (Mbps)": "basic_rates", "Other rates (Mbps)": "other_rates", "Band": "reported_band",
        }
        if key in field_map:
            field = field_map[key]
            if field == "signal_percent":
                match = re.search(r"\d+", value)
                destination[field] = int(match.group()) if match else None
            elif field == "channel":
                match = re.search(r"\d+", value)
                destination[field] = int(match.group()) if match else value
            else:
                destination[field] = value or None
    finish()
    return networks


def parse_current_interfaces(text: str) -> list[dict[str, str]]:
    blocks: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if line.strip().lower().startswith("name") and ":" in line and current:
            blocks.append("\n".join(current))
            current = [line]
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current))
    result = []
    for block in blocks:
        fields = _parse_key_values(block)
        if fields:
            result.append(fields)
    return result


def _profiles(text: str) -> list[str]:
    names = []
    for line in text.splitlines():
        key, sep, value = line.strip().partition(":")
        if sep and ("All User Profile" in key or "Group Policy Profile" in key):
            if value.strip():
                names.append(value.strip())
    return sorted(set(names), key=str.casefold)


def _powershell_json(command: str, timeout: int = 20) -> tuple[Any, str | None]:
    if os.name != "nt":
        return None, "Windows PowerShell is unavailable on this platform."
    result = _run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command], timeout)
    if not result["available"]:
        return None, result["error"]
    try:
        return json.loads(result["output"] or "null"), None
    except json.JSONDecodeError as exc:
        return None, f"Could not parse PowerShell output: {exc}"


def _parse_arp(text: str) -> list[dict[str, str]]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3 and re.match(r"^(?:\d{1,3}\.){3}\d{1,3}$", parts[0]) and re.match(r"^[0-9a-fA-F-]{11,17}$", parts[1]):
            rows.append({"ip": parts[0], "mac": parts[1], "type": parts[2]})
    return rows


def _channel_summary(networks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for network in networks:
        for ap in network.get("access_points", []):
            channel = ap.get("channel")
            band = ap.get("band", "Unknown").split(" (")[0]
            if channel is not None:
                key = f"{band} · ch {channel}"
                counts[key] = counts.get(key, 0) + 1
    return [{"channel": key, "access_points": value} for key, value in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def collect_wifi_workstation(context=None) -> dict[str, Any]:
    def progress(value: int, message: str) -> None:
        if context:
            context.progress(value, message)
            context.check_cancelled()

    errors: list[dict[str, str]] = []
    progress(5, "Reading active Wi-Fi interfaces")
    interfaces_raw = _run(["netsh", "wlan", "show", "interfaces"])
    progress(20, "Discovering nearby access points")
    nearby_raw = _run(["netsh", "wlan", "show", "networks", "mode=bssid"], timeout=35)
    progress(35, "Reading wireless driver capabilities")
    drivers_raw = _run(["netsh", "wlan", "show", "drivers"])
    capabilities_raw = _run(["netsh", "wlan", "show", "wirelesscapabilities"])
    wlan_settings_raw = _run(["netsh", "wlan", "show", "settings"])
    wlan_filters_raw = _run(["netsh", "wlan", "show", "filters"])
    progress(50, "Reading saved profile names and local network configuration")
    profiles_raw = _run(["netsh", "wlan", "show", "profiles"])
    ipconfig_raw = _run(["ipconfig", "/all"], timeout=20)
    ipv4_config_raw = _run(["netsh", "interface", "ipv4", "show", "config"])
    progress(65, "Reading adapters, routes and neighbor cache")
    routes_raw = _run(["route", "print", "-4"])
    routes6_raw = _run(["route", "print", "-6"])
    arp_raw = _run(["arp", "-a"])
    neighbors6, neighbors6_error = _powershell_json(
        "Get-NetNeighbor -AddressFamily IPv6 | Select-Object InterfaceAlias,IPAddress,LinkLayerAddress,State | ConvertTo-Json -Depth 3 -Compress"
    )

    adapters, adapters_error = _powershell_json(
        "Get-NetAdapter | Select-Object Name,InterfaceDescription,Status,MacAddress,LinkSpeed,MediaType,PhysicalMediaType,DriverInformation,DriverFileName,DriverVersion,DriverDate | ConvertTo-Json -Depth 4 -Compress"
    )
    if not adapters:
        try:
            import psutil  # type: ignore
            addresses_by_name = psutil.net_if_addrs()
            stats_by_name = psutil.net_if_stats()
            adapters = []
            for name, addresses in addresses_by_name.items():
                mac = next((item.address for item in addresses if getattr(item, "family", None) == getattr(psutil, "AF_LINK", object())), None)
                stat = stats_by_name.get(name)
                adapters.append({
                    "Name": name, "InterfaceDescription": name,
                    "Status": "Up" if stat and stat.isup else "Down",
                    "MacAddress": mac, "LinkSpeed": f"{stat.speed} Mbps" if stat and stat.speed else None,
                    "MTU": stat.mtu if stat else None,
                    "Addresses": [{"family": str(item.family), "address": item.address, "netmask": item.netmask, "broadcast": item.broadcast} for item in addresses],
                })
            adapters_error = None
        except Exception:
            pass
    ip_config, ip_error = _powershell_json(
        "Get-NetIPConfiguration | Select-Object InterfaceAlias,InterfaceDescription,NetProfile,IPv4Address,IPv6Address,IPv4DefaultGateway,DNSServer | ConvertTo-Json -Depth 5 -Compress"
    )
    dns_servers, dns_servers_error = _powershell_json(
        "Get-DnsClientServerAddress | Select-Object InterfaceAlias,AddressFamily,ServerAddresses | ConvertTo-Json -Depth 4 -Compress"
    )
    connection_profiles, connection_profiles_error = _powershell_json(
        "Get-NetConnectionProfile | Select-Object Name,InterfaceAlias,NetworkCategory,IPv4Connectivity,IPv6Connectivity | ConvertTo-Json -Depth 4 -Compress"
    )
    advanced_properties, advanced_properties_error = _powershell_json(
        "Get-NetAdapterAdvancedProperty | Select-Object Name,DisplayName,DisplayValue,RegistryKeyword,RegistryValue | ConvertTo-Json -Depth 4 -Compress"
    )
    profiles = _profiles(profiles_raw["output"])
    networks = parse_wifi_networks(nearby_raw["output"])
    interfaces = parse_current_interfaces(interfaces_raw["output"])
    for label, item in (("Wi-Fi interfaces", interfaces_raw), ("Nearby access points", nearby_raw), ("WLAN drivers", drivers_raw),
                        ("Wireless capabilities", capabilities_raw), ("WLAN settings", wlan_settings_raw),
                        ("WLAN filters", wlan_filters_raw), ("Saved profile names", profiles_raw),
                        ("IP configuration", ipconfig_raw), ("IPv4 interface configuration", ipv4_config_raw),
                        ("IPv4 routes", routes_raw), ("IPv6 routes", routes6_raw), ("ARP neighbor cache", arp_raw)):
        if not item["available"]:
            errors.append({"source": label, "error": item["error"] or "Unavailable"})
    if adapters_error:
        errors.append({"source": "PowerShell network adapters", "error": adapters_error})
    if neighbors6_error:
        errors.append({"source": "IPv6 neighbor cache", "error": neighbors6_error})
    if ip_error:
        errors.append({"source": "PowerShell IP configuration", "error": ip_error})
    if dns_servers_error:
        errors.append({"source": "DNS server configuration", "error": dns_servers_error})
    if connection_profiles_error:
        errors.append({"source": "Windows network profiles", "error": connection_profiles_error})
    if advanced_properties_error:
        errors.append({"source": "Adapter advanced properties", "error": advanced_properties_error})

    progress(90, "Preparing workstation inventory")
    result = {
        "collected_at": utc_now(),
        "computer_platform": platform.platform(),
        "computer_name": os.environ.get("COMPUTERNAME") or platform.node(),
        "interfaces": interfaces,
        "nearby_networks": networks,
        "access_point_count": sum(len(x.get("access_points", [])) for x in networks),
        "network_count": len(networks),
        "channel_summary": _channel_summary(networks),
        "saved_profile_names": profiles,
        "saved_profile_count": len(profiles),
        "adapters": adapters if isinstance(adapters, list) else ([adapters] if adapters else []),
        "ip_configuration": ip_config,
        "dns_server_configuration": dns_servers,
        "windows_connection_profiles": connection_profiles,
        "adapter_advanced_properties": advanced_properties,
        "ipconfig_all_raw": ipconfig_raw["output"],
        "ipv4_interface_configuration_raw": ipv4_config_raw["output"],
        "routes_ipv4_raw": routes_raw["output"],
        "routes_ipv6_raw": routes6_raw["output"],
        "arp_neighbors": _parse_arp(arp_raw["output"]),
        "arp_raw": arp_raw["output"],
        "ipv6_neighbors": neighbors6,
        "wlan_driver_details_raw": drivers_raw["output"],
        "wlan_capabilities_raw": capabilities_raw["output"],
        "wlan_settings_raw": wlan_settings_raw["output"],
        "wlan_filters_raw": wlan_filters_raw["output"],
        "interfaces_raw": interfaces_raw["output"],
        "nearby_networks_raw": nearby_raw["output"],
        "errors": errors,
        "privacy_note": "Local Windows network metadata only. Saved profile names are listed, but Wi-Fi passwords and stored credentials are never accessed.",
        "band_note": "When Windows netsh does not report a frequency band, the label is only a channel-based estimate. 2.4/5/6 GHz channel numbering can overlap, so the estimate is not a substitute for an adapter-reported frequency.",
    }
    progress(100, "Wi-Fi workstation inventory complete")
    return result


def collect_network_inventory(context=None) -> dict[str, Any]:
    """A smaller cross-adapter inventory for the Networks overview."""
    if context:
        context.progress(20, "Reading adapter configuration")
        context.check_cancelled()
    adapters, error = _powershell_json(
        "Get-NetAdapter | Select-Object Name,InterfaceDescription,Status,MacAddress,LinkSpeed,MediaType,PhysicalMediaType | ConvertTo-Json -Depth 3 -Compress"
    )
    ip_config, ip_error = _powershell_json(
        "Get-NetIPConfiguration | Select-Object InterfaceAlias,IPv4Address,IPv6Address,IPv4DefaultGateway,DNSServer | ConvertTo-Json -Depth 4 -Compress"
    )
    if context:
        context.progress(100, "Network inventory complete")
    return {"collected_at": utc_now(), "adapters": adapters, "ip_configuration": ip_config,
            "errors": [x for x in (error, ip_error) if x]}
