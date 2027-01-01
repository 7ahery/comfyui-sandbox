# Runs as ROOT inside the distro, read-only: does the sandbox's container reach the internet?
# The last line says what was found. Exit codes:
#   0  "[ok]" it does, or "[info]" ComfyUI is not running, so there is nothing to test
#   3  the shared firewall drops it (another distro's Docker left this network out, see network_rules.sh)
#   4  it can't connect for another reason
#   1  the test could not run (Docker refused it, or can't read the container), which says nothing about the network
# A test from the distro would prove nothing: it keeps its internet while its container has none.
fail() { local code=$1; shift; echo "[error] $*"; exit "$code"; }

# Asking a stopped Docker anything would start it (socket activation), which takes other distros'
# networks away.
stopped() { echo "[info] ComfyUI is not running"; exit 0; }
systemctl is-active --quiet docker || stopped
if ! running=$(docker inspect -f '{{.State.Running}}' comfyui 2>&1); then
  # No container is one that isn't running. Any other failure says nothing about it.
  case "$running" in *[Nn]"o such object"*|*[Nn]"o such container"*) stopped;; esac
  fail 1 "the container could not be read: ${running##*$'\n'}"
fi
grep -qx true <<< "$running" || stopped

# The firewall first: it costs no traffic and names the cause.
# network_rules.sh and verify.sh look the bridge up the same way (each script is streamed on its own):
# change the three together.
network=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{println .NetworkID}}{{end}}' comfyui 2>/dev/null) || network=""
network=${network%%$'\n'*}
if [ -n "$network" ]; then
  bridge=$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' "$network" 2>/dev/null) || bridge=""
  bridge=${bridge:-br-${network:0:12}}
  policy=$(iptables -w -S FORWARD 2>/dev/null) || policy=""
  accepted=$({ iptables -w -S DOCKER-FORWARD; iptables -w -S DOCKER-USER; } 2>/dev/null) || true
  # Accepts everything from the bridge: -i <bridge>, perhaps "to anywhere but itself" (an older Docker's
  # rule) and a comment, then ACCEPT.
  everything="^-A DOCKER-(FORWARD|USER) -i $bridge (! -o $bridge )?(-m comment --comment \"[^\"]*\" )?-j ACCEPT\$"
  if grep -qx -- '-P FORWARD DROP' <<< "$policy" && ! grep -qE -- "$everything" <<< "$accepted"; then
    fail 3 "another distro's Docker dropped the container's network from the firewall they share"
  fi
fi

# One IPv4 address, 3 seconds in all (the alarm covers the name lookup too): trying every address,
# as pip does, takes much longer to fail. A failed connection exits 42, and the alarm 142 (128 + SIGALRM):
# every other code is Docker's or Python's own, so the test never got an answer.
code=0
said=$(docker exec comfyui python -c '
import signal, socket, sys
signal.alarm(3)
try:
    address = socket.getaddrinfo("pypi.org", 443, socket.AF_INET)[0][4]
    socket.create_connection(address, 3).close()
except OSError as error:
    print(error)
    sys.exit(42)
' 2>&1) || code=$?
said=${said##*$'\n'}
case $code in
  0) echo "[ok] the container reaches the internet";;
  42|142) fail 4 "the container could not connect to pypi.org: ${said:-no answer within 3 seconds}";;
  *) fail 1 "the connection test could not run: ${said:-exit $code}";;
esac
