"""verify.sh's container checklist, in real bash against a fake `docker`.

The README promises that `verify` checks each isolation layer on the running system. These cover the
layers the container holds that a redeploy with other settings could lose: its own network and
namespaces, and exactly two mounts, the models folder being one of its own.
"""

import subprocess

import pytest
from fake_firewall import BRIDGE, NETWORK_ID, own_rules

from comfyui_sandbox.wsl import script_text
from toolchain import bash

MODES = "network=comfyui-docker_default pid= ipc=private uts= userns="
MOUNTS = "/home/comfy/comfyui-docker/data->/workspace\n/home/comfy/comfyui-models->/models"

FAKE_DOCKER = r"""
docker(){
  case "$*" in
    "inspect -f {{.State.Running}} comfyui") echo true;;
    "port comfyui 8188") echo 127.0.0.1:8188;;
    "exec comfyui id -u") echo 1000;;
    *"{{.HostConfig.Privileged}}"*) echo false;;
    *RestartPolicy*) echo no;;
    *CapDrop*) echo "[ALL]";;
    *SecurityOpt*) echo "[no-new-privileges:true]";;
    *NetworkMode*) printf '%s\n' "$FAKE_MODES";;
    *Mounts*) printf '%s\n' "$FAKE_MOUNTS";;
    "exec comfyui printenv COMFY_ARGS") echo --enable-manager;;
    *"{{range .NetworkSettings.Networks}}"*) printf '%s\n' "$FAKE_NETWORK";;
    "network inspect"*) echo;;
    *) echo "unexpected docker call: $*" >&2; return 1;;
  esac
}
curl(){ echo 200; }
iptables(){
  [ "$2 $3" = "-C DOCKER-USER" ] || { echo "unexpected docker call: iptables $*" >&2; return 1; }
  shift 3
  local arg line="-A DOCKER-USER" quote=0
  for arg in "$@"; do
    [ $quote = 0 ] || arg="\"$arg\""
    quote=0; [ "$arg" != --comment ] || quote=1
    line+=" $arg"
  done
  grep -qxF -- "$line" <<< "$FAKE_RULES"
}
"""


RULES = own_rules("comfy")


def container_checks(modes: str = MODES, mounts: str = MOUNTS, rules: list[str] = RULES) -> subprocess.CompletedProcess:
    script = script_text("verify.sh")
    helpers = script.split('echo "== WSL isolation =="', 1)[0]
    container = 'echo "== ComfyUI container =="' + script.split('echo "== ComfyUI container =="', 1)[1]
    done = subprocess.run(
        [bash(), "-s"],
        input=FAKE_DOCKER + helpers + container,
        env={
            "PATH": "/usr/bin:/bin",
            "GPU_MODE": "cpu",
            "SANDBOX": "comfy",
            "FAKE_MODES": modes,
            "FAKE_MOUNTS": mounts,
            "FAKE_NETWORK": NETWORK_ID,
            "FAKE_RULES": "\n".join(rules),
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "command not found" not in done.stderr, done.stderr
    assert "unexpected docker call" not in done.stderr, done.stderr
    return done


def test_a_container_with_its_own_namespaces_and_two_mounts_passes():
    done = container_checks()

    assert done.returncode == 0, done.stdout
    assert "[PASS] own network and namespaces (no host networking)" in done.stdout
    assert "[PASS] only data/ and the models folder mounted" in done.stdout


@pytest.mark.parametrize(
    ("modes", "shared"),
    [
        ("network=host pid= ipc=private uts= userns=", "network"),
        ("network=comfyui-docker_default pid=host ipc=host uts= userns=", "pid ipc"),
        ("network=comfyui-docker_default pid= ipc=private uts=host userns=host", "uts userns"),
    ],
)
def test_host_networking_or_a_shared_namespace_fails(modes, shared):
    done = container_checks(modes=modes)

    assert done.returncode == 1, done.stdout
    assert f"[FAIL] shares the distro's namespaces: {shared}" in done.stdout
    assert "[HINT] Redeploy the container: 'comfyui-sandbox rebuild'." in done.stdout


def test_unreadable_namespace_modes_fail_rather_than_pass():
    done = container_checks(modes="")

    assert done.returncode == 1, done.stdout
    assert "[FAIL] network and namespace modes could not be read" in done.stdout


@pytest.mark.parametrize("mount", ["/home/comfy->/home", "/var/run/docker.sock->/var/run/docker.sock"])
def test_a_third_mount_fails(mount):
    done = container_checks(mounts=f"{MOUNTS}\n{mount}")

    assert done.returncode == 1, done.stdout
    assert "[FAIL] unexpected mounts" in done.stdout or "[FAIL] docker.sock mounted" in done.stdout


def test_unreadable_mounts_fail_rather_than_pass():
    done = container_checks(mounts="")

    assert done.returncode == 1, done.stdout
    assert "[FAIL] the container's mounts could not be read" in done.stdout


@pytest.mark.parametrize("models", ["/etc", "/usr/share/models", "/home/comfy/.local", "/home/comfy/comfyui-backups"])
def test_a_models_folder_custom_nodes_could_use_against_the_distro_fails(models):
    # A sandbox whose models folder was chosen before intake refused these is caught here.
    done = container_checks(mounts=f"/home/comfy/comfyui-docker/data->/workspace\n{models}->/models")

    assert done.returncode == 1, done.stdout
    assert f"[FAIL] the models folder {models} is a system, hidden or backups folder" in done.stdout
    assert "config --models-path ~/comfyui-models" in done.stdout


@pytest.mark.parametrize("models", ["/mnt/models", "/data/my models"])
def test_a_windows_models_mount_or_a_folder_of_its_own_passes(models):
    done = container_checks(mounts=f"/home/comfy/comfyui-docker/data->/workspace\n{models}->/models")

    assert done.returncode == 0, done.stdout


def test_the_network_rules_of_the_containers_bridge_pass():
    done = container_checks()

    assert done.returncode == 0, done.stdout
    assert f"[PASS] network rules for {BRIDGE} are in place" in done.stdout


@pytest.mark.parametrize("rules", [[], own_rules("comfy", "br-000000000000"), own_rules("comfy2")])
def test_missing_network_rules_warn_with_the_way_back(rules):
    done = container_checks(rules=rules)

    assert done.returncode == 0, done.stdout  # isolation doesn't depend on them
    assert f"[WARN] network rules for {BRIDGE} are missing" in done.stdout
    assert "[HINT] Stop ComfyUI and start it again" in done.stdout


@pytest.mark.parametrize("dropped", [1, 2, 3])
def test_an_accept_rule_without_its_drops_fails(dropped):
    done = container_checks(rules=[rule for i, rule in enumerate(RULES) if i != dropped])

    assert done.returncode == 1, done.stdout
    assert f"[FAIL] network rules for {BRIDGE} accept traffic without their drop rules" in done.stdout
