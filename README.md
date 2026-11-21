# PharmaPulse: Drug Supply and Safety Risk Intelligence

> Work in progress (Phase 2 of 10). Final README is written in Phase 10.

**Problem.** Hospital and pharmacy procurement teams get little warning about drug shortages, quality recalls and
safety signals. The information is scattered across public sources and free-text notices.

## Data sources (record real values after your first pull)
| Source | Endpoint | Pull date | Records | Terms |
|---|---|---|---|---|
| openFDA drug enforcement (recalls) | `/drug/enforcement.json` | [CONFIRM: from data/raw/manifest.json] | [CONFIRM NUMBER] | https://open.fda.gov/terms/ |
| openFDA drug shortages | `/drug/shortages.json` | [CONFIRM] | [CONFIRM NUMBER] | https://open.fda.gov/terms/ |
| openFDA FAERS (aggregated counts only) | `/drug/event.json` | [CONFIRM] | [CONFIRM NUMBER] | https://open.fda.gov/terms/ |

No patient-identifiable data and no raw adverse-event narratives are stored. Voluntary adverse-event reports do not
prove causation. This is an analytics demo, not medical or regulatory advice.

## Quick start (Windows PowerShell)
    python -m venv .venv ; .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    copy .env.example .env      # then edit .env
    pytest -q
    python scripts/pull_data.py --max-records 200
    python scripts/profile_data.py
    python scripts/load_postgres.py
