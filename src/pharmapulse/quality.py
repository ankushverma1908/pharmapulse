"""Data-quality checks. Every number is computed from the data actually pulled."""
from __future__ import annotations

from collections import Counter

VALID_CLASSES = {"Class I", "Class II", "Class III"}


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def profile_fields(records: list[dict]) -> dict[str, float]:
    """Share of records (0-100) where each top-level field is non-empty."""
    if not records:
        return {}
    counts: Counter = Counter()
    for r in records:
        for k, v in r.items():
            if not _empty(v):
                counts[k] += 1
    n = len(records)
    return {k: round(100 * c / n, 1) for k, c in sorted(counts.items())}


def _generic_name(rec: dict):
    names = (rec.get("openfda") or {}).get("generic_name")
    return names[0] if names else rec.get("generic_name")


def check_enforcement(records: list[dict]) -> dict:
    n = len(records)
    out: dict = {"records": n, "issues": []}
    if n == 0:
        out["issues"].append("no records")
        return out
    nums = [r.get("recall_number") for r in records]
    out["duplicate_recall_numbers"] = n - len(set(nums))
    out["missing_reason_pct"] = round(100 * sum(_empty(r.get("reason_for_recall")) for r in records) / n, 1)
    out["missing_firm_pct"] = round(100 * sum(_empty(r.get("recalling_firm")) for r in records) / n, 1)
    out["invalid_classification"] = dict(Counter(
        r.get("classification") for r in records if r.get("classification") not in VALID_CLASSES))
    out["openfda_generic_name_coverage_pct"] = round(
        100 * sum(not _empty((r.get("openfda") or {}).get("generic_name")) for r in records) / n, 1)
    dates = sorted(d for d in (r.get("report_date") for r in records) if d and len(d) == 8)
    out["report_date_min"], out["report_date_max"] = (dates[0], dates[-1]) if dates else (None, None)
    out["bad_report_dates"] = n - len(dates)
    if out["duplicate_recall_numbers"]:
        out["issues"].append(f"{out['duplicate_recall_numbers']} duplicate recall_number values")
    if out["openfda_generic_name_coverage_pct"] < 50:
        out["issues"].append("low openfda.generic_name coverage: drug names will be partly "
                             "parsed from product_description")
    return out


def check_shortages(records: list[dict]) -> dict:
    n = len(records)
    out: dict = {"records": n, "issues": [], "field_fill_pct": profile_fields(records)}
    if n == 0:
        out["issues"].append("no records")
        return out
    out["generic_name_coverage_pct"] = round(
        100 * sum(not _empty(_generic_name(r)) for r in records) / n, 1)
    if out["generic_name_coverage_pct"] < 80:
        out["issues"].append("generic_name missing on >20% of shortage records")
    return out
