"""Gemini Batch API helpers (50% of standard price). Pure functions are unit-tested; the thin client wrappers
follow https://ai.google.dev/gemini-api/docs/batch-api (read 2026-11-25)."""
from __future__ import annotations

import json
from typing import Iterable

from .llm_schema import parse_response

TERMINAL = {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}
BATCH_PRICE_MULTIPLIER = 0.5      # "Batch API usage is priced at 50% of the standard interactive API cost"
# MUST match the synchronous client in gemini.py, so batch and live answers are comparable:
GEN_CONFIG = {"temperature": 0.0, "maxOutputTokens": 1024, "responseMimeType": "application/json"}


def build_request(system: str, user: str) -> dict:
    return {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": dict(GEN_CONFIG)}


def build_line(key: str, system: str, user: str) -> str:
    return json.dumps({"key": key, "request": build_request(system, user)}, ensure_ascii=False)


def split_chunks(items: list, size: int) -> list[list]:
    if size < 1:
        raise ValueError("chunk size must be >= 1")
    return [items[i:i + size] for i in range(0, len(items), size)]


def _tok(usage: dict, camel: str, snake: str) -> int:
    return int(usage.get(camel, usage.get(snake, 0)) or 0)


def parse_output_line(line: str) -> dict:
    """One line of a batch result file -> the same record shape the synchronous runner writes."""
    obj = json.loads(line)
    key = obj.get("key") or (obj.get("metadata") or {}).get("key")
    resp = obj.get("response")
    if not resp:
        return {"recall_number": key, "error": "batch error: " + json.dumps(obj.get("error") or obj)[:250]}
    cands = resp.get("candidates") or []
    if not cands:
        return {"recall_number": key, "error": "no candidates: " + json.dumps(resp.get("promptFeedback"))[:200]}
    parts = (cands[0].get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    u = resp.get("usageMetadata") or resp.get("usage_metadata") or {}
    rec = {"recall_number": key,
           "prompt_tokens": _tok(u, "promptTokenCount", "prompt_token_count"),
           "output_tokens": _tok(u, "candidatesTokenCount", "candidates_token_count"),
           "thinking_tokens": _tok(u, "thoughtsTokenCount", "thoughts_token_count")}
    try:
        rec.update(parse_response(text).model_dump())
    except ValueError as exc:
        rec.update(error=str(exc), raw=text[:300])
    return rec


def parse_output_text(text: str) -> list[dict]:
    return [parse_output_line(l) for l in text.splitlines() if l.strip()]


def batch_cost(price: dict, prompt_tokens: int, output_tokens: int, thinking_tokens: int = 0) -> float:
    """price = {'input_per_m':..., 'output_per_m':...} (standard rates); batch is half."""
    std = (prompt_tokens * price["input_per_m"] + (output_tokens + thinking_tokens) * price["output_per_m"]) / 1e6
    return std * BATCH_PRICE_MULTIPLIER


# ---- thin wrappers around the official SDK (duck-typed so tests can pass a fake client) ----
def upload_file(client, path, display_name: str) -> str:
    from google.genai import types
    f = client.files.upload(file=str(path), config=types.UploadFileConfig(display_name=display_name, mime_type="jsonl"))
    return f.name


def create_job(client, model: str, file_name: str, display_name: str) -> str:
    return client.batches.create(model=model, src=file_name, config={"display_name": display_name}).name


def get_job(client, name: str) -> tuple[str, str | None, object]:
    j = client.batches.get(name=name)
    dest = getattr(j, "dest", None)
    return j.state.name, (getattr(dest, "file_name", None) if dest else None), getattr(j, "error", None)


def download_text(client, file_name: str) -> str:
    data = client.files.download(file=file_name)
    return data.decode("utf-8") if isinstance(data, (bytes, bytearray)) else str(data)
