"""Plot saved key indicators and market series from model JSON data."""
import json
import re
from functools import lru_cache
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.colors import qualitative
from plotly.subplots import make_subplots

from build.models.settings import BASE_PERIOD, MEASURE_PERIOD, PROFILES_DIR, COMPONENTS_DIR, VALUECHAINS_DIR
from build.analysis.plot_ticks import independent_ticks
from build.tools.analysis_tools import DEFAULT_KRW_UNIT, KRW_UNIT_KR

MODEL_DIRS = {
    "Profile": PROFILES_DIR,
    "Segment": PROFILES_DIR,
    "Component": COMPONENTS_DIR,
    "ValueChain": VALUECHAINS_DIR,
}


@lru_cache(maxsize=8)
def _model_index(model_type: str, directory_mtime_ns: int) -> dict[str, dict]:
    """Read each model directory once per plot request/update of that directory."""
    directory = MODEL_DIRS[model_type]
    index = {}
    for path in directory.glob("*.json"):
        try:
            model = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        is_segment = bool(model.get("segment_name"))
        if model_type == "Segment" and not is_segment:
            continue
        if model_type == "Profile" and is_segment:
            continue
        key = str(model.get("key", ""))
        if key:
            index[key] = model
        if model_type == "Profile" and model.get("code"):
            index[str(model["code"])] = model
    return index


def _read_model(model_type: str, key: str) -> dict:
    directory = MODEL_DIRS[model_type]
    index = _model_index(model_type, directory.stat().st_mtime_ns)
    if key in index:
        return index[key]
    raise ValueError(f"{model_type} not found: {key}")


def _series(data: dict, name: str) -> pd.Series:
    values = (data.get(name) or {})
    series = pd.Series(values, dtype="float64", name=name).rename_axis("Date").sort_index()
    series.index = pd.to_datetime(series.index, errors="coerce")
    return series.loc[~series.index.isna()]


def _fh_summary(data: dict) -> tuple[str, str, str]:
    """Return latest FH and saved-series correlations for the title."""
    fh = _series(data, "fh").dropna()
    marcap = _series(data, "marcap").dropna()
    latest = f"{fh.iloc[-1]:.1f}%" if not fh.empty else "n/a"
    aligned = pd.concat([marcap.rename("marcap"), fh.rename("fh")], axis=1).dropna()

    def correlation(period: int) -> str:
        sample = aligned.tail(period)
        if len(sample) < 2 or sample["marcap"].std() == 0 or sample["fh"].std() == 0:
            return "n/a"
        value = sample["marcap"].corr(sample["fh"])
        return f"{value:.2f}" if pd.notna(value) else "n/a"

    return latest, correlation(BASE_PERIOD), correlation(MEASURE_PERIOD)



def _read_members(model_type: str, model: dict) -> list[tuple[str, dict]]:
    if model_type == "Component":
        result = []
        for item in model.get("listed_companies", []):
            key = str(item.get("key", ""))
            member_type = "Segment" if re.search(r"\([A-Za-z]\)$", key) else "Profile"
            try:
                result.append((key, _read_model(member_type, key)))
            except ValueError:
                continue
        return result
    result = []
    for key in model.get("component_keys", []):
        try:
            result.append((key, _read_model("Component", key)))
        except ValueError:
            continue
    for key in model.get("valuechain_keys", []):
        try:
            result.append((key, _read_model("ValueChain", key)))
        except ValueError:
            continue
    return result


