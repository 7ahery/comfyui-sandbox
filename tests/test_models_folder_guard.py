"""The scripts that make and mount the models folder refuse the same folders intake does, in real bash.

harden.sh (as root) creates the models folder, `chown -R`s it to the Linux user, and the container mounts
it read-write. A system folder, a hidden one or the backups folder there would hand the distro's own
files to whatever runs inside ComfyUI, so each script refuses them itself, whatever the CLI checked.
Only the scripts' guards run here: the rest of them needs a real distro.
"""

import subprocess

import pytest

from comfyui_sandbox.wsl import script_text
from toolchain import bash

REFUSED = [
    "/etc",
    "/etc/models",
    "/usr/share/models",
    "/var/lib/docker",
    "/root/models",
    "/mnt/c/models",
    "/tmp/models",
    "/home/comfy/.ssh",
    "/home/comfy/.local/bin",
    "/data/.models",
    "/home/comfy/comfyui-backups",
    "/home/comfy/comfyui-backups/models",
]
ALLOWED = ["/home/comfy/comfyui-models", "/home/comfy/my models", "/data/models", "/opt/models", "/etcetera"]


def run(script: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    done = subprocess.run(
        [bash(), "-s"],
        input=script + '\necho "[ok] guard passed"\n',
        env={"PATH": "/usr/bin:/bin", **env},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert "command not found" not in done.stderr, done.stderr
    return done


def harden_guard(models_dir: str) -> subprocess.CompletedProcess:
    # The wsl branch's checks, from finding the home folder to the first change they guard.
    body = script_text("harden.sh").split('  home=$(getent passwd "$LINUX_USER"', 1)[1]
    body = '  home=$(getent passwd "$LINUX_USER"' + body.split('  mountpoint -q "$MNT" && umount', 1)[0]
    fake = 'getent(){ echo "comfy:x:1000:1000::/home/comfy:/bin/bash"; }\n'
    return run(fake + body, {"LINUX_USER": "comfy", "MODELS_DIR": models_dir})


def deploy_guard(models_dir: str) -> subprocess.CompletedProcess:
    # Everything before the script first touches Docker or the project folder.
    body = script_text("deploy_comfyui.sh").split('[ "$(id -u)" = 0 ]', 1)[0]
    return run(body, {"PAYLOAD": "x", "HOME": "/home/comfy", "MODELS_DIR": models_dir})


@pytest.mark.parametrize("guard", [harden_guard, deploy_guard])
@pytest.mark.parametrize("models_dir", REFUSED)
def test_a_system_hidden_or_backups_folder_is_refused_by_the_script(guard, models_dir):
    done = guard(models_dir)

    assert done.returncode == 1, done.stdout + done.stderr
    assert "must not be a system, hidden or backups folder" in done.stderr
    assert "[ok] guard passed" not in done.stdout


@pytest.mark.parametrize("guard", [harden_guard, deploy_guard])
@pytest.mark.parametrize("models_dir", ALLOWED)
def test_a_folder_of_its_own_passes_the_script_guard(guard, models_dir):
    done = guard(models_dir)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "[ok] guard passed" in done.stdout


def test_the_windows_models_mount_still_passes_the_deploy_guard():
    # Windows mode: harden.sh mounts the chosen Windows folder at /mnt/models, and deploy points there.
    done = deploy_guard("/mnt/models")

    assert done.returncode == 0, done.stdout + done.stderr
