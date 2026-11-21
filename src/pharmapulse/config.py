"""Central settings. Secrets come from .env only (never hard-code keys)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

RAW_DIR = ROOT / "data" / "raw"
CACHE_DIR = ROOT / "data" / "cache"
REPORT_DIR = ROOT / "reports"
SQL_DIR = ROOT / "sql"

BASE_URL = "https://api.fda.gov"
API_KEY = os.getenv("OPENFDA_API_KEY", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

# Verify current limits on https://open.fda.gov/apis/authentication/ before heavy use.
# Reported limits (third-party summary, re-check): 240 requests/min; 1,000/day per IP
# without a key; 120,000/day with a free key.
MIN_INTERVAL_S = 0.3        # ~200 requests/min, safely under 240/min
MAX_PER_PAGE = 100          # shortages docs state a max of 100 per call
MAX_SKIP = 25000            # openFDA caps skip; check docs if you ever hit it

ENDPOINTS = {
    "enforcement": "/drug/enforcement.json",   # drug recalls
    "shortages": "/drug/shortages.json",       # drug shortages
    "event": "/drug/event.json",               # FAERS adverse events (aggregates only)
}
SORTS = {"enforcement": "report_date:desc", "shortages": None}
