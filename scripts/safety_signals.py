"""Adverse-event SCREENING table (proportional reporting ratio) for the drugs whose FAERS counts were pulled.
FAERS reports are voluntary and do not prove that a drug caused a reaction. Screening only.
  python scripts/safety_signals.py
"""
import _bootstrap  # noqa: F401
import argparse
import json
from pathlib import Path

import pandas as pd

from pharmapulse.risk import safety_table


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", default="data/work/risk_inputs")
    args = ap.parse_args()
    d = Path(args.inputs)
    ae = pd.read_csv(d / "adverse_events.csv")
    g = json.loads((d / "faers_global.json").read_text(encoding="utf-8") or "{}")
    t = safety_table(ae, g.get("reactions", {}), g.get("db_total_reports", 0))
    out = Path("data/work/safety_signals.csv")
    t.to_csv(out, index=False)
    n, testable = len(t), int(t["testable"].sum())
    flagged, reliable = t[t["screening_signal"]], t[t["passes_guards"]]
    print(f"{n} drug-reaction pairs; {testable} testable (reaction found in the pulled global list).")
    print(f"Meet the basic screening criteria (>=3 reports, PRR>=2, chi-square>=4): {len(flagged)} pairs "
          f"({100 * len(flagged) / max(testable, 1):.0f}% of testable) across {flagged['drug'].nunique()} of {t['drug'].nunique()} drugs.")
    print(f"After guards (>=1,000 total reports; no suspect report profile; not a fluid/carrier): {len(reliable)} pairs across "
          f"{reliable['drug'].nunique()} drugs.")
    per = t.groupby("drug").agg(total_reports=("drug_total_reports", "first"), terms_at_high_share=("terms_at_high_share", "first"),
                                fluid=("fluid_or_carrier", "first"), flagged=("screening_signal", "sum"), passes=("passes_guards", "sum")).reset_index()
    excl = per[(per["total_reports"] < 1000) | (per["terms_at_high_share"] >= 15) | per["fluid"]]
    print(f"\nDrugs excluded by a guard ({len(excl)}):")
    print(excl.sort_values("total_reports").to_string(index=False))
    cols = ["drug", "reaction", "reports", "serious_pct", "prr", "chi2"]
    print("\nTop screening flags that pass the guards, by PRR (still confounded by indication, co-listed products and reporting):")
    print(reliable.sort_values("prr", ascending=False)[cols].head(15).round(2).to_string(index=False))
    print("\nSCREENING ONLY: voluntary reports; a flag is a prompt to look closer, not evidence of causation.")


if __name__ == "__main__":
    main()
