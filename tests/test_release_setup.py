"""release-please can bump every file that names the version, and the commit check accepts what it reads.

release-please runs only on GitHub (CONTRIBUTING.md, "Releases"), so what would break a release there is checked
here: a version marker that went missing, or a commit type the hook and the changelog disagree on.
"""

import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

from toolchain import bash, shellcheck

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".githooks" / "commit-msg"
CONFIG = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
TYPES = [section["type"] for section in CONFIG["changelog-sections"]]


def check_message(folder: Path, message: str) -> subprocess.CompletedProcess[str]:
    file = folder / "COMMIT_EDITMSG"
    file.write_text(message, encoding="utf-8", newline="\n")
    return subprocess.run(
        [bash(), "--login", HOOK.as_posix(), file.as_posix()],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=ROOT,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize(
    "message",
    [
        *(f"{kind}: Say what changes\n" for kind in TYPES),
        "fix(wsl): check bundled kernel readiness\n",
        "feat!: Drop the old flag\n\nBREAKING CHANGE: use --yes.\n",
        "# a comment git strips\n\nfix: Show a sandbox as Running\n",
        "chore(main): release 1.2.0\n",
        "Merge branch 'main' into topic\n",
    ],
)
def test_the_hook_accepts_conventional_commits(tmp_path, message):
    done = check_message(tmp_path, message)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    "message",
    [
        "Show a sandbox as Running\n",
        "feature: Add a thing\n",
        "fix:No space\n",
        "fix: \n",
        "Fix: Wrong case\n",
        "Show a sandbox\n\nfix: only in the body\n",
        "",
    ],
)
def test_the_hook_refuses_anything_else_and_says_what_to_write(tmp_path, message):
    done = check_message(tmp_path, message)
    assert done.returncode == 1
    assert "Not a Conventional Commit" in done.stderr
    assert "CONTRIBUTING.md" in done.stderr


def test_the_hook_and_the_changelog_know_the_same_types():
    found = re.search(r"^types='([^']+)'$", HOOK.read_text(encoding="utf-8"), re.MULTILINE)
    assert found is not None
    assert found.group(1).split("|") == TYPES


def test_dependabot_commits_pass_the_hook_and_stay_out_of_the_changelog(tmp_path):
    """Dependabot titles its pull requests `<prefix>: bump ...`. A lock or Action update changes nothing a user
    installs, so each prefix is a type the changelog hides (CONTRIBUTING.md, "Bots")."""
    config = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    prefixes = re.findall(r"^\s+prefix:\s*(\S+)", config, re.MULTILINE)
    hidden = {section["type"] for section in CONFIG["changelog-sections"] if section.get("hidden")}

    assert len(prefixes) == config.count("package-ecosystem:")
    assert set(prefixes) <= hidden
    for prefix in prefixes:
        done = check_message(tmp_path, f"{prefix}: bump the {prefix} group with 3 updates\n")
        assert done.returncode == 0, done.stderr


def test_the_hook_passes_shellcheck():
    done = subprocess.run(
        [shellcheck(), "--severity=warning", str(HOOK)], capture_output=True, text=True, encoding="utf-8", check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_every_file_that_names_the_version_agrees():
    manifest = json.loads((ROOT / ".release-please-manifest.json").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))

    assert manifest == {".": VERSION}
    assert [p["version"] for p in lock["package"] if p["name"] == "comfyui-sandbox"] == [VERSION]


def test_the_version_markers_cover_the_readme_badge_and_the_installer():
    """release-please replaces the first version on a marked line, so the badge's two sit on lines of their own.
    It reads `1.1.1-f59e0b` as a prerelease, so the badge's color can't follow the version after a dash."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"x-release-please-start-version -->\n(.*?)<!-- x-release-please-end", readme, re.DOTALL)
    assert block is not None
    assert [re.findall(r"\d+\.\d+\.\d+(?:[-+][\w.]+)?", line) for line in block.group(1).splitlines()] == [
        [VERSION],
        [VERSION],
        [],
    ]

    script = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert f"$Version = 'v{VERSION}' # x-release-please-version\n" in script
    assert {"README.md", "install.ps1"} <= {f for f in CONFIG["packages"]["."]["extra-files"] if isinstance(f, str)}
