import numpy as np
import pandas as pd
import pytest

from pharmapulse.risk import (WEIGHTS_DRUG, WEIGHTS_MFR, ae_components, auc, drug_entity, evans_signal, features_asof,
                              make_events, normalise, positives, precision_at_k, prr_stats, score)


def ev(rows):
    return pd.DataFrame(rows, columns=["entity", "date", "kind", "severity"]).assign(date=lambda d: pd.to_datetime(d["date"]))


BASE = [("A", "2022-03-01", "recall", 3), ("A", "2022-09-01", "recall", 2), ("A", "2023-06-01", "recall", 1),
        ("B", "2022-05-01", "recall", 2), ("C", "2019-12-01", "recall", 2), ("A", "2022-07-01", "supply", np.nan)]


def test_no_leakage_future_events_do_not_change_features():
    cutoff = "2023-01-01"
    before = features_asof(ev(BASE), cutoff)
    future = BASE + [("A", "2023-01-01", "recall", 3), ("A", "2024-05-01", "recall", 3), ("B", "2023-02-01", "supply", np.nan),
                     ("NEW", "2023-03-01", "recall", 2)]
    after = features_asof(ev(future), cutoff)
    pd.testing.assert_frame_equal(before, after)            # an event ON the cutoff day or later must be invisible
    assert "NEW" not in after.index                          # candidates need a PRIOR recall


def test_features_counts_and_windows():
    f = features_asof(ev(BASE), "2023-01-01")
    assert f.loc["A", "n_recalls_total"] == 2 and f.loc["A", "n_recalls_12m"] == 2 and f.loc["A", "n_supply_36m"] == 1
    assert f.loc["C", "n_recalls_36m"] == 0                  # 2019-12 is before the window [cutoff-36m, cutoff) = [2020-01-01, 2023-01-01)


def test_score_contributions_sum_to_score_and_weights_sum_to_one():
    assert sum(WEIGHTS_MFR.values()) == pytest.approx(1) and sum(WEIGHTS_DRUG.values()) == pytest.approx(1)
    s = score(features_asof(ev(BASE), "2023-01-01"), WEIGHTS_MFR)
    contribs = s[[c for c in s.columns if c.startswith("contrib_")]].sum(axis=1) * 100
    np.testing.assert_allclose(contribs, s["score"])
    assert s.index[0] == "A" and 0 <= s["score"].max() <= 100
    assert "recall" in s.loc["A", "why"]


def test_zero_activity_gets_zero_components_and_severity_is_shrunk():
    s = score(features_asof(ev(BASE), "2023-01-01"), WEIGHTS_MFR)
    assert s.loc["C", "comp_frequency"] == 0 and s.loc["C", "comp_severity"] == 0 and s.loc["C", "score"] == 0
    one_class_i = score(features_asof(ev([("X", "2022-06-01", "recall", 3)]), "2023-01-01"), WEIGHTS_MFR)
    assert one_class_i.loc["X", "comp_severity"] < 1.0       # a single Class I recall must not max out severity


def test_positives_window_and_kinds():
    e = ev(BASE + [("B", "2023-04-01", "supply", np.nan), ("C", "2024-02-01", "recall", 2)])
    assert positives(e, "2023-01-01") == {"A", "B"}          # C's recall is 13 months after the cutoff
    assert positives(e, "2023-01-01", kinds=("supply",)) == {"B"}
    assert positives(e, "2023-01-01", months=24) == {"A", "B", "C"}


def test_auc_known_values_and_ties():
    assert auc(np.array([3, 2, 1]), np.array([1, 0, 0])) == 1.0
    assert auc(np.array([1, 2, 3]), np.array([1, 0, 0])) == 0.0
    assert auc(np.array([1, 1, 1, 1]), np.array([1, 0, 1, 0])) == 0.5


def test_precision_at_k_random_tie_break_is_fair():
    vals = np.ones(100)
    labels = np.array([1] * 50 + [0] * 50)
    assert precision_at_k(vals, labels, 10) == pytest.approx(0.5, abs=0.05)      # not 1.0 (ordering must not leak)
    perfect = np.array([1] * 10 + [0] * 90)
    assert precision_at_k(np.arange(100.0)[::-1], perfect, 10) == 1.0           # a ranking that is right scores 1.0


def test_prr_known_value_and_evans_rules():
    p, c2 = prr_stats(a=20, n_drug=100, event_total=30, db_total=1000)      # b=80, c=10, d=890
    assert p == pytest.approx((20 / 100) / (10 / 900))
    expected_chi2 = 1000 * (20 * 890 - 80 * 10) ** 2 / (100 * 900 * 30 * 970)
    assert c2 == pytest.approx(expected_chi2)
    assert evans_signal(20, p, c2) and not evans_signal(2, p, c2) and not evans_signal(20, 1.5, 10)
    zero_prr, zero_chi2 = prr_stats(0, 100, 30, 1000)
    assert zero_prr == 0.0 and not evans_signal(0, zero_prr, zero_chi2)      # PRR 0 is valid and can never be a signal
    assert prr_stats(5, 100, 5, 1000) == (None, None)                        # no other-drug reports with the event: undefined


