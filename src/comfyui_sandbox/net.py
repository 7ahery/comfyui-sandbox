"""HTTP from Windows, injected (docs/adr/0013): the one place that talks to localhost ports, and
to GitHub for the newest release (`releases`)."""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlparse


@dataclass(frozen=True)
class HttpReply:
    status: int
    body: str


class Http(Protocol):
    def get(self, url: str, *, timeout: float = 10) -> HttpReply:
        """GET `url`: a loopback address directly, anything else through the system's proxy.
        Raises OSError when nothing answers."""
        ...


LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class UrllibHttp:
    def __init__(self) -> None:
        # Never go through a system proxy for loopback addresses: a proxy can't reach this
        # machine's ports. The internet goes through it, as the user's browser does.
        self._direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._proxied = urllib.request.build_opener(urllib.request.ProxyHandler())

    def opener_for(self, url: str) -> urllib.request.OpenerDirector:
        """The opener a GET of `url` goes through."""
        return self._direct if urlparse(url).hostname in LOOPBACK else self._proxied

    def get(self, url: str, *, timeout: float = 10) -> HttpReply:
        try:
            with self.opener_for(url).open(url, timeout=timeout) as response:
                return HttpReply(response.status, response.read(1_000_000).decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:  # an answer, just not a 2xx
            return HttpReply(exc.code, exc.read(1_000_000).decode("utf-8", "replace"))
        except urllib.error.URLError as exc:
            raise OSError(str(exc.reason)) from exc
