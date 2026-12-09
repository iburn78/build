"""Build interactive margin-versus-PER plots for models"""
import json
import math
import sys
from pathlib import Path
from urllib.parse import quote
from build.analysis.categorization import Categorization
from build.models.settings import (
    BASE_DATA_DIR,
    PROFILES_DIR,
    COMPONENTS_DIR,
    VALUECHAINS_DIR,
)

# XY axes settings
Y_AXIS_OPTIONS = {
    "PER_ltm": {
        "label": "PER (LTM)", "select_label": "PER (LTM)",
        "data_path": ("PER", "PER_ltm"), "range": [0, 40],
    },
    "PER_fwd": {
        "label": "PER (FWD)", "select_label": "PER (FWD)",
        "data_path": ("PER", "PER_fwd"), "range": [0, 40],
    },
}
X_AXIS_OPTIONS = {
    "opmargin_ltm": {
        "label": "Operating margin (LTM)",
        "select_label": "Op margin (LTM)",
        "data_path": ("opmargin(%)", "ltm"),
        "range": [0, 75],
        "tickformat": ".0f",
        "ticksuffix": "%",
    },
    "opincome_growth": {
        "label": "Operating income growth (%, per/wrt last qtr)",
        "select_label": "Op income growth",
        "data_path": ("opincome", "growth(%)"),
        "range": [0, 40],
        "tickformat": ".0f",
        "ticksuffix": "%",
    },
}

# defaults
DEFAULT_CATEGORIZATION = "High_opic_growth"
DEFAULT_Y_AXIS = "PER_ltm"
DEFAULT_X_AXIS = "opmargin_ltm"

CATEGORY_COLORS = {
    "A": "#003B73",  # dark blue
    "B": "#1976D2",  # blue
    "C": "#64B5F6",  # light blue
    "D": "#8A8F98",  # gray
}
_EXTRA_CATEGORY_COLORS = (
    "#2E7D32", "#8E24AA", "#EF6C00", "#00838F", "#C62828", "#5D4037",
    "#3949AB", "#7CB342", "#D81B60", "#039BE5", "#6D4C41", "#546E7A",
)
CATEGORY_COLORS.update({
    grade: _EXTRA_CATEGORY_COLORS[(index - 4) % len(_EXTRA_CATEGORY_COLORS)]
    for index, grade in enumerate(Categorization.LETTERS)
    if grade not in CATEGORY_COLORS
})
PLOT_STYLE = {
    "marker_size": 4,
    "label_position": "top right",
    "label_font_size": 12,
    "legend_tracegroupgap": 0,
}

def build_profile_plot_data() -> dict:
    """Return profile and segment points for the Node navbar plot."""
    if not PROFILES_DIR.is_dir():
        raise FileNotFoundError(f"Profiles directory not found: {PROFILES_DIR}")

    rows = []
    for json_path in sorted(PROFILES_DIR.glob("*.json")):
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue

        is_profile = bool(data.get("name") and data.get("code"))
        is_segment = bool(data.get("profile_name") and data.get("profile_code") and data.get("id"))
        if not (is_profile or is_segment):
            continue

        page_path = json_path.with_suffix(".html")
        if not page_path.is_file():
            continue

        point = make_mp_point(
            label=(f"{data['profile_name']}({data['id']})" if is_segment else data["name"]),
            code=data["profile_code"] if is_segment else data["code"],
            financials=data.get("financials"),
            page_path=page_path,
        )
        if point:
            rows.append(point)

    return {
        "x_axis_options": X_AXIS_OPTIONS,
        "y_axis_options": Y_AXIS_OPTIONS,
        "selected_x_axis": DEFAULT_X_AXIS,
        "selected_y_axis": DEFAULT_Y_AXIS,
        "category_colors": CATEGORY_COLORS,
        "categorizations": Categorization.available(),
        "default_categorization": DEFAULT_CATEGORIZATION,
        "plot_style": PLOT_STYLE,
        "points": rows,
        "title": "Profiles",
    }


def build_collection_plot_data(model_type: str) -> dict:
    """Return list-level operating-margin/PER points for components or chains."""
    directories = {
        "Component": COMPONENTS_DIR,
        "ValueChain": VALUECHAINS_DIR,
    }
    if model_type not in directories:
        raise ValueError("Collection plots are available for Component and ValueChain.")

    rows = []
    for json_path in sorted(directories[model_type].glob("*.json")):
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not data.get("key"):
            continue
        page_path = json_path.with_suffix(".html")
        if not page_path.is_file():
            continue
        point = make_mp_point(
            label=data["key"],
            code=data["key"],
            financials=data.get("financials"),
            page_path=page_path,
        )
        if point:
            rows.append(point)

    label = "Components" if model_type == "Component" else "Value Chains"
    return {
        "x_axis_options": X_AXIS_OPTIONS,
        "y_axis_options": Y_AXIS_OPTIONS,
        "selected_x_axis": DEFAULT_X_AXIS,
        "selected_y_axis": DEFAULT_Y_AXIS,
        "category_colors": CATEGORY_COLORS,
        "categorizations": Categorization.available(),
        "default_categorization": DEFAULT_CATEGORIZATION,
        "plot_style": PLOT_STYLE,
        "points": rows,
        "title": label,
    }


