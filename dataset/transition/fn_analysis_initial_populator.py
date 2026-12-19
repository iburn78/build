"""One-time randomized backfill of FnGuide Analysis data for saved Profiles.

Run from the build workspace with:
    ./venv/bin/python dataset/transition/fn_analysis_initial_populator.py

``--limit`` can be used for a small dry-sized run while preparing the full
transition. Only listed companies that already have a Profile JSON are touched.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path
import random
import sys
import time

# Make package imports work when this script is launched from this directory.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from data.tools.load import get_df_krx
from build.analysis.fn_analysis import (
    _merge_partial,
    _prepare_analysis,
    collect_profile_analysis,
    latest_cost_assessment,
    set_cost_assessment,
)
from build.models.profile import Profile
from build.models.settings import FN_UPDATE_INTERVAL_DAYS


def _normalize_code(value) -> str:
    return str(value).strip().zfill(6)


def _random_recent_timestamp() -> str:
    """Return a minute-resolution local timestamp from the preceding interval."""
    interval_seconds = FN_UPDATE_INTERVAL_DAYS * 24 * 60 * 60
    max_age_seconds = max(0, interval_seconds - 60)
    timestamp = datetime.now() - timedelta(seconds=random.uniform(0, max_age_seconds))
    return timestamp.strftime("%Y-%m-%d %H:%M")


def _listed_profile_files():
    df_krx = get_df_krx()
    profiles = []
    seen = set()
    missing_json = 0
    for index_code, row in df_krx.iterrows():
        code = _normalize_code(index_code)
        if code in seen:
            continue
        seen.add(code)
        path = Profile._get_json_path_from_prefix(code)
        if path is None:
            missing_json += 1
            continue
        profiles.append((code, str(row.get("Name") or "Unknown name"), path))
    return profiles, missing_json


def populate(limit: int | None = None, resume: bool = False) -> None:
    profiles, missing_json = _listed_profile_files()
    progress_path = Path(__file__).with_name("fn_analysis_initial_populator.progress")
    completed = set()
    if resume and progress_path.is_file():
        completed = {
            line.strip()
            for line in progress_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    else:
        progress_path.write_text("", encoding="utf-8")
    profiles = [profile for profile in profiles if profile[0] not in completed]
    random.shuffle(profiles)
    if limit is not None:
        profiles = profiles[:limit]
    total = len(profiles)
    print(
        f"Starting FnGuide Analysis backfill for {total} saved Profiles; "
        f"resuming past {len(completed)} completed Profiles; "
        f"skipping {missing_json} listed codes without a Profile JSON.",
        flush=True,
    )

    for number, (code, name, path) in enumerate(profiles, start=1):
        print(f"[{number}/{total}] {code} {name}", flush=True)
        try:
            profile = Profile._load_from_path(path)
            if profile is None or str(profile.code) != code:
                raise ValueError(f"Could not load Profile JSON at {path}")

            meta = (profile.financials or {}).get("meta") or {}
            unit = meta.get("unit", 100_000_000)
            collection_errors = []
            fresh = collect_profile_analysis(code, unit, error_sink=collection_errors, profile_meta=meta)
            analysis = _prepare_analysis(_merge_partial(profile.data.get("fn_analysis") or {}, fresh), meta)
            # The randomized stamp is intentional for this one-time transition:
            # it spreads ordinary get_item refreshes across the next 30 days.
            analysis["updated"] = _random_recent_timestamp()
            profile.data["fn_analysis"] = analysis
            set_cost_assessment(profile.financials, latest_cost_assessment(analysis))
            profile.save_to_file()
            with progress_path.open("a", encoding="utf-8") as progress_file:
                progress_file.write(code + "\n")
                progress_file.flush()

            if collection_errors:
                print(
                    f"  Warning: partial FnGuide responses for {code}: "
                    + " | ".join(collection_errors),
                    flush=True,
                )
        except Exception as error:
            print(f"ERROR [{number}/{total}] {code} {name}: {error}", flush=True)
            raise

        if number < total:
            time.sleep(random.uniform(1, 10))

    print(f"Finished FnGuide Analysis backfill for {total} Profiles.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit",
        type=int,
        help="Process only this many shuffled Profiles (for a small trial run).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip codes already listed in the adjacent progress file.",
    )
    args = parser.parse_args()
    populate(args.limit, resume=args.resume)
