# Performance Lab — Athlete Testing & Analytics

A local Streamlit application for strength and conditioning and sports science. Track observations, manage an optional roster, analyze measurement change and team coverage, and prepare reports. No account, database, cloud API, or deployment is required. Run it on your own computer when using real athlete data.

## Start on Windows (PowerShell)

Extract the archive and open PowerShell in the folder that contains `app.py`. Install standard 64-bit Python 3.14 if needed. Start with:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
```

Open **http://localhost:8501** on the same machine. Press **Ctrl+C** in PowerShell to stop. On Linux/macOS, create with `python3.14 -m venv .venv`, activate with `source .venv/bin/activate`, then use the same install and startup commands. Dependencies were run on Linux/Python 3.14.9; Windows x64 Python 3.14 wheels were resolved, but Windows execution was not tested. Installing dependencies requires network access unless you supply a local wheelhouse. The running application does not require Internet access.

## Workspace guide

| Page | What it does |
|---|---|
| Overview | Filtered counts, athlete-day sessions, activity, test categories, progression, personal bests and quality flags. |
| Athletes | Search by ID or name, add/edit optional metadata, view history, open comparisons. Athlete IDs are stable. |
| Testing | Browse definitions; enter, edit, or explicitly delete individual observations; use batch CSV import for multiple results. |
| Performance Analytics | Longitudinal baseline/previous comparisons; peer and reference comparisons; direction-adjusted radar; paired associations; pre/post effect sizes. |
| Team Monitoring | Current roster, athlete-day frequency, one-required-test completion, position summaries, matched-definition distributions, trends, review flags, and heatmaps. |
| Reports | Prepare individual, team, testing-summary, longitudinal, or matched pre/post reports. |
| Data Management | Validate CSV, review row feedback, import accepted observations, correct, export, or clear with confirmation. |
| Settings | Test definitions, metric direction, reference values, reliability, sport/team defaults, report branding, and explicit unit conversion preview. Dark/light/system choices are in the top-right **⋮ → Theme** menu. |
| About | Privacy model, data limits and methodology. |

Use **Workspace filters** in the sidebar to scope athlete IDs, dates, category, test, and unit. An empty filter means all. Applications that use the original sample open in read-only fictional demo mode; **Data Management → Start empty workspace** switches to a separate real-data session. Demo protocol equivalence is assumed for illustration, not sourced from measured procedures. The original `sample.csv` and four prototype files in `demo_exports/` are preserved; only the new Reporting Center generates the redesigned reports.

## CSV schema and validation

```csv
date,athlete_id,test,value,unit
```

- UTF-8 (BOM accepted), `.csv`, at most 2,000,000 bytes. Exactly these case-sensitive headers; existing files with reordered headers are accepted. Dates are `YYYY-MM-DD`. Use stable IDs of 1–48 ASCII letters, numbers, dots, underscores, or hyphens; start alphanumeric. Values must be finite decimals.
- One result per athlete, test, unit, and date. All occurrences of a within-file duplicate key are rejected; an existing key is not overwritten. Unknown definitions, mismatched units, and invalid fields are rejected. Test/unit labels must match the catalog exactly. Warnings outside configured review bounds require acknowledgement; they are not automatically dropped. Correct rejected rows in the source CSV and re-upload, or use Testing to edit accepted rows in memory.
- Starter definitions cover strength, power, speed, agility, endurance, mobility/flexibility, and anthropometry. They are templates, not measured results or normative data. Document body-composition methodology before entering those results. Estimated 1RM and VO₂max entries store supplied estimates; the app does not calculate them from raw trials.
- A CSV cannot identify equipment, testing protocol, or repeated same-day trials. Use a separate versioned test name for a different protocol. After documenting a procedure in Settings, confirm only if all records in that test/unit series are comparable. Editing or adding a result revokes the confirmation; confirm it again after checking. The app never pools different units. The default unit only affects selector ordering; conversion is an explicit calculator, not a data migration.

## Statistical methods and limitations

- Baseline is the first observation **in scope**; previous is the penultimate observation. Absolute change is latest minus comparator. Percentage and CV are opt-in for ratio-scale measures. Percent change needs a positive baseline and nonnegative endpoint. Sample SD uses `n−1`; CV = `100 × SD / mean`, only for nonnegative data with positive mean.
- Best values use the declared direction (e.g. lower sprint time). An unconfirmed procedure allows arithmetic but not pooling, directional interpretation or best claims. Reference comparisons require a declared source and the user to confirm population applicability. Peer z-score and midrank percentile exclude the focal athlete and require a minimum peer count. Radar uses the same complete-case athletes on every selected axis and reverses the percentile for a lower-is-better test. Neither is a normative rank or readiness score.
- Team and peer snapshots take one latest result per athlete in scope; dates can differ. Team membership is current, not historical. Completion records whether one required test appears for each selected roster member, not adherence to a schedule. Tukey IQR review flags are not exclusions or diagnoses. The team heatmap is capped at 40 athletes and 26 dates for readability.
- Paired Cohen’s `dz` uses mean `post − pre` divided by the sample SD of differences, for athletes with both records on the explicitly chosen dates. Pearson `r` requires nonconstant, complete pairs from at least three independent athletes, or more if configured. Each athlete contributes their most recent common date for each pair; inspect pair counts. No p-values, causal claims, or automated significance labels.
- Supply SEM from applicable test–retest evidence, in the same units and for the confirmed protocol/population. MDC95 is `1.96 × √2 × SEM`, assuming independent, comparable error on the two occasions. Exceeding MDC95 does not imply a practically important improvement.

## Reports and data handling

All formats use current filters plus report-specific scope. PDF (ReportLab), DOCX (python-docx), PPTX (python-pptx), and XLSX (openpyxl) include a local chart, testing context, observations, statistics, and limitations where relevant. Documents and slides excerpt large tables; Excel includes all filtered observations and separate Overview, Results, Statistics, Test methodology, and Athletes sheets. Optional identity metadata is off by default; date of birth, sex, body measurements, and notes never export through these reports. Some non-Latin glyphs may not render in the PDF’s standard font. Office format structure and data are tested programmatically; Microsoft Office rendering is not verified.

**Save what you need before closing, reloading, or clearing a tab.** Source files remain untouched. Uploads, profiles, definitions, and report bytes are session-local and not automatically written to disk. There is no persistent roster/configuration file, database, login, encryption or access control. The bundled configuration disables Streamlit telemetry, binds loopback and keeps XSRF/CORS protections enabled. Inter, Lucide and chart resources are served locally. Downloads are your responsibility (including backup, access control, and deletion). Do not upload real athlete data to a hosted sandbox or tunnel.

## Architecture and dependencies

- `app.py`: workspace lifecycle and nine routes. `ui/`: reusable Streamlit controls, charts, analytics, operations, reports and Settings.
- `core/`: in-memory domain model, CSV validation, selection and reusable statistics. `reports/`: common report model plus four renderers.
- `.streamlit/config.toml`, `styles/`, `static/`: loopback/privacy defaults, responsive visual system, locally bundled Inter 5.2.8 and Lucide 0.468.0 assets with licenses.
- `requirements.txt` pins the eight runtime packages: Streamlit, pandas, Plotly, ReportLab, python-docx, python-pptx, openpyxl, and Pillow. `requirements-dev.txt` adds pytest, pypdf, and Playwright for verification only.

## Troubleshooting

- **Activation blocked:** use the interpreter directly with `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`, then `.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false`. No execution-policy change is required.
- **Port already in use:** stop the other process before using the default URL; if you intentionally use another port, also change your browser URL. If your browser resolves `localhost` to IPv6 first and cannot connect, use `http://127.0.0.1:8501`.
- **Unexpected unit or unknown test:** inspect validation feedback and register the exact name/unit in Settings, or fix your source file. Do not rename incompatible results into an existing definition.
- **Empty charts or unavailable statistics:** clear restrictive filters, check roster assignment, confirm the actual shared protocol, or collect enough complete observations. Missing values are not replaced by zero.
- **Edits to Python/config during development:** stop and restart the server. The local configuration disables the file watcher; restarting discards the in-memory workspace.

## Run validation

From the application directory and active virtual environment:

```powershell
python -m pip install -r requirements-dev.txt
python -m pip check
python -m pytest -q
python -m playwright install chromium
```

With the application already running on loopback, use `python tests/browser_qa.py` in a second terminal to run browser checks and save screenshots under `browser-artifacts/`. The tests use only the bundled fictional sample and explicit QA fixtures. See `docs/AUDIT.md` for the prototype audit.
