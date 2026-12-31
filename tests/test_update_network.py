"""An update that can't reach the network fails with the reason, and never says "done"."""

import pytest
from test_update_targets import distro, execs

import wslcalls

__all__ = ["distro"]  # the recorded sandbox the targets update (autouse)

BLOCKED = "[error] another distro's Docker dropped the container's network from the firewall they share\n"
OFFLINE = "[error] the container could not connect to pypi.org: [Errno 101] Network is unreachable\n"
CONTAINER_TARGETS = ["comfyui", "nodes", "comfy-cli"]


def offline(runner, returncode=4, output=OFFLINE):
    runner.on_script("network_check.sh", returncode=returncode, stdout=output)


@pytest.mark.parametrize("target", CONTAINER_TARGETS)
@pytest.mark.parametrize(
    ("returncode", "output", "next_step"),
    [(3, BLOCKED, "each start puts its network rules back"), (4, OFFLINE, "Check that this PC is online")],
)
def test_an_update_without_internet_fails_with_the_reason_and_runs_nothing(
    cli, runner, target, returncode, output, next_step
):
    offline(runner, returncode, output)

    result = cli("update", target, "--json")

    assert result.exit_code == 1
    message = result.json["message"]
    assert "the sandbox has no internet" in message
    assert output.removeprefix("[error] ").strip() in message
    assert next_step in message
    assert "done" not in message
    assert not [argv for argv in execs(runner) if "update" in argv]
    assert result.json["data"]["container"] == "stopped"


def test_the_test_runs_from_the_started_container_after_its_network_rules(cli, runner):
    assert cli("update", "comfy-cli").exit_code == 0

    scripts = [run.script for run in wslcalls.scripts(runner.calls)]
    assert scripts.index("network_rules.sh") < scripts.index("network_check.sh")
    check = wslcalls.script(runner.calls, "network_check.sh")
    [update] = wslcalls.docker_execs(runner.calls)
    assert wslcalls.index(runner.calls, check.call) < wslcalls.index(runner.calls, update.call)


def test_update_all_stops_at_the_first_target_that_has_no_internet(cli, runner):
    offline(runner)

    result = cli("update", "all", "--json")

    assert result.exit_code == 1
    assert result.json["data"]["failed"] == "comfyui"
    assert result.json["data"]["completed"] == []


def test_a_test_that_cannot_run_warns_and_the_update_goes_on(cli, runner):
    offline(runner, 1, "")

    result = cli("update", "comfy-cli")

    assert result.exit_code == 0, result.stderr
    assert "could not be checked" in " ".join(result.stderr.split())


def test_an_update_whose_test_found_comfyui_stopped_says_it_was_not_checked(cli, runner):
    offline(runner, 0, "[info] ComfyUI is not running\n")

    result = cli("update", "comfy-cli")

    assert "could not be checked (ComfyUI is not running)" in " ".join(result.stderr.split())


def apt(runner):
    return [c.argv for c in wslcalls.commands(runner.calls) if c.argv[0] == "apt-get"]


def test_update_system_fails_when_the_package_lists_cannot_be_fetched(cli, runner):
    # Without the error mode, apt-get update exits 0 offline and the upgrade then finds nothing to do.
    refresh = ("apt-get", "update", "-o", "APT::Update::Error-Mode=any")
    runner.on(
        "wsl.exe", "-d", "comfy-docker", "-u", "root", "--cd", "/", "--exec", "env",
        "DEBIAN_FRONTEND=noninteractive", *refresh,
        returncode=100,
        stdout="W: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/x  Temporary failure resolving\n"
        "E: Some index files failed to download.\n",
    )  # fmt: skip

    result = cli("update", "system", "--json")

    assert result.exit_code == 1
    message = result.json["message"]
    assert "Temporary failure resolving" in message
    assert "Check that this PC is online" in message
    assert apt(runner) == [refresh]
