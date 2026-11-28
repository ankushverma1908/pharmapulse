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
- Column E (the author's own ingredient labels) is unverified, so accuracy against those labels is NOT reported anywhere. Ingredient extraction is evaluated only against the FDA's own generic names (Phase 5).
- Error grouping in docs/phase4_error_analysis.md reviewed by the author.
## Full run (Phase 5): gemini-3.1-flash-lite, prompt v2 (frozen), Gemini Batch API
Every number is from the author's own terminal output. [CONFIRM ...] marks anything not yet verified.
| Item | Value |
|---|---|
| Batch probe (20 labelled recalls) | 20/20 valid JSON; same category as the live (non-batch) answers on 20/20; cost $0.0028 |
| Records answered | 18,166 of 18,166, all valid JSON |
| Tokens | prompt 16,496,010; output 648,032; thinking 0 |
| Batch list-price cost (50% of standard) | $2.548 = $0.140 per 1,000 valid records. Computed from tokens x config/llm_pricing.json (a June 2026 price page); NOT the bill. Actual spend shown on the AI Studio Spend page: $2.36 (author-reported) |
| Billing | Paid tier 1; prepaid credit bought by UPI (account minimum Rs 1,000); auto-reload off. Remaining credit on 2026-11-29: Rs YOUR_AMOUNT |
| Loaded into PostgreSQL (dw.recall_llm) | 18,165 answers. One recall has a BLANK recall_number in the FDA data (a compounded glutathione injection), so its answer could not be keyed and was skipped. |
| Answers with no active ingredient | 1,624 (8.9% of 18,165). A random sample of 15 showed mostly homeopathic products, kits and compounded blends (about 11 of 15 clearly fit), and about 4 debatable cases. This is a reading of 15 examples, not a measured rate. |
Predicted categories (MODEL OUTPUT, not the true mix; the Phase 4 evaluation showed the model over-predicts contamination and under-predicts other):
sterility 6,654 (36.6%); contamination 4,780 (26.3%); potency_dissolution 2,147 (11.8%); manufacturing_process 2,015 (11.1%); labeling_packaging 1,678 (9.2%); other 891 (4.9%).
### Ingredient extraction vs FDA's own generic names (independent answer key)
Recalls with an official openFDA generic name AND a valid model answer: 3,276.
- Exact match (same ingredient set; salts and dosage forms ignored): 2,829 = 86.4% (95% CI 85.1% to 87.5%)
- Partial overlap: 143 = 4.4%; no overlap: 249 = 7.6%; model gave no ingredient: 55 = 1.7%
- Caveat: only the ~18% of recalls the FDA could annotate are covered, so this is NOT a random sample of all recalls. Accuracy on the other ~82% (compounded drugs, supplements, kits) may be lower. Matching rules: src/pharmapulse/ingredients.py.
- The author's own column-E labels remain unverified and are not reported.
- Error types for the remaining no-overlap cases: see the matcher v2 section below (random 25 read by the author with Claude).
## Open items (updated)
- Full run over all 18,166 recalls: DONE (above).
## Risk score and backtest (Phase 6)
Protocol committed before running (docs/backtest_protocol.md, commit 9f8dab0). Weights fixed in advance, never tuned. Numbers from scripts/backtest.py (reports/phase6_backtest.md). Outcome = at least one recall or shortage/discontinuation notice in the next 12 months; ties broken at random.
Manufacturers (candidates = manufacturers with at least one prior recall):
| Cutoff | Candidates | Positives (base rate) | Top-10 precision: score / baseline A / baseline B | AUC: score / A / B | AUC(score) - AUC(A), 95% bootstrap CI |
|---|---|---|---|---|---|
| 2023-01-01 | 1,179 | 112 (9.5%) | 1.00 / 0.20 / 0.20 | 0.816 / 0.720 / 0.727 | +0.096 (+0.045 to +0.155) |
| 2024-01-01 | 1,257 | 95 (7.6%) | 0.90 / 0.10 / 0.30 | 0.824 / 0.670 / 0.748 | +0.153 (+0.098 to +0.212) |
| 2025-01-01 | 1,335 | 107 (8.0%) | 0.90 / 0.30 / 0.50 | 0.843 / 0.752 / 0.741 | +0.091 (+0.039 to +0.138) |
Drugs (entity = normalised ingredient; adverse-event component excluded from the backtest):
| Cutoff | Candidates | Positives (base rate) | Top-10 precision: score / A / B | AUC: score / A / B | AUC(score) - AUC(A), 95% bootstrap CI |
|---|---|---|---|---|---|
| 2023-01-01 | 3,748 | 320 (8.5%) | 0.80 / 0.95 / 0.80 | 0.769 / 0.863 / 0.706 | -0.094 (-0.122 to -0.066) |
| 2024-01-01 | 3,857 | 242 (6.3%) | 0.85 / 0.80 / 0.70 | 0.820 / 0.865 / 0.723 | -0.046 (-0.074 to -0.018) |
| 2025-01-01 | 3,925 | 260 (6.6%) | 0.70 / 0.70 / 0.80 | 0.780 / 0.839 / 0.664 | -0.059 (-0.089 to -0.031) |
Findings: the manufacturer score beat both baselines on AUC at all three cutoffs (interval vs baseline A above zero; no interval computed vs baseline B). The drug score did NOT beat total past recalls (baseline A): its AUC was lower at all three cutoffs, with intervals below zero; top-10 precision was similar. Supply notices were rare among positives (manufacturers 26/4/11, drugs 19/4/14 for the three cutoffs), so the outcome is mostly recalls. A high score means high recall activity, not a per-product rate or poor quality (large manufacturers have more products). Cutoffs overlap in time and are not independent.
Safety screening after guards (first run): basic criteria 2,635 of 4,697 testable pairs (56%), 49 of 50 drugs; after the low-volume and suspect-profile guards 2,396 pairs across 46 drugs (4 drugs excluded: 1 with a single report, one with 307 reports and 61 terms at high share, benzalkonium chloride 439 reports, chlorpromazine 953 reports). Fluid/carrier exclusion added afterwards; After the fluid/carrier rule: 2,165 flagged pairs across 41 drugs remain; 9 drugs excluded in total (4 by volume or report profile, 5 fluid/carrier products: water, sodium chloride, dextrose monohydrate and two electrolyte mixtures).. Top flags mix plausible and confounded associations; counts of flagged pairs are not findings.
### Ingredient extraction: matcher v2 (post-hoc) next to the pre-declared v1
Same 3,276 recalls with an official FDA generic name. Matcher v1 (pre-declared): exact 86.4% (95% CI 85.1% to 87.5%). Matcher v2 (post-hoc; written after reading 25 mismatches; handles biologic suffixes such as "-aahu", extra salt words and dosage-form words): exact 2,933 = 89.5% (95% CI 88.4% to 90.5%), partial overlap 138 = 4.2%, no overlap 150 = 4.6%, model gave no ingredient 55 = 1.7%. Report v1 as the headline and v2 only next to it. In the first 25 v1 mismatches (not a random sample; mostly 2026-27 recalls) the model looked right in about 24 by the author's reading. Random 25 of the 150 remaining v2 no-overlap cases (seed 1), read by the author with Claude: 15 matcher artefacts (extra salt, ester or form words in the FDA name, for example SUNITINIB MALATE, DOXYCYCLINE HYCLATE, OLMESARTAN MEDOXOMIL), 3 FDA product names (cough drops, trace elements), 3 FDA spellings (PROVIDONE), 3 valid alternative names (thyroid vs levothyroxine and liothyronine, mertiatide vs betiatide, a kit chemical name vs sestamibi), and 1 possible real model error (sodium chloride vs MENOTROPINS, perhaps the kit diluent). The sample is small: 1 of 25 gives a 95 percent interval of roughly 1 to 20 percent. This is a reading, not a measurement.
