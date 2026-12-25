# Performance Lab — Academy-to-Elite Load, Testing & Maturation Platform Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade Performance Lab from an in-memory testing tool into a local-first SQLite Club Performance & Physical Readiness platform covering Youth Academy (`U-13`–`U-21`) through Elite First Team testing, growth/maturation, training load/ACWR, wellness, bilateral asymmetry, injury/availability monitoring, real open-data samples (SoccerMon CC BY 4.0), and IDP/FASE Lab exports.

**Architecture:** Preserve the existing `core/statistics.py`, `reports/model.py`, `reports/exporters.py`, `video_studio/`, `sample.csv`, and `demo_exports/` intact while adding stdlib `sqlite3` persistence (`core/storage.py`), a gapless workload/wellness/availability engine (`core/workload.py`), an evidence-based youth growth/maturation & battery engine (`core/academy.py`), reproducible CC BY 4.0 real open-data sample ETL (`scripts/build_real_samples.py` + `core/samples.py`), IDP PDF / Batch ZIP / FASE Lab CSV exporters (`reports/idp.py`), and grouped Streamlit UI hubs (`ui/workload.py`, `ui/academy.py`, extended `ui/operations.py`, `ui/admin.py`, `app.py`).

**Tech Stack:** Python 3.11–3.14, stdlib `sqlite3`, Streamlit 1.68, pandas 3.1, Plotly 7.2, ReportLab 5.1, openpyxl 3.1, python-docx 1.2, python-pptx 1.0, Pillow 13.0, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-academy-elite-load-platform-design.md`

## Global Constraints

- Python 3.11–3.14 on Windows (primary local environment) and Linux (GitHub Actions CI).
- Zero new runtime third-party packages; use Python stdlib `sqlite3` for local persistence.
- Zero non-loopback network calls during Streamlit runtime (`127.0.0.1`, telemetry disabled in `.streamlit/config.toml`). External open-data fetching runs only in CLI `scripts/build_real_samples.py`.
- Preserve `sample.csv`, `demo_exports/`, and all 60 existing unit/statistics/export/video tests unmodified; extend `tests/test_application.py` to test both the new `real_sample` default and explicit `Legacy Fictional Demo`.
- Never fabricate values inside real open-data samples; never commit real athlete databases (`data/workspaces/` gitignored).
- Never claim ACWR, wellness z-scores, or growth-spurt flags predict injury or constitute medical diagnosis; always display explicit descriptive caveats and protocol-confirmation guards.
- Never leak raw `dob`, `sex`, `father_height_cm`, `mother_height_cm`, or `notes` into any report, IDP PDF, Batch ZIP, or FASE Lab bridge CSV.

## Review Focus

1. **Undated static stature (`athletes.height_cm` without `anthro_measured_date`):** Maturation calculations must return `None` with an explicit guidance note instead of silently pairing stale stature with `date.today()` (tested in Task 4).
2. **GPS-only session with NULL `sRPE` + injured athlete with 14 consecutive missed days:** Missing `sRPE` on a logged GPS session must be tracked in `missing_metric_days` and not coerced to `0.0`, while genuine rest/rehab days up to squad `as_of` decay chronic load normally (tested in Task 3).
3. **Zero-variance 7-day load (rest week or constant daily AU):** Foster Monotony and Strain must return `None` rather than raising `ZeroDivisionError` or returning `inf` (tested in Task 3).
4. **Duplicate Load CSV re-upload vs separate GPS enrichment:** Re-uploading identical `(obs_date, athlete_id, session_type, session_label)` rejects duplicates by default without doubling daily `sRPE`; enabling `merge_gps=True` enriches external GPS fields while preserving `srpe_au` (tested in Tasks 1 & 2).
5. **Privacy & spreadsheet formula safety in IDP PDF / Batch ZIP / FASE Lab CSV:** Raw `dob`, `sex`, parental heights, and `notes` never appear in exported bytes; formula-like names (`=CMD`) are stored as literal strings in `squad_summary.xlsx`; FASE Lab bridge defaults `player_name` to `athlete_id` (tested in Task 6).

---

## File Structure Map

- **Modify:** `.gitignore` — ignore `/data/workspaces/`.
- **Modify:** `core/catalog.py` — extend `Athlete` and `Preferences`, add `Squad`, `TestingWindow`, `TestBattery`, `BilateralPair`, `LoadThresholds`, and `Sitting Height (cm)` + bilateral starter definitions.
- **Modify:** `core/data.py` — add `LoadEntry`, `WellnessEntry`, `AvailabilityEntry`, `InjuryEpisode`; extend `Workspace` with new collections, `mode`, `db_path`, `sample_provenance`, guarded upsert/protocol-preserve helpers; add Roster/Load/Wellness CSV validators & exporters; upgrade JSON snapshots to `schema_version = 2` (reading `v1` and `v2`).
- **Create:** `core/storage.py` — stdlib `sqlite3` local workspace store (14-table schema, WAL mode, preset seeding, atomic save/load, slug validation).
- **Create:** `core/workload.py` — gapless daily load aggregation, coupled EWMA ACWR (Williams 2017), uncoupled ACWR (Lolli 2019), Foster Monotony/Strain, week-to-week delta, wellness 28-day intra-individual z-scores, exception-based daily availability + injury-episode derivation, longitudinal bilateral LSI series.
- **Create:** `core/academy.py` — decimal age, RAE Q1–Q4, Moore (2015) & Mirwald (2002) PHV, Khamis–Roche (1994) `%PAH`, longitudinal dated maturation, growth velocity (`>= 60d`, `>= 7.5 cm/yr` flag), battery completion matrix, academy-to-elite pathway benchmarks.
- **Create:** `scripts/build_real_samples.py` — reproducible CLI ETL extracting SoccerMon (CC BY 4.0, Zenodo `10033832`) + public open physical data into `data/samples/`.
- **Create:** `core/samples.py` — read-only loader for `data/samples/` (`load_real_sample_workspace()`).
- **Create:** `reports/idp.py` — 1-page ReportLab A4 Player IDP PDF, Squad Batch ZIP (`<id>_IDP.pdf` + `squad_summary.xlsx`), and FASE Lab Coach Lab CSV bridge.
- **Create:** `ui/workload.py` — Load, ACWR, Wellness, Bilateral Asymmetry, and Availability/Injury/RTP hub.
- **Create:** `ui/academy.py` — Adaptive Academy/Elite Growth & Maturation, Bio-Banding/RAE, Testing Batteries, and Pathway hub.
- **Modify:** `styles/lab.css` — sidebar nav icon rules for `/workload` and `/academy`.
- **Modify:** `ui/common.py` — add Squad/Tier filter to `shared_filters(w)` while preserving all existing `global_*` keys; add `persist_if_local(w)` helper.
- **Modify:** `ui/operations.py` — extend `athletes_page` (squads, maturation fields, bulk roster CSV), `testing_page` (Station Batch Entry Grid with protocol & overwrite guards), and `data_page` (SQLite Workspace Manager, Load/Wellness CSV import with GPS merge).
- **Modify:** `ui/admin.py` — extend `settings` (Squads, Windows/Batteries, Bilateral Pairs, Load Thresholds) and `reports_page` (IDP PDF, Squad Batch ZIP, FASE Lab CSV bridge).
- **Modify:** `ui/analytics.py` — add squad/tier awareness and optional battery/pathway callouts on `Overview` and `Team Monitoring`.
- **Modify:** `app.py` — grouped `st.navigation`, default `real_sample` launch, preserved `create_workspace(demo=True/False)`, sidebar mode badges.
- **Modify:** `tests/test_application.py` — verify both default `real_sample` launch and explicit `Legacy Fictional Demo` contract.
- **Modify:** `README.md` — document Academy-to-Elite features, SQLite local storage, SoccerMon CC BY 4.0 attribution, and FASE Lab bridge.

---

### Task 1: Extended Domain Models, Catalog Additions & CSV / Snapshot v2 Validation

**Files:**
- Modify: `core/catalog.py`
- Modify: `core/data.py`
- Test: `tests/test_domain_and_csv.py`

**Interfaces:**
- Consumes: Existing `TestDefinition`, `Athlete`, `Preferences`, `Result`, `Workspace`, `validate_csv`, `workspace_to_json`, `workspace_from_json`.
- Produces:
  - `core.catalog`: `SQUAD_TIERS = ('Academy', 'Elite')`, `SESSION_TYPES = ('Training', 'Match', 'Gym/S&C', 'Rehab', 'Recovery')`, `AVAILABILITY_STATUSES = ('Available', 'Modified', 'Unavailable - Injury', 'Unavailable - Illness/Other')`, `BODY_REGIONS`, `INJURY_SIDES`, `INJURY_MECHANISMS`, `Squad(squad_id, name, tier, sport, pathway_order)`, `TestingWindow(window_id, name, start_date, end_date, notes)`, `TestBattery(battery_id, name, squad_id, sport, tests: tuple[tuple[str, str], ...])`, `BilateralPair(pair_id, label, left_test, right_test, unit, review_threshold_pct=15.0)`, `LoadThresholds(acwr_high=1.50, acwr_elevated=1.30, acwr_low=0.80, wow_ramp_pct=20.0, monotony_high=2.0, wellness_z_drop=-1.5, growth_spurt_cm_yr=7.5)`, extended `Athlete(..., squad_id='', sitting_height_cm=None, anthro_measured_date=None, father_height_cm=None, mother_height_cm=None)`, extended `Preferences(..., load_thresholds=LoadThresholds())`.
  - `core.data`: `LoadEntry`, `WellnessEntry`, `AvailabilityEntry`, `InjuryEpisode`, `Workspace(..., squads, windows, batteries, bilateral_pairs, load_entries, wellness_entries, availability_entries, injury_episodes, mode='memory', db_path=None, sample_provenance=None)`, `Workspace.add(records, replace=None, preserve_confirmed=False)`, `Workspace.upsert_observations(records, overwrite=False, preserve_confirmed=False)`, `Workspace.add_load_entries(entries, merge_gps=False)`, `validate_roster_csv(data, filename='roster.csv')`, `validate_load_csv(data, existing_keys=(), filename='load.csv', merge_gps=False)`, `validate_wellness_csv(data, existing_keys=(), filename='wellness.csv')`, `roster_csv_bytes(athletes)`, `load_csv_bytes(entries)`, `wellness_csv_bytes(entries)`, `SNAPSHOT_VERSION = 2` with `workspace_from_json` supporting both v1 and v2.

- [ ] **Step 1: Write the failing test in `tests/test_domain_and_csv.py`**

```python
from datetime import date
import json
import pytest

