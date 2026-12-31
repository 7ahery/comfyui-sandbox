# Runs as the LINUX USER, before every `docker compose up`. Exits with:
#   0  ComfyUI can start (or its container is already up on PORT)
#   3  a program on Windows listens on PORT
#   4  a program in WSL listens on PORT (this distro or another, they share one network)
# Env: PORT  the port the container publishes on 127.0.0.1
#
# A start that finds the port taken leaves the container without a network, and Docker
# then starts it again without one: ComfyUI runs, but nothing reaches it. `compose up`
# keeps that container, so it is removed here and compose creates a new one. Only the
# container goes: data/ and the models folder are host folders.
: "${PORT:?PORT is required}"
C=comfyui

# "<running> <number of networks> <published port>", empty without a container. A stopped
# container keeps its network in this list, so 0 always means it was lost.
state=$(docker inspect -f '{{.State.Running}} {{len .NetworkSettings.Networks}}{{range .HostConfig.PortBindings}}{{range .}} {{.HostPort}}{{end}}{{end}}' "$C" 2>/dev/null) || state=""
read -r running networks published <<< "$state"
if [ "$networks" = 0 ]; then
  echo "[info] The ComfyUI container lost its network in an earlier start, creating a new one. Your files are kept."
  docker stop "$C" >/dev/null
  docker rm "$C" >/dev/null
elif [ "$running" = true ] && [ "$published" = "$PORT" ]; then
  exit 0  # it holds the port itself
fi

# Asked from inside the distro, where Docker binds the port. With WSL's mirrored networking
# that includes what listens on Windows. Without it, a Windows program doesn't stop the
# container from starting, and the Windows reach check reports it.
if timeout 5 bash -c "</dev/tcp/127.0.0.1/$PORT" 2>/dev/null; then
  # ss lists what listens in WSL, never what listens on Windows.
  [ -z "$(ss -ltnH "sport = :$PORT" 2>/dev/null || true)" ] || exit 4
  exit 3
fi
