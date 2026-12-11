#!/usr/bin/env bash
set -euo pipefail

NAME=ros-companion
IMAGE=ros-companion:jazzy
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    # Host networking: works even when the bridge/veth driver is unavailable.
    docker build --network=host -t "$IMAGE" -f "$ROOT/docker/Dockerfile" "$ROOT"
fi

if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
    exec docker exec -it "$NAME" bash
fi

# Share the host's Wayland socket so GTK can open a window on Hyprland.
exec docker run -it --rm --name "$NAME" \
    --net=host --ipc=host \
    -e WAYLAND_DISPLAY="$WAYLAND_DISPLAY" \
    -e XDG_RUNTIME_DIR=/tmp/xdg \
    -e GDK_BACKEND=wayland \
    -v "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY:/tmp/xdg/$WAYLAND_DISPLAY" \
    -v "$ROOT:/ws/src/ros-companion" \
    "$IMAGE" bash
