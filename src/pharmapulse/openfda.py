"""Small openFDA client: throttling, retries with backoff, on-disk cache, pagination."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Iterator

import requests

from . import config

RETRY_STATUS = {429, 500, 502, 503, 504}


class OpenFDAError(RuntimeError):
    pass


class OpenFDAClient:
    def __init__(self, api_key=None, cache_dir=None, min_interval=None, max_retries=6,
                 session=None, use_cache=True, sleep=time.sleep):
        self.api_key = config.API_KEY if api_key is None else api_key
        self.cache_dir = Path(cache_dir or config.CACHE_DIR)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval = config.MIN_INTERVAL_S if min_interval is None else min_interval
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.use_cache = use_cache
        self._sleep = sleep
        self._last_call = 0.0
        self.calls_made = 0
        self.cache_hits = 0
        self.last_meta: dict = {}

    def _cache_path(self, path: str, params: dict) -> Path:
        key = json.dumps([path, sorted(params.items())], default=str)
        return self.cache_dir / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".json")

    def _throttle(self):
        wait = self.min_interval - (time.monotonic() - self._last_call)
        if wait > 0:
            self._sleep(wait)
        self._last_call = time.monotonic()

    def _backoff(self, attempt: int, retry_after):
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            delay = min(2 ** attempt, 60)
        self._sleep(delay)

    def get(self, path: str, params: dict) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        cache_file = self._cache_path(path, params)
        if self.use_cache and cache_file.exists():
            self.cache_hits += 1
            return json.loads(cache_file.read_text(encoding="utf-8"))

        query = dict(params)
        if self.api_key:
            query["api_key"] = self.api_key  # never logged, never cached
        url = config.BASE_URL + path

        for attempt in range(self.max_retries):
            self._throttle()
            self.calls_made += 1
            try:
                resp = self.session.get(url, params=query, timeout=30)
            except requests.RequestException:
                self._backoff(attempt, None)
                continue
            if resp.status_code == 200:
                data = resp.json()
            elif resp.status_code == 404:  # openFDA uses 404 for "no matches"
                data = {"meta": {"results": {"skip": params.get("skip", 0), "total": 0}},
                        "results": []}
            elif resp.status_code in RETRY_STATUS:
                self._backoff(attempt, resp.headers.get("Retry-After"))
                continue
            else:
                raise OpenFDAError(f"HTTP {resp.status_code} for {path}: {resp.text[:200]}")
            cache_file.write_text(json.dumps(data), encoding="utf-8")
            return data
        raise OpenFDAError(f"Gave up on {path} after {self.max_retries} attempts")

    def paginate(self, path: str, search=None, sort=None, limit=None,
                 max_records=None) -> Iterator[dict]:
        limit = limit or config.MAX_PER_PAGE
        skip, emitted, total = 0, 0, None
        while True:
            page = self.get(path, {"search": search, "sort": sort, "limit": limit, "skip": skip})
            if total is None:
                self.last_meta = page.get("meta", {})
                total = self.last_meta.get("results", {}).get("total", 0)
            rows = page.get("results", [])
            if not rows:
                return
            for row in rows:
                yield row
                emitted += 1
                if max_records and emitted >= max_records:
                    return
            skip += len(rows)
            if skip >= total:
                return
            if skip >= config.MAX_SKIP:
                raise OpenFDAError("Reached openFDA skip limit; split the pull by date range.")
