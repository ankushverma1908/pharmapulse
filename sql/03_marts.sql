-- Analytics views. NOTE: views using CURRENT_DATE are for exploration only;
-- the Phase 6 backtest uses a fixed as-of date so results are reproducible.

-- 1) Recall frequency and severity per manufacturer
CREATE OR REPLACE VIEW mart.manufacturer_recall_summary AS
WITH r AS (
  SELECT fr.*, dd.full_date AS classified_date
  FROM dw.fact_recall fr LEFT JOIN dw.dim_date dd ON dd.date_key = fr.classification_date_key)
SELECT m.manufacturer_key, m.manufacturer_name_clean,
  count(*) AS recalls,
  count(*) FILTER (WHERE r.severity_rank = 3) AS class_i_recalls,
  count(*) FILTER (WHERE r.severity_rank = 2) AS class_ii_recalls,
  count(*) FILTER (WHERE r.severity_rank = 1) AS class_iii_recalls,
  sum(r.severity_rank) AS severity_points,
  round(avg(r.severity_rank)::numeric, 2) AS avg_severity,
  count(*) FILTER (WHERE r.classified_date >= CURRENT_DATE - 365) AS recalls_last_12m,
  max(r.classified_date) AS last_classified
FROM r JOIN dw.dim_manufacturer m USING (manufacturer_key)
GROUP BY m.manufacturer_key, m.manufacturer_name_clean;

-- 2) Days between consecutive recalls per manufacturer (window function)
CREATE OR REPLACE VIEW mart.recall_gaps AS
WITH r AS (
  SELECT fr.recall_key, fr.manufacturer_key, fr.severity_rank, dd.full_date AS classified_date
  FROM dw.fact_recall fr JOIN dw.dim_date dd ON dd.date_key = fr.classification_date_key)
SELECT r.*, m.manufacturer_name_clean,
  r.classified_date - LAG(r.classified_date) OVER w AS days_since_prev_recall,
  ROW_NUMBER() OVER w AS recall_seq
FROM r JOIN dw.dim_manufacturer m USING (manufacturer_key)
WINDOW w AS (PARTITION BY r.manufacturer_key ORDER BY r.classified_date, r.recall_key);

-- 3) Shortage EPISODE duration and time between episodes per drug
CREATE OR REPLACE VIEW mart.shortage_durations AS
WITH s AS (
  SELECT fs.shortage_key, fs.drug_key, fs.is_current, fs.is_discontinuing, fs.n_records, ds.full_date AS start_date, de.full_date AS end_date
  FROM dw.fact_shortage fs
  JOIN dw.dim_date ds ON ds.date_key = fs.start_date_key
  LEFT JOIN dw.dim_date de ON de.date_key = fs.end_date_key)
SELECT s.shortage_key, s.drug_key, d.drug_name_clean, s.is_current, s.is_discontinuing, s.n_records, s.start_date, s.end_date,
  (COALESCE(s.end_date, CURRENT_DATE) - s.start_date) AS duration_days,
  s.start_date - LAG(s.start_date) OVER (PARTITION BY s.drug_key ORDER BY s.start_date, s.shortage_key) AS days_since_prev_shortage,
  RANK() OVER (ORDER BY (COALESCE(s.end_date, CURRENT_DATE) - s.start_date) DESC) AS duration_rank
FROM s JOIN dw.dim_drug d USING (drug_key);

-- 4) Adverse-event counts and seriousness (voluntary reports; screening only, not causation)
CREATE OR REPLACE VIEW mart.drug_reaction_seriousness AS
SELECT d.drug_name_clean, a.reaction_term, a.reports, a.serious_reports,
  round(100.0 * a.serious_reports / NULLIF(a.reports, 0), 1) AS serious_pct,
  a.drug_total_reports, a.drug_serious_reports,
  RANK() OVER (PARTITION BY a.drug_key ORDER BY a.reports DESC) AS reaction_rank
FROM dw.fact_adverse_event_agg a JOIN dw.dim_drug d USING (drug_key);

-- 5) One row per drug: the inputs the Phase 6 risk score will use
CREATE OR REPLACE VIEW mart.drug_event_summary AS
WITH rc AS (
  SELECT drug_key, count(*) AS recalls, max(severity_rank) AS worst_severity,
         count(*) FILTER (WHERE severity_rank = 3) AS class_i_recalls
  FROM dw.fact_recall GROUP BY drug_key),
sh AS (
  SELECT drug_key, count(*) AS shortages, round(avg(duration_days)) AS avg_shortage_days,
         bool_or(is_current) AS in_shortage_now
  FROM mart.shortage_durations GROUP BY drug_key),
ae AS (
  SELECT drug_key, max(drug_total_reports) AS ae_reports, max(drug_serious_reports) AS ae_serious_reports
  FROM dw.fact_adverse_event_agg GROUP BY drug_key)
SELECT d.drug_key, d.drug_name_clean, d.name_source,
  COALESCE(rc.recalls, 0) AS recalls, rc.worst_severity, COALESCE(rc.class_i_recalls, 0) AS class_i_recalls,
  COALESCE(sh.shortages, 0) AS shortages, sh.avg_shortage_days, COALESCE(sh.in_shortage_now, false) AS in_shortage_now,
  ae.ae_reports, ae.ae_serious_reports
FROM dw.dim_drug d
LEFT JOIN rc USING (drug_key) LEFT JOIN sh USING (drug_key) LEFT JOIN ae USING (drug_key);
