#!/bin/sh
set -eu
if ! command -v apt-get >/dev/null 2>&1; then
    echo 'Install glibc >=2.35, libX11, libXtst, libXext, libXrender, libXft, libfontconfig, libxcb, libGL, libpulse-simple and Tesseract with English data using your distribution package manager.' >&2
    exit 1
fi
sudo apt-get update
sudo apt-get install -y libx11-6 libxtst6 libxext6 libxrender1 libxft2 libfontconfig1 libxcb1 libgl1 libpulse0 tesseract-ocr tesseract-ocr-eng
