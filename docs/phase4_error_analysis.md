# Phase 4 error analysis (prompt v2, 100 hand-labelled recalls)

Grouping drafted with Claude's help from the 17 category disagreements. [CONFIRM: author agrees with the grouping]
No label was changed to match the model. All counts come from the author's `evaluate.py` run.

| Pattern | Records | Author label -> model label | Type |
|---|---|---|---|
| Failed impurity / degradation specification | 8 | other -> contamination (7), other -> potency_dissolution (1) | Guide gap: the guide listed "impurities" under contamination and "out-of-specification stability" under potency but never said where a failed impurity specification goes |
| Unapproved drug with an undeclared active ingredient (tadalafil, sildenafil) | 5 | other -> contamination | Model contradicts the written rule "unapproved drug -> other" |
| Excipient out of specification | 1 | other -> manufacturing_process | Guide gap, defensible either way |
| Adverse-reaction report without a stated cause | 1 | other -> sterility | Model over-inferred a cause |
| Label error on declared strength | 1 | labeling_packaging -> potency_dissolution | Both readings defensible |
| cGMP deviation citing possible microbial contamination | 1 | manufacturing_process -> contamination | Possible labelling inconsistency (author's own tie-break favours the model) |

Total 17. Of v1's 21 errors, 20 were true `other`; of v2's 17, 15 were.

## What this means
- The model's weak point is the `other` class: it over-assigns `contamination` (v2: 24 predictions vs 11 true).
- A dashboard chart of "top recall reason" must carry a caveat that contamination is over-predicted.
- About half of the errors trace to a gap in the written guide, not to random model noise.

## Post-hoc sensitivity check (NOT a result; never quote it as accuracy)
Of v2's 5 errors in the random records, 3 were the failed-impurity pattern. Had those been labelled contamination, random accuracy would be 58/60. This uses knowledge gained after seeing the errors.

## Proposed guide additions (NOT applied to the 100 labels; for any NEW labels only)
The author must decide; options for failed impurity/degradation specifications: keep as `other` (what was done), or `contamination`, or `potency_dissolution`.
For undeclared active ingredients in an unapproved drug: keep `other` (the existing rule), and say so explicitly.

## What I would do differently
1. Write explicit rules for impurity specifications and undeclared ingredients before labelling.
2. Label a fresh validation set (about 40 records) before testing any revised prompt; do not tune on these 100.
3. Use a paid or higher-quota API tier so quota and overload do not dominate the schedule.
