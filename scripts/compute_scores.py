"""Final explainable risk scores as of a date (default: the day after the latest recall), with every component visible.
  python scripts/compute_scores.py
Writes data/work/risk_manufacturer.csv and data/work/risk_drug.csv (sorted, with component contributions and a 'why' text).
"""
import _bootstrap  # noqa: F401
import argparse
import json
from pathlib import Path

import pandas as pd

from pharmapulse.risk import (WEIGHTS_DRUG_FINAL, WEIGHTS_MFR, ae_components, features_asof, make_events, score)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", default="data/work/risk_inputs")
    ap.add_argument("--asof", default=None)
    ap.add_argument("--min-recalls", type=int, default=1)
    args = ap.parse_args()
    d = Path(args.inputs)
    recalls, shortages = pd.read_csv(d / "recalls.csv"), pd.read_csv(d / "shortages.csv")
    ae = pd.read_csv(d / "adverse_events.csv")
    g = json.loads((d / "faers_global.json").read_text(encoding="utf-8") or "{}")
    for level, weights in (("manufacturer", WEIGHTS_MFR), ("drug", WEIGHTS_DRUG_FINAL)):
        ev = make_events(recalls, shortages, level)
        asof = pd.Timestamp(args.asof) if args.asof else ev["date"].max() + pd.Timedelta(days=1)
        aec = ae_components(ae, g.get("reactions", {}), g.get("db_total_reports", 0)) if level == "drug" and len(ae) else None
        sc = score(features_asof(ev, asof), weights)             # the AE screening is NOT part of the score
        sc = sc[sc["n_recalls_total"] >= args.min_recalls]
        if level == "drug":
            sc["ae_assessed"] = sc.index.isin(aec.index) if aec is not None else False
            sc["ae_screening_share_not_scored"] = aec.reindex(sc.index) if aec is not None else None
        out = Path(f"data/work/risk_{level}.csv")
        sc.to_csv(out)
        print(f"\n{level.upper()} risk scores as of {asof.date()} ({len(sc)} entities) -> {out}")
        print("weights:", weights)
        cols = ["score", "n_recalls_36m", "n_recalls_12m", "n_supply_36m", "why"]
        print(sc[cols].head(10).round(1).to_string())
    print("\nThe drug score uses exactly the backtested weights; adverse-event screening is shown separately "
          "(scripts/safety_signals.py) and is not part of the score. Screening only: voluntary reports do not prove causation.")


if __name__ == "__main__":
    main()
