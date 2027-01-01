# The sandbox's safety rules are enforced in code

The point of the project is an isolated ComfyUI, so these rules hold everywhere and the CLI enforces them. Don't relax one to make a feature easier: a change that needs to is a new decision.

- Never weaken isolation: no automount or interop in the distro, no extra Windows mounts, no binding to `0.0.0.0`, no `privileged`, host networking, extra capabilities or `docker.sock`. `config` refuses values that would do any of these (`commands.config.check_isolation`).
- The models folder is mounted read-write into the container, so it is a folder of its own: never a system folder of the distro, a hidden folder or the backups folder. `install` and `config` refuse those (`intake.parse_wsl_models_path`), the scripts that create and mount it refuse them too, and `verify` fails on one.
- Never type, store or echo passwords. The Linux user has none; root tasks use `wsl -u root`.
- Never install a Linux NVIDIA driver in the distro.
- Prefer `wsl --terminate <distro>`. `wsl --shutdown` stops the user's other distros, so it needs confirmation ([0009](0009-destructive-actions-need-the-sandbox-name.md)).
- Never touch a distro that isn't in `installs.json` ([0005](0005-installs-json-records-and-env-decides.md)).
- The uninstall report prints counts only, never file names or paths.
- A sandbox may add rules to the firewall it shares with other distros, only for its own bridge, and a DROP always comes with an ACCEPT (see below).

## The sandbox's rules in the shared firewall

All WSL distros share one network namespace, so one set of firewall chains. A Docker daemon that starts rebuilds Docker's chains with its own networks only, and `FORWARD` drops by default, so every other distro's containers lose the internet. Docker creates the `DOCKER-USER` chain and leaves what is in it alone, so each time the CLI starts a sandbox's container it puts the sandbox's rules there (`distro/network_rules.sh`):

- only for that sandbox's own bridge (`br-...`, never `docker0`), each rule carrying the sandbox's name in its comment. Its old rules are replaced, and no other rule is touched.
- an ACCEPT in `DOCKER-USER` is final and skips Docker's own DROP rules, so the ACCEPT rules never go in without the DROP rules that keep other containers out and this one in. Both go in as one transaction.
- the DROP rules name Docker's default bridges, `br-...` and `docker0`. Another distro's network with a bridge name of its own (`com.docker.network.bridge.name`) is not covered: only the rules that distro's Docker sets against direct access to its containers keep the sandbox out. Accepting only traffic to the uplink instead would take the internet away whenever the uplink changes (a VPN, another adapter), which is the fault these rules fix.

Isolation doesn't depend on these rules: when they can't be set, the start goes on with a warning. `verify` checks them while ComfyUI runs.

## Temporary exception: startup isolation warnings

Until a distro-scoped remedy for WSL interop is available and validated, each new ComfyUI run checks isolation, warns if it fails or cannot be verified, and still launches. The run window keeps the warning visible. WSL interop handlers can be shared across distros, so disabling a shared handler would violate the ownership boundary above. The sandbox keeps its own interop settings disabled and leaves shared handlers alone.

This exception applies only to startup gating. Full `verify` and install's verification step still fail when isolation fails or cannot be verified. Remove this exception and restore startup enforcement once the remedy establishes isolation within the sandbox without affecting other distros. The startup behavior is specified in [docs/scripting.md](../scripting.md#run-start-stop-and-open).

Related: [PR #2](https://github.com/7ahery/comfyui-sandbox/pull/2).
