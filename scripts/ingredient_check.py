"""Independent check of the model's active-ingredient answers against FDA's own generic names.
Nobody on this project wrote the answer key: it is openFDA's `openfda.generic_name` annotation, available for only
~18% of recalls, so the result describes THOSE recalls and is not a random sample of all recalls.
  python scripts/ingredient_check.py --input data/work/llm_full__gemini-3.1-flash-lite__v2.jsonl
"""
import _bootstrap  # noqa: F401
import argparse
import csv
import json
from collections import Counter

import psycopg2

from pharmapulse import config
from pharmapulse.ingredients import compare
from pharmapulse.evaluation import wilson

SQL = """SELECT payload->>'recall_number',
                array_to_string(ARRAY(SELECT jsonb_array_elements_text(payload->'openfda'->'generic_name')), ' / ')
         FROM raw.enforcement_raw
         WHERE jsonb_typeof(payload->'openfda'->'generic_name') = 'array'
           AND jsonb_array_length(payload->'openfda'->'generic_name') > 0"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--matcher", choices=["v1", "v2"], default="v1",
                    help="v1 = the pre-declared matcher (default); v2 = post-hoc fixes for generic artefacts. Report BOTH.")
    args = ap.parse_args()
    ver = args.matcher
    model = {}
    for line in open(args.input, encoding="utf-8"):
        r = json.loads(line)
        if "error" not in r:
            model[r["recall_number"]] = r.get("active_ingredient")
    with psycopg2.connect(config.DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(SQL)
        official = dict(cur.fetchall())
    ids = [i for i in official if i in model]
    res = Counter(compare(model[i], official[i], ver) for i in ids)
    n = len(ids)
    lo, hi = wilson(res["exact"], n)
    lines = [f"# Phase 5: ingredient extraction vs FDA's own generic names (independent key), matcher {ver}\n",
             f"Recalls with an official FDA generic name AND a valid model answer: {n}",
             f"- exact match (same ingredient set, salts and dosage forms ignored): {res['exact']} = {100 * res['exact'] / n:.1f}% "
             f"(95% CI {100 * lo:.1f}% to {100 * hi:.1f}%)",
             f"- partial overlap (some shared ingredient): {res['partial']} = {100 * res['partial'] / n:.1f}%",
             f"- no overlap: {res['none']} = {100 * res['none'] / n:.1f}%",
             f"- model gave no ingredient: {res['model_none']} = {100 * res['model_none'] / n:.1f}%",
             ("\nMatcher v2 is POST-HOC: it was written after reading mismatches (biologic suffixes, extra salt and dosage-form words). "
              "Report it only next to the pre-declared v1 figure." if ver == "v2" else "\nMatcher v1 is the pre-declared matcher."),
             "\nCaveat: only recalls the FDA could annotate are included (about 18% of all recalls), so this is NOT a random "
             "sample; accuracy on the other 82% may differ. Matching rules: pharmapulse/ingredients.py."]
    config.REPORT_DIR.mkdir(exist_ok=True)
    (config.REPORT_DIR / ("phase5_ingredient_check.md" if ver == "v1" else "phase5_ingredient_check_v2.md")).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    with open("data/work/phase5_ingredient_mismatches.csv" if ver == "v1" else "data/work/phase5_ingredient_mismatches_v2.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["recall_number", "verdict", "model_ingredient", "official_generic_name"])
        for i in ids:
            v = compare(model[i], official[i], ver)
            if v != "exact":
                w.writerow([i, v, model[i], official[i]])
    print("\nMismatches for your review: data/work/phase5_ingredient_mismatches.csv")


if __name__ == "__main__":
    main()
