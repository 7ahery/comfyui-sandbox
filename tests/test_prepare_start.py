"""Before every start of the container: its port must be free, and a container that lost its network
is removed so compose creates a new one (`steps.prepare_start`, `prepare_start.sh`).

A start that finds the port taken leaves the container without a network. Docker then starts it again
without one, port or no port, and nothing reaches ComfyUI however long the start waits.
"""

import json
import socket
import subprocess
from pathlib import Path

import pytest
from test_check import Machine
from test_update_sandbox import ANSWERS, ENV, set_env
from test_verify import ISOLATION_OUTPUT, own

import comfyui_sandbox
import wslcalls
from comfyui_sandbox.winapi import PortOwner
from fakes import FakeContainer
from toolchain import bash

SCRIPT = Path(comfyui_sandbox.__file__).parent / "distro" / "prepare_start.sh"
ON_WINDOWS, IN_WSL = 3, 4

# -- the script, against a fake docker and a real port ------------------------------------------------


@pytest.fixture
def listener():
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()[1]


@pytest.fixture
def free_port():
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
    return port


def prepare(tmp_path: Path, port: int, inspected: str | None, *, in_wsl: bool = False) -> tuple[int, str, list[str]]:
    """(exit code, output, the docker commands that change something). inspected: what `docker inspect`
    says, as "<running> <number of networks> <published port>", or None when there is no container. in_wsl: whether `ss` lists the port's listener."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker-log"
    log.touch()
    answer = "exit 1" if inspected is None else f'echo "{inspected}"; exit 0'
    (bin_dir / "docker").write_text(
        f'#!/bin/sh\nif [ "$1" = inspect ]; then {answer}; fi\necho "$*" >> "{log.as_posix()}"\n', newline="\n"
    )
    (bin_dir / "ss").write_text(f"#!/bin/sh\n{'echo LISTEN' if in_wsl else ':'}\n", newline="\n")
    for fake in bin_dir.iterdir():
        fake.chmod(0o755)
    env = {"PATH": f"{bin_dir.as_posix()}:/usr/bin:/bin", "PORT": str(port)}
    done = subprocess.run(
        [bash(), "-e", "-o", "pipefail", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60
    )
    return done.returncode, done.stdout + done.stderr, log.read_text().splitlines()


@pytest.mark.parametrize("inspected", [None, "false 1 8188"])
def test_a_free_port_and_a_healthy_or_missing_container_change_nothing(tmp_path, free_port, inspected):
    assert prepare(tmp_path, free_port, inspected) == (0, "", [])


@pytest.mark.parametrize("inspected", [None, "false 1 8188"])
@pytest.mark.parametrize("in_wsl, expected", [(False, ON_WINDOWS), (True, IN_WSL)])
def test_a_taken_port_is_reported_with_the_side_it_is_on(tmp_path, listener, inspected, in_wsl, expected):
    code, _, changes = prepare(tmp_path, listener, inspected, in_wsl=in_wsl)

    assert (code, changes) == (expected, [])


def test_a_running_container_holds_its_own_port(tmp_path, listener):
    assert prepare(tmp_path, listener, f"true 1 {listener}") == (0, "", [])


def test_a_running_container_about_to_move_to_a_taken_port_is_left_alone(tmp_path, listener):
    # `.env` names another port than the running container's: compose would replace the container and
    # then fail to bind the port, which is what loses the network.
    code, _, changes = prepare(tmp_path, listener, f"true 1 {listener - 1}", in_wsl=True)

    assert (code, changes) == (IN_WSL, [])


def test_a_running_container_can_move_to_a_free_port(tmp_path, free_port):
    assert prepare(tmp_path, free_port, f"true 1 {free_port - 1}") == (0, "", [])


@pytest.mark.parametrize("inspected", ["false 0 8188", "true 0 8188"])
def test_a_container_without_a_network_is_removed(tmp_path, free_port, inspected):
    code, said, changes = prepare(tmp_path, free_port, inspected)

    assert code == 0, said
    assert changes == ["stop comfyui", "rm comfyui"]
    assert "lost its network" in said


# -- the commands that start the container ------------------------------------------------------------


@pytest.fixture
def distro(runner, environ, home):
    Machine().script(runner, environ)
    own(home)
    path = home / ".comfyui-sandbox" / "installs.json"
    doc = json.loads(path.read_text("utf-8"))
    doc["installs"][0].update(answers=ANSWERS.to_dict())  # `update setup` needs them
    path.write_text(json.dumps(doc), "utf-8")
    set_env(runner, ENV.replace("9000", "8188"))
    runner.on_script("verify.sh", stdout=ISOLATION_OUTPUT)
    runner.on_script("wait_ready.sh", stdout="[ok] ComfyUI answers (HTTP 200) after 0 min of waiting\n")
    runner.on_match(lambda argv: argv[-3:-1] == ("ls", "-1"), lambda argv: (0, BACKUP + "\n"))
    return FakeContainer(runner, running=False)


BACKUP = "comfyui-20260101-100000.tar"
STARTS = [
    ("run",),
    ("rebuild",),
    ("backup",),
    ("restore", "--backup", BACKUP, "--confirm", "comfy-docker"),
    ("update", "comfyui"),
    ("update", "setup"),
    ("node", "install", "comfyui-impact-pack"),
    ("reinstall", "--confirm", "comfy-docker"),
]


@pytest.mark.parametrize("args", STARTS, ids=" ".join)
def test_a_taken_port_stops_the_command_before_the_container_starts(cli, runner, winapi, distro, args):
    runner.on_script("prepare_start.sh", returncode=ON_WINDOWS)
    winapi.port_owners[8188] = PortOwner(73080, "python.exe")

    result = cli(*args, "--json")

    assert result.exit_code == 1, result.stderr
    assert "up" not in distro.history and "deploy" not in distro.history
    message = result.json["message"]
    assert "Port 8188 is already used by python.exe (PID 73080)" in message
    assert "comfyui-sandbox config --port <n>" in message


@pytest.mark.parametrize("args", STARTS, ids=" ".join)
def test_every_start_is_prepared_first(cli, runner, distro, args):
    prepared = []
    runner.on_script("prepare_start.sh", then=lambda: prepared.append(list(distro.history)))

    cli(*args, "--json")

    start = next(i for i, verb in enumerate(distro.history) if verb in ("up", "deploy"))
    assert any(len(before) == start for before in prepared)  # nothing ran between it and the start


@pytest.mark.parametrize(
    "args, change",
    [
        (("reinstall", "--confirm", "comfy-docker"), ("rm",)),
        (("restore", "--backup", BACKUP, "--confirm", "comfy-docker"), ("tar",)),
    ],
    ids=["reinstall", "restore"],
)
def test_data_is_untouched_when_the_port_is_taken(cli, runner, distro, args, change):
    runner.on_script("prepare_start.sh", returncode=ON_WINDOWS)

    assert cli(*args).exit_code == 1

    assert [c.argv for c in wslcalls.commands(runner.calls) if c.argv[:1] == change] == []


def test_a_holder_in_wsl_is_never_blamed_on_a_windows_program(cli, runner, winapi, distro):
    runner.on_script("prepare_start.sh", returncode=IN_WSL)
    winapi.port_owners[8188] = PortOwner(9, "wslrelay.exe")

    message = cli("run", "--json").json["message"]

    assert "used by another program in WSL" in message and "wslrelay" not in message


def test_a_holder_windows_cannot_name_is_still_described(cli, runner, distro):
    runner.on_script("prepare_start.sh", returncode=ON_WINDOWS)

    assert "used by another program on Windows" in cli("run", "--json").json["message"]


def ports_checked(runner) -> set[str]:
    return {s.env["PORT"] for s in wslcalls.scripts(runner.calls) if s.script == "prepare_start.sh"}


@pytest.mark.parametrize("env, port", [("COMFY_PORT=9100\n", "9100"), ("PUID=1000\n", "8188")])
def test_the_port_checked_is_the_one_compose_publishes(cli, runner, home, distro, env, port):
    record_port(home, 9000)  # only what the last start used
    set_env(runner, env)

    cli("rebuild")

    assert ports_checked(runner) == {port}


def test_update_setup_checks_the_port_it_is_about_to_write(cli, runner, home, distro):
    record_port(home, 9000)
    set_env(runner, ENV.replace("COMFY_PORT=9000\n", ""))  # the merge adds the answers' port, 8188

    cli("update", "setup")

    assert ports_checked(runner) == {"8188"}


def record_port(home, port: int) -> None:
    path = home / ".comfyui-sandbox" / "installs.json"
    doc = json.loads(path.read_text("utf-8"))
    doc["installs"][0]["port"] = port
    path.write_text(json.dumps(doc), "utf-8")
