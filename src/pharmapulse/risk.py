"""Explainable risk score + backtest maths (no database access here; inputs are DataFrames).

Design rules (see docs/backtest_protocol.md):
- Every score is a weighted sum of visible components, so any score can be explained component by component.
- Point-in-time: features use ONLY events strictly BEFORE the cutoff; outcomes use only events AFTER it.
- Weights are judgement-based priors fixed before the backtest. They are never tuned on backtest results.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from .ingredients import ingredient_set

WEIGHTS_MFR = {"frequency": 0.35, "severity": 0.25, "recency": 0.25, "supply": 0.15}
WEIGHTS_DRUG = {"frequency": 0.30, "severity": 0.20, "recency": 0.20, "supply": 0.20, "ae": 0.10}
# The FINAL drug score uses exactly the weights that were backtested (adverse events are shown separately, not scored):
# see the addendum in docs/backtest_protocol.md.
def _drop_ae(w: dict) -> dict:
    keep = {k: v for k, v in w.items() if k != "ae"}
    t = sum(keep.values())
    return {k: v / t for k, v in keep.items()}


WEIGHTS_DRUG_FINAL = _drop_ae(WEIGHTS_DRUG)
LOOKBACK_MONTHS = 36
RECENT_MONTHS = 12
SEV_PRIOR, SEV_PRIOR_N = 2.0, 3          # shrink toward "Class II" so one Class I recall does not give severity 1.0
COMPONENT_LABELS = {"frequency": "recall frequency (36 months)", "severity": "recall severity (FDA class)",
                    "recency": "recent recalls (12 months)", "supply": "shortage / discontinuation notices (36 months)",
                    "ae": "adverse-event screening signal (FAERS, screening only)"}


# ------------------------------------------------------------------ entities and events
def _key(text) -> str | None:
    s = ingredient_set(text, "v2")
    return " / ".join(sorted(s)) if s else None


def drug_entity(drug_name, source, llm_ingredient) -> str | None:
    """Official FDA name if the recall has one, else the model's ingredient, else the guessed name."""
    if source == "openfda" and drug_name:
        return _key(drug_name)
    if isinstance(llm_ingredient, str) and llm_ingredient.strip():
        return _key(llm_ingredient)
    return _key(drug_name)


def make_events(recalls: pd.DataFrame, shortages: pd.DataFrame, level: str) -> pd.DataFrame:
    """Columns: entity, date, kind ('recall'|'supply'), severity (recalls only)."""
    r = recalls.copy()
    r["date"] = pd.to_datetime(r["report_date"], errors="coerce")
    r["severity"] = pd.to_numeric(r["severity_rank"], errors="coerce").fillna(SEV_PRIOR)
    s = shortages.copy()
    s["date"] = pd.to_datetime(s["start_date"], errors="coerce")
    if level == "manufacturer":
        r["entity"] = r["manufacturer"]
        s = s.assign(entity=s["manufacturers"].fillna("").str.split("|")).explode("entity")
    elif level == "drug":
        r["entity"] = [drug_entity(a, b, c) for a, b, c in zip(r["drug_name"], r["drug_name_source"], r["llm_ingredient"])]
        s["entity"] = [_key(x) for x in s["drug_name"]]
    else:
        raise ValueError(level)
    r["kind"], s["kind"], s["severity"] = "recall", "supply", np.nan
    ev = pd.concat([r[["entity", "date", "kind", "severity"]], s[["entity", "date", "kind", "severity"]]])
    ev = ev[ev["entity"].notna() & (ev["entity"] != "") & ev["date"].notna()]
    return ev.reset_index(drop=True)


# ------------------------------------------------------------------ point-in-time features and score
def features_asof(events: pd.DataFrame, cutoff) -> pd.DataFrame:
    cutoff = pd.Timestamp(cutoff)
    ev = events[events["date"] < cutoff]                         # STRICTLY before the cutoff: no leakage
    # Windows are [cutoff - N months, cutoff): the start day is included, the cutoff day itself is excluded.
    rec, sup = ev[ev["kind"] == "recall"], ev[ev["kind"] == "supply"]
    look = cutoff - pd.DateOffset(months=LOOKBACK_MONTHS)
    recent = cutoff - pd.DateOffset(months=RECENT_MONTHS)
    f = pd.DataFrame({"n_recalls_total": rec.groupby("entity").size()})     # candidates = entities with >=1 prior recall
    rl = rec[rec["date"] >= look]
    f["n_recalls_36m"] = rl.groupby("entity").size()
    f["sev_sum_36m"] = rl.groupby("entity")["severity"].sum()
    f["n_recalls_12m"] = rec[rec["date"] >= recent].groupby("entity").size()
    f["n_supply_36m"] = sup[sup["date"] >= look].groupby("entity").size().reindex(f.index)
    f = f.fillna(0)
    f.index.name = "entity"
    return f


