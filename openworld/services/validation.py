import ipaddress
import re

_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

def clean_target(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Enter a domain name or IP address.")
    value = value.strip()
    if value.endswith("."):
        value = value[:-1]
    if not value or len(value) > 253 or any(ch.isspace() for ch in value):
        raise ValueError("Enter a valid domain name or IP address.")
    try:
        address = ipaddress.ip_address(value)
        if getattr(address, "scope_id", None):
            raise ValueError("Scoped IPv6 addresses are not supported.")
        return str(address)
    except ValueError as exc:
        if any(ch in value for ch in ("/", "\\", "@", ":", "#", "?", "%")):
            raise ValueError("Enter a host only, without a URL, path or port.") from exc
    try:
        domain = value.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise ValueError("The domain name is not valid.") from exc
    labels = domain.split(".")
    if len(domain) > 253 or len(labels) < 2 or any(not _LABEL.fullmatch(label) for label in labels):
        raise ValueError("Enter a valid domain name or IP address.")
    if len(labels[-1]) < 2:
        raise ValueError("Enter a valid domain suffix.")
    return domain