def test_ae_components_fraction_flagged():
    ae = pd.DataFrame({"drug_name": ["drugx"] * 2, "reaction_term": ["RASH", "COMMON"], "reports": [20, 30],
                       "serious_reports": [5, 5], "drug_total_reports": [100, 100], "drug_serious_reports": [10, 10]})
    s = ae_components(ae, {"RASH": 30, "COMMON": 400}, 1000)
    assert s["drugx"] == 0.5                                   # RASH flagged (PRR 18), COMMON not


def test_entity_linking_recall_and_shortage_meet():
    assert drug_entity("rocuronium bromide", "openfda", None) == drug_entity("x", "parsed", "Rocuronium")
    recalls = pd.DataFrame({"manufacturer": ["acme"], "drug_name": ["rocuronium bromide"], "drug_name_source": ["openfda"],
                            "llm_ingredient": [None], "severity_rank": [2], "report_date": ["2022-01-01"]})
    shortages = pd.DataFrame({"drug_name": ["rocuronium bromide"], "status": ["Current"], "start_date": ["2022-06-01"],
                              "manufacturers": ["acme|beta"]})
    d = make_events(recalls, shortages, "drug")
    assert d["entity"].nunique() == 1
    m = make_events(recalls, shortages, "manufacturer")
    assert set(m.loc[m.kind == "supply", "entity"]) == {"acme", "beta"}


def test_normalise_drops_component():
    w = normalise(WEIGHTS_DRUG, drop="ae")
    assert "ae" not in w and sum(w.values()) == pytest.approx(1)


def test_bootstrap_is_safe_on_degenerate_input():
    from pharmapulse.risk import bootstrap_auc_diff
    lo, hi = bootstrap_auc_diff(np.array([1.0, 2.0, 3.0]), np.array([3.0, 2.0, 1.0]), np.array([1, 1, 1]), n_boot=20)
    assert np.isnan(lo) and np.isnan(hi)                    # all-positive labels: undefined, but no crash


def test_safety_table_flags_and_marks_untestable():
    from pharmapulse.risk import safety_table
    ae = pd.DataFrame({"drug_name": ["x", "x", "x"], "reaction_term": ["RASH", "COMMON", "UNSEEN"], "reports": [20, 30, 5],
                       "serious_reports": [5, 10, 1], "drug_total_reports": [100, 100, 100], "drug_serious_reports": [20] * 3})
    t = safety_table(ae, {"RASH": 30, "COMMON": 400}, 1000).set_index("reaction")
    assert bool(t.loc["RASH", "screening_signal"]) and not bool(t.loc["COMMON", "screening_signal"])
    assert not bool(t.loc["UNSEEN", "testable"]) and not bool(t.loc["UNSEEN", "screening_signal"])
    assert t.loc["RASH", "serious_pct"] == 25.0


def test_safety_guards_exclude_low_volume_and_suspect_profiles():
    from pharmapulse.risk import safety_table
    rows = []
    for i in range(20):                                       # tiny drug whose 20 terms each appear in ~half its reports
        rows.append({"drug_name": "tiny", "reaction_term": f"T{i}", "reports": 150, "serious_reports": 150,
                     "drug_total_reports": 300, "drug_serious_reports": 300})
    rows.append({"drug_name": "big", "reaction_term": "RASH", "reports": 600, "serious_reports": 100,
                 "drug_total_reports": 5000, "drug_serious_reports": 800})
    rows.append({"drug_name": "big", "reaction_term": "COMMON", "reports": 900, "serious_reports": 100,
                 "drug_total_reports": 5000, "drug_serious_reports": 800})
    gl = {f"T{i}": 2000 for i in range(20)}
    gl.update({"RASH": 3000, "COMMON": 400000})
    t = safety_table(pd.DataFrame(rows), gl, 1_000_000)
    assert t[t.drug == "tiny"]["screening_signal"].all()          # basic criteria flag them...
    assert not t[t.drug == "tiny"]["passes_guards"].any()       # ...the guards remove them
    big = t[t.drug == "big"].set_index("reaction")
    assert bool(big.loc["RASH", "passes_guards"]) and not bool(big.loc["COMMON", "passes_guards"])


def test_final_drug_weights_equal_the_backtested_weights():
    from pharmapulse.risk import WEIGHTS_DRUG_FINAL
    assert WEIGHTS_DRUG_FINAL == normalise(WEIGHTS_DRUG, drop="ae") and "ae" not in WEIGHTS_DRUG_FINAL


def test_fluid_rule_catches_carriers_but_not_active_drugs():
    from pharmapulse.risk import is_fluid, safety_table
    for name in ["water", "sodium chloride", "dextrose monohydrate", "potassium chloride",
                 "dextrose monohydrate sodium chloride sodium lactate calcium chloride magnesium chloride",
                 "sodium chloride sodium lactate calcium chloride magnesium chloride and dextrose"]:
        assert is_fluid(name), name
    for name in ["fentanyl citrate", "sodium bicarbonate", "calcium carbonate", "methylprednisolone acetate", ""]:
        assert not is_fluid(name), name
    ae = pd.DataFrame({"drug_name": ["water"], "reaction_term": ["RASH"], "reports": [600], "serious_reports": [100],
                       "drug_total_reports": [5000], "drug_serious_reports": [800]})
    t = safety_table(ae, {"RASH": 3000}, 1_000_000)
    assert bool(t.loc[0, "screening_signal"]) and not bool(t.loc[0, "passes_guards"])      # flagged, but excluded as a carrier
