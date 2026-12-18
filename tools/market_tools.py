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
    IR_FX_REFRESH_PERIOD_HR, MEASURE_PERIOD, MKT_FLOWS_REFRESH_PERIOD_HR,
)


KOSPI_FG_API = "https://kospi.feargreedchart.com/api/?action=kospi"
MARKET_META_FILE = DATA_MARKET_DIR / "market_meta.json"
_KOSPI_FG_CACHE_LOCK = threading.Lock()

RATES_FILES = {
    "kr_bonds": DATA_MARKET_DIR / "kr_bonds.feather",
    "us_bonds": DATA_MARKET_DIR / "us_bonds.feather",
    "kor_usd_fx": DATA_MARKET_DIR / "kor_usd_fx.feather",
}
_RATES_CACHE_LOCK = threading.Lock()
_RATES_CACHE_VERSION = 2

KOFIA_URL = "https://freesis.kofia.or.kr/meta/getMetaDataList.do"
KOFIA_HEADERS = {
    "Content-Type": "application/json",
    "Referer": "https://freesis.kofia.or.kr/",
    "User-Agent": "Mozilla/5.0",
}
# unit in 1M KRW
KOFIA_START_DATE = "20240101"
MARKET_FLOWS_FILES = {
    "market_fund_trend": DATA_MARKET_DIR / "market_fund_trend.feather",
    "margin_financing_trend": DATA_MARKET_DIR / "margin_financing_trend.feather",
    "stock_lending_trend": DATA_MARKET_DIR / "stock_lending_trend.feather",
}
MARKET_FLOW_SCREENS = {
    "market_fund_trend": { # 증시자금추이
        "id": "STATSCU0100000060",
        "columns": ["일자", "투자자예탁금", "장내파생상품 거래예수금",
                    "대고객 RP 매도잔고", "위탁매매 미수금",
                    "반대매매금액", "반대매매 비중"],
    },
    "margin_financing_trend": { # 신용공여 잔고 추이
        "id": "STATSCU0100000070",
        "columns": ["일자", "신용융자 전체", "신용융자 유가증권", "신용융자 코스닥",
                    "신용대주 전체", "신용대주 유가증권", "신용대주 코스닥",
                    "청약자금 대출", "예탁증권 담보융자"],
    },
    "stock_lending_trend": { # 대차거래추이
        "id": "STATSCU0100000140",
        "columns": ["일자", "구분", "체결주수", "상환주수",
                    "잔고주수", "잔고금액"],
    },
}
STOCK_LENDING_DETAIL_SCREEN = { # 대차거래내역 (use 'start' as date; 'end' no use)
    "id": "STATSCU0100000130",
    "columns": ["종목명", "종목코드", "체결주수", "상환주수",
                "잔고주수", "잔고금액"],
}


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
        market_meta = _read_market_meta()
        meta = market_meta.get("rates", market_meta)
        downloaded_at = datetime.fromisoformat(meta["downloaded_at"].replace("Z", "+00:00"))
        data = {key: pd.read_feather(path).set_index("Date") for key, path in RATES_FILES.items()}
        for frame in data.values():
            frame.index = pd.to_datetime(frame.index)
            frame.index.name = "Date"
        return data, meta, max(0.0, time.time() - downloaded_at.timestamp())
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None, None, None


def get_rates_data(force: bool = False) -> dict:
    """Load cached government bond and KRW/USD series, refreshing every configured TTL."""
    ttl = max(0.0, float(IR_FX_REFRESH_PERIOD_HR)) * 3600
    cached, meta, age = _read_rates_cache()
    if not force and cached is not None and meta.get("cache_version") == _RATES_CACHE_VERSION and age < ttl:
        return _rates_payload(cached, meta)
    with _RATES_CACHE_LOCK:
        cached, meta, age = _read_rates_cache()
        if not force and cached is not None and meta.get("cache_version") == _RATES_CACHE_VERSION and age < ttl:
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
            _write_market_meta_section("rates", new_meta)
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


