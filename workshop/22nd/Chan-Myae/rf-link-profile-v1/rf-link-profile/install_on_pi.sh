#!/bin/sh
# Builds and starts the extension directly on the Raspberry Pi. Needs internet once.
set -e
cd "$(dirname "$0")"
docker build -t rf-link-profile:1.7.0 .
docker rm -f rf-link-profile 2>/dev/null || true
docker run -d --name rf-link-profile --restart unless-stopped --network host \
  -v /usr/blueos/extensions/rf-link-profile:/data rf-link-profile:1.7.0
echo "Running. Open http://<address of the Pi>:9877"
