# Backtest protocol (written and committed BEFORE any backtest was run)

Purpose: test whether the explainable risk score ranks entities that have a recall or supply event in the following
12 months above simple baselines. Nothing below may be changed after the first run to improve results. Anything
learned afterwards is reported as a post-hoc observation, next to these pre-declared results.

## Entities
- Manufacturers (cleaned legal names; suffixes such as Inc/LLC removed; parent-company spellings are NOT merged).
- Drugs (entity = ingredient set after normalisation: official FDA generic name if the recall has one, else the model's
  extracted ingredient, else the guessed name; shortages use the shortage generic name).
- Candidates at a cutoff: entities with at least one recall reported before the cutoff.

## Time rules
- Event date: recalls = FDA enforcement report date; shortage/discontinuation notices = FDA initial posting date.
- Features use events strictly BEFORE the cutoff. Outcomes use events from the cutoff up to 12 months after it.
- Cutoffs (all three reported, none dropped): 2023-01-01, 2024-01-01, 2025-01-01.

## Outcome
- Positive = at least one recall OR one shortage/discontinuation notice in the 12-month window.
  (Recall-only and supply-only counts are also reported.)

## Score (weights fixed now; judgement-based priors, never tuned on results)
- Manufacturer: frequency 0.35, severity 0.25, recency 0.25, supply 0.15.
- Drug: frequency 0.30, severity 0.20, recency 0.20, supply 0.20, adverse-event 0.10.
- Components: recall count in the previous 36 months (percentile), FDA class severity of those recalls (shrunk toward
  Class II), recalls in the previous 12 months (percentile), shortage/discontinuation notices in the previous 36
  months (percentile), and for drugs an adverse-event screening signal.
- The adverse-event component is EXCLUDED from the backtest (FAERS counts were pulled all-time, which would leak
  future information); drug weights are renormalised without it. It appears only in the final as-of scores.

## Baselines
- A: total number of recalls before the cutoff (the "past recall count only" baseline).
- B: number of recalls in the 12 months before the cutoff.
- Ties are broken at random (200 shuffles, averaged), never by name or order.

## Metrics
- Base rate = share of candidates that are positive. Precision@K for K = 10, 25, 50, 100 (manufacturers) and
  10, 25, 50 (drugs); lift = precision@K / base rate. AUC (ties averaged) with a 95% bootstrap interval for
  AUC(score) minus AUC(baseline A) (500 resamples of entities).

## Reporting rules
- Report all cutoffs and both levels even if the score does not beat the baselines.
- No claim of prediction beyond what the backtest shows. State the limitations: voluntary reporting, shortage history
  is incomplete because resolved shortages drop off the FDA list, entity matching is imperfect, one dataset, three
  overlapping cutoffs are not independent, and the labels are not ground truth for "risk".
- Added later the same day: fluids, diluents and electrolyte carriers (water, sodium chloride, dextrose, lactated mixtures) are excluded from the display flags, because their signals mostly reflect co-listed products and the clinical setting (for example "water" with hereditary angioedema, "dextrose" with myelosuppression). The column `reliable_signal` was renamed `passes_guards` because no FAERS flag is "reliable". The first guarded run removed only 239 of 2,635 flagged pairs (2,396 across 46 drugs remained), so the basic criteria still flag about half of all testable pairs: counts of flagged pairs must not be presented as findings.
