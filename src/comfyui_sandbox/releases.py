"""Whether a newer comfyui-sandbox has been released than the one running.

The CLI is installed from a release's tag (ADR 0004), and `uv tool upgrade` only reinstalls that
same tag. So the way to a new release is the README's install line again, whose script installs
the newest one. Home tells the user when there is one: this is the check behind its notice.

It reads GitHub's latest release, which leaves out drafts and pre-releases, and compares its tag
with this CLI's version as release numbers (X.Y.Z). Anything else, on either side, is an error,
never a guess.
"""

from __future__ import annotations

import json
import re
from importlib.metadata import version as package_version

from comfyui_sandbox.net import Http

REPO = "7ahery/comfyui-sandbox"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
HOW_TO_UPDATE = f"https://github.com/{REPO}#get-started"  # the README's install line
TIMEOUT = 5.0  # seconds: nothing waits for the answer, but a hung request shouldn't linger

_RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def newer_release(http: Http, current: str | None = None) -> str | None:
    """The latest release's version ("1.2.0") when it's newer than `current` (default: this CLI's
    version), else None.

    Raises OSError when GitHub can't be reached or doesn't answer 200 (its rate limit answers
    403), and ValueError when the answer isn't a release or either version isn't a release
    number (a pre-release tag, a development build)."""
    reply = http.get(LATEST, timeout=TIMEOUT)
    if reply.status != 200:
        raise OSError(f"GitHub answered {reply.status} for the latest release")
    try:
        tag = json.loads(reply.body)["tag_name"]
    except ValueError, TypeError, KeyError:
        raise ValueError("GitHub's answer isn't a release") from None
    latest = _numbers(str(tag))
    if latest > _numbers(current or package_version("comfyui-sandbox")):
        return ".".join(map(str, latest))
    return None


def _numbers(version: str) -> tuple[int, int, int]:
    match = _RELEASE.fullmatch(version)
    if match is None:
        raise ValueError(f"{version!r} isn't a release number")
    major, minor, patch = (int(n) for n in match.groups())
    return major, minor, patch
