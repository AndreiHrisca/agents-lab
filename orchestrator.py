import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from typing import Dict, List

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

AGENT_NAME = os.getenv("AGENT_NAME", "orchestrator")
MODEL_API = os.getenv("MODEL_API", "http://ollama:11434/v1/chat/completions")
MODEL_NAME = os.getenv("MODEL_NAME", "qwen2.5:3b")
AGENT_PROFILE_DIR = os.getenv("AGENT_PROFILE_DIR", f"/app/agents/{AGENT_NAME}")
MODEL_TEMPERATURE = float(os.getenv("MODEL_TEMPERATURE", "0.2"))
REQUEST_TIMEOUT_S = int(os.getenv("REQUEST_TIMEOUT_S", "180"))
TASK_MAX_CHARS = int(os.getenv("TASK_MAX_CHARS", "8000"))
API_KEY = os.getenv("API_KEY", "")

AGENT_ENDPOINTS: Dict[str, str] = {
    "legal":    os.getenv("LEGAL_AGENT_URL",    "http://agent-legal:8000/analyze"),
    "hr":       os.getenv("HR_AGENT_URL",       "http://agent-hr:8000/analyze"),
    "tech":     os.getenv("TECH_AGENT_URL",     "http://agent-tech:8000/analyze"),
    "research": os.getenv("RESEARCH_AGENT_URL", "http://agent-research:8000/analyze"),
    "finance":  os.getenv("FINANCE_AGENT_URL",  "http://agent-finance:8000/analyze"),
    "writer":   os.getenv("WRITER_AGENT_URL",   "http://agent-writer:8000/analyze"),
    "data":     os.getenv("DATA_AGENT_URL",     "http://agent-data:8000/analyze"),
    "work":     os.getenv("WORK_AGENT_URL",     "http://agent-work:8000/analyze"),
    "privacy":  os.getenv("PRIVACY_AGENT_URL",  "http://agent-privacy:8000/analyze"),
}
REVIEWER_ENDPOINT = os.getenv("REVIEWER_AGENT_URL", "http://agent-reviewer:8000/analyze")
AVAILABLE_DOMAINS = list(AGENT_ENDPOINTS.keys())

DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "legal":    ["legal","contrato","clausula","rgpd","compliance","ley","normativa"],
    "hr":       ["rrhh","recursos humanos","onboarding","vacaciones","evaluacion","nomina","empleado","equipo"],
    "tech":     ["api","codigo","docker","kubernetes","debug","python","arquitectura","servidor","devops"],
    "research": ["investiga","comparativa","resumen","explica","curiosidad","aprender","informacion"],
    "finance":  ["presupuesto","gasto","ahorro","inversion","finanzas","dinero","coste"],
    "writer":   ["redactar","escribir","email","carta","borrador","texto","correo","comunicacion"],
    "data":     ["datos","csv","excel","metricas","analisis","grafico","estadisticas"],
    "work":     ["tarea","reunion","agenda","seguimiento","proyecto","bloqueo","sprint"],
    "privacy":  ["privacidad","datos personales","pii","gdpr","seguridad","acceso","permisos"],
}

# Cliente HTTP compartido: reutiliza conexiones TCP entre peticiones
_http_client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _http_client
    _http_client = httpx.AsyncClient()
    yield
    await _http_client.aclose()


app = FastAPI(lifespan=lifespan)


