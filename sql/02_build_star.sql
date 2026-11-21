-- Rebuilds dw.* from raw.* (idempotent).
TRUNCATE dw.fact_recall, dw.fact_shortage, dw.bridge_shortage_manufacturer, dw.fact_adverse_event_agg,
         dw.dim_drug, dw.dim_manufacturer, dw.dim_date RESTART IDENTITY CASCADE;

INSERT INTO dw.dim_date
SELECT to_char(d, 'YYYYMMDD')::int, d::date, extract(year FROM d), extract(quarter FROM d),
       extract(month FROM d), to_char(d, 'Mon'), extract(week FROM d), extract(isodow FROM d)
FROM generate_series('2010-01-01'::date, '2030-12-31'::date, interval '1 day') AS d;

-- ---------- staging: recalls ----------
DROP TABLE IF EXISTS stg_recall;
CREATE TEMP TABLE stg_recall AS
SELECT DISTINCT ON (payload->>'recall_number')
  payload->>'recall_number' AS recall_number, payload->>'event_id' AS event_id,
  payload->>'recalling_firm' AS firm_raw, payload->>'classification' AS classification,
  payload->>'status' AS status, payload->>'voluntary_mandated' AS voluntary_mandated,
  payload->>'reason_for_recall' AS reason, payload->>'product_description' AS product_description,
  dw.parse_fda_date(payload->>'recall_initiation_date') AS initiated,
  dw.parse_fda_date(payload->>'center_classification_date') AS classified,
  dw.parse_fda_date(payload->>'report_date') AS reported,
  dw.parse_fda_date(payload->>'termination_date') AS terminated,
  NULLIF(payload->'openfda'->'generic_name'->>0, '') AS openfda_generic
FROM raw.enforcement_raw
WHERE payload->>'recall_number' IS NOT NULL
ORDER BY payload->>'recall_number', payload->>'report_date' DESC;

DROP TABLE IF EXISTS stg_recall2;
CREATE TEMP TABLE stg_recall2 AS
SELECT s.*,
  COALESCE(dw.clean_drug_name(s.openfda_generic), dw.clean_drug_name(left(split_part(s.product_description, ',', 1), 80))) AS drug_name,
  CASE WHEN dw.clean_drug_name(s.openfda_generic) IS NOT NULL THEN 'openfda' ELSE 'parsed' END AS name_source,
  dw.clean_manufacturer(s.firm_raw) AS mfr_clean
FROM stg_recall s;

-- ---------- staging: shortages ----------
-- Field names verified against the real pull (profile_data.py). Dates arrive as MM/DD/YYYY.
-- Real statuses seen: Current, To Be Discontinued, Resolved.
DROP TABLE IF EXISTS stg_shortage;
CREATE TEMP TABLE stg_shortage AS
SELECT id AS raw_id,
  COALESCE(NULLIF(payload->'openfda'->'generic_name'->>0, ''), NULLIF(payload->>'generic_name', '')) AS drug_raw,
  payload->>'company_name' AS firm_raw, payload->>'status' AS status,
  payload->>'shortage_reason' AS shortage_reason, payload->>'dosage_form' AS dosage_form,
  payload->>'therapeutic_category' AS therapeutic_category,
  dw.parse_fda_date(payload->>'initial_posting_date') AS started,
  dw.parse_fda_date(payload->>'update_date') AS last_update,
  (payload->'openfda'->'generic_name'->>0) IS NOT NULL AS has_openfda
FROM raw.shortages_raw;

DROP TABLE IF EXISTS stg_shortage2;
CREATE TEMP TABLE stg_shortage2 AS
SELECT s.*, dw.clean_drug_name(s.drug_raw) AS drug_name,
  CASE WHEN s.has_openfda THEN 'openfda' ELSE 'parsed' END AS name_source,
  dw.clean_manufacturer(s.firm_raw) AS mfr_clean
FROM stg_shortage s;

-- One row per shortage EPISODE (drug + initial posting date).
DROP TABLE IF EXISTS stg_episode;
CREATE TEMP TABLE stg_episode AS
SELECT row_number() OVER (ORDER BY drug_name, started) AS ep_id, drug_name, started,
  max(last_update) AS last_update,
  bool_or(status = 'Current') AS any_current,
  bool_and(status = 'Resolved') AS all_resolved,
  bool_or(status = 'To Be Discontinued') AS any_discontinuing,
  min(shortage_reason) AS shortage_reason, min(dosage_form) AS dosage_form,
  min(therapeutic_category) AS therapeutic_category, count(*) AS n_records
