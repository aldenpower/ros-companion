#!/usr/bin/env bash
# Start (or attach to) the dev container. Run it again in another terminal
# to get a second shell in the same container.
set -euo pipefail

NAME=ros-companion
IMAGE=ros-companion:jazzy
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    # Host networking: works even when the bridge/veth driver is unavailable.
    docker build --network=host -t "$IMAGE" "$ROOT/docker"
fi

if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
    exec docker exec -it "$NAME" bash
fi

# Share the host's Wayland socket so GTK can open a window on Hyprland.
exec docker run -it --rm --name "$NAME" \
    --net=host --ipc=host \
    -v "$ROOT:/ws/src/ros-companion" \
    "$IMAGE" bash
