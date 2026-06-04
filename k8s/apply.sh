#!/usr/bin/env bash
# Aplica todos los manifiestos de K8s en el orden correcto.
# Prerequisitos:
#   - kubectl configurado apuntando al cluster correcto
#   - Imagenes construidas y disponibles en el cluster:
#       docker build -t agents-lab/specialist:latest -f ../../Dockerfile.specialist ../..
#       docker build -t agents-lab/orchestrator:latest -f ../../Dockerfile.orchestrator ../..
#     Si usas kind:
#       kind load docker-image agents-lab/specialist:latest
#       kind load docker-image agents-lab/orchestrator:latest
#     Si usas k3d:
#       k3d image import agents-lab/specialist:latest agents-lab/orchestrator:latest
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
K8S_DIR="$SCRIPT_DIR"

echo "[K8s] Aplicando namespace..."
kubectl apply -f "$K8S_DIR/namespace.yaml"

echo "[K8s] Aplicando secret (API_KEY)..."
kubectl apply -f "$K8S_DIR/secrets/api-key.yaml"

echo "[K8s] Aplicando Ollama (PVC + StatefulSet + Service)..."
kubectl apply -f "$K8S_DIR/ollama/pvc.yaml"
kubectl apply -f "$K8S_DIR/ollama/statefulset.yaml"
kubectl apply -f "$K8S_DIR/ollama/service.yaml"

echo "[K8s] Esperando a que Ollama este listo..."
kubectl rollout status statefulset/ollama -n agents-lab --timeout=180s

echo "[K8s] Descargando modelos en Ollama..."
OLLAMA_POD=$(kubectl get pod -n agents-lab -l app=ollama -o jsonpath='{.items[0].metadata.name}')
kubectl exec -n agents-lab "$OLLAMA_POD" -- ollama pull qwen2.5:3b
kubectl exec -n agents-lab "$OLLAMA_POD" -- ollama pull qwen2.5:7b
kubectl exec -n agents-lab "$OLLAMA_POD" -- ollama pull mistral:7b

echo "[K8s] Aplicando manifiestos de agentes especialistas..."
for agent_dir in "$K8S_DIR/agents"/*/; do
  kubectl apply -k "$agent_dir"
done

echo "[K8s] Aplicando orquestador..."
kubectl apply -f "$K8S_DIR/orchestrator/deployment.yaml"
kubectl apply -f "$K8S_DIR/orchestrator/service.yaml"

echo "[K8s] Esperando al orquestador..."
kubectl rollout status deployment/orchestrator -n agents-lab --timeout=120s

echo ""
echo "[K8s] Estado del cluster:"
kubectl get pods -n agents-lab

echo ""
NODEPORT=$(kubectl get svc orchestrator -n agents-lab -o jsonpath='{.spec.ports[0].nodePort}')
echo "[K8s] Listo. Orquestador accesible en: http://localhost:${NODEPORT}/health"
echo "Prueba:"
echo "  curl -sS -X POST http://localhost:${NODEPORT}/ask \\"
echo "    -H 'Content-Type: application/json' \\"
echo "    -d '{\"task\":\"Necesito un plan de onboarding para backend\"}'"
