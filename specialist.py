import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from typing import List

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

AGENT_NAME = os.getenv("AGENT_NAME", "specialist")
SPECIALTY = os.getenv("SPECIALTY", "general")
SPECIALTY_DESCRIPTION = os.getenv(
    "SPECIALTY_DESCRIPTION", "Especialista en analisis y recomendaciones practicas"
)
MODEL_API = os.getenv("MODEL_API", "http://ollama:11434/v1/chat/completions")
MODEL_NAME = os.getenv("MODEL_NAME", "qwen2.5:3b")
AGENT_PROFILE_DIR = os.getenv("AGENT_PROFILE_DIR", f"/app/agents/{AGENT_NAME}")
MODEL_TEMPERATURE = float(os.getenv("MODEL_TEMPERATURE", "0.3"))
REQUEST_TIMEOUT_S = int(os.getenv("REQUEST_TIMEOUT_S", "120"))
TASK_MAX_CHARS = int(os.getenv("TASK_MAX_CHARS", "6000"))
API_KEY = os.getenv("API_KEY", "")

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
    "Especialista pragmatico y claro.",
)
SOURCE_URLS: List[str] = read_sources(os.path.join(AGENT_PROFILE_DIR, "sources.txt"))
CONSTRAINTS: str = read_text_file(os.path.join(AGENT_PROFILE_DIR, "constraints.md"), "")
EXAMPLES: str = read_text_file(os.path.join(AGENT_PROFILE_DIR, "examples.md"), "")
OUTPUT_FORMAT: str = read_text_file(
    os.path.join(AGENT_PROFILE_DIR, "output-format.md"),
    "Responde en espanol claro y accionable con diagnostico, recomendaciones, riesgos y proximo paso concreto.",
)


def verify_api_key(x_api_key: str = Header(default="")) -> None:
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key invalida")


async def fetch_url_content(url: str) -> str:
    try:
        response = await _http_client.get(
            url,
            follow_redirects=True,
            headers={"User-Agent": "Agents-Lab/1.0"},
            timeout=5,
        )
        response.raise_for_status()
        text = re.sub(r"<[^>]+>", " ", response.text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:1500]
    except Exception:
        return ""


async def enrich_from_sources(sources: List[str]) -> str:
    if not sources:
        return ""
    results = await asyncio.gather(*[fetch_url_content(u) for u in sources[:3]])
    parts = [
        f"[{url}]\n{content}"
        for url, content in zip(sources[:3], results)
        if content
    ]
    return "\n\n".join(parts)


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
        detail=f"No pude contactar con el modelo local en {MODEL_API}",
    ) from last_exc


def _build_prompts(safe_task: str, safe_context: str, source_context: str) -> tuple[str, str]:
    system_parts = [
        f"Eres {AGENT_NAME}, especialista en {SPECIALTY}.",
        f"Descripcion: {SPECIALTY_DESCRIPTION}",
        "",
        PERSONALITY,
    ]
    if CONSTRAINTS:
        system_parts += ["", "--- RESTRICCIONES ---", CONSTRAINTS]
    system_prompt = "\n".join(system_parts)

    user_parts = [OUTPUT_FORMAT]
    if EXAMPLES:
        user_parts += ["", "--- EJEMPLOS DE REFERENCIA ---", EXAMPLES]
    if source_context:
        user_parts += ["", f"--- INFORMACION DE FUENTES ---\n{source_context}"]
    user_parts += ["", f"Tarea: {safe_task}"]
    if safe_context:
        user_parts += [f"Contexto adicional: {safe_context}"]
    user_prompt = "\n".join(user_parts)

    return system_prompt, user_prompt


class TaskInput(BaseModel):
    task: str
    context: str = ""


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "agent": AGENT_NAME,
        "specialty": SPECIALTY,
        "model": MODEL_NAME,
        "temperature": MODEL_TEMPERATURE,
        "sources": SOURCE_URLS,
        "profile": {
            "has_constraints": bool(CONSTRAINTS),
            "has_examples": bool(EXAMPLES),
            "has_output_format": bool(OUTPUT_FORMAT),
        },
    }


@app.post("/analyze")
async def analyze(data: TaskInput, _: None = Depends(verify_api_key)):
    safe_task = data.task[:TASK_MAX_CHARS]
    safe_context = data.context[:TASK_MAX_CHARS]
    source_context = await enrich_from_sources(SOURCE_URLS)
    system_prompt, user_prompt = _build_prompts(safe_task, safe_context, source_context)
    answer = await ask_model(system_prompt, user_prompt)
    return {"agent": AGENT_NAME, "specialty": SPECIALTY, "analysis": answer}


@app.post("/stream")
async def stream(data: TaskInput, _: None = Depends(verify_api_key)):
    safe_task = data.task[:TASK_MAX_CHARS]
    safe_context = data.context[:TASK_MAX_CHARS]
    source_context = await enrich_from_sources(SOURCE_URLS)
    system_prompt, user_prompt = _build_prompts(safe_task, safe_context, source_context)

    async def generate():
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
                        break
                    try:
                        chunk = json.loads(chunk_str)
                        delta = (
                            chunk.get("choices", [{}])[0]
                            .get("delta", {})
                            .get("content", "")
                        )
                        if delta:
                            yield f"data: {json.dumps({'agent': AGENT_NAME, 'chunk': delta})}\n\n"
                    except json.JSONDecodeError:
                        pass
        except httpx.HTTPError as exc:
            yield f"data: {json.dumps({'error': str(exc)})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")
