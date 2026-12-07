#!/bin/sh
# Runs as root only long enough to seed the config folder, then drops to the fanoos user.
set -e
CONFIG_DIR=/app/config
mkdir -p "$CONFIG_DIR"
if [ ! -f "$CONFIG_DIR/watchlist.yaml" ]; then
  cp /app/defaults/watchlist.example.yaml "$CONFIG_DIR/watchlist.yaml"
  echo "fanoos: created $CONFIG_DIR/watchlist.yaml from the example; edit it to set your assets"
fi
[ -f "$CONFIG_DIR/watchlist.example.yaml" ] || cp /app/defaults/watchlist.example.yaml "$CONFIG_DIR/" || true
chmod a+r "$CONFIG_DIR"/*.yaml || true
exec setpriv --reuid=10001 --regid=10001 --clear-groups "$@"
