#!/usr/bin/env bash
# Build and install gtk4-layer-shell (needed by companion_overlay).
# Ubuntu 24.04 doesn't package it. Same recipe as docker/Dockerfile.
set -euo pipefail
VERSION="${1:-1.0.4}"
apt-get install -y --no-install-recommends \
    git meson ninja-build pkg-config libgtk-4-dev libwayland-dev \
    wayland-protocols libgirepository1.0-dev gobject-introspection
src="$(mktemp -d)"
git clone --depth 1 --branch "v$VERSION" https://github.com/wmww/gtk4-layer-shell "$src"
meson setup "$src/build" "$src" --prefix=/usr -Dexamples=false -Ddocs=false \
    -Dtests=false -Dvapi=false -Dintrospection=true
ninja -C "$src/build" install
ldconfig
rm -rf "$src"