def read_text_file(path: str, fallback: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            return content if content else fallback
    except OSError:
        return fallback


def read_sources(path: str) -> List[str]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
        return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    except OSError:
        return []


PERSONALITY = read_text_file(
    os.path.join(AGENT_PROFILE_DIR, "personality.md"),
    "Orquestador claro y accionable.",
)
SOURCE_URLS: List[str] = read_sources(os.path.join(AGENT_PROFILE_DIR, "sources.txt"))


def verify_api_key(x_api_key: str = Header(default="")) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key invalida")


async def ask_model(system_prompt: str, user_prompt: str) -> str:
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": MODEL_TEMPERATURE,
    }
    last_exc = None
    for _ in range(2):
        try:
            response = await _http_client.post(MODEL_API, json=payload, timeout=REQUEST_TIMEOUT_S)
            response.raise_for_status()
            return response.json()["choices"][0]["message"]["content"]
        except httpx.HTTPError as exc:
            last_exc = exc
    raise HTTPException(
        status_code=503,
        detail=f"No pude contactar con el modelo del orquestador en {MODEL_API}",
    ) from last_exc


def _route_by_keywords(task: str, max_agents: int) -> List[str]:
    text = task.lower()
    scores = {d: sum(1 for kw in kws if kw in text) for d, kws in DOMAIN_KEYWORDS.items()}
    ordered = sorted(scores, key=lambda d: scores[d], reverse=True)
    selected = [d for d in ordered if scores[d] > 0]
    return (selected or ["research"])[: max(1, min(max_agents, len(AVAILABLE_DOMAINS)))]


async def route_domains_llm(task: str, max_agents: int) -> List[str]:
    system_prompt = "Eres un clasificador de intenciones. Responde SOLO con JSON, sin texto adicional."
    user_prompt = (
        f"Dominios disponibles: {', '.join(AVAILABLE_DOMAINS)}\n"
        f"Selecciona maximo {max_agents} dominios relevantes.\n"
        f"Responde SOLO con un array JSON. Ejemplo: [\"tech\",\"legal\"]\n"
        f"Peticion: {task[:600]}"
    )
    try:
        answer = await ask_model(system_prompt, user_prompt)
        match = re.search(r"\[.*?\]", answer, re.DOTALL)
        if match:
            domains = json.loads(match.group())
            valid = [d for d in domains if d in AGENT_ENDPOINTS]
            if valid:
                return valid[:max_agents]
    except Exception:
        pass
    return _route_by_keywords(task, max_agents)


async def call_specialist(domain: str, task: str, context: str) -> dict:
    endpoint = AGENT_ENDPOINTS[domain]
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    try:
        response = await _http_client.post(
            endpoint,
            json={"task": task, "context": context},
            headers=headers,
            timeout=REQUEST_TIMEOUT_S,
        )
        response.raise_for_status()
        data = response.json()
        return {
            "domain": domain,
            "ok": True,
            "agent": data.get("agent", domain),
            "analysis": data.get("analysis", ""),
        }
    except httpx.HTTPError as exc:
        return {
            "domain": domain,
            "ok": False,
            "agent": domain,
            "analysis": f"[{domain} degradado: {type(exc).__name__}]",
        }


async def call_reviewer(task: str, context: str) -> dict:
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    try:
        response = await _http_client.post(
            REVIEWER_ENDPOINT,
            json={"task": task, "context": context},
            headers=headers,
            timeout=REQUEST_TIMEOUT_S,
        )
        response.raise_for_status()
        data = response.json()
        return {
            "domain": "reviewer",
            "ok": True,
            "agent": data.get("agent", "reviewer"),
            "analysis": data.get("analysis", ""),
        }
    except httpx.HTTPError as exc:
        return {
            "domain": "reviewer",
            "ok": False,
            "agent": "reviewer",
            "analysis": f"[Reviewer degradado: {type(exc).__name__}]",
        }


async def _run_pipeline(safe_task: str, safe_context: str, max_agents: int):
    selected_domains = await route_domains_llm(safe_task, max_agents)
    specialist_outputs = await asyncio.gather(
        *[call_specialist(d, safe_task, safe_context) for d in selected_domains]
    )
    merged_context = "\n\n".join(
        f"[{item['domain']} - {item['agent']}]\n{item['analysis']}"
        for item in specialist_outputs
    )
    reviewer_output = await call_reviewer(
        "Revisa esta propuesta y detecta huecos, riesgos y mejoras:\n\n" + merged_context,
        "Actua como revisor de calidad",
    )
    return selected_domains, specialist_outputs, merged_context, reviewer_output


