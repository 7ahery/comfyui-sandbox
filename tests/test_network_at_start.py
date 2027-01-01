"""Every start of the sandbox's container, wherever it happens, is followed by its network rules
(docs/adr/0012): another distro's Docker may have taken the network away since the last one. Before a
`compose up`, prepare_start.sh has had its say (the port, a container that lost its network)."""

import json

import pytest
from test_check import Machine
from test_install import install, machine
from test_update_sandbox import ANSWERS, ENV, set_env
from test_verify import ISOLATION_OUTPUT, own

import wslcalls
from comfyui_sandbox.runner import CommandTimeout

__all__ = ["install", "machine"]  # fixtures

PROJECT = "/home/comfy/comfyui-docker"
PS = ("wsl.exe", "-d", "comfy-docker", "-u", "comfy", "--cd", "/", "--exec", "env", "env", "--chdir", PROJECT)
READY = "[ok] ComfyUI answers (HTTP 200) after 1 min of waiting\n"


@pytest.fixture
def sandbox(runner, environ, home):
    Machine().script(runner, environ)
    own(home)
    path = home / ".comfyui-sandbox" / "installs.json"
    doc = json.loads(path.read_text("utf-8"))
    doc["installs"][0]["answers"] = ANSWERS.to_dict()  # `update setup` redeploys from them
    path.write_text(json.dumps(doc), "utf-8")
    set_env(runner, ENV)
    runner.on_script("wait_ready.sh", stdout=READY)
    runner.on_script("verify.sh", stdout=ISOLATION_OUTPUT)


def starts_and_rules(runner) -> list[str]:
    """In call order: "start" for each call that starts the container, "rules" for each network_rules.sh,
    "prepare" for each prepare_start.sh."""
    found = []
    for call in runner.calls:
        if wslcalls.compose_verb(call.argv) in ("up", "restart"):
            found.append("start")
        for run in wslcalls.scripts([call]):
            if run.script == "prepare_start.sh":
                found.append("prepare")
            elif run.script == "deploy_comfyui.sh":
                found.append("start")
            elif run.script == "network_rules.sh":
                assert (run.user, run.env) == ("root", {"SANDBOX": run.distro})
                found.append("rules")
    return found


UP = ["prepare", "start", "rules"]  # `compose up`, on its own or in deploy_comfyui.sh
RESTART = ["start", "rules"]  # `compose restart` keeps the container it has


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (("run", "--plain"), UP),
        (("rebuild",), UP),
        (("reinstall", "--confirm", "comfy-docker"), ["prepare", *UP, *RESTART]),
        (("backup",), UP),  # ComfyUI is stopped: it starts it for itself
        (("node", "install", "comfyui-impact-pack"), UP + RESTART),
        (("update", "comfyui"), UP + RESTART),
        (("update", "nodes"), UP + RESTART),
        (("update", "comfy-cli"), UP + RESTART),
        (("update", "setup"), UP),
    ],
)
def test_each_start_is_followed_by_the_rules(cli, runner, sandbox, command, expected):
    result = cli(*command)

    assert result.exit_code == 0, result.stderr
    assert starts_and_rules(runner) == expected


def test_restore_sets_the_rules_after_its_start_and_its_restart(cli, runner, sandbox):
    runner.on(
        "wsl.exe", "-d", "comfy-docker", "-u", "comfy", "--cd", "/", "--exec", "env", "ls",
        stdout="comfyui-20260101-120000.tar\n",
    )  # fmt: skip

    result = cli("restore", "--confirm", "comfy-docker", "--yes")

    assert result.exit_code == 0, result.stderr
    # the port is checked before any file is replaced, then before the start
    assert starts_and_rules(runner) == ["prepare", *UP, *RESTART]


def test_install_sets_the_rules_before_the_first_start_downloads_anything(install, runner):
    result = install("--yes")

    assert result.exit_code == 0, result.stderr
    assert starts_and_rules(runner) == UP + RESTART
    rules = next(r for r in wslcalls.scripts(runner.calls) if r.script == "network_rules.sh")
    wait = next(r for r in wslcalls.scripts(runner.calls) if r.script == "wait_ready.sh")
    assert wslcalls.index(runner.calls, rules.call) < wslcalls.index(runner.calls, wait.call)


def test_a_backup_of_a_running_comfyui_starts_nothing_and_touches_no_rules(cli, runner, sandbox):
    runner.on(*PS, "docker", "compose", "ps", "--status", "running", "--quiet", stdout="3f2a9c1d7e44\n")

    assert cli("backup").exit_code == 0

    assert starts_and_rules(runner) == []


@pytest.mark.parametrize("command", [("run", "--plain"), ("rebuild",)])
def test_rules_that_cannot_be_set_warn_and_the_start_goes_on(cli, runner, sandbox, command):
    runner.on_script("network_rules.sh", returncode=1, stderr="[error] the firewall rules could not be written\n")

    result = cli(*command)

    assert result.exit_code == 0, result.stderr
    said = " ".join(result.stderr.split())  # the console wraps long lines
    assert "Warning: The sandbox's network rules could not be set (the firewall rules could not be written)" in said
    assert "may have no internet" in said
    assert wslcalls.script(runner.calls, "wait_ready.sh")


def test_a_hung_docker_does_not_hold_the_start_up_for_ever(cli, runner, sandbox):
    def hang():
        raise CommandTimeout("wsl.exe did not answer")

    runner.on_script("network_rules.sh", then=hang)

    result = cli("rebuild")

    assert result.exit_code == 0, result.stderr
    assert "network rules could not be set" in " ".join(result.stderr.split())
    rules = wslcalls.script(runner.calls, "network_rules.sh")
    assert rules.call.timeout == 30