from core.catalog import Athlete, BilateralPair, Squad, starter_catalog
from core.data import (
    AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry, Workspace,
    load_csv_bytes, roster_csv_bytes, validate_load_csv, validate_roster_csv,
    validate_wellness_csv, wellness_csv_bytes, workspace_from_json, workspace_to_json,
)


def test_starter_catalog_has_sitting_height_and_bilateral_templates():
    cat = starter_catalog()
    assert ('Sitting Height', 'cm') in cat
    assert ('NordBord Hamstring Left', 'N') in cat
    assert ('NordBord Hamstring Right', 'N') in cat


def test_load_csv_rejects_duplicates_and_supports_gps_merge():
    raw = (
        'date,athlete_id,session_type,session_label,duration_min,rpe,total_distance_m,hsr_distance_m,sprint_distance_m\n'
        '2026-10-01,ATH-01,Training,AM,60,7,,,\n'
        '2026-10-01,ATH-01,Training,AM,60,7,,,\n'
    ).encode()
    res = validate_load_csv(raw)
    assert res.rejected == 2 and not res.valid

    w = Workspace()
    e1 = LoadEntry(date(2026, 10, 1), 'ATH-01', 'Training', 'AM', duration_min=60.0, rpe=7.0, srpe_au=420.0)
    w.add_load_entries([e1])
    gps = LoadEntry(date(2026, 10, 1), 'ATH-01', 'Training', 'AM', total_distance_m=6400.0, hsr_distance_m=520.0)
    with pytest.raises(ValueError, match='Duplicate'):
        w.add_load_entries([gps], merge_gps=False)
    w.add_load_entries([gps], merge_gps=True)
    merged = w.load_entries[(date(2026, 10, 1), 'ATH-01', 'Training', 'AM')]
    assert merged.srpe_au == 420.0 and merged.total_distance_m == 6400.0 and merged.hsr_distance_m == 520.0


def test_roster_and_wellness_csv_validation_and_roundtrip():
    roster_raw = (
        'athlete_id,name,sport,team,squad_id,position,dob,sex,height_cm,sitting_height_cm,anthro_measured_date,body_mass_kg,father_height_cm,mother_height_cm,notes\n'
        'U15-01,Budi,Football,U-15,u15,CM,2012-03-14,M,164.5,84.0,2026-09-01,53.2,174.0,161.0,Academy\n'
    ).encode()
    r = validate_roster_csv(roster_raw)
    assert len(r.valid) == 1 and r.rejected == 0
    assert r.valid[0].sitting_height_cm == 84.0 and r.valid[0].anthro_measured_date == date(2026, 9, 1)
    assert validate_roster_csv(roster_csv_bytes(r.valid)).valid == r.valid

    well_raw = (
        'date,athlete_id,sleep_quality,fatigue,soreness,stress,mood,sleep_hours,readiness_1_10,notes\n'
        '2026-10-01,U15-01,4,4,3,5,4,8.5,8,Good\n'
        '2026-10-02,U15-01,6,4,3,5,4,8.0,8,Out of range\n'
    ).encode()
    wr = validate_wellness_csv(well_raw)
    assert len(wr.valid) == 1 and wr.rejected == 1
    assert validate_wellness_csv(wellness_csv_bytes(wr.valid)).valid == wr.valid


def test_upsert_observations_guards_overwrite_and_protocol_confirmation():
    w = Workspace()
    key = ('Countermovement Jump', 'cm')
    w.catalog[key] = w.catalog[key].__class__(**{**w.catalog[key].__dict__, 'protocol': 'Force plate v1'})
    r1 = Result(date(2026, 10, 1), 'ATH-01', 'Countermovement Jump', 38.0, 'cm')
    w.add([r1])
    w.confirmed.add(key)
    r2 = Result(date(2026, 10, 1), 'ATH-01', 'Countermovement Jump', 39.2, 'cm')
    with pytest.raises(ValueError, match='Overwrite'):
        w.upsert_observations([r2], overwrite=False)
    w.upsert_observations([r2], overwrite=True, preserve_confirmed=True)
    assert w.rows[r1.key].value == 39.2 and key in w.confirmed
    w.upsert_observations([Result(date(2026, 10, 8), 'ATH-01', 'Countermovement Jump', 40.0, 'cm')],
                          overwrite=False, preserve_confirmed=False)
    assert key not in w.confirmed