def make_mp_point(label: str, code: str, financials: dict | None, page_path: Path) -> dict | None:
    """Convert a model's saved financial assessment into a chart point."""
    financials = financials or {}
    assess_data = financials.get("assess_data") or {}
    values = {}
    for axis, options in {**X_AXIS_OPTIONS, **Y_AXIS_OPTIONS}.items():
        section, key = options["data_path"]
        value = (assess_data.get(section) or {}).get(key)
        try:
            value = float(value)
            if not math.isfinite(value):
                value = None
        except (TypeError, ValueError):
            value = None
        values[axis] = value
    saved_categorizations = financials.get("category")
    categorizations = saved_categorizations if isinstance(saved_categorizations, dict) else {}

    if not any(value is not None for value in values.values()):
        return None
    relative_page = page_path.with_suffix(".html").relative_to(BASE_DATA_DIR).as_posix()
    return {
        "label": label,
        "categorizations": categorizations,
        **values,
        "code": code,
        "page_url": "/" + quote(relative_page, safe="/"),
    }


def _load_records(directory: Path) -> dict[str, tuple[dict, Path]]:
    records = {}
    for json_path in directory.glob("*.json"):
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("key"):
            records[data["key"]] = (data, json_path)
    return records


def _append_model_point(points: list[dict], data: dict, json_path: Path,
                        model_type: str, seen: set[tuple[str, str]]) -> None:
    key = str(data.get("key", ""))
    identity = (model_type, key)
    if not key or identity in seen:
        return
    seen.add(identity)

    if model_type == "Profile":
        label = data.get("name", key)
        code = data.get("code", key)
    elif model_type == "Segment":
        label = f"{data.get('profile_name', key)}({data.get('id', '')})"
        code = data.get("profile_code", key)
    else:
        label = key
        code = key

    point = make_mp_point(label, code, data.get("financials"), json_path.with_suffix(".html"))
    if point:
        point["bold_label"] = model_type in {"Component", "ValueChain"}
        points.append(point)


def build_model_plot_data(model_type: str, model_key: str) -> dict:
    """Collect one component or value chain and the companies it contains."""
    if model_type not in {"Component", "ValueChain"}:
        raise ValueError("MP plots are available for Component and ValueChain pages")

    profiles = _load_records(PROFILES_DIR)
    components = _load_records(COMPONENTS_DIR)
    points = []
    seen = set()

    def append_component(
        component_data: dict, component_path: Path, *, include_profiles: bool = True
    ) -> None:
        _append_model_point(points, component_data, component_path, "Component", seen)
        if not include_profiles:
            return
        for listed in component_data.get("listed_companies", []):
            record = profiles.get(listed.get("key"))
            if not record:
                continue
            data, json_path = record
            point_type = "Segment" if data.get("profile_name") else "Profile"
            _append_model_point(points, data, json_path, point_type, seen)

    if model_type == "Component":
        target = components.get(model_key)
        if not target:
            raise ValueError(f"Component not found: {model_key}")
        component_data, component_path = target
        append_component(component_data, component_path)
    else:
        valuechains = _load_records(VALUECHAINS_DIR)
        target = valuechains.get(model_key)
        if not target:
            raise ValueError(f"Value chain not found: {model_key}")
        chain_data, chain_path = target
        _append_model_point(points, chain_data, chain_path, "ValueChain", seen)
        visited_valuechains = set()

        def append_valuechain_members(valuechain_data: dict) -> None:
            valuechain_key = valuechain_data.get("key")
            if valuechain_key in visited_valuechains:
                return
            visited_valuechains.add(valuechain_key)
            for component_key in valuechain_data.get("component_keys", []):
                component_record = components.get(component_key)
                if component_record is None:
                    continue
                component_data, component_path = component_record
                append_component(component_data, component_path, include_profiles=False)
            for child_key in valuechain_data.get("valuechain_keys", []):
                child_record = valuechains.get(child_key)
                if child_record is None:
                    continue
                child_data, child_path = child_record
                _append_model_point(points, child_data, child_path, "ValueChain", seen)
                append_valuechain_members(child_data)

        append_valuechain_members(chain_data)

    return {
        "x_axis_options": X_AXIS_OPTIONS,
        "y_axis_options": Y_AXIS_OPTIONS,
        "selected_x_axis": DEFAULT_X_AXIS,
        "selected_y_axis": DEFAULT_Y_AXIS,
        "category_colors": CATEGORY_COLORS,
        "categorizations": Categorization.available(),
        "default_categorization": DEFAULT_CATEGORIZATION,
        "points": points,
        "title": model_key,
    }


