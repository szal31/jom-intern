"""Draft answers to 'Why this company / Why you' and one extra form question, checked like the letter."""
from core.answers import answer_problems, draft_answers
from tests.test_checker import JOB, PROFILE
from tests.test_pack import scripted


def test_questions_include_the_company_and_an_extra_one_and_leave_contact_out():
    llm = scripted({"answers": [{"question": "q", "answer": "Acme Malaysia builds reports."}, {"question": "q", "answer": "I built a dashboard."},
                                {"question": "q", "answer": "I like data."}]})
    answers = draft_answers(PROFILE, JOB, "What do you hope to learn?", llm=llm)
    assert [a["question"] for a in answers] == ["Why do you want to work at Acme Malaysia?", "Why are you a good fit for this role?",
                                                "What do you hope to learn?"]
    assert answers[1]["answer"] == "I built a dashboard."
    assert "Jane Tan" not in llm.prompts[0] and "012-345 6789" not in llm.prompts[0]


def test_missing_answers_come_back_empty_rather_than_shifting():
    answers = draft_answers(PROFILE, JOB, "", llm=scripted({"answers": [{"question": "q", "answer": "Only one."}]}))
    assert [a["answer"] for a in answers] == ["Only one.", ""]


def test_answers_are_checked_like_the_letter_without_letter_only_rules():
    answers = [{"question": "Why you?", "answer": "I led 40 people at Zenith Bank."}]
    problems = answer_problems(answers, PROFILE, JOB, ["Zenith Bank"])
    assert any("number" in p for p in problems) and any("Zenith Bank" in p for p in problems)
    assert not any("name the" in p or "words" in p for p in problems)
    assert all(p.startswith("Answer") for p in problems)
