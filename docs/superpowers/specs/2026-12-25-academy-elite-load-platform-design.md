# Performance Lab — Universal Academy-to-Elite Load, Testing & Maturation Platform Design

**Date:** 2026-12-25  
**Repository:** `apipadil/performance-lab` (`C:\0-Project\01_Sports_Analytics\performance-lab`)  
**Status:** Ready for owner approval (builder review completed; resolved design calls marked `[Design Call]`)  
**Selected Approach:** Approach A — Unified Local-First SQLite Architecture with Real Open-Data Samples

---

## 1. Intent & Ecosystem Role (The Why)

This upgrade transforms **Performance Lab** from a single-session, in-memory testing analyzer into a universal, local-first **Club Performance & Load Management Platform** spanning **Youth Academy (`U-13`–`U-21`) through Elite Senior / First Team** environments across sports (with Football Academy and Elite presets ready out of the box).

It sits directly alongside **FASE Lab** (`fadhil-performance-studio`) as the internal half of a two-system club sports-science ecosystem:

- **FASE Lab (External Intelligence — Web / Public Open Data):** Recruitment scouting, match event streams (StatsBomb), public match tracking (SkillCorner), role-fit scoring, and tactical profiling.
- **Performance Lab (Internal Performance Operations — Local / Privacy-First):** Physical testing reliability (`SEM`, `MDC95`, `SWC`, `TE`, `ICC`), youth growth/maturation & academy pathway benchmarking, daily training load (`sRPE`, external load, EWMA & uncoupled ACWR, Monotony/Strain), subjective wellness z-scores, longitudinal bilateral asymmetry, and non-diagnostic injury/availability & Return-to-Play (RTP) tracking.

Because real club athletes generate daily load, wellness, availability, and multi-season testing records, an in-memory-only tool is operationally fragile. Moving to local-first SQLite persistence with real public open-data sample workspaces gives coaches and sports scientists a club-grade system while keeping real athlete data 100% offline on the local machine.

---

## 2. Goals, Non-Goals & Anti-Goals

### Goals
1. **Local-First SQLite Persistence:** Store club workspaces in local `.db` files (`data/workspaces/<slug>.db`) with explicit workspace creation, switching, backup/export, and full backward compatibility with CSV import/export and JSON snapshots (`schema_version = 2`, still able to read `schema_version = 1`).
2. **Real Open-Data Sample Workspace:** Provide a built-in, read-only **Real Open-Data Sample** sourced strictly from verified open-licensed public datasets (e.g., **SoccerMon** on Zenodo record `10033832`, CC BY 4.0 — real elite football daily `sRPE`, wellness, and injury logs; paired with verified open-licensed physical testing/tracking data) via a reproducible CLI ETL script (`scripts/build_real_samples.py`), while preserving the legacy `sample.csv` and `demo_exports/` untouched.
3. **Training Load, ACWR, Wellness & Availability Engine (`core/workload.py`):**
   - Internal load (`sRPE = RPE × duration_min`) and optional external GPS/mechanical load (`total_distance_m`, `hsr_distance_m`, `sprint_distance_m`, `accelerations`, `decelerations`, `max_speed_kmh`), aggregated across multiple same-day sessions onto a **gapless calendar** (rest days = `0`).
   - **Coupled EWMA ACWR** (Williams et al. 2017; 7-day acute / 28-day chronic), **Uncoupled ACWR** (Lolli et al. 2019; 7-day acute / prior 21-day chronic), absolute chronic load, week-to-week load delta (`%` and absolute), and **Foster Monotony & Strain** (7-day rolling).
   - **Daily Subjective Wellness** (`1–5` scales: sleep quality, fatigue, soreness, stress, mood; plus optional sleep hours) analyzed via **intra-individual 28-day rolling z-scores** (requiring `>= 7` prior days).
   - **Non-Diagnostic Availability & Time-Loss Injury/RTP Log:** Daily squad availability (`Available`, `Modified`, `Unavailable - Injury`, `Unavailable - Illness/Other`) and structured time-loss episodes (region, side, mechanism, onset, RTT, RTP, days lost, clinical clearance noted).
   - **Longitudinal Bilateral Asymmetry:** Paired Left/Right test definitions tracked longitudinally for `LSI (%)` and signed inter-limb asymmetry (`%`) with configurable review thresholds (default `15%`).
