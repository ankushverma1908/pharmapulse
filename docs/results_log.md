# PharmaPulse results log

Every number below came from the author's own runs (pasted terminal output). `[CONFIRM ...]` marks anything not yet verified.
Do not put any number in the README, dashboard, write-up or CV that is not in this file.

## Data (Phase 2)
| Item | Value | Source |
|---|---|---|
| Source | openFDA: drug enforcement (recalls), drug shortages, drug event (FAERS aggregates) | https://open.fda.gov/terms/ , https://open.fda.gov/license/ |
| Recalls + shortages pulled | 2026-11-21 19:29 UTC (pulled WITHOUT an API key) | data/raw/manifest.json |
| FAERS counts pulled | 22 Nov 2026 (with API key), top 50 drugs, all-time, no date cut-off | file timestamp |
| API "last updated" | recalls 2026-11-11, shortages 2026-11-20 | manifest |
| Recall records | 18,166 (API total 18,166; report dates 2012-06-20 to 2026-11-11) | profile_data.py |
| Recall classes | Class II 14,688 (80.9%), Class I 1,753 (9.6%), Class III 1,723 (9.5%), Not Yet Classified 2 | inspect_db.py |
| Shortage records -> episodes | 1,581 records -> 319 episodes (one episode = drug + initial posting date) | load_postgres.py |
| Episode status | To Be Discontinued 171, Current 140, Resolved 8 | inspect_db.py |
| Distinct shortage drugs / of those with a recall | 244 / 156 | inspect_db.py |
| FAERS rows (top 50 drugs) | 4,904, all matched to a drug | load_postgres.py |
| Manufacturers | 1,538 total; 1,482 with >=1 recall; 514 with >=5; 196 with >=20 | inspect_db.py |
| Recalls with an official FDA drug name | 3,275 of 18,166 (18.0%) | inspect_db.py |
| Recalls with a GUESSED drug name | 14,891 (82.0%) | inspect_db.py |
| Distinct names in dim_drug | 10,385 (9,342 guessed, 1,043 official) | inspect_db.py |
| CDSCO India alerts | skipped: reuse terms not confirmed | - |

## LLM pipeline (Phase 3), model gemini-3.1-flash-lite
| Item | Value |
|---|---|
| Test sample | 50 random recalls (seed 42) |
| Valid JSON | 49/50 first run; 50/50 after one re-run (first failure was an API overload) |
| Tokens (50 records) | prompt 23,513, output 1,756, thinking 0 |
| List-price cost to reproduce | $0.0085 for 50 records = $0.170 per 1,000 |
| Observation | the model returned confidence "high" on all 50 |

## Evaluation (Phase 4): 100 hand-labelled recalls
Ground truth = ONE labeller (the author), frozen rules committed before labelling (docs/labelling_guide.md). 60 random + 40 keyword-targeted (rare categories). Overall accuracy uses the 60 random records only.

Author's label counts: other 25, sterility 23, labeling_packaging 17, manufacturing_process 14, contamination 11, potency_dissolution 10.

| | prompt v1 | prompt v2 |
|---|---|---|
| Valid JSON | 100/100 | 100/100 |
| Accuracy, random records (n=60) | 54/60 = 90.0% (95% CI 79.9-95.3%) | 55/60 = 91.7% (95% CI 81.9-96.4%) |
| Accuracy, all 100 (over-represents hard cases; do not quote as overall) | 79.0% | 83.0% |
| Macro-F1 (all 100) | 76.7% | 83.1% |
| Tokens, 100 records (prompt / output) | 48,344 / 3,666 | 91,444 / 3,625 |
| List-price cost per 1,000 records | $0.176 | $0.283 |
| Stated confidence | "high" on 100/100 | "high" on 100/100 |

Paired comparison, all 100 records: only v1 right 1, only v2 right 5, exact sign test p = 0.219 (not significant).
Per-class recall: every class 92.9-100% except `other` (v1 20.0%, v2 40.0%).
Main confusion: true `other` predicted `contamination` (v1 7, v2 12). Contamination precision 57.9% (v1), 45.8% (v2).

Provisional recommendation: v2 (tied accuracy, better per-class balance, about $0.11 more per 1,000 records). This is a judgment call, not a significant difference.

## Run reliability and quota (for the README's honest notes)
- Free tier on this key: 500 requests/day and 15 requests/minute for gemini-3.1-flash-lite (rate-limit page, 2026-11-24); a stronger model allowed only 20 requests/day.
- Many requests failed with HTTP 503 "high demand"; failed attempts also count toward the daily quota.
- gemini-2.5 models returned 404 on this key; "gemini-3.5-flash" resolved to Google's "Gemini 3.6 Flash". Prices for it are unverified and it was not used.
- Pricing file (config/llm_pricing.json) came from a page marked "Last updated 2026-06-02": re-verify before any paid run.

## Open items
- [CONFIRM] Did the author type every column-E ingredient entry personally? Until confirmed, ingredient accuracy is NOT reported anywhere.
- [CONFIRM] Author agrees with the error grouping in docs/phase4_error_analysis.md.
- Full run over all 18,166 recalls: not started (Phase 5).