def test_snapshot_v2_roundtrip_and_v1_backward_compatibility():
    w = Workspace()
    w.squads['u17'] = Squad('u17', 'U-17', 'Academy', 'Football', 3)
    w.athletes['A1'] = Athlete('A1', name='Player One', sport='Football', team='U-17', squad_id='u17',
                               dob=date(2010, 5, 10), sex='M', sitting_height_cm=88.0)
    w.bilateral_pairs['nb'] = BilateralPair('nb', 'NordBord Hamstring', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0)
    w.add_load_entries([LoadEntry(date(2026, 10, 1), 'A1', 'Training', 'Main', 75.0, 6.0, 450.0)])
    w.wellness_entries[(date(2026, 10, 1), 'A1')] = WellnessEntry(date(2026, 10, 1), 'A1', 4.0, 4.0, 4.0, 4.0, 5.0, 8.0, 8.0)
    w.availability_entries[(date(2026, 10, 1), 'A1')] = AvailabilityEntry(date(2026, 10, 1), 'A1', 'Available')
    w.injury_episodes['EP1'] = InjuryEpisode('EP1', 'A1', date(2026, 9, 10), date(2026, 9, 20), date(2026, 9, 28),
                                             'Hamstring', 'Right', 'Non-Contact', 'Match', True, 'Cleared')
    restored = workspace_from_json(workspace_to_json(w))
    assert restored.squads['u17'].tier == 'Academy'
    assert len(restored.load_entries) == 1 and len(restored.wellness_entries) == 1
    assert restored.injury_episodes['EP1'].rtp_date == date(2026, 9, 28)

    v1 = json.dumps({'schema_version': 1, 'catalog': [], 'athletes': [], 'observations': [], 'confirmed': []}).encode()
    w_v1 = workspace_from_json(v1)
    assert isinstance(w_v1, Workspace) and not w_v1.rows
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_domain_and_csv.py -v`
Expected: FAIL with `ImportError` on missing domain types and functions.

- [ ] **Step 3: Implement extended models in `core/catalog.py` and CSV/snapshot v2 + workspace mutations in `core/data.py`**

Implement the exact dataclasses, constants, catalog additions (`Sitting Height` cm, `NordBord Hamstring Left/Right` N, `Single-Leg CMJ Left/Right` cm, `Adductor Squeeze Left/Right` N), strict CSV parsers/exporters (checking UTF-8, 2 MB limit, numeric bounds: `rpe` in `0..10`, `duration_min > 0`, wellness subscales in `1..5`, `sleep_hours` in `0..24`, `readiness_1_10` in `1..10`, safe labels against spreadsheet formulas), `upsert_observations`, `add_load_entries` (keyed by `(obs_date, athlete_id, session_type, session_label)` with `merge_gps` enriching non-null external GPS columns without overwriting existing `srpe_au`), and `SNAPSHOT_VERSION = 2` (accepting `schema_version in (1, 2)`). Keep `Athlete.team` synced with `Squad.name` whenever `squad_id` matches a squad.

- [ ] **Step 4: Run new and existing tests**

Run: `python -m pytest tests/test_domain_and_csv.py tests/test_data.py tests/test_statistics.py -v`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- core/catalog.py core/data.py tests/test_domain_and_csv.py
git commit -m "feat(core): add academy-to-elite domain models, CSV validators, and snapshot v2"
```

---

### Task 2: Local-First SQLite Storage Engine & Club Starter Presets

**Files:**
- Modify: `.gitignore`
- Create: `core/storage.py`
- Test: `tests/test_storage.py`

**Interfaces:**
- Consumes: `core.catalog` (`Athlete`, `BilateralPair`, `LoadThresholds`, `Preferences`, `Squad`, `TestBattery`, `TestDefinition`, `TestingWindow`), `core.data` (`AvailabilityEntry`, `InjuryEpisode`, `LoadEntry`, `Result`, `WellnessEntry`, `Workspace`).
- Produces:
  - `core.storage`:
    - `DEFAULT_WORKSPACES_DIR: Path` (`ROOT / 'data' / 'workspaces'`)
    - `PRESETS = ('football_academy_elite', 'multisport_blank')`
    - `sanitize_slug(name: str) -> str`
    - `list_workspaces(root: Path = DEFAULT_WORKSPACES_DIR) -> list[dict]` (`slug`, `path`, `brand`, `athletes`, `observations`, `load_entries`, `modified_iso`)
    - `create_local_workspace(name: str, preset: str = 'football_academy_elite', root: Path = DEFAULT_WORKSPACES_DIR) -> Workspace`
    - `save_workspace(workspace: Workspace, db_path: Path | None = None) -> Path`
    - `load_workspace(db_path: Path) -> Workspace`
    - `delete_workspace(db_path: Path) -> None`

- [ ] **Step 1: Write the failing test in `tests/test_storage.py`**

```python
from datetime import date
import pytest

from core.catalog import Athlete, TestingWindow, TestBattery
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry
from core.storage import (
    create_local_workspace, delete_workspace, list_workspaces,
    load_workspace, sanitize_slug, save_workspace,
)


def test_slug_sanitization_blocks_path_traversal():
    assert sanitize_slug('Persib Academy 2026!') == 'persib-academy-2026'
    with pytest.raises(ValueError):
        sanitize_slug('../evil')
    with pytest.raises(ValueError):
        sanitize_slug('   ')


def test_create_preset_save_and_reload_full_sqlite_workspace(tmp_path):
    w = create_local_workspace('Club Academy 2026', preset='football_academy_elite', root=tmp_path)
    assert w.mode == 'local_db' and w.db_path is not None
    assert {'U-13', 'U-15', 'U-17', 'U-19', 'U-21', 'First Team'} <= {s.name for s in w.squads.values()}
    assert w.squads['u15'].tier == 'Academy' and w.squads['first-team'].tier == 'Elite'
    assert len(w.batteries) >= 1 and len(w.bilateral_pairs) >= 1

    w.athletes['U15-01'] = Athlete('U15-01', name='Raka', sport='Football', team='U-15', squad_id='u15',
                                   position='CM', dob=date(2012, 2, 10), sex='M', father_height_cm=175.0, mother_height_cm=162.0)
    key = ('Countermovement Jump', 'cm')
    w.catalog[key] = w.catalog[key].__class__(**{**w.catalog[key].__dict__, 'protocol': 'Dual force plate v1', 'sem': 0.8, 'reliability_source': 'Club reliability 2026'})
    w.add([Result(date(2026, 9, 15), 'U15-01', 'Countermovement Jump', 34.5, 'cm')])
    w.confirmed.add(key)
    w.windows['pre-26'] = TestingWindow('pre-26', '2026 Pre-Season', date(2026, 9, 1), date(2026, 9, 30), 'Opening block')
    w.add_load_entries([LoadEntry(date(2026, 9, 15), 'U15-01', 'Training', 'Main', 70.0, 6.0, 420.0, total_distance_m=5800.0)])
    w.wellness_entries[(date(2026, 9, 15), 'U15-01')] = WellnessEntry(date(2026, 9, 15), 'U15-01', 4.0, 4.0, 4.0, 5.0, 4.0, 8.5, 8.0)
    w.availability_entries[(date(2026, 9, 15), 'U15-01')] = AvailabilityEntry(date(2026, 9, 15), 'U15-01', 'Available')
    w.injury_episodes['EP-1'] = InjuryEpisode('EP-1', 'U15-01', date(2026, 9, 20), None, None, 'Hamstring', 'Left', 'Non-Contact', 'Training', False, 'Tightness')

    saved = save_workspace(w)
    reloaded = load_workspace(saved)
    assert reloaded.mode == 'local_db' and reloaded.db_path == str(saved)
    assert reloaded.athletes['U15-01'].father_height_cm == 175.0
    assert key in reloaded.confirmed
    assert len(reloaded.rows) == 1 and len(reloaded.load_entries) == 1
    assert len(reloaded.wellness_entries) == 1 and len(reloaded.injury_episodes) == 1
    assert reloaded.windows['pre-26'].start_date == date(2026, 9, 1)

    listed = list_workspaces(tmp_path)
    assert len(listed) == 1 and listed[0]['observations'] == 1 and listed[0]['load_entries'] == 1
    delete_workspace(saved)
    assert list_workspaces(tmp_path) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_storage.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.storage'`.

- [ ] **Step 3: Add `/data/workspaces/` to `.gitignore` and implement `core/storage.py`**