4. **Universal Academy-to-Elite Structure & Growth/Maturation (`core/academy.py`):**
   - Multi-squad hierarchy (`Squad` with `tier` = `Academy` or `Elite / Senior`, `sport`, and `pathway_order` e.g. `U-13 → U-15 → U-17 → U-19 → U-21 → First Team`).
   - Seasonal **Testing Windows** (`Pre-Season`, `Mid-Season`, `End-of-Season`) and named multi-test **Testing Batteries** with a **Squad Battery Completion Matrix**.
   - Adaptive UI behavior: Growth, Maturation & Bio-Banding panels are primary for `Academy` squads and optional/collapsed for `Elite / Senior` squads.
   - Evidence-based maturation & growth tracking: chronological age, birth quarter (`Q1–Q4` Relative Age Effect), **Moore et al. (2015)** non-invasive Maturity Offset / APHV (and **Mirwald et al. 2002** when sitting height is present), optional **Khamis–Roche (1994) `%PAH`** (when parental heights exist), longitudinal **Growth Velocity (`cm/yr`)** with a descriptive rapid-growth review flag (`>= 7.5 cm/yr`), bio-banded peer comparison (`Pre-PHV` / `Circa-PHV` / `Post-PHV`), and **Pathway Benchmarking** (compare an academy athlete against the next tier up).
5. **Club-Scale Operations, IDP Deliverables & FASE Lab Bridge:**
   - Bulk Roster CSV import/export and **Station / Session Batch Entry Grid** (`st.data_editor`) for fast squad testing and daily load/wellness logging.
   - **1-Page Player IDP (Individual Development Plan) PDF** summarizing maturation/pathway context (when applicable), testing longitudinal change vs `MDC95`, bilateral asymmetry, and recent load/availability snapshot — plus **Squad Batch Export (.zip)** generating all player IDPs for a squad in one click.
   - **FASE Lab Coach Lab Bridge Export:** Anonymized CSV export (`player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm`) defaulting to `athlete_id` (no real names unless explicitly opted in) so club hamstring/CMJ testing exports cleanly into FASE Lab's `Coach Lab`.

### Non-Goals
- Multi-user authentication, role-based cloud login, or hosted SaaS deployment (strictly local-first on `127.0.0.1`).
- Automated medical diagnosis, ML injury-probability models, or opaque composite `0–100` "readiness scores".
- Direct live Bluetooth/hardware SDK streaming from GPS pods or force plates (external systems enter through validated CSV import or batch entry).
- Duplicating FASE Lab's StatsBomb/SkillCorner match scouting UI inside Performance Lab.