def _read_market_meta() -> dict:
    try:
        payload = json.loads(MARKET_META_FILE.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_market_meta_section(section: str, value: dict) -> None:
    """Atomically update one market metadata section across server processes."""
    import fcntl

    DATA_MARKET_DIR.mkdir(parents=True, exist_ok=True)
    lock_path = DATA_MARKET_DIR / ".market_meta.lock"
    with lock_path.open("a", encoding="utf-8") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            market_meta = _read_market_meta()
            market_meta[section] = value
            temporary_file = MARKET_META_FILE.with_suffix(".json.tmp")
            temporary_file.write_text(
                json.dumps(market_meta, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temporary_file.replace(MARKET_META_FILE)
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _fetch_kofia_rows(screen: dict, start: str, end: str) -> "pd.DataFrame":
    import pandas as pd
    import urllib.error
    import urllib.request

    service_id = screen["id"]
    columns = screen["columns"]
    payload = {"dmSearch": {
        "tmpV40": "1000000", "tmpV41": "1", "tmpV1": "D",
        "tmpV45": start, "tmpV46": end, "OBJ_NM": service_id + "BO",
    }}
    last_error = None
    for attempt in range(6):
        try:
            request = urllib.request.Request(
                KOFIA_URL, data=json.dumps(payload).encode("utf-8"), headers=KOFIA_HEADERS)
            with urllib.request.urlopen(request, timeout=40) as response:
                raw = response.read()
            # Content-Length 가 없어서(Connection: close 스트리밍),
            # 중간에 끊겨도 HTTP 200 이다. 꼬리를 직접 본다.
            if not raw.rstrip().endswith(b"}"):
                raise ValueError("응답이 잘렸음 (%d bytes)" % len(raw))
            rows = json.loads(raw.decode("utf-8")).get("ds1", [])
            break
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError,
                urllib.error.URLError, OSError) as error:
            last_error = error
            time.sleep(2.0 * (attempt + 1))
    else:
        raise RuntimeError("조회 실패 %s: %s" % (service_id, last_error))

    output = []
    for row in rows:
        first = str(row.get("TMPV1", ""))
        if service_id != "STATSCU0100000130" and not (first.isdigit() and len(first) == 8):
            continue
        output.append({columns[index]: row.get("TMPV%d" % (index + 1))
                       for index in range(len(columns))})
    return pd.DataFrame(output, columns=columns)


def fetch_stock_lending_snapshot(target_date: str | None = None) -> "pd.DataFrame":
    """Fetch one date's stock lending detail snapshot for all listed companies."""
    date = target_date or datetime.now().strftime("%Y%m%d")
    if len(date) != 8 or not date.isdigit():
        raise ValueError("target_date must use YYYYMMDD format")
    return _fetch_kofia_rows(STOCK_LENDING_DETAIL_SCREEN, date, date)


def _read_market_flows_cache():
    import pandas as pd

    try:
        market_meta = _read_market_meta()
        meta = market_meta["market_flows"]
        downloaded_at = datetime.fromisoformat(meta["downloaded_at"].replace("Z", "+00:00"))
        data = {key: pd.read_feather(path) for key, path in MARKET_FLOWS_FILES.items()}
        return data, meta, max(0.0, time.time() - downloaded_at.timestamp())
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None, None, None


def get_market_flows_data(force: bool = False) -> dict:
    """Load cached KOFIA market-flow series, refreshing after the configured TTL."""
    ttl = max(0.0, float(MKT_FLOWS_REFRESH_PERIOD_HR)) * 3600
    cached, meta, age = _read_market_flows_cache()
    if not force and cached is not None and age < ttl:
        return _market_flows_payload(cached, meta)
    with _RATES_CACHE_LOCK:
        cached, meta, age = _read_market_flows_cache()
        if not force and cached is not None and age < ttl:
            return _market_flows_payload(cached, meta)
        try:
            end = datetime.now().strftime("%Y%m%d")
            fresh = {
                key: _fetch_kofia_rows(screen, KOFIA_START_DATE, end)
                for key, screen in MARKET_FLOW_SCREENS.items()
            }
            downloaded_at = datetime.now().astimezone().isoformat(timespec="seconds")
            DATA_MARKET_DIR.mkdir(parents=True, exist_ok=True)
            for key, frame in fresh.items():
                temporary_data = MARKET_FLOWS_FILES[key].with_suffix(".feather.tmp")
                frame.reset_index(drop=True).to_feather(temporary_data)
                temporary_data.replace(MARKET_FLOWS_FILES[key])
            new_meta = {"downloaded_at": downloaded_at, "start_date": KOFIA_START_DATE, "end_date": end}
            _write_market_meta_section("market_flows", new_meta)
            return _market_flows_payload(fresh, new_meta)
        except Exception:
            if cached is not None:
                return _market_flows_payload(cached, meta)
            raise


def _market_flows_payload(data: dict, meta: dict) -> dict:
    import pandas as pd

    def records(frame):
        output = frame.copy()
        if "일자" in output.columns:
            output["일자"] = pd.to_datetime(output["일자"], format="%Y%m%d", errors="coerce").dt.strftime("%Y-%m-%d")
        return [
            {key: (None if pd.isna(value) else value.item() if hasattr(value, "item") else value)
             for key, value in row.items()}
            for row in output.to_dict(orient="records")
        ]

    return {
        **{key: records(frame) for key, frame in data.items()},
        "meta": {
            **(meta or {}),
            "base_period_days": BASE_PERIOD,
            "measure_period_days": MEASURE_PERIOD,
        },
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


def get_kospi_fear_greed(force: bool = False) -> dict:
    """Return cached KOSPI sentiment, refreshing it after the configured TTL.

    ``updated`` records when this local snapshot was last fetched and
    controls its refresh interval. The upstream ``meta.generated_at_utc`` is
    preserved for display in Korean local time. The snapshot is stored in the
    shared market metadata file alongside the rates and market-flow timestamps.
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
        return MARKET_META_FILE.stat().st_mtime

    def load_cache():
        try:
            payload = _read_market_meta().get("fear_greed")
            if not isinstance(payload, dict):
                return None, None
            if not isinstance(payload, dict):
                return None, None
            age_seconds = max(0.0, time.time() - cache_updated_at(payload))
            return payload, age_seconds
        except (OSError, json.JSONDecodeError):
            return None, None

    cached, age_seconds = load_cache()
    if not force and cached is not None and age_seconds < refresh_period_seconds:
        return cached

    # A chart may be opened in several tabs at once. Recheck after acquiring
    # the lock so those requests share one source fetch.
    with _KOSPI_FG_CACHE_LOCK:
        cached, age_seconds = load_cache()
        if not force and cached is not None and age_seconds < refresh_period_seconds:
            return cached

        request = Request(KOSPI_FG_API, headers={"User-Agent": "market-data-client/1.0"})
        try:
            with urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict) or "score" not in payload or "updated" not in payload:
                raise ValueError("Unexpected KOSPI Fear & Greed API response.")

            payload["updated"] = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")

            DATA_MARKET_DIR.mkdir(parents=True, exist_ok=True)
            _write_market_meta_section("fear_greed", payload)
            return payload
        except Exception:
            if cached is not None:
                return cached
            raise
