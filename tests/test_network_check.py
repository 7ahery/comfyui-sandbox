"""network_check.sh: whether the sandbox's container reaches the internet, and why not."""

import sys
from types import SimpleNamespace

import pytest
from fake_firewall import BRIDGE, Firewall, own_rules

from comfyui_sandbox.wsl import script_text


def check(firewall: Firewall, **fake: str):
    return firewall.run("network_check.sh", None, **fake)


def test_a_container_that_connects_is_fine(tmp_path):
    done = check(Firewall(tmp_path, own_rules("comfy")))

    assert done.returncode == 0, done.stdout
    assert done.stdout.startswith("[ok]")


@pytest.mark.parametrize(
    "docker_forward", ["", "-A DOCKER-FORWARD -i br-14ea91c7d1ca -j ACCEPT", f"-A DOCKER-FORWARD -i {BRIDGE} -o {BRIDGE} -j ACCEPT"]
)  # fmt: skip
def test_a_bridge_the_shared_firewall_accepts_nowhere_is_blocked(tmp_path, docker_forward):
    done = check(Firewall(tmp_path), docker_forward=docker_forward, connect_error="never asked")

    assert done.returncode == 3, done.stdout
    assert done.stdout.strip().splitlines()[-1].startswith("[error] ")
    assert "firewall" in done.stdout and "never asked" not in done.stdout


@pytest.mark.parametrize(
    ("rules", "fake"),
    [
        (own_rules("comfy"), {}),  # the sandbox's own rules accept it
        ([], {"docker_forward": f"-A DOCKER-FORWARD -i {BRIDGE} -j ACCEPT"}),  # Docker's own do
        ([], {"docker_forward": f"-A DOCKER-FORWARD -i {BRIDGE} ! -o {BRIDGE} -j ACCEPT"}),  # an older Docker's
        ([], {"policy": "ACCEPT"}),  # nothing is dropped
    ],
)
def test_a_firewall_that_lets_it_through_is_not_blamed(tmp_path, rules, fake):
    done = check(Firewall(tmp_path, rules), connect_error="[Errno 101] Network is unreachable", **fake)

    assert done.returncode == 4, done.stdout
    assert done.stdout.strip() == (
        "[error] the container could not connect to pypi.org: [Errno 101] Network is unreachable"
    )


@pytest.mark.parametrize("fake", [{"running": "false"}, {"docker_down": "1"}])
def test_nothing_is_tested_and_no_docker_started_without_a_running_container(tmp_path, fake):
    done = check(Firewall(tmp_path), connect_error="never asked", **fake)

    assert done.returncode == 0, done.stdout
    assert done.stdout.startswith("[info] ComfyUI is not running")


@pytest.mark.parametrize(
    "error", ["Error: No such object: comfyui", "Error response from daemon: No such container: comfyui"]
)
def test_a_container_that_does_not_exist_is_not_running(tmp_path, error):
    done = check(Firewall(tmp_path), inspect_error=error)

    assert done.returncode == 0, done.stdout
    assert done.stdout.startswith("[info] ComfyUI is not running")


@pytest.mark.parametrize(
    "error",
    [
        "permission denied while trying to connect to the Docker API",
        "dial unix /var/run/docker.sock: connect: no such file or directory",
    ],
)
def test_a_container_that_cannot_be_read_is_not_called_stopped(tmp_path, error):
    done = check(Firewall(tmp_path), inspect_error=error)

    assert done.returncode == 1, done.stdout
    assert done.stdout.strip() == f"[error] the container could not be read: {error}"


def test_a_test_cut_off_by_its_time_limit_counts_as_offline(tmp_path):
    done = check(Firewall(tmp_path, own_rules("comfy")), exec_code="142")  # 128 + SIGALRM

    assert done.returncode == 4, done.stdout
    assert "no answer within 3 seconds" in done.stdout


@pytest.mark.parametrize(
    ("code", "said"),
    [
        ("1", "Error response from daemon: container 3f2a is not running"),
        ("126", "OCI runtime exec failed: exec failed: unable to start container process"),
    ],
)
def test_a_test_that_never_ran_blames_no_network(tmp_path, code, said):
    done = check(Firewall(tmp_path, own_rules("comfy")), exec_code=code, connect_error=said)

    assert done.returncode == 1, done.stdout
    assert done.stdout.strip() == f"[error] the connection test could not run: {said}"


@pytest.mark.parametrize(("failure", "code"), [(OSError(101, "Network is unreachable"), 42), (None, None)])
def test_the_connection_test_has_an_exit_code_of_its_own_for_a_failed_connection(monkeypatch, failure, code):
    # The Python that runs in the container, with its network and alarm (which Windows lacks) stood in.
    source = script_text("network_check.sh").split("python -c '", 1)[1].split("' 2>&1", 1)[0]

    def connect(address, timeout):
        if failure:
            raise failure
        return SimpleNamespace(close=lambda: None)

    monkeypatch.setitem(sys.modules, "signal", SimpleNamespace(alarm=lambda seconds: None))
    monkeypatch.setitem(
        sys.modules,
        "socket",
        SimpleNamespace(
            AF_INET=2, getaddrinfo=lambda *a: [(0, 0, 0, "", ("192.0.2.1", 443))], create_connection=connect
        ),
    )
    exited = None
    try:
        exec(source, {})
    except SystemExit as exit_:
        exited = exit_.code

    assert exited == code
