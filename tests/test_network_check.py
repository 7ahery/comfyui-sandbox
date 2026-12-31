"""network_check.sh: whether the sandbox's container reaches the internet, and why not."""

import pytest
from fake_firewall import BRIDGE, Firewall, own_rules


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
        ([], {"policy": "ACCEPT"}),  # nothing is dropped
    ],
)
def test_a_firewall_that_lets_it_through_is_not_blamed(tmp_path, rules, fake):
    done = check(Firewall(tmp_path, rules), connect_error="[Errno 101] Network is unreachable", **fake)

    assert done.returncode == 4, done.stdout
    assert "pypi.org" in done.stdout and "Network is unreachable" in done.stdout


@pytest.mark.parametrize("fake", [{"running": "false"}, {"docker_down": "1"}])
def test_nothing_is_tested_and_no_docker_started_without_a_running_container(tmp_path, fake):
    done = check(Firewall(tmp_path), connect_error="never asked", **fake)

    assert done.returncode == 0, done.stdout
    assert done.stdout.startswith("[info] ComfyUI is not running")
