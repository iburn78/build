# Build process

Last edited: 2026-11-29

## Data locations

`tools/settings.py` locates the shared data directory as a sibling of the `build` project:

- `data/build/profiles`: company profiles and segment records
- `data/build/components`: component definitions and generated analysis files
- `data/build/valuechains`: value-chain definitions and generated analysis files
- `data/build/news`: crawled article files

Python model JSON, charts, and HTML reports are written into these directories. The Node app in `data/node` serves the shared `data` directory on port 3000 and exposes profile and segment market PNGs copied into `data/market/plots` at `/plots/<code>.png`. Start it locally when viewing reports so the browser can load the images over HTTP; scheduled refreshes do not depend on the server.

## Scheduled refresh on Mac

- `financials/scripts/crontab.mac` runs financial-record collection daily at 23:00, market database updates on weekdays during the configured market hours, and `dataset/update_all_models.py` daily at 02:00.
- The financials collection wrapper activates its virtualenv and rsyncs `financials/collect/data/` into `data/market/` and `financials/collect/plots/` into `data/market/plots/` after collection.
- These scheduled jobs do not run Git pull or push. The `build` and `data` directories are local inputs/outputs on the Mac.

## Model relationships

- **Profile** (`key`/`code`): company identity, generated or reviewed `Business` information, source `Overview`, and `News`. Its financial-analysis end key is the company key.
- **Segment** (key such as `005930(A)`): a virtual part of a company. It uses the parent profile's financial data and applies a `FinancialsAdjuster`.
- **Component** (`key`): a group of `ListedCompany` records. Each record points to a company profile or segment by `key` and carries a display `name`. Component financial-analysis end keys are the listed-company keys.
- **ValueChain** (`key`): an ordered list of components and/or child valuechains. Its financials sum its direct members additively.

Each persisted model has a JSON file, an `info_section`, and optional generated `financials`. Components store references in `listed_companies`; value chains store member references in `component_keys` and `valuechain_keys`. The in-memory `_sub_items` map is not serialized.

## Profile and segment classification

- `dataset/refs/krics_*/summary.pkl` starts from the downloaded KRICS company lists and retains the company's downloaded `sector_group`, which scopes classification options. It is also a working mirror for profile/segment classifications and generated segment rows. Classification work uses a member assignment already in JSON or the pickle before generating a missing one, then writes model-generated updates to both files. Unclassified refresh skips codes no longer present in the current KRX listing, so retained delisted-company rows are not recreated.
- `dataset/refs/classification_structure.json` stores taxonomy names, definitions, hierarchy, and each subindustry's `companies` member list. The member list is the source for Component and ValueChain refreshes and may be manually curated. Never regenerate all JSON member lists from `summary.pkl`.
- `dataset/update_all_models.py` uses `summary.pkl` to find rows needing classification; it uses only JSON `companies` lists and hierarchy to build taxonomy Components and ValueChains. The JSON descriptions supply taxonomy context to the classification model.
- Profile/segment classification updates change the matching member in both files without rebuilding other JSON lists. The taxonomy JSON may list a profile alongside its segments. When building a Component member list, if a profile and one or more of its segments are in the same subindustry, the Component uses those segment codes instead of the profile code; otherwise it uses the profile code as listed. This keeps taxonomy assignments intact while avoiding overlap in additive ValueChains. Deleting a segment removes its added row from the pickle and its code from JSON. Deleting a profile retains its downloaded pickle row but clears its `classification`, removes added segment rows, and removes the profile and segment codes from JSON.

## Creating or refreshing models

`Profile.get_item()`, `Component.get_item()`, and `ValueChain.get_item()` load, refresh, or create model records. `dataset_generation.py` uses these class methods directly; it does not rely on the old manager classes.

Value chains accept component and child-valuechain members together:

- `component_keys=[...]` to provide component names/keys
- `components=[...]` to provide `Component` instances
- `valuechain_keys=[...]` to provide child valuechain names/keys
- `valuechains=[...]` to provide `ValueChain` instances

For each member type, pass either its `*_keys` list or its instance list. The instance forms use supplied objects in memory and derive persisted keys. On load, the value chain validates each referenced member and rejects cycles.

The common `JsonModel.get_item(key, **kwargs)` lifecycle is:

1. Find a JSON file by key prefix in the model's directory.
2. Load a valid file and call `_update(**kwargs)` to apply requested changes and refresh eligible data.
3. Refresh the model's saved raw FH, market-cap, and amount series from the latest market snapshot when the snapshot or membership changed (`models/model_data.py`). This runs after `_update()` so aggregate members are available, and is skipped when the saved snapshot and members are current.
4. Save the JSON when `_update` or the market-data refresh reports a change.
5. If an existing file fails validation, try to recover its `info_section` only when that section has `reviewed: true`, then create a replacement using the supplied arguments. The current recovery path does not preserve the old `financials` object.
6. If no file exists, create and save a new model.

Loading a value chain populates its component sub-items. Loading a component resolves its listed-company profiles and segments. Reviewed profiles create and align only the segments enabled by their A-E `create_segments` controls; controls below the revenue-share threshold are cleared, and obsolete profile-prefixed files are removed.

## Profile refresh

- Overview content is fetched from FnGuide when its saved timestamp is at least 30 days old or invalid.
- If the business information has not been reviewed, a language model regenerates it from the overview. Reviewed business information is retained.
- News is crawled from Google News result links and selected local articles are summarized by a language model. News refreshes after the configured three-day threshold.
- Segment files are created/reconciled only for reviewed profiles whose corresponding A-E `create_segments` control is enabled and whose revenue share meets the threshold.

## Financial analysis and artifacts

`SectorAnalysis.process()` obtains each model's financial-analysis end keys, loads price, volume, and quarterly financial series, aggregates the series, and writes analysis results into the model JSON's `financials` field. It also produces a PNG chart and an HTML page. For models with sub-items, it recursively analyzes them and adds relative share/rank fields to child results.

Assessment metrics are computed only when at least five quarterly points are available after the configured start date. Component and value-chain aggregates use current membership; the historical interpretation of membership and missing periods remains a known choice.

## Node app and qualitative editing

- `data/node/server.js` serves static files from `data`, lists report HTML files from `data/build`, and serves plot PNGs from `data/market/plots`. It is not required by the scheduled collection or model refresh jobs.
- Relationship endpoints read component and value-chain JSON using `key`, `listed_companies[].key`, `component_keys`, and `valuechain_keys`. The lookup UI uses the same fields.
- Relationship JSON is reloaded for each request, so data-file updates do not require a Node restart.
- Qualitative editing uses a password check to issue a short-lived, single-use token. The browser posts edited `info_section` values to Node; Node starts `build/tools/update_info.py`; Python validates and saves the section, then reruns `SectorAnalysis.process()` to refresh report artifacts.

## Current implementation status

Profile, segment, component, and value-chain models, their JSON lifecycle, financial analysis, news collection, HTML editing, and Node relationship views are implemented. Value chains now validate referenced component JSON before loading and accept either component instances or keys as input. The evidence-driven, cited company-report workflow in [plan.md](plan.md) remains a proposal.