def draw_mp_plot(
    points: list[dict], title: str, categorization: str,
    x_axis: str = DEFAULT_X_AXIS, y_axis: str = DEFAULT_Y_AXIS,
):
    """Return a Plotly scatter figure. Legend clicks toggle each category."""
    import plotly.graph_objects as go

    if x_axis not in X_AXIS_OPTIONS or y_axis not in Y_AXIS_OPTIONS:
        raise ValueError("Unknown MP plot axis selection.")
    x_label = X_AXIS_OPTIONS[x_axis]["label"]
    y_label = Y_AXIS_OPTIONS[y_axis]["label"]
    x_hover_suffix = X_AXIS_OPTIONS[x_axis].get("ticksuffix", "")
    traces = []
    for category, color in CATEGORY_COLORS.items():
        category_points = [
            point for point in points
            if (point.get("categorizations") or {}).get(categorization) == category
            and point.get(x_axis) is not None and point.get(y_axis) is not None
        ]
        if category_points:
            traces.append(go.Scatter(
                x=[point[x_axis] for point in category_points],
                y=[point[y_axis] for point in category_points],
                text=[point["label"] for point in category_points],
                customdata=[[point["page_url"], point["code"]] for point in category_points],
                mode="markers",
                name=category,
                legendgroup=category,
                marker={"color": color, "size": PLOT_STYLE["marker_size"], "opacity": 0.85},
                hovertemplate=(
                    "%{text}<br>Code: %{customdata[1]}<br>"
                    f"{x_label}: %{{x:.2f}}{x_hover_suffix}<br>"
                    f"{y_label}: %{{y:.2f}}"
                    f"<extra>{category}</extra>"
                ),
            ))

            for bold in (False, True):
                label_points = [
                    point for point in category_points
                    if bool(point.get("bold_label")) == bold
                ]
                if not label_points:
                    continue
                traces.append(go.Scatter(
                    x=[point[x_axis] for point in label_points],
                    y=[point[y_axis] for point in label_points],
                    text=[point["label"] for point in label_points],
                    customdata=[[point["page_url"], point["code"]] for point in label_points],
                    mode="text",
                    textposition=[PLOT_STYLE["label_position"]] * len(label_points),
                    textfont={"color": color, "size": PLOT_STYLE["label_font_size"], "weight": 700 if bold else 400},
                    name=f"{category} labels",
                    legendgroup=category,
                    showlegend=False,
                    hoverinfo="none",
                    meta={"mp_label_trace": True},
                ))

    figure = go.Figure(data=traces)
    if not traces:
        figure.add_annotation(
            text="No usable plot data is available for this component or value chain.",
            x=0.5,
            y=0.5,
            xref="paper",
            yref="paper",
            showarrow=False,
            font={"size": 16, "color": "#64748b"},
        )
    figure.update_layout(
        title=f"{y_label} vs {x_label} — {title} — {categorization}",
        template="plotly_white",
        autosize=True,
        margin={"t": 55, "r": 25, "b": 90, "l": 95},
        xaxis={
            "title": {"text": f"X: {x_label}", "standoff": 14},
            "tickformat": X_AXIS_OPTIONS[x_axis].get("tickformat", ".2f"),
            "ticksuffix": X_AXIS_OPTIONS[x_axis].get("ticksuffix", ""),
            "range": X_AXIS_OPTIONS[x_axis]["range"],
            "automargin": True,
        },
        yaxis={
            "title": {"text": f"Y: {y_label}", "standoff": 14},
            "range": Y_AXIS_OPTIONS[y_axis]["range"],
            "automargin": True,
        },
        legend={"title": {"text": "Category"}, "itemclick": "toggle",
                "groupclick": "togglegroup", "itemdoubleclick": False,
                "tracegroupgap": PLOT_STYLE["legend_tracegroupgap"]},
        clickmode="event",
    )
    return figure


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        print(json.dumps(build_profile_plot_data(), ensure_ascii=False))
    elif len(sys.argv) == 3 and sys.argv[1] == "--collection-json":
        print(json.dumps(build_collection_plot_data(sys.argv[2]), ensure_ascii=False))
    elif len(sys.argv) == 4 and sys.argv[1] == "--figure":
        plot_data = build_model_plot_data(sys.argv[2], sys.argv[3])
        print(draw_mp_plot(
            plot_data["points"], plot_data["title"],
            plot_data["default_categorization"]
            if plot_data["default_categorization"] in plot_data["categorizations"]
            else plot_data["categorizations"][0],
        ).to_json())
    else:
        raise SystemExit("Usage: mp_plot.py --json | --collection-json Component|ValueChain | --figure Component|ValueChain KEY")
