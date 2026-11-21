-- PharmaPulse Phase 2: schemas, helper functions, star-schema tables (PostgreSQL 14+)
CREATE SCHEMA IF NOT EXISTS raw;    -- untouched API payloads (JSONB)
CREATE SCHEMA IF NOT EXISTS dw;     -- star schema
CREATE SCHEMA IF NOT EXISTS mart;   -- analytics views

CREATE TABLE IF NOT EXISTS raw.enforcement_raw          (id bigserial PRIMARY KEY, payload jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS raw.shortages_raw            (id bigserial PRIMARY KEY, payload jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS raw.faers_drug_reaction_raw  (id bigserial PRIMARY KEY, payload jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS raw.faers_global_raw         (id serial PRIMARY KEY, payload jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS raw.pull_manifest            (id serial PRIMARY KEY, payload jsonb NOT NULL, loaded_at timestamptz DEFAULT now());

-- ---------- helper functions ----------
-- Accepts YYYYMMDD, YYYY-MM-DD..., or MM/DD/YYYY; returns NULL instead of erroring.
CREATE OR REPLACE FUNCTION dw.parse_fda_date(t text) RETURNS date AS $$
BEGIN
  IF t IS NULL THEN RETURN NULL; END IF;
  IF t ~ '^\d{8}$' THEN RETURN to_date(t, 'YYYYMMDD');
  ELSIF t ~ '^\d{4}-\d{2}-\d{2}' THEN RETURN to_date(left(t, 10), 'YYYY-MM-DD');
  ELSIF t ~ '^\d{1,2}/\d{1,2}/\d{4}$' THEN RETURN to_date(t, 'MM/DD/YYYY');
  END IF;
  RETURN NULL;
EXCEPTION WHEN others THEN
  RETURN NULL;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION dw.date_key(d date) RETURNS int AS $$
  SELECT CASE WHEN d IS NULL THEN NULL ELSE to_char(d, 'YYYYMMDD')::int END
$$ LANGUAGE sql IMMUTABLE;

CREATE OR REPLACE FUNCTION dw.clean_name(t text) RETURNS text AS $$
  SELECT NULLIF(btrim(regexp_replace(regexp_replace(lower(coalesce(t, '')), '[^a-z0-9 ]+', ' ', 'g'), '\s+', ' ', 'g')), '')
$$ LANGUAGE sql IMMUTABLE;

-- Strips legal suffixes only. Different spellings of the same parent company are NOT merged (limitation).
CREATE OR REPLACE FUNCTION dw.clean_manufacturer(t text) RETURNS text AS $$
  SELECT dw.clean_name(regexp_replace(dw.clean_name(t), '\m(inc|llc|ltd|limited|corp|corporation|co|company|lp|usa)\M', '', 'g'))
$$ LANGUAGE sql IMMUTABLE;

-- Normalises drug names so recalls, shortages and FAERS can be joined:
-- 'Rocuronium Bromide Injection' and 'ROCURONIUM BROMIDE' both become 'rocuronium bromide'.
-- Strips dosage-form words, strengths and packaging words; HCl -> hydrochloride. Approximate by design.
CREATE OR REPLACE FUNCTION dw.clean_drug_name(t text) RETURNS text AS $$
  SELECT NULLIF(btrim(regexp_replace(
    regexp_replace(
      regexp_replace(dw.clean_name(t), '\mhcl\M', 'hydrochloride', 'g'),
      '\m(injection|injectable|tablets?|capsules?|solution|suspension|oral|ophthalmic|topical|cream|ointment|gel|patch|spray|powder|usp|for|extended|delayed|release|er|xr|sr|kit|vials?|ml|mg|mcg|g|iu|units?|\d+)\M', '', 'g'),
    '\s+', ' ', 'g')), '')
$$ LANGUAGE sql IMMUTABLE;

-- ---------- dimensions ----------
CREATE TABLE IF NOT EXISTS dw.dim_date (
  date_key int PRIMARY KEY, full_date date NOT NULL UNIQUE, year smallint, quarter smallint,
  month smallint, month_name text, iso_week smallint, day_of_week smallint);

CREATE TABLE IF NOT EXISTS dw.dim_manufacturer (
  manufacturer_key serial PRIMARY KEY, manufacturer_name_clean text UNIQUE NOT NULL, example_raw_name text);

CREATE TABLE IF NOT EXISTS dw.dim_drug (
  drug_key serial PRIMARY KEY, drug_name_clean text UNIQUE NOT NULL,
  name_source text NOT NULL CHECK (name_source IN ('openfda', 'parsed')));  -- 'parsed' = guessed from product_description

-- ---------- facts ----------
CREATE TABLE IF NOT EXISTS dw.fact_recall (
  recall_key bigserial PRIMARY KEY, recall_number text UNIQUE NOT NULL, event_id text,
  drug_key int REFERENCES dw.dim_drug, manufacturer_key int REFERENCES dw.dim_manufacturer,
  classification text, severity_rank smallint,          -- Class I=3 (most serious), II=2, III=1
  status text, voluntary_mandated text, reason_for_recall text, product_description text,
  initiation_date_key int, classification_date_key int, report_date_key int, termination_date_key int,
  reason_category text,                                 -- filled by the LLM pipeline (Phase 3+)
  drug_name_source text);                               -- 'openfda' = official annotation, 'parsed' = guessed from description

-- The API returns one record per presentation/NDC. A shortage EPISODE = one drug + one initial posting date.
DROP TABLE IF EXISTS dw.bridge_shortage_manufacturer, dw.fact_shortage CASCADE;
CREATE TABLE dw.fact_shortage (
  shortage_key bigserial PRIMARY KEY, drug_key int REFERENCES dw.dim_drug,
  status text,                     -- Current / Resolved / To Be Discontinued (derived from the episode's records)
  shortage_reason text, dosage_form text, therapeutic_category text,
  start_date_key int, last_update_date_key int, end_date_key int,
  is_current boolean, is_discontinuing boolean, n_records int);
CREATE TABLE dw.bridge_shortage_manufacturer (
  shortage_key bigint REFERENCES dw.fact_shortage ON DELETE CASCADE,
  manufacturer_key int REFERENCES dw.dim_manufacturer, PRIMARY KEY (shortage_key, manufacturer_key));

-- "Event" fact = aggregated FAERS counts only (voluntary reports; no patient-level data, no narratives).
CREATE TABLE IF NOT EXISTS dw.fact_adverse_event_agg (
  drug_key int REFERENCES dw.dim_drug, reaction_term text, reports int, serious_reports int,
  drug_total_reports int, drug_serious_reports int, PRIMARY KEY (drug_key, reaction_term));
