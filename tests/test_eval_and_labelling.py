import math

import pytest

from pharmapulse.evaluation import (confusion, ingredient_match, labelled_ingredient_ids, macro_f1,
                                    normalise_ingredient, per_class, read_labels, sign_test, wilson)
from pharmapulse.labelling import TARGET_QUOTAS, build_xlsx, keyword_group, select_records
from pharmapulse.llm_schema import CATEGORIES, build_system


# ---- metrics ----
def test_wilson_known_values():
    lo, hi = wilson(50, 100)
    assert lo == pytest.approx(0.404, abs=0.003) and hi == pytest.approx(0.596, abs=0.003)
    assert wilson(0, 0)[0] != wilson(0, 0)[0]          # nan for n=0
    assert wilson(10, 10)[1] == 1.0


def test_sign_test():
    assert sign_test(0, 0) == 1.0
    assert sign_test(5, 5) == 1.0
    assert sign_test(10, 0) == pytest.approx(2 / 1024)


def test_per_class_and_macro():
    yt = ["sterility", "sterility", "other", "contamination"]
    yp = ["sterility", "other", "other", "sterility"]
    rows = {r["class"]: r for r in per_class(yt, yp)}
    assert rows["sterility"]["precision"] == pytest.approx(0.5) and rows["sterility"]["recall"] == pytest.approx(0.5)
    assert rows["other"]["precision"] == pytest.approx(0.5) and rows["other"]["recall"] == 1.0
    assert rows["contamination"]["recall"] == 0.0 and rows["contamination"]["precision"] is None
    assert rows["potency_dissolution"]["support"] == 0 and rows["potency_dissolution"]["f1"] is None
    assert 0 < macro_f1(list(rows.values())) < 1


def test_confusion_counts_invalid_predictions():
    cm = confusion(["other", "other"], ["other", "(invalid)"])
    assert cm.loc["other", "other"] == 1 and cm.loc["other", "(invalid)"] == 1 and cm.values.sum() == 2


@pytest.mark.parametrize("a,b,ok", [("Metformin", "metformin ", True), ("b / a", "a / b", True),
                                    (None, "none", True), ("N/A", None, True), ("metformin", "metformin hcl", False),
                                    ("aspirin", None, False)])
def test_ingredient_match(a, b, ok):
    assert ingredient_match(a, b) is ok


def test_normalise_empty_is_none():
    assert normalise_ingredient("  ") is None and normalise_ingredient(float("nan")) is None


# ---- sample selection ----
def make_rows(n=600):
    kws = ["Mislabeled carton", "Failed dissolution", "Unapproved drug", "Lack of assurance of sterility", "cGMP deviations"]
    return [{"recall_number": f"D-{i}", "product_description": f"Drug{i} tablets", "reason_for_recall": kws[i % 5] + f" {i}"}
            for i in range(n)]


def test_selection_sizes_no_overlap_and_reproducible():
    rows = make_rows()
    excl = {f"D-{i}" for i in range(50)}
    a, info = select_records(rows, 60, TARGET_QUOTAS, seed=7, exclude=excl)
    b, _ = select_records(rows, 60, TARGET_QUOTAS, seed=7, exclude=excl)
    assert [r["recall_number"] for r in a] == [r["recall_number"] for r in b]
    ids = [r["recall_number"] for r in a]
    assert len(ids) == len(set(ids)) == 100 and not set(ids) & excl
    assert sum(v[0] == "random" for v in info.values()) == 60
    assert sum(v == ("targeted", "labeling_packaging") for v in info.values()) == 14


def test_keyword_group_does_not_use_sterility_words():
    assert keyword_group("Lack of assurance of sterility") is None
    assert keyword_group("Failed USP Dissolution Test") == "potency_dissolution"


# ---- label sheet round trip ----
def test_label_sheet_roundtrip_and_validation(tmp_path):
    from openpyxl import load_workbook
    rows = make_rows(5)
    p = tmp_path / "s.xlsx"
    build_xlsx(p, rows)
    wb = load_workbook(p)
    ws = wb["Label"]
    assert ws.data_validations.dataValidation[0].formula1.count(",") == len(CATEGORIES) - 1
    with pytest.raises(ValueError):                    # blank labels must be rejected
        read_labels(p)
    for r in range(2, 7):
        ws.cell(row=r, column=4, value=" Sterility ")
        ws.cell(row=r, column=5, value="Drug")
    wb.save(p)
    df = read_labels(p)
    assert set(df["my_reason_category"]) == {"sterility"} and len(df) == 5


def test_v2_prompt_contains_pre_declared_tiebreak():
    assert "specific cause" in build_system("v2") and "specific cause" not in build_system("v1")
    assert not math.isnan(len(build_system("v2")))


def test_blank_ingredient_is_not_labelled_but_none_is():
    import pandas as pd
    df = pd.DataFrame({"my_active_ingredient": [None, "  ", "none", "metformin"]},
                      index=["a", "b", "c", "d"])
    assert labelled_ingredient_ids(df, ["a", "b", "c", "d"]) == ["c", "d"]
