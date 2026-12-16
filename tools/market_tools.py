"""Cached market data helpers."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen

from build.models.settings import (
    BASE_PERIOD, DATA_MARKET_DIR, FG_CHART_FETCH_PERIOD_HR,
    IR_FX_REFRESH_PERIOD_HR, MEASURE_PERIOD,
)


KOSPI_FG_API = "https://kospi.feargreedchart.com/api/?action=kospi"
KOSPI_FG_FILE = DATA_MARKET_DIR / "feargreedchart.json"
_KOSPI_FG_CACHE_LOCK = threading.Lock()

RATES_FILES = {
    "kr_bonds": DATA_MARKET_DIR / "kr_bonds.feather",
    "us_bonds": DATA_MARKET_DIR / "us_bonds.feather",
    "kor_usd_fx": DATA_MARKET_DIR / "kor_usd_fx.feather",
}
RATES_META_FILE = DATA_MARKET_DIR / "rates_meta.json"
_RATES_CACHE_LOCK = threading.Lock()
_RATES_CACHE_VERSION = 2


def _fetch_bond_series(country: str, maturities: tuple[int, ...]) -> "pd.DataFrame":
    import pandas as pd
    import requests

    headers = {"User-Agent": "Mozilla/5.0"}
    frames = {}
    for years in maturities:
        url = f"https://api.stock.naver.com/marketindex/bond/{country}{years}YT=RR/prices"
        params = {"page": 1, "pageSize": 60}
        rows = []
        while True:
            response = requests.get(url, params=params, headers=headers, timeout=20)
            response.raise_for_status()
            items = response.json()
            if not items:
                break
            rows.extend(items)
            if len(items) < 60:
                break
            params["page"] += 1
        values = pd.DataFrame({
            "Date": pd.to_datetime([item["localTradedAt"][:10] for item in rows]),
            "Close": [item["closePrice"] for item in rows],
        })
        if values.empty:
            frames[f"{country}{years}Y"] = pd.Series(dtype="float64")
        else:
            values["Close"] = pd.to_numeric(values["Close"], errors="coerce")
            frames[f"{country}{years}Y"] = values.drop_duplicates("Date").set_index("Date")["Close"]
    return pd.concat(frames, axis=1).sort_index()


def _fetch_kor_usd_fx() -> "pd.DataFrame":
    import pandas as pd
    import requests

    end = pd.Timestamp.today().normalize()
    url = "https://query1.finance.yahoo.com/v8/finance/chart/KRW=X"
    params = {
        "period1": 0,
        "period2": int((end + pd.Timedelta(days=2)).timestamp()),
        "interval": "1d",
    }
    response = requests.get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    frame = pd.DataFrame(
        result["indicators"]["quote"][0],
        index=pd.to_datetime(result["timestamp"], unit="s", utc=True).tz_convert("Asia/Seoul").tz_localize(None).normalize(),
    )
    frame = frame.rename(columns=str.title)
    return frame.loc[:end, ["Open", "High", "Low", "Close"]]


def _read_rates_cache():
    import pandas as pd

    try:
        meta = json.loads(RATES_META_FILE.read_text(encoding="utf-8"))
        downloaded_at = datetime.fromisoformat(meta["downloaded_at"].replace("Z", "+00:00"))
        data = {key: pd.read_feather(path).set_index("Date") for key, path in RATES_FILES.items()}
        for frame in data.values():
            frame.index = pd.to_datetime(frame.index)
            frame.index.name = "Date"
        return data, meta, max(0.0, time.time() - downloaded_at.timestamp())
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None, None, None


def get_rates_data() -> dict:
    """Load cached government bond and KRW/USD series, refreshing every configured TTL."""
    ttl = max(0.0, float(IR_FX_REFRESH_PERIOD_HR)) * 3600
    cached, meta, age = _read_rates_cache()
    if cached is not None and meta.get("cache_version") == _RATES_CACHE_VERSION and age < ttl:
        return _rates_payload(cached, meta)
    with _RATES_CACHE_LOCK:
        cached, meta, age = _read_rates_cache()
        if cached is not None and meta.get("cache_version") == _RATES_CACHE_VERSION and age < ttl:
            return _rates_payload(cached, meta)
        try:
            fresh = {
                "kr_bonds": _fetch_bond_series("KR", (1, 2, 3, 5, 10, 20, 30)),
                "us_bonds": _fetch_bond_series("US", (1, 2, 5, 10, 20, 30)),
                "kor_usd_fx": _fetch_kor_usd_fx(),
            }
            downloaded_at = datetime.now().astimezone().isoformat(timespec="seconds")
            DATA_MARKET_DIR.mkdir(parents=True, exist_ok=True)
            for key, frame in fresh.items():
                temporary_data = RATES_FILES[key].with_suffix(".feather.tmp")
                frame.rename_axis("Date").reset_index().to_feather(temporary_data)
                temporary_data.replace(RATES_FILES[key])
            new_meta = {
                "downloaded_at": downloaded_at,
                "cache_version": _RATES_CACHE_VERSION,
                "base_period_days": BASE_PERIOD,
                "measure_period_days": MEASURE_PERIOD,
            }
            temporary = RATES_META_FILE.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(new_meta, indent=2) + "\n", encoding="utf-8")
            temporary.replace(RATES_META_FILE)
            return _rates_payload(fresh, new_meta)
        except Exception:
            if cached is not None:
                return _rates_payload(cached, meta)
            raise


def _rates_payload(data: dict, meta: dict) -> dict:
    import pandas as pd

    meta = dict(meta)
    meta.setdefault("base_period_days", BASE_PERIOD)
    meta.setdefault("measure_period_days", MEASURE_PERIOD)

    def records(frame):
        output = frame.rename_axis("Date").reset_index()
        output["Date"] = output["Date"].dt.strftime("%Y-%m-%d")
        return [
            {key: (None if pd.isna(value) else value.item() if hasattr(value, "item") else value)
             for key, value in row.items()}
            for row in output.to_dict(orient="records")
        ]

    return {
        "kr_bonds": records(data["kr_bonds"]),
        "us_bonds": records(data["us_bonds"]),
        "kor_usd_fx": records(data["kor_usd_fx"]),
        "meta": meta,
    }


def load_kr_bonds():
    return _load_rates_frame("kr_bonds")


def load_us_bonds():
    return _load_rates_frame("us_bonds")


def load_kor_usd_fx():
    return _load_rates_frame("kor_usd_fx")


def _load_rates_frame(key):
    """Load one cached DataFrame, applying the shared refresh rule first."""
    import pandas as pd
    payload = get_rates_data()
    frame = pd.DataFrame(payload[key])
    if frame.empty:
        frame.index = pd.DatetimeIndex([], name="Date")
        return frame
    frame["Date"] = pd.to_datetime(frame["Date"])
    return frame.set_index("Date").sort_index()


def get_kospi_fear_greed() -> dict:
    """Return cached KOSPI sentiment, refreshing it after the configured TTL.

    ``updated`` records when this local JSON cache was last fetched and
    controls its refresh interval. The upstream ``meta.generated_at_utc`` is
    preserved for display in Korean local time.
    If a refresh fails, an existing snapshot is returned as a stale fallback.
    """
    refresh_period_seconds = max(0.0, float(FG_CHART_FETCH_PERIOD_HR)) * 3600

    def cache_updated_at(payload):
        try:
            value = payload.get("updated")
            if value:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().timestamp()
        except (AttributeError, TypeError, ValueError):
            pass
        return KOSPI_FG_FILE.stat().st_mtime

    def load_cache():
        try:
            payload = json.loads(KOSPI_FG_FILE.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                return None, None
            age_seconds = max(0.0, time.time() - cache_updated_at(payload))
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

            payload["updated"] = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")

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
