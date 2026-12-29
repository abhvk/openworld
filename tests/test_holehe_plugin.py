import pytest

from openworld.plugins.holehe import validate_email


@pytest.mark.parametrize("value", [
    "analyst@example.com",
    "first.last+case@example.co.uk",
    "a_b-c@example.org",
])
def test_holehe_accepts_one_email(value):
    assert validate_email(value) == value


@pytest.mark.parametrize("value", [
    "",
    "not-an-email",
    "https://example.com",
    "one@example.com two@example.com",
    "one@example.com, two@example.com",
    "a@@example.com",
    "a@example",
    "a..b@example.com",
    ".leading@example.com",
    "trailing.@example.com",
    "a@example..com",
    "a b@example.com",
])
def test_holehe_rejects_invalid_or_multiple_addresses(value):
    with pytest.raises(ValueError):
        validate_email(value)
