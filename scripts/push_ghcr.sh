#!/usr/bin/env bash
set -euo pipefail

: "${GHCR_USERNAME:?Set GHCR_USERNAME to your GitHub username.}"
: "${GHCR_PAT:?Set GHCR_PAT to a PAT with write:packages.}"

command -v docker >/dev/null || { echo "Docker is required."; exit 1; }

IMAGE="${IMAGE:-ghcr.io/${GHCR_USERNAME}/trip-planner:$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}"

echo "$GHCR_PAT" | docker login ghcr.io --username "$GHCR_USERNAME" --password-stdin
docker build --platform linux/amd64 --tag "$IMAGE" .
docker push "$IMAGE"

printf 'IMAGE=%s\n' "$IMAGE"
