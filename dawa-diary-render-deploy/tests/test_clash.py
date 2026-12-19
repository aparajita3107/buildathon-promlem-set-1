"""8+ clash test cases from your brief. Run: pytest -q tests/test_clash.py"""
import pytest
from services.clash import check_medicines, resolve


def run(new, allergies=(), active=()):
    return check_medicines([{"id": f"n{i}", "name": n} for i, n in enumerate(new)], list(allergies),
                           [{"name": a} for a in active])


def test1_amoxicillin_with_penicillin_allergy_is_high_allergy_clash():
    w = run(["Amoxicillin 250mg"], ["Penicillin"])
    assert [(x["type"], x["severity"]) for x in w] == [("allergy_clash", "high")]
    assert w[0]["relatedTo"] == "Penicillin"


def test2_ibuprofen_with_old_aspirin_is_medium_clash():
    w = run(["Ibuprofen 400mg"], active=["Aspirin 75mg"])
    assert [(x["type"], x["severity"]) for x in w] == [("medicine_clash", "medium")]


def test3_crocin_with_dolo_is_duplicate():
    w = run(["Crocin 500"], active=["Dolo 650"])
    assert [x["type"] for x in w] == ["duplicate_therapy"]


def test4_unknown_syrup_says_could_not_check():
    w = run(["Zyxovel Syrup"])
    assert [x["type"] for x in w] == ["unknown_medicine"]
    assert w[0]["message_en"] == "We could not check this medicine. Please ask your doctor or pharmacist."


def test5_common_medicines_no_allergies_no_warnings():
    assert run(["Paracetamol 500mg", "Pantoprazole 40mg"], [], ["Cetirizine 10mg"]) == []


def test6_warfarin_with_aspirin_is_high():
    w = run(["Warfarin 2mg"], active=["Aspirin 75mg"])
    assert [(x["type"], x["severity"]) for x in w] == [("medicine_clash", "high")]


def test7_metformin_with_alcohol_syrup_is_low_shown_as_info():
    w = run(["Alcohol based cough syrup"], active=["Metformin 500mg"])
    assert [(x["type"], x["severity_raw"], x["severity"]) for x in w] == [("medicine_clash", "low", "info")]


def test8_amlodipine_simvastatin_and_clarithromycin_atorvastatin():
    assert run(["Simvastatin 20mg"], active=["Amlodipine 5mg"])[0]["severity"] == "medium"
    assert run(["Clarithromycin 250mg"], active=["Atorvastatin 10mg"])[0]["severity"] == "medium"


def test_sulfa_allergy_and_cotrimoxazole_brand():
    w = run(["Septran DS"], ["Sulfa Drugs", "Peanuts"])
    assert [(x["type"], x["severity"]) for x in w] == [("allergy_clash", "high")]


def test_penicillin_allergy_cephalosporin_is_only_possible_cross_reaction():
    assert run(["Cefixime 200"], ["Penicillin"])[0]["severity"] == "medium"


def test_two_new_brands_of_same_generic_in_one_prescription_are_duplicates():
    assert [x["type"] for x in run(["Crocin 500", "Dolo 650"])] == ["duplicate_therapy"]


@pytest.mark.parametrize("meds,al,act", [
    (["Amoxicillin"], ["Penicillin"], []), (["Ibuprofen"], [], ["Aspirin"]), (["Crocin"], [], ["Dolo"]),
    (["Warfarin"], [], ["Aspirin"]), (["Simvastatin"], [], ["Amlodipine"]), (["Septran"], ["Sulfa"], []),
])
def test_wording_rules(meds, al, act):
    for x in run(meds, al, act):
        for lang in ("message_en",):
            m = x[lang].lower()
            assert "may clash" in m and m.rstrip(".").endswith("please consult your doctor")
            assert "do not take" not in m and "safe" not in m
        assert x["message_hi"] and x["message_bn"]


def test_resolve_brands_and_unknown():
    assert resolve("Combiflam") == ["ibuprofen", "paracetamol"]
    assert resolve("Dolo 650") == ["paracetamol"]
    assert resolve("Mystery Syrup") == []
