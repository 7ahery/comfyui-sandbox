"""`comfyui-sandbox check` says when a running sandbox's container has no internet."""

import json
from pathlib import Path

import pytest
from test_check import Machine
from test_verify import own

import wslcalls
from comfyui_sandbox.commands import check
from comfyui_sandbox.deps import Deps

BLOCKED = "[error] another distro's Docker dropped the container's network from the firewall they share\n"
OFFLINE = "[error] the container could not connect to pypi.org: [Errno 101] Network is unreachable\n"


@pytest.fixture
def sandbox(runner, environ, home):
    Machine().script(runner, environ)
    own(home)
    running(runner, "comfy-docker")


def running(runner, *distros):
    runner.on("wsl.exe", "--list", "--running", "--quiet", stdout="".join(f"{name}\n" for name in distros))


def checked(runner):
    return [run for run in wslcalls.scripts(runner.calls) if run.script == "network_check.sh"]


def said(result):
    return " ".join(result.stderr.split())  # the console wraps long lines


@pytest.mark.parametrize(
    ("returncode", "output", "next_step"),
    [
        (3, BLOCKED, "'comfyui-sandbox stop', then 'comfyui-sandbox start'"),
        (4, OFFLINE, "Check that this PC is online"),
    ],
)
def test_a_sandbox_without_internet_is_named_with_the_reason_and_the_next_step(
    cli, runner, sandbox, returncode, output, next_step
):
    runner.on_script("network_check.sh", returncode=returncode, stdout=output)

    result = cli("check", "--json")

    assert result.exit_code == 0  # the machine is still ready for an install
    [warning] = result.json["data"]["warnings"]
    assert warning.startswith("comfy-docker has no internet: ")
    assert output.removeprefix("[error] ").strip() in warning
    assert next_step in warning
    assert "[WARN] comfy-docker has no internet" in said(result)
    [run] = checked(runner)
    assert (run.distro, run.user) == ("comfy-docker", "root")


def test_a_sandbox_with_internet_is_reported_ok(cli, runner, sandbox):
    runner.on_script("network_check.sh", stdout="[ok] the container reaches the internet\n")

    result = cli("check", "--json")

    assert result.json["data"]["warnings"] == []
    assert "[ OK ] comfy-docker: the container reaches the internet" in said(result)


NOT_RUNNING = "[info] ComfyUI is not running\n"
# wsl.exe writes warnings of its own to stderr, around whatever the script says.
NOISE = "wsl: A localhost proxy configuration was detected but not mirrored into WSL.\n"


@pytest.mark.parametrize("stderr", ["", NOISE])
def test_a_sandbox_whose_comfyui_is_stopped_is_not_mentioned(cli, runner, sandbox, stderr):
    runner.on_script("network_check.sh", stdout=NOT_RUNNING, stderr=stderr)

    result = cli("check")

    assert "Sandboxes" not in result.stderr
    assert "reaches the internet" not in result.stderr


@pytest.mark.parametrize("output", ["", "something else\n"])
def test_nothing_is_said_to_reach_the_internet_without_a_test_that_said_so(cli, runner, sandbox, output):
    runner.on_script("network_check.sh", stdout=output, stderr=NOISE)

    result = cli("check")

    assert "reaches the internet" not in said(result)
    assert "comfy-docker: its internet access could not be checked" in said(result)


def test_the_reason_is_the_scripts_own_and_not_a_warning_beside_it(cli, runner, sandbox):
    runner.on_script("network_check.sh", returncode=4, stdout=OFFLINE, stderr=NOISE)

    result = cli("check", "--json")

    [warning] = result.json["data"]["warnings"]
    assert "Network is unreachable" in warning and "proxy" not in warning


@pytest.mark.parametrize("distros", [(), ("Ubuntu",)])
def test_a_stopped_distro_is_never_woken_and_other_distros_never_touched(cli, runner, sandbox, distros):
    running(runner, *distros)

    result = cli("check")

    assert result.exit_code == 0, result.stderr
    assert checked(runner) == []


def test_a_sandbox_that_stops_during_the_check_is_not_woken(cli, runner, sandbox, home):
    file = home / ".comfyui-sandbox" / "installs.json"
    record = json.loads(file.read_text("utf-8"))
    [first] = record["installs"]
    record["installs"].append({**first, "distro": "comfy2", "port": 8189})
    file.write_text(json.dumps(record), "utf-8")
    running(runner, "comfy-docker", "comfy2")
    # comfy2 stops while the first sandbox is tested.
    runner.on_script(
        "network_check.sh",
        stdout="[ok] the container reaches the internet\n",
        then=lambda: running(runner, "comfy-docker"),
    )

    cli("check")

    assert [run.distro for run in checked(runner)] == ["comfy-docker"]


def test_a_check_that_fails_to_run_is_noted_and_blames_no_network(cli, runner, sandbox):
    runner.on_script("network_check.sh", returncode=1, stderr="bash: something broke\n")

    result = cli("check", "--json")

    assert result.exit_code == 0
    assert result.json["data"]["warnings"] == []
    assert "[INFO] comfy-docker: its internet access could not be checked" in said(result)


def test_an_unreadable_installs_file_does_not_fail_the_check(cli, runner, sandbox, home):
    (home / ".comfyui-sandbox" / "installs.json").write_text("{", "utf-8")

    result = cli("check", "--json")

    assert result.exit_code == 0, result.stderr
    assert any("installs.json" in w for w in result.json["data"]["warnings"])


def test_an_installs_file_that_cannot_be_opened_keeps_the_rest_of_the_report(cli, runner, sandbox, monkeypatch):
    read_text = Path.read_text

    def refused(path, *args, **kwargs):
        if path.name == "installs.json":
            raise PermissionError(13, "Permission denied", str(path))
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", refused)

    result = cli("check", "--json")

    assert result.exit_code == 0, result.stderr
    [warning] = result.json["data"]["warnings"]
    assert (
        "installs.json" in warning and "Permission denied" in warning and "run 'comfyui-sandbox check' again" in warning
    )
    assert result.json["data"]["drives"]


def test_home_check_this_pc_shows_it_too(runner, winapi, environ, home, sandbox):
    runner.on_script("network_check.sh", returncode=4, stdout=OFFLINE)
    deps = Deps(runner=runner, winapi=winapi, home=home, stdout=None, stderr=None, platform="win32", environ=environ)  # ty: ignore[invalid-argument-type]

    [finding] = [f for f in check.findings(deps) if f.label == "Sandboxes"]

    assert finding.value.startswith("comfy-docker has no internet")


def test_install_does_not_probe_the_other_sandboxes(cli, runner, sandbox):
    result = cli("install", "--yes", "--non-interactive")

    assert any(call.argv[0] == "nvidia-smi.exe" for call in runner.calls), result.stderr  # it did inspect
    assert checked(runner) == []
