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


# --- matcher v2 (POST-HOC): generic fixes for artefacts seen in the first 25 mismatches. v1 stays the pre-declared matcher. ---
SALT_WORDS_V2 = SALT_WORDS | {"tromethamine", "propionate", "dipropionate", "palmitate", "disodium", "dipotassium",
                              "dihydrochloride", "hemisulfate", "pamoate", "valerate", "furoate", "tosylate",
                              "napsylate", "stearate", "benzoate", "decanoate", "enanthate", "cypionate"}
FORM_WORDS_V2 = FORM_WORDS | {"transdermal", "enteric", "coated", "er", "xl", "sr", "dr", "irrigation", "drops", "drop",
                              "eye", "ear", "nasal", "lozenge", "lozenges", "suppository", "suppositories", "syrup",
                              "elixir", "lotion"}
_BIOLOGIC_SUFFIX = re.compile(r"\b([a-z]{6,})-(?!free\b)[a-z]{4}\b")      # nipocalimab-aahu -> nipocalimab


def ingredient_set(text, version: str = "v1") -> frozenset[str]:
    """'Metformin Hydrochloride' -> {'metformin'};  'SODIUM CHLORIDE' -> {'sodium chloride'} (kept: nothing else left)."""
    if text is None:
        return frozenset()
    t = str(text).lower().strip()
    if t in {"", "none", "n/a", "null", "nan"}:
        return frozenset()
    forms, salts = (FORM_WORDS_V2, SALT_WORDS_V2) if version == "v2" else (FORM_WORDS, SALT_WORDS)
    if version == "v2":
        t = _BIOLOGIC_SUFFIX.sub(r"\1", t)
    out = set()
    for part in re.split(r"[/,;]|\band\b|\bwith\b", t):
        words = re.findall(r"[a-z]+", part)
        words = [w for w in words if w not in forms]
        stripped = [w for w in words if w not in salts]
        use = stripped or words            # salt-only drugs keep their name
        if use:
            out.add(" ".join(use))
    return frozenset(out)


def compare(model_text, official_text, version: str = "v1") -> str:
    """'exact' (same set), 'partial' (some overlap), 'none' (no overlap), 'model_none' (model gave no ingredient)."""
    m, o = ingredient_set(model_text, version), ingredient_set(official_text, version)
    if not m:
        return "model_none"
    if m == o:
        return "exact"
    if m & o:
        return "partial"
    return "none"
