#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "[Agents Lab] Construyendo imagenes..."
docker build -t agents-lab/specialist:latest -f Dockerfile.specialist .
docker build -t agents-lab/orchestrator:latest -f Dockerfile.orchestrator .

# Si usas kind:
# kind load docker-image agents-lab/specialist:latest
# kind load docker-image agents-lab/orchestrator:latest
# Si usas k3d:
# k3d image import agents-lab/specialist:latest agents-lab/orchestrator:latest

echo "[Agents Lab] Desplegando en Kubernetes..."
bash "$SCRIPT_DIR/k8s/apply.sh"
