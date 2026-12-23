#!/bin/bash
# Regenerates the SVGs here and the PNGs in ../../images. Needs python3 and Chrome.
set -e
cd "$(dirname "$0")"
for d in arc-burst guide-jobs guide-open guide-placement; do
  [ -f $d.py ] || continue
  python3 $d.py
  read -r w h < <(sed -nE '1s/.* width="([0-9]+)" height="([0-9]+)".*/\1 \2/p' $d.svg)
  google-chrome --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
    --window-size=$w,$h --screenshot="$PWD/../../images/$d.png" "file://$PWD/$d.svg" 2>/dev/null
done