def _build_synthesis_prompts(
    safe_task: str, safe_context: str, merged_context: str, review_analysis: str
) -> tuple[str, str]:
    system_prompt = (
        f"{PERSONALITY}\n\n"
        "Sintetiza la respuesta final en espanol claro y accionable."
    )
    user_prompt = (
        "Formato obligatorio:\n"
        "1) Resumen ejecutivo\n"
        "2) Recomendaciones priorizadas\n"
        "3) Riesgos y limites\n"
        "4) Proximos pasos (3 max)\n\n"
        f"Peticion original: {safe_task}\n"
        + (f"Contexto: {safe_context}\n\n" if safe_context else "")
        + f"Aportes de especialistas:\n{merged_context}\n\n"
        f"Revision de calidad:\n{review_analysis}"
    )
    return system_prompt, user_prompt


async def _stream_ollama(system_prompt: str, user_prompt: str):
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": MODEL_TEMPERATURE,
        "stream": True,
    }
    try:
        async with _http_client.stream(
            "POST", MODEL_API, json=payload, timeout=REQUEST_TIMEOUT_S
        ) as response:
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                chunk_str = line[6:]
                if chunk_str.strip() == "[DONE]":
                    return
                try:
                    chunk = json.loads(chunk_str)
                    delta = (
                        chunk.get("choices", [{}])[0]
                        .get("delta", {})
                        .get("content", "")
                    )
                    if delta:
                        yield f"data: {json.dumps({'event': 'chunk', 'chunk': delta})}\n\n"
                except json.JSONDecodeError:
                    pass
    except httpx.HTTPError as exc:
        yield f"data: {json.dumps({'event': 'error', 'error': str(exc)})}\n\n"


class AskInput(BaseModel):
    task: str
    context: str = ""
    max_agents: int = 3


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "agent": AGENT_NAME,
        "model": MODEL_NAME,
        "temperature": MODEL_TEMPERATURE,
        "available_domains": AVAILABLE_DOMAINS,
    }


@app.get("/agents")
async def agents():
    return {
        "orchestrator": AGENT_NAME,
        "specialists": AGENT_ENDPOINTS,
        "reviewer": REVIEWER_ENDPOINT,
    }


@app.post("/ask")
async def ask(data: AskInput, _: None = Depends(verify_api_key)):
    safe_task = data.task[:TASK_MAX_CHARS]
    safe_context = data.context[:TASK_MAX_CHARS]
    selected_domains, specialist_outputs, merged_context, reviewer_output = (
        await _run_pipeline(safe_task, safe_context, data.max_agents)
    )
    system_prompt, user_prompt = _build_synthesis_prompts(
        safe_task, safe_context, merged_context, reviewer_output["analysis"]
    )
    final_answer = await ask_model(system_prompt, user_prompt)
    return {
        "orchestrator": AGENT_NAME,
        "delegated_domains": selected_domains,
        "specialist_outputs": list(specialist_outputs),
        "review": reviewer_output,
        "final_answer": final_answer,
    }


@app.post("/stream")
async def stream(data: AskInput, _: None = Depends(verify_api_key)):
    safe_task = data.task[:TASK_MAX_CHARS]
    safe_context = data.context[:TASK_MAX_CHARS]

    async def generate():
        selected_domains, specialist_outputs, merged_context, reviewer_output = (
            await _run_pipeline(safe_task, safe_context, data.max_agents)
        )
        yield f"data: {json.dumps({'event': 'routing', 'domains': selected_domains})}\n\n"
        for item in specialist_outputs:
            yield f"data: {json.dumps({'event': 'specialist', 'domain': item['domain'], 'ok': item['ok']})}\n\n"

        system_prompt, user_prompt = _build_synthesis_prompts(
            safe_task, safe_context, merged_context, reviewer_output["analysis"]
        )
        async for sse_line in _stream_ollama(system_prompt, user_prompt):
            yield sse_line
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")

