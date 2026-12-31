"""network_rules.sh: the sandbox's own ACCEPT and DROP rules in Docker's DOCKER-USER chain.

All WSL distros share one firewall, and a Docker that starts leaves the other distros' networks out of
its own chains. It keeps what is in DOCKER-USER (docs/adr/0012).
"""

from fake_firewall import Firewall, own_rules

OTHERS = [*own_rules("comfy2", "br-14ea91c7d1ca"), "-A DOCKER-USER -s 10.0.0.0/8 -j DROP", "-A DOCKER-USER -j RETURN"]


def apply(firewall: Firewall, **fake: str):
    return firewall.run("network_rules.sh", {"SANDBOX": "comfy"}, **fake)


def test_it_puts_the_accept_and_drop_rules_of_its_bridge_first(tmp_path):
    firewall = Firewall(tmp_path, OTHERS)

    done = apply(firewall)

    assert done.returncode == 0, done.stderr
    assert firewall.rules() == [*own_rules("comfy"), *OTHERS]


def test_doing_it_twice_leaves_one_set(tmp_path):
    firewall = Firewall(tmp_path)

    assert apply(firewall).returncode == 0
    assert apply(firewall).returncode == 0

    assert firewall.rules() == own_rules("comfy")


def test_the_old_rules_of_a_recreated_network_are_replaced(tmp_path):
    # "comfy" is a prefix of "comfy2": the other sandbox's rules must survive.
    firewall = Firewall(tmp_path, [*own_rules("comfy", "br-000000000000"), *OTHERS])

    done = apply(firewall)

    assert done.returncode == 0, done.stderr
    assert firewall.rules() == [*own_rules("comfy"), *OTHERS]


def test_a_bridge_named_in_the_network_options_is_used(tmp_path):
    firewall = Firewall(tmp_path)

    assert apply(firewall, bridge_name="br-comfy").returncode == 0

    assert firewall.rules() == own_rules("comfy", "br-comfy")


def test_the_shared_docker0_bridge_is_never_opened(tmp_path):
    firewall = Firewall(tmp_path, OTHERS)

    done = apply(firewall, bridge_name="docker0")

    assert done.returncode != 0
    assert "docker0" in done.stderr
    assert firewall.rules() == OTHERS


def test_a_container_without_a_network_changes_nothing_and_says_so(tmp_path):
    firewall = Firewall(tmp_path, OTHERS)

    done = apply(firewall, network="")

    assert done.returncode != 0
    assert "[error]" in done.stderr
    assert firewall.rules() == OTHERS


def test_a_missing_chain_or_a_refused_change_fails(tmp_path):
    firewall = Firewall(tmp_path, OTHERS)

    refused = apply(firewall, restore_fails="1")
    firewall.chain.unlink()
    missing = apply(firewall)

    assert refused.returncode != 0
    assert missing.returncode != 0 and "DOCKER-USER" in missing.stderr
