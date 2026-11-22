"""Labelling kit: how the 100 evaluation recalls are chosen, and the frozen labelling guide."""
from __future__ import annotations

import random
import re

from .llm_schema import CATEGORIES

GUIDE_TEXT = """PHARMAPULSE LABELLING GUIDE (frozen BEFORE labelling; do not change it after you start)

HOW TO WORK
1. Label each recall from the two text columns only. Do not search the web. Do not look at any model output.
2. Choose the PRIMARY stated reason, exactly one category.
3. If the notice says "cGMP Deviations:" followed by a SPECIFIC cause, label by that specific cause.
   If it is only the generic statement (products not made per Good Manufacturing Practice), use manufacturing_process.
4. If unsure, pick your best fit and write a short note. Aim for about one minute per record.
5. Do not go back and edit earlier answers after you have finished the sheet.

CATEGORIES
contamination: foreign particles or foreign tablets, microbial or chemical contamination of a NON-sterile product,
  cross-contamination, mold, impurities (including NDMA / nitrosamine impurities).
sterility: lack of assurance of sterility, a product that should be sterile but is not, seal or container-closure
  failure that affects sterility, endotoxin.
potency_dissolution: sub- or super-potent, failed assay, failed dissolution, content uniformity,
  out-of-specification stability results.
labeling_packaging: wrong or missing label, strength or directions, label or carton mix-up, packaging defects that do
  not affect sterility, child-resistant closure failure.
manufacturing_process: cGMP deviations without a more specific cause, process-control or validation failures,
  equipment or facility problems, unapproved manufacturing changes.
other: unapproved drug, temperature or storage problems, regulatory reasons, or the reason is unclear.

TIE-BREAKS DECIDED IN ADVANCE
- NDMA or nitrosamine impurity -> contamination (even if the notice starts with "cGMP Deviations").
- Temperature or storage problems -> other (even if the notice starts with "cGMP Deviations").
- "Lack of assurance of sterility" -> sterility. "Microbial contamination of non-sterile products" -> contamination.

ACTIVE INGREDIENT (column E)
Type the generic name of the active ingredient(s) of the recalled product: lowercase, WITHOUT salt names, dosage forms,
strengths or brand names. Example: "Metformin HCl Tablets 500 mg" -> metformin.
Several actives: separate with " / " in alphabetical order. If the product has no drug active ingredient
(kit, device, cosmetic) or you cannot tell, type: none
"""

# Used ONLY to oversample rare categories when drawing records. Searched in reason_for_recall text; the model is
# never consulted, and these words are NOT the labels (you still label every record yourself).
KEYWORDS = {
    "labeling_packaging": [r"\blabel", r"mislabel", r"carton", r"\bpackag", r"incorrect strength", r"wrong strength"],
    "potency_dissolution": [r"dissolution", r"potency", r"subpotent", r"superpotent", r"\bassay\b",
                            r"out[- ]of[- ]specification", r"\boos\b", r"content uniformity"],
    "other": [r"unapproved", r"not approved", r"without an approved", r"temperature", r"storage", r"misbranded"],
}
TARGET_QUOTAS = {"labeling_packaging": 14, "potency_dissolution": 14, "other": 12}


def keyword_group(reason: str) -> str | None:
    t = (reason or "").lower()
    for group, pats in KEYWORDS.items():
        if any(re.search(p, t) for p in pats):
            return group
    return None


def select_records(rows: list[dict], n_random: int, quotas: dict, seed: int, exclude: set[str]):
    """rows: dicts with recall_number, product_description, reason_for_recall.
    Returns (selected, draw_info) where draw_info[recall_number] = ('random'|'targeted', keyword_group|'')."""
    rng = random.Random(seed)
    pool = [r for r in rows if r["recall_number"] not in exclude
            and r["product_description"] and r["reason_for_recall"]]
    rng.shuffle(pool)
    chosen, info = [], {}
    for r in pool:                                   # random part first: plain random draw, no keyword logic
        if len(chosen) >= n_random:
            break
        chosen.append(r)
        info[r["recall_number"]] = ("random", "")
    for group, quota in quotas.items():
        got = 0
        for r in pool:
            if got >= quota:
                break
            if r["recall_number"] in info:
                continue
            if keyword_group(r["reason_for_recall"]) == group:
                chosen.append(r)
                info[r["recall_number"]] = ("targeted", group)
                got += 1
    rng.shuffle(chosen)                              # mix so targeted records are not clustered
    return chosen, info


def build_xlsx(path, rows: list[dict]):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    g = wb.active
    g.title = "Guide"
    for i, line in enumerate(GUIDE_TEXT.splitlines(), 1):
        g.cell(row=i, column=1, value=line)
    g.column_dimensions["A"].width = 130

    ws = wb.create_sheet("Label")
    headers = ["recall_number", "product_description", "reason_for_recall",
               "my_reason_category", "my_active_ingredient", "notes"]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0B2545")
    for r in rows:
        ws.append([r["recall_number"], r["product_description"], r["reason_for_recall"], None, None, None])
    for col, w in zip("ABCDEF", [16, 60, 60, 24, 28, 30]):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row[:3] + row[5:]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
        for c in row[3:5]:
            c.fill = PatternFill("solid", fgColor="EAF1FB")
            c.alignment = Alignment(vertical="top")
    dv = DataValidation(type="list", formula1='"' + ",".join(CATEGORIES) + '"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Pick from the list",
                        error="Choose one of the six categories from the dropdown.")
    ws.add_data_validation(dv)
    dv.add(f"D2:D{len(rows) + 1}")
    ws.freeze_panes = "B2"
    wb.active = 1
    wb.save(path)
