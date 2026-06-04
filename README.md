# Agents Lab - Multiagente local

Laboratorio local con un orquestador y especialistas por dominio, usando modelos gratuitos en Ollama.

## Arquitectura

- orchestrator: clasifica la peticion, delega a especialistas y sintetiza una respuesta final.
- agent-legal: enfoque legal documental.
- agent-hr: enfoque RRHH y personas.
- agent-tech: enfoque tecnico y DevOps.
- agent-research: investigacion general.
- agent-reviewer: validacion y control de calidad de la respuesta.
- ollama: backend de modelos locales.

## Perfiles por agente

Cada agente tiene su carpeta en ./agents/nombre_agente/ con:

- personality.md: estilo, tono, limites y comportamiento del agente.
- sources.txt: URLs/fuentes que debe priorizar primero.

Estructura actual:

- ./agents/orchestrator/
- ./agents/legal-agent/
- ./agents/hr-agent/
- ./agents/tech-agent/
- ./agents/research-agent/
- ./agents/reviewer-agent/

Los servicios cargan esos archivos automaticamente mediante AGENT_PROFILE_DIR.

## Dockerfiles por agente

- ./agents/orchestrator/Dockerfile
- ./agents/legal-agent/Dockerfile
- ./agents/hr-agent/Dockerfile
- ./agents/tech-agent/Dockerfile
- ./agents/research-agent/Dockerfile
- ./agents/reviewer-agent/Dockerfile
- Dockerfile.ollama
- Dockerfile.localai
- Dockerfile.litellm

## Personalizacion y limites

En docker-compose puedes ajustar por agente sin tocar codigo:

- MODEL_NAME
- MODEL_TEMPERATURE
- REQUEST_TIMEOUT_S
- TASK_MAX_CHARS
- mem_limit
- cpus

## Comandos

Arrancar todo:

```bash
./start.sh
```

Lanzar una tarea al orquestador:

```bash
./ask.sh "Necesito una politica interna de onboarding para backend" 3
```

Parar todo:

```bash
./stop.sh
```

Parar y limpiar volumenes/modelos:

```bash
./stop.sh --purge
```

## Endpoint principal

- POST http://localhost:8010/ask

Ejemplo:

```bash
curl -X POST http://localhost:8010/ask \
  -H 'Content-Type: application/json' \
  -d '{"task":"Necesito un plan para mejorar procesos de RRHH y documentacion tecnica","max_agents":3}'
```
