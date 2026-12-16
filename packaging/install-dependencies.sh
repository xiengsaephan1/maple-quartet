#!/bin/sh
set -eu
if ! command -v apt-get >/dev/null 2>&1; then
    echo 'Install glibc >=2.35, libX11, libXext, libXrender, libXft, libfontconfig, libxcb and libGL using your distribution package manager.' >&2
    exit 1
fi
sudo apt-get update
sudo apt-get install -y libx11-6 libxext6 libxrender1 libxft2 libfontconfig1 libxcb1 libgl1
