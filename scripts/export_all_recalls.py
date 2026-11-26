"""Export every recall's text from PostgreSQL to a CSV for the full LLM run (public FDA text only).
  python scripts/export_all_recalls.py
"""
import _bootstrap  # noqa: F401
import argparse
import csv
from pathlib import Path

import psycopg2

from pharmapulse import config


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/work/all_recalls.csv")
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with psycopg2.connect(config.DATABASE_URL) as conn, conn.cursor() as cur, out.open("w", encoding="utf-8", newline="") as fh:
        cur.execute("SELECT recall_number, product_description, reason_for_recall FROM dw.fact_recall "
                    "WHERE product_description IS NOT NULL AND reason_for_recall IS NOT NULL ORDER BY recall_number")
        w = csv.writer(fh)
        w.writerow(["recall_number", "product_description", "reason_for_recall"])
        n = 0
        for row in cur:
            w.writerow(row)
            n += 1
    print(f"Wrote {n} recalls to {out}")


if __name__ == "__main__":
    main()