Implement the exact 14-table schema from Spec Section 5.2 using `sqlite3` with `PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;`. Wrap full workspace saves inside a single transaction (`with conn:`) replacing table state cleanly so deletes/edits never leave stale rows. For `'football_academy_elite'` preset, seed squads (`U-13`, `U-15`, `U-17`, `U-19`, `U-21` as `'Academy'`, `First Team` as `'Elite'`, `pathway_order` 1..6), two starter batteries (`Football Academy Standard Battery`, `Elite First Team Battery`), and two starter bilateral pairs (`NordBord Hamstring`, `Single-Leg CMJ`). Guard `sanitize_slug` against path separators, dots, or empty strings.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_storage.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- .gitignore core/storage.py tests/test_storage.py
git commit -m "feat(storage): add local-first SQLite workspace engine and club presets"
```

---

### Task 3: Training Load, Gapless EWMA/Uncoupled ACWR, Wellness & Availability Engine

**Files:**
- Create: `core/workload.py`
- Test: `tests/test_workload.py`

**Interfaces:**
- Consumes: `core.catalog` (`BilateralPair`, `LoadThresholds`), `core.data` (`AvailabilityEntry`, `InjuryEpisode`, `LoadEntry`, `Result`, `WellnessEntry`), `core.statistics` (`limb_symmetry_index`, `describe`).
- Produces:
  - `core.workload`:
    - `WORKLOAD_METHODOLOGY: tuple[str, ...]`
    - `DailyWorkloadPoint(obs_date, daily_load, sessions_count, missing_metric, ewma_acute, ewma_chronic, ewma_acwr, uncoupled_acwr, weekly_load, prev_weekly_load, wow_delta_au, wow_delta_pct, monotony, strain, warm_up, flags: tuple[str, ...])`
    - `WorkloadSummary(athlete_id, metric, as_of, series: tuple[DailyWorkloadPoint, ...], missing_metric_days: int, inactive_over_42d: bool, latest: DailyWorkloadPoint | None)`
    - `compute_workload_series(load_entries, athlete_id, *, metric='srpe_au', as_of=None, thresholds=None, open_injury_active=False) -> WorkloadSummary`
    - `WellnessZPoint(obs_date, subscale, value, prior_n, prior_mean, prior_sd, z_score, drop_flag)`
    - `compute_wellness_zscores(wellness_entries, athlete_id, *, window_days=28, min_prior=7, drop_threshold=-1.5) -> list[WellnessZPoint]`
    - `ResolvedAvailability(athlete_id, obs_date, status, source)` (`source` in `'explicit'`, `'derived_episode'`, `'assumed'`)
    - `resolve_daily_availability(roster_ids, target_date, availability_entries, injury_episodes) -> list[ResolvedAvailability]`
    - `squad_availability_summary(roster_ids, target_date, availability_entries, injury_episodes) -> dict` (`roster`, `available`, `explicit_available`, `assumed_available`, `modified`, `unavailable_injury`, `unavailable_other`, `availability_pct`, `rows`)
    - `injury_summary(episodes, *, as_of=None) -> dict` (`total`, `open_count`, `closed_count`, `total_days_lost`, `by_region`, `by_mechanism`, `rows`)
    - `BilateralPoint(obs_date, athlete_id, left_value, right_value, unit, lsi_pct, asymmetry_pct, signed_pct, dominant, review_flag, protocol_confirmed)`
    - `bilateral_asymmetry_series(rows, pair, *, left_confirmed=False, right_confirmed=False) -> list[BilateralPoint]`

- [ ] **Step 1: Write the failing test in `tests/test_workload.py`**

```python
from datetime import date, timedelta
import pytest

from core.catalog import BilateralPair, LoadThresholds
from core.data import AvailabilityEntry, InjuryEpisode, LoadEntry, Result, WellnessEntry
from core.workload import (
    bilateral_asymmetry_series, compute_wellness_zscores, compute_workload_series,
    injury_summary, resolve_daily_availability, squad_availability_summary,
)


def test_gapless_ewma_acwr_uncoupled_and_rehab_decay():
    start = date(2026, 8, 1)
    # 28 days of steady 400 AU training, followed by 14 days of zero logged sessions (rehab)
    entries = [LoadEntry(start + timedelta(days=i), 'A1', 'Training', 'Main', 60.0, 6.6667, 400.0) for i in range(28)]
    # Day 28 (index 27): steady state -> acute == chronic == 400 -> EWMA ACWR == 1.0, Uncoupled ACWR == 1.0
    steady = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=27))
    assert steady.latest is not None and not steady.latest.warm_up
    assert steady.latest.ewma_acwr == pytest.approx(1.0, abs=1e-4)
    assert steady.latest.uncoupled_acwr == pytest.approx(1.0, abs=1e-4)
    # Constant 7-day load -> zero SD -> monotony & strain must be None (Review Focus #3)
    assert steady.latest.monotony is None and steady.latest.strain is None

    # Extend as_of by 14 missed days (rehab decay, Review Focus #2)
    rehab = compute_workload_series(entries, 'A1', as_of=start + timedelta(days=41), open_injury_active=True)
    assert len(rehab.series) == 42
    assert rehab.latest.ewma_chronic < 400.0 and rehab.latest.ewma_acwr < 0.5
    assert not rehab.inactive_over_42d

    # Acute spike on day 29: 1200 AU -> elevated / high spike flag
    spike_entries = entries + [LoadEntry(start + timedelta(days=28), 'A1', 'Match', 'Main', 90.0, 9.0, 1200.0)]
    spike = compute_workload_series(spike_entries, 'A1', as_of=start + timedelta(days=28))
    assert spike.latest.ewma_acwr > 1.30 and any('Elevated' in f or 'Spike' in f for f in spike.latest.flags)


def test_gps_only_session_missing_srpe_not_coerced_to_zero():
    d0 = date(2026, 9, 1)
    entries = [
        LoadEntry(d0, 'A1', 'Training', 'Main', 60.0, 6.0, 360.0),
        LoadEntry(d0 + timedelta(days=1), 'A1', 'Training', 'GPS', total_distance_m=6200.0),  # srpe_au is None
    ]
    res = compute_workload_series(entries, 'A1', metric='srpe_au', as_of=d0 + timedelta(days=1))
    assert res.missing_metric_days == 1
    assert res.latest.missing_metric is True
    assert res.latest.ewma_acute == pytest.approx(360.0)


def test_wellness_intraindividual_zscore_excludes_current_day():
    start = date(2026, 9, 1)
    entries = []
    for i in range(10):
        sq = 4.0 if i % 2 == 0 else 5.0
        entries.append(WellnessEntry(start + timedelta(days=i), 'A1', sq, 4.0, 4.0, 4.0, 4.0))
    entries.append(WellnessEntry(start + timedelta(days=10), 'A1', 1.0, 4.0, 4.0, 4.0, 4.0))
    pts = [p for p in compute_wellness_zscores(entries, 'A1') if p.obs_date == start + timedelta(days=10) and p.subscale == 'sleep_quality']
    assert len(pts) == 1 and pts[0].prior_n == 10 and pts[0].z_score < -1.5 and pts[0].drop_flag


def test_exception_based_availability_and_episode_derivation():
    roster = ['A1', 'A2', 'A3', 'A4']
    episodes = [InjuryEpisode('E1', 'A2', date(2026, 9, 1), date(2026, 9, 10), date(2026, 9, 18), 'Hamstring', 'Right', 'Non-Contact', 'Match')]
    avail = [AvailabilityEntry(date(2026, 9, 5), 'A3', 'Modified', 'Load manage')]
    s1 = squad_availability_summary(roster, date(2026, 9, 5), avail, episodes)
    assert s1['available'] == 2 and s1['assumed_available'] == 2 and s1['unavailable_injury'] == 1 and s1['modified'] == 1
    assert s1['availability_pct'] == pytest.approx(50.0)
    # After RTT (Sep 12), A2 derives Modified unless manually overridden
    r2 = {x.athlete_id: x for x in resolve_daily_availability(roster, date(2026, 9, 12), [], episodes)}
    assert r2['A2'].status == 'Modified' and r2['A2'].source == 'derived_episode'
    inj = injury_summary(episodes, as_of=date(2026, 9, 20))
    assert inj['closed_count'] == 1 and inj['total_days_lost'] == 17


