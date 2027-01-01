"""Fetch and cache the starter FnGuide series shown in Profile Analysis popups."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from math import isfinite
import re

import pandas as pd
import requests

from build.models.settings import COST_ASSESS_PRECISION, FN_UPDATE_INTERVAL_DAYS


FN_API = "https://wcomp.fnguide.com/CompanyInfo"
SCHEMA_VERSION = 5
CONSOLIDATION_FALLBACK = ("C", "P")  # Connected first, then separate.
# Starter series requested for the Analysis popup. Add one entry per displayed
# series. ``parser`` selects the FnGuide payload shape; each entry documents the
# page/breadcrumb, API endpoint, row label, fallback scope, and source unit.
DATA_REQUESTS = {
    "operating_cash_flow": {
        "precision": 0,
        "section": "financial_statements", "field": "operating_cash_flow",
        "label": "영업활동으로인한현금흐름", "display_name": "영업활동으로인한현금흐름",
        "breadcrumb": "기업정보 > 투자지표 > 기업가치지표 > FCF > 영업활동으로인한현금흐름 (억원)",
        "source_page": "/CompanyInfo/Invest", "endpoint": "getInvValueIndex",
        "parser": "grouped_financial_table", "params": {}, "group_code": 4,
        "source_unit": 100_000_000, "unit_label": "profile",
    },
    "capex": {
        "precision": 0,
        "section": "financial_statements",
        "field": "capex",
        "label": "CAPEX",
        "breadcrumb": "기업정보 > 투자지표 > 연결 (fallback 별도) > 기업가치지표 > FCF > CAPEX",
        "source_page": "/CompanyInfo/Invest",
        "endpoint": "getInvValueIndex",
        "parser": "grouped_financial_table",
        "params": {},
        "group_code": 4,
        "date_policy": "Use all dated columns and sort YYYY/MM oldest to newest.",
        "source_unit": 100_000_000,  # FnGuide values are in 억원.
        "unit_label": "profile",
    },
    "interest_expense": {
        "precision": 0,
        "section": "financial_statements",
        "field": "interest_expense",
        "label": "이자비용",
        "breadcrumb": "기업정보 > 재무제표 > 연결 (fallback 별도) > 포괄손익계산서 > 금융원가 > 이자비용",
        "source_page": "/CompanyInfo/Finance",
        "endpoint": "getFinIncome",
        "parser": "financial_statement",
        "params": {"freq_typ": "Y"},
        "parent_label": "금융원가",
        "column_policy": "Keep dated columns, including (최근분기); exclude 전년동기 and percentage columns.",
        "source_unit": 100_000_000,  # FnGuide values are in 억원.
        "unit_label": "profile",
    },
    "ebitdaps": {
        "precision": 0,
        "section": "financial_statements", "field": "ebitdaps",
        "label": "EBITDAPS", "display_name": "EBITDAPS",
        "breadcrumb": "기업정보 > 투자지표 > 기업가치지표 > Per Share > EBITDAPS (원)",
        "source_page": "/CompanyInfo/Invest", "endpoint": "getInvValueIndex",
        "parser": "grouped_financial_table", "params": {}, "group_code": 1,
        "source_unit": 1, "unit_label": "원",
    },
    "ev_ebitda": {
        "section": "financial_statements", "field": "ev_ebitda",
        "label": "EV/EBITDA", "display_name": "EV/EBITDA",
        "precision": -1,
        "breadcrumb": "기업정보 > 투자지표 > 기업가치지표 > Multiples > EV/EBITDA",
        "source_page": "/CompanyInfo/Invest", "endpoint": "getInvValueIndex",
        "parser": "grouped_financial_table", "params": {}, "group_code": 3,
        "source_unit": 1, "unit_label": "배",
    },
    "roic": {
        "section": "financial_statements", "field": "roic",
        "label": "ROIC", "display_name": "ROIC",
        "precision": -1,
        "breadcrumb": "기업정보 > 재무비율 > 수익성비율 > ROIC",
        "source_page": "/CompanyInfo/FinanceRatio", "endpoint": "getRtoAccumulate",
        "parser": "grouped_financial_table", "params": {},
        "source_unit": 1, "unit_label": "%",
    },
    "adjusted_dps_common_cash": {
        "precision": 0,
        "section": "financial_statements", "field": "adjusted_dps_common_cash",
        "label": "수정DPS(보통주,현금)", "display_name": "수정DPS (보통주, 현금)",
        "breadcrumb": "기업정보 > 투자지표 > 기업가치지표 > Dividends > 수정DPS (보통주, 현금) (원)",
        "source_page": "/CompanyInfo/Invest", "endpoint": "getInvValueIndex",
        "parser": "grouped_financial_table", "params": {}, "group_code": 2,
        "source_unit": 1, "unit_label": "원",
    },
    "target_price": {
        "precision": 0,
        "section": "consensus",
        "field": "target_price",
        "label": "목표주가",
        "breadcrumb": "기업정보 > 컨센서스 > 컨센서스 시계열 추이 > 목표주가",
        "source_page": "/CompanyInfo/Consensus",
        "endpoint": "getCnsTrend",
        "period_endpoint": "getCnsTrendYYMM",
        "parser": "consensus",
        "params": {"freq_typ": "Y", "data_typ": "1"},
        "date_policy": "Use the actual as-of date and convert the source relative-date columns.",
        "source_unit": 1,  # FnGuide reports this series in 원.
        "unit_label": "원",
    },
    "invest_grade": {
        "section": "consensus",
        "field": "invest_grade",
        "label": "투자의견(점수)",
        "display_name": "투자의견", "precision": -1,
        "breadcrumb": "기업정보 > 컨센서스 > 컨센서스 시계열 추이 > 투자의견",
        "source_page": "/CompanyInfo/Consensus",
        "endpoint": "getCnsTrend",
        "period_endpoint": "getCnsTrendYYMM",
        "parser": "consensus",
        "params": {"freq_typ": "Y", "data_typ": "1"},
        "date_policy": "Use the actual as-of date and convert the source relative-date columns.",
        "source_unit": 1,  # Score series has no currency scaling.
        "unit_label": "점수",
    },
}
# Display precision is a decimal exponent. Zero shows integers and -1 shows one decimal.
# Derived fields replace their source rows in the popup. Their amounts use shares / unit.
DERIVED_FIELD = {
    "capex_ratio": {
        "after": "capex", "numerator": ["capex"],
        "denominator": "operating_cash_flow", "scale": 100,
        "label": "capex_ratio (%)", "unit_label": "", "precision": -1,
    },
    "interest_ratio": {
        "after": "interest_expense", "numerator": ["interest_expense"],
        "denominator": "operating_cash_flow", "scale": 100,
        "label": "interest_ratio (%)", "unit_label": "", "precision": -1,
    },
    "1time_cost": {
        "after": "interest_expense",
        "numerator": ["capex", "interest_expense"],
        "denominator": "operating_cash_flow", "scale": 100,
        "label": "1time_cost (%)", "unit_label": "", "precision": -1,
        "note": "* 1time_cost (%) = (CAPEX + 이자비용) / 영업활동현금흐름 × 100",
    },
    "ebitda": {
        "source": "ebitdaps", "multiply_by": "outshares", "divide_by": "unit",
        "label": "EBITDA", "unit_label": "profile", "precision": 0,
    },
    "dividend": {
        "source": "adjusted_dps_common_cash", "multiply_by": "outshares", "divide_by": "unit",
        "label": "Dividend", "unit_label": "profile", "precision": 0,
    },
}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
    "Referer": "https://wcomp.fnguide.com/",
}
DATE_RE = re.compile(r"(?P<year>20\d{2})\s*[./-]\s*(?P<month>\d{1,2})(?:\s*[./-]\s*(?P<day>\d{1,2}))?")


def _clean(value) -> str:
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _date_from_label(value: str) -> date | None:
    match = DATE_RE.search(value)
    if not match:
        return None
    year, month = int(match.group("year")), int(match.group("month"))
    if not 1 <= month <= 12:
        return None
    try:
        return date(year, month, int(match.group("day") or 1))
    except ValueError:
        return None


def _offset_date(reference: date, label: str) -> date | None:
    month_match = re.search(r"(\d+)\s*개월\s*전", label)
    year_match = re.search(r"(\d+)\s*년\s*전", label)
    if not month_match and not year_match:
        return None
    months_back = int(month_match.group(1)) if month_match else 12 * int(year_match.group(1))
    month_index = reference.year * 12 + reference.month - 1 - months_back
    year, month = month_index // 12, month_index % 12 + 1
    return date(year, month, min(reference.day, monthrange(year, month)[1]))


def _number(value) -> float | None:
    text = _clean(value).replace(",", "").replace("−", "-")
    if text.lower() in {"", "-", "–", "—", "n/a", "nan", "null"}:
        return None
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        return float(text)
    except ValueError:
        return None


def _dataset(endpoint: str, params: dict) -> dict:
    response = requests.get(f"{FN_API}/{endpoint}", params=params, headers=HEADERS, timeout=25)
    response.raise_for_status()
    payload = response.json()
    dataset = payload.get("dataset")
    if dataset is None:
        raise ValueError(f"FnGuide endpoint {endpoint} returned no dataset.")
    return dataset


def _cached_dataset(cache: dict, endpoint: str, params: dict) -> dict:
    """Reuse identical endpoint payloads while collecting one Profile."""
    key = (endpoint, tuple(sorted(params.items())))
    if isinstance(cache.get(key), Exception):
        raise cache[key]
    if key not in cache:
        try:
            cache[key] = _dataset(endpoint, params)
        except Exception as error:
            cache[key] = error
            raise
    return cache[key]


def _financial_series(dataset: dict, label: str, parent_label: str | None = None) -> pd.Series:
    rows = dataset.get("data") or []
    headers = dataset.get("header") or []
    parent_codes = {
        str(row.get("AC_CODE")): _clean(row.get("NAME"))
        for row in rows
        if row.get("AC_CODE") is not None
    }
    wanted = _clean(label)
    observations = {}
    for row in rows:
        if _clean(row.get("NAME")) != wanted:
            continue
        if parent_label and parent_codes.get(str(row.get("P_AC_CODE"))) != parent_label:
            continue
        for header in headers:
            column = str(header.get("CD") or "")
            date_label = _clean(header.get("YYMM"))
            if "전년동기" in date_label and "최근분기" not in date_label:
                continue
            observed = _date_from_label(date_label.replace("(최근분기)", ""))
            value = _number(row.get(column))
            if observed and value is not None:
                observations[observed.strftime("%Y/%m")] = value
    return pd.Series(observations, name=label, dtype="float64").sort_index().rename_axis("date")


def _grouped_financial_series(dataset: dict, spec: dict) -> pd.Series:
    headers = dataset.get("header") or []
    wanted = _clean(spec["label"])
    group_code = spec.get("group_code")
    row = next((
        item for item in dataset.get("data") or []
        if _clean(item.get("NM")) == wanted
        and (group_code is None or item.get("GRP_CD") == group_code)
    ), None)
    observations = {}
    if row:
        for index, header in enumerate(headers, start=1):
            column = str(header.get("CD") or f"VAL{index}")
            observed = _date_from_label(_clean(header.get("YYMM")))
            value = _number(row.get(column))
            if observed and value is not None:
                observations[observed.strftime("%Y/%m")] = value
    return pd.Series(observations, name=spec["field"], dtype="float64").sort_index().rename_axis("date")


def _consensus_series(dataset: dict, label: str) -> pd.Series:
    headers = dataset.get("header") or []
    reference = _date_from_label(_clean(headers[0].get("NM"))) if headers else None
    if reference is None:
        return pd.Series(dtype="float64", name=label).rename_axis("date")

    header_dates = {"VAL1": reference}
    for header in headers:
        column = str(header.get("ID") or "")
        date_label = _clean(header.get("NM"))
        observed = _date_from_label(date_label) or _offset_date(reference, date_label)
        if column.startswith("VAL") and observed:
            header_dates[column] = observed

    row = next((item for item in dataset.get("data") or [] if _clean(item.get("ACC_NM")) == label), None)
    observations = {}
    if row:
        for column, observed in header_dates.items():
            value = _number(row.get(column))
            if value is not None:
                observations[observed.strftime("%Y/%m/%d")] = value
    return pd.Series(observations, name=label, dtype="float64").sort_index().rename_axis("date")


def _series_points(series: pd.Series, scale: float = 1.0) -> list[dict]:
    return [{"date": str(index), "value": float(value) * scale} for index, value in series.items()]


def _series_for_profile(code: str, endpoint: str, extra: dict, parser, dataset_cache: dict, errors: list):
    """Prefer FnGuide consolidated data and fall back to separate data if empty."""
    for consolidation in CONSOLIDATION_FALLBACK:
        try:
            params = {"cmp_cd": code, "consol_typ": consolidation, **extra}
            dataset = _cached_dataset(dataset_cache, endpoint, params)
            series = parser(dataset)
            if not series.empty:
                return series
        except Exception as error:
            # Keep collecting the other series; a single unavailable FnGuide
            # feed must not discard usable observations from the remaining feeds.
            errors.append(f"{endpoint} ({consolidation}) request failed: {error}")
            continue
    return parser({})


def _consensus_series_for_profile(code: str, spec: dict, dataset_cache: dict, errors: list) -> pd.Series:
    for consolidation in CONSOLIDATION_FALLBACK:
        try:
            params = {"cmp_cd": code, "consol_typ": consolidation, **spec["params"]}
            periods = _cached_dataset(dataset_cache, spec["period_endpoint"], params)
            if not periods:
                continue
            selected = periods[0].get("YYMM", "")
            if not selected:
                continue
            data = _cached_dataset(
                dataset_cache, spec["endpoint"], {**params, "select_gsym": selected}
            )
            series = _consensus_series(data, spec["label"])
            if not series.empty:
                return series
        except Exception as error:
            errors.append(f"{spec['endpoint']} ({consolidation}) request failed: {error}")
            continue
    return pd.Series(dtype="float64", name=spec["label"]).rename_axis("date")


def _collect_requested_series(code: str, spec: dict, dataset_cache: dict, errors: list) -> pd.Series:
    parser = spec["parser"]
    if parser == "financial_statement":
        row_parser = lambda dataset: _financial_series(
            dataset, spec["label"], parent_label=spec.get("parent_label")
        )
        return _series_for_profile(code, spec["endpoint"], spec["params"], row_parser, dataset_cache, errors)
    if parser == "grouped_financial_table":
        return _series_for_profile(
            code, spec["endpoint"], spec["params"],
            lambda dataset: _grouped_financial_series(dataset, spec), dataset_cache, errors
        )
    if parser == "consensus":
        return _consensus_series_for_profile(code, spec, dataset_cache, errors)
    raise ValueError(f"Unknown FnGuide series parser: {parser}")


def collect_profile_analysis(code: str, unit: float, error_sink: list | None = None,
                             profile_meta: dict | None = None) -> dict:
    """Collect the configured observations as date-indexed pandas Series."""
    unit = float(unit or 100_000_000)
    result = {
        "schema_version": SCHEMA_VERSION,
        "financial_statements": {},
        "consensus": {},
        "series_meta": {},
    }
    dataset_cache = {}
    errors = []
    for spec in DATA_REQUESTS.values():
        series = _collect_requested_series(code, spec, dataset_cache, errors)
        scale = spec["source_unit"] / unit if spec["unit_label"] == "profile" else 1
        result[spec["section"]][spec["field"]] = _series_points(series, scale)
        result["series_meta"][spec["field"]] = {
            "label": spec.get("display_name", spec["label"]),
            "unit": unit if spec["unit_label"] == "profile" else spec["unit_label"],
        }
    if error_sink is not None:
        error_sink.extend(errors)
    if errors and not any(not isinstance(dataset, Exception) for dataset in dataset_cache.values()):
        raise RuntimeError("All FnGuide requests failed: " + "; ".join(errors))
    if _has_observations(result):
        result["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    return _prepare_analysis(result, profile_meta or {"unit": unit})


def _has_observations(data: dict) -> bool:
    return any(
        points
        for section in ("financial_statements", "consensus")
        for points in (data.get(section) or {}).values()
    )


def _merge_partial(old: dict, new: dict) -> dict:
    """Apply refreshed non-empty series while preserving unavailable series."""
    merged = {**old, **new}
    merged.pop("unit", None)
    for section in ("financial_statements", "consensus"):
        merged[section] = {**(old.get(section) or {}), **(new.get(section) or {})}
        for key, values in merged[section].items():
            if not values:
                merged[section][key] = (old.get(section) or {}).get(key, [])
    merged.pop("refresh_error", None)
    return merged


def _order_analysis_series(data: dict) -> dict:
    """Order source and derived series together using the request configuration."""
    for section in ("financial_statements", "consensus"):
        series = data.get(section) or {}
        fields = []
        for spec in DATA_REQUESTS.values():
            if spec["section"] != section:
                continue
            field = spec["field"]
            fields.append(field)
            fields.extend(output for output, derived in DERIVED_FIELD.items()
                          if derived.get("after", derived.get("source")) == field)
        data[section] = {
            **{field: series[field] for field in fields if field in series},
            **{field: values for field, values in series.items() if field not in fields},
        }
    return data


def _prepare_analysis(data: dict, meta: dict) -> dict:
    """Build persistent derived series and display metadata from saved source data."""
    data = {
        **data,
        "financial_statements": dict(data.get("financial_statements") or {}),
        "consensus": dict(data.get("consensus") or {}),
        "series_meta": dict(data.get("series_meta") or {}),
    }
    data["financial_statements"].pop("one_time_spend", None)
    data["series_meta"].pop("one_time_spend", None)
    unit = meta.get("unit") or 0
    for spec in DATA_REQUESTS.values():
        field = spec["field"]
        data["series_meta"][field] = {
            "label": spec.get("display_name", spec["label"]),
            "unit": unit if spec["unit_label"] == "profile" else spec["unit_label"],
            "precision": spec.get("precision", 0),
            "display": not any(derived.get("source") == field for derived in DERIVED_FIELD.values()),
        }
    series = data["financial_statements"]
    for output, spec in DERIVED_FIELD.items():
        if "numerator" in spec:
            inputs = [*spec["numerator"], spec["denominator"]]
            values = [{point["date"]: point["value"] for point in series.get(field, [])
                       if point.get("value") is not None} for field in inputs]
            dates = set.intersection(*(set(points) for points in values))
            series[output] = [
                {"date": date, "value": sum(points[date] for points in values[:-1])
                 / values[-1][date] * spec.get("scale", 1)}
                for date in sorted(dates) if values[-1][date] > 0
            ]
        else:
            source = spec["source"]
            if source not in series:
                continue
            try:
                multiplier = float(meta.get(spec["multiply_by"]) or 0)
                divisor = float(meta.get(spec["divide_by"]) or 0)
            except (TypeError, ValueError):
                multiplier = divisor = 0
            series[output] = [
                {**point, "value": point["value"] * multiplier / divisor}
                for point in series[source] if point.get("value") is not None
            ] if multiplier > 0 and divisor > 0 else []
        data["series_meta"][output] = {
            "label": spec["label"],
            "unit": unit if spec["unit_label"] == "profile" else spec["unit_label"],
            "precision": spec.get("precision", 0),
            "display": True,
            **({"note": spec["note"]} if "note" in spec else {}),
        }
    return _order_analysis_series(data)


def latest_cost_assessment(analysis: dict | None) -> dict:
    """Read the saved cost ratios for the latest operating cash-flow period."""
    series = (analysis or {}).get("financial_statements") or {}

    def observations(field):
        return {point["date"]: point["value"] for point in series.get(field, [])
                if point.get("date") and isinstance(point.get("value"), (int, float))
                and isfinite(point["value"])}

    cash_flow = observations("operating_cash_flow")
    period = max(cash_flow, default=None)
    if period is None or cash_flow[period] <= 0:
        return {"capex_ratio(%)": None, "interest_ratio(%)": None, "1time_cost(%)": None}
    assessment = {
        "capex_ratio(%)": observations("capex_ratio").get(period),
        "interest_ratio(%)": observations("interest_ratio").get(period),
        "1time_cost(%)": observations("1time_cost").get(period),
    }
    return _round_cost_assessment(assessment)


def _round_cost_assessment(assessment: dict) -> dict:
    assessment = dict(assessment)
    if "1time_cost (%)" in assessment:
        assessment.setdefault("1time_cost(%)", assessment.pop("1time_cost (%)"))
    return {key: round(value, -COST_ASSESS_PRECISION) if value is not None else None
            for key, value in assessment.items()}


def set_cost_assessment(financials: dict | None, assessment: dict) -> bool:
    """Update the supplementary assessment without changing soundness criteria."""
    if financials is None:
        return False
    assessment = _round_cost_assessment(assessment)
    assess_data = financials.setdefault("assess_data", {})
    if assess_data.get("1time_cost") == assessment:
        return False
    ordered = {}
    for key, value in assess_data.items():
        if key == "1time_cost":
            continue
        ordered[key] = value
        if key == "soundness":
            ordered["1time_cost"] = dict(assessment)
    ordered.setdefault("1time_cost", dict(assessment))
    financials["assess_data"] = ordered
    return True


def update_profile_analysis(profile, force: bool = False) -> tuple[bool, str | None]:
    """Refresh an in-memory Profile when needed. The caller saves the model."""
    cached = profile.data.get("fn_analysis") or {}
    meta = (profile.financials or {}).get("meta") or {}
    changed = False
    if cached:
        prepared = _prepare_analysis({k: v for k, v in cached.items() if k != "unit"}, meta)
        assessment_changed = set_cost_assessment(profile.financials, latest_cost_assessment(prepared))
        if prepared != cached or assessment_changed:
            cached = prepared
            profile.data["fn_analysis"] = cached
            changed = True

    # An empty response can be valid. Keep its check time separate from the
    # timestamp of the last successful data update.
    checked_empty = cached.get("empty_checked_schema_version") == SCHEMA_VERSION
    timestamp = cached.get("empty_checked_at") if checked_empty else cached.get("updated")
    stale = (not timestamp or (
        not checked_empty and (
            not _has_observations(cached) or cached.get("schema_version") != SCHEMA_VERSION
        )
    ))
    if timestamp:
        try:
            stale = stale or datetime.now() - datetime.fromisoformat(timestamp) >= timedelta(days=FN_UPDATE_INTERVAL_DAYS)
        except (ValueError, TypeError):
            stale = True
    if force or stale:
        collection_errors = []
        try:
            fresh = collect_profile_analysis(str(profile.code), float(meta.get("unit") or 100_000_000),
                                             error_sink=collection_errors, profile_meta=meta)
        except Exception as error:
            return changed, str(error)
        if _has_observations(fresh):
            cached = _prepare_analysis(_merge_partial(cached, fresh), meta)
            cached.pop("empty_checked_at", None)
            cached.pop("empty_checked_schema_version", None)
            cached["updated"] = fresh["updated"]
            profile.data["fn_analysis"] = cached
            set_cost_assessment(profile.financials, latest_cost_assessment(cached))
            changed = True
        else:
            if collection_errors:
                return changed, "FnGuide returned no usable observations: " + "; ".join(collection_errors)
            cached = {
                **cached,
                "empty_checked_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "empty_checked_schema_version": SCHEMA_VERSION,
            }
            profile.data["fn_analysis"] = cached
            changed = True
    return changed, None


def get_profile_analysis(code: str, force: bool = False) -> dict:
    """Read the Profile cache, refreshing it when missing, stale, or requested."""
    from build.models.profile import Profile

    if not re.fullmatch(r"[A-Za-z0-9]{6}", str(code)):
        raise ValueError("A six-character Profile code is required.")
    path = Profile._get_json_path_from_prefix(code)
    if path is None:
        raise ValueError(f"Profile {code} was not found.")
    profile = Profile._load_from_path(path)
    if profile is None or str(profile.code) != str(code):
        raise ValueError(f"Profile {code} could not be loaded.")

    changed, error = update_profile_analysis(profile, force=force)
    if error and not profile.data.get("fn_analysis"):
        raise RuntimeError(error)
    from build.analysis.consensus import sync_consensus

    changed = sync_consensus(profile) or changed
    if changed:
        profile.save_to_file()
    cached = profile.data.get("fn_analysis") or {}
    result = {**cached, "derived_consensus": profile.data.get("consensus") or {},
              "derived_consensus_unit": profile.data.get("unit") or
              ((profile.financials or {}).get("meta") or {}).get("unit", 100_000_000)}
    if error:
        result["refresh_error"] = error
    return result
