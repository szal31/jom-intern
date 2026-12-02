"""Privacy, honesty and length rules added from the Dec 2026 improvement report."""
import copy
import io

from pypdf import PdfReader

from core import llm as llm_module
from core.checker import LETTER_MAX_WORDS, check_pack
from core.pack import PACK_SCHEMA, build_pack, rewrite_paragraph, trim_to_one_page
from core.render import letter_pdf
from tests.test_checker import GOOD, JOB, PROFILE
from tests.test_pack import scripted

PRIVATE = {**PROFILE, "contact": {"name": "Jane Tan", "phone": "012-345 6789", "email": "jane@example.com", "linkedin": "linkedin.com/in/jane"}}


def test_prompts_leave_out_contact_details():
    llm = scripted(copy.deepcopy(GOOD), {"untraceable": []}, {"paragraph": "New paragraph."})
    build_pack(PRIVATE, JOB, [], llm=llm)
    rewrite_paragraph("Old paragraph.", PRIVATE, JOB, "", llm=llm)
    for prompt in llm.prompts:
        for secret in ("Jane Tan", "012-345 6789", "jane@example.com", "linkedin.com/in/jane"):
            assert secret not in prompt


def test_certificates_rule_only_when_the_student_asks():
    llm = scripted(copy.deepcopy(GOOD), {"untraceable": []}, copy.deepcopy(GOOD), {"untraceable": []})
    build_pack(PROFILE, JOB, [], llm=llm)
    build_pack({**PROFILE, "no_certificates": True}, JOB, [], llm=llm)
    assert "certificates" not in llm.prompts[0] and "Never mention certificates" in llm.prompts[2]


def test_no_window_means_no_dates_in_the_letter_prompt():
    llm = scripted(*[copy.deepcopy(GOOD), {"untraceable": []}] * 2)  # GOOD's letter states dates, so the check asks for one retry
    build_pack({**PROFILE, "window": {}}, JOB, [], llm=llm)
    assert "no dates or duration" in llm.prompts[0]


def test_lines_the_check_removed_are_reported():
    pack = copy.deepcopy(GOOD)
    pack["letter"].append("I led a team of 5 analysts.")
    pack["resume"]["projects"].append({"title": "Invented Project", "dates": "2026", "bullets": ["Did things."]})
    cut = []
    build_pack(PROFILE, JOB, [], llm=scripted(pack, {"untraceable": ["I led a team of 5 analysts."]}), cut=cut)
    assert "I led a team of 5 analysts." in cut
    assert any("Invented Project" in line for line in cut)


def test_one_page_trim_reports_what_it_cut():
    pack = copy.deepcopy(GOOD)
    pack["resume"]["leadership"] = [{"title": "Club", "dates": "2025", "bullets": ["Ran events."]}]
    pages, cut = iter([2, 1]), []
    trim_to_one_page(pack, lambda p: next(pages), cut)
    assert cut == ["Ran events."]


def test_long_letter_is_flagged_and_the_limit_fits_one_page():
    long = copy.deepcopy(GOOD)
    long["letter"] = GOOD["letter"] + ["word " * LETTER_MAX_WORDS]
    assert any("words" in p for p in check_pack(long, PROFILE, JOB, []))
    fits = copy.deepcopy(GOOD)
    fits["letter"] = [("Specific team work on data and reports for clients. " * 9).strip()] * 5  # 5 paragraphs, 405 words
    assert len(PdfReader(io.BytesIO(letter_pdf(PROFILE, JOB, fits))).pages) == 1


def test_gemini_gets_the_schema(monkeypatch):
    seen = {}

    class Models:
        def generate_content(self, model, contents, config):
            seen.update(config)
            return type("Reply", (), {"text": "{}"})()

    monkeypatch.setattr(llm_module, "_client", lambda key: type("Client", (), {"models": Models()})())
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    llm_module.ask_json("p", schema=PACK_SCHEMA)
    assert seen["response_json_schema"] == PACK_SCHEMA and seen["response_mime_type"] == "application/json"
