"""Home's "newer release" notice, from the real machine: the core's release check
(`comfyui_sandbox.releases`), run in the background once a session, and kept.

It starts the first time a screen asks, so only home checks: the run window, which the desktop
shortcuts open, never asks. Until it ends, and for good if it fails (offline, GitHub's rate
limit), there's nothing to show: the notice only ever says a release is there.

Like the update checks, it runs on a daemon thread, which home closing doesn't wait for.
"""

from __future__ import annotations

import threading

from comfyui_sandbox import releases
from comfyui_sandbox.deps import Deps

from ..records import NewRelease


class ReleaseCheck:
    """The release check of one session, and what it found."""

    def __init__(self, deps: Deps) -> None:
        self.deps = deps
        self.thread: threading.Thread | None = None
        self.found: NewRelease | None = None

    def newer(self) -> NewRelease | None:
        """What the check has found so far, starting it the first time. Returns at once."""
        if self.thread is None:
            self.thread = threading.Thread(target=self.check, daemon=True, name="release check")
            self.thread.start()
        return self.found

    def checking(self) -> bool:
        """Whether the check has started and not yet ended."""
        return self.thread is not None and self.thread.is_alive()

    def check(self) -> None:
        try:
            version = releases.newer_release(self.deps.http)
        except Exception:
            return
        if version is not None:
            self.found = NewRelease(version, releases.HOW_TO_UPDATE)