def _pct(series: pd.Series) -> pd.Series:
    out = series.rank(pct=True, method="average")
    return out.where(series > 0, 0.0)


def score(feats: pd.DataFrame, weights: dict, ae_component: pd.Series | None = None) -> pd.DataFrame:
    f = feats.copy()
    n = f["n_recalls_36m"]
    comp = pd.DataFrame(index=f.index)
    comp["frequency"] = _pct(n)
    sev = (f["sev_sum_36m"] + SEV_PRIOR * SEV_PRIOR_N) / (n + SEV_PRIOR_N) / 3.0
    comp["severity"] = sev.where(n > 0, 0.0)
    comp["recency"] = _pct(f["n_recalls_12m"])
    comp["supply"] = _pct(f["n_supply_36m"])
    if "ae" in weights:
        comp["ae"] = (ae_component.reindex(f.index).fillna(0.0) if ae_component is not None else 0.0)
    out = f.join(comp.add_prefix("comp_"))
    for k, w in weights.items():
        out[f"contrib_{k}"] = w * comp[k]
    out["score"] = 100 * out[[f"contrib_{k}" for k in weights]].sum(axis=1)
    out["why"] = [explain(row, weights) for _, row in out.iterrows()]
    return out.sort_values("score", ascending=False)


def explain(row, weights, top: int = 2) -> str:
    parts = sorted(((row[f"contrib_{k}"], k) for k in weights), reverse=True)[:top]
    return "; ".join(f"{COMPONENT_LABELS[k]} +{100 * c:.1f}" for c, k in parts if c > 0) or "no recent activity"


def normalise(weights: dict, drop: str | None = None) -> dict:
    w = {k: v for k, v in weights.items() if k != drop}
    t = sum(w.values())
    return {k: v / t for k, v in w.items()}


# ------------------------------------------------------------------ outcomes
def positives(events: pd.DataFrame, cutoff, months: int = 12, kinds=("recall", "supply")) -> set:
    cutoff = pd.Timestamp(cutoff)
    end = cutoff + pd.DateOffset(months=months)
    ev = events[(events["date"] >= cutoff) & (events["date"] < end) & events["kind"].isin(kinds)]
    return set(ev["entity"])


# ------------------------------------------------------------------ metrics
def precision_at_k(values: np.ndarray, labels: np.ndarray, k: int, n_shuffles: int = 200, seed: int = 0) -> float:
    """Expected precision@k with ties broken at random (a coin-flip among tied entities, no hidden ordering)."""
    rng = np.random.default_rng(seed)
    k = min(k, len(values))
    acc = []
    for _ in range(n_shuffles):
        order = np.lexsort((rng.random(len(values)), -values))
        acc.append(labels[order[:k]].mean())
    return float(np.mean(acc))