MODEL_API = os.getenv("MODEL_API", "http://ollama:11434/v1/chat/completions")
MODEL_NAME = os.getenv("MODEL_NAME", "qwen2.5:3b")
AGENT_PROFILE_DIR = os.getenv("AGENT_PROFILE_DIR", f"/app/agents/{AGENT_NAME}")
MODEL_TEMPERATURE = float(os.getenv("MODEL_TEMPERATURE", "0.2"))
REQUEST_TIMEOUT_S = int(os.getenv("REQUEST_TIMEOUT_S", "180"))
TASK_MAX_CHARS = int(os.getenv("TASK_MAX_CHARS", "8000"))
API_KEY = os.getenv("API_KEY", "")

AGENT_ENDPOINTS: Dict[str, str] = {
    "legal":    os.getenv("LEGAL_AGENT_URL",    "http://agent-legal:8000/analyze"),
    "hr":       os.getenv("HR_AGENT_URL",       "http://agent-hr:8000/analyze"),
    "tech":     os.getenv("TECH_AGENT_URL",     "http://agent-tech:8000/analyze"),
    "research": os.getenv("RESEARCH_AGENT_URL", "http://agent-research:8000/analyze"),
    "finance":  os.getenv("FINANCE_AGENT_URL",  "http://agent-finance:8000/analyze"),
    "writer":   os.getenv("WRITER_AGENT_URL",   "http://agent-writer:8000/analyze"),
    "data":     os.getenv("DATA_AGENT_URL",     "http://agent-data:8000/analyze"),
    "work":     os.getenv("WORK_AGENT_URL",     "http://agent-work:8000/analyze"),
    "privacy":  os.getenv("PRIVACY_AGENT_URL",  "http://agent-privacy:8000/analyze"),
}
REVIEWER_ENDPOINT = os.getenv("REVIEWER_AGENT_URL", "http://agent-reviewer:8000/analyze")
AVAILABLE_DOMAINS = list(AGENT_ENDPOINTS.keys())

# Keywords fallback por si el LLM falla al clasificar
DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "legal":    ["legal","contrato","clausula","rgpd","compliance","ley","normativa"],
    "hr":       ["rrhh","recursos humanos","onboarding","vacaciones","evaluacion","nomina","empleado","equipo"],
    "tech":     ["api","codigo","docker","kubernetes","debug","python","arquitectura","servidor","devops"],
    "research": ["investiga","comparativa","resumen","explica","curiosidad","aprender","informacion"],
    "finance":  ["presupuesto","gasto","ahorro","inversion","finanzas","dinero","coste"],
    "writer":   ["redactar","escribir","email","carta","borrador","texto","correo","comunicacion"],
    "data":     ["datos","csv","excel","metricas","analisis","grafico","estadisticas"],
    "work":     ["tarea","reunion","agenda","seguimiento","proyecto","bloqueo","sprint"],
    "privacy":  ["privacidad","datos personales","pii","gdpr","seguridad","acceso","permisos"],
}


def read_text_file(path: str, fallback: str) -> str:
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            return content if content else fallback
    except OSError:
        return fallback


def read_sources(path: str) -> List[str]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = [line.strip() for line in f.readlines()]
        return [line for line in lines if line and not line.startswith("#")]
    except OSError:
        return []


PERSONALITY = read_text_file(
    os.path.join(AGENT_PROFILE_DIR, "personality.md"),
    "Orquestador claro y accionable.",
)
SOURCE_URLS: List[str] = read_sources(os.path.join(AGENT_PROFILE_DIR, "sources.txt"))


def verify_api_key(x_api_key: str = Header(default="")) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key invalida")