def test_longitudinal_bilateral_asymmetry_flags():
    pair = BilateralPair('nb', 'NordBord', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0)
    rows = [
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Left', 300.0, 'N'),
        Result(date(2026, 9, 1), 'A1', 'NordBord Hamstring Right', 375.0, 'N'),  # 20% asymmetry
    ]
    pts = bilateral_asymmetry_series(rows, pair, left_confirmed=True, right_confirmed=True)
    assert len(pts) == 1 and pts[0].asymmetry_pct == pytest.approx(20.0) and pts[0].review_flag and pts[0].protocol_confirmed
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_workload.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.workload'`.

- [ ] **Step 3: Implement `core/workload.py`**

Implement exact Williams et al. (2017) coupled EWMA (`λ_a = 2 / 8`, `λ_c = 2 / 29`, initialized at day 0 load), Lolli et al. (2019) uncoupled ACWR (`mean(t-6..t) / mean(t-27..t-7)` once `day_idx >= 27`), Foster Monotony (`mean / sample_sd`, returning `None` when `sd == 0` or `< 7` non-missing days) & Strain, missing-metric handling (when sessions exist on day `t` with all selected metric values `None`, do not coerce to `0.0`; carry prior EWMA forward and increment `missing_metric_days`), `inactive_over_42d` (true when trailing consecutive zero-load days `> 42` and `not open_injury_active`), intra-individual 28-day prior wellness z-scores (`min_prior = 7`), exception-based availability with episode derivation (`onset_date <= d < rtt_date` → `Unavailable - Injury`; `rtt_date <= d < rtp_date` → `Modified`; when `rtt_date is None`, `onset_date <= d < rtp_date` or `rtp_date is None` → `Unavailable - Injury`), and bilateral asymmetry pairing.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_workload.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- core/workload.py tests/test_workload.py
git commit -m "feat(workload): add gapless EWMA/uncoupled ACWR, wellness z-scores, availability, and bilateral LSI"
```

---

### Task 4: Academy Growth, Maturation, Bio-Banding, Batteries & Pathway Engine

**Files:**
- Create: `core/academy.py`
- Test: `tests/test_academy.py`

**Interfaces:**
- Consumes: `core.catalog` (`Athlete`, `Squad`, `TestBattery`, `TestingWindow`), `core.data` (`Result`), `core.statistics` (`describe`, `percentile`).
- Produces:
  - `core.academy`:
    - `ACADEMY_METHODOLOGY: tuple[str, ...]`
    - `MaturationPoint(obs_date, athlete_id, chronological_age, method, maturity_offset, aphv, pah_pct, predicted_adult_height_cm, bio_band, see_years, protocol_confirmed, notes)`
    - `GrowthVelocityPoint(start_date, end_date, days, delta_cm, cm_per_year, rapid_growth_flag, protocol_confirmed)`
    - `chronological_age(dob: date, ref_date: date) -> float | None`
    - `birth_quarter(dob: date | None) -> str | None` (`'Q1'`..`'Q4'`)
    - `rae_distribution(athletes: Iterable[Athlete]) -> dict[str, int]`
    - `moore_maturity_offset(age: float, height_cm: float, sex: str) -> tuple[float, float, float] | None` (`mo`, `aphv`, `see`)
    - `mirwald_maturity_offset(age: float, height_cm: float, sitting_height_cm: float, body_mass_kg: float, sex: str) -> tuple[float, float, float] | None` (`mo`, `aphv`, `see`)
    - `khamis_roche_pah(age: float, height_cm: float, body_mass_kg: float, father_height_cm: float, mother_height_cm: float, sex: str) -> tuple[float, float, str] | None` (`pah_pct`, `predicted_adult_cm`, `bio_band`)
    - `longitudinal_maturation_history(athlete: Athlete, observations: Iterable[Result], confirmed: set[tuple[str, str]]) -> list[MaturationPoint]`
    - `growth_velocity_series(height_observations: Iterable[Result], *, confirmed: bool = False, min_days: int = 60, spurt_threshold: float = 7.5) -> list[GrowthVelocityPoint]`
    - `battery_completion_matrix(squad_athletes: Sequence[Athlete], observations: Iterable[Result], battery: TestBattery, window: TestingWindow | None = None) -> dict` (`rows`, `required_tests`, `overall_pct`, `complete_athletes`, `total_athletes`)
    - `pathway_benchmarks(squads: Mapping[str, Squad], athletes: Mapping[str, Athlete], observations: Iterable[Result], series_key: tuple[str, str], confirmed: set[tuple[str, str]], direction: str = 'higher') -> list[dict]`

- [ ] **Step 1: Write the failing test in `tests/test_academy.py`**

```python
from datetime import date
import pytest

from core.academy import (
    battery_completion_matrix, birth_quarter, chronological_age,
    growth_velocity_series, khamis_roche_pah, longitudinal_maturation_history,
    mirwald_maturity_offset, moore_maturity_offset, pathway_benchmarks, rae_distribution,
)
from core.catalog import Athlete, Squad, TestBattery, TestingWindow
from core.data import Result


def test_moore_mirwald_and_khamis_roche_bounds_and_values():
    mo_boy = moore_maturity_offset(14.0, 165.0, 'M')
    assert mo_boy is not None and mo_boy[0] == pytest.approx(-7.999994 + 0.0036124 * 14.0 * 165.0, abs=1e-4)
    assert moore_maturity_offset(20.0, 180.0, 'M') is None  # outside 8-18 yrs
    assert moore_maturity_offset(14.0, 165.0, '') is None

    mw = mirwald_maturity_offset(14.0, 165.0, 85.0, 54.0, 'M')
    assert mw is not None and -2.0 < mw[0] < 2.0

    kr = khamis_roche_pah(14.0, 165.0, 54.0, 178.0, 165.0, 'M')
    assert kr is not None and 85.0 <= kr[0] <= 98.0 and kr[2] in ('Pre-PHV (<85% PAH)', 'Circa-PHV (85–95% PAH)', 'Post-PHV (>95% PAH)')
    assert khamis_roche_pah(18.5, 178.0, 70.0, 178.0, 165.0, 'M') is None


def test_undated_static_stature_is_never_paired_with_today():
    # Review Focus #1: static height_cm without anthro_measured_date must return []
    a = Athlete('U15-1', dob=date(2012, 3, 10), sex='M', height_cm=165.0, body_mass_kg=54.0)
    assert longitudinal_maturation_history(a, [], set()) == []

    # With dated Height observations, longitudinal history computes cleanly
    obs = [
        Result(date(2026, 3, 10), 'U15-1', 'Height', 162.0, 'cm'),
        Result(date(2026, 3, 10), 'U15-1', 'Body Mass', 51.0, 'kg'),
        Result(date(2026, 9, 10), 'U15-1', 'Height', 167.0, 'cm'),
        Result(date(2026, 9, 10), 'U15-1', 'Body Mass', 55.0, 'kg'),
    ]
    hist = longitudinal_maturation_history(a, obs, {('Height', 'cm')})
    assert len(hist) == 2 and hist[1].maturity_offset > hist[0].maturity_offset and hist[0].protocol_confirmed


def test_growth_velocity_min_interval_and_spurt_flag():
    short = [Result(date(2026, 9, 1), 'A1', 'Height', 160.0, 'cm'), Result(date(2026, 9, 25), 'A1', 'Height', 161.0, 'cm')]
    assert growth_velocity_series(short, confirmed=True) == []
    spurt = [Result(date(2026, 3, 1), 'A1', 'Height', 160.0, 'cm'), Result(date(2026, 9, 1), 'A1', 'Height', 165.0, 'cm')]
    vel = growth_velocity_series(spurt, confirmed=True)
    assert len(vel) == 1 and vel[0].cm_per_year > 9.0 and vel[0].rapid_growth_flag


