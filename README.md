# Performance Lab — Academy-to-Elite Load, Testing & Maturation Platform

**Performance Lab** is a local-first sports science and club performance operating system built in Python and Streamlit. It unifies physical testing, training load & ACWR monitoring, subjective wellness, bilateral asymmetry, availability/injury tracking, somatic maturation (PHV / %PAH), bio-banding, and executive reporting from **Youth Academy (`U-13`–`U-21`) through Elite First Team** — running completely offline on your own machine with zero cloud accounts, zero telemetry, and stdlib `sqlite3` persistence.

> **Product Positioning:** **Performance Lab** is the club's *Internal Physical Readiness, Load, Maturation & Testing System*, complementing **FASE Lab** (*External Scouting, Event & Match Tracking Analytics*). A built-in **FASE Lab Coach Lab Bridge (.csv)** exports anonymized paired neuromuscular & jump benchmarks directly into the FASE Lab workflow.

---

## Why Clubs & Sports Scientists Use Performance Lab

- **Local-First Club Persistence (`sqlite3`):** Create and switch between isolated club SQLite databases (`data/workspaces/*.db`, gitignored) with four starter presets (**Football Academy & Elite**, **Basketball & General Athlete TPU**, **Personal Training & General Fitness**, and **Multi-Sport Blank**), plus portable JSON v1/v2 snapshots.
- **Immediate Multi-Date Universal & Open-Data Exploration:** Cold-starts in **Universal Multi-Date Starter** mode combining the repo's `sample.csv` weekly observations with 6 simple universal tests (`10 m Sprint`, `20 m Sprint`, `Countermovement Jump`, `T-test`, `Sit and Reach`, `Yo-Yo IR1`) across 4 weekly dates (`Nov 6, 13, 20, 27`), 4 pathway tiers (`U-15`–`First Team`), Target Scorecards, and 35 days of daily load/wellness — with 1-click sidebar switching to the genuine **Public Open Dataset** (**SoccerMon CC BY 4.0** + **SkillCorner Open Data**, zero fabricated numbers).
- **Academy-to-Elite Pathway Intelligence:** Adaptive **Academy** vs **Elite** tier framing with Mirwald PHV Maturity Offset, Khamis–Roche `%PAH`, Relative Age Effect (`Q1–Q4`) bio-banding, testing battery compliance matrices, and cross-squad pathway ladders.
- **Cohesive Readiness & Load Hub:** Rolling and EWMA ACWR, training monotony & strain, rolling-baseline wellness z-scores, built-in **Borg 6–20 ↔ CR-10 RPE Quick Guide**, bilateral Limb Symmetry Index (`LSI`), visual **Target Scorecards (`% of Target`)** on athlete profiles, and explicit squad availability/injury episode tracking.
- **Coach-Ready Deliverables:** 1-Page Player IDP PDFs, Squad Batch IDP `.zip` archives (individual PDFs + `squad_summary.xlsx`), FASE Lab Coach Lab CSV exports, multi-format reports (PDF, DOCX, PPTX, XLSX), broadcast MP4 motion graphics, and Canva/Blender/DaVinci Design Kits.

---

## Quick Start (Local Machine)

Performance Lab binds strictly to loopback (`127.0.0.1`) and disables Streamlit telemetry via `.streamlit/config.toml`. Running the application requires **zero internet access** once dependencies are installed.

### Windows (PowerShell)

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

*(If script activation is restricted on Windows, run `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` and `.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false` directly.)*

### Linux / macOS

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Open **http://127.0.0.1:8501** in your browser. Press **Ctrl+C** in the terminal to stop.

---

## Workspace Guide (11 Grouped Pages)

Use the sidebar **Workspace filters** (squads/teams, athlete IDs, categories, tests, units, and dates) to scope dashboards and exports consistently, and the top/sidebar mode indicator to see whether you are inspecting the **Public Open Dataset**, **Legacy Fictional Demo**, **Local Club DB (SQLite)**, or **In-Memory Session**.

