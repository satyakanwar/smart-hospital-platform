#!/usr/bin/env bash
# Build all images remotely with ACR Tasks (no local Docker needed).  build_images.sh <acr-name> <tag>
set -euo pipefail
ACR=$1; TAG=$2; ROOT=$(cd "$(dirname "$0")/../.." && pwd)
build() { az acr build -r "$ACR" -t "$1:$TAG" -t "$1:latest" -f "$2" "$ROOT" --no-logs --output none & }
for s in identity patient doctor_staff appointment emr lab pharmacy billing bed_ward notification; do
  name=${s/doctor_staff/staff}; name=${name/bed_ward/bed}
  build "$name" "services/$s/Dockerfile"
done
build gateway gateway/Dockerfile
build mcp-tools agents/mcp_servers/Dockerfile
build orchestrator agents/orchestrator/Dockerfile
build agent-host agents/agent_host/Dockerfile
build portal frontend/Dockerfile
wait
echo "images pushed to $ACR with tag $TAG"
