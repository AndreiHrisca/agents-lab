#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

TASK="${1:-Necesito una recomendacion para organizar trabajo, aprendizaje y vida personal con prioridades semanales}"
MAX_AGENTS="${2:-3}"
ORCHESTRATOR_PORT="${ORCHESTRATOR_PORT:-30010}"

curl -sS -X POST "http://localhost:${ORCHESTRATOR_PORT}/ask" \
  -H 'Content-Type: application/json' \
  -H "X-API-Key: ${API_KEY:-}" \
  -d "{\"task\":\"${TASK}\",\"max_agents\":${MAX_AGENTS}}"

echo