| Group | Page | Route | What It Does |
|---|---|---|---|
| **Daily Essentials** | **Overview** | `/` | Physical Readiness & Workload Snapshot (availability %, flagged ACWR count, active injuries), 4 quick-action links, filtered KPI counts, progression vs `MDC95`, personal bests, and review flags. |
| **Daily Essentials** | **Load & Availability** | `/workload` | 5-tab monitoring hub with built-in Borg 6–20 ↔ CR-10 RPE guide: Squad Readiness, Player Load Trend, Daily Wellness, Left/Right Balance (`LSI`), and Availability & Injury. |
| **Daily Essentials** | **Testing & Batch Entry** | `/testing` | Browse test definitions; log, edit, or delete individual observations; and record whole-squad physical stations or daily load/wellness check-ins via the atomic **Station Batch Entry Grid**. |
| **Daily Essentials** | **Athletes & Squads** | `/athletes` | Search by ID or name, view visual **Target Scorecards (`% of Target`)**, assign squads, edit optional maturation anthropometry, and bulk import/export Roster CSVs. |
| **Daily Essentials** | **Reports & IDP** | `/reports` | Export **1-Page Player IDP (PDF)**, **Squad Batch IDP (.zip)**, **FASE Lab Coach Lab Bridge (.csv)**, multi-format reports (PDF/DOCX/PPTX/XLSX), broadcast MP4, and Design Kits. |
| **Deep Analysis** | **Performance Analytics** | `/analytics` | Longitudinal change vs `MDC95` & EWMA curves; peer/reference comparisons (`SWC`, Signal-to-Noise, Modified Z); direction-adjusted radar; Pearson `r` & Spearman `ρ`; matched pre/post Cohen's `dz`, Hedges' `gz`, `TE`, `ICC(3,1)`, and slopegraphs. |
| **Deep Analysis** | **Team Monitoring** | `/team-monitoring` | Current roster, testing battery completion matrix, athlete-day frequency, position summaries, matched-definition distributions, Tukey IQR review flags, and team heatmaps. |
| **Deep Analysis** | **Academy & Maturation** | `/academy` | Adaptive Elite/Academy hub: Testing Batteries & Compliance, Pathway Benchmarks, Growth & Maturation (Mirwald PHV & Khamis–Roche `%PAH`), and Bio-Banding & RAE (`Q1–Q4`). |
| **Setup** | **Data & Workspaces** | `/data-management` | Create, open, or delete Local Club SQLite Workspaces (4 presets); switch between Public Open Sample, Legacy Fictional Demo, and In-Memory sessions; import/export CSVs; and save/restore JSON snapshots. |
| **Setup** | **Settings** | `/settings` | Test definitions & protocol comparability confirmation, Squads & Pathway tiers, Testing Windows & Batteries, Bilateral Pairs, Load/ACWR thresholds, branding, unit conversion preview, and Sport Science calculators (`EUR`, `LSI`, `1RM`, `SWC/SEM`). |
| **Setup** | **About** | `/about` | Privacy boundaries, non-diagnostic limits, and complete statistical methodology. |

---

## Bundled Open-Data Sample & Attribution

On cold start, Performance Lab loads `data/samples/real_sample_workspace.json` (`PROVENANCE.json`) offline — a genuine, unmodified open-data sample kept strictly separate from local club SQLite databases and from the legacy fictional demo (`sample.csv`, 11 observations):

1. **SoccerMon (`10.5281/zenodo.10033832`, CC BY 4.0):**
   - **Citation:** Midoglu, C., Winther, A. K., Boeker, M., Pettersen, S. D., Pedersen, S., Ragab, N., Kupka, T., Hicks, S. A., Randers, M. B., Jain, R., Dagenborg, H. J., Pettersen, S. A., Johansen, D., Riegler, M. A., & Halvorsen, P. (2024). *A large-scale multivariate soccer athlete health, performance, and position monitoring dataset.* Scientific Data. SimulaMet / Zenodo DOI: `10.5281/zenodo.10033832`.
   - **Scope (`TeamA`, `2020-07-27` to `2020-11-08`, 105 days):** `18` anonymized athletes (`SM-A01..`), `1,789` sRPE training load entries (`session_type="Training"`), `1,698` wellness entries (`1–5` subscales where `5 = best`, preserved unmodified without inversion), `16` self-reported pain/injury complaint episodes (`rtt_date`, `rtp_date`, and `clinical_clearance_noted` remain empty/`False`), and `234` explicit availability entries.
2. **SkillCorner Open Data (A-League Men `2024/2025`, `https://github.com/SkillCorner/opendata`):**
   - **Attribution:** Broadcast optical tracking aggregates provided by SkillCorner Open Data for non-commercial research & portfolio use with attribution.
   - **Scope (`Western United`, snapshot anchor `2025-05-31`):** `22` anonymized athletes (`SC-...`) in a separate squad with `88` per-full-match physical tracking averages: `Peak Sprint Velocity (PSV99)` (`km/h`), `HSR Distance / Match` (`m`), `Sprint Distance / Match` (`m`), and `Total Distance / Match` (`m`).
3. **Zero Fabricated Fields:** `dob`, `sex`, `height_cm`, `sitting_height_cm`, `anthro_measured_date`, `body_mass_kg`, `father_height_cm`, and `mother_height_cm` are intentionally omitted and never inferred.

---

## FASE Lab Coach Lab CSV Bridge

In **Reports & IDP**, the **FASE Lab Coach Lab Bridge (.csv)** pairs each scoped athlete's latest confirmed **NordBord Hamstring** (`Left` & `Right` in `N`, plus calculated asymmetry `%`) and **Countermovement Jump** (`cm`) into the exact FASE Lab Coach Lab schema:

```csv
player_name,date,left_hamstring_n,right_hamstring_n,asymmetry_pct,cmj_cm
```

