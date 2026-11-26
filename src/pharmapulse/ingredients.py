"""Normalise active-ingredient strings so the model's answer can be compared with FDA's own generic names.
Matching is deliberately forgiving about salts and dosage forms and strict about the drug itself."""
from __future__ import annotations

import re

SALT_WORDS = {"hydrochloride", "hcl", "hydrobromide", "hbr", "sodium", "potassium", "calcium", "magnesium", "sulfate",
              "sulphate", "phosphate", "acetate", "citrate", "maleate", "tartrate", "bitartrate", "succinate",
              "mesylate", "dimesylate", "besylate", "bromide", "chloride", "nitrate", "fumarate", "gluconate",
              "lactate", "monohydrate", "dihydrate", "trihydrate", "hemihydrate", "anhydrous", "saccharate",
              "aspartate", "carbonate", "bicarbonate", "oxide", "hydroxide"}
FORM_WORDS = {"injection", "injectable", "tablet", "tablets", "capsule", "capsules", "solution", "suspension", "oral",
              "ophthalmic", "topical", "cream", "ointment", "gel", "patch", "spray", "powder", "usp", "extended",
              "release", "delayed", "kit", "and", "in", "for", "preservative", "free", "with", "w", "v"}


def ingredient_set(text) -> frozenset[str]:
    """'Metformin Hydrochloride' -> {'metformin'};  'SODIUM CHLORIDE' -> {'sodium chloride'} (kept: nothing else left)."""
    if text is None:
        return frozenset()
    t = str(text).lower().strip()
    if t in {"", "none", "n/a", "null", "nan"}:
        return frozenset()
    out = set()
    for part in re.split(r"[/,;]|\band\b|\bwith\b", t):
        words = re.findall(r"[a-z]+", part)
        words = [w for w in words if w not in FORM_WORDS]
        stripped = [w for w in words if w not in SALT_WORDS]
        use = stripped or words            # salt-only drugs keep their name
        if use:
            out.add(" ".join(use))
    return frozenset(out)


def compare(model_text, official_text) -> str:
    """'exact' (same set), 'partial' (some overlap), 'none' (no overlap), 'model_none' (model gave no ingredient)."""
    m, o = ingredient_set(model_text), ingredient_set(official_text)
    if not m:
        return "model_none"
    if m == o:
        return "exact"
    if m & o:
        return "partial"
    return "none"
