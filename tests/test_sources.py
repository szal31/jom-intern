"""Resume bullets name the profile bullets they come from; code checks the source and the numbers."""
import copy

from core.pack import build_pack, numbered_profile
from tests.test_checker import GOOD, JOB, PROFILE
from tests.test_pack import scripted


def pack_with(bullets):
    pack = copy.deepcopy(GOOD)
    pack["resume"]["projects"] = [{"title": "Sales Dashboard", "dates": "2026", "bullets": bullets}]
    return pack


def built(bullets):
    cut = []
    pack, _ = build_pack(PROFILE, JOB, [], llm=scripted(pack_with(bullets), {"untraceable": []}, pack_with(bullets), {"untraceable": []}), cut=cut)
    return pack["resume"]["projects"][0]["bullets"] if pack["resume"]["projects"] else [], cut


def test_profile_bullets_are_numbered_for_the_model():
    numbered = numbered_profile(PROFILE)
    assert numbered["projects"][0]["id"] == "P1"
    assert numbered["projects"][0]["bullets"] == [{"id": "P1.1", "text": "Built a report on 12,000 rows, cutting errors by 15%"}]
    assert "contact" not in numbered


def test_reworded_bullet_with_its_source_and_numbers_is_kept():
    bullets, cut = built([{"text": "Built a Power BI report on 12,000 rows that cut errors by 15%", "sources": ["P1.1"]}])
    assert bullets == ["Built a Power BI report on 12,000 rows that cut errors by 15%"] and cut == []


def test_made_up_source_is_removed():
    bullets, cut = built([{"text": "Built a report on 12,000 rows", "sources": ["P7.3"]},
                          {"text": "Built a report on 12,000 rows", "sources": ["P1.1"]}])
    assert bullets == ["Built a report on 12,000 rows"] and cut == ["Built a report on 12,000 rows"]


def test_source_from_another_entry_is_removed():
    bullets, cut = built([{"text": "Tutored 8 students", "sources": ["E1.1"]}])
    assert "Tutored 8 students" in cut and "Tutored 8 students" not in bullets


def test_changed_number_is_removed():
    bullets, cut = built([{"text": "Built a report on 12,000 rows, cutting errors by 20%", "sources": ["P1.1"]}])
    assert "Built a report on 12,000 rows, cutting errors by 20%" in cut


def test_title_with_quote_marks_is_found_in_the_profile():
    from core.checker import check_pack
    title = 'Sales Forecasting for "Popia Nyum" (MAT530)'
    profile = copy.deepcopy(PROFILE)
    profile["projects"][0]["title"] = title
    pack = copy.deepcopy(GOOD)
    pack["resume"]["projects"] = [{"title": title, "dates": "2026", "bullets": ["Built a report on 12,000 rows"]}]
    assert not [p for p in check_pack(pack, profile, JOB, []) if "isn't in your profile" in p]


def test_the_ai_check_sees_the_job_ad_for_company_facts():
    llm = scripted(copy.deepcopy(GOOD), {"untraceable": []})
    build_pack(PROFILE, JOB, [], llm=llm)
    assert "JOB:" in llm.prompts[1] and JOB["posting_text"] in llm.prompts[1]


def test_bullet_without_a_source_is_checked_against_its_own_entry():
    bullets, cut = built(["Built a report on 12,000 rows", "Trained 40 analysts"])
    assert bullets == ["Built a report on 12,000 rows"] and cut == ["Trained 40 analysts"]
