# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Geo Level Gravi — QGIS plugin for geometric-leveling processing and least-squares adjustment, compliant with Israeli Survey Regulations (Directive ג2, 2021). Reads Trimble DAT, Leica RAW/GSI and FA0/FA1/REZ summary files with Hebrew encoding (cp1255).

This repository has two branches:
- `main` — standalone tool (Tkinter GUI + CLI) in `geodetic_tool/`, same engine
- `GeoLevelGraviQGIS` — this branch: only the QGIS plugin in `GeoLevelQGIS/` (no standalone copy here)

---

## Commands

```bash
# Engine tests (pytest)
cd GeoLevelQGIS && python -m pytest core_logic/tests
# Plugin-level tests (plain scripts, run from repo root)
python tests/test_point_resolution.py
python tests/test_gpkg_roundtrip.py
python tests/test_vuln.py
python tests/test_log_and_drop.py      # Log tab capture/export + drag-and-drop collection
python tests/test_plan_gpkg.py         # planning GeoPackage + 20-char project name
# PyQGIS smoke tests (QGIS Python, offscreen): QT_QPA_PLATFORM=offscreen python tests/qgis_smoke_round3.py <file.FA0>
#   tests/qgis_smoke_one_gpkg.py <full.FA0> <partA.FA0> <partB.FA0>
#   tests/qgis_smoke_network.py <partA.FA0> <partB.FA0>   (fake DB: one position per point across batches)

# Deploy to QGIS (Windows): mirror-copies GeoLevelQGIS/ into the default profile
deploy.bat
```

---

## Architecture

### Engine (`GeoLevelQGIS/core_logic/`, shared with `main`'s `geodetic_tool/`)

**Input Files → Parsers → Validators → Engine → Exporters/GIS**

- **`config/models.py`** — `LevelingLine`, `StationSetup`, `Benchmark`, `ValidationResult`, `AdjustmentResult`, `LineStatus`.
- **`config/israel_survey_regulations.py`** — H1-H6 parameters, `CLASS_REGISTRY_BY_NAME`.
- **`config/settings_manager.py`** — user settings in `~/.geodetic_tool/settings.json`.
- **`parsers/`** — `create_parser(path)` auto-detects DAT / RAW / GSI / FA0 / FA1 / REZ; `parse_many(path)` returns a list of lines.
- **`validators/`** — `LevelingValidator`, `BatchValidator`.
- **`engine/`** — `least_squares.py`, `network_prep.py` (Steps 1–2, datum check, conditions), loops, line tools.
- **`exporters/`** — FA0, FA1, FTEG, REZ (cp1255, fixed width).
- **`gis/`** — `geojson_export.py`, `topo_estimator.py`.
- **`process.py`** — `process_geodetic_data(paths, class, out_dir, name_overrides, parse_only, preparsed)`.

### QGIS Plugin (`GeoLevelQGIS/`)

**Plugin entry point → Dock Widget → core_logic bridge → QGIS map canvas**

| File | Role |
|------|------|
| `__init__.py` | QGIS entry point — `classFactory(iface)` |
| `metadata.txt` | Plugin registry (name, version 1.1, qgisMinimumVersion 3.0) |
| `geo_level_plugin.py` | `GeoLevelPlugin` — lifecycle, menus, pipeline, map sync |
| `geo_level_dockwidget.py` | `GeoLevelDockWidget` — main dock panel (list + 3 tabs) |
| `geo_level_dialog.py` | Legacy popup `QDialog` for file/class/output selection |
| `geo_level_settings_dialog.py` | `GeoLevelSettingsDialog` — editable H1-H6 parameters table |
| `geo_level_enhanced_lsa_dialog.py` | `GeoLevelEnhancedLSADialog` — the single adjustment window (network + single line, Steps 1–2, exports) |
| `geo_level_reporter.py` | `GeoLevelReporter` — PDF report generator via QPrinter |
| `geo_level_new_project_dialog.py` | New Project dialog: name (≤ 20 chars → folder `<name>_DD_MM_YYYY_H_MM`), save folder, survey start/end dates, CLASS, METHOD |
| `geo_level_plan.py` | Planning layers of the project GeoPackage `<project>.gpkg` (sqlite3 only): empty `plan_points` / `plan_lines` in EPSG:2039 + `project_info` table; copies `templates/plan_template.gpkg` (stub) when present |
| `geo_level_log.py` | Unified Log tab: `LogHub` (thread-safe Qt signal), `PluginLogCapture` (plugin Python loggers + QgsMessageLog tags `GeoLevelPlugin`/`GeoLevel`/`LSA`), `timed`, `write_log_file` |
| `core_logic/` | Full copy of the geodetic engine (parsers, validators, engine, gis) |

