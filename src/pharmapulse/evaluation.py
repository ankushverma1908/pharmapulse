"""Evaluation maths for the recall-classification task. Plain Python/pandas, no hidden dependencies."""
from __future__ import annotations

import math
import re

import pandas as pd

from .llm_schema import CATEGORIES

NONE_WORDS = {"", "none", "n/a", "na", "null", "nan", "-"}


def normalise_ingredient(s) -> str | None:
    if s is None or (isinstance(s, float) and math.isnan(s)):
        return None
    t = re.sub(r"\s+", " ", str(s).strip().lower())
    if t in NONE_WORDS:
        return None
    parts = sorted(p.strip() for p in t.split("/") if p.strip())
    return " / ".join(parts) or None


def ingredient_match(a, b) -> bool:
    """Exact match after normalisation (order of combined actives ignored)."""
    return normalise_ingredient(a) == normalise_ingredient(b)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def sign_test(b: int, c: int) -> float:
    """Exact two-sided p-value for paired correct/incorrect outcomes (b, c = discordant counts)."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def confusion(y_true: list[str], y_pred: list[str], labels=CATEGORIES) -> pd.DataFrame:
    cols = list(labels) + ["(invalid)"]
    m = pd.DataFrame(0, index=list(labels), columns=cols)
    for t, p in zip(y_true, y_pred):
        m.loc[t, p if p in labels else "(invalid)"] += 1
    m.index.name = "true \\ predicted"
    return m


def per_class(y_true: list[str], y_pred: list[str], labels=CATEGORIES) -> list[dict]:
    out = []
    for lab in labels:
        tp = sum(t == lab and p == lab for t, p in zip(y_true, y_pred))
        fp = sum(t != lab and p == lab for t, p in zip(y_true, y_pred))
        fn = sum(t == lab and p != lab for t, p in zip(y_true, y_pred))
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else (0.0 if (prec is not None and rec is not None) else None)
        out.append({"class": lab, "support": tp + fn, "predicted": tp + fp, "precision": prec, "recall": rec, "f1": f1})
    return out


def macro_f1(rows: list[dict]) -> float | None:
    f = [r["f1"] for r in rows if r["support"] > 0 and r["f1"] is not None]
    return sum(f) / len(f) if f else None


def read_labels(path) -> pd.DataFrame:
    df = pd.read_excel(path, sheet_name="Label", dtype=str)
    df = df.rename(columns=str.strip)
    need = {"recall_number", "my_reason_category", "my_active_ingredient"}
    if not need <= set(df.columns):
        raise ValueError(f"label sheet must have columns {sorted(need)}")
    df["my_reason_category"] = df["my_reason_category"].str.strip().str.lower()
    bad = df[~df["my_reason_category"].isin(CATEGORIES)]
    if len(bad):
        raise ValueError(f"{len(bad)} rows have a missing or invalid category, e.g. {bad['recall_number'].head(3).tolist()}. "
                         "Fill every row of column D using the dropdown.")
    return df


def labelled_ingredient_ids(labels: pd.DataFrame, ids: list[str]) -> list[str]:
    """Rows where the labeller typed something in my_active_ingredient. Blank = NOT labelled (left out);
    to say 'no drug' the labeller must type 'none'."""
    out = []
    for i in ids:
        v = labels.loc[i, "my_active_ingredient"]
        if isinstance(v, str) and v.strip() != "":
            out.append(i)
    return out
