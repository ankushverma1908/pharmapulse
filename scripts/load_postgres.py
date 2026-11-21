"""Load data/raw/* into PostgreSQL, build the star schema + marts, run a quality gate.

  python scripts/load_postgres.py
"""
import _bootstrap  # noqa: F401
import argparse
import json
import sys

import psycopg2
from psycopg2.extras import Json, execute_values

from pharmapulse import config

RAW_TABLES = {"enforcement": "raw.enforcement_raw", "shortages": "raw.shortages_raw",
              "faers_drug_reaction": "raw.faers_drug_reaction_raw"}


def run_sql_file(cur, name):
    cur.execute((config.SQL_DIR / name).read_text(encoding="utf-8"))


def load_jsonl(cur, table, path) -> int:
    cur.execute(f"TRUNCATE {table} RESTART IDENTITY")
    batch, n = [], 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            batch.append((Json(json.loads(line)),))
            if len(batch) >= 1000:
                execute_values(cur, f"INSERT INTO {table} (payload) VALUES %s", batch)
                n += len(batch)
                batch = []
    if batch:
        execute_values(cur, f"INSERT INTO {table} (payload) VALUES %s", batch)
        n += len(batch)
    return n


def scalar(cur, sql):
    cur.execute(sql)
    return cur.fetchone()[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-gate", action="store_true", help="skip the quality gate")
    args = ap.parse_args()
    if not config.DATABASE_URL:
        sys.exit("DATABASE_URL is empty. Copy .env.example to .env and set it.")

    conn = psycopg2.connect(config.DATABASE_URL)
    try:
        with conn.cursor() as cur:
            run_sql_file(cur, "01_schema.sql")
            for name, table in RAW_TABLES.items():
                p = config.RAW_DIR / f"{name}.jsonl"
                if p.exists():
                    print(f"Loaded {load_jsonl(cur, table, p):>7} rows into {table}")
            g = config.RAW_DIR / "faers_global.json"
            if g.exists():
                cur.execute("TRUNCATE raw.faers_global_raw")
                cur.execute("INSERT INTO raw.faers_global_raw (payload) VALUES (%s)",
                            (Json(json.loads(g.read_text())),))
            m = config.RAW_DIR / "manifest.json"
            if m.exists():
                cur.execute("INSERT INTO raw.pull_manifest (payload) VALUES (%s)",
                            (Json(json.loads(m.read_text())),))
            run_sql_file(cur, "02_build_star.sql")
            run_sql_file(cur, "03_marts.sql")

            counts = {t: scalar(cur, f"SELECT count(*) FROM {t}") for t in
                      ["dw.dim_drug", "dw.dim_manufacturer", "dw.fact_recall", "dw.fact_shortage",
                       "dw.fact_adverse_event_agg"]}
            print("Row counts:", counts)

            problems = []
            if counts["dw.fact_recall"] == 0:
                problems.append("fact_recall is empty")
            n_raw_sh = scalar(cur, "SELECT count(*) FROM stg_shortage")
            if n_raw_sh:
                null_start = scalar(cur, "SELECT count(*) FROM stg_shortage WHERE started IS NULL")
                null_drug = scalar(cur, "SELECT count(*) FROM stg_shortage2 WHERE drug_name IS NULL")
                print(f"Shortage records: {n_raw_sh} -> episodes: {counts['dw.fact_shortage']} "
                      f"(null start dates: {null_start}, null drug names: {null_drug})")
                if null_start / n_raw_sh > 0.2:
                    problems.append(f"{null_start}/{n_raw_sh} shortage records have no parseable start date")
                if null_drug / n_raw_sh > 0.2:
                    problems.append(f"{null_drug}/{n_raw_sh} shortage records have no drug name")
            n_rec = counts["dw.fact_recall"]
            if n_rec:
                parsed = scalar(cur, "SELECT count(*) FROM dw.fact_recall WHERE drug_name_source = 'parsed'")
                no_drug = scalar(cur, "SELECT count(*) FROM dw.fact_recall WHERE drug_key IS NULL")
                print(f"Recalls with a PARSED (not official) drug name: {parsed}/{n_rec}; no drug name: {no_drug}")
            if problems and not args.no_gate:
                conn.rollback()
                sys.exit("QUALITY GATE FAILED (nothing committed):\n- " + "\n- ".join(problems))
        conn.commit()
        print("Done. Committed.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
