"""Task definition for the recall-text LLM step: categories, prompts, strict output validation."""
from __future__ import annotations

import json
import re
from typing import Literal, Optional

from pydantic import BaseModel, ValidationError, field_validator

CATEGORIES = ["contamination", "sterility", "potency_dissolution", "labeling_packaging",
              "manufacturing_process", "other"]
CONFIDENCE = ["low", "medium", "high"]

MAX_REASON_CHARS = 600        # input caps: protect cost and (later) the public demo
MAX_PRODUCT_CHARS = 500


class RecallExtraction(BaseModel):
    reason_category: Literal["contamination", "sterility", "potency_dissolution",
                             "labeling_packaging", "manufacturing_process", "other"]
    active_ingredient: Optional[str] = None
    confidence: Literal["low", "medium", "high"]

    @field_validator("active_ingredient")
    @classmethod
    def _clean(cls, v):
        if v is None:
            return None
        v = re.sub(r"\s+", " ", v.strip().lower())
        return v or None


SYSTEM_V1 = """You structure US FDA drug recall notices. Read the product description and the reason for recall, then return ONLY a JSON object with exactly these keys:
{"reason_category": <one of contamination|sterility|potency_dissolution|labeling_packaging|manufacturing_process|other>,
 "active_ingredient": <string or null>,
 "confidence": <low|medium|high>}

Category rules (choose the PRIMARY stated reason):
- contamination: foreign particles/matter, microbial or chemical contamination, cross-contamination, mold, impurities (including nitrosamine impurities).
- sterility: lack of sterility assurance, non-sterile product that should be sterile, container-closure or seal failure that affects sterility, endotoxin.
- potency_dissolution: sub- or super-potent, failed assay, failed dissolution, content uniformity, out-of-specification stability results.
- labeling_packaging: wrong or missing label/strength/directions, mix-up of labels or cartons, packaging defects not affecting sterility, child-resistant closure failure.
- manufacturing_process: cGMP deviations, process-control or validation failures, equipment or facility problems, unapproved manufacturing changes.
- other: anything else (for example unapproved drug, storage or temperature problems, regulatory reasons) or if the reason is unclear.

active_ingredient rules: the generic name of the active ingredient(s) of the recalled product, lowercase, WITHOUT salt names, dosage forms, strengths or brand names (write "metformin", not "Metformin HCl 500 mg tablets"). For several actives, join them with " / " in alphabetical order. Use null if the product has no drug active ingredient or you cannot tell.
confidence: how sure you are about the category.
Return the JSON object only, no other text."""

# Few-shot examples are SYNTHETIC (written for this project), not real FDA records.
FEWSHOT = [
    ("Examplamine HCl Injection, 10 mg/mL, 5 mL vial, Rx only",
     "Lack of assurance of sterility: visible particulate matter and cracked vials found.",
     {"reason_category": "sterility", "active_ingredient": "examplamine", "confidence": "high"}),
    ("Testolol Tablets USP, 25 mg, 100 count bottle",
     "Failed dissolution specification at the 12-month stability time point.",
     {"reason_category": "potency_dissolution", "active_ingredient": "testolol", "confidence": "high"}),
    ("Sampleazole Cream 1%, 30 g tube",
     "Product mislabeled: carton states 2% strength while tube contains 1%.",
     {"reason_category": "labeling_packaging", "active_ingredient": "sampleazole", "confidence": "high"}),
    ("Demovir / Placebonavir Tablets, 200 mg/50 mg",
     "Presence of foreign tablets (a different product) found in the bottle.",
     {"reason_category": "contamination", "active_ingredient": "demovir / placebonavir", "confidence": "medium"}),
    ("Mockcillin for Oral Suspension, 250 mg/5 mL",
     "CGMP deviations: inadequate process validation of the reconstitution step.",
     {"reason_category": "manufacturing_process", "active_ingredient": "mockcillin", "confidence": "medium"}),
    ("Starter kit, assorted items",
     "Product marketed without an approved application.",
     {"reason_category": "other", "active_ingredient": None, "confidence": "low"}),
]

CGMP_RULE = """

Extra rule: if the reason starts with "cGMP Deviations:" followed by a SPECIFIC cause, classify by that specific cause (for example an NDMA impurity -> contamination, temperature abuse -> other). Use manufacturing_process only when the notice gives just the generic cGMP statement."""

PROMPT_VERSIONS = {"v1": SYSTEM_V1, "v2": None}   # v2 = v1 + cGMP tie-break rule + few-shot examples (built below)


def build_system(version: str) -> str:
    if version == "v1":
        return SYSTEM_V1
    if version == "v2":
        shots = "\n\nExamples (synthetic):\n" + "\n".join(
            f"Product: {p}\nReason: {r}\nOutput: {json.dumps(o)}\n" for p, r, o in FEWSHOT)
        return SYSTEM_V1 + CGMP_RULE + shots
    raise ValueError(f"unknown prompt version: {version}")


def build_user(product_description: str, reason_for_recall: str) -> str:
    p = (product_description or "").strip()[:MAX_PRODUCT_CHARS]
    r = (reason_for_recall or "").strip()[:MAX_REASON_CHARS]
    return f"Product: {p}\nReason for recall: {r}"


def parse_response(text: str) -> RecallExtraction:
    """Strict: must be one JSON object that matches the schema. Raises ValueError otherwise."""
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return RecallExtraction.model_validate(json.loads(t))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ValueError(f"invalid model output: {str(exc)[:160]}") from exc
