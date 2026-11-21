from pharmapulse import quality

# SYNTHETIC records for testing only (not real FDA data).
GOOD = {"recall_number": "D-1", "classification": "Class II", "reason_for_recall": "synthetic reason",
        "recalling_firm": "Acme Pharma Inc", "report_date": "20240102", "openfda": {"generic_name": ["TESTDRUG"]}}


def test_clean_enforcement_has_no_issues():
    out = quality.check_enforcement([GOOD, {**GOOD, "recall_number": "D-2"}])
    assert out["issues"] == [] and out["duplicate_recall_numbers"] == 0
    assert out["openfda_generic_name_coverage_pct"] == 100.0


def test_detects_duplicates_bad_class_missing_reason_and_low_coverage():
    bad = {**GOOD, "classification": "Not Yet Classified", "reason_for_recall": "", "openfda": {}, "report_date": "2024"}
    out = quality.check_enforcement([GOOD, GOOD, bad])
    assert out["duplicate_recall_numbers"] == 2
    assert out["invalid_classification"] == {"Not Yet Classified": 1}
    assert out["missing_reason_pct"] == 33.3
    assert out["bad_report_dates"] == 1


def test_empty_input():
    assert quality.check_enforcement([])["issues"] == ["no records"]
    assert quality.check_shortages([])["issues"] == ["no records"]


def test_shortage_name_coverage_and_field_profile():
    recs = [{"generic_name": "a", "status": "Current"}, {"openfda": {"generic_name": ["B"]}}, {"status": ""}]
    out = quality.check_shortages(recs)
    assert out["generic_name_coverage_pct"] == 66.7
    assert out["field_fill_pct"]["status"] == 33.3
    assert out["issues"]  # <80% coverage flagged
