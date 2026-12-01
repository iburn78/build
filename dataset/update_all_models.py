import json
import random
import re
import sys
from threading import Event, Thread
from contextlib import contextmanager
import pandas as pd
from build.models.profile import Profile
from build.models.component import Component
from build.models.valuechain import ValueChain
from build.models.segment import Segment
from build.models.settings import (
    PROFILES_DIR,
    COMPONENTS_DIR,
    COMPONENT_NEWS_DIR,
    VALUECHAINS_DIR,
    VALUECHAIN_NEWS_DIR,
)
from build.models.json_model import sanitized_filename
from build.tools.tools import (
    df_krx,
    df_sector,
    ensure_classification_column,
    reload_classification_structure,
    sector_structure,
)
from tqdm import tqdm


def _progress(iterable, *, total=None):
    """Show progress interactively; keep redirected cron logs free of bars."""
    return tqdm(
        iterable,
        total=total,
        colour="#404040",
        disable=not sys.stderr.isatty(),
        mininterval=1.0,
        dynamic_ncols=True,
    )


@contextmanager
def _heartbeat(interval_seconds=15):
    """Emit periodic dots in redirected logs while a long phase is running."""
    if sys.stderr.isatty():
        yield
        return

    stop = Event()
    emitted = Event()

    def report():
        while not stop.wait(interval_seconds):
            sys.stderr.write(".")
            sys.stderr.flush()
            emitted.set()

    worker = Thread(target=report, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
        if emitted.is_set():
            sys.stderr.write("\n")
            sys.stderr.flush()


def _run_phase(name, callback):
    print(f"{name} started (log heartbeat: one dot every 15s)", file=sys.stderr, flush=True)
    with _heartbeat():
        callback()
    print(f"{name} finished", file=sys.stderr, flush=True)


@contextmanager
def _cache_model_items_for_run():
    """Reuse model instances across this script's profile/component/value-chain passes."""
    cache = {}
    model_classes = (Profile, Segment, Component, ValueChain)
    original_descriptors = {
        model_class: model_class.__dict__.get("get_item")
        for model_class in model_classes
    }

    for model_class in model_classes:
        original_get_item = model_class.get_item

        def make_cached_get_item(cls, original):
            def cached_get_item(model_cls, key, *args, **kwargs):
                normalized_key = sanitized_filename(str(key).strip()).casefold()
                cache_key = (model_cls, normalized_key.casefold())
                if cache_key not in cache:
                    cache[cache_key] = original(key, *args, **kwargs)
                return cache[cache_key]

            return classmethod(cached_get_item)

        setattr(model_class, "get_item", make_cached_get_item(model_class, original_get_item))

    try:
        yield
    finally:
        for model_class, descriptor in original_descriptors.items():
            if descriptor is None:
                delattr(model_class, "get_item")
            else:
                setattr(model_class, "get_item", descriptor)


def update_profiles(randomize: bool = True) -> None:
    profile_items = []
    for path in sorted(PROFILES_DIR.glob("*.json")):
        # Segment JSONs live in PROFILES_DIR too. Profile.get_item(segment_key)
        # resolves back to the parent profile and rebuilds every segment, so
        # processing those files here repeats the same work.
        if re.match(r"^[A-Za-z0-9]{6}\([A-Za-z]\)_", path.stem):
            continue
        filename_key = path.stem.split("_", 1)[0]
        if re.fullmatch(r"[A-Za-z0-9]{6}", filename_key):
            profile_items.append(filename_key)
        else:
            # Keep compatibility with older or custom profile filenames.
            data = json.loads(path.read_text(encoding="utf-8"))
            if not ("profile_code" in data and "segment_name" in data):
                profile_items.append(data["key"])

    if randomize:
        random.shuffle(profile_items)

    total = len(profile_items)
    print(f"Profiles to check: {total}", file=sys.stderr, flush=True)

    for key in _progress(profile_items, total=total):
        Profile.get_item(key)


def update_unclassified_profiles() -> None:
    """Refresh profiles whose classification row is missing."""
    ensure_classification_column()

    # Profile.get_item(parent) refreshes the profile and all of its segments,
    # so collapse segment keys to their parent and avoid duplicate work.
    listed_codes = {
        str(code).strip().zfill(6)
        for code in df_krx.index
        if str(code).strip().isdigit()
    }
    def classification_missing(value) -> bool:
        return (
            pd.isna(value)
            or not str(value).strip()
            or str(value).strip().lower() == "nan"
        )

    profile_keys = set()
    segment_keys_by_parent = {}
    for member_code, classification in df_sector["classification"].items():
        member_code = str(member_code).strip()
        segment_match = re.search(r"\([A-Za-z]\)$", member_code)
        parent_code = re.sub(r"\([A-Za-z]\)$", "", member_code)
        if segment_match:
            segment_keys_by_parent.setdefault(parent_code, []).append(member_code)
        if (
            classification_missing(classification)
            and parent_code
            and parent_code.zfill(6) in listed_codes
        ):
            profile_keys.add(parent_code)

    profile_keys = sorted(profile_keys)
    if not profile_keys:
        return
    else: 
        print(
            f"Unclassified profiles to check: {len(profile_keys)}",
            file=sys.stderr,
            flush=True,
        )
    total = len(profile_keys)
    for key in _progress(profile_keys, total=total):
        try:
            Profile.get_item(key)
            for segment_key in segment_keys_by_parent.get(key, []):
                if (
                    segment_key not in df_sector.index
                    or not classification_missing(df_sector.at[segment_key, "classification"])
                ):
                    continue
                if Segment._get_json_path_from_prefix(segment_key) is not None:
                    Segment.get_item(segment_key)
        except Exception as error:
            print(f"Skipping {key}: {error}", file=sys.stderr, flush=True)


def update_components() -> None:
    paths = sorted(COMPONENTS_DIR.glob("*.json"))
    total = len(paths)
    print(f"Components to check: {total}", file=sys.stderr, flush=True)

    for path in _progress(paths, total=total):
        Component.get_item(path.stem, _exact_key_only=True)


def update_valuechains() -> None:
    paths = sorted(VALUECHAINS_DIR.glob("*.json"))
    total = len(paths)
    print(f"Valuechains to check: {total}", file=sys.stderr, flush=True)

    for path in _progress(paths, total=total):
        ValueChain.get_item(path.stem, _exact_key_only=True)


def _index_taxonomy_models(model_class):
    """Index taxonomy model JSON files by the code at the start of their key."""
    indexed = {}
    for path in model_class.DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        code = str(data.get("key", "")).split(maxsplit=1)[0]
        if code:
            indexed.setdefault(code, []).append(path)
    return indexed


def _rename_taxonomy_model_by_code(
    model_class,
    model_index: dict,
    code: str,
    new_key: str,
    news_dir,
) -> bool:
    """Rename one code-matched model and its sidecars while retaining its data."""
    paths = model_index.get(str(code), [])
    if len(paths) > 1:
        raise ValueError(f"Multiple {model_class.__name__} models found for code {code}: {paths}")
    if not paths:
        return False

    source = paths[0]
    new_filename = sanitized_filename(new_key)
    target = model_class.DIR / f"{new_filename}.json"
    if source == target:
        data = json.loads(source.read_text(encoding="utf-8"))
        renamed = data.get("key") != new_key or data.get("filename") != new_filename
        if renamed:
            data["key"] = new_key
            data["filename"] = new_filename
            source.write_text(
                json.dumps(data, ensure_ascii=False, indent=4) + "\n",
                encoding="utf-8",
            )
        return renamed
    if target.exists():
        raise ValueError(f"Cannot rename {source.name}; target already exists: {target.name}")

    old_filename = source.stem
    source_assets = [source.with_suffix(suffix) for suffix in (".png", ".html", ".md")]
    target_assets = [model_class.DIR / f"{new_filename}{path.suffix}" for path in source_assets]
    for old_path, new_path in zip(source_assets, target_assets):
        if old_path.exists() and new_path.exists():
            raise ValueError(f"Cannot rename {old_path.name}; target already exists: {new_path.name}")

    old_news_dir = news_dir / old_filename
    new_news_dir = news_dir / new_filename
    if old_news_dir.exists() and new_news_dir.exists():
        raise ValueError(f"Cannot rename news directory; target already exists: {new_news_dir}")

    data = json.loads(source.read_text(encoding="utf-8"))
    data["key"] = new_key
    data["filename"] = new_filename
    target.write_text(json.dumps(data, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    for old_path, new_path in zip(source_assets, target_assets):
        if old_path.exists():
            old_path.rename(new_path)
    if old_news_dir.exists():
        old_news_dir.rename(new_news_dir)
    source.unlink()
    model_index[str(code)] = [target]
    return True


def create_update_from_classification(target: str | None = None) -> None:
    """Create taxonomy components/value chains, optionally limited to a code prefix."""
    reload_classification_structure()
    target = str(target).strip() if target is not None else None
    if target == "":
        target = None

    def in_target_scope(code: str) -> bool:
        code = str(code).strip()
        return target is None or code.startswith(target) or target.startswith(code)

    if target is not None:
        known_codes = {
            str(node.get("code", "")).strip()
            for sector in sector_structure.get("sectors", [])
            for node in [sector]
        }
        known_codes.update(
            str(node.get("code", "")).strip()
            for sector in sector_structure.get("sectors", [])
            for group in sector.get("groups", [])
            for node in [group]
        )
        known_codes.update(
            str(node.get("code", "")).strip()
            for sector in sector_structure.get("sectors", [])
            for group in sector.get("groups", [])
            for industry in group.get("industries", [])
            for node in [industry]
        )
        known_codes.update(
            str(node.get("code", "")).strip()
            for sector in sector_structure.get("sectors", [])
            for group in sector.get("groups", [])
            for industry in group.get("industries", [])
            for node in industry.get("subindustries", [])
        )
        if not any(code and code.startswith(target) for code in known_codes):
            raise ValueError(f"No classification codes match target prefix: {target}")

    component_model_index = _index_taxonomy_models(Component)
    valuechain_model_index = _index_taxonomy_models(ValueChain)
    print(
        "Classification-derived components and valuechains updates....",
        file=sys.stderr,
        flush=True,
    )
    for sector in sector_structure.get("sectors", []):
        if not in_target_scope(sector.get("code", "")):
            continue
        print(
            f"sector {sector['name']['ko']} ({sector['code']}):", 
            file=sys.stderr,
            flush=True,
        )
        group_valuechains = []
        for group in _progress(sector.get("groups", []), total=len(sector.get("groups", []))):
            if not in_target_scope(group.get("code", "")):
                continue
            industry_valuechains = []
            group_name = f"{group['code']} {group['name']['ko']}"
            for industry in group.get("industries", []):
                if not in_target_scope(industry.get("code", "")):
                    continue
                industry_components = []
                for subindustry in industry.get("subindustries", []):
                    subindustry_code = str(subindustry.get("code", ""))
                    if not in_target_scope(subindustry_code):
                        continue
                    member_codes = sorted({
                        str(code).strip()
                        for code in subindustry.get("companies", [])
                        if str(code).strip()
                    })
                    member_codes = _normalize_classification_member_codes(member_codes)
                    component_name = f"{subindustry_code} {subindustry['name']['ko']}"
                    component_path = COMPONENTS_DIR / f"{sanitized_filename(component_name)}.json"
                    component_renamed = _rename_taxonomy_model_by_code(
                        Component,
                        component_model_index,
                        subindustry_code,
                        component_name,
                        COMPONENT_NEWS_DIR,
                    )
                    # Keep an existing empty component in the taxonomy. It is
                    # needed so a reassignment can clear its previous members.
                    if not member_codes and not component_path.is_file():
                        continue
                    component = Component.get_item(
                        component_name,
                        keylist=member_codes,
                        allow_multiple_segments_per_company=True,
                        _exact_key_only=True,
                    )
                    if component_renamed:
                        component.create_html()
                    industry_components.append(component)

                if not industry_components:
                    continue
                industry_name = f"{industry['code']} {industry['name']['ko']}"
                if target is None or str(industry.get("code", "")).startswith(target):
                    industry_renamed = _rename_taxonomy_model_by_code(
                        ValueChain,
                        valuechain_model_index,
                        str(industry["code"]),
                        industry_name,
                        VALUECHAIN_NEWS_DIR,
                    )
                    industry_valuechain = ValueChain.get_item(
                        industry_name,
                        components=industry_components,
                        valuechains=[],
                        _exact_key_only=True,
                    )
                    if industry_renamed:
                        industry_valuechain.create_html()
                    industry_valuechains.append(industry_valuechain)

            if not industry_valuechains:
                continue
            if target is None or str(group.get("code", "")).startswith(target):
                group_valuechain = ValueChain.get_item(
                    group_name,
                    components=[],
                    valuechains=industry_valuechains,
                    _exact_key_only=True,
                )
                group_valuechains.append(group_valuechain)

        if not group_valuechains:
            continue
        sector_name = f"{sector['code']} {sector['name']['ko']}"
        if target is None or str(sector.get("code", "")).startswith(target):
            ValueChain.get_item(
                sector_name,
                components=[],
                valuechains=group_valuechains,
                _exact_key_only=True,
            )

    if target is None:
        # creating all including valuechain: 0 KRX
        sector_keys = [
            f"{sector['code']} {sector['name']['ko']}"
            for sector in sector_structure.get("sectors", [])
        ]
        ValueChain.get_item(
            key="0 KRX",
            valuechain_keys=sector_keys,
        )


def update_subindustry_component(subindustry_code: str) -> None:
    """Refresh one existing or newly populated taxonomy component."""
    reload_classification_structure()
    subindustry_code = str(subindustry_code).strip()
    subindustry = next(
        (
            item
            for sector in sector_structure.get("sectors", [])
            for group in sector.get("groups", [])
            for industry in group.get("industries", [])
            for item in industry.get("subindustries", [])
            if str(item.get("code", "")).strip() == subindustry_code
        ),
        None,
    )
    if subindustry is None:
        raise ValueError(f"Unknown KRICS subindustry code: {subindustry_code}")

    component_name = f"{subindustry_code} {subindustry['name']['ko']}"
    component_path = COMPONENTS_DIR / f"{sanitized_filename(component_name)}.json"
    member_codes = sorted({
        str(member_code).strip()
        for member_code in subindustry.get("companies", [])
        if str(member_code).strip()
    })
    member_codes = _normalize_classification_member_codes(member_codes)

    if not member_codes and not component_path.is_file():
        return

    print(f"Updating subindustry component: {component_name}", file=sys.stderr, flush=True)
    Component.get_item(
        component_name,
        keylist=member_codes,
        allow_multiple_segments_per_company=True,
        _exact_key_only=True,
    )


def _normalize_classification_member_codes(member_codes: list[str]) -> list[str]:
    """Use co-located segment members instead of their whole-company profile."""
    segment_parent_codes = {
        code.rsplit("(", 1)[0]
        for code in member_codes
        if re.search(r"\([A-Za-z]\)$", code)
    }
    return [
        code for code in member_codes
        if re.search(r"\([A-Za-z]\)$", code)
        or code not in segment_parent_codes
    ]


if __name__ == "__main__":
    with _cache_model_items_for_run():
        # new downloaded classification handling
        # _run_phase("Unclassified profile refresh", update_unclassified_profiles)

        # refreshing classifications
        _run_phase("Profile refresh", update_profiles)
        _run_phase("Classification model refresh", create_update_from_classification)

        # update custom models
        _run_phase("Component refresh", update_components) # reuses profiles/segments from the first pass
        _run_phase("Valuechain refresh", update_valuechains) # reuses components from the second pass

        # targeted runs
        # create_update_from_classification(target='721')