---

## QGIS Plugin — Key Classes & Methods

### `GeoLevelPlugin` (`geo_level_plugin.py`)

State: `_lines: List[LevelingLine]`, `_val_results`, `_layer: QgsVectorLayer`, `_last_class`, `_last_output_dir`

| Method | Purpose |
|--------|---------|
| `initGui()` | Builds 4-submenu top-level `&Geo Leveling` menu + toolbar icon + dock |
| `_process_files(file_paths, class, output_dir)` | Shared pipeline: parse → validate → export → load layer → populate dock |
| `_prepare_layer_signals(layer)` | Connects `selectionChanged` on "Geodetic Results" layers |
| `_sync_dock_to_map(layer)` | Map feature selection → `_line_index_of_feature` (filename + endpoints) → `dock.select_row(idx)` + centre; guarded by `_syncing_selection` |
| `_zoom_to_line_feature(idx, select)` | Finds the line's OWN feature (`_feature_of_line`, never by position — layer order ≠ list order), selects it, centres the canvas (CRS-transformed bbox ×1.2) |
| `_set_map_pick(on)` | "Select on Map" (`geo_level_map_tools.PanPickTool`: pan tool + plain click → nearest line); auto-on after a load when Pan is active (`_auto_map_pick`) |
| `_purge_stale_plugin_layers()` | Removes Geo Level layers/groups not belonging to the open project — on QGIS `readProject` (a .qgz saved with old layers), at plugin start, on reset and before a fresh file load |
| `_run_lsa()` | Launch Enhanced LSA dialog (`GeoLevelEnhancedLSADialog`) with support for Parametric and Conditional adjustment methods → `_apply_lsa_to_layer` |
| `_apply_lsa_to_layer(result)` | Adds `adj_height` QgsField to point features, populates from `result.adjusted_heights` |
| `_save_project()` / `_load_project()` | Save As / open the project `.gpkg` (old `.glp` files are only read: `_open_legacy_glp`) |
| `_show_class_settings()` | Opens `GeoLevelSettingsDialog`, re-runs validation after save |

Menu structure:
```
&Geo Leveling
├── Project / פרויקט
│   ├── New Project…                                   (_new_project → dialog, folder, <name>.gpkg with planning layers)
│   ├── Planning Points / Lines Table                  (_show_plan_table → QGIS attribute table)
│   ├── Add Planning Layers                            (_add_plan_layers_to_project)
│   ├── Open / Load Files or Project (.gpkg)…          (_open_files_dialog → _open_paths)
│   ├── Save Project As (.gpkg)…                      (_save_project → _save_project_gpkg)
│   ├── Load Project (.gpkg)…                         (_load_project → _open_project_file)
│   ├── Redraw Network                                 (_redraw_network → _rebuild_map_layers)
│   ├── Recent Projects ▸ (last 5 .gpkg, QSettings GeoLevelGravi/recent_projects; _remember_project)
│   └── Project Properties…
├── Analysis / ניתוח
│   ├── Validate All Lines
│   ├── Detect Loops / Double-Runs
│   ├── Line Adjustment…
│   ├── Network Adjustment (LSA)…  [Enhanced LSA engine]
│   └── Merge Line Segments…
├── Settings / הגדרות
│   ├── Class Parameters…
│   ├── Encoding…
│   ├── Point Exclusion…
│   └── Database Connection…
└── Help / עזרה
    └── About Geo Level Gravi
```

