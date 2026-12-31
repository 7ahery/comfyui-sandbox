# Runs as ROOT inside the distro, each time the sandbox's container has started. Idempotent.
# Required env: SANDBOX  the sandbox's name, which the rules carry in their comment
#
# All WSL distros share one firewall, and a Docker that starts leaves the other distros' networks out
# of its own chains, so with FORWARD's DROP policy they lose the internet. Docker keeps what is in
# DOCKER-USER, so the sandbox's own rules go there: for its own bridge only, and never an ACCEPT
# without the DROPs, because an ACCEPT there is final and skips Docker's own (docs/adr/0012).
: "${SANDBOX:?SANDBOX is required}"
fail() { echo "[error] $*" >&2; exit 1; }

# Looked up every time: compose gives the bridge a new name when it recreates the network.
# network_check.sh and verify.sh look the bridge up the same way (each script is streamed on its own):
# change the three together.
network=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{println .NetworkID}}{{end}}' comfyui) \
  || fail "the container's network could not be read"
network=${network%%$'\n'*}
[ -n "$network" ] || fail "the container has no network of its own"
bridge=$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' "$network") \
  || fail "the container's network could not be read"
bridge=${bridge:-br-${network:0:12}}
# docker0 and anything else not named br-* may be another distro's too.
case "$bridge" in br-*) ;; *) fail "the container's network uses $bridge, not a bridge of its own";; esac

chain=$(iptables -w -S DOCKER-USER) || fail "Docker's DOCKER-USER firewall chain could not be read"
comment="--comment \"comfyui-sandbox $SANDBOX\""
rules=(
  "-o $bridge -m conntrack --ctstate RELATED,ESTABLISHED -m comment $comment -j ACCEPT"
  "! -i $bridge -o $bridge -m comment $comment -j DROP"
  "-i $bridge -o br-+ -m comment $comment -j DROP"
  "-i $bridge -o docker0 -m comment $comment -j DROP"
  "-i $bridge -m comment $comment -j ACCEPT"
)

# One transaction: the old rules (found by their comment) go and the new ones arrive together.
{
  echo "*filter"
  printf '%s\n' "$chain" | grep -F -- " $comment " | sed 's/^-A /-D /' || true
  # -I puts a rule first, so the last one goes in first.
  for ((i = ${#rules[@]} - 1; i >= 0; i--)); do echo "-I DOCKER-USER ${rules[i]}"; done
  echo "COMMIT"
} | iptables-restore -w --noflush || fail "the firewall rules could not be written"
echo "[ok] network rules set for $bridge"
