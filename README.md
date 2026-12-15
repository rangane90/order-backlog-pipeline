# Order Backlog Data Pipeline

[Open the live demo](https://rangane90.github.io/rangane90/backlog/) · [See the full portfolio](https://github.com/rangane90)

> **New public-data companion:** [Month-end procurement receipt evidence](https://rangane90.github.io/rangane90/backlog/real-data/) · [Method and reproduction](real_data/README-case.md). The original PO‑017 demo below remains fictional. The public case uses a separate dataset.

**What moved in the weekly backlog, and which customer commitments need a decision?** A local DuckDB pipeline compares two complete order snapshots, routes suspect data to quarantine, and exports an exception list for a planner. The records are fictional and designed to be checked by hand.

![Backlog review: two delayed lines, six overdue units, and three rejected source rows; SO-017 moved 14 days](reports/backlog-review.svg)

### Planner's decision

For fictional Rheinwerk Industrial, **SO-027** has six open units and is already past its promise. Chase an updated ship date and contact the account owner. **SO-017** has twelve open units and its planned ship date moved **8 Jan → 22 Jan (+14 calendar days)**; it is due at the cutoff, not yet overdue. Ask procurement to confirm the revised ETA for **PO-017 line 1 / PART-017 at SITE-A**, then expedite or replan. This pipeline identifies affected lines; it doesn't estimate inventory shortages or whether expediting is feasible.

**Trust check:** 14 source rows on 8 Jan reconcile to 9 staged, 1 exact duplicate, 1 older version, and 3 quarantined. One prior-only line is **unobserved**, not cancelled. One apparent disappearance was actually a conflict in the current export and is marked **unknown**.

### Run locally

Requires Python 3.12. Install outside a corporate environment. The project is local-only; no database account, tenant, or API key is needed.

```bash
python -m venv .venv
# macOS/Linux: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m src.pipeline --out out
python -m pytest -q
```

If PowerShell activation is restricted, use `.\.venv\Scripts\python.exe` instead of `python`. The no-argument dates are `2027-01-01` and `2027-01-08`. Other datasets use:
```bash
python -m src.pipeline --fixtures ./data/fixtures --prior 2027-01-01 --current 2027-01-08 --out out
```

Snapshots must be exactly seven calendar days apart and agree on extraction scope and expected sites. Unverified inputs exit with code 2 before writing new outputs. Use a fresh output directory for a new business date or archive earlier outputs before replacing them. Rebuilding the synthetic inputs is optional: `python -m src.make_fixtures`.

### Evidence

| Output | Inspect |
|---|---|
| Planner queue, earliest promised date first | [planner_exceptions.csv](reports/planner_exceptions.csv) |
| One row per order line with movement and independent risk flags | [weekly_changes.csv](reports/weekly_changes.csv) |
| Dispositions, input hashes, transition counts and reliable current overdue quantity | [qa_report.json](reports/qa_report.json) |
| Rejected source rows and reasons | [quarantine.csv](reports/quarantine.csv) |
| SQL model and schemas | [changes.sql](sql/changes.sql) · [Data contract](docs/data-dictionary.md) |

The run also creates `out/backlog.duckdb` with `stg_order_snapshot`, `fct_order_week_change`, and `qa_quarantine`. CSV and JSON outputs are byte-identical across repeated runs on identical input; no claim is made that database files are byte-identical.

```mermaid
flowchart LR
  A[Weekly CSV and manifest] --> B{Hash, scope, counts and completeness agree?}
  B -->|No| C[Stop without publishing a comparison]
  B -->|Yes| D[Normalize types and deduplicate]
  D --> E[Quarantine conflicting or invalid rows]
  D --> F[DuckDB typed stage]
  E --> G[Full outer join with quality guard]
  F --> G
  G --> H[Planner queue and QA report]
```

**Limits.** Cutoffs are UTC, delays are calendar days, and due-today is not overdue. Missing dates are never assumed equal. An unknown week-to-week change does not erase reliable current overdue evidence: the primary QA metric is `overdue_open_qty_current_evidence` (see the [data contract](docs/data-dictionary.md) for the legacy metric). This demonstration compares one pair at a time; it does not provide orchestration, historical version storage, or a full audit trust chain. The exporter is responsible for a truthful completeness attestation. Do not copy raw QA exports from real systems into a public repo.

**Data.** Hand-authored synthetic fixture, schema v1; all identifiers and business conditions are fictional. No employer extracts, customer records, or source-system logic are reused. The checked-in report is a visual summary of bundled fixture outputs, not a live report. Locally exercised on Python 3.12.16; CI checks the Windows and Linux paths on GitHub when published.
