"""Fixtures for the TUI tests."""

from __future__ import annotations

import json

import pytest


@pytest.fixture(autouse=True)
def answering_sandbox_ports_accept_connections(winapi, http, home) -> None:
    """A sandbox's port that answers accepts connections, as on a real machine. Home reads a
    sandbox's state by asking whether its port accepts a connection first (an HTTP request to a
    closed port waits seconds to fail), so a fake that answers on a sandbox's port that accepts
    nothing would read as Stopped. No listener is named for it: with WSL's mirrored networking a
    real one has none in Windows' table, and listeners the test scripts itself
    (`winapi.port_owners`) still count. Ports no sandbox uses accept only what the test scripts."""
    scripted = winapi.port_accepts

    def sandbox_ports() -> set[int]:
        path = home / ".comfyui-sandbox" / "installs.json"
        return {i["port"] for i in json.loads(path.read_text("utf-8"))["installs"]} if path.exists() else set()

    def port_accepts(port: int) -> bool:
        return scripted(port) or (http.replies.get(port, "") is not None and port in sandbox_ports())

    winapi.port_accepts = port_accepts