def auc(values: np.ndarray, labels: np.ndarray) -> float:
    s = pd.Series(values)
    ranks = s.rank(method="average").to_numpy()
    n_pos = int(labels.sum())
    n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    return float((ranks[labels == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def bootstrap_auc_diff(a: np.ndarray, b: np.ndarray, labels: np.ndarray, n_boot: int = 500, seed: int = 0):
    """95% bootstrap interval for AUC(a) - AUC(b), resampling entities."""
    rng = np.random.default_rng(seed)
    n = len(labels)
    diffs = []
    for _ in range(n_boot):
        idx = rng.integers(0, n, n)
        if labels[idx].sum() in (0, n):
            continue
        diffs.append(auc(a[idx], labels[idx]) - auc(b[idx], labels[idx]))
    if not diffs:
        return float("nan"), float("nan")
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return float(lo), float(hi)


# ------------------------------------------------------------------ adverse-event screening (PRR)
def prr_stats(a: int, n_drug: int, event_total: int, db_total: int):
    """Proportional reporting ratio for one drug-event pair. a = reports with drug AND event; n_drug = drug's reports;
    event_total = all reports with the event; db_total = all reports. Returns (prr, chi2) or (None, None)."""
    b = n_drug - a
    c = event_total - a
    d = (db_total - n_drug) - c
    if min(a, b, c, d) < 0 or n_drug <= 0 or (c + d) <= 0 or c == 0:
        return None, None
    prr = (a / n_drug) / (c / (c + d))
    n = a + b + c + d
    chi2 = n * (a * d - b * c) ** 2 / ((a + b) * (c + d) * (a + c) * (b + d))
    return prr, chi2


def evans_signal(a: int, prr: float | None, chi2: float | None) -> bool:
    """Screening criteria (Evans et al.): at least 3 reports, PRR >= 2, chi-square >= 4. NOT proof of causation."""
    return prr is not None and a >= 3 and prr >= 2.0 and chi2 >= 4.0


def ae_components(ae: pd.DataFrame, global_counts: dict, db_total: int) -> pd.Series:
    """Per drug entity: share of its testable reaction terms that meet the screening criteria (0-1)."""
    rows = []
    for name, g in ae.groupby("drug_name"):
        n_drug = int(g["drug_total_reports"].max())
        tested = flagged = 0
        for _, r in g.iterrows():
            ev_total = global_counts.get(r["reaction_term"])
            if not ev_total:
                continue
            p, c2 = prr_stats(int(r["reports"]), n_drug, int(ev_total), int(db_total))
            if p is None:
                continue
            tested += 1
            flagged += evans_signal(int(r["reports"]), p, c2)
        if tested:
            rows.append((_key(name), flagged / tested))
    s = pd.Series({k: v for k, v in rows if k})
    return s.groupby(level=0).max()


FLUID_WORDS = {"water", "sodium", "chloride", "dextrose", "monohydrate", "lactate", "calcium", "magnesium", "potassium", "and"}


def is_fluid(name) -> bool:
    """Fluids, diluents and electrolyte carriers (water, sodium chloride, dextrose, lactated mixtures...). Their adverse-event
    signals mostly reflect co-listed products and the clinical setting, not the fluid itself."""
    words = re.findall(r"[a-z]+", str(name).lower())
    return bool(words) and all(w in FLUID_WORDS for w in words)


def safety_table(ae: pd.DataFrame, global_counts: dict, db_total: int, min_reports: int = 1000,
                 suspect_terms: int = 15, suspect_share: float = 0.25) -> pd.DataFrame:
    """One row per drug-reaction pair: PRR, chi-square and the screening flag. SCREENING ONLY: voluntary reports,
    no causation; counts include reports where the drug was only a concomitant medicine.
    Data-quality guards (judgement thresholds, set after viewing the first output, NOT tuned on any backtest):
      low_volume      = the drug has fewer than `min_reports` reports in total
      suspect_profile = at least `suspect_terms` of the drug's reaction terms each appear in >= `suspect_share` of its
                        reports (typical of a few very large reports, not of a pattern across many patients)
      fluid_or_carrier = water, sodium chloride, dextrose and similar fluid / electrolyte products (see is_fluid)
      passes_guards   = screening_signal and none of the three guards above. Still SCREENING ONLY and prone to confounding."""
    rows = []
    for _, r in ae.iterrows():
        n_drug, a = int(r["drug_total_reports"]), int(r["reports"])
        ev_total = global_counts.get(r["reaction_term"])
        p = c2 = None
        if ev_total:
            p, c2 = prr_stats(a, n_drug, int(ev_total), int(db_total))
        rows.append({"drug": r["drug_name"], "reaction": r["reaction_term"], "reports": a,
                     "serious_reports": int(r["serious_reports"]),
                     "serious_pct": round(100 * r["serious_reports"] / a, 1) if a else None,
                     "drug_total_reports": n_drug, "share_of_drug_reports": a / n_drug if n_drug else None,
                     "prr": p, "chi2": c2, "testable": p is not None, "screening_signal": evans_signal(a, p, c2)})
    t = pd.DataFrame(rows)
    if t.empty:
        return t
    high = t["share_of_drug_reports"] >= suspect_share
    t["terms_at_high_share"] = high.groupby(t["drug"]).transform("sum")
    t["low_volume"] = t["drug_total_reports"] < min_reports
    t["suspect_profile"] = t["terms_at_high_share"] >= suspect_terms
    t["fluid_or_carrier"] = t["drug"].map(is_fluid)
    t["passes_guards"] = t["screening_signal"] & ~t["low_volume"] & ~t["suspect_profile"] & ~t["fluid_or_carrier"]
    return t
