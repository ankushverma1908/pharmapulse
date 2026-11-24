"""Minimal Gemini REST client: retries, throttling, SQLite cache, token + cost accounting.
Uses plain HTTPS (no SDK) so behaviour does not depend on SDK versions. Key goes in a header only."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from . import config

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = {429, 500, 502, 503, 504}


class GeminiError(RuntimeError):
    pass


class GeminiQuotaError(GeminiError):
    """Daily free-tier quota is used up: retrying is pointless (and wastes requests)."""


@dataclass
class LLMResult:
    text: str
    prompt_tokens: int
    output_tokens: int
    thinking_tokens: int
    cached: bool


def load_pricing(path: Path | None = None) -> dict:
    p = path or (config.ROOT / "config" / "llm_pricing.json")
    return json.loads(p.read_text(encoding="utf-8"))["models"]


def list_cost(pricing: dict, model: str, prompt_tokens: int, output_tokens: int, thinking_tokens: int = 0) -> float:
    """Paid-tier list-price cost in USD. Thinking tokens are billed as output tokens."""
    m = pricing[model]
    return (prompt_tokens * m["input_per_m"] + (output_tokens + thinking_tokens) * m["output_per_m"]) / 1_000_000


class GeminiClient:
    def __init__(self, api_key: str, cache_path: Path | None = None, session=None,
                 min_interval: float = 0.5, max_retries: int = 6, sleep=time.sleep, log=print):
        if not api_key:
            raise GeminiError("GEMINI_API_KEY is empty. Set it in .env.")
        self._key = api_key
        self.session = session or requests.Session()
        self.min_interval, self.max_retries, self._sleep = min_interval, max_retries, sleep
        self._log = log
        self._last = 0.0
        self.calls_made = 0
        cache_path = Path(cache_path or (config.CACHE_DIR / "llm_cache.sqlite"))
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(cache_path)
        self.db.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, text TEXT, pt INT, ot INT, tt INT)")

    @staticmethod
    def _cache_key(model, system, user, params) -> str:
        return hashlib.sha256(json.dumps([model, system, user, params], sort_keys=True).encode()).hexdigest()

    def generate(self, model: str, system: str, user: str, temperature: float = 0.0,
                 max_output_tokens: int = 1024, thinking_level: str | None = None) -> LLMResult:
        params = {"t": temperature, "m": max_output_tokens, "th": thinking_level}
        k = self._cache_key(model, system, user, params)
        row = self.db.execute("SELECT text, pt, ot, tt FROM cache WHERE k=?", (k,)).fetchone()
        if row:
            return LLMResult(row[0], row[1], row[2], row[3], cached=True)

        gen_cfg = {"temperature": temperature, "maxOutputTokens": max_output_tokens,
                   "responseMimeType": "application/json"}
        if thinking_level:
            gen_cfg["thinkingConfig"] = {"thinkingLevel": thinking_level}
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": gen_cfg}
        url = ENDPOINT.format(model=model)
        headers = {"x-goog-api-key": self._key, "Content-Type": "application/json"}

        last_problem = "unknown"
        for attempt in range(self.max_retries):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            self.calls_made += 1
            try:
                resp = self.session.post(url, headers=headers, json=body, timeout=60)
            except requests.RequestException as exc:
                last_problem = type(exc).__name__
                delay = min(2 ** attempt, 60)
                self._log(f"  connection problem ({last_problem}); waiting {delay}s (attempt {attempt + 1}/{self.max_retries})")
                self._sleep(delay)
                continue
            if resp.status_code == 429 and "PerDay" in resp.text:
                m = re.search(r"retry in ([0-9hms.]+)", resp.text)
                when = m.group(1).rstrip(".") if m else "unknown"
                raise GeminiQuotaError(f"daily free-tier quota used up; the API says it resets in about {when}")
            if resp.status_code in RETRY_STATUS:
                last_problem = f"HTTP {resp.status_code}: {resp.text[:120]}"
                try:
                    delay = float(resp.headers.get("Retry-After"))
                except (TypeError, ValueError):
                    delay = min(2 ** attempt, 60)
                self._log(f"  API said {last_problem[:110]!r}; waiting {delay:.0f}s (attempt {attempt + 1}/{self.max_retries})")
                self._sleep(delay)
                continue
            if resp.status_code != 200:
                raise GeminiError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            cands = data.get("candidates") or []
            if not cands:
                raise GeminiError(f"no candidates returned: {json.dumps(data.get('promptFeedback'))[:200]}")
            parts = cands[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            u = data.get("usageMetadata", {})
            res = LLMResult(text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0),
                            u.get("thoughtsTokenCount", 0), cached=False)
            self.db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?,?,?)",
                            (k, res.text, res.prompt_tokens, res.output_tokens, res.thinking_tokens))
            self.db.commit()
            return res
        raise GeminiError(f"gave up after {self.max_retries} attempts; last problem: {last_problem}")
