"""Print a summary of what is in the database (no secrets, no raw narratives).

  python scripts/inspect_db.py
Also writes reports/db_summary.txt so you can paste it into notes / the README.
"""
import _bootstrap  # noqa: F401
import sys

import psycopg2

from pharmapulse import config

QUERIES = [
    ("Row counts", """
        SELECT 'dim_drug' AS table_name, count(*) AS rows FROM dw.dim_drug
        UNION ALL SELECT 'dim_manufacturer', count(*) FROM dw.dim_manufacturer
        UNION ALL SELECT 'fact_recall', count(*) FROM dw.fact_recall
        UNION ALL SELECT 'fact_shortage (episodes)', count(*) FROM dw.fact_shortage
        UNION ALL SELECT 'fact_adverse_event_agg', count(*) FROM dw.fact_adverse_event_agg"""),
    ("Recalls by classification", """
        SELECT coalesce(classification, '(none)') AS classification, count(*) AS recalls,
               round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS pct
        FROM dw.fact_recall GROUP BY 1 ORDER BY 2 DESC"""),
    ("Recalls by drug-name source (official vs guessed)", """
        SELECT drug_name_source, count(*) AS recalls,
               round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS pct
        FROM dw.fact_recall GROUP BY 1 ORDER BY 2 DESC"""),
    ("dim_drug by name source", """
        SELECT name_source, count(*) AS distinct_drug_names FROM dw.dim_drug GROUP BY 1 ORDER BY 2 DESC"""),
    ("Drug names that appear in BOTH recalls and shortages", """
        SELECT (SELECT count(DISTINCT drug_key) FROM dw.fact_shortage) AS drugs_with_shortage,
               (SELECT count(DISTINCT drug_key) FROM dw.fact_shortage
                 WHERE drug_key IN (SELECT drug_key FROM dw.fact_recall WHERE drug_key IS NOT NULL)) AS of_those_with_a_recall"""),
    ("15 most frequent GUESSED drug names (check for junk)", """
        SELECT d.drug_name_clean, count(*) AS recalls
        FROM dw.fact_recall r JOIN dw.dim_drug d USING (drug_key)
        WHERE r.drug_name_source = 'parsed' GROUP BY 1 ORDER BY 2 DESC LIMIT 15"""),
    ("Shortage episodes by status", """
        SELECT status, count(*) AS episodes, round(avg(n_records), 1) AS avg_records_per_episode
        FROM dw.fact_shortage GROUP BY 1 ORDER BY 2 DESC"""),
    ("Shortage episode duration in days (resolved vs still open)", """
        SELECT CASE WHEN end_date IS NULL THEN 'open (to today)' ELSE 'resolved' END AS kind,
               count(*) AS episodes, round(avg(duration_days)) AS avg_days,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_days) AS median_days,
               max(duration_days) AS max_days
        FROM mart.shortage_durations GROUP BY 1"""),
    ("Recalls per classification year (last 8 years)", """
        SELECT dd.year, count(*) AS recalls
        FROM dw.fact_recall r JOIN dw.dim_date dd ON dd.date_key = r.classification_date_key
        GROUP BY 1 ORDER BY 1 DESC LIMIT 8"""),
    ("Recalls with no classification date", """
        SELECT count(*) AS recalls_without_classification_date FROM dw.fact_recall WHERE classification_date_key IS NULL"""),
    ("Manufacturers by number of recalls", """
        SELECT count(*) FILTER (WHERE recalls >= 1) AS with_1_plus,
               count(*) FILTER (WHERE recalls >= 5) AS with_5_plus,
               count(*) FILTER (WHERE recalls >= 20) AS with_20_plus
        FROM mart.manufacturer_recall_summary"""),
]


def fmt(cur) -> str:
    cols = [d[0] for d in cur.description]
    rows = [[("" if v is None else str(v)) for v in r] for r in cur.fetchall()]
    widths = [max(len(c), *(len(r[i]) for r in rows)) if rows else len(c) for i, c in enumerate(cols)]
    line = lambda vals: "  ".join(v.ljust(w) for v, w in zip(vals, widths))
    return "\n".join([line(cols), line(["-" * w for w in widths])] + [line(r) for r in rows])


def main():
    if not config.DATABASE_URL:
        sys.exit("DATABASE_URL is empty. Check .env.")
    out = []
    with psycopg2.connect(config.DATABASE_URL) as conn, conn.cursor() as cur:
        for title, sql in QUERIES:
            cur.execute(sql)
            out.append(f"== {title}\n{fmt(cur)}\n")
    text = "\n".join(out)
    print(text)
    config.REPORT_DIR.mkdir(exist_ok=True)
    (config.REPORT_DIR / "db_summary.txt").write_text(text, encoding="utf-8")
    print(f"Saved to {config.REPORT_DIR / 'db_summary.txt'}")


if __name__ == "__main__":
    main()