def test_rae_battery_matrix_and_pathway_benchmarks():
    assert birth_quarter(date(2012, 2, 15)) == 'Q1' and birth_quarter(date(2012, 11, 1)) == 'Q4'
    squads = {'u15': Squad('u15', 'U-15', 'Academy', 'Football', 2), 'u17': Squad('u17', 'U-17', 'Academy', 'Football', 3)}
    athletes = {
        'A1': Athlete('A1', team='U-15', squad_id='u15', dob=date(2012, 1, 10)),
        'A2': Athlete('A2', team='U-15', squad_id='u15', dob=date(2012, 10, 10)),
        'B1': Athlete('B1', team='U-17', squad_id='u17', dob=date(2010, 2, 10)),
        'B2': Athlete('B2', team='U-17', squad_id='u17', dob=date(2010, 4, 10)),
    }
    assert rae_distribution(athletes.values())['Q1'] == 2
    obs = [
        Result(date(2026, 9, 10), 'A1', 'Countermovement Jump', 32.0, 'cm'),
        Result(date(2026, 9, 10), 'A1', '10 m Sprint', 1.95, 's'),
        Result(date(2026, 9, 10), 'A2', 'Countermovement Jump', 30.0, 'cm'),
        Result(date(2026, 9, 10), 'B1', 'Countermovement Jump', 39.0, 'cm'),
        Result(date(2026, 9, 10), 'B2', 'Countermovement Jump', 41.0, 'cm'),
    ]
    bat = TestBattery('b1', 'Academy Std', 'u15', 'Football', (('Countermovement Jump', 'cm'), ('10 m Sprint', 's')))
    win = TestingWindow('w1', 'Pre-Season', date(2026, 9, 1), date(2026, 9, 30))
    mat = battery_completion_matrix([athletes['A1'], athletes['A2']], obs, bat, win)
    assert mat['complete_athletes'] == 1 and mat['overall_pct'] == pytest.approx(75.0)
    pw = pathway_benchmarks(squads, athletes, obs, ('Countermovement Jump', 'cm'), {('Countermovement Jump', 'cm')})
    assert [row['squad'] for row in pw] == ['U-15', 'U-17'] and pw[1]['median'] > pw[0]['median']
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_academy.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.academy'`.

- [ ] **Step 3: Implement `core/academy.py`**

Implement:
- Moore et al. (2015) boys/girls height×age equations (`SEE` `0.54` / `0.52`), Mirwald et al. (2002) boys/girls equations (using `leg_length = height_cm - sitting_height_cm`, `weight_by_height_ratio = (body_mass_kg / height_cm) * 100`), and Khamis & Roche (1994) published half-year interpolated coefficient table (`4.0..17.5` yrs; `mid_parent_in = (father_in + mother_in) / 2`, converting cm↔in and kg↔lb internally to match the published imperial regression coefficients accurately!).
- Longitudinal maturation strictly from dated `Height` observations paired with nearest `Body Mass` and `Sitting Height` within `±14 days`, with fallback to `athlete.height_cm` ONLY when `athlete.anthro_measured_date` is present.
- Growth velocity (`>= 60 days`), RAE Q1–Q4, squad battery matrix, and ordered `pathway_benchmarks`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_academy.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- core/academy.py tests/test_academy.py
git commit -m "feat(academy): add growth, maturation (Moore/Mirwald/Khamis-Roche), batteries, and pathway engine"
```

---

### Task 5: Real Open-Data Sample ETL (`scripts/build_real_samples.py`) & Loader (`core/samples.py`)

**Files:**
- Create: `scripts/build_real_samples.py`
- Create: `core/samples.py`
- Create (generated by ETL): `data/samples/real_sample_workspace.json`, `data/samples/PROVENANCE.json`
- Test: `tests/test_real_samples.py`

**Interfaces:**
- Consumes: `core.data` (`workspace_to_json`, `workspace_from_json`), `core.workload` (`compute_workload_series`, `compute_wellness_zscores`).
- Produces:
  - `scripts/build_real_samples.py`: CLI script downloading/extracting **SoccerMon (Zenodo record `10033832`, CC BY 4.0)** real elite football daily sRPE, subjective wellness, and injury logs (plus optional real SkillCorner A-League Men 2024/25 physical speed/distance tracking profiles if local or public file is supplied) into compact `data/samples/real_sample_workspace.json` (`< 2 MB`) + `data/samples/PROVENANCE.json`.
  - `core.samples`: `SAMPLES_DIR`, `load_real_sample_workspace() -> Workspace`, `load_sample_provenance() -> dict`.

- [ ] **Step 1: Write the failing test in `tests/test_real_samples.py`**

```python
from pathlib import Path
from core.samples import load_real_sample_workspace, load_sample_provenance
from core.workload import compute_wellness_zscores, compute_workload_series


def test_real_sample_provenance_and_workspace_loads_genuine_open_data():
    prov = load_sample_provenance()
    assert prov['license'] and 'CC BY' in prov['license']
    assert prov['sources'] and any('SoccerMon' in s['name'] for s in prov['sources'])
    assert Path('data/samples/real_sample_workspace.json').stat().st_size < 2_000_000

    w = load_real_sample_workspace()
    assert w.mode == 'real_sample' and not w.demo
    assert len(w.load_entries) >= 300
    assert len(w.wellness_entries) >= 300
    # Zero fabricated DOBs or parental heights for SoccerMon anonymized players
    soccermon_athletes = [a for a in w.athletes.values() if a.athlete_id.startswith('SM-')]
    assert len(soccermon_athletes) >= 10
    assert all(a.dob is None and a.father_height_cm is None for a in soccermon_athletes)

    aid = soccermon_athletes[0].athlete_id
    wl = compute_workload_series(w.load_entries.values(), aid)
    assert wl.latest is not None and wl.latest.ewma_chronic is not None and wl.latest.ewma_chronic > 0
    wz = compute_wellness_zscores(w.wellness_entries.values(), aid)
    assert len(wz) > 0
    # Legacy sample.csv remains untouched (11 rows + header = 12 lines)
    assert len(Path('sample.csv').read_text(encoding='utf-8').splitlines()) == 12
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_real_samples.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'core.samples'`.

- [ ] **Step 3: Implement `scripts/build_real_samples.py`, run it to extract real SoccerMon (CC BY 4.0) + SkillCorner public physical data into `data/samples/`, and implement `core/samples.py`**

Query Zenodo API `https://zenodo.org/api/records/10033832` (requires network in CLI ETL run only; app runtime stays 100% offline!) to fetch SoccerMon's lightweight subjective CSV archive (PmSys `sRPE`, `duration`, `fatigue`, `mood`, `readiness`, `sleep_duration_h`, `sleep_quality`, `soreness`, `stress`, `injuries`), select a contiguous 16-week season window with the 16–20 highest-completeness real players from Team A (anonymized deterministically as `SM-A01..SM-A20`), map exact numeric values with zero fabrication, and optionally include verified real physical benchmarks from `C:\0-Project\01_Sports_Analytics\fadhil-performance-studio\public\data\skillcorner\aleague_2024_2025.json` (`Peak Sprint Velocity (PSV99)` km/h and `HSR Distance / 90` m in a clearly separated `A-League Men (SkillCorner Open Data)` squad with explicit protocol & CC BY 4.0 / SkillCorner Open Data attribution in `PROVENANCE.json`). Verify total `data/samples/real_sample_workspace.json` is compact (`< 2 MB`).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_real_samples.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- scripts/build_real_samples.py core/samples.py data/samples/real_sample_workspace.json data/samples/PROVENANCE.json tests/test_real_samples.py
git commit -m "feat(samples): add reproducible SoccerMon CC BY 4.0 and public open-data sample ETL and loader"
```

---

### Task 6: 1-Page Player IDP PDF, Squad Batch Export ZIP & FASE Lab Bridge

**Files:**
- Create: `reports/idp.py`
- Test: `tests/test_idp_and_bridge.py`

**Interfaces:**
- Consumes: `core.academy` (`longitudinal_maturation_history`, `growth_velocity_series`, `pathway_benchmarks`, `birth_quarter`), `core.workload` (`compute_workload_series`, `squad_availability_summary`, `bilateral_asymmetry_series`), `core.statistics` (`longitudinal`, `reliability`), `core.data` (`Workspace`).
- Produces:
  - `reports.idp`:
    - `build_idp_pdf(workspace, athlete_id, *, include_identity=False, include_maturation=True, include_workload=True, as_of=None) -> bytes`
    - `build_squad_batch_zip(workspace, squad_name, *, include_identity=False, include_maturation=True, include_workload=True, as_of=None) -> bytes`
    - `export_faselab_coach_lab_csv(workspace, *, athlete_ids=None, use_real_names=False) -> tuple[bytes, list[str]]`

- [ ] **Step 1: Write the failing test in `tests/test_idp_and_bridge.py`**

```python
from datetime import date, timedelta
from io import BytesIO
from zipfile import ZipFile
from openpyxl import load_workbook
from pypdf import PdfReader

