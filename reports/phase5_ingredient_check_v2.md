# Phase 5: ingredient extraction vs FDA's own generic names (independent key), matcher v2

Recalls with an official FDA generic name AND a valid model answer: 3276
- exact match (same ingredient set, salts and dosage forms ignored): 2933 = 89.5% (95% CI 88.4% to 90.5%)
- partial overlap (some shared ingredient): 138 = 4.2%
- no overlap: 150 = 4.6%
- model gave no ingredient: 55 = 1.7%

Matcher v2 is POST-HOC: it was written after reading mismatches (biologic suffixes, extra salt and dosage-form words). Report it only next to the pre-declared v1 figure.

Caveat: only recalls the FDA could annotate are included (about 18% of all recalls), so this is NOT a random sample; accuracy on the other 82% may differ. Matching rules: pharmapulse/ingredients.py.