**Note**: "Network Adjustment (LSA)" is now unified with the Enhanced LSA engine (supports both Parametric and Conditional adjustment methods). The legacy standard LSA implementation has been deprecated.

### Planning vs execution layers

- New Project creates `<parent>/<name>_DD_MM_YYYY_H_MM/` with `<name>.gpkg` (planning layers) right away - **no `.glp` is written anywhere any more; the `.gpkg` is the whole project**. Measurement results go into the **same** GeoPackage: `write_project_gpkg` sees foreign tables (`foreign_tables`) and replaces only `geo_lines` / `geo_points` / `lv_*` in place (`_write_in_place`), so execution saves never touch `plan_*`. Save As copies the file first (`copy_gpkg`) so the plan travels with it. A GPKG with plan layers and no `lv_lines` opens as a planning-only project.
- Layer tree: group **תכנון** (`נקודות תכנון`, `קווי תכנון`; Hebrew aliases, Fixed State / CLASS / METHOD value maps) and group **ביצוע** (`Geodetic Results`, `Geodetic Points`, always added through `_add_exec_layer`). Each group toggles on/off as a whole.
- Every loaded measurement file is recorded in the GPKG (`lv_lines` source paths + `lv_meta.dat_files`), so reopening the `.gpkg` lists all files loaded at any stage. Files stay where they were loaded from (the user copies them into the project folder if wanted). Project → Add Planning Layers (`geo_level_plan.add_plan_tables`) adds empty plan layers to a project started from files. Pending planning edits are committed before the planning layers are removed.

### `GeoLevelDockWidget` (`geo_level_dockwidget.py`)