def _add_summary_rows(figure, row_start: int, data: dict) -> None:
    fh = _series(data, "fh").dropna()
    lending = _series(data, "lending").dropna()
    marcap = _series(data, "marcap").dropna()
    current_marcap = marcap
    historical = _series(data, "consensus_marcap").dropna()
    if not historical.empty:
        marcap = pd.concat([historical, marcap]).sort_index()
        marcap = marcap[~marcap.index.duplicated(keep="last")]
    amount = _series(data, "amount").dropna()
    if not fh.empty:
        figure.add_trace(go.Scatter(x=fh.index, y=fh.values, mode="lines+markers", name="Foreign holding"), row=row_start, col=1)
    if not lending.empty:
        figure.add_trace(go.Scatter(x=lending.index, y=lending.values, mode="lines+markers", name="Stock lending"), row=row_start, col=1, secondary_y=True)
    figure.update_yaxes(title_text="Foreign holdings (%)", row=row_start, col=1, **independent_ticks(fh, "%"))
    figure.update_yaxes(title_text="Stock lending (% of shares outstanding)", showgrid=False, row=row_start, col=1, secondary_y=True, **independent_ticks(lending, "%"))
    if not current_marcap.empty:
        figure.add_trace(go.Scatter(x=current_marcap.index, y=current_marcap.values, mode="lines", name="Marcap"), row=row_start + 1, col=1, secondary_y=False)
    if not historical.empty:
        figure.add_trace(go.Scatter(x=historical.index, y=historical.values, mode="markers",
                                    marker={"size": 4}, name="Historical marcap", showlegend=False),
                         row=row_start + 1, col=1, secondary_y=False)
    if not amount.empty:
        figure.add_trace(go.Bar(x=amount.index, y=amount.values, name="Amount", marker={"color": "rgba(128,128,128,0.35)"}), row=row_start + 1, col=1, secondary_y=True)
    unit = float(data.get("unit") or DEFAULT_KRW_UNIT)
    unit_label = KRW_UNIT_KR.get(unit, f"{unit:g}")
    consensus = data.get("consensus") or {}
    capacities = _series(consensus, "increase_capacity").dropna()
    targets = _series(consensus, "target_marcap").dropna()
    marker_dates, marker_values, marker_labels = [], [], []
    for day, capacity in capacities.items():
        actual = marcap.asof(day) if not marcap.empty else None
        if actual is None or pd.isna(actual) or actual <= 0:
            continue
        marker_dates.append(day)
        marker_values.append(targets.get(day, actual * (1 + capacity / 100)))
        marker_labels.append(f"{capacity:+.1f}%")
    if marker_dates:
        figure.add_trace(go.Scatter(
            x=marker_dates, y=marker_values, mode="markers+text", name="Increase capacity",
            marker={"symbol": "triangle-up", "size": 10, "color": "#d97706"},
            text=marker_labels, textposition="top center", cliponaxis=False,
            hovertemplate="%{x|%Y-%m-%d}<br>Increase capacity %{text}<extra></extra>",
        ), row=row_start + 1, col=1, secondary_y=False)
    grades = _series(consensus, "invest_grade").dropna()
    if not grades.empty:
        grade_dates, grade_values = list(grades.index), list(grades.values)
        grade_labels = [f"{value:.2f}".rstrip("0").rstrip(".") for value in grade_values]
        if not marcap.empty and marcap.index[-1] > grade_dates[-1]:
            grade_dates.append(marcap.index[-1])
            grade_values.append(grade_values[-1])
            grade_labels.append("")
        # Use a separate hidden axis, leaving the amount scale independent.
        figure.add_trace(go.Scatter(
            x=grade_dates, y=grade_values, xaxis="x2", yaxis="y9",
            mode="lines+markers+text", line={"shape": "hv", "color": "#7c3aed", "width": 2},
            marker={"size": 4}, text=grade_labels, textposition="bottom center", cliponaxis=False, name="Investment grade",
            hovertemplate="%{x|%Y-%m-%d}<br>Invest grade %{y:.2f}<extra></extra>",
        ))
        figure.update_layout(yaxis9={"overlaying": "y3", "anchor": "x2", "range": [0, 5], "visible": False})
    figure.update_yaxes(title_text=f"Marcap ({unit_label} KRW)", row=row_start + 1, col=1, secondary_y=False, **independent_ticks([*marcap, *marker_values]))
    figure.update_yaxes(title_text=f"Amount ({unit_label} KRW)", showgrid=False, row=row_start + 1, col=1, secondary_y=True, **independent_ticks([0, *amount]))


def _add_member_rows(figure, members: list[tuple[str, dict]], row: int, indicator: str, period: int) -> None:
    colors = qualitative.Plotly
    values = []
    for index, (label, model) in enumerate(members):
        series = _series(model.get("data") or {}, indicator).dropna().tail(period)
        if series.empty or series.iloc[0] == 0:
            continue
        normalized = series / series.iloc[0] * 100
        values.extend(normalized.tolist())
        color = colors[index % len(colors)]
        figure.add_trace(go.Scatter(
            x=series.index, y=normalized.values, mode="lines+markers", name=label,
            showlegend=(row == 3 or row == 4), line={"color": color}, marker={"size": 3, "color": color},
        ), row=row, col=1)
    figure.update_yaxes(row=row, col=1, **independent_ticks(values))