async def ask_model(system_prompt: str, user_prompt: str) -> str:
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": MODEL_TEMPERATURE,
    }
    last_exc = None
    for _ in range(2):
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client:
                response = await client.post(MODEL_API, json=payload)
                response.raise_for_status()
                data = response.json()
                return data["choices"][0]["message"]["content"]
        except httpx.HTTPError as exc:
            last_exc = exc
    raise HTTPException(
        status_code=503,
        detail=f"No pude contactar con el modelo del orquestador en {MODEL_API}",
    ) from last_exc


def _route_by_keywords(task: str, max_agents: int) -> List[str]:
    text = task.lower()
    scores = {d: sum(1 for kw in kws if kw in text) for d, kws in DOMAIN_KEYWORDS.items()}
    ordered = sorted(scores, key=lambda d: scores[d], reverse=True)
    selected = [d for d in ordered if scores[d] > 0]
    return (selected or ["research"])[: max(1, min(max_agents, len(AVAILABLE_DOMAINS)))]


async def route_domains_llm(task: str, max_agents: int) -> List[str]:
    system_prompt = "Eres un clasificador de intenciones. Responde SOLO con JSON, sin texto adicional."
    user_prompt = (
        f"Dominios disponibles: {', '.join(AVAILABLE_DOMAINS)}\n"
        f"Selecciona maximo {max_agents} dominios relevantes.\n"
        f"Responde SOLO con un array JSON. Ejemplo: [\"tech\",\"legal\"]\n"
        f"Peticion: {task[:600]}"
    )
    try:
        answer = await ask_model(system_prompt, user_prompt)
        match = re.search(r"\[.*?\]", answer, re.DOTALL)
        if match:
            domains = json.loads(match.group())
            valid = [d for d in domains if d in AGENT_ENDPOINTS]
            if valid:
                return valid[:max_agents]
    except Exception:
        pass
    return _route_by_keywords(task, max_agents)


async def call_specialist(
    client: httpx.AsyncClient, domain: str, task: str, context: str
):
    endpoint = AGENT_ENDPOINTS[domain]
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    try:
        response = await client.post(
            endpoint, json={"task": task, "context": context}, headers=headers
        )
        response.raise_for_status()
        data = response.json()
        return {
            "domain": domain,
            "ok": True,
            "agent": data.get("agent", domain),
            "analysis": data.get("analysis", ""),
        }
    except httpx.HTTPError as exc:
        return {
            "domain": domain,
            "ok": False,
            "agent": domain,
            "analysis": f"[Agente {domain} no disponible: degradado]",
        }


async def call_reviewer(client: httpx.AsyncClient, task: str, context: str):
    headers = {"X-API-Key": API_KEY} if API_KEY else {}
    try:
        response = await client.post(
            REVIEWER_ENDPOINT, json={"task": task, "context": context}, headers=headers
        )
        response.raise_for_status()
        data = response.json()
        return {
            "domain": "reviewer",
            "ok": True,
            "agent": data.get("agent", "reviewer"),
            "analysis": data.get("analysis", ""),
        }
    except httpx.HTTPError as exc:
        return {
            "domain": "reviewer",
            "ok": False,
            "agent": "reviewer",
            "analysis": "[Reviewer no disponible: sin revision de calidad]",
        }


async def _run_pipeline(safe_task: str, safe_context: str, max_agents: int):
    selected_domains = await route_domains_llm(safe_task, max_agents)
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client:
        specialist_outputs = list(
            await asyncio.gather(
                *[call_specialist(client, d, safe_task, safe_context) for d in selected_domains]
            )
        )
        merged_context = "\n\n".join(
            f"[{item['domain']} - {item['agent']}]\n{item['analysis']}"
            for item in specialist_outputs
        )
        reviewer_output = await call_reviewer(
            client,
            "Revisa esta propuesta y detecta huecos, riesgos y mejoras:\n\n" + merged_context,
            "Actua como revisor de calidad",
        )
    return selected_domains, specialist_outputs, merged_context, reviewer_output


