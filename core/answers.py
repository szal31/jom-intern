"""Draft answers to the questions most application forms ask, from the student's own profile."""
import json

from core.checker import check_pack
from core.llm import ask_json
from core.pack import _style, for_model
from core.profile import with_full_institutions

QUESTIONS = ["Why do you want to work at {company}?", "Why are you a good fit for this role?"]
SCHEMA = {"type": "object", "required": ["answers"], "properties": {"answers": {"type": "array", "items": {
    "type": "object", "required": ["question", "answer"], "properties": {"question": {"type": "string"}, "answer": {"type": "string"}}}}}}
LETTER_ONLY = ("Letter doesn't name", "The letter is")  # an answer needn't name the role or fit a page


def draft_answers(profile: dict, job: dict, extra_question: str = "", llm=None) -> list[dict]:
    questions = [q.format(company=job.get("company", "the company")) for q in QUESTIONS] + ([extra_question.strip()] if extra_question.strip() else [])
    profile = with_full_institutions(profile)
    prompt = (
        "Answer these internship application form questions as the student, in the first person, one answer per question, in order. "
        "Use ONLY facts from the PROFILE and what the JOB says about the company and team. Never invent employers, skills, numbers, "
        f"dates or achievements. 60 to 120 words each. Name specific projects or experience.\n{_style(profile)}\n"
        "Return JSON {\"answers\": [{\"question\": str, \"answer\": str}]}.\n\n"
        f"QUESTIONS:\n{json.dumps(questions, ensure_ascii=False)}\n\n"
        f"PROFILE:\n{json.dumps(for_model(profile), ensure_ascii=False)}\n\nJOB:\n{json.dumps(job, ensure_ascii=False)}"
    )
    replies = [a for a in ask_json(prompt, llm=llm, schema=SCHEMA).get("answers") or [] if isinstance(a, dict)]
    # Our own question text, matched by position: a missing reply leaves that answer empty instead of shifting the rest.
    return [{"question": q, "answer": str(replies[i].get("answer") or "").strip() if i < len(replies) else ""} for i, q in enumerate(questions)]


def answer_problems(answers: list[dict], profile: dict, job: dict, other_companies: list[str]) -> list[str]:
    """The letter's checks (numbers, other companies, dates, durations, IC numbers) applied to the answers."""
    pack = {"resume": {}, "letter": [a["answer"] for a in answers if a["answer"]]}
    return [p.replace("Letter", "Answer", 1) for p in check_pack(pack, profile, job, other_companies) if not p.startswith(LETTER_ONLY)]
