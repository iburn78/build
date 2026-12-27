"""Cached market snapshot access and compact per-model raw series storage."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from build.models.settings import BASE_PERIOD, DATA_MARKET_DIR
from build.tools.analysis_tools import DEFAULT_KRW_UNIT

BUFFER_ = 0.2
DATA_DAYS = BASE_PERIOD + int(np.ceil(BASE_PERIOD * BUFFER_))
LENDING_DB = DATA_MARKET_DIR / "lendings_db.feather"


def _lending_db_stamp() -> int | None:
    try:
        return LENDING_DB.stat().st_mtime_ns
    except OSError:
        return None


def _snapshot_files() -> tuple[str | None, Path | None, Path | None, Path | None]:
    return _snapshot_files_for_directory_mtime(DATA_MARKET_DIR.stat().st_mtime_ns)


@lru_cache(maxsize=4)
def _snapshot_files_for_directory_mtime(
    _directory_mtime_ns: int,
) -> tuple[str | None, Path | None, Path | None, Path | None]:
    """Return the fixed FH data files and their collection timestamp."""
    meta = json.loads((DATA_MARKET_DIR / "financials_meta.json").read_text(encoding="utf-8"))
    stamp = meta["fh_snapshot"]["timestamp"]
    return (
        stamp.replace("_", " "),
        DATA_MARKET_DIR / "snapshot_foreignholdings.feather",
        DATA_MARKET_DIR / "snapshot_prices.feather",
        DATA_MARKET_DIR / "snapshot_volumes.feather",
    )


@lru_cache(maxsize=2)
def _read_snapshot(stamp: str, fh_path: str, price_path: str, volume_path: str,
                   fh_mtime: int, price_mtime: int, volume_mtime: int,
                   financials_meta_mtime: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    def read(path: str) -> pd.DataFrame:
        frame = pd.read_feather(path)
        if "Date" in frame.columns:
            frame = frame.set_index("Date")
        frame.index = pd.to_datetime(frame.index, errors="coerce").normalize()
        frame.columns = frame.columns.map(str)
        return frame.loc[~frame.index.isna()].sort_index()

    # SectorAnalysis uses the same memoized FH loader for assessment fields.
    from data.tools.load import load_foreign_holding_data

    fh, fh_stamp = load_foreign_holding_data()
    if fh_stamp != stamp:
        raise ValueError("FH snapshot changed during refresh")
    fh.index = pd.to_datetime(fh.index, errors="coerce").normalize()
    prices, volumes = read(price_path), read(volume_path)
    financials_meta = json.loads((DATA_MARKET_DIR / "financials_meta.json").read_text(encoding="utf-8"))
    return fh, prices, volumes, financials_meta.get("outshares", {})


@lru_cache(maxsize=2)
def _read_lendings(path: str, mtime: int) -> pd.DataFrame:
    frame = pd.read_feather(path)
    if "Date" in frame.columns:
        frame = frame.set_index("Date")
    frame.index = pd.to_datetime(frame.index, errors="coerce").normalize()
    frame.columns = frame.columns.map(str)
    return frame.loc[~frame.index.isna()].sort_index().apply(pd.to_numeric, errors="coerce")


def _source_data(snapshot=None):
    stamp, fh_path, price_path, volume_path = snapshot or _snapshot_files()
    if not stamp or not fh_path or not price_path or not volume_path:
        return None
    financials_meta_path = DATA_MARKET_DIR / "financials_meta.json"
    try:
        loaded = _read_snapshot(
            stamp, str(fh_path), str(price_path), str(volume_path),
            fh_path.stat().st_mtime_ns, price_path.stat().st_mtime_ns,
            volume_path.stat().st_mtime_ns, financials_meta_path.stat().st_mtime_ns,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None
    try:
        lending_path = LENDING_DB
        lending = _read_lendings(str(lending_path), lending_path.stat().st_mtime_ns)
    except (OSError, ValueError, TypeError):
        lending = pd.DataFrame()
    return stamp, *loaded, lending, _lending_db_stamp()


def _series_map(series: pd.Series, scale: float = 1.0) -> dict[str, float | None]:
    series = pd.to_numeric(series, errors="coerce").sort_index().tail(DATA_DAYS)
    return {
        date.strftime("%Y-%m-%d"): (float(value / scale) if pd.notna(value) else None)
        for date, value in series.items()
    }


def _leaf_data(model, source, stamp: str) -> dict:
    _stamp, fh, prices, volumes, outshares, lendings, lending_stamp = source
    code = str(getattr(model, "profile_code", None) or getattr(model, "code", ""))
    if not code:
        return {}
    code = code.zfill(6) if code.isdigit() else code
    model_meta = (getattr(model, "financials", None) or {}).get("meta") or {}
    unit = float(model_meta.get("unit") or DEFAULT_KRW_UNIT)
    fh_series = fh[code] if code in fh.columns else pd.Series(dtype=float)
    price_series = prices[code] if code in prices.columns else pd.Series(dtype=float)
    volume_series = volumes[code] if code in volumes.columns else pd.Series(dtype=float)
    try:
        shares = float(model_meta.get("outshares") or outshares.get(code, outshares.get(code.lstrip("0"), 0)))
    except (TypeError, ValueError):
        shares = 0.0
    marcap = price_series * shares if shares > 0 else price_series * np.nan
    amount = price_series * volume_series
    lending_series = lendings[code] if code in lendings.columns else pd.Series(dtype=float)
    lending_rate = lending_series / shares * 100 if shares > 0 else lending_series * np.nan
    return {
        "updated": stamp,
        "lending_updated": lending_stamp,
        "members": [code],
        "unit": unit,
        "fh": _series_map(fh_series),
        "lending": _series_map(lending_rate),
        "marcap": _series_map(marcap, unit),
        "amount": _series_map(amount, unit),
    }


def _saved_series(member, key: str, name: str | None = None) -> pd.Series:
    values = (getattr(member, "data", None) or {}).get(key) or {}
    if not isinstance(values, dict):
        return pd.Series(dtype=float)
    return pd.Series(values, dtype=float, name=name or key).rename_axis("Date")


def _aggregate_data(model, stamp: str, lending_stamp: int | None) -> dict:
    members = list(model.get_subitems().values())
    member_ids = [f"{type(member).__name__}:{member.key}" for member in members]
    member_data = [(member, getattr(member, "data", {}) or {}) for member in members]
    unit = float(((getattr(model, "financials", None) or {}).get("meta") or {}).get("unit") or DEFAULT_KRW_UNIT)
    def converted(member, name: str, index: int) -> pd.Series:
        member_unit = float(((getattr(member, "financials", None) or {}).get("meta") or {}).get("unit") or DEFAULT_KRW_UNIT)
        return _saved_series(member, name, str(index)) * (member_unit / unit)

    market_caps = [converted(member, "marcap", index) for index, (member, _) in enumerate(member_data)]
    holdings = [_saved_series(member, "fh", str(index)) for index, (member, _) in enumerate(member_data)]
    lendings = [_saved_series(member, "lending", str(index)) for index, (member, _) in enumerate(member_data)]
    if not members:
        return {"updated": stamp, "lending_updated": lending_stamp, "members": member_ids, "unit": unit,
                "fh": {}, "lending": {}, "marcap": {}, "amount": {}}
    marcap_frame = pd.concat(market_caps, axis=1) if market_caps else pd.DataFrame()
    fh_frame = pd.concat(holdings, axis=1) if holdings else pd.DataFrame()
    weights = marcap_frame.reindex(columns=fh_frame.columns)
    weighted = fh_frame.mul(weights)
    fh_num = weighted.sum(axis=1, min_count=1)
    fh_den = weights.where(fh_frame.notna()).sum(axis=1, min_count=1)
    fh_avg = fh_num.div(fh_den.where(fh_den != 0))
    lending_frame = pd.concat(lendings, axis=1) if lendings else pd.DataFrame()
    lending_weights = marcap_frame.reindex(columns=lending_frame.columns)
    lending_num = lending_frame.mul(lending_weights).sum(axis=1, min_count=1)
    lending_den = lending_weights.where(lending_frame.notna()).sum(axis=1, min_count=1)
    lending_avg = lending_num.div(lending_den.where(lending_den != 0))
    marcap_total = marcap_frame.sum(axis=1, min_count=1)
    amounts = [converted(member, "amount", index) for index, (member, _) in enumerate(member_data)]
    amount_total = pd.concat(amounts, axis=1).sum(axis=1, min_count=1) if amounts else pd.Series(dtype=float)
    return {
        "updated": stamp,
        "lending_updated": lending_stamp,
        "members": member_ids,
        "unit": unit,
        "fh": {key: (float(value) if pd.notna(value) else None) for key, value in fh_avg.tail(DATA_DAYS).items()},
        "lending": {key: (float(value) if pd.notna(value) else None) for key, value in lending_avg.tail(DATA_DAYS).items()},
        "marcap": {key: (float(value) if pd.notna(value) else None) for key, value in marcap_total.tail(DATA_DAYS).items()},
        "amount": {key: (float(value) if pd.notna(value) else None) for key, value in amount_total.tail(DATA_DAYS).items()},
    }


def update_model_data(model) -> bool:
    """Refresh raw data only for a new market snapshot or changed membership."""
    snapshot = _snapshot_files()
    stamp = snapshot[0]
    if not stamp:
        return False
    old = getattr(model, "data", None) or {}
    lending_stamp = _lending_db_stamp()
    current_members = (
        [f"{type(member).__name__}:{member.key}" for member in model.get_subitems().values()]
        if type(model).__name__ not in {"Profile", "Segment"} else
        [str(getattr(model, "profile_code", None) or getattr(model, "code", ""))]
    )
    if (old.get("updated") == stamp and old.get("lending_updated") == lending_stamp
            and old.get("members") == current_members):
        return False
    source = _source_data(snapshot)
    if source is None:
        return False
    if type(model).__name__ in {"Profile", "Segment"}:
        current = _leaf_data(model, source, stamp)
    else:
        current = _aggregate_data(model, stamp, lending_stamp)
    if not current:
        return False
    # Market snapshots replace market fields, while analysis is independently maintained.
    for key in ("fn_analysis", "consensus", "consensus_marcap"):
        if key in old:
            current[key] = old[key]
    model.data = current
    return True
