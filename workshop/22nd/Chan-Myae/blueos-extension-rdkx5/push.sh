#!/bin/bash
# Build the extension for the RDK X5 (linux/arm64) and push it to Docker Hub.
# usage (on a PC logged in to Docker Hub): ./push.sh [TAG] [DOCKERHUB_USER]
# No RUN steps in the Dockerfile, so an x86 PC can build the arm64 image without QEMU.
set -euo pipefail
cd "$(dirname "$0")"
TAG=${1:-1.0.2}
USER_NAME=${2:-yaungwarwar}
IMAGE="$USER_NAME/blueos-rdkx5"
docker buildx build --platform linux/arm64 -t "$IMAGE:$TAG" --push .
docker buildx imagetools inspect "$IMAGE:$TAG"
echo
echo "Pushed $IMAGE:$TAG"
echo "BlueOS: Extensions -> Installed -> + (manual install):"
echo "  Extension Identifier: roverremote.rdkx5"
echo "  Extension Name:       RDK X5"
echo "  Docker image:         $IMAGE"
echo "  Docker tag:           $TAG"
echo "  Original settings:    the 'permissions' label of the Dockerfile"
