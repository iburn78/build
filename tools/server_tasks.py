"""Run Python tasks requested by the Node server over JSON stdin."""

import json
import sys
from pathlib import Path


def run_task(request):
    action = request.get("action")

    if action == "plotly_bundle":
        import plotly

        return str(Path(plotly.__file__).parent / "package_data" / "plotly.min.js")

    if action == "kospi_fear_greed":
        from build.tools.market_tools import get_kospi_fear_greed

        return get_kospi_fear_greed()

    if action == "rates_data":
        from build.tools.market_tools import get_rates_data

        return get_rates_data()

    if action == "market_flows_data":
        from build.tools.market_tools import get_market_flows_data

        return get_market_flows_data()

    if action == "profile_cat_plot":
        from build.analysis.cat_plot import build_profile_cat_plot_data

        return build_profile_cat_plot_data()

    if action == "collection_cat_plot":
        from build.analysis.cat_plot import build_collection_cat_plot_data

        return build_collection_cat_plot_data(request["type"])

    if action == "cat_plot":
        from build.analysis.cat_plot import build_model_cat_plot_data, draw_cat_plot

        data = build_model_cat_plot_data(request["type"], request["key"])
        if not data["categorizations"]:
            raise ValueError("No categorizations are available.")
        default_categorization = data.get("default_categorization")
        if default_categorization not in data["categorizations"]:
            default_categorization = data["categorizations"][0]
        categorization = request.get("categorization") or default_categorization
        if categorization not in data["categorizations"]:
            raise ValueError(f"Unknown categorization: {categorization}")
        x_axis = request.get("x_axis") or data["selected_x_axis"]
        y_axis = request.get("y_axis") or data["selected_y_axis"]
        if x_axis not in data["x_axis_options"] or y_axis not in data["y_axis_options"]:
            raise ValueError("Unknown Cat plot axis selection.")
        return {
            "categorizations": data["categorizations"],
            "selected_categorization": categorization,
            "x_axis_options": data["x_axis_options"],
            "y_axis_options": data["y_axis_options"],
            "selected_x_axis": x_axis,
            "selected_y_axis": y_axis,
            "figure": json.loads(
                draw_cat_plot(data["points"], data["title"], categorization, x_axis, y_axis).to_json()
            ),
        }

    if action == "categorization_options":
        from build.analysis.categorization import Categorization

        return Categorization.available()

    if action == "mv_plot":
        from build.analysis.mv_plot import make_mv_figure

        return json.loads(make_mv_figure(request["code"]).to_json())

    if action == "fh_plot":
        from build.analysis.fh_plot import make_fh_figure

        figure = make_fh_figure(model_type=request["type"], model_key=request["key"])
        return json.loads(figure.to_json())

    if action == "profile_analysis":
        from build.analysis.fn_analysis import get_profile_analysis

        return get_profile_analysis(request["code"], force=bool(request.get("force")))

    if action == "search_help":
        from build.models.settings import show_in_search

        return show_in_search

    if action == "list_scopes":
        from build.models.settings import (
            COMPONENT_LIST_SCOPES,
            PROFILE_LIST_SCOPES,
            VALUECHAIN_LIST_SCOPES,
        )

        return {
            "profiles": PROFILE_LIST_SCOPES,
            "components": COMPONENT_LIST_SCOPES,
            "valuechains": VALUECHAIN_LIST_SCOPES,
        }

    if action == "manual":
        from markdown_it import MarkdownIt

        manual_path = Path(__file__).resolve().parents[1] / "analysis" / "manual.md"
        return MarkdownIt("default").enable("table").render(manual_path.read_text(encoding="utf-8"))

    raise ValueError(f"Unknown server task: {action!r}")


if __name__ == "__main__":
    try:
        value = run_task(json.load(sys.stdin))
        response = {"ok": True, "value": value}
    except Exception as error:
        import traceback

        traceback.print_exc(file=sys.stderr)
        response = {"ok": False, "error": str(error)}
        with open(3, "w", encoding="utf-8", closefd=False) as response_pipe:
            response_pipe.write(json.dumps(response, ensure_ascii=False))
        sys.exit(1)

    with open(3, "w", encoding="utf-8", closefd=False) as response_pipe:
        response_pipe.write(json.dumps(response, ensure_ascii=False))
