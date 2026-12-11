# Release verification

## Verified

- Python 3.14.9, Linux x86-64, isolated project `.venv`. `pip check`: no broken requirements. Resolved binary wheels for the pinned runtime dependency set for CPython 3.14 on Windows x64; this is **not** a native Windows run.
- `python -m pytest -q`: **51 passed, 0 failed**. Covers CSV shape/encoding/size/date/missingness/duplicate/unit checks; explicit conversions; empty and one-observation cases; longitudinal, reference, team, radar and correlation branches; effect sizes and reliability; export readback and preservation of the original sample records.
- Playwright/Chromium 159.0.8154.6: all nine routes, Plotly rendering, local Inter and Lucide assets, lower-is-better sprint interpretation, paired analysis, team completion and heatmap; browser PDF and XLSX downloads reopened; mixed valid/invalid CSV acknowledged and imported; athlete creation/edit; observation add/edit/guarded delete with CSV readback; protocol approval and SEM/MDC readback; athlete/unit filters; guarded workspace clear. Tested real Light/Dark switching and an approximately phone-width layout. No non-loopback requests, browser exceptions, or HTTP errors during the completed browser test.
- Reopened each generated report with an independent reader: PDF (pypdf, expected text/chart), DOCX (paragraphs/table/chart), PPTX (slides/table/expected content), XLSX (sheet names and exact filtered rows, chart, and literal formula-like strings). Visually checked a rendered PDF first page. Microsoft Office rendering and non-Latin PDF typography were not verified.
- HTTP `/_stcore/health` returned `ok`; socket inspection saw port 8501 listening on `127.0.0.1` only. Telemetry disabled in configuration and in the exact startup command. No deployment or tunnel used. No private records used in QA.
- The original sample, four demo exports, and initial archive were compared against the pre-change backup and matched. Production inputs were never used or transferred.

## Known scope limits

No automatic persistence, app-level login/encryption, same-day repeated trials, historical roster memberships, normative rankings or readiness scores. Team completion is one explicit expected test per athlete for the selected window, not a calendar or longitudinal testing plan. Printable formats excerpt large scopes; use XLSX for complete data. Externally supplied SEM and reference values remain the user's responsibility. Original CSVs cannot attest to protocol equivalence. See README for full methods, risk caveats and commands.
