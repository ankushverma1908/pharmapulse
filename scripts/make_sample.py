"""Draw a reproducible random sample of recalls from PostgreSQL into a CSV (public FDA text only).

  python scripts/make_sample.py --n 50 --seed 42 --out data/work/sample_50.csv
Use a DIFFERENT seed (and exclude earlier samples) for the 100 records you hand-label in Phase 4.
"""
import _bootstrap  # noqa: F401
import argparse
import csv
from pathlib import Path

import psycopg2

from pharmapulse import config


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed", default="42")
    ap.add_argument("--out", default="data/work/sample_50.csv")
    ap.add_argument("--exclude", nargs="*", default=[], help="CSV files whose recall_numbers must be excluded")
    args = ap.parse_args()

    excluded = set()
    for f in args.exclude:
        with open(f, encoding="utf-8", newline="") as fh:
            excluded |= {r["recall_number"] for r in csv.DictReader(fh)}

    sql = """SELECT recall_number, product_description, reason_for_recall
             FROM dw.fact_recall
             WHERE product_description IS NOT NULL AND reason_for_recall IS NOT NULL
             ORDER BY md5(recall_number || %s)"""
    rows = []
    with psycopg2.connect(config.DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(sql, (str(args.seed),))
        for r in cur:
            if r[0] not in excluded:
                rows.append(r)
            if len(rows) >= args.n:
                break
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["recall_number", "product_description", "reason_for_recall"])
        w.writerows(rows)
    print(f"Wrote {len(rows)} recalls to {out} (seed={args.seed}, excluded={len(excluded)})")


if __name__ == "__main__":
    main()
