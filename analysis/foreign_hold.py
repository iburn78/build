from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import threading
import time

import pandas as pd
import requests

# how-long desn't really matter
DEFAULT_START_DATE = '2020-01-01'
FH_REGEN_PERIOD_HR = 8  # hours

FH_WORKER_COUNT = 1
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


def generate_fh_data():
    """Return prices, volumes, and foreign holdings."""
    from datetime import timedelta
    from pathlib import Path

    from data.tools.load import df_krx

    output_dir = Path(__file__).resolve().parent / "data"
    output_dir.mkdir(parents=True, exist_ok=True)
    file_patterns = {
        "prices": "prices_{timestamp}.pickle",
        "volumes": "volumes_{timestamp}.pickle",
        "fh": "fh_{timestamp}.pickle",
    }
    base_kinds = ("prices", "volumes", "fh")

    existing = {
        kind: {
            path.name.removeprefix(file_patterns[kind].split("{timestamp}")[0]).removesuffix(".pickle"): path
            for path in output_dir.glob(file_patterns[kind].format(timestamp="*"))
        }
        for kind in base_kinds
    }
    common_timestamps = set.intersection(*(set(files) for files in existing.values()))
    now = datetime.now()
    fresh_sets = []
    for timestamp in common_timestamps:
        try:
            file_time = datetime.strptime(timestamp, "%Y-%m-%d_%H:%M")
        except ValueError:
            continue
        if now - file_time < timedelta(hours=FH_REGEN_PERIOD_HR):
            fresh_sets.append((file_time, timestamp))

    if fresh_sets:
        timestamp = max(fresh_sets)[1]
        frames = {
            kind: pd.read_pickle(existing[kind][timestamp])
            for kind in base_kinds
        }
        return tuple(frames[kind] for kind in base_kinds)

    codes = [str(code).zfill(6) if str(code).isdigit() else str(code) for code in df_krx.index]
    started_at = datetime.now()
    print(
        f"[{started_at:%Y-%m-%d %H:%M:%S}] Starting download of {len(codes)} codes "
        f"with {FH_WORKER_COUNT} workers (request gap: {FH_REQUEST_GAP_SEC} sec)."
    )

    downloaded = {}
    failed = {}
    completed = 0
    milestones = (25, 50, 75, 100)
    next_milestone = 0
    with ThreadPoolExecutor(max_workers=FH_WORKER_COUNT) as executor:
        futures = {
            executor.submit(fetch_code_fh, code, on_retry=_log_fh_retry): code
            for code in codes
        }
        for future in as_completed(futures):
            code = futures[future]
            completed += 1
            try:
                downloaded[code] = future.result()
            except Exception as exc:
                failed[code] = exc

            percent_done = completed * 100 / len(codes)
            if next_milestone < len(milestones) and percent_done >= milestones[next_milestone]:
                milestone = milestones[next_milestone]
                print(
                    f"[{datetime.now():%Y-%m-%d %H:%M:%S}] "
                    f"{milestone}% done ({completed}/{len(codes)} codes).",
                    flush=True,
                )
                next_milestone += 1

    ended_at = datetime.now()
    print(
        f"[{ended_at:%Y-%m-%d %H:%M:%S}] Finished download with "
        f"{FH_WORKER_COUNT} workers: {len(downloaded)} succeeded, "
        f"{len(failed)} failed in {ended_at - started_at}."
    )
    if failed:
        for code, exc in failed.items():
            print(
                f"[{ended_at:%Y-%m-%d %H:%M:%S}] Finally failed {code}: "
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
        raise RuntimeError(
            f"Could not download {len(failed)} codes; no new pickle files were saved."
        )

    prices, volumes, foreign_holdings = {}, {}, {}
    for code, data in downloaded.items():
        if data.empty:
            continue
        prices[code] = data["Close"]
        volumes[code] = data["Volume"]
        foreign_holdings[code] = data["ForeignHold"]

    frames = {
        "prices": pd.DataFrame(prices).rename_axis("Date"),
        "volumes": pd.DataFrame(volumes).rename_axis("Date"),
        "fh": pd.DataFrame(foreign_holdings).rename_axis("Date"),
    }
    timestamp = now.strftime("%Y-%m-%d_%H:%M")
    saved = {}
    for kind, frame in frames.items():
        path = output_dir / file_patterns[kind].format(timestamp=timestamp)
        frame.to_pickle(path)
        saved[kind] = path

    # Prune previous generations only after all three replacements are saved.
    for kind, pattern in file_patterns.items():
        for path in output_dir.glob(pattern.format(timestamp="*")):
            if path != saved[kind]:
                path.unlink()
    return tuple(frames[kind] for kind in base_kinds)


if __name__ == "__main__":
    prices_df, volumes_df, fh_df = generate_fh_data()
    print(prices_df, volumes_df, fh_df)
