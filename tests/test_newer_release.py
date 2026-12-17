"""Whether a newer comfyui-sandbox is out: GitHub's latest release against this CLI's version.

The CLI is installed from a release's tag (ADR 0004), so the only way to a new one is the install
line again. Home tells the user when there is one; this is the check behind it.
"""

from __future__ import annotations

import json
import urllib.request

import pytest

from comfyui_sandbox import releases
from comfyui_sandbox.net import UrllibHttp


def latest(http, tag: str, status: int = 200) -> None:
    http.answer_url(releases.LATEST, json.dumps({"tag_name": tag, "html_url": "https://example.invalid"}), status)


def test_a_newer_release_is_named_by_its_version(http):
    latest(http, "v1.2.0")

    assert releases.newer_release(http, current="1.1.1") == "1.2.0"
    assert http.urls == [releases.LATEST]


@pytest.mark.parametrize("tag", ["v1.1.1", "v1.1.0", "v0.9.9"])
def test_the_same_or_an_older_release_is_none(http, tag):
    latest(http, tag)

    assert releases.newer_release(http, current="1.1.1") is None


def test_versions_compare_as_numbers_not_text(http):
    latest(http, "v1.10.0")

    assert releases.newer_release(http, current="1.9.0") == "1.10.0"


def test_a_tag_without_the_v_still_counts(http):
    latest(http, "2.0.0")

    assert releases.newer_release(http, current="1.1.1") == "2.0.0"


@pytest.mark.parametrize("tag", ["v1.2.0-rc.1", "nightly", ""])
def test_a_tag_that_is_not_a_release_number_is_an_error(http, tag):
    latest(http, tag)

    with pytest.raises(ValueError):
        releases.newer_release(http, current="1.1.1")


def test_a_running_version_that_is_not_a_release_number_is_an_error(http):
    latest(http, "v1.2.0")

    with pytest.raises(ValueError):
        releases.newer_release(http, current="1.1.1.dev3")


def test_an_answer_other_than_200_is_an_error(http):
    latest(http, "v1.2.0", status=403)  # GitHub's rate limit

    with pytest.raises(OSError, match="403"):
        releases.newer_release(http, current="1.1.1")


@pytest.mark.parametrize("body", ["<html>a captive portal</html>", "[]", '{"name": "no tag"}'])
def test_an_answer_that_is_not_a_release_is_an_error(http, body):
    http.answer_url(releases.LATEST, body)

    with pytest.raises(ValueError):
        releases.newer_release(http, current="1.1.1")


def test_github_unreachable_is_an_oserror(http):
    http.refuse_url(releases.LATEST)

    with pytest.raises(OSError):
        releases.newer_release(http, current="1.1.1")


def test_by_default_it_compares_with_the_installed_cli(http):
    latest(http, "v999.0.0")

    assert releases.newer_release(http) == "999.0.0"


def test_the_way_to_update_is_the_readme_install_section():
    assert releases.HOW_TO_UPDATE == "https://github.com/7ahery/comfyui-sandbox#get-started"


# -- the real Http: loopback goes direct, the internet through the system's proxy ----------------


def proxies(opener: urllib.request.OpenerDirector) -> dict:
    """The proxies the opener sends through. An opener keeps no ProxyHandler that has none."""
    handlers = vars(opener)["handlers"]  # set in OpenerDirector.__init__, but not in its type stubs
    handler = next((h for h in handlers if isinstance(h, urllib.request.ProxyHandler)), None)
    return {} if handler is None else handler.proxies


@pytest.mark.parametrize("url", ["http://127.0.0.1:8188/system_stats", "http://localhost:8188/", "http://[::1]:8188/"])
def test_loopback_never_goes_through_a_proxy(url):
    assert proxies(UrllibHttp().opener_for(url)) == {}


def test_the_internet_goes_through_the_system_proxy(monkeypatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://proxy.corp:8080"})

    assert proxies(UrllibHttp().opener_for(releases.LATEST)) == {"https": "http://proxy.corp:8080"}
