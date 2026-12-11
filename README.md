# DPR Cross-Checker

**Chainage-anchored cross-document checking of National Highway Detailed Project Reports (DPRs)**

> **Findings are machine-generated and are for review by NHAI officers. This tool assists the reviewer. It does not approve, reject or certify a DPR.**

---

## 1. The problem

A DPR runs to thousands of pages, and the same facts appear in many places: report text, technical schedules, drawings, BOQ and cost estimates. Review is largely manual and sample-based, so these documents drift out of sync, and errors tend to surface only at the execution stage.

## 2. What this tool does

It converts DPR documents into one structured **register keyed by chainage**, then runs deterministic checks across it. Every finding is an observation with:

- severity (Critical, Major, Minor, Advisory)
- the source file, page, table or drawing reference, and the value as written
- the second source it conflicts with
- the requirement relied on (an internal consistency check, or a verified citation)
- a suggested action for the consultant
- a confidence level and the label "Machine-generated, for officer review"

Design principle: **code computes, the language model only helps with extraction and wording.** Numbers and references always come from the register.

## 3. Current status

Be clear about what works. Update this table before submission.

| Capability | Status |
|---|---|
| Parse the technical schedule (TCS schedule, digital PDF) | Working (tested on the NH-753B sample) |
| Schedule integrity checks (length, contiguity, per-code totals, one description per code) | Working |
| Read TCS drawing titles and location tables | Partial: titles are extractable as text; location tables need image or OCR reading |
| Schedule vs drawing comparison (descriptions, rows, totals) | In progress |
| BOQ arithmetic checks | Planned |
| Reviewer interface (split-screen evidence view) | Planned |
| Excel export of observations | Planned |
| Error-injection accuracy test | Planned |


## 5. How it works

```
PDF / Excel  ->  Ingest  ->  Extract (with page + table provenance)
             ->  Chainage register  ->  Reconcile across documents
             ->  Rule engine (YAML rules)  ->  Observations
             ->  Reviewer UI / Excel export
```

Key ideas:

- **Chainage is the key.** `116+670` is stored as 116670 m so documents can be matched.
- **Provenance everywhere.** Each extracted value keeps its file, page and table reference.
- **Rules are data.** Checks and their references live in versioned YAML files (`rules/`), so updating a requirement means editing a rule.
- **No citation, no observation.** Findings without evidence are dropped and logged.
- **Unverified clauses stay as drafts.** No IRC/MoRTH clause or numeric limit is used unless it has been verified against a licensed copy.

See `docs/architecture.md`, `docs/design.md` and `docs/rules.md` for details.

## 6. Repository layout

```
dpr-cross-checker/
  README.md
  src/
    ingest/            # file typing, page splitting
    extract/           # schedule, drawing, BOQ extractors
    register/          # schema, chainage utilities
    reconcile/         # cross-document matching
    engine/            # rule runner and check functions
    observations/      # schema and generator
  rules/               # YAML rule files
  ui/                  # reviewer interface
  eval/                # error-injection test and metrics
  tests/
  data/                # NOT committed: sample DPR data (see section 9)
  outputs/             # generated observations and reports
```

Adjust this to match the actual repository before submitting.

## 7. Setup

Requirements: Python 3.10 or later, and Poppler (`pdftotext`, `pdfinfo`) installed.

```bash
git clone <repository-url>
cd dpr-cross-checker
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Suggested `requirements.txt` contents: `pdfplumber`, `pymupdf`, `pandas`, `pyyaml`, `openpyxl`, `streamlit` (add OCR or vision dependencies if used).

## 8. Usage

Place the input files in `data/` (not committed), then run:

```bash
# 1. Parse the schedule and run integrity checks
python -m src.extract.schedule data/TCS_Schedule.pdf --out outputs/schedule.json

# 2. Compare schedule with drawings
python -m src.reconcile.compare --schedule outputs/schedule.json \
    --drawings data/TCS_Drawings.pdf --out outputs/observations.json

