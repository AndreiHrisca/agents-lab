#!/usr/bin/env bash
# Elimina todos los recursos del namespace agents-lab.
# Con --purge elimina tambien el PVC de Ollama (perdera los modelos descargados).
set -euo pipefail

if [[ "${1:-}" == "--purge" ]]; then
  echo "[K8s] Eliminando namespace completo (incluye PVC con modelos)..."
  kubectl delete namespace agents-lab --ignore-not-found
else
  echo "[K8s] Eliminando deployments, services y configmaps (conserva PVC)..."
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  for agent_dir in "$SCRIPT_DIR/agents"/*/; do
    kubectl delete -k "$agent_dir" --ignore-not-found
  done
  kubectl delete -f "$SCRIPT_DIR/orchestrator/deployment.yaml" --ignore-not-found
  kubectl delete -f "$SCRIPT_DIR/orchestrator/service.yaml" --ignore-not-found
  kubectl delete -f "$SCRIPT_DIR/orchestrator/configmap.yaml" --ignore-not-found
  kubectl delete -f "$SCRIPT_DIR/ollama/statefulset.yaml" --ignore-not-found
  kubectl delete -f "$SCRIPT_DIR/ollama/service.yaml" --ignore-not-found
  echo "[K8s] Hecho. PVC ollama-data conservado."
fi
