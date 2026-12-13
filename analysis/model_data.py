"""Cached market snapshot access and compact per-model raw series storage."""
from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from build.models.settings import BASE_PERIOD
from build.tools.analysis_tools import DEFAULT_KRW_UNIT

MARKET_DIR = Path(__file__).resolve().parents[2] / "data" / "market"
DATA_DAYS = BASE_PERIOD + int(np.ceil(BASE_PERIOD * 0.20))


def _snapshot_files() -> tuple[str | None, Path | None, Path | None, Path | None]:
    return _snapshot_files_for_directory_mtime(MARKET_DIR.stat().st_mtime_ns)


@lru_cache(maxsize=4)
def _snapshot_files_for_directory_mtime(
    _directory_mtime_ns: int,
) -> tuple[str | None, Path | None, Path | None, Path | None]:
    """Pick the newest FH snapshot and matching-or-older price/volume snapshots."""
    def dated_files(prefix: str) -> dict[str, Path]:
        found = {}
        for path in MARKET_DIR.glob(f"{prefix}_*.feather"):
            stamp = path.stem[len(prefix) + 1:]
            try:
                datetime.strptime(stamp, "%Y-%m-%d_%H%M")
            except ValueError:
                continue
            found[stamp] = path
        return found

    fh_files = dated_files("fh")
    if not fh_files:
        return None, None, None, None
    stamp = max(fh_files)
    price_files, volume_files = dated_files("prices"), dated_files("volumes")
    eligible_prices = [key for key in price_files if key <= stamp]
    eligible_volumes = [key for key in volume_files if key <= stamp]
    price = price_files[max(eligible_prices)] if eligible_prices else None
    volume = volume_files[max(eligible_volumes)] if eligible_volumes else None
    return stamp.replace("_", " "), fh_files[stamp], price, volume


@lru_cache(maxsize=2)
def _read_snapshot(stamp: str, fh_path: str, price_path: str, volume_path: str,
                   fh_mtime: int, price_mtime: int, volume_mtime: int,
                   pv_mtime: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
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
    pv_path = MARKET_DIR / "pv_info.json"
    pv_info = json.loads(pv_path.read_text(encoding="utf-8"))
    return fh, prices, volumes, pv_info.get("outshares", {})


def _source_data(snapshot=None):
    stamp, fh_path, price_path, volume_path = snapshot or _snapshot_files()
    if not stamp or not fh_path or not price_path or not volume_path:
        return None
    pv_path = MARKET_DIR / "pv_info.json"
    try:
        loaded = _read_snapshot(
            stamp, str(fh_path), str(price_path), str(volume_path),
            fh_path.stat().st_mtime_ns, price_path.stat().st_mtime_ns,
            volume_path.stat().st_mtime_ns, pv_path.stat().st_mtime_ns,
        )
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None
    return stamp, *loaded


def _series_map(series: pd.Series, scale: float = 1.0) -> dict[str, float | None]:
    series = pd.to_numeric(series, errors="coerce").sort_index().tail(DATA_DAYS)
    return {
        date.strftime("%Y-%m-%d"): (float(value / scale) if pd.notna(value) else None)
        for date, value in series.items()
    }


def _leaf_data(model, source, stamp: str) -> dict:
    _stamp, fh, prices, volumes, outshares = source
    code = str(getattr(model, "profile_code", None) or getattr(model, "code", ""))
    if not code:
        return {}
    code = code.zfill(6) if code.isdigit() else code
    unit = float(((getattr(model, "financials", None) or {}).get("meta") or {}).get("unit") or DEFAULT_KRW_UNIT)
    fh_series = fh[code] if code in fh.columns else pd.Series(dtype=float)
    price_series = prices[code] if code in prices.columns else pd.Series(dtype=float)
    volume_series = volumes[code] if code in volumes.columns else pd.Series(dtype=float)
    try:
        shares = float(outshares.get(code, outshares.get(code.lstrip("0"), 0)))
    except (TypeError, ValueError):
        shares = 0.0
    marcap = price_series * shares if shares > 0 else price_series * np.nan
    amount = price_series * volume_series
    return {
        "updated": stamp,
        "members": [code],
        "unit": unit,
        "fh": _series_map(fh_series),
        "marcap": _series_map(marcap, unit),
        "amount": _series_map(amount, unit),
    }


def _saved_series(member, key: str, name: str | None = None) -> pd.Series:
    values = (getattr(member, "data", None) or {}).get(key) or {}
    if not isinstance(values, dict):
        return pd.Series(dtype=float)
    return pd.Series(values, dtype=float, name=name or key).rename_axis("Date")


def _aggregate_data(model, stamp: str) -> dict:
    members = list(model.get_subitems().values())
    member_ids = [f"{type(member).__name__}:{member.key}" for member in members]
    member_data = [(member, getattr(member, "data", {}) or {}) for member in members]
    unit = float(((getattr(model, "financials", None) or {}).get("meta") or {}).get("unit") or DEFAULT_KRW_UNIT)
    def converted(member, name: str, index: int) -> pd.Series:
        member_unit = float(((getattr(member, "financials", None) or {}).get("meta") or {}).get("unit") or DEFAULT_KRW_UNIT)
        return _saved_series(member, name, str(index)) * (member_unit / unit)

    market_caps = [converted(member, "marcap", index) for index, (member, _) in enumerate(member_data)]
    holdings = [_saved_series(member, "fh", str(index)) for index, (member, _) in enumerate(member_data)]
    if not members:
        return {"updated": stamp, "members": member_ids, "unit": unit,
                "fh": {}, "marcap": {}, "amount": {}}
    marcap_frame = pd.concat(market_caps, axis=1) if market_caps else pd.DataFrame()
    fh_frame = pd.concat(holdings, axis=1) if holdings else pd.DataFrame()
    weights = marcap_frame.reindex(columns=fh_frame.columns)
    weighted = fh_frame.mul(weights)
    fh_num = weighted.sum(axis=1, min_count=1)
    fh_den = weights.where(fh_frame.notna()).sum(axis=1, min_count=1)
    fh_avg = fh_num.div(fh_den.where(fh_den != 0))
    marcap_total = marcap_frame.sum(axis=1, min_count=1)
    amounts = [converted(member, "amount", index) for index, (member, _) in enumerate(member_data)]
    amount_total = pd.concat(amounts, axis=1).sum(axis=1, min_count=1) if amounts else pd.Series(dtype=float)
    return {
        "updated": stamp,
        "members": member_ids,
        "unit": unit,
        "fh": {key: (float(value) if pd.notna(value) else None) for key, value in fh_avg.tail(DATA_DAYS).items()},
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
    current_members = (
        [f"{type(member).__name__}:{member.key}" for member in model.get_subitems().values()]
        if type(model).__name__ not in {"Profile", "Segment"} else
        [str(getattr(model, "profile_code", None) or getattr(model, "code", ""))]
    )
    if old.get("updated") == stamp and old.get("members") == current_members:
        return False
    source = _source_data(snapshot)
    if source is None:
        return False
    if type(model).__name__ in {"Profile", "Segment"}:
        current = _leaf_data(model, source, stamp)
    else:
        current = _aggregate_data(model, stamp)
    if not current:
        return False
    model.data = current
    return True