# 3. Export observations
python -m src.observations.export outputs/observations.json --xlsx outputs/observations.xlsx

# 4. Launch the reviewer interface
streamlit run ui/app.py
```

These commands are the intended interface. Replace them with the real module names once the code is written, and remove any step that does not exist.

## 9. Data and confidentiality

The sample DPR material was provided by NHAI solely for this hackathon. It must not be shared, published or used for any other purpose.

- Sample files are **not** included in this repository.
- Do not commit screenshots or extracts of the sample data to any public location.
- If a hosted language model is used anywhere in the pipeline, it is stated here: `<none / name and what data it receives>`.
- The production design is fully local: no document content leaves the deployment.

## 10. Evaluation

To measure accuracy, the harness in `eval/` copies the data, injects known errors (changed lengths, shifted chainages, altered descriptions, changed totals), runs the pipeline, and reports per error type how many were detected, missed, and falsely flagged.

| Error type | Injected | Detected | Missed | False positives | Precision | Recall |
|---|---|---|---|---|---|---|
| Length changed | | | | | | |
| Chainage shifted (gap) | | | | | | |
| Description swapped | | | | | | |
| Total altered | | | | | | |

Fill in from the real run. Do not publish numbers that were not measured.

## 11. Limitations

- Drawing tables in CAD-exported PDFs are often not in the text layer and need image or OCR reading, which is less reliable.
- The sample covers cross-section schedules and drawings. Structures, BOQ, cost estimates and geometric design checks are not yet covered.
- No compliance check against IRC or MoRTH clauses is claimed. Clause-based rules remain drafts until verified.
- Matching thresholds and tolerances have been tuned on one project only.
- "No findings" means no discrepancy was found by the implemented checks. It does not mean the DPR is compliant.

## 12. Roadmap

1. Complete schedule-to-drawing comparison and the reviewer interface.
2. Add structure schedules, BOQ and cost estimate checks.
3. Add geometric design compliance rules after clause verification.
4. DPR version comparison to track resolved observations.
5. Cross-project analysis of recurring error patterns and integration with NHAI systems.

## 13. Deliverables map

| Hackathon deliverable | Where |
|---|---|
| Concept note | `docs/concept_note.md` |
| Working prototype | `src/`, `ui/` |
| Sample outputs with evidence | `outputs/observations.csv`, `outputs/observations.json` |
| Technical documentation | `docs/architecture.md`, `docs/design.md`, `docs/rules.md`, section 10 above |
| Source code | this repository |

## 14. Deployment (Render free tier)

The app is configured as a single Docker container that serves both the FastAPI backend and the built React frontend.

### Render Blueprint
A `render.yaml` at the repo root defines a free Docker web service:

- `plan: free`
- `healthCheckPath: /health`
- Env vars: `DPR_DB_PATH=/tmp/dpr.db`, `PYTHONPATH=.`

### Deploy steps

1. Push this repository to GitHub.
2. In the Render dashboard, click **"New +"** → **"Blueprint"**, connect your GitHub repo, and select `render.yaml`.
3. Render builds the Docker image (Node stage builds the React frontend; Python stage serves it) and deploys.
4. Verify:
   ```bash
   curl https://<your-service>.onrender.com/health
   # → {"status":"ok"}
   curl https://<your-service>.onrender.com/
   # → serves the React SPA
   ```

### Free-tier limitation

On Render's free tier the filesystem is ephemeral and the service spins down after inactivity. `DPR_DB_PATH=/tmp/dpr.db` therefore resets on every container spin-down/redeploy — SQLite observations and officer decisions do **not** persist across deploys. For persistent storage, upgrade to a paid Render plan with a persistent disk, or accept that data is ephemeral on the free tier.

## 15. Licence and acknowledgements

Licence: `<choose, or "All rights reserved for the hackathon submission">`

Built for the NHAI Innovation Hackathon 8.0. Uses open-source libraries including pdfplumber, PyMuPDF, pandas and Streamlit.
