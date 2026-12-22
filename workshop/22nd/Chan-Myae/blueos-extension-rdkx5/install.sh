#!/bin/bash
# Build the RDK X5 extension image on the RDK and (re)install it through BlueOS Kraken (manual install = local image OK).
# usage (on the RDK, from this folder): ./install.sh [TAG]
set -euo pipefail
cd "$(dirname "$0")"
TAG=${1:-1.0.0}
IMAGE=rover-remote/blueos-rdkx5
# the legacy builder can lose an intermediate image when Docker cleans up mid-build ("No such image"): retry once
docker build -t "$IMAGE:$TAG" . || { echo "build failed, retrying once"; docker build -t "$IMAGE:$TAG" .; }
PERMS=$(docker image inspect "$IMAGE:$TAG" --format '{{index .Config.Labels "permissions"}}')
BODY=$(python3 -c 'import json,sys; print(json.dumps({"identifier":"roverremote.rdkx5","name":"RDK X5","docker":sys.argv[1],"tag":sys.argv[2],"enabled":True,"permissions":sys.argv[3],"user_permissions":""}))' "$IMAGE" "$TAG" "$PERMS")
curl -sS -X POST -H 'Content-Type: application/json' -d "$BODY" http://127.0.0.1/kraken/v2.0/extension/ | tail -c 300; echo
for i in $(seq 1 30); do
  curl -s -m 2 http://127.0.0.1:9135/register_service >/dev/null && { echo "extension up on :9135"; exit 0; }
  sleep 2
done
echo "extension did not answer on :9135 yet; check: docker ps -a | grep rdkx5"; exit 1
