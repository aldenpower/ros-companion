#!/usr/bin/env bash
# Run a command inside a throwaway headless Wayland session: Sway with no
# screen, no GPU and no input devices. Used by CI and handy locally:
#
#   scripts/headless-test.sh colcon test --packages-select companion_sim
#
# Sway is a wlroots compositor, so it also supports the layer-shell protocol
# the overlay mode needs.
set -euo pipefail

command -v sway >/dev/null || { echo "sway is not installed (apt install sway)"; exit 1; }

XDG_RUNTIME_DIR="$(mktemp -d)"
chmod 700 "$XDG_RUNTIME_DIR"
export XDG_RUNTIME_DIR
export WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1
unset WAYLAND_DISPLAY DISPLAY

sway -c /dev/null >"$XDG_RUNTIME_DIR/sway.log" 2>&1 &
SWAY_PID=$!
trap 'kill "$SWAY_PID" 2>/dev/null; rm -rf "$XDG_RUNTIME_DIR"' EXIT

socket=""
for _ in $(seq 100); do
    socket="$(ls "$XDG_RUNTIME_DIR" | grep -E '^wayland-[0-9]+$' | head -1 || true)"
    [ -n "$socket" ] && break
    sleep 0.1
done
if [ -z "$socket" ]; then
    echo "headless sway did not start:"; cat "$XDG_RUNTIME_DIR/sway.log"; exit 1
fi

export WAYLAND_DISPLAY="$socket" GDK_BACKEND=wayland GSK_RENDERER=cairo
echo "headless Wayland session ready: $WAYLAND_DISPLAY"
"$@"
