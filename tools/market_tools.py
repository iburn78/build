"""Cached market data helpers."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

from build.models.settings import DATA_MARKET_DIR, fg_chart_fetch_period_hr


KOSPI_FG_API = "https://kospi.feargreedchart.com/api/?action=kospi"
KOSPI_FG_FILE = DATA_MARKET_DIR / "feargreedchart.json"
_KOSPI_FG_CACHE_LOCK = threading.Lock()


def get_kospi_fear_greed() -> dict:
    """Return cached KOSPI sentiment, refreshing it after the configured TTL.

    File modification time records when the API snapshot was fetched, while
    the payload's ``updated`` field records the source's market-data date.
    If a refresh fails, an existing snapshot is returned as a stale fallback.
    """
    refresh_period_seconds = max(0.0, float(fg_chart_fetch_period_hr)) * 3600

    def load_cache():
        try:
            payload = json.loads(KOSPI_FG_FILE.read_text(encoding="utf-8"))
            age_seconds = max(0.0, time.time() - KOSPI_FG_FILE.stat().st_mtime)
            return payload, age_seconds
        except (OSError, json.JSONDecodeError):
            return None, None

    cached, age_seconds = load_cache()
    if cached is not None and age_seconds < refresh_period_seconds:
        return cached

    # A chart may be opened in several tabs at once. Recheck after acquiring
    # the lock so those requests share one source fetch.
    with _KOSPI_FG_CACHE_LOCK:
        cached, age_seconds = load_cache()
        if cached is not None and age_seconds < refresh_period_seconds:
            return cached

        request = Request(KOSPI_FG_API, headers={"User-Agent": "market-data-client/1.0"})
        try:
            with urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or "score" not in payload or "updated" not in payload:
                raise ValueError("Unexpected KOSPI Fear & Greed API response.")

            DATA_MARKET_DIR.mkdir(parents=True, exist_ok=True)
            temporary_file = KOSPI_FG_FILE.with_suffix(".json.tmp")
            temporary_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temporary_file.replace(KOSPI_FG_FILE)
            return payload
        except Exception:
            if cached is not None:
                return cached
            raise
