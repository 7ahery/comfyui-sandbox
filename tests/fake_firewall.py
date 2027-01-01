"""The distro's Docker and firewall for the network scripts, in real bash: a fake `docker`, `systemctl`,
`iptables` and `iptables-restore` whose DOCKER-USER chain is a file, so a test can read what a script left."""

import subprocess
from pathlib import Path

from comfyui_sandbox.wsl import script_stdin, script_text
from toolchain import bash

NETWORK_ID = "8734b2856069aaaaaaaaaaaaaaaaaaaa"
BRIDGE = "br-8734b2856069"

# `iptables -C DOCKER-USER <args>`: is this rule among those on stdin? The comment is quoted as `-S` prints it.
# Shared with the verify.sh tests.
HAS_RULE = r"""
has_rule(){
  local arg line="-A DOCKER-USER" quote=0
  for arg in "$@"; do
    [ $quote = 0 ] || arg="\"$arg\""
    quote=0; [ "$arg" != --comment ] || quote=1
    line+=" $arg"
  done
  grep -qxF -- "$line"
}
"""

FAKES = r"""
docker(){
  case "$*" in
    *"{{.State.Running}} comfyui") [ -z "${FAKE_INSPECT_ERROR:-}" ] || { echo "$FAKE_INSPECT_ERROR" >&2; return 1; }
      echo "${FAKE_RUNNING:-true}";;
    *"{{range .NetworkSettings.Networks}}"*) [ -z "$FAKE_NETWORK" ] || printf '%s\n' "$FAKE_NETWORK";;
    "network inspect"*) echo "${FAKE_BRIDGE_NAME:-}";;
    "exec comfyui python -c "*) [ -z "${FAKE_CONNECT_ERROR:-}${FAKE_EXEC_CODE:-}" ] \
      || { echo "${FAKE_CONNECT_ERROR:-}"; return "${FAKE_EXEC_CODE:-42}"; };;
    *) echo "unexpected docker call: $*" >&2; return 1;;
  esac
}
systemctl(){ [ "${FAKE_DOCKER_DOWN:-}" != 1 ]; }
iptables(){
  [ "$1" = -w ] && shift
  case "$*" in
    "-S FORWARD") echo "-P FORWARD ${FAKE_POLICY:-DROP}";;
    "-S DOCKER-FORWARD") printf '%s\n' "-N DOCKER-FORWARD" "${FAKE_DOCKER_FORWARD:-}";;
    "-S DOCKER-USER") [ -e "$CHAIN" ] || { echo "iptables: No chain/target/match by that name." >&2; return 1; }
      echo "-N DOCKER-USER"; cat "$CHAIN";;
    *) echo "unexpected iptables call: $*" >&2; return 1;;
  esac
}
iptables-restore(){
  [ "$*" = "-w --noflush" ] || { echo "unexpected iptables-restore call: $*" >&2; return 1; }
  [ "${FAKE_RESTORE_FAILS:-}" != 1 ] || { echo "iptables-restore: line 2 failed" >&2; return 1; }
  local line rules=() i table="" committed=""
  mapfile -t rules < "$CHAIN"
  while IFS= read -r line; do
    case "$table$line" in
      "*filter") table="filter: "; continue;;
      "filter: COMMIT") committed=1; table=""; continue;;
      "filter: "*) ;;
      *) echo "iptables-restore: no table for: $line" >&2; return 1;;
    esac
    case "$line" in
      "-D DOCKER-USER "*)
        for i in "${!rules[@]}"; do
          [ "${rules[$i]}" = "-A ${line#-D }" ] && { unset "rules[$i]"; rules=("${rules[@]}"); continue 2; }
        done
        echo "iptables-restore: no such rule: $line" >&2; return 1;;
      "-I DOCKER-USER "*)
        rules=("-A DOCKER-USER ${line#-I DOCKER-USER }" "${rules[@]}");;
      *) echo "iptables-restore: unexpected line: $line" >&2; return 1;;
    esac
  done
  # Nothing changes without the COMMIT: the rules go in together or not at all.
  [ -n "$committed" ] || { echo "iptables-restore: COMMIT expected" >&2; return 1; }
  : > "$CHAIN"
  [ ${#rules[@]} -eq 0 ] || printf '%s\n' "${rules[@]}" > "$CHAIN"
}
"""


class Firewall:
    """DOCKER-USER as a file, and the network scripts run against it."""

    def __init__(self, folder: Path, rules: list[str] | None = None) -> None:
        self.chain = folder / "docker-user"
        self.write(rules or [])

    def write(self, rules: list[str]) -> None:
        self.chain.write_text("".join(f"{rule}\n" for rule in rules), "utf-8", newline="\n")

    def rules(self) -> list[str]:
        return self.chain.read_text("utf-8").splitlines()

    def run(self, script: str, env: dict[str, str] | None = None, **fake: str) -> subprocess.CompletedProcess:
        """Run package script `script` as the CLI streams it, `fake` setting the fakes' FAKE_* variables."""
        done = subprocess.run(
            [bash(), "-s"],
            input=FAKES.encode() + script_stdin(script, script_text(script), env or {}),
            env={
                "PATH": "/usr/bin:/bin",
                "CHAIN": self.chain.as_posix(),
                "FAKE_NETWORK": NETWORK_ID,
                **{f"FAKE_{key.upper()}": value for key, value in fake.items()},
            },
            capture_output=True,
            timeout=60,
        )
        result = subprocess.CompletedProcess(done.args, done.returncode, done.stdout.decode(), done.stderr.decode())
        assert "command not found" not in result.stderr, result.stderr
        assert "unexpected" not in result.stderr, result.stderr
        return result


def own_rules(sandbox: str, bridge: str = BRIDGE) -> list[str]:
    """A sandbox's rules as `iptables -S DOCKER-USER` prints them, in order."""
    comment = f'-m comment --comment "comfyui-sandbox {sandbox}"'
    return [
        f"-A DOCKER-USER -o {bridge} -m conntrack --ctstate RELATED,ESTABLISHED {comment} -j ACCEPT",
        f"-A DOCKER-USER ! -i {bridge} -o {bridge} {comment} -j DROP",
        f"-A DOCKER-USER -i {bridge} -o br-+ {comment} -j DROP",
        f"-A DOCKER-USER -i {bridge} -o docker0 {comment} -j DROP",
        f"-A DOCKER-USER -i {bridge} {comment} -j ACCEPT",
    ]
