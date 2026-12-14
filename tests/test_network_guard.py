"""Tests cannot reach external hosts, so they cannot call hosted LLM APIs."""

import socket

import pytest


@pytest.mark.parametrize("host", ["api.openai.com", "api.anthropic.com", "openrouter.ai"])
def test_dns_lookups_of_external_hosts_are_refused(host: str) -> None:
    with pytest.raises(RuntimeError, match="external network blocked"):
        socket.getaddrinfo(host, 443)


def test_connections_to_external_addresses_are_refused() -> None:
    with pytest.raises(RuntimeError, match="external network blocked"):
        socket.create_connection(("8.8.8.8", 53), timeout=1)


def test_loopback_connections_still_work() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=1):
            conn, _ = server.accept()
            conn.close()
