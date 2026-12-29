import socket
import threading

import pytest

from openworld.tor import (
    chromium_proxy_flags,
    is_onion_host,
    load_settings,
    proxy_listener_available,
    save_settings,
    validate_settings,
)


def test_tor_settings_accept_only_loopback_proxy():
    assert validate_settings(True, "127.0.0.1", 9050) == {
        "enabled": True, "host": "127.0.0.1", "port": 9050
    }
    assert validate_settings(False, "localhost", "9150")["port"] == 9150
    with pytest.raises(ValueError, match="this computer"):
        validate_settings(True, "192.168.1.20", 9050)
    with pytest.raises(ValueError, match="port"):
        validate_settings(True, "127.0.0.1", 70000)


def test_tor_settings_round_trip(tmp_path):
    path = tmp_path / "tor.json"
    saved = save_settings(
        {"enabled": True, "host": "127.0.0.1", "port": 9150},
        path,
    )
    assert saved == load_settings(path)
    assert saved["enabled"] is True
    assert saved["port"] == 9150


def test_onion_host_detection_is_case_insensitive():
    assert is_onion_host("ExampleV3.ONION")
    assert is_onion_host("examplev3.onion.")
    assert not is_onion_host("not-onion.example")
    assert not is_onion_host("example.onion.example")


def test_chromium_proxy_flags_are_opt_in():
    assert chromium_proxy_flags({"enabled": False}) == []
    flags = chromium_proxy_flags({"enabled": True, "host": "127.0.0.1", "port": 9050})
    assert "--proxy-server=socks5://127.0.0.1:9050" in flags
    assert any("host-resolver-rules" in flag for flag in flags)
    assert "--dns-prefetch-disable" in flags


def _start_socks5_listener(response=b"\\x05\\x00"):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(2)
    port = listener.getsockname()[1]

    def serve():
        try:
            connection, _ = listener.accept()
            with connection:
                connection.settimeout(2)
                greeting = connection.recv(3)
                if greeting == b"\\x05\\x01\\x00":
                    connection.sendall(response)
        finally:
            listener.close()

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    return port, worker


def test_proxy_check_requires_a_valid_socks5_handshake():
    port, worker = _start_socks5_listener()
    assert proxy_listener_available(
        {"enabled": True, "host": "127.0.0.1", "port": port}
    )
    worker.join(timeout=2)
    assert not worker.is_alive()


def test_proxy_check_rejects_a_non_socks_tcp_listener():
    port, worker = _start_socks5_listener(response=b"HT")
    assert not proxy_listener_available(
        {"enabled": True, "host": "127.0.0.1", "port": port}
    )
    worker.join(timeout=2)
    assert not worker.is_alive()


def test_proxy_check_is_off_when_disabled():
    assert not proxy_listener_available(
        {"enabled": False, "host": "127.0.0.1", "port": 9050}
    )
