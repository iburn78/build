import hashlib
import json
import math
import re
import unicodedata
from html import escape
from datetime import datetime
from build.tools.tools import get_FN_GUIDE_url, get_NAVER_url
from build.models.settings import BASE_DATA_DIR, COST_ASSESS_PRECISION, MAX_SEGMENTS
from build.models.settings import TEMPLATE_HTML, COLLAPSED_PATHS, NO_CHART_KEYS, QP_PLOTS_DIR
from pydantic import BaseModel
from pathlib import Path
from markdown_it import MarkdownIt


def financials_html_marker(financials_dicts: list) -> str:
    encoded = json.dumps(financials_dicts, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return f"<!-- financials:{hashlib.sha256(encoded).hexdigest()} -->"


def analysis_html_marker(data: dict) -> str:
    encoded = json.dumps(data or {}, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return f"<!-- profile-analysis:{hashlib.sha256(encoded).hexdigest()} -->"


def analysis_payload(kind: str, data: dict) -> dict:
    data = data or {}
    payload = dict(data.get("fn_analysis") or {}) if kind == "Profile" else {}
    payload["derived_consensus"] = data.get("consensus") or {}
    if payload["derived_consensus"].get("target_marcap"):
        payload["derived_consensus_unit"] = data.get("unit")
    return payload


def _render_analysis_data(data: dict) -> str:
    # Prevent JSON values from closing the script element.
    def json_values(value):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if isinstance(value, dict):
            return {key: json_values(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [json_values(item) for item in value]
        return value

    payload = json.dumps(json_values(data or {}), ensure_ascii=False, default=str, allow_nan=False)
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/json" id="profile-analysis-data">{payload}</script>'

# can use full path or key_only
DISPLAY_KEY_DICT = {
    "shape.financials": "financials (in unit)",
    "shape.last_qtr": "last_qtr (in unit)",
    "-m_rank": "(rank)",
    "-r_rank": "(rank)",
    "-o_rank": "(rank)",
    "assess_data.opincome.slope": "slope (qtr, in unit)",
    "assess_data.opincome.growth(%)": "growth (%, per/wrt last qtr)", # per quarter, with respect to the last quarter
    "indp_long": "indp_long (in group)",
    "indp_short": "indp_short (in group)",
    "alpha(%)": "alpha (%, daily)",
    "assess_result.volatility_level": 'volatility (measure)',
    "assess_result.amount_level": 'amount (measure)',
    "assess_result.alpha_level": 'alpha (measure)',
}

year = str(datetime.today().year)

def _fmt_value(key, value, precision=None):
    if value is None:
        return "-"

    if isinstance(value, str) and value.strip().lower() in {
        "nan", "inf", "-inf", "infinity", "-infinity"
    }:
        return "-"

    if not isinstance(value, (bool, str)):
        try:
            if not math.isfinite(float(value)):
                return "-"
        except (TypeError, ValueError, OverflowError):
            pass

    if isinstance(value, bool):
        return (
            '<span class="true_bool">✓</span>'
            if value
            else '<span class="false_bool">✗</span>'
        )

    if precision is not None and isinstance(value, (int, float)):
        return f"{value:,.{max(0, -precision)}f}"

    if isinstance(value, float):
        return f"{value:,.6g}"

    if isinstance(value, int):
        return f"{value:,}"

    return str(value)

def _dict_signature(data):
    if not isinstance(data, dict):
        return ()

    return tuple(
        (
            key,
            _dict_signature(value) if isinstance(value, dict) else None
        )
        for key, value in sorted(data.items(), key=lambda item: str(item[0]))
    )

def _same_signature(*dicts):
    """Return True if all dictionaries have the same nested structure."""
    if len(dicts) < 2:
        return True

    signature = _dict_signature(dicts[0])
    return all(_dict_signature(d) == signature for d in dicts[1:])

def _align_dicts(*dicts):
    keys = list(dict.fromkeys(key for data in dicts for key in data))

    result = [dict(d) for d in dicts]

    for key in keys:
        values = [d.get(key) for d in dicts]
        # If at least one value is a dict, recursively align them.
        dict_values = [v for v in values if isinstance(v, dict)]

        if dict_values:
            aligned = _align_dicts(*[
                v if isinstance(v, dict) else {}
                for v in values
            ])

            for d, value in zip(result, aligned):
                d[key] = value
        else:
            for d, value in zip(result, values):
                if key not in d:
                    d[key] = None

    return result

def _section_row(key, level=0, colspan=1, collapsed=False, label_html=None):
    return f"""    
                        <tr class="section-row level-{level}{" collapsed" if collapsed else ""}">
                            <td class="label" colspan="{colspan}">{label_html if label_html is not None else escape(str(key))}</td>
                        </tr>"""

def _classification_button(label, level):
    match = re.search(r"\((\d+)\)\s*$", str(label))
    if not match or level not in {"sector", "group", "industry", "subindustry"}:
        return escape(str(label))
    return (
        f'<a class="classification-popup-button" '
        f'href="/?classificationLevel={level}&amp;classificationCode={match.group(1)}#classification-map" '
        f'target="_blank" rel="noopener" onclick="return openClassificationMap(this)">'
        f'{escape(str(label))}</a>'
    )

def _value_row(key, values=None, level=0, chart=True, classification_level=None,
               group_divider=False, group_end=False, precision=None):
    values = values or []

    nums = []
    for v in values:
        if isinstance(v, bool):
            nums.append(None)
        else:
            try:
                numeric_value = float(v)
                nums.append(numeric_value if math.isfinite(numeric_value) else None)
            except (TypeError, ValueError, OverflowError):
                nums.append(None)

    valid = [v for v in nums if v is not None]
    total = sum(valid)
    max_abs = max((abs(v) for v in valid), default=0)
    has_negative = any(v < 0 for v in valid)
    is_proportion = not has_negative and abs(total - 1) < 0.001

    cells = []

    for original, v in zip(values, nums):
        bar = ""

        if chart and v is not None and max_abs:
            if is_proportion:
                height = v * 100
                position = "bottom: 0"
                cls = "value-bar proportion-bar"

            elif has_negative:
                height = abs(v) / max_abs * 50

                if v >= 0:
                    position = "bottom: 50%"
                    cls = "value-bar"
                else:
                    position = "top: 50%"
                    cls = "value-bar negative-bar"

            else:
                height = v / max_abs * 100
                position = "bottom: 0"
                cls = "value-bar"

            bar = (
                f'<div class="{cls}" '
                f'style="height:{height:.1f}%; {position}"></div>'
            )

        displayed_value = (
            _classification_button(original, classification_level)
            if classification_level
            else f"<span>{_fmt_value(key, original, precision)}</span>"
        )
        cells.append(f'''
                            <td class="value">
                                {displayed_value}
                                <div class="value-bar-container">
                                    {bar}
                                </div>
                            </td>''')

    return f"""
                        <tr class="value-row level-{level}{' assess-group-divider' if group_divider else ''}{' assess-group-end' if group_end else ''}">
                            <td class="label">{escape(str(key))}</td>
                            {"".join(cells).strip()}
                        </tr>"""

def _render_rows(
    dict_list,
    level=0,
    path="",
    collapsed_paths=None,
    no_chart_keys=None,
):
    """Flatten nested dictionaries into table rows."""
    collapsed_paths = collapsed_paths or set()
    no_chart_keys = no_chart_keys or set()
    rows = []
    keys = list(dict_list[0])
    if path == "assess_result":
        preferred_order = [
            "opincome_pgrowing",
            "opincome_strong",
            "soundness",
            "PER_level(ltm)",
            "alpha_level",
            "volatility_level",
            "amount_level",
            "market_sentiment",
        ]
        keys = [key for key in preferred_order if key in keys]
        keys.extend(key for key in dict_list[0] if key not in preferred_order)

    for key in keys:
        value = dict_list[0][key]
        current_path = f"{path}.{key}" if path else str(key)
        values = [d[key] for d in dict_list]
        display_key = DISPLAY_KEY_DICT.get(
            current_path,
            DISPLAY_KEY_DICT.get(key, key),
        )

        if isinstance(value, dict):
            collapsed = current_path in collapsed_paths
            rows.append(_section_row(
                display_key,
                level=level,
                colspan=len(dict_list)+1,
                collapsed=collapsed,
            ))
            rows.extend(_render_rows(
                values,
                level=level + 1,
                path=current_path,
                collapsed_paths=collapsed_paths,
                no_chart_keys=no_chart_keys,
            ))

        else:
            classification_level = None
            if current_path.startswith("meta.classification."):
                possible_level = current_path.rsplit(".", 1)[-1]
                if possible_level in {"sector", "group", "industry", "subindustry"}:
                    classification_level = possible_level
            rows.append(_value_row(
                display_key,
                values,
                level=level,
                chart=key not in no_chart_keys,
                classification_level=classification_level,
                precision=COST_ASSESS_PRECISION if current_path in {
                    "assess_data.1time_cost.capex_ratio(%)",
                    "assess_data.1time_cost.interest_ratio(%)",
                    "assess_data.1time_cost.1time_cost(%)",
                } else None,
                group_divider=current_path in {
                    "assess_result.opincome_pgrowing",
                    "assess_result.alpha_level",
                    "assess_result.volatility_level",
                },
                group_end=current_path == "assess_result.market_sentiment",
            ))

    return rows

# column_names = [{'name': , 'link': }, ...]
def _name_width_units(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in {"F", "W"} else 1 for char in text)


def _render_column_name(name: str) -> str:
    text = str(name)
    safe_text = escape(text)
    if _name_width_units(text) <= 10:
        return f'<span class="column-name">{safe_text}</span>'

    preview_chars = []
    width = 0
    for char in text:
        char_width = 2 if unicodedata.east_asian_width(char) in {"F", "W"} else 1
        if width + char_width > 9:
            break
        preview_chars.append(char)
        width += char_width
    preview = escape("".join(preview_chars) + "…")
    safe_title = escape(text, quote=True)
    return f'''<span class="column-name" title="{safe_title}">
        <span class="column-name-preview">{preview}</span>
        <span class="column-name-marquee" aria-hidden="true"><span>{safe_text}　　{safe_text}</span></span>
    </span>'''


def _render_header(object_type, column_names):
    cells = []
    segment_names = []

    for column in column_names:
        name = _render_column_name(column["name"])
        link = column.get("link")

        if link:
            name = f'<a href="../{escape(str(link))}">{name}</a>'

        cells.append(f'''
                            <th class="value">{name}</th>''')
        segment_name = column.get("segment_name")
        if segment_name is not None:
            segment_names.append(
                f'<th class="value segment-name">{_render_column_name(segment_name)}</th>'
            )
        else:
            segment_names.append('<th class="value segment-name"></th>')

    header = f"""<tr class="header-row">
                            <th class="label">{escape(str(object_type))}</th>
                            {"".join(cells).strip()}
                        </tr>"""
    if any(column.get("segment_name") is not None for column in column_names):
        header += f'''\n                        <tr class="segment-name-row">
                            <th class="label"></th>
                            {"".join(segment_names)}
                        </tr>'''
    return header

def _render_table(header, rows, value_column_count):
    colgroup = (
        '<col class="row-label-column">'
        + '<col class="financial-column">' * value_column_count
    )
    return f"""<colgroup>{colgroup}</colgroup>
                    <thead>
                        {header}    
                    </thead>
                    <tbody>
                        {"".join(rows).strip()}    
                    </tbody>"""

def _render_images(output_file, meta_dict):
    images = []

    sa_image = Path(output_file).with_suffix(".png")
    if sa_image.exists():
        images.append(sa_image.name)

    code = meta_dict.get('code')
    if code:
        plot_path = QP_PLOTS_DIR / f"{code}.png"
        if plot_path.exists():
            images.append(f"/plots/{escape(str(code), quote=True)}.png")

    # ------------------------------
    # may add additional images here
    # ------------------------------

    return "".join(
        f'''
            <div class="chart-card">
                <img src="{image}" class="analysis-image" onclick="openPopup(this);">
            </div>'''
        for image in images
    ).strip()

def _get_ext_links(code):
    if isinstance(code, str): 
        return f'''
                    <div class="ext-links">
                        <a class="ext-link" href="#" onclick="openPopup('{get_NAVER_url(code)}', true); return false;">NV</a>
                        <a class="ext-link" href="#" onclick="openPopup('{get_FN_GUIDE_url(code)}', true); return false;">FN</a>
                    </div>'''
    return f'''
                    <div class="ext-links">
                    </div>'''

def _render_financials(
    target_type,
    target_key,
    financials_names: list,
    financials_list: list,
    output_file: Path,
    collapsed_paths=None,
    no_chart_keys=None,
    info_section=None,
    info_section_name="",
    news_updated="",
):
    meta_dict = financials_list[0].get('meta', {})
    header = _render_header(target_type, financials_names)
    rows = _render_rows(
        financials_list,
        collapsed_paths=collapsed_paths,
        no_chart_keys=no_chart_keys,
    )
    table_content = _render_table(header, rows, len(financials_names))
    images = _render_images(output_file, meta_dict)
    charts_panel = f'<div class="charts-panel">{images}</div>' if images else ""
    ext_links = _get_ext_links(meta_dict.get('code'))

    return f"""<h3 class="financials-heading">
        <span class="financials-heading-label">
            <span>Financials Analysis</span>
            <span class="table-controls">
                <button onclick="expandAll()">+</button>
                <button onclick="collapseAll()">-</button>
            </span>
        </span>
        <span class="model-instance-actions">
            {ext_links}
            <button class="model-instance-update-button" type="button"
                data-object-type="{escape(str(target_type), quote=True)}"
                data-object-id="{escape(str(target_key), quote=True)}"
                title="Update" aria-label="Update">↻</button>
            <button class="model-instance-modify-button" type="button"
                data-modify-open title="Modify" aria-label="Modify" aria-haspopup="dialog">⚙</button>
        </span>
    </h3>
    { _render_modify_dialog(
        target_type, target_key, financials_names, meta_dict,
        info_section, info_section_name, news_updated
    ) }
    <div class="dashboard">
        <div class="table-panel">
            <div class="table-scrollbar" aria-label="Scroll financials table horizontally" tabindex="0">
                <div class="table-scrollbar-content"></div>
            </div>
            <div class="table-wrapper">
                <table class="dict-table">
                    {table_content}
                </table>
            </div>
        </div>
        {charts_panel}
    </div>"""


def _format_settings_timestamp(value):
    if not value:
        return "Not available"
    try:
        return datetime.fromisoformat(str(value)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return str(value)


def _render_modify_dialog(
    target_type,
    target_key,
    financials_names,
    meta_dict,
    info_section=None,
    info_section_name="",
    news_updated="",
):
    name = financials_names[0].get("name") or target_key
    segment_name = financials_names[0].get("segment_name")
    target_label = f"{name} — {segment_name}" if target_type == "Segment" and segment_name else name
    classification = meta_dict.get("classification") or {}
    sector = classification.get("sector", "(sector unavailable)") if isinstance(classification, dict) else "(sector unavailable)"
    group = classification.get("group", "(group unavailable)") if isinstance(classification, dict) else "(group unavailable)"
    subindustry = classification.get("subindustry", "") if isinstance(classification, dict) else ""
    match = re.search(r"\((\d{4})\)$", str(subindustry))
    current_code = match.group(1) if match else ""
    class_section = ""
    if target_type in {"Profile", "Segment"}:
        class_section = f'''<section class="modify-section classification-section">
            <h4>Classification</h4>
            <p><strong>- {'Segment' if target_type == 'Segment' else 'Profile'}:</strong>
                <span>{escape(str(target_label))}</span></p>
            <p><strong>- Sector:</strong> <span>{escape(str(sector))}</span></p>
            <p><strong>- Group:</strong> <span>{escape(str(group))}</span></p>
            <br>
            <label for="classification-code">Reassign classification code (4 digits)</label>
            <div class="classification-reassign-row">
                <input id="classification-code" type="text" inputmode="numeric"
                    maxlength="4" pattern="[0-9]{{4}}" value="{escape(current_code, quote=True)}"
                    data-classification-code autocomplete="off">
                <button type="button" data-classification-reassign>Reassign</button>
                <button type="button" data-classification-auto>Auto</button>
            </div>
            <p class="classification-edit-message" data-classification-message role="status" aria-live="polite"></p>
        </section>'''
    info_section_markup = ""
    if info_section is not None:
        info_status = "Reviewed" if getattr(info_section, "reviewed", False) else "Not reviewed"
        info_section_markup = f'''<section class="modify-section info-settings-section">
            <h4>{escape(info_section_name or type(info_section).__name__)}</h4>
            <p>{escape(info_status)} · Last updated: {escape(_format_settings_timestamp(getattr(info_section, "updated", "")))}</p>
            <button class="settings-edit-button" type="button" data-settings-info-edit>Edit</button>
        </section>'''
    news_markup = f'''<section class="modify-section news-settings-section" data-settings-news>
        <h4>News</h4>
        <p>Last updated: {escape(_format_settings_timestamp(news_updated))}</p>
        <button class="news-update-button" type="button"
            data-object-type="{escape(str(target_type), quote=True)}"
            data-object-id="{escape(str(target_key), quote=True)}">Update</button>
    </section>'''
    consequences = {
        "Profile": "This also deletes the profile's segment files and segment news, but keeps the profile's own news.",
        "Segment": "This deletes the segment's files and news.",
        "Component": "This deletes the component's files and news, but keeps its listed company profiles and segments.",
        "ValueChain": "This deletes the value chain's files and news, but keeps its member components and value chains.",
    }
    warning = consequences.get(target_type, "This permanently deletes this item and its associated files.")
    return f'''<dialog class="classification-edit-dialog modify-dialog" data-modify-dialog
        data-object-type="{escape(str(target_type), quote=True)}"
        data-object-id="{escape(str(target_key), quote=True)}">
        <div class="classification-edit-content">
            <h3>Model settings</h3>
            {class_section}
            {info_section_markup}
            {news_markup}
            <section class="modify-section delete-section">
                <h4>Delete</h4>
                <p><strong>Permanently delete {escape(str(target_type))} {escape(str(target_key))}?</strong></p>
                <p class="delete-warning">{escape(warning)}</p>
                <button class="model-instance-delete-button" type="button"
                    data-modify-delete data-object-type="{escape(str(target_type), quote=True)}"
                    data-object-id="{escape(str(target_key), quote=True)}">Delete</button>
            </section>
            <div class="modify-dialog-footer"><button type="button" data-modify-close>Close</button></div>
        </div>
    </dialog>'''

def _render_qualitative_value(value):
    """Recursively render dict, list, and scalar values as HTML."""
    # Pydantic BaseModel → dict
    if isinstance(value, BaseModel):
        value = value.model_dump()

    # Nested dict
    if isinstance(value, dict):
        rows = []

        for key, val in value.items():
            rows.append(f"""
                            <tr>
                                <th>{escape(str(key))}</th>
                                <td>{_render_qualitative_value(val)}</td>
                            </tr>""")

        return f"""<table class="qualitative-table">
                        <tbody>
                            {"".join(rows).strip()}
                        </tbody>
                    </table>"""

    # List
    elif isinstance(value, list):
        rows = []

        for item in value:
            rows.append(f"""
                            <tr>
                                <td>{_render_qualitative_value(item)}</td>
                            </tr>""")

        return f"""<table class="qualitative-table">
                        <tbody>
                            {"".join(rows).strip()}
                        </tbody>
                    </table>"""

    # Simple value
    else:
        return escape(str(value))

def _render_info_section(section):
    """
    Render an InfoSection.

    The actual values are also embedded as data attributes so
    JavaScript can populate the edit controls.
    """

    data = section.model_dump()

    rows = []

    for field_name, value in data.items():
        display_name = escape(str(field_name).replace("_", " "))

        # reviewed gets special visual treatment
        if field_name == "reviewed":
            status = "Reviewed" if value else "Not reviewed"
            cls = "reviewed" if value else "not-reviewed"

            rows.append(f"""
                            <tr class="reviewed-row">
                                <th>reviewed</th>
                                <td>
                                    <span class="reviewed-status {cls}">
                                        {status}
                                    </span>
                                </td>
                            </tr>
            """)
            continue

        if field_name == "recomm_segs":
            recommendation = "Yes" if value else "No"
            recommendation_class = "recommendation-yes" if value else "recommendation-no"
            rows.append(f"""
                            <tr>
                                <th>{display_name}</th>
                                <td><span class="{recommendation_class}">{recommendation}</span></td>
                            </tr>
            """)
            continue

        if field_name == "create_segments":
            controls = list(value or [])
            options = "".join(
                f'<label>{chr(ord("A") + index)} '
                f'<input class="segment-control-checkbox" type="checkbox" '
                f'data-segment-index="{index}" disabled{" checked" if index < len(controls) and controls[index] else ""}>'
                "</label>"
                for index in range(MAX_SEGMENTS)
            )
            rows.append(f"""
                            <tr>
                                <th>{display_name}</th>
                                <td><div class="segment-controls">{options}</div></td>
                            </tr>
            """)
            continue

        if isinstance(value, bool):
            checked = " checked" if value else ""
            rows.append(f"""
                            <tr>
                                <th>{display_name}</th>
                                <td>
                                    <input
                                        class="qualitative-checkbox"
                                        type="checkbox"
                                        aria-label="{display_name}"
                                        disabled{checked}
                                    >
                                </td>
                            </tr>
            """)
            continue

        rows.append(f"""
                            <tr>
                                <th>{display_name}</th>
                                <td>{_render_qualitative_value(value)}</td>
                            </tr>
        """)

    return f"""
                <div class="info-section-view">
                    <table class="qualitative-table">
                        <tbody>
                            {"".join(rows).strip()}
                        </tbody>
                    </table>
                </div>
    """

def _render_info_card(section_name, section, target_type, target_key):

    reviewed = section.reviewed

    if reviewed:
        status_html = """
                    <span class="reviewed-badge reviewed">
                        ✓ Reviewed
                    </span>
        """
    else:
        status_html = """
                    <span class="reviewed-badge not-reviewed">
                        ○ Not reviewed
                    </span>
        """

    content = _render_info_section(section)

    return f"""
                <div
                    class="qualitative-card"
                    data-section="info_section"
                    data-object-type="{escape(str(target_type))}"
                    data-object-id="{escape(str(target_key))}"
                >

                    <div class="qualitative-header">

                        <h4>{escape(str(section_name).replace('_', ' '))}</h4>

                        <div class="qualitative-actions">

                            {status_html}

                            <input
                                class="edit-password"
                                type="password"
                                maxlength="4"
                                inputmode="numeric"
                                placeholder="....(p)"
                            >

                            <button
                                class="edit-button"
                                type="button"
                                title="Edit"
                            >✎</button>

                        </div>
                    </div>

                    <div class="qualitative-content">
                        {content}
                    </div>

                </div>
    """

def _render_qualitative(qual_dict, target_type, target_key, info_section_validator):
    if not qual_dict:
        return ""

    cards = []

    for key, value in qual_dict.items():

        title = escape(str(key).replace("_", " "))

        if isinstance(value, info_section_validator):

            cards.append(
                _render_info_card(
                    key,
                    value,
                    target_type,
                    target_key
                )
            )

        else:

            content = _render_qualitative_value(value)

            cards.append(f"""
                <div class="qualitative-card"{" data-news-card" if key == "news" else ""}>

                    <div class="qualitative-header">
                        <h4>{title}</h4>
                    </div>

                    <div class="qualitative-content">
                        {content}
                    </div>

                </div>
            """)

    return f"""
        <h3>Qualitative Analysis</h3>

        <div class="qualitative-section">
            <div class="qualitative-grid">
                {"".join(cards).strip()}
            </div>
        </div>
    """

def _render_llm_research(
    research: str,
    target_key: str,
    show_delete: bool = False,
    updated: str = "",
    *,
    target_type: str,
    extra_action: str = "",
    leading_action: str = "",
):
    research = (research or "").strip()
    if not research and not show_delete and not extra_action and not leading_action:
        return ""

    dialog_id = "llm-research-dialog-" + "".join(
        char if char.isalnum() or char in "-_" else "-"
        for char in str(target_key)
    )
    research_hash_attr = ""
    content = '<p class="llm-research-missing">LLM research md file is missing...</p>'
    delete_button = ""
    research_button_class = "llm-research-link"
    if not research:
        research_button_class += " llm-research-missing"
    updated_label = (
        f'<p class="llm-research-updated">Updated: {escape(updated)}</p>'
        if research and updated else ""
    )
    if research:
        research_hash = hashlib.sha256(research.encode("utf-8")).hexdigest()
        content = MarkdownIt().enable("table").render(research)
        research_hash_attr = f' data-research-hash="{research_hash}"'
        delete_button = '<button class="llm-research-delete-button" type="button">Delete</button>'
    return f"""
    <div class="function_buttons" data-object-type="{escape(target_type, quote=True)}"
        data-object-id="{escape(str(target_key), quote=True)}">
        {leading_action}
        <button class="{research_button_class}" type="button" aria-haspopup="dialog"
            aria-controls="{escape(dialog_id, quote=True)}">Research (l)</button>
        {extra_action}
    </div>
    <dialog class="llm-research-dialog" id="{escape(dialog_id, quote=True)}"
        data-object-type="{escape(target_type, quote=True)}" data-object-id="{escape(str(target_key), quote=True)}"{research_hash_attr}
        aria-labelledby="{escape(dialog_id, quote=True)}-title">
        <div class="llm-research-dialog-header">
            <h2 id="{escape(dialog_id, quote=True)}-title">LLM Research</h2>
            <div class="llm-research-dialog-header-actions">
                {delete_button}
                <button class="llm-research-close" type="button" aria-label="Close research">×</button>
            </div>
        </div>
        <div class="llm-research-dialog-content">
            {updated_label}
            <div class="llm-research-markdown">{content}</div>
            <div class="llm-research-dialog-actions">
                <span class="llm-research-status" role="status" aria-live="polite"></span>
            </div>
        </div>
    </dialog>
    """


def _render_analysis_button(target_type: str, target_key: str, code: str | None):
    """Render the Analysis action for saved model data."""
    if target_type not in {"Profile", "Segment", "Component", "ValueChain"}:
        return ""
    key = code if target_type == "Profile" else target_key
    if not key:
        return ""
    return f'<button class="analysis-popup-link" type="button" data-code="{escape(str(key), quote=True)}" data-object-type="{escape(target_type, quote=True)}" aria-haspopup="dialog" title="Analysis (a)">Analysis (a)</button>'


def _render_roma_plot(codes, target_key: str):
    """Render a ROMA plot button and its serialized Plotly figure."""
    plot_items = list(codes or [])
    if not plot_items:
        return ""

    plot_id = "roma-plot-" + "".join(
        char if char.isalnum() or char in "-_" else "-"
        for char in str(target_key)
    )
    try:
        from build.analysis.roma_plot import draw_roma
        figure_html = draw_roma(plot_items).to_html(
            full_html=False,
            include_plotlyjs="cdn",
            config={"responsive": True},
            div_id=plot_id,
        )
    except Exception as exc:
        figure_html = f'<p class="roma-plot-error">Could not create ROMA plot: {escape(str(exc))}</p>'

    return f'''
        <button class="roma-plot-link" type="button" aria-haspopup="dialog"
            aria-controls="{escape(plot_id, quote=True)}" title="ROMA plot (r)">ROMA plot (r)</button>
        <template class="roma-plot-template" id="{escape(plot_id, quote=True)}"
            data-title="ROMA plot — {escape(str(target_key), quote=True)}">{figure_html}</template>
    '''


def _render_mv_plot(code: str | None, target_type: str):
    """Render the on-demand market-cap movement plot button."""
    if target_type != "Profile" or not code:
        return ""
    return f'''
        <button class="mv-plot-link" type="button" aria-haspopup="dialog"
            data-code="{escape(str(code), quote=True)}"
            title="Market-cap movement plot (m)">MV plot (m)</button>
    '''


def _render_ki_plot(code: str | None, target_type: str, target_key: str):
    """Render a key-indicators plot button for supported market-data models."""
    if target_type == "Profile" and code:
        return f'''
        <button class="ki-plot-link" type="button" aria-haspopup="dialog"
            data-object-type="{escape(str(target_type), quote=True)}"
            data-object-id="{escape(str(code), quote=True)}" title="Key Indicators plot (k)">KI plot (k)</button>
        '''
    if target_type in {"Component", "ValueChain"}:
        return f'''
        <button class="ki-plot-link" type="button" aria-haspopup="dialog"
            data-object-type="{escape(str(target_type), quote=True)}"
            data-object-id="{escape(str(target_key), quote=True)}" title="Key Indicators plot (k)">KI plot (k)</button>
        '''
    return ""


# list all news articles in the given folder newest first
def _render_news(news_dir: Path, target_type: str, target_key: str):
    if not news_dir.exists():
        return ""

    paths = sorted(
        news_dir.glob("*.md"),
        key=lambda p: p.name,
        reverse=True,
    )

    if not paths:
        return ""

    rows = []

    for path in paths:
        # URL path served by Node, NOT file://
        relative_path = path.relative_to(BASE_DATA_DIR).as_posix()
        url = "/" + relative_path

        rows.append(f"""
            <div class="news-row" data-news-file="{escape(path.name, quote=True)}"
                data-news-path="{escape(relative_path, quote=True)}"
                data-object-type="{escape(str(target_type), quote=True)}"
                data-object-id="{escape(str(target_key), quote=True)}">
                <a href="#" onclick="openPopup('{url}'); return false;">
                    {escape(path.stem.replace('_', ' '))}
                </a>
                <button class="news-delete-button" type="button" title="Delete article"
                    aria-label="Delete article">×</button>
            </div>
        """)

    return f"""
    <h3>News</h3>
    <div class="news-section">
        {"".join(rows).strip()}
    </div>
    """

def render_html(target_class, 
                target_key, 
                financials_names: list, 
                financials_dicts: list, 
                qual_dict: dict, 
                news_dir: Path,
                output_file: Path, 
                template_html:Path=TEMPLATE_HTML, 
                collapsed_paths=COLLAPSED_PATHS, 
                no_chart_keys=NO_CHART_KEYS,
                info_section_validator=None,
                llm_research: str = "",
                llm_research_updated: str = "",
                show_research_delete: bool = False,
                roma_codes=None,
                mv_plot_code: str | None = None,
                analysis_data: dict | None = None):

    if not financials_dicts:
        raise ValueError("dict_list cannot be empty")

    if len(financials_names) != len(financials_dicts):
        raise ValueError(
            f"HTML data length mismatch for {target_class} {target_key}: "
            f"{len(financials_names)} column names and "
            f"{len(financials_dicts)} financial records."
        )

    financials_marker = (
        financials_html_marker(financials_dicts)
        if target_class in {"Profile", "Segment"} else ""
    )
    needs_alignment = not _same_signature(*financials_dicts)
    if needs_alignment:
        financials_dicts = _align_dicts(*financials_dicts)

    page_name = f"[{escape(str(target_class).lower())}] {escape(str(financials_names[0]['name']))}"
    info_section = None
    info_section_name = ""
    if isinstance(info_section_validator, type):
        info_section_name, info_section = next(
            (
                (key, value)
                for key, value in qual_dict.items()
                if isinstance(value, info_section_validator)
            ),
            ("", None),
        )
    if info_section is not None:
        info_section_name = type(info_section).__name__
    news_updated = getattr(qual_dict.get("news"), "updated", "") if qual_dict else ""
    financials_section = _render_financials(
        target_class,
        target_key,
        financials_names,
        financials_dicts,
        output_file,
        collapsed_paths,
        no_chart_keys,
        info_section,
        info_section_name,
        news_updated,
    )
    qual_section = _render_qualitative(qual_dict, target_class, target_key, info_section_validator)
    roma_markup = _render_roma_plot(roma_codes, target_key) if target_class != "Segment" else ""
    mv_markup = _render_mv_plot(mv_plot_code, target_class) if target_class != "Segment" else ""
    ki_markup = _render_ki_plot(mv_plot_code, target_class, target_key) if target_class != "Segment" else ""
    cat_markup = ""
    if target_class in {"Component", "ValueChain"}:
        cat_markup = f'''
        <button class="cat-plot-link" type="button" aria-haspopup="dialog"
            data-object-type="{escape(str(target_class), quote=True)}"
            data-object-id="{escape(str(target_key), quote=True)}"
            title="Category plot (n)">Cat plot (n)</button>
        '''
    actions_section = _render_llm_research(
        llm_research,
        target_key,
        show_delete=show_research_delete,
        updated=llm_research_updated,
        target_type=target_class,
        extra_action=roma_markup + cat_markup + mv_markup + ki_markup,
        leading_action=_render_analysis_button(
            target_class,
            target_key,
            (financials_dicts[0].get("meta") or {}).get("code")
            or re.sub(r"\([A-Za-z]\)$", "", str(target_key))
            if target_class in {"Profile", "Segment"} else None,
        ),
    )
    if target_class in {"Profile", "Segment", "Component", "ValueChain"}:
        actions_section += "\n" + _render_analysis_data(analysis_data or {})
    news_section = _render_news(news_dir, target_class, target_key)

    html = template_html.read_text(encoding="utf-8")
    if "{{ actions }}" not in html:
        financials_section += "\n" + actions_section
    html = html.replace("{{ page_name }}", page_name)
    html = html.replace("{{ year }}", year)
    html = html.replace("{{ financials }}", financials_section)
    html = html.replace("{{ actions }}", actions_section)
    html = html.replace("{{ qualitative }}", qual_section)
    html = html.replace("{{ news }}", news_section)
    if financials_marker:
        html += "\n" + financials_marker + "\n"
    if target_class in {"Profile", "Segment", "Component", "ValueChain"}:
        html += "\n" + analysis_html_marker(analysis_data or {}) + "\n"

    if output_file.is_file() and output_file.read_text(encoding="utf-8") == html:
        return

    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(html, encoding="utf-8")
    # print(f"Saved: {output_file.name}")
