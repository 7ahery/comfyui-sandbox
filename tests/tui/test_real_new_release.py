"""The gateway's newer comfyui-sandbox release: checked once, in the background, the first time a
screen asks (home does, the run window doesn't), and only ever a release that's really there.
"""

from __future__ import annotations

import io
import json
import time

import pytest

from comfyui_sandbox import releases
from comfyui_sandbox.deps import Deps
from comfyui_sandbox.tui.gateway import NewRelease
from comfyui_sandbox.tui.gateway.demo import DemoGateway
from comfyui_sandbox.tui.gateway.real import RealGateway


@pytest.fixture
def deps(runner, winapi, home, environ, http) -> Deps:
    return Deps(runner, winapi, home, io.StringIO(), io.StringIO(), platform="win32", environ=environ, http=http)


def settled(gateway: RealGateway) -> NewRelease | None:
    """What newer_release() answers once its background check has ended."""
    gateway.newer_release()
    end = time.monotonic() + 5
    while gateway.releases.checking() and time.monotonic() < end:
        time.sleep(0.01)
    return gateway.newer_release()


def test_a_newer_release_is_found_with_where_to_get_it(deps, http):
    http.answer_url(releases.LATEST, json.dumps({"tag_name": "v999.0.0"}))

    assert settled(RealGateway(deps)) == NewRelease("999.0.0", releases.HOW_TO_UPDATE)


def test_the_installed_release_is_no_news(deps, http):
    http.answer_url(releases.LATEST, json.dumps({"tag_name": "v0.0.1"}))

    assert settled(RealGateway(deps)) is None


def test_a_check_that_fails_shows_nothing(deps, http):
    http.refuse_url(releases.LATEST)

    assert settled(RealGateway(deps)) is None


def test_nothing_is_asked_until_a_screen_asks(deps, http):
    RealGateway(deps)  # the run window's gateway: it never asks

    assert releases.LATEST not in http.urls


def test_it_is_asked_once_a_session(deps, http):
    http.answer_url(releases.LATEST, json.dumps({"tag_name": "v999.0.0"}))
    gateway = RealGateway(deps)

    settled(gateway)
    for _ in range(3):
        gateway.newer_release()

    assert http.urls.count(releases.LATEST) == 1


def test_the_demo_has_one_only_when_told():
    assert DemoGateway([]).newer_release() is None
    found = DemoGateway([], newer_release="1.2.0").newer_release()
    assert found is not None and found.version == "1.2.0"
