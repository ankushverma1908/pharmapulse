"""Export the tables the risk score needs from PostgreSQL to CSV (public FDA data + model outputs).
  python scripts/export_risk_inputs.py
"""
import _bootstrap  # noqa: F401
import json
from pathlib import Path

import pandas as pd
import psycopg2

from pharmapulse import config

OUT = Path("data/work/risk_inputs")
Q = {
 "recalls": """SELECT r.recall_number, m.manufacturer_name_clean AS manufacturer, r.classification, r.severity_rank,
                      dd.full_date AS report_date, d.drug_name_clean AS drug_name, r.drug_name_source,
                      l.active_ingredient AS llm_ingredient, l.reason_category AS llm_category
               FROM dw.fact_recall r
               LEFT JOIN dw.dim_manufacturer m ON m.manufacturer_key = r.manufacturer_key
               LEFT JOIN dw.dim_drug d ON d.drug_key = r.drug_key
               LEFT JOIN dw.dim_date dd ON dd.date_key = r.report_date_key
               LEFT JOIN dw.recall_llm l ON l.recall_number = r.recall_number""",
 "shortages": """SELECT s.shortage_key, d.drug_name_clean AS drug_name, s.status, dd.full_date AS start_date,
                        (SELECT string_agg(m.manufacturer_name_clean, '|') FROM dw.bridge_shortage_manufacturer b
                           JOIN dw.dim_manufacturer m ON m.manufacturer_key = b.manufacturer_key
                          WHERE b.shortage_key = s.shortage_key) AS manufacturers
                 FROM dw.fact_shortage s JOIN dw.dim_drug d ON d.drug_key = s.drug_key
                 LEFT JOIN dw.dim_date dd ON dd.date_key = s.start_date_key""",
 "adverse_events": """SELECT d.drug_name_clean AS drug_name, a.reaction_term, a.reports, a.serious_reports,
                             a.drug_total_reports, a.drug_serious_reports
                      FROM dw.fact_adverse_event_agg a JOIN dw.dim_drug d ON d.drug_key = a.drug_key""",
}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with psycopg2.connect(config.DATABASE_URL) as conn:
        for name, sql in Q.items():
            with conn.cursor() as cur:                       # plain cursor: avoids pandas' SQLAlchemy warning
                cur.execute(sql)
                df = pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])
            df.to_csv(OUT / f"{name}.csv", index=False)
            print(f"{name}: {len(df)} rows")
        with conn.cursor() as cur:
            cur.execute("SELECT payload FROM raw.faers_global_raw ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
        (OUT / "faers_global.json").write_text(json.dumps(row[0] if row else {}), encoding="utf-8")
    print(f"Wrote inputs to {OUT}")


if __name__ == "__main__":
    main()
