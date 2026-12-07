"""Run read-only Python tasks requested by the Node server over JSON stdin."""

import json
import sys
from pathlib import Path


def run_task(request):
    action = request.get("action")

    if action == "plotly_bundle":
        import plotly

        return str(Path(plotly.__file__).parent / "package_data" / "plotly.min.js")

    if action == "profile_plot":
        from build.analysis.mp_plot import build_profile_plot_data

        return build_profile_plot_data()

    if action == "collection_plot":
        from build.analysis.mp_plot import build_collection_plot_data

        return build_collection_plot_data(request["type"])

    if action == "mp_plot":
        from build.analysis.mp_plot import build_model_plot_data, draw_mp_plot

        data = build_model_plot_data(request["type"], request["key"])
        categorization = request.get("categorization") or data["categorizations"][0]
        if categorization not in data["categorizations"]:
            raise ValueError(f"Unknown categorization: {categorization}")
        return {
            "categorizations": data["categorizations"],
            "selected_categorization": categorization,
            "figure": json.loads(
                draw_mp_plot(data["points"], data["title"], categorization).to_json()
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

        figure = make_fh_figure(code=request.get("code"), component_key=request.get("component"))
        return json.loads(figure.to_json())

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
