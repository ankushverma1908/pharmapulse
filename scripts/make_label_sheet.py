"""Build the 100-record hand-labelling workbook (60 random + 40 targeted), separate from the 50 test records.

  python scripts/make_label_sheet.py
Outputs (all in data/work, not committed):
  label_sheet.xlsx   <- YOU fill this in (columns D and E). Contains NO model output.
  label_pool_100.csv <- same records as CSV, used later as model input
  label_pool_key.csv <- which records were random vs targeted (kept apart so labelling stays blind to it)
"""
import _bootstrap  # noqa: F401
import argparse
import csv
from pathlib import Path

import psycopg2

from pharmapulse import config
from pharmapulse.labelling import GUIDE_TEXT, TARGET_QUOTAS, build_xlsx, select_records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--n-random", type=int, default=60)
    ap.add_argument("--exclude", nargs="*", default=["data/work/sample_50.csv"])
    ap.add_argument("--out-dir", default="data/work")
    ap.add_argument("--force", action="store_true", help="overwrite an existing label sheet (ERASES your labels)")
    args = ap.parse_args()

    if (Path(args.out_dir) / "label_sheet.xlsx").exists() and not args.force:
        raise SystemExit("data/work/label_sheet.xlsx already exists and may contain your labels. "
                         "Nothing was changed. Use --force only if you really want to start over.")

    exclude = set()
    for f in args.exclude:
        with open(f, encoding="utf-8", newline="") as fh:
            exclude |= {r["recall_number"] for r in csv.DictReader(fh)}

    with psycopg2.connect(config.DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute("SELECT recall_number, product_description, reason_for_recall FROM dw.fact_recall")
        rows = [dict(zip(["recall_number", "product_description", "reason_for_recall"], r)) for r in cur]

    chosen, info = select_records(rows, args.n_random, TARGET_QUOTAS, args.seed, exclude)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    build_xlsx(out / "label_sheet.xlsx", chosen)
    with (out / "label_pool_100.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["recall_number", "product_description", "reason_for_recall"])
        w.writeheader()
        w.writerows(chosen)
    with (out / "label_pool_key.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["recall_number", "draw", "keyword_group"])
        for r in chosen:
            w.writerow([r["recall_number"], *info[r["recall_number"]]])
    Path("docs").mkdir(exist_ok=True)
    Path("docs/labelling_guide.md").write_text("```\n" + GUIDE_TEXT + "```\n", encoding="utf-8")
    n_r = sum(1 for v in info.values() if v[0] == "random")
    print(f"Wrote {len(chosen)} records ({n_r} random, {len(chosen) - n_r} targeted; {len(exclude)} excluded) to {out}")
    print("Open data/work/label_sheet.xlsx and fill columns D and E. Do not look at any model output first.")


if __name__ == "__main__":
    main()
