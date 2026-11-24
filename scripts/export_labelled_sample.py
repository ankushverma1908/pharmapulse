"""Export the 100 labelled recalls + both prompts' predictions as a small, committable sample.

  python scripts/export_labelled_sample.py
Output: data/sample/labelled_recalls_100.csv  (public FDA recall text + YOUR category labels + model predictions).
Column E (active ingredient) is deliberately NOT exported: its provenance is unverified.
"""
import _bootstrap  # noqa: F401
import argparse
import csv
import json
from pathlib import Path

from pharmapulse.evaluation import read_labels


def load_preds(path):
    out = {}
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        out[r["recall_number"]] = r.get("reason_category", "")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="data/work/label_sheet.xlsx")
    ap.add_argument("--pool", default="data/work/label_pool_100.csv")
    ap.add_argument("--key", default="data/work/label_pool_key.csv")
    ap.add_argument("--v1", default="data/work/llm_label_pool_100__gemini-3.1-flash-lite__v1.jsonl")
    ap.add_argument("--v2", default="data/work/llm_label_pool_100__gemini-3.1-flash-lite__v2.jsonl")
    ap.add_argument("--out", default="data/sample/labelled_recalls_100.csv")
    args = ap.parse_args()

    labels = read_labels(args.labels).set_index("recall_number")
    text = {r["recall_number"]: r for r in csv.DictReader(open(args.pool, encoding="utf-8", newline=""))}
    draw = {r["recall_number"]: r["draw"] for r in csv.DictReader(open(args.key, encoding="utf-8", newline=""))}
    v1, v2 = load_preds(args.v1), load_preds(args.v2)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["recall_number", "draw", "my_reason_category", "v1_prediction", "v2_prediction",
                    "product_description", "reason_for_recall"])
        for rid in labels.index:
            w.writerow([rid, draw.get(rid, ""), labels.loc[rid, "my_reason_category"], v1.get(rid, ""), v2.get(rid, ""),
                        text[rid]["product_description"], text[rid]["reason_for_recall"]])
    print(f"Wrote {len(labels)} rows to {out}")


if __name__ == "__main__":
    main()
