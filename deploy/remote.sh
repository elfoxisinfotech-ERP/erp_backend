#!/bin/bash
set -euo pipefail
cd /opt/erp
echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
docker compose pull backend frontend
docker compose up -d --remove-orphans
docker compose up -d --no-deps --force-recreate backend frontend
docker image prune -af
docker builder prune -af
docker logout ghcr.io
