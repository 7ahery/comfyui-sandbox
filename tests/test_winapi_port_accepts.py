"""The real `WindowsApi.port_accepts`: whether 127.0.0.1:<port> accepts a connection, quickly."""

import socket
import time

import pytest

from comfyui_sandbox.winapi import WindowsApi

pytestmark = pytest.mark.windows_only


def test_a_port_something_listens_on_accepts():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)

        assert WindowsApi().port_accepts(sock.getsockname()[1]) is True


def test_a_closed_port_is_refused_at_once():
    # A plain connect to a closed loopback port takes about two seconds on Windows; home asks
    # this of every stopped sandbox on each poll, so it must not.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    started = time.perf_counter()
    assert WindowsApi().port_accepts(port) is False
    assert time.perf_counter() - started < 0.5