### Anti-Goals (Failure Conditions)
- Breaking existing unit/statistical/export/video tests or modifying `sample.csv` / `demo_exports/` (note: `[Design Call]` in Section 5.2 updates `tests/test_application.py`'s cold-start assertion to verify both the new Real Open-Data Sample default and explicit Legacy Demo mode, while all other existing tests remain untouched).
- Computing ACWR on sparse session-only dates (skipping rest days) or framing ACWR/wellness flags as "injury prediction" or "medical diagnosis".
- Labeling synthetic or fabricated numbers as "real data", or committing private/identifiable client/athlete records to the repository.
- Silently pooling unconfirmed test protocols or different measurement units.
- Silently leaking sensitive fields (`dob`, `sex`, `notes`, parental heights) into exported reports or the FASE Lab bridge.

---

## 3. Constraints

- **Runtime & OS:** Python 3.11–3.14 on Windows (primary local environment) and Linux (GitHub Actions CI).
- **Minimal Dependencies:** Use Python's built-in `sqlite3` for local persistence — do **not** add heavy ORMs, external database servers, or cloud SDKs. Runtime app continues to run purely on existing pinned packages (`streamlit`, `pandas`, `plotly`, `reportlab`, `python-docx`, `python-pptx`, `openpyxl`, `Pillow`).
- **Offline Runtime Privacy:** Zero non-loopback network requests during Streamlit app execution (`127.0.0.1` loopback only, telemetry disabled in `.streamlit/config.toml`). External open-data fetching occurs only when a developer explicitly runs the CLI ETL script (`scripts/build_real_samples.py`).
- **Statistical & Scientific Honesty:**
  - All ACWR metrics display coupled EWMA, uncoupled ACWR, chronic load context, and a warm-up flag when `< 28` calendar days exist.
  - Monotony returns `None` when 7-day load SD is zero (no division by zero or fake infinity).
  - Maturation equations enforce valid chronological age bounds (`8–18 yrs` for Moore/Mirwald; `4–17.5 yrs` for Khamis–Roche) and explicitly state Standard Error of Estimate (`SEE ≈ ±0.5 yr`) and non-diagnostic limits.
  - Growth velocity requires `>= 60 days` between valid `Height` observations to avoid noisy short-interval extrapolation.
- **Backward Compatibility:** Existing 5-column observation CSV (`date,athlete_id,test,value,unit`), existing JSON snapshot v1 import, existing 5 report kinds (`Individual athlete`, `Team snapshot`, `Testing summary`, `Longitudinal performance`, `Pre/post comparison`), and existing `video_studio/` pipelines remain fully functional.

---

## 4. Approaches Considered

| Approach | Summary | Tradeoffs | Decision |
| :--- | :--- | :--- | :--- |
| **A — Unified Local-First SQLite Architecture** | Add stdlib `sqlite3` local workspace storage (`data/workspaces/*.db`), build `core/workload.py` (sRPE/external load, gapless EWMA & uncoupled ACWR, Monotony/Strain, wellness z-scores, availability/injury/RTP, bilateral asymmetry) and `core/academy.py` (squad tiers, batteries, maturation/bio-banding, pathway), add real open-data sample ETL (SoccerMon CC BY 4.0 + public physical data), and add IDP PDF + batch ZIP + FASE Lab CSV bridge. | Larger initial build, but clean separation of concerns, handles `100+ athletes × 365 days` daily load effortlessly without memory bloat or refresh loss, and testable end-to-end with `pytest`. | **Selected by owner** |
| **B — In-Memory + Manual JSON Snapshot** | Keep existing in-memory `Workspace` model and extend JSON snapshots for load, wellness, availability, and academy structures. | Faster to build, but fragile for daily longitudinal load monitoring (thousands of rows in RAM; accidental tab refresh discards unsaved club entries). | Rejected |
| **C — Two-Phase SQLite Rollout** | Same SQLite architecture as Approach A, split into Phase 1 (SQLite + Load/ACWR/Availability) and Phase 2 (Academy Maturation + Batteries + IDP). | Faster incremental review per phase, but requires two separate design/plan/release cycles instead of one coherent academy-to-elite system. | Rejected (owner opted for full unified Approach A) |

---

## 5. System Design & Architecture

### 5.1 Module Map (Extending Existing Layout)

```text
performance-lab/
├── app.py                         # Grouped Streamlit navigation + workspace mode lifecycle
├── core/
│   ├── catalog.py                 # Extended Athlete (squad, sitting_height_cm, parental heights), Squad, Battery, Window, BilateralPair
│   ├── data.py                    # Existing CSV validation + Bulk Roster/Load/Wellness CSV parsers + JSON snapshot v2 (v1 compat)
│   ├── storage.py                 # NEW: Local-first SQLite repository (load/save/migrate/list workspaces)
│   ├── statistics.py              # Existing reliability & testing math (preserved intact)
│   ├── workload.py                # NEW: Gapless daily load, EWMA & uncoupled ACWR, Monotony/Strain, wellness z-score, availability/RTP, bilateral LSI series
│   └── academy.py                 # NEW: RAE Q1-Q4, Moore 2015 / Mirwald 2002 PHV, Khamis-Roche %PAH, growth velocity, bio-banding, battery matrix, pathway benchmarks
├── data/
│   ├── samples/                   # NEW: Real open-licensed sample datasets + provenance manifest JSON (read-only)
│   └── workspaces/                # Gitignored local SQLite club workspaces (*.db)
├── reports/
│   ├── model.py                   # Existing 5 report kinds preserved + Load/Availability summary support
│   ├── exporters.py               # Existing PDF/DOCX/PPTX/XLSX preserved
│   └── idp.py                     # NEW: 1-page Player IDP PDF, Squad Batch ZIP, and FASE Lab Coach Lab CSV bridge
├── scripts/
│   └── build_real_samples.py      # NEW: Reproducible ETL fetching/extracting SoccerMon (CC BY 4.0) + public open physical data
├── ui/
│   ├── common.py                  # Shared filters (including Squad/Tier filter), hero, charts
│   ├── analytics.py               # Existing Overview, Performance Analytics, Team Monitoring (upgraded with battery matrix & pathway option)
│   ├── workload.py                # NEW: Load, ACWR, Wellness, Bilateral Asymmetry & Availability/Injury/RTP hub
│   ├── academy.py                 # NEW: Academy Pathway, Growth/Maturation (PHV/Bio-Banding) & Testing Batteries hub
│   ├── operations.py              # Extended Athletes & Squads, Bulk Roster CSV, Station Batch Entry Grid, SQLite Workspace Manager
│   └── admin.py                   # Extended Settings (Squads, Batteries, Bilateral Pairs, ACWR/Asymmetry thresholds) & Reports (IDP + Batch ZIP + FASE Lab bridge)
└── tests/                         # Existing 61 tests preserved + new test suites for storage, workload, academy, idp, real samples
```

### 5.2 Workspace Modes & Local SQLite Persistence (`core/storage.py`)

The app supports three clearly distinguished workspace modes (always badged in the sidebar and page banner):

1. **Real Open-Data Sample (`mode = 'real_sample'`, read-only default on first launch `[Design Call]`):** Loads verified open-licensed datasets from `data/samples/` with explicit attribution banner (`PUBLIC OPEN DATASET · SOCCERMON CC BY 4.0`). Never writes to disk. `tests/test_application.py` will be extended to verify both the default `real_sample` launch and an explicit `Legacy Fictional Demo` check (`sample.csv` 11-row contract preserved intact), while all other 60 existing tests remain untouched.
2. **Legacy Fictional Demo (`mode = 'demo'`, read-only via workspace switcher & `create_workspace(demo=True)`):** Preserves the exact original `sample.csv` startup path so all existing unit, export, and verification contracts pass unchanged.
3. **Local Club Workspace (`mode = 'local_db'`, read/write persisted to SQLite):**
   - Stored in `data/workspaces/<slug>.db` (folder gitignored via `.gitignore` so real athlete databases can never be accidentally committed).
   - Users explicitly create a new club workspace (optionally seeded with **Football Academy & Elite Starter Preset** or **Multi-Sport Blank Preset**) or open an existing `.db` workspace from `Data & Workspaces`.
   - Every mutation commits atomically to SQLite (`PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;`) and increments `workspace.revision`.
   - Full JSON snapshot (`schema_version = 2`) exports/restores all tables cleanly; `schema_version = 1` snapshots still import cleanly into empty/new workspaces.

#### Core SQLite Schema (`schema_version = 2`)
- `meta(key TEXT PRIMARY KEY, value TEXT)` — schema version, brand, preferences JSON.
- `squads(squad_id TEXT PRIMARY KEY, name TEXT UNIQUE, tier TEXT CHECK(tier IN ('Academy','Elite')), sport TEXT, pathway_order INTEGER)`.
- `athletes(athlete_id TEXT PRIMARY KEY, name TEXT, sport TEXT, team TEXT, squad_id TEXT, position TEXT, dob TEXT, sex TEXT, height_cm REAL, sitting_height_cm REAL, body_mass_kg REAL, anthro_measured_date TEXT, father_height_cm REAL, mother_height_cm REAL, notes TEXT)`.
- `catalog(test_name TEXT, unit TEXT, category TEXT, description TEXT, protocol TEXT, direction TEXT, review_min REAL, review_max REAL, reference REAL, reference_source TEXT, sem REAL, reliability_source TEXT, PRIMARY KEY(test_name, unit))`.
- `confirmed_protocols(test_name TEXT, unit TEXT, PRIMARY KEY(test_name, unit))`.
- `observations(athlete_id TEXT, test_name TEXT, unit TEXT, obs_date TEXT, value REAL, PRIMARY KEY(athlete_id, test_name, unit, obs_date))`.
- `testing_windows(window_id TEXT PRIMARY KEY, name TEXT UNIQUE, start_date TEXT, end_date TEXT, notes TEXT)`.
- `batteries(battery_id TEXT PRIMARY KEY, name TEXT UNIQUE, squad_id TEXT, sport TEXT)`.
- `battery_tests(battery_id TEXT, test_name TEXT, unit TEXT, PRIMARY KEY(battery_id, test_name, unit))`.
- `bilateral_pairs(pair_id TEXT PRIMARY KEY, label TEXT UNIQUE, left_test TEXT, right_test TEXT, unit TEXT, review_threshold_pct REAL DEFAULT 15.0)`.
- `load_entries(entry_id INTEGER PRIMARY KEY AUTOINCREMENT, obs_date TEXT, athlete_id TEXT, session_type TEXT, session_label TEXT NOT NULL DEFAULT 'Main', duration_min REAL, rpe REAL, srpe_au REAL, total_distance_m REAL, hsr_distance_m REAL, sprint_distance_m REAL, accelerations INTEGER, decelerations INTEGER, max_speed_kmh REAL, notes TEXT, UNIQUE(obs_date, athlete_id, session_type, session_label))`.
- `wellness_entries(obs_date TEXT, athlete_id TEXT, sleep_quality REAL, fatigue REAL, soreness REAL, stress REAL, mood REAL, sleep_hours REAL, readiness_1_10 REAL, notes TEXT, PRIMARY KEY(obs_date, athlete_id))`.
- `availability_entries(obs_date TEXT, athlete_id TEXT, status TEXT CHECK(status IN ('Available','Modified','Unavailable - Injury','Unavailable - Illness/Other')), notes TEXT, PRIMARY KEY(obs_date, athlete_id))`.
- `injury_episodes(episode_id TEXT PRIMARY KEY, athlete_id TEXT, onset_date TEXT, rtt_date TEXT, rtp_date TEXT, body_region TEXT, side TEXT, mechanism TEXT, context TEXT, clinical_clearance_noted INTEGER DEFAULT 0, notes TEXT)`.

*(Backward compatibility note: `Athlete.team` remains synchronized with `Squad.name` so all existing team views and tests continue working seamlessly. `Sitting Height (cm)` is added to `starter_catalog()` under `Anthropometry`.)*

### 5.3 Real Open-Data Sample Architecture (`scripts/build_real_samples.py`)

To satisfy the requirement for **real sample data** without violating athlete privacy or open-source licensing:

1. **Primary Real Load, Wellness & Injury Sample — SoccerMon (CC BY 4.0, Zenodo Record `10033832`, Midoglu et al. 2024 / SimulaMet):**
   - Contains real elite professional football players (Norwegian Toppserien Team A / Team B) with daily `sRPE` & session duration, daily subjective wellness (`fatigue`, `mood`, `readiness`, `sleep_duration`, `sleep_quality`, `soreness`, `stress`), and reported injury/pain logs.
   - `scripts/build_real_samples.py` downloads the public CC BY 4.0 archive from Zenodo (or reads a local cached copy), selects a clean, contiguous multi-week window (e.g., 16–20 real players across 12–16 weeks with dense sRPE, wellness, and injury records), keeps anonymized player IDs (`SM-A01`, etc. mapped deterministically from SoccerMon UUIDs), and writes compact UTF-8 JSON/CSV under `data/samples/` plus `data/samples/PROVENANCE.json` (full DOI, license, extraction date, row counts, and field mapping).
2. **Real Physical Tracking / Testing Sample:**
   - Pulls verified real public physical metrics from **SkillCorner Open Data A-League Men 2024/25** (or a verified CC BY 4.0 Zenodo youth football CMJ/sprint/PHV open dataset if accessible during ETL build), explicitly separating each source by squad/protocol and tagging exact provenance (`data/samples/PROVENANCE.json`).
   - Strict truthfulness rule: **Never** fabricate or extrapolate missing fields (e.g., do not invent fake DOBs or fake parental heights for SoccerMon players). Only populate fields genuinely present in the source open dataset; any module whose required input is absent in a given open dataset displays an explicit *"Not present in this public dataset — upload club data or try an Academy roster"* notice.

### 5.4 Training Load, ACWR, Wellness & Availability Engine (`core/workload.py`)

1. **Daily Load Aggregation, Session Identity & Gapless Calendar (`[Design Call]`):**
   - Natural unique key on `load_entries`: `(obs_date, athlete_id, session_type, session_label)` (default `session_label = 'Main'`). Within-file duplicate keys on CSV import are rejected; against existing DB rows, duplicates are rejected by default unless the user explicitly checks **"Merge external GPS columns into matching existing sessions"** (allowing separate `sRPE` + GPS imports without doubling internal load).
   - Sum all `load_entries` per `(athlete_id, obs_date)` for the selected load metric (`srpe_au` default; optional `total_distance_m`, `hsr_distance_m`, `sprint_distance_m`).
   - **Gapless Calendar Bounds & Missing-Metric Semantics (`[Design Call]`):** Reindex each active athlete across `[first_date .. as_of]`, where `as_of` defaults to the squad/workspace's latest logged date (or the active filter end date) so injured/rehab athletes properly exhibit chronic load decay during missed days instead of freezing pre-injury ACWR. Days with zero session rows are rest days (`0.0`). If an athlete has session rows on a date (e.g., external-GPS-only) where the selected metric (`srpe_au`) is `NULL`, that day is flagged in `missing_metric_days` and **not** silently coerced to `0.0` for sRPE decay (it carries forward/interpolates exclusion transparently in the warning banner). Athletes with `> 42` consecutive zero-load days and no open injury episode are badged `Inactive (>42d)` to avoid false detraining alerts for departed players.
2. **Rolling Workload Calculations:**
   - **Coupled EWMA ACWR (Williams et al. 2017):**
     - `ewma_acute[t] = λ_a * load[t] + (1 - λ_a) * ewma_acute[t-1]`, `λ_a = 2 / (7 + 1) = 0.25`
     - `ewma_chronic[t] = λ_c * load[t] + (1 - λ_c) * ewma_chronic[t-1]`, `λ_c = 2 / (28 + 1) ≈ 0.06897`
     - `ewma_acwr[t] = ewma_acute[t] / ewma_chronic[t]` (returns `None` when `ewma_chronic[t] <= 0`).
     - `warm_up = (days_elapsed < 28)` flagged explicitly in UI & exports.
   - **Uncoupled ACWR (Lolli et al. 2019):**
     - `acute_7d = mean(load[t-6..t])`
     - `chronic_prior_21d = mean(load[t-27..t-7])` (requires 28 days; returns `None` if `< 28` days or `chronic_prior_21d <= 0`).
     - `uncoupled_acwr = acute_7d / chronic_prior_21d`.
   - **Weekly Totals & Week-to-Week Delta:**
     - `weekly_load = sum(load[t-6..t])`, `prev_weekly_load = sum(load[t-13..t-7])`
     - `wow_delta_au = weekly_load - prev_weekly_load`, `wow_delta_pct = 100 * wow_delta_au / prev_weekly_load` (when `prev_weekly_load > 0`).
   - **Foster Monotony & Strain:**
     - Over `[t-6..t]` (7 days): `monotony = mean / sample_sd` (returns `None` if `sd == 0` or `< 7` days), `strain = weekly_load * monotony`.
   - **Transparent Load Review Flags (Configurable in Settings):**
     - `High Acute Spike` (`ewma_acwr > 1.50`), `Elevated Ratio` (`1.30 < ewma_acwr <= 1.50`), `Low Chronic/Detraining` (`ewma_acwr < 0.80`), `Rapid Weekly Ramp` (`wow_delta_pct > 20%`), `High Monotony` (`monotony > 2.0`). Always shown with absolute chronic load and the explicit caveat: *Descriptive workload review flag only; ACWR does not predict injury.*
3. **Subjective Wellness Intra-Individual Z-Score:**
   - For each subscale (`sleep_quality`, `fatigue`, `soreness`, `stress`, `mood` on `1–5` where `5` = best recovery/lowest fatigue/lowest soreness): compute athlete's rolling 28-day prior mean and SD (`[t-28..t-1]`, minimum `7` prior valid entries).
   - `z = (today - prior_mean) / prior_sd` (`None` if `< 7` entries or `prior_sd == 0`). Flag `z <= -1.5` as `Notable Drop vs Personal Baseline`. Never invent an unvalidated black-box composite readiness percentage.
4. **Availability & Injury/RTP Summary (`[Design Call]`):**
   - **Exception-Based Daily Availability + Non-Destructive Episode Derivation:** On any date `d`, an active roster athlete's effective status is resolved in priority order: (1) explicit row in `availability_entries` for `(d, athlete_id)`, else (2) derived from an overlapping `injury_episodes` record (`Unavailable - Injury` from `onset_date` until `rtt_date`, `Modified` from `rtt_date` until `rtp_date`), else (3) `Available (Assumed — no exception logged)`. Squad daily availability `%` = `(Explicit Available + Assumed Available) / Active Roster`, displaying both explicit and assumed counts so coaches never have to log healthy players daily.
   - Active/open injury episodes (`rtp_date is None`), days since onset, days lost (for closed episodes), breakdown by body region, side, and mechanism (`Non-Contact` vs `Contact`), and side-by-side overlay of injury onset markers on the athlete's Load/ACWR timeline.
5. **Longitudinal Bilateral Asymmetry (`[Design Call]`):**
   - Joins Left & Right observations on matching `(athlete_id, obs_date)` for any configured `BilateralPair` (e.g., NordBord Hamstring N, SL CMJ cm) using existing `limb_symmetry_index()`. Flags `asymmetry_pct >= review_threshold_pct` (default `15%`).
   - Individual athlete asymmetry timelines display with an explicit *"Unconfirmed protocol — interpret with caution"* warning if either side is unconfirmed; pooled squad bilateral averages require both Left and Right definitions to be protocol-confirmed.

### 5.5 Academy Pathway, Growth & Maturation Engine (`core/academy.py`)

1. **Chronological Age & Relative Age Effect (RAE):**
   - Decimal age at reference/testing date `(ref_date - dob).days / 365.25`.
   - Birth Quarter `Q1` (Jan–Mar), `Q2` (Apr–Jun), `Q3` (Jul–Sep), `Q4` (Oct–Dec) with squad distribution chart.
2. **Somatic Maturation — Measurement-Date Source of Truth (`[Design Call]`):**
   - **Dated `observations` are the primary longitudinal source of truth:** Maturation is calculated at each dated `Height (cm)` observation using same-date (or nearest within `±14 days`) `Body Mass (kg)` and `Sitting Height (cm)` observations paired with `athlete.dob` and `athlete.sex` on that exact `obs_date` — allowing PHV and bio-band shifts to be tracked across Pre/Mid/End-Season windows.
   - Undated static `athletes.height_cm` / `sitting_height_cm` / `body_mass_kg` are **never** silently paired with `date.today()`; they are used as a point-in-time fallback **only** when `athletes.anthro_measured_date` is explicitly supplied. Pooled/bio-banded peer comparisons require confirmed `Height` (and `Sitting Height` for Mirwald) protocols; single-athlete unconfirmed calculations display an explicit *"Unconfirmed anthropometric protocol"* banner.
   - **Moore et al. (2015) Maturity Offset (years from PHV):**
     - Boys (height + age, valid `8.0 <= age <= 18.0`, `SEE ≈ 0.54 yr`): `MO = -7.999994 + (0.0036124 * age * height_cm)`
     - Girls (height + age, valid `8.0 <= age <= 18.0`, `SEE ≈ 0.52 yr`): `MO = -7.709133 + (0.0042232 * age * height_cm)`
     - `APHV = age - MO`.
   - **Mirwald et al. (2002) Maturity Offset** (used automatically when `sitting_height_cm` is available, valid `8.0 <= age <= 18.0`, computing `leg_length = height_cm - sitting_height_cm`, `weight_by_height_ratio = (body_mass_kg / height_cm) * 100`).
   - **Khamis–Roche (1994) `%PAH` (Optional Bio-Banding):** Computed only when `father_height_cm` and `mother_height_cm` are recorded (valid `4.0 <= age <= 17.5`) using sex-specific age-interpolated Khamis–Roche coefficients; classifies bio-bands:
     - `Pre-PHV (< 85% PAH)`
     - `Circa-PHV (85% – 95% PAH)`
     - `Post-PHV (> 95% PAH)`
     - When parental heights are unavailable, falls back transparently to Maturity Offset band (`Pre-PHV < -1.0 yr`, `Circa-PHV -1.0 to +1.0 yr`, `Post-PHV > +1.0 yr`) with explicit method label (`MO-based` vs `%PAH-based`).
3. **Longitudinal Growth Velocity (`cm/yr`):**
   - Computed from consecutive or window-spanning confirmed `Height (cm)` observations separated by `>= 60 days`: `velocity = (h2 - h1) / ((d2 - d1).days / 365.25)`.
   - Flags `velocity >= 7.5 cm/yr` as `Rapid Growth Spurt — Review High-Impact Load` (explicitly descriptive, non-diagnostic).
4. **Squad Battery Matrix & Pathway Benchmarking:**
   - Given a `Squad`, `TestingWindow`, and `TestBattery`: builds an `Athlete × Required Test` completion matrix showing recorded latest value in window, pass/missing status, and overall squad battery completion `%`.
   - **Academy Pathway View:** Compares an athlete (or squad) on any confirmed protocol against all squads ordered by `pathway_order` (`U-13 → U-15 → U-17 → U-19 → U-21 → First Team`), showing median/IQR bands per tier and gap to the next tier up.

### 5.6 Navigation, Batch Operations & Deliverables

#### Grouped Streamlit Navigation (`app.py`)
- **Command:** `Overview`, `Load & Availability`, `Academy & Maturation`
- **Analysis:** `Performance Analytics`, `Team Monitoring`
- **Operations:** `Athletes & Squads`, `Testing & Batch Entry`, `Reports & IDP`, `Data & Workspaces`
- **System:** `Settings`, `About`

#### Bulk & Station Workflows (`ui/operations.py`)
- **Bulk Roster CSV Import/Export:** Strict validation on `athlete_id`, `dob`, positive finite anthropometrics, and squad linking.
- **Load CSV Import & Wellness CSV Import:** Validated row-by-row with clear issue tables (mirroring existing `validate_csv` UX — never silently drops bad rows).
- **Station Batch Entry Grid (`[Design Call]`):** Choose Squad + Date + (Physical Test OR Daily Load/Wellness) → enter/edit all squad members in one `st.data_editor` grid → validate and commit atomically to SQLite.
  - *Protocol confirmation guard:* When saving physical test entries under a definition that already has a locked documented `protocol`, an explicit inline checkbox (*"All entries in this session follow the documented protocol"*) is provided next to **Save Session**; checking it preserves `confirmed` status atomically, while leaving it unchecked revokes `confirmed` per existing `Workspace.add()` rules.
  - *Overwrite guard:* Editing an existing `(athlete_id, test, unit, date)` cell displays an explicit *"Overwrite N existing observation(s)"* confirmation checkbox before commit (never silently overwriting).

#### Deliverables (`reports/idp.py` & `ui/admin.py`)
- **Privacy Boundary for IDP & Legacy Reports (`[Design Call]`):**
  - Raw sensitive fields (`dob`, `sex`, `father_height_cm`, `mother_height_cm`, and free-text `notes`) are **never** exported in any report, IDP PDF, Batch ZIP, or FASE Lab bridge.
  - Existing 5 legacy report kinds (`reports/model.py`) retain their exact default `include_metadata=False` privacy behavior untouched.
  - For **1-Page Player IDP PDF** and **Squad Batch ZIP**, derived **Maturation / Bio-Band Summary** (Academy tier only) and **28-Day Load & Availability Summary** (numbers/counts only, no free-text injury notes) are controlled by explicit opt-in checkboxes in the IDP export UI (default ON for internal club IDP briefs with a visible privacy notice; can be unchecked for strict de-identified briefs).
- **1-Page Player IDP PDF (ReportLab A4):** Athlete header (ID, optional name/squad/position), optional Academy/Maturation strip, Testing Summary Table (latest, baseline, change vs `MDC95`, cohort/next-tier percentile), Bilateral Asymmetry status, optional 28-day Load/ACWR & Availability strip, and explicit methodology/limitations footer.
- **Squad Batch IDP Export (`.zip`):** Generates one 1-page PDF per athlete in the selected squad plus a `squad_summary.xlsx` workbook in a single downloadable ZIP archive.
- **FASE Lab Coach Lab Bridge (`.csv`):** Exports latest paired hamstring (`Left/Right N`, `asymmetry_pct`) and `CMJ (cm)` observations in exact `player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm` format, using `athlete_id` by default (opt-in toggle for real names, clearly warned, and displays a visible warning if any source test is protocol-unconfirmed).

---

## 6. What Is Left to the Builder

The builder has freedom to decide the following implementation details without coming back for approval:
- Exact SQLite migration/initialization helper structure and query indexing inside `core/storage.py`.
- Exact SoccerMon subset window selection (dates and player count) inside `scripts/build_real_samples.py`, provided the output stays compact (`< 2 MB` total in `data/samples/`), retains real unmodified numerical values, and writes full provenance to `data/samples/PROVENANCE.json`.
- Exact Khamis–Roche (1994) coefficient lookup table interpolation (half-year linear interpolation from published tables) and Mirwald (2002) equation implementation details.
- Visual layout, spacing, and Plotly chart styling consistent with existing `styles/lab.css` and `COLORS` palette.
- Internal helper decomposition and pytest fixture organization (all existing 61 tests must continue passing alongside comprehensive new unit/integration tests).