FROM stg_shortage2
WHERE drug_name IS NOT NULL AND started IS NOT NULL
GROUP BY drug_name, started;

-- ---------- dimensions ----------
-- min(name_source) picks 'openfda' over 'parsed' (alphabetical).
INSERT INTO dw.dim_drug (drug_name_clean, name_source)
SELECT drug_name, min(name_source) FROM (
  SELECT drug_name, name_source FROM stg_recall2
  UNION ALL SELECT drug_name, name_source FROM stg_shortage2) u
WHERE drug_name IS NOT NULL GROUP BY drug_name;

INSERT INTO dw.dim_manufacturer (manufacturer_name_clean, example_raw_name)
SELECT mfr_clean, min(firm_raw) FROM (
  SELECT mfr_clean, firm_raw FROM stg_recall2
  UNION ALL SELECT mfr_clean, firm_raw FROM stg_shortage2) u
WHERE mfr_clean IS NOT NULL GROUP BY mfr_clean;

-- ---------- facts ----------
INSERT INTO dw.fact_recall (recall_number, event_id, drug_key, manufacturer_key, classification, severity_rank,
  status, voluntary_mandated, reason_for_recall, product_description,
  initiation_date_key, classification_date_key, report_date_key, termination_date_key, drug_name_source)
SELECT r.recall_number, r.event_id, d.drug_key, m.manufacturer_key, r.classification,
  CASE r.classification WHEN 'Class I' THEN 3 WHEN 'Class II' THEN 2 WHEN 'Class III' THEN 1 END,
  r.status, r.voluntary_mandated, r.reason, r.product_description,
  dw.date_key(r.initiated), dw.date_key(r.classified), dw.date_key(r.reported), dw.date_key(r.terminated), r.name_source
FROM stg_recall2 r
LEFT JOIN dw.dim_drug d ON d.drug_name_clean = r.drug_name
LEFT JOIN dw.dim_manufacturer m ON m.manufacturer_name_clean = r.mfr_clean;

-- Episode end date is APPROXIMATED by the last update date once every record is 'Resolved'.
INSERT INTO dw.fact_shortage (shortage_key, drug_key, status, shortage_reason, dosage_form, therapeutic_category,
  start_date_key, last_update_date_key, end_date_key, is_current, is_discontinuing, n_records)
SELECT e.ep_id, d.drug_key,
  CASE WHEN e.all_resolved THEN 'Resolved' WHEN e.any_current THEN 'Current' ELSE 'To Be Discontinued' END,
  e.shortage_reason, e.dosage_form, e.therapeutic_category,
  dw.date_key(e.started), dw.date_key(e.last_update),
  CASE WHEN e.all_resolved THEN dw.date_key(e.last_update) END,
  (NOT e.all_resolved) AND e.any_current, e.any_discontinuing, e.n_records
FROM stg_episode e JOIN dw.dim_drug d ON d.drug_name_clean = e.drug_name;
SELECT setval(pg_get_serial_sequence('dw.fact_shortage', 'shortage_key'), (SELECT max(shortage_key) FROM dw.fact_shortage));

INSERT INTO dw.bridge_shortage_manufacturer
SELECT DISTINCT e.ep_id, m.manufacturer_key
FROM stg_shortage2 s
JOIN stg_episode e ON e.drug_name = s.drug_name AND e.started = s.started
JOIN dw.dim_manufacturer m ON m.manufacturer_name_clean = s.mfr_clean
WHERE e.ep_id IN (SELECT shortage_key FROM dw.fact_shortage);

INSERT INTO dw.fact_adverse_event_agg
SELECT d.drug_key, r.payload->>'reaction', (r.payload->>'reports')::int, (r.payload->>'serious_reports')::int,
       (r.payload->>'drug_total_reports')::int, (r.payload->>'drug_serious_reports')::int
FROM raw.faers_drug_reaction_raw r
JOIN dw.dim_drug d ON d.drug_name_clean = dw.clean_drug_name(r.payload->>'drug')
ON CONFLICT DO NOTHING;
