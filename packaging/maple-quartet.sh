#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "${1:-}" != "--diagnostics" ] && [ "${1:-}" != "--version" ]; then
    if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
        echo 'A graphical session is required. Use --diagnostics for console mode.' >&2
        exit 2
    fi
fi
exec "$HERE/MapleQuartet" "$@"
