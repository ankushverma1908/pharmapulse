import pytest

from pharmapulse.ingredients import compare

# Pairs taken from the author's own mismatch listing; the matcher v1 calls them "none", v2 (post-hoc) fixes generic artefacts.
FIXED_BY_V2 = [("fosfomycin", "FOSFOMYCIN TROMETHAMINE"), ("nipocalimab", "NIPOCALIMAB-AAHU"),
               ("estradiol", "ESTRADIOL TRANSDERMAL"), ("hypromellose", "HYPROMELLOSE EYE DROPS 0.7%"),
               ("clobetasol", "CLOBETASOL PROPIONATE"), ("pemetrexed", "PEMETREXED DISODIUM"),
               ("acamprosate", "ACAMPROSATE CALCIUM ENTERIC-COATED"), ("metoprolol", "METOPROLOL SUCCINATE ER TABLETS"),
               ("sodium chloride", "SODIUM CHLORIDE FOR IRRIGATION")]
STILL_DIFFERENT = [("menthol / methyl salicylate", "ELECTRIC MEDICATED BALM ULTRA STRENGTH"),
                   ("levothyroxine / liothyronine", "THYROID"), ("clevidipine", "CLEVIPIDINE"),
                   ("tetrahydrozoline", "GLYCERIN, NAPHAZOLINE HYDROCHLORIDE")]


@pytest.mark.parametrize("model,official", FIXED_BY_V2)
def test_v1_unchanged_and_v2_fixes_artefacts(model, official):
    assert compare(model, official) == "none"          # the pre-declared matcher is NOT altered
    assert compare(model, official, "v2") == "exact"


@pytest.mark.parametrize("model,official", STILL_DIFFERENT)
def test_v2_does_not_paper_over_real_differences(model, official):
    assert compare(model, official, "v2") in {"none", "partial"}


@pytest.mark.parametrize("a,b", [("aspirin", "IBUPROFEN"), ("metformin", "GLIPIZIDE"), ("sugar", "PRESERVATIVE-FREE SALINE")])
def test_v2_has_no_false_matches_on_unrelated_drugs(a, b):
    assert compare(a, b, "v2") == "none"