def make_ki_figure(model_type: str, model_key: str):
    if model_type not in MODEL_DIRS:
        raise ValueError(f"Unsupported model type: {model_type}")
    model = _read_model(model_type, model_key)
    data = model.get("data") or {}
    if not data.get("fh") and not data.get("lending"):
        raise ValueError(f"No saved key-indicator data for {model_type} {model_key}.")

    is_group = model_type in {"Component", "ValueChain"}
    row_count = 6 if is_group else 2
    titles = [f"Foreign Holdings and Stock Lending — {model_key}", "Marcap, Amount, Consensus (increase_capacity, invest_grade)"]
    if is_group:
        titles += [f"Foreign Holding (members, normalized 100) — base period ({BASE_PERIOD} days)",
                   f"Lendings (members, normalized 100) — base period ({BASE_PERIOD} days)",
                   f"Foreign Holding (members, normalized 100) — measure period ({MEASURE_PERIOD} days)",
                   f"Lendings (members, normalized 100) — measure period ({MEASURE_PERIOD} days)"]
    figure = make_subplots(
        rows=row_count, cols=1, subplot_titles=titles,
        specs=[[{"secondary_y": True}], [{"secondary_y": True}]] + ([[{}], [{}], [{}], [{}]] if is_group else []),
        row_heights=([0.20, 0.19, 0.15, 0.15, 0.15, 0.15] if is_group else [0.20, 0.19]),
        vertical_spacing=0.035 if is_group else 0.097,
    )
    _add_summary_rows(figure, 1, data)
    fh = _series(data, "fh").dropna()
    lending = _series(data, "lending").dropna()
    timeline = fh.index.union(lending.index).sort_values()
    if len(timeline) > MEASURE_PERIOD:
        measure_date = timeline[-MEASURE_PERIOD]
        for row in (1, 2):
            figure.add_vline(x=measure_date, line_color="red", line_dash="dot", line_width=1, row=row, col=1,
                             annotation_text="(m)", annotation_position="top", annotation_font_color="red")
    if is_group:
        members = _read_members(model_type, model)
        _add_member_rows(figure, members, 3, "fh", BASE_PERIOD)
        _add_member_rows(figure, members, 4, "lending", BASE_PERIOD)
        _add_member_rows(figure, members, 5, "fh", MEASURE_PERIOD)
        _add_member_rows(figure, members, 6, "lending", MEASURE_PERIOD)
    figure.update_xaxes(title_text="Date", row=row_count, col=1)
    base_dates = timeline[-BASE_PERIOD:]
    if base_dates.empty:
        raise ValueError(f"No dated foreign-holding data for {model_type} {model_key}.")
    base_range = [base_dates[0], base_dates[-1]]
    for row in range(1, 5 if is_group else 3):
        figure.update_xaxes(type="date", range=base_range, matches="x", row=row, col=1)
    if is_group:
        measure_dates = timeline[-MEASURE_PERIOD:]
        measure_range = [measure_dates[0], measure_dates[-1]]
        for row in (5, 6):
            figure.update_xaxes(type="date", range=measure_range, row=row, col=1)
    latest_fh, corr_base, corr_measure = _fh_summary(data)
    latest_lending_series = lending.dropna()
    latest_lending = f"{latest_lending_series.iloc[-1]:.1f}%" if not latest_lending_series.empty else "n/a"
    code = (model.get("code") or model.get("profile_code")
            or ((model.get("financials") or {}).get("meta") or {}).get("code") or model_key)
    figure.update_layout(
        title=(f"Key Indicators - {code}, FH : <b>{latest_fh}</b>, "
               f"Corr base: <b>{corr_base}</b>, measure: <b>{corr_measure}</b>, "
               f"Lending: <b>{latest_lending}</b>"),
        autosize=True, height=(2700 if is_group else 1075), template="plotly_white",
        hovermode="x unified", showlegend=True,
        legend={"title": {"text": "Members"}, "x": 1.02, "y": 0.98, "xanchor": "left", "yanchor": "top"},
        margin={"l": 85, "r": 220, "t": 115, "b": 45},
    )
    return figure