- Defaults to anonymized `athlete_id` in `player_name` (exporting real athlete names requires explicit opt-in).
- Emits protocol warnings when either series lacks confirmed comparability.

---

## CSV Schemas & Validation

- **Physical Testing CSV:** `date,athlete_id,test,value,unit` (UTF-8, max 2,000,000 bytes, `YYYY-MM-DD`, stable alphanumeric-start IDs up to 48 chars, finite decimals, one result per athlete/test/unit/date).
- **Training Load CSV:** Supports daily `sRPE` (`duration_min`, `rpe`, `srpe_au`) and external GPS load (`total_distance_m`, `hsr_distance_m`, `sprint_distance_m`, `accelerations`, `decelerations`, `max_speed_kmh`), with optional GPS merge into matching existing sessions.
- **Wellness CSV:** Daily `1–5` subscales (`sleep_quality`, `fatigue`, `soreness`, `stress`, `mood`, where `5 = best recovery / lowest fatigue & soreness`), `sleep_hours`, and `readiness_1_10`.
- **Roster CSV:** Athlete metadata including `squad_id`, `team`, `position`, optional maturation inputs (`dob`, `sex`, `height_cm`, `sitting_height_cm`, `anthro_measured_date`, `father_height_cm`, `mother_height_cm`), and private `notes`.

---

## Statistical Methods, Privacy & Non-Diagnostic Limits

- **Descriptive Monitoring Only:** ACWR (EWMA and Rolling), training monotony/strain, wellness z-scores, bilateral asymmetries, and PHV / `%PAH` growth-spurt flags are **descriptive workload and development indicators**. They do **not** predict injury, establish causality, or constitute medical diagnosis.
- **Protocol Comparability Guards:** Adding or editing testing observations revokes comparability confirmation for that `(test, unit)` series until re-verified in **Settings**. Different units are never silently pooled.
- **Strict Export Privacy Boundary:** Raw `dob`, `sex`, `father_height_cm`, `mother_height_cm`, and free-text `notes` are **never** written to PDF/DOCX/PPTX/XLSX reports, 1-Page Player IDP PDFs, Squad Batch ZIP archives, or FASE Lab bridge CSVs.
- **Longitudinal & Reference Rigor:** `MDC95 = 1.96 × √2 × SEM`, `SWC = 0.2 × SD`, `Signal-to-Noise = SWC / SEM`, peer-excluding Modified Z-scores (`MAD`), paired Cohen's `dz` / Hedges' `gz`, empirical `TE`, and `ICC(3,1)` without automated p-values or significance claims.

---

## Architecture & Dependencies

- `app.py` — Grouped 11-page `st.navigation` (`Command`, `Analysis`, `Operations`, `System`), `create_default_workspace()` (SoccerMon/SkillCorner real sample default), preserved `create_workspace(demo: bool)`, mode badges, and contextual banners.
- `core/` — Domain models & catalog (`catalog.py`, `data.py`), sport-science statistics (`statistics.py`), ACWR/wellness/asymmetry/availability (`workload.py`), PHV/%PAH/RAE/pathway (`academy.py`), vertical Countermovement Jump force-time kinetics & dual-plate asymmetry (`forceplate.py`), SQLite engine (`storage.py`), and offline open-data loader (`samples.py`).
- `ui/` — Reusable controls & filters (`common.py`), Command/Analysis views (`analytics.py`, `workload.py`, `academy.py`), and Operations/System views (`operations.py`, `admin.py`).
- `reports/` & `video_studio/` — Document/workbook exporters (`exporters.py`), 1-Page Player IDP, Squad Batch ZIP & FASE Lab bridge (`idp.py`), editorial H.264 MP4 renderer (`video.py`), and Blender 4.0 / Canva / Remotion Design Kit bridge (`blender_scene.py`, `design_bridge.py`). See [`docs/VIDEO_PIPELINE.md`](docs/VIDEO_PIPELINE.md).
- `scripts/build_real_samples.py` — Offline CLI ETL builder for `data/samples/` (never invoked by the Streamlit runtime).
- **Zero new runtime packages:** `requirements.txt` pins only the 8 core libraries (`streamlit`, `pandas`, `plotly`, `reportlab`, `python-docx`, `python-pptx`, `openpyxl`, `pillow`) alongside Python stdlib `sqlite3`.

---

## Verification

Run the local verification suite from the repository root:

```powershell
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest -q
```

- Verified locally on Windows (Python 3.14.10) with **166 passing tests** across domain validation, statistics, force-plate CMJ kinetics & dual-plate asymmetry, SQLite storage, workload/ACWR, academy/maturation, IDP/FASE Lab exports, video/design kit generation, open-data sample ETL/provenance, UI views, and full `AppTest` navigation.
- Optional Chromium end-to-end check against a running loopback server: `python tests/browser_qa.py`.
- The bundled `sample.csv` and prototype files in `demo_exports/` are preserved untouched.
