"""Aggregated FAERS counts for the top-N drugs (no patient-level records, no narratives).

Per drug: total reports, serious reports, top reaction terms (all / serious only).
Use --until YYYYMMDD to build a point-in-time dataset for the backtest (avoids leakage).

  python scripts/pull_faers_counts.py --top 50
"""
import _bootstrap  # noqa: F401
import argparse
import json
from collections import Counter

from pharmapulse import config
from pharmapulse.openfda import OpenFDAClient

EP = config.ENDPOINTS["event"]
REACTION_FIELD = "patient.reaction.reactionmeddrapt.exact"


def total(resp) -> int:
    return resp.get("meta", {}).get("results", {}).get("total", 0)


def top_generic_names(n: int) -> list[str]:
    counts: Counter = Counter()
    for name in ("enforcement", "shortages"):
        p = config.RAW_DIR / f"{name}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            rec = json.loads(line)
            names = (rec.get("openfda") or {}).get("generic_name") or [rec.get("generic_name")]
            if names and names[0]:
                counts[names[0].upper()] += 1
    return [k for k, _ in counts.most_common(n)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=50)
    ap.add_argument("--until", default=None, help="YYYYMMDD cut-off on receivedate")
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    client = OpenFDAClient(use_cache=not args.refresh)
    if not client.api_key:
        raise SystemExit("No OPENFDA_API_KEY found. Open .env, set OPENFDA_API_KEY=<your key> on one line "
                         "(no spaces or quotes), save, and run again. Cached requests are reused.")
    clause = f" AND receivedate:[19000101 TO {args.until}]" if args.until else ""
    names = top_generic_names(args.top)
    if not names:
        raise SystemExit("No drug names found. Run pull_data.py first.")

    out_rows, skipped = [], []
    for name in names:
        base = f'patient.drug.openfda.generic_name.exact:"{name}"{clause}'
        n_all = total(client.get(EP, {"search": base, "limit": 1}))
        if n_all == 0:
            skipped.append(name)   # exact-match case or name may differ; inspect manually
            continue
        n_ser = total(client.get(EP, {"search": base + " AND serious:1", "limit": 1}))
        all_r = client.get(EP, {"search": base, "count": REACTION_FIELD, "limit": 100}).get("results", [])
        ser_r = {r["term"]: r["count"] for r in client.get(
            EP, {"search": base + " AND serious:1", "count": REACTION_FIELD, "limit": 100}).get("results", [])}
        for r in all_r:
            out_rows.append({"drug": name, "drug_total_reports": n_all, "drug_serious_reports": n_ser,
                             "reaction": r["term"], "reports": r["count"],
                             "serious_reports": ser_r.get(r["term"], 0)})
        print(f"{name}: {n_all} reports")

    config.RAW_DIR.mkdir(parents=True, exist_ok=True)
    with (config.RAW_DIR / "faers_drug_reaction.jsonl").open("w", encoding="utf-8") as f:
        for row in out_rows:
            f.write(json.dumps(row) + "\n")
    print(f"Wrote {len(out_rows)} drug-reaction rows. Drugs with 0 reports (check name/case): {skipped}")
    glob_search = f"receivedate:[19000101 TO {args.until}]" if args.until else None
    db_total = total(client.get(EP, {"search": glob_search, "limit": 1}))
    glob = client.get(EP, {"search": glob_search, "count": REACTION_FIELD, "limit": 1000}).get("results", [])

    (config.RAW_DIR / "faers_global.json").write_text(json.dumps(
        {"db_total_reports": db_total, "until": args.until,
         "reactions": {r["term"]: r["count"] for r in glob}}))
    print(f"HTTP calls: {client.calls_made}, cache hits: {client.cache_hits}")


if __name__ == "__main__":
    main()