from core.catalog import Athlete, BilateralPair, Squad
from core.data import LoadEntry, Result, Workspace
from reports.idp import build_idp_pdf, build_squad_batch_zip, export_faselab_coach_lab_csv


def _academy_workspace():
    w = Workspace()
    w.squads['u17'] = Squad('u17', 'U-17', 'Academy', 'Football', 3)
    w.athletes['U17-01'] = Athlete('U17-01', name='=2+2', sport='Football', team='U-17', squad_id='u17',
                                   position='CB', dob=date(2010, 2, 14), sex='M', father_height_cm=180.0,
                                   mother_height_cm=166.0, notes='PRIVATE_NOTE_NEVER_EXPORT')
    w.bilateral_pairs['nb'] = BilateralPair('nb', 'NordBord Hamstring', 'NordBord Hamstring Left', 'NordBord Hamstring Right', 'N', 15.0)
    for k in (('Height', 'cm'), ('Body Mass', 'kg'), ('Countermovement Jump', 'cm'), ('NordBord Hamstring Left', 'N'), ('NordBord Hamstring Right', 'N')):
        w.catalog[k] = w.catalog[k].__class__(**{**w.catalog[k].__dict__, 'protocol': 'Standard club v1'})
        w.confirmed.add(k)
    w.add([
        Result(date(2026, 6, 1), 'U17-01', 'Height', 171.0, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Height', 173.5, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Body Mass', 64.0, 'kg'),
        Result(date(2026, 6, 1), 'U17-01', 'Countermovement Jump', 35.0, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'Countermovement Jump', 37.5, 'cm'),
        Result(date(2026, 9, 1), 'U17-01', 'NordBord Hamstring Left', 310.0, 'N'),
        Result(date(2026, 9, 1), 'U17-01', 'NordBord Hamstring Right', 360.0, 'N'),
    ], preserve_confirmed=True)
    w.add_load_entries([LoadEntry(date(2026, 8, 5) + timedelta(days=i), 'U17-01', 'Training', 'Main', 60.0, 6.0, 360.0) for i in range(28)])
    return w


