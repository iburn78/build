"""Derive saved consensus series from local data without fetching market data."""
from bisect import bisect_right
from functools import lru_cache
import math
from datetime import date



def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _date(value):
    try:
        return date.fromisoformat(str(value)[:10].replace("/", "-")).isoformat()
    except ValueError:
        return None


def _points(values):
    items = values.items() if isinstance(values, dict) else (
        (point.get("date"), point.get("value")) for point in (values or []) if isinstance(point, dict)
    )
    result = {}
    for key, value in items:
        day, number = _date(key), _number(value)
        if day and number is not None:
            result[day] = number
    return dict(sorted(result.items()))


def _asof(series, day):
    dates, values = series
    index = bisect_right(dates, day) - 1
    return values[index] if index >= 0 else None


def _indexed(points):
    values = _points(points)
    return list(values), list(values.values())


def leaf_consensus(source, marcap, shares, unit):
    """Market caps and target caps use the same model currency unit."""
    source = source or {}
    cap = _indexed(marcap)
    shares, unit = _number(shares), _number(unit)
    result = {"target_marcap": {}, "increase_capacity": {}, "invest_grade": {}}
    if shares and shares > 0 and unit and unit > 0:
        for day, price in _points(source.get("target_price")).items():
            if price <= 0:
                continue
            target = price * shares / unit
            result["target_marcap"][day] = target
            actual = _asof(cap, day)
            if actual is not None and actual > 0:
                result["increase_capacity"][day] = (target - actual) / actual * 100
    grades = _points(source.get("invest_grade"))
    result["invest_grade"] = grades
    return result


@lru_cache(maxsize=1)
def _historical_price_inputs():
    """Load local price history and share counts once per process."""
    from data.tools.load import df_krx, get_prices

    return get_prices(), df_krx


def _historical_caps(code, source, marcap, shares, unit):
    """Use the same local price and share inputs as FinancialsData for missing dates."""
    source = source or {}
    targets = set(_points(source.get("target_price"))) | set(_points(source.get("invest_grade")))
    cap_dates = _indexed(marcap)[0]
    missing = [day for day in targets if not cap_dates or day < cap_dates[0]]
    shares, unit = _number(shares), _number(unit)
    if not missing or not code or not shares or not unit or shares <= 0 or unit <= 0:
        return {}
    prices, df_krx = _historical_price_inputs()

    code = str(code)
    if code not in prices.columns or code not in df_krx.index:
        return {}
    historical_shares = _number(df_krx.at[code, "Stocks"])
    if not historical_shares or historical_shares <= 0:
        return {}
    series = prices[code].dropna().sort_index()
    result = {}
    for day in missing:
        close = _number(series.asof(day))
        if close is not None and close > 0:
            result[day] = close * historical_shares / unit
    return result


def _aggregate_historical_caps(members, current_caps, unit):
    """Keep historical weights available to parent value chains."""
    unit = _number(unit) or 1
    first = min(current_caps, default="9999-12-31")
    days = sorted({day for consensus, _, _ in members
                   for metric in ("increase_capacity", "invest_grade")
                   for day in (consensus or {}).get(metric, {}) if day < first})
    caps = [(_indexed(cap), _number(scale) or 1) for _, cap, scale in members]
    result = {}
    for day in days:
        values = [value * scale / unit for cap, scale in caps
                  if (value := _asof(cap, day)) is not None and value > 0]
        if values:
            result[day] = sum(values)
    return result


def weighted_consensus(members):
    """Forward-fill each metric and each weight independently, without backfilling."""
    prepared = []
    for consensus, marcap, unit in members:
        scale = _number(unit) or 1
        dates, values = _indexed(marcap)
        prepared.append((
            {key: _indexed((consensus or {}).get(key)) for key in ("increase_capacity", "invest_grade")},
            (dates, [value * scale for value in values]),
        ))
    result = {"increase_capacity": {}, "invest_grade": {}}
    for key in result:
        # Reweight at each consensus observation date using the latest available cap.
        days = sorted({day for metrics, _ in prepared for day in metrics[key][0]})
        for day in days:
            numerator = denominator = 0.0
            for metrics, cap in prepared:
                value, weight = _asof(metrics[key], day), _asof(cap, day)
                if value is not None and weight is not None and weight > 0:
                    numerator += value * weight
                    denominator += weight
            if denominator:
                result[key][day] = numerator / denominator
    return result


def sync_consensus(model, parent=None):
    """Recalculate consensus and persist only when the resulting data changes."""
    kind = type(model).__name__
    if kind not in {"Profile", "Segment", "Component", "ValueChain"}:
        return False
    data = model.data
    if kind in {"Profile", "Segment"}:
        parent = parent or {}
        analysis = (data.get("fn_analysis") or {}) if kind == "Profile" else (parent.get("analysis") or {})
        source = analysis.get("consensus") or {}
        meta = (model.financials or {}).get("meta") or {}
        parent_meta = parent.get("meta") or {}
        shares = meta.get("outshares") or parent_meta.get("outshares")
        unit = data.get("unit") or meta.get("unit") or parent_meta.get("unit")
        marcap = data.get("marcap") or parent.get("marcap") or {}
        code = meta.get("code") or parent_meta.get("code") or getattr(model, "code", None) or getattr(model, "profile_code", None)
        historical = _historical_caps(code, source, marcap, shares, unit)
        derived = leaf_consensus(source, {**historical, **marcap}, shares, unit)
        historical_caps = historical
    else:
        members = list(model.get_subitems().values())
        inputs = []
        for member in members:
            member_data = member.data or {}
            cap = {**(member_data.get("consensus_marcap") or {}), **(member_data.get("marcap") or {})}
            inputs.append((member_data.get("consensus") or {}, cap, member_data.get("unit")
                           or ((member.financials or {}).get("meta") or {}).get("unit") or 1))
        derived = weighted_consensus(inputs)
        historical_caps = _aggregate_historical_caps(inputs, data.get("marcap") or {}, data.get("unit"))
    changed = (data.get("consensus") != derived or data.get("consensus_marcap") != historical_caps
               or "consensus_signature" in data)
    if changed:
        data["consensus"] = derived
        data["consensus_marcap"] = historical_caps
        data.pop("consensus_signature", None)
    return changed
