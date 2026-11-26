"""Load the full-run LLM answers into PostgreSQL (table dw.recall_llm; survives star-schema rebuilds).
  python scripts/load_llm_results.py --input data/work/llm_full__gemini-3.1-flash-lite__v2.jsonl
"""
import _bootstrap  # noqa: F401
import argparse
import json
from collections import Counter

import psycopg2
from psycopg2.extras import execute_values

from pharmapulse import config

DDL = """CREATE TABLE IF NOT EXISTS dw.recall_llm (
  recall_number text PRIMARY KEY, reason_category text NOT NULL, active_ingredient text, confidence text,
  model text, prompt_version text, loaded_at timestamptz DEFAULT now());"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    args = ap.parse_args()
    rows = [json.loads(l) for l in open(args.input, encoding="utf-8") if l.strip()]
    good = [r for r in rows if "error" not in r and "reason_category" in r]
    valid = [r for r in good if r.get("recall_number")]
    no_id = len(good) - len(valid)
    if no_id:
        print(f"WARNING: {no_id} valid answer(s) have no recall_number and were skipped (see diagnose command).")
    seen, uniq = set(), []
    for r in valid:                                   # keep the first answer per recall_number
        if r["recall_number"] not in seen:
            seen.add(r["recall_number"])
            uniq.append(r)
    if len(uniq) != len(valid):
        print(f"WARNING: {len(valid) - len(uniq)} duplicate recall_number answer(s) dropped.")
    valid = uniq
    with psycopg2.connect(config.DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(DDL)
        cur.execute("TRUNCATE dw.recall_llm")
        execute_values(cur, "INSERT INTO dw.recall_llm (recall_number, reason_category, active_ingredient, confidence, "
                            "model, prompt_version) VALUES %s",
                       [(r["recall_number"], r["reason_category"], r.get("active_ingredient"), r.get("confidence"),
                         r.get("model"), r.get("prompt")) for r in valid])
        cur.execute("SELECT count(*) FROM dw.fact_recall")
        total = cur.fetchone()[0]
    print(f"Loaded {len(valid)} valid answers of {len(rows)} lines; {total} recalls in dw.fact_recall; "
          f"recalls WITHOUT an answer: {total - len(valid)}")
    print("Predicted category counts (model output, NOT ground truth; contamination is over-predicted, see the error analysis):")
    for k, v in Counter(r["reason_category"] for r in valid).most_common():
        print(f"  {k:24} {v:>6}  {100 * v / len(valid):5.1f}%")
    print(f"Answers with no active ingredient (null): {sum(1 for r in valid if not r.get('active_ingredient'))}")


if __name__ == "__main__":
    main()
