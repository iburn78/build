from datetime import datetime
import threading
import time

import pandas as pd
import requests

DEFAULT_START_DATE = '2020-01-01'
FH_REQUEST_GAP_SEC = 0.1
_request_start_lock = threading.Lock()
_last_request_started = 0.0

# Close is 최종가 (inc extended time)
# this returns with foreign holdings
def _wait_for_request_slot():
    """Keep request starts at least FH_REQUEST_GAP_SEC apart across workers."""
    global _last_request_started
    with _request_start_lock:
        now = time.monotonic()
        wait = FH_REQUEST_GAP_SEC - (now - _last_request_started)
        if wait > 0:
            time.sleep(wait)
        _last_request_started = time.monotonic()


def _log_fh_retry(symbol, attempt, max_attempts, delay):
    """Log retries for bulk FH downloads without coupling logging to fetching."""
    print(
        f"[{datetime.now():%Y-%m-%d %H:%M:%S}] "
        f"Retrying {symbol} after a transient request error "
        f"(attempt {attempt}/{max_attempts}) in {delay:g}s.",
        flush=True,
    )


def fetch_code_fh(symbol, start=None, end=None, on_retry=None):
    """Return daily OHLCV and ForeignHold data for a Naver ticker."""
    start = pd.Timestamp(start) if start is not None else pd.Timestamp(DEFAULT_START_DATE)
    end = pd.Timestamp(end) if end is not None else pd.Timestamp.today().normalize()
    url = (
        f"https://api.stock.naver.com/chart/domestic/item/{symbol}/day"
        f"?startDateTime={start:%Y%m%d}0000&endDateTime={end:%Y%m%d}2359"
    )
    max_attempts = 4
    for attempt in range(1, max_attempts + 1):
        response = None
        try:
            _wait_for_request_slot()
            response = requests.get(url, timeout=(5, 15))
            response.raise_for_status()
            break
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if status != 429 and status < 500 or attempt == max_attempts:
                raise
            retry_after = exc.response.headers.get("Retry-After") if exc.response is not None else None
        except (requests.Timeout, requests.ConnectionError):
            if attempt == max_attempts:
                raise
            retry_after = None

        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            delay = 2 ** (attempt - 1)
        if on_retry is not None:
            on_retry(symbol, attempt, max_attempts, delay)
        time.sleep(delay)

    df = pd.DataFrame(response.json())
    if df.empty:
        return df

    df["Date"] = pd.to_datetime(df["localDate"])
    df = df.set_index("Date").sort_index()
    df = df.rename(columns={
        "closePrice": "Close",
        "openPrice": "Open",
        "highPrice": "High",
        "lowPrice": "Low",
        "accumulatedTradingVolume": "Volume",
        "foreignRetentionRate": "ForeignHold",
    })
    if "ForeignHold" not in df.columns:
        df["ForeignHold"] = pd.NA
    columns = ["Open", "High", "Low", "Close", "Volume", "ForeignHold"]
    df = df.loc[start:end, [column for column in columns if column in df.columns]]
    df["Change"] = df["Close"].pct_change()
    return df
