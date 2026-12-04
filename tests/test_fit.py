"""The requirement checklist: the model points at numbered profile items and the app names them, so evidence can't be invented."""
from core.fit import check_fit, fit_summary, profile_items
from tests.test_checker import JOB, PROFILE
from tests.test_pack import scripted


def test_items_are_numbered_with_their_real_names():
    labels = {key: label for key, (label, _) in profile_items(PROFILE).items()}
    assert labels["S1"] == "Skills: Analytics: Power BI, Excel"
    assert labels["P1"] == "Project: Sales Dashboard"
    assert labels["E1"] == "Experience: Part-time Tutor"
    assert labels["D1"] == "Education: BSc Mathematics, UiTM"
    assert labels["W1"] == "Internship dates: 15 March 2027 to 4 July 2027, 14 to 16 weeks"


def test_evidence_is_mapped_back_and_made_up_numbers_count_as_missing():
    llm = scripted({"requirements": [
        {"requirement": "Power BI", "must": True, "evidence": ["S1", "P1"]},
        {"requirement": "Tableau", "must": True, "evidence": ["P9"]},      # no such item
        {"requirement": "Driving licence", "must": False, "evidence": []},
    ]})
    fit = check_fit(PROFILE, JOB, llm=llm)
    assert fit[0]["covered_by"] == ["Skills: Analytics: Power BI, Excel", "Project: Sales Dashboard"]
    assert fit[1]["covered_by"] == [] and fit[2]["covered_by"] == []
    assert "Jane Tan" not in llm.prompts[0] and "012-345 6789" not in llm.prompts[0]  # contact details stay out


def test_summary_counts_and_names_missing_must_haves():
    fit = [{"requirement": "SQL", "must": True, "covered_by": ["Skills: Programming: Python, SQL"]},
           {"requirement": "Tableau", "must": True, "covered_by": []},
           {"requirement": "Driving licence", "must": False, "covered_by": []}]
    assert fit_summary(fit) == "Your profile covers 1 of 3. Must-haves missing: 1."
    assert fit_summary(fit[:1]) == "Your profile covers 1 of 1."