class AskInput(BaseModel):
    task: str
    context: str = ""
    max_agents: int = 3


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "agent": AGENT_NAME,
        "model": MODEL_NAME,
        "temperature": MODEL_TEMPERATURE,
        "available_domains": AVAILABLE_DOMAINS,
    }


@app.get("/agents")
async def agents():
    return {
        "orchestrator": AGENT_NAME,
        "specialists": AGENT_ENDPOINTS,
        "reviewer": REVIEWER_ENDPOINT,
    }


@app.post("/ask")
async def ask(data: AskInput, _: None = Depends(verify_api_key)):
    safe_task = data.task[:TASK_MAX_CHARS]
    safe_context = data.context[:TASK_MAX_CHARS]

    selected_domains, specialist_outputs, merged_context, reviewer_output = (
        await _run_pipeline(safe_task, safe_context, data.max_agents)
    )

    system_prompt = (
        f"{PERSONALITY}\n\n"
        "Sintetiza la respuesta final en espanol claro y accionable."
    )
    user_prompt = (
        "Formato obligatorio:\n"
        "1) Resumen ejecutivo\n"
        "2) Recomendaciones priorizadas\n"
        "3) Riesgos y limites\n"
        "4) Proximos pasos (3 max)\n\n"
        f"Peticion original: {safe_task}\n"
        + (f"Contexto: {safe_context}\n\n" if safe_context else "")
        + f"Aportes de especialistas:\n{merged_context}\n\n"
        f"Revision de calidad:\n{reviewer_output['analysis']}"
    )

    final_answer = await ask_model(system_prompt, user_prompt)
    return {
        "orchestrator": AGENT_NAME,
        "delegated_domains": selected_domains,
        "specialist_outputs": specialist_outputs,
        "review": reviewer_output,
        "final_answer": final_answer,
    }


@app.post("/stream")
async def stream(data: AskInput, _: None = Depends(verify_api_key)):
    safe_task = data.task[:TASK_MAX_CHARS]
    safe_context = data.context[:TASK_MAX_CHARS]

    async def generate():
        selected_domains, specialist_outputs, merged_context, reviewer_output = (
            await _run_pipeline(safe_task, safe_context, data.max_agents)
        )

        yield f"data: {json.dumps({'event': 'routing', 'domains': selected_domains})}\n\n"
        for item in specialist_outputs:
            yield f"data: {json.dumps({'event': 'specialist', 'domain': item['domain'], 'ok': item['ok']})}\n\n"

        system_prompt = (
            f"{PERSONALITY}\n\n"
            "Sintetiza la respuesta final en espanol claro y accionable."
        )
        user_prompt = (
            "Formato obligatorio:\n"
            "1) Resumen ejecutivo\n"
            "2) Recomendaciones priorizadas\n"
            "3) Riesgos y limites\n"
            "4) Proximos pasos (3 max)\n\n"
            f"Peticion original: {safe_task}\n"
            + (f"Contexto: {safe_context}\n\n" if safe_context else "")
            + f"Aportes de especialistas:\n{merged_context}\n\n"
            f"Revision de calidad:\n{reviewer_output['analysis']}"
        )

        payload = {
            "model": MODEL_NAME,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": MODEL_TEMPERATURE,
            "stream": True,
        }
        try:
            async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client:
                async with client.stream("POST", MODEL_API, json=payload) as response:
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        chunk_str = line[6:]
                        if chunk_str.strip() == "[DONE]":
                            break
                        try:
                            chunk = json.loads(chunk_str)
                            delta = (
                                chunk.get("choices", [{}])[0]
                                .get("delta", {})
                                .get("content", "")
                            )
                            if delta:
                                yield f"data: {json.dumps({'event': 'chunk', 'chunk': delta})}\n\n"
                        except json.JSONDecodeError:
                            pass
        except httpx.HTTPError as exc:
            yield f"data: {json.dumps({'event': 'error', 'error': str(exc)})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")
