# Phase 5: ingredient extraction vs FDA's own generic names (independent key)

Recalls with an official FDA generic name AND a valid model answer: 3276
- exact match (same ingredient set, salts and dosage forms ignored): 2829 = 86.4% (95% CI 85.1% to 87.5%)
- partial overlap (some shared ingredient): 143 = 4.4%
- no overlap: 249 = 7.6%
- model gave no ingredient: 55 = 1.7%

Caveat: only recalls the FDA could annotate are included (about 18% of all recalls), so this is NOT a random sample; accuracy on the other 82% may differ. Matching rules: pharmapulse/ingredients.py.