Left panel: point-name search box `line_filter` (prefix match on start/end/setup point names, separators ignored, also file name; hides rows so row == line index; `line_matches`), `_DropListWidget` "Leveling Lines" (colour-coded green/red; accepts files/folders dropped from Explorer → `collect_measurement_files` → `files_added(files, class, "")`, same pipeline as `+ Add Files`, which also emits `""` as output dir), Toggle Dir / Toggle Use, the checkable **Select on Map** button (`map_pick_toggled`), and the **Precision Class** group: ONE `class_combo` (default `DEFAULT_CLASS` H3) and ONE `method_combo` (default `DEFAULT_METHOD` BFFB) for the whole project → `project_class_changed` / `project_method_changed`; the plugin applies them to every line (`leveling_class` cleared, `method` set via `_apply_project_method`, which warns when a raw file's detected method differs). `set_project_settings(cls, method)` shows values without emitting.

Right panel: `QTabWidget` with 4 tabs:
- **Line Details** — 6-col `QTableWidget`: #, From, To, Backsight (m), Foresight (m), Distance (m)
- **Validation** — status label + error/warning `QTextEdit`
- **Analysis** — Double-Runs, Loops, and Network Adjustment (LSA) buttons
- **Log** — every plugin message (`append_log_entry(level, source, text)`, timestamped, warnings/errors coloured) + **Export Log…** (`.log`/`.txt`, UTF-8). The plugin installs `PluginLogCapture` in `_create_dock` and removes it in `unload`; `_log_elapsed` / `_log_timing` add TIMING entries.

Signals: `line_selected(int)`, `adjust_line_requested(int)`, `lsa_requested()`, `files_added(list,str,str)`, `double_runs_requested()`, `loops_requested()`

Key methods: `load_lines(lines, val_results)`, `populate_line_details(line)`, `update_validation_tab(line)`, `show_adjustment_result(text)`, `select_line_by_filename(filename)`, `get_current_index()`, `get_selected_class()`

### `GeoLevelEnhancedLSADialog` (`geo_level_enhanced_lsa_dialog.py`) — the only adjustment window

Opened by "Network Adjustment (LSA)" (dock + menu) and by "Adjust This Line" (same window, only that line ticked).
Constructor: `GeoLevelEnhancedLSADialog(lines, parent, val_results, leveling_class, known_heights, selected_lines, project_name, output_dir)`

- Left: method (Parametric / Conditional), lines table (tick/untick; invalid/excluded greyed), fixed points (Auto-Select from .FA0/.FA1 heights or DB, Fetch from DB), options (Step 1 averaging, weights distance/setups/equal, class)
- Buttons: Prepare (Steps 1–2), Run, **Apply to Map** (accept → plugin `_apply_lsa_to_layer(result, run_lines)` writes `adj_height` on "Geodetic Points", sets `in_lsa`=1 on the run's line features → first renderer rule paints them blue `LSA_COLOR`, and stores `last_adjustment` incl. `lines` in the GPKG), **Export FA0 / FA1 / PDF** (legacy layout, `core_logic/exporters`, see docs/LSA_ENGINE.md)
- Auto-Select: only `known_heights` (= FA0/FA1 header fixed points, ordered) when present for the ticked lines; DB heights only otherwise. `approx_heights` (other FA0/FA1 heights) go to the exporters, never fixed.
- Tabs: Summary (σ₀, dof, BM-to-BM misclosures vs k√L), Step 1 Observations, Step 2 Approximate Heights, Adjusted Heights (approx, correction, σ, 95%), Residuals, Line Adjustment (single line between two known heights, Directive G2 App. C), Matrix Diagnostics

### Adjustment engine (`core_logic/engine/least_squares.py`, `network_prep.py`)

- **Step 1** `merge_observations()`: repeated runs of a section averaged once (dH = (dH_fwd − dH_ret)/2), δ checked against k√L with L = one-direction length; merged weight n_runs/L.
- **Step 2** `approximate_heights()`: multi-source Dijkstra from fixed points (else any known height, else relative 0.000).
- `check_datum()`: raises `NetworkDatumError` when a connected group has no fixed point (no silent singular solutions).
- **Parametric**: L = Lb − L0 (L0 by direction: FROM fixed → −H, TO fixed → +H, both → H_to − H_from), X = N⁻¹U solved directly (linear model, no iterations), V = AX − L, σ₀² = VᵀPV/(n−u).
- **Conditional**: independent conditions from fundamental loops of a spanning forest + (n_fixed−1) BM paths per group; k = −M⁻¹w, v = P⁻¹Bᵀk.
- Verified against "Condition Adjustment_BvW.pdf" example 1 (RFH-95/96/97 → A=121.344, B=117.573, C=110.190, D=102.764, σ₀=4.512) in `core_logic/tests/test_adjustment.py`.

### Summary-file import (`core_logic/parsers/fa0_parser.py`, `fa1_parser.py`, `rez_parser.py`)

`parser.parse_many(path)` returns one `LevelingLine` per row (`is_summary=True`, setup count kept with evenly split placeholder setups); known heights in `parser.benchmarks` → `process_geodetic_data()["file_benchmarks"]` → plugin `_file_benchmarks` (persisted in `lv_meta`). Summary files are detected by extension before content sniffing.

### Position estimation (`core_logic/gis/topo_estimator.py`)

One position per point for the whole network. `_network_inconsistent_points()` lists points drawn at more than one place; `_repair_split_points()` redraws a project opened with such points (saved by an older version) when the DB is configured, else logs a warning pointing to Project → Redraw Network.


One multi-source Dijkstra on measured line lengths (`_nearest_anchors`): every unknown point keeps its nearest anchor and the nearest anchor at a different position; paths never pass through another anchor. Unknown points (also chains PKT1→PKT2) are placed between the two anchors at r = d1/(d1+d2), or at the path length from a single anchor. No radius limit. O(E log V) regardless of the anchor count.

### Load pipeline & performance (`geo_level_plugin._process_files`)

1. `process_geodetic_data(..., parse_only=True)` — parse only; `result["parsed"]` is a pickle snapshot of the pristine lines.
2. `_check_point_resolution` — `get_candidates_batch` (`prefetch` = one SQL per 500 names over all 6 name-key expressions + one `unnest`/`ST_DWithin` twin query), `resolve_network`, dialog rounds. `search_fn` = `db_mgr.search()` (number-only query matches `mispar_nekuda`, never the glued `mispar||ot` form).
3. `process_geodetic_data(..., preparsed=parsed)` — full run on the snapshot (taken over, not copied) with verified names.
4. Inside `_frozen_canvas(iface)`: line layer **from ALL `self._lines`** (files added to an open project redraw the whole network: drawing only the new batch estimated each PKT from that batch alone, so one PKT ended up at several places), point layer **redrawn from the builder's coordinates** (`QGISLineLayerBuilder.resolved_coords` / `estimated_ids` → `_align_points_to_network`, EPSG:2039, so markers sit exactly where the lines meet), `_sync_map_statuses` (edits only changed features), `_persist_to_gpkg`; one canvas refresh at the end.

`BenchmarkDBManager` keeps ONE psycopg2 connection (`_shared_connection`, autocommit) and per-session caches (`_query_cache`, `_twin_cache`, control-layer index `_layer_index`); `clear_session_cache()` resets all of them. `seed_from_qgis_layer` indexes the `נקודות בקרה` layer once (attributes only) and fetches geometry by feature id. Never add per-point SQL in loops — use `prefetch` / `prefetch_twins`.

### `GeoLevelReporter` (`geo_level_reporter.py`)

Constructor: `GeoLevelReporter(result: AdjustmentResult, fixed_points: dict, project_info: dict = None)`

`project_info` keys: `company`, `surveyor`, `project_name`, `class`

`generate_pdf(output_path)` — uses `QPrinter(HighResolution)` + `QTextDocument` + `QTextCursor`. Zero external dependencies.

PDF sections:
1. Header — bilingual title, company/surveyor meta, compliance text (`Directive ג2 (2021)`), navy rule
2. Network Statistics — 2-col table: σ₀², σ₀, DoF, iterations, K, total dist, fixed/adjusted counts
3. Adjusted Heights — 5-col table with navy header; fixed rows light-blue; correction `—` for unknowns
4. Observation Residuals — 2-col table; >5 mm residuals highlighted orange
5. Digital Stamp — `[GeoLevel-LSA-Verified-YYYY]` + signature line

BiDi: `_detect_bidi()` scans point IDs for Hebrew chars (U+05D0–U+05EA); if found, sets `QTextOption(Qt.RightToLeft)` on the document.

### `GeoLevelSettingsDialog` (`geo_level_settings_dialog.py`)

6×6 editable `QTableWidget` for H1-H6 parameters: k, Max Sight, Method, Max Line (∞ for None), Imbalance.

On Save: validates inputs → patches live `CLASS_REGISTRY_BY_NAME` in-memory → calls `mgr.update_class_parameters` per class → `accept()`.

Reset to Defaults: calls `mgr.reset_to_defaults()` + `importlib.reload(israel_survey_regulations)` → reloads table.

---

## Model Field Names (Critical — avoid wrong names)

### `StationSetup`
- `backsight_reading` (not `backsight_h`)
- `foresight_reading` (not `foresight_h`)
- `distance_back`, `distance_fore` (not `distance_m`)
- `setup_number`, `from_point`, `to_point`

### `LevelingLine`
- `start_point`, `end_point`, `filename`
- `total_distance` (metres), `total_height_diff`
- `setups: List[StationSetup]`
- `status: LineStatus` (enum — use `.value` for string)
- `num_setups` (property = `len(setups)`)

### `AdjustmentResult`
- `adjusted_heights: Dict[str, float]`
- `mse_heights: Dict[str, float]`
- `mse_unit_weight: float` (metres — multiply by 1000 for mm)
- `residuals: Dict[str, float]` (already in mm)
- `k_coefficient: float`
- `total_distance_km: float`
- `iteration: int`

### `ClassParameters` (in `CLASS_REGISTRY_BY_NAME`)
- `tolerance_coefficient` (not `k`)
- `required_method` (not `method_required`)
- `max_sight_distance_geometric_m`
- `max_line_length_km` (None = unlimited)
- `max_cumulative_distance_imbalance_m`

---

## Important Patterns

- Validation is per line: `core_logic.validators.validate_lines(lines, project_class)` uses `line.leveling_class` (None = project class); the plugin's `_LineClassValidator` wraps it. Dock emits `project_class_changed` and `line_settings_changed(idx, 'leveling_class'|'method', value)`; lv_lines stores `leveling_class`, `bf_diff`, `year_month`, `source_file`.
- `CLASS_REGISTRY_BY_NAME` — use this dict (not `ALL_CLASSES` which doesn't exist). Keys: `["H1","H2","H3","H4","H5","H6"]`.
- `create_parser(filename)` — auto-detects Trimble/Leica format from file content.
- Hebrew encoding (cp1255) is the default for both reading input files and writing exports. Fallback chain: cp1255 → UTF-8 → Latin-1.
- Tolerance formula: `T = k × √(distance_km)` where k varies by class (3 mm for H1 to 60 mm for H6).
- User settings persist to `~/.geodetic_tool/settings.json` and survive between sessions.
- `filename` attribute is present on GeoJSON line features — required for `_sync_dock_to_map`.
- **GeoPackage-first state model** (`geo_level_gpkg.py`, schema 2): the project `.gpkg` (default `<output_dir>/geo_level_results.gpkg`) is the authoritative project state — `geo_lines`/`geo_points` map layers plus `lv_lines` (full `LevelingLine` + JSON `validation`), `lv_setups`, `lv_meta` (`leveling_class`, `point_overrides`, `point_origin`, `pid_remap`, `resolved_points` = exact DB record per point / None = estimated, `dat_files`, `output_dir`, `schema_version`). Load Project opens the `.gpkg` (an old `.glp` is still read once and converted); no DAT file is parsed and no DB query runs. Statuses/validation are restored exactly as saved ("saved status wins"; schema-1 files are re-validated then forced back to the saved status). In-memory edits (override/use/direction toggles, class/method, Validate All, point exclusion, class settings, Apply to Map) autosave to the lv_* tables via `_autosave_gpkg`, adding files rewrites the GPKG execution tables. Save As `.gpkg` = `_persist_to_gpkg(target=path)` (project continues in the new file); a `.gpkg` (or an old `.glp`) dropped on the list or picked in Open / Load opens the project; Edit Point rewrites the whole GPKG via `_rebuild_map_layers` → `_persist_to_gpkg`. lv_meta is untrusted input: always pass it through `gp.sanitize_meta()`.
- **Project name & folder** (`core_logic/project_naming.py`): `<Description>_DD_MM_YYYY_H_MM`, description = first file's header title (parsers set `parser.title`; `process_geodetic_data` returns `file_titles`) else the file stem; sanitized for Windows. On the first load of a new project `_start_project_folder` names it and creates `<chosen parent>/<name>/` (`project_folder`, never nested twice); `_project_dir` = `_last_output_dir` = that folder, so GeoJSON/REZ, `<name>.gpkg`, LSA exports, Export Results and Excel all land there; `<name>.log` is `ProjectLogFile` (fed by LogHub + `dock.log_written`). Opening a `.gpkg` takes name and folder from it. `_export_project_zip` → `zip_folder`. lv_meta also stores `measure_method`.
- **Double runs**: `network_prep.analyze_double_runs(lines, project_class)` (Directive G2 App. C) groups used lines by section, first run = forward, δ = ΔH_fwd + ΔH_ret (spread for >2 runs) vs k·√L (L one direction = mean length, class = `line.leveling_class` or project), mean = (ΔH_fwd − ΔH_ret)/2; built on `merge_observations` so it equals LSA Step 1. `tolerance_mm` reads k from the live `CLASS_REGISTRY` (Class Parameters edits apply). Tested against the App. C worked example in `core_logic/tests/test_double_runs.py`.
- `.glp` (old JSON pointer `{version, class, output_dir, gpkg, files[], point_overrides}`) is **no longer written**. `_open_legacy_glp` still reads one: its GPKG is opened, else `files[]` are re-parsed into a new `<name>.gpkg`; the `.glp` is left untouched. Create Joint Project reads `.gpkg` projects (`lv_meta.dat_files`) or old `.glp` files and loads their files into the open project.
- Live registry patching: `GeoLevelSettingsDialog` patches `CLASS_REGISTRY_BY_NAME` objects in-memory so validators immediately use new k values without QGIS restart.
- Validation re-run after settings change: plugin re-runs `BatchValidator` and calls `dock.load_lines` to refresh dock list colours.
- `select_line_by_filename` / `select_row` block signals during programmatic selection to avoid re-triggering zoom.
- **Point-name translation** (`core_logic/engine/point_normalizer.py`): field `1111B` searches `1111B`, `1111ב` first; `fallback_candidates` (`1111BT`) are queried only when no primary form exists (`get_candidates_batch`). `name_rank` orders candidates exact → Hebrew translation → BT → others (twins / partial search) and is part of `score_candidates` ranking (after topology, before distance).
- **Point Verification dialog**: every column `Interactive` (widths saved in QSettings `GeoLevelGravi/point_dialog_widths`); 📍 next to Manual Name Override opens `ManualPointDialog` (name, E/N ITM, optional H) → a `BenchmarkRecord` with `hearot == MANUAL_REMARK` / locality `קואורדינטה ידנית`, handled as Use Selected Match and persisted in point_overrides like a DB pick (works for PKT rows too).
- **Network Adjustment (LSA) Consolidation** (v1.1 November 2026): The legacy standard LSA implementation has been completely removed in favor of the unified Enhanced LSA engine (`GeoLevelEnhancedLSADialog`). All UI triggers (menu, dock buttons, signals) now route to a single `_run_lsa()` method that launches the Enhanced LSA dialog. The Enhanced LSA engine supports both Parametric (Ax+L) and Conditional (Bv+W) adjustment methods with automatic method selection, database integration, and comprehensive results display (adjusted heights, residuals, matrix diagnostics). Users no longer see separate "Network Adjustment (LSA)" and "Network Adjustment (Enhanced)" options — only the unified "Network Adjustment (LSA)" entry point, which opens the full-featured Enhanced LSA dialog.

---

## Dependencies

### QGIS plugin
- `psycopg2` — benchmark DB (bundled with OSGeo4W QGIS); no scipy needed
- All Qt/PyQGIS dependencies bundled with QGIS/OSGeo4W
- `QPrinter`, `QTextDocument` — used for PDF generation (no external libs needed)
- `numpy` — used by `LeastSquaresAdjuster`

---

## Deploy Workflow

Run `deploy.bat` from the repo root (Windows). It uses `robocopy /MIR` from `GeoLevelQGIS/` into `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\GeoLevelQGIS`, excluding `__pycache__` and `tests`. Restart QGIS (or Plugin Reloader) afterwards.

Sanity check in QGIS Python Console (`Ctrl+Alt+P`):
```python
import GeoLevelQGIS
print("Plugin found:", GeoLevelQGIS.__file__)
```