def test_idp_pdf_privacy_and_opt_out_toggles():
    w = _academy_workspace()
    pdf_bytes = build_idp_pdf(w, 'U17-01', include_identity=False, include_maturation=True, include_workload=True, as_of=date(2026, 9, 1))
    reader = PdfReader(BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert 'U17-01' in text and 'Countermovement Jump' in text and 'ACWR' in text
    # Review Focus #5: never leak raw DOB, parental heights, or notes
    assert '2010-02-14' not in text and 'PRIVATE_NOTE_NEVER_EXPORT' not in text and '180.0' not in text and '=2+2' not in text

    stripped = PdfReader(BytesIO(build_idp_pdf(w, 'U17-01', include_maturation=False, include_workload=False, as_of=date(2026, 9, 1)))).pages[0].extract_text()
    assert 'EWMA ACWR' not in stripped and 'Bio-Band' not in stripped


def test_squad_batch_zip_and_faselab_bridge_anonymization():
    w = _academy_workspace()
    zbytes = build_squad_batch_zip(w, 'U-17', include_identity=True, as_of=date(2026, 9, 1))
    with ZipFile(BytesIO(zbytes)) as zf:
        names = zf.namelist()
        assert 'U17-01_IDP.pdf' in names and 'squad_summary.xlsx' in names
        wb = load_workbook(BytesIO(zf.read('squad_summary.xlsx')))
        assert all('PRIVATE_NOTE_NEVER_EXPORT' not in str(v) for sh in wb for row in sh.values for v in row)
        assert wb['Summary']['B2'].value == '=2+2' and wb['Summary']['B2'].data_type == 's'

    csv_data, warnings = export_faselab_coach_lab_csv(w)
    lines = csv_data.decode('utf-8').splitlines()
    assert lines[0] == 'player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm'
    assert lines[1].startswith('U17-01,2026-09-01,310,360,') and '=2+2' not in lines[1]
    assert not warnings
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_idp_and_bridge.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'reports.idp'`.

- [ ] **Step 3: Implement `reports/idp.py`**

Build a crisp single-page ReportLab A4 Player IDP (`SimpleDocTemplate` with tight editorial layout matching Performance Lab's Navy `#10213B` + Blue `#1556CA` design system), explicit opt-in sections (`include_maturation`, `include_workload`, `include_identity`), zero leakage of `dob`/`sex`/parental heights/`notes`, Squad Batch ZIP (`<athlete_id>_IDP.pdf` + literal-string `squad_summary.xlsx`), and FASE Lab Coach Lab CSV exporter matching exact `player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm` columns (defaulting `player_name` to `athlete_id`, adding warning strings whenever any source test is protocol-unconfirmed).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_idp_and_bridge.py tests/test_exports.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- reports/idp.py tests/test_idp_and_bridge.py
git commit -m "feat(reports): add 1-page Player IDP PDF, squad batch ZIP, and FASE Lab CSV bridge"
```

---

### Task 7: Load/Availability Hub (`ui/workload.py`), Academy/Maturation Hub (`ui/academy.py`) & Styles

**Files:**
- Create: `ui/workload.py`
- Create: `ui/academy.py`
- Modify: `styles/lab.css`
- Test: `tests/test_new_ui_views.py`

**Interfaces:**
- Consumes: `core.workload`, `core.academy`, `ui.common` (`COLORS`, `bar_figure`, `chart`, `hero`, `label`, `metrics`, `pretty`, `table`, `persist_if_local`).
- Produces:
  - `ui.workload`: `workload_page(w: Workspace, rows: list[Result]) -> None`
  - `ui.academy`: `academy_page(w: Workspace, rows: list[Result]) -> None`

- [ ] **Step 1: Write the failing test in `tests/test_new_ui_views.py`**

```python
from streamlit.testing.v1 import AppTest


def test_workload_and_academy_pages_render_on_real_sample():
    script = """
import streamlit as st
from core.samples import load_real_sample_workspace
from ui.workload import workload_page
from ui.academy import academy_page

w = load_real_sample_workspace()
workload_page(w, list(w.rows.values()))
academy_page(w, list(w.rows.values()))
"""
    at = AppTest.from_string(script, default_timeout=15).run()
    assert not at.exception
    assert len(at.metric) >= 4
    assert len(at.get('plotly_chart')) >= 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_new_ui_views.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ui.workload'`.

- [ ] **Step 3: Implement `ui/workload.py`, `ui/academy.py`, and add `/workload` & `/academy` icon rules to `styles/lab.css`**

- `ui/workload.py`: 5 segmented tabs — **Squad Readiness & ACWR** (table showing each athlete's 7d load, 28d chronic load, EWMA ACWR, Uncoupled ACWR, WoW %, Monotony, active review flags, and explicit non-predictive caveat), **Individual Load & Injury Timeline** (Plotly combo chart: daily bars + acute/chronic EWMA lines + ACWR secondary/companion chart + vertical injury onset markers + metric switcher `sRPE AU` / `Total Distance` / `HSR` / `Sprint`), **Wellness Z-Scores** (heatmap & subscale table flagging `z <= -1.5`), **Bilateral Asymmetry (LSI)** (longitudinal Left/Right asymmetry trend & squad flag table), and **Availability & Injury / RTP** (daily squad availability %, open/closed episode table, and add/update forms enabled in `local_db` mode).
- `ui/academy.py`: adaptive tier notice (`Academy` vs `Elite / Senior`), 4 tabs — **Growth & Maturation** (dated PHV/APHV/%PAH trajectory, growth velocity `cm/yr` with `>= 7.5 cm/yr` monitoring flag, clear notice when public dataset lacks DOB), **Bio-Banding & RAE** (Q1–Q4 bar chart + bio-band distribution + bio-banded peer table), **Testing Batteries & Compliance** (Squad × Window × Battery completion matrix), and **Academy-to-Elite Pathway** (`U-13 → First Team` median/IQR ladder comparing a focal athlete to the next squad tier up).

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_new_ui_views.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- ui/workload.py ui/academy.py styles/lab.css tests/test_new_ui_views.py
git commit -m "feat(ui): add Load/ACWR/Availability hub and Academy/Maturation/Pathway hub"
```

---

### Task 8: Club-Scale Operations, Batch Entry, SQLite Workspace Manager, Settings & Reports UI

**Files:**
- Modify: `ui/common.py`
- Modify: `ui/operations.py`
- Modify: `ui/admin.py`
- Modify: `ui/analytics.py`
- Modify: `tests/test_new_ui_views.py`

**Interfaces:**
- Consumes: `core.storage`, `core.data`, `core.workload`, `core.academy`, `core.samples`, `reports.idp`.
- Produces:
  - `ui.common`: `persist_if_local(w: Workspace) -> None`, `shared_filters(w: Workspace)` extended with optional `Filter squads / teams` multiselect (`key='global_squads'`) while preserving all existing `global_*` keys.
  - `ui.operations`: upgraded `athletes_page` (squad selector, maturation anthropometrics, Bulk Roster CSV), `testing_page` (Station Batch Entry Grid for Physical Tests & Daily Load/Wellness with protocol-confirmation & overwrite checkboxes), `data_page` (Local SQLite Workspace Manager: create/open/switch/delete + Real Sample / Legacy Demo switcher + Load CSV with GPS merge + Wellness CSV + JSON v2 snapshot).
  - `ui/admin.py`: upgraded `settings` (Squads & Pathway, Windows & Batteries, Bilateral Pairs & Load Thresholds) and `reports_page` (1-Page Player IDP PDF, Squad Batch ZIP, FASE Lab Coach Lab Bridge CSV alongside all 5 existing reports & video studio).
  - `ui/analytics.py`: Overview surfaces Load/Availability KPIs when load entries exist and Team Monitoring links to Squad Battery Compliance.

- [ ] **Step 1: Add failing UI integration tests in `tests/test_new_ui_views.py`**

Add `test_operations_settings_and_idp_reports_render_on_local_db(tmp_path)` creating a `football_academy_elite` local SQLite workspace via `create_local_workspace(..., root=tmp_path)`, adding an athlete, observation, and load entry, and rendering `athletes_page`, `testing_page`, `data_page`, `settings`, and `reports_page` via `AppTest.from_string` asserting zero exceptions and presence of the IDP PDF & FASE Lab export sections.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_new_ui_views.py::test_operations_settings_and_idp_reports_render_on_local_db -v`
Expected: FAIL because new UI controls / `persist_if_local` do not exist yet.

- [ ] **Step 3: Implement upgrades in `ui/common.py`, `ui/operations.py`, `ui/admin.py`, and `ui/analytics.py`**

Ensure every mutating action in `local_db` mode calls `persist_if_local(w)` so edits commit immediately to SQLite without losing data on browser refresh, while read-only modes (`real_sample` and `demo`) never write to disk. Ensure all existing `test_analytics_views.py` and `test_exports.py` assertions continue passing untouched.

- [ ] **Step 4: Run tests to verify pass**

Run: `python -m pytest tests/test_new_ui_views.py tests/test_analytics_views.py tests/test_exports.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add -- ui/common.py ui/operations.py ui/admin.py ui/analytics.py tests/test_new_ui_views.py
git commit -m "feat(ui): add SQLite workspace manager, batch station entry, academy settings, and IDP/FASE Lab exports"
```

---

### Task 9: Grouped App Navigation (`app.py`), Regression Tests, Documentation & End-to-End Verification

**Files:**
- Modify: `app.py`
- Modify: `tests/test_application.py`
- Modify: `README.md`

**Interfaces:**
- Consumes: `core.samples.load_real_sample_workspace`, `core.storage`, `ui.workload.workload_page`, `ui.academy.academy_page`, and all existing UI modules.
- Produces:
  - `app.py`: preserved `create_workspace(demo: bool) -> Workspace`, new `create_default_workspace() -> Workspace` (loading `real_sample` when `data/samples/real_sample_workspace.json` exists, falling back cleanly to `demo`), grouped `st.navigation({'Command': [...], 'Analysis': [...], 'Operations': [...], 'System': [...]})`, sidebar workspace mode switcher & provenance banner.

- [ ] **Step 1: Update `tests/test_application.py` with failing assertions for both Real Open-Data Sample default and explicit Legacy Demo mode**

Add `test_default_real_sample_startup_and_routes()` asserting cold-start `app.py` loads `real_sample` with non-zero load/wellness entries and renders `/workload` and `/academy` cleanly, while updating `test_demo_overview_and_filter_widgets()` to inject `create_workspace(demo=True)` so the exact 11/7/4 `sample.csv` filter contract remains strictly verified. Keep `test_empty_workspace` and `test_separate_workspace_and_local_config` unchanged.

- [ ] **Step 2: Run `tests/test_application.py` to verify failure before updating `app.py`**

Run: `python -m pytest tests/test_application.py -v`
Expected: FAIL on `test_default_real_sample_startup_and_routes`.

- [ ] **Step 3: Update `app.py` and `README.md`**

Wire grouped navigation (`Command`: Overview, Load & Availability, Academy & Maturation; `Analysis`: Performance Analytics, Team Monitoring; `Operations`: Athletes & Squads, Testing & Batch Entry, Reports & IDP, Data & Workspaces; `System`: Settings, About), default startup to `real_sample`, clear mode banner (`PUBLIC OPEN DATASET · SOCCERMON CC BY 4.0`, `FICTIONAL DEMO`, or `LOCAL CLUB DB · SQLITE`), and update `README.md` with clear setup, methodology caveats, SoccerMon CC BY 4.0 citation, and FASE Lab bridge workflow.

- [ ] **Step 4: Run complete verification suite**

Run:
```powershell
python -m pip check
python -m pytest -q
git status -sb
git diff -- sample.csv demo_exports/
```
Expected: `pip check` clean, 100% pytest pass (all original tests + all new academy/workload/storage/sample/IDP/UI tests), and empty diff on `sample.csv` and `demo_exports/`.

- [ ] **Step 5: Commit**

```powershell
git add -- app.py tests/test_application.py README.md
git commit -m "feat(app): wire Academy-to-Elite navigation, real open-data sample default, and updated docs"
```
