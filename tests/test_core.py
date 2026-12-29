import pytest

from backend import parse_wifi
from openworld.services.validation import clean_target

@pytest.mark.parametrize(("raw", "expected"), [
    ("example.com", "example.com"),
    ("Sub.Example.com.", "sub.example.com"),
    ("bücher.de", "xn--bcher-kva.de"),
    ("8.8.8.8", "8.8.8.8"),
    ("2001:4860:4860::8888", "2001:4860:4860::8888"),
])
def test_clean_target_accepts_hosts(raw, expected):
    assert clean_target(raw) == expected

@pytest.mark.parametrize("raw", [
    "", "https://example.com", "example.com/path", "example.com:443",
    "-invalid.example", "two..dots.example", "host name.example",
])
def test_clean_target_rejects_urls_and_invalid_hosts(raw):
    with pytest.raises(ValueError):
        clean_target(raw)

def test_wifi_parser_reads_access_point_fields():
    sample = """
    SSID 1 : Office
        Authentication : WPA2-Personal
        BSSID 1 : AA:BB:CC:DD:EE:FF
             Signal : 86%
             Channel : 36
             Band : 5 GHz
    """
    result = parse_wifi(sample)
    assert len(result) == 1
    assert result[0] == {
        "name": "Office", "security": "WPA2-Personal",
        "bssid": "AA:BB:CC:DD:EE:FF", "signal": 86,
        "channel": "36", "band": "5 GHz",
    }
