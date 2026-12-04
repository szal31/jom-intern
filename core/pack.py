"""Write a tailored resume and cover letter from a student's own profile."""
import json
import re
from difflib import SequenceMatcher

from core.checker import _numbers, check_pack
from core.llm import LLMError, ask_json
from core.profile import clean_items, clean_lines, with_full_institutions

STYLE = (
    "Write in plain, formal English. No adverbs, no em dashes, active voice with the student as the subject, "
    "specific facts instead of praise."
)
LETTER_WORDS = 380  # about one page of the letter PDF

_BULLET = {"type": "object", "properties": {"text": {"type": "string"}, "sources": {"type": "array", "items": {"type": "string"}}},
           "required": ["text", "sources"]}
_ENTRY = {"type": "object", "properties": {"title": {"type": "string"}, "dates": {"type": "string"}, "bullets": {"type": "array", "items": _BULLET}},
          "required": ["title", "dates", "bullets"]}
SECTIONS = {"experience": "E", "projects": "P", "leadership": "L"}
PACK_SCHEMA = {"type": "object", "required": ["resume", "letter"], "properties": {
    "resume": {"type": "object", "required": ["summary", "skills", "experience", "projects", "leadership"], "properties": {
        "summary": {"type": "string"}, "skills": {"type": "array", "items": {"type": "string"}},
        **{s: {"type": "array", "items": _ENTRY} for s in ("experience", "projects", "leadership")}}},
    "letter": {"type": "array", "items": {"type": "string"}}}}
VERIFY_SCHEMA = {"type": "object", "properties": {"untraceable": {"type": "array", "items": {"type": "string"}}}, "required": ["untraceable"]}
PARAGRAPH_SCHEMA = {"type": "object", "properties": {"paragraph": {"type": "string"}}, "required": ["paragraph"]}


def for_model(profile: dict) -> dict:
    """What the model may see: no name, phone, email or links (it never needs them), and no app settings."""
    return {k: v for k, v in profile.items() if k not in ("contact", "setup_done", "no_certificates")}


def numbered_profile(profile: dict) -> dict:
    """for_model, with each entry and bullet numbered (P2, P2.1) so the model can say where a resume bullet came from."""
    shown = for_model(profile)
    for section, prefix in SECTIONS.items():
        shown[section] = [{"id": f"{prefix}{i}", **{k: v for k, v in item.items() if k != "bullets"},
                           "bullets": [{"id": f"{prefix}{i}.{j}", "text": b} for j, b in enumerate(item.get("bullets") or [], 1)]}
                          for i, item in enumerate(profile.get(section) or [], 1)]
    return shown


def _numbers_in(text: str) -> set[str]:
    plain, percent = _numbers(text)
    return plain | percent


def _check_sources(resume: dict, profile: dict, removed: list) -> None:
    """Keep a resume bullet only if its sources are real bullets of the same profile entry and every number in it
    appears in those sources. A bullet without sources is checked against its whole entry. Bullets become plain text."""
    for section, prefix in SECTIONS.items():
        originals = profile.get(section) or []
        for item in resume.get(section) or []:
            if not isinstance(item, dict):
                continue
            title = _norm(str(item.get("title", "")))
            match = max(range(len(originals)), default=None,
                        key=lambda i: SequenceMatcher(None, title, _norm(originals[i].get("title", ""))).ratio())
            entry = originals[match] if match is not None and SequenceMatcher(None, title, _norm(originals[match].get("title", ""))).ratio() >= 0.85 else None
            kept = []
            for bullet in item.get("bullets") or []:
                text = (bullet.get("text") if isinstance(bullet, dict) else bullet) or ""
                if not isinstance(text, str) or not text.strip():
                    continue
                if entry is None:
                    kept.append(text)  # _pin_to_profile drops the whole entry and reports it
                    continue
                entry_bullets = entry.get("bullets") or []
                sources = [s for s in (bullet.get("sources") or []) if isinstance(s, str)] if isinstance(bullet, dict) else []
                wanted = [f"{prefix}{match + 1}.{j}" for j in range(1, len(entry_bullets) + 1)]
                if sources and not all(s in wanted for s in sources):
                    removed.append(text)  # a made-up number, or a bullet from another entry
                    continue
                source_text = " ".join(entry_bullets[wanted.index(s)] for s in sources) if sources else " ".join(entry_bullets)
                allowed = _numbers_in(" ".join([source_text, str(entry.get("title", "")), str(entry.get("dates", "")), str(entry.get("tools", ""))]))
                if _numbers_in(text) <= allowed:
                    kept.append(text)
                else:
                    removed.append(text)
            item["bullets"] = kept


def _style(profile: dict) -> str:
    return STYLE + (" Never mention certificates." if profile.get("no_certificates") else "")


def write_pack(profile: dict, job: dict, llm=None, problems=None, removed: list | None = None) -> dict:
    fix = f"\nA previous draft had these problems; avoid them:\n- " + "\n- ".join(problems) if problems else ""
    window = profile.get("window") or {}
    availability = ("their availability window" if window.get("start") and window.get("end")
                    else "no dates or duration, because the student hasn't given their internship dates")
    prompt = (
        "You tailor an internship application. Use ONLY facts from the PROFILE. Never invent employers, skills, "
        "numbers, dates or achievements. You may select, reorder and lightly reword the profile's own lines.\n"
        f"{_style(profile)}\n"
        "Return JSON: {\"resume\": {\"summary\": str, \"skills\": [\"Label: items\"], \"experience\": [{\"title\", \"dates\", \"bullets\"}], "
        "\"projects\": [3 or 4 most relevant, {\"title\", \"dates\", \"bullets\"}], \"leadership\": [{\"title\", \"dates\", \"bullets\"}]}, "
        f"\"letter\": [5 paragraphs: the exact role and company plus who the student is and {availability}; "
        "skills tied to what this team does; soft skills from the student's stories; why this company; thanks and interview request]}.\n"
        f"Titles must be copied exactly from the profile. The letter must name the company and the exact role, and stay under {LETTER_WORDS} words. "
        "The resume summary must not mention citizenship or availability dates: the app adds availability itself.\n"
        "Each resume bullet is {\"text\": str, \"sources\": [ids of the PROFILE bullets it comes from, e.g. \"P2.1\"]}. "
        "A bullet may only use bullets from its own entry, and must keep their numbers exactly."
        f"{fix}\n\nPROFILE:\n{json.dumps(numbered_profile(profile), ensure_ascii=False)}\n\nJOB:\n{json.dumps(job, ensure_ascii=False)}"
    )
    raw = ask_json(prompt, llm=llm, schema=PACK_SCHEMA)
    if isinstance(raw.get("resume"), dict):
        _check_sources(raw["resume"], profile, [] if removed is None else removed)
    return clean_pack(raw)


def clean_pack(raw: dict) -> dict:
    """Coerce the model's reply into the pack shape, dropping anything malformed."""
    resume = raw.get("resume") if isinstance(raw.get("resume"), dict) else {}
    summary = resume.get("summary")
    return {
        "resume": {
            "summary": summary if isinstance(summary, str) else "",
            "skills": clean_lines(resume.get("skills")),
            **{section: [i for i in clean_items(resume.get(section)) if i.get("title")] for section in ("experience", "projects", "leadership")},
        },
        "letter": clean_lines(raw.get("letter")),
    }


def verify_pack(pack: dict, profile: dict, job: dict, llm=None) -> list[str]:
    """The model checks what code can't: the summary and letter, which have no single source line. Bullets are checked in _check_sources."""
    to_check = {"summary": pack["resume"].get("summary", ""), "letter": pack["letter"]}
    prompt = (
        "Check the resume summary and every letter sentence. Facts about the student must be supported by the PROFILE; "
        "facts about the company, team or role may come from the JOB. "
        "Return JSON {\"untraceable\": [exact sentences that state a fact supported by neither]}. "
        "Opinions, intentions and polite phrases are fine.\n\n"
        f"PROFILE:\n{json.dumps(for_model(profile), ensure_ascii=False)}\n\nJOB:\n{json.dumps(job, ensure_ascii=False)}\n\n"
        f"TEXT:\n{json.dumps(to_check, ensure_ascii=False)}"
    )
    return [s for s in ask_json(prompt, llm=llm, schema=VERIFY_SCHEMA).get("untraceable", []) if isinstance(s, str) and s.strip()]


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text).casefold().split())


def _drop(pack: dict, flagged: list[str], removed: list | None = None) -> tuple[dict, list[str]]:
    """Remove flagged lines, matching loosely, adding each to `removed`; return the flags that matched nothing."""
    targets = {_norm(f): f for f in flagged if _norm(f)}
    found = set()
    removed = [] if removed is None else removed

    def hit(text):
        match = next((t for t in targets if t == _norm(text) or (len(t) > 15 and t in _norm(text))), None)
        if match:
            found.add(match)
            removed.append(text)
        return match

    resume = pack["resume"]
    for section in ("experience", "projects", "leadership"):
        for item in resume.get(section, []):
            item["bullets"] = [b for b in item.get("bullets", []) if not hit(b)]
    if resume.get("summary") and hit(resume["summary"]):
        resume["summary"] = ""
    letter = []
    for paragraph in pack["letter"]:
        kept = " ".join(s for s in re.split(r"(?<=[.!?])\s+", paragraph) if not hit(s))
        if kept.strip():
            letter.append(kept)
    pack["letter"] = letter
    return pack, [targets[t] for t in targets if t not in found]


def _pin_to_profile(pack: dict, profile: dict, removed: list | None = None) -> dict:
    """Titles and dates come from the profile, never the model: each entry is matched to its profile entry, and entries that match none are dropped (and added to `removed`)."""
    for section in ("experience", "projects", "leadership"):
        originals = profile.get(section) or []
        kept = []
        for item in pack["resume"].get(section, []):
            score, match = max(((SequenceMatcher(None, _norm(item.get("title", "")), _norm(o.get("title", ""))).ratio(), o) for o in originals),
                               default=(0, None), key=lambda pair: pair[0])
            if match and score >= 0.85:
                kept.append({**item, "title": match.get("title", ""), "dates": match.get("dates", "")})
            elif removed is not None and item.get("title"):
                removed.append(f"{item['title']} (not a title in your profile)")
        pack["resume"][section] = kept
    return pack


def build_pack(profile: dict, job: dict, other_companies: list[str], llm=None, step=lambda message: None, cut: list | None = None) -> tuple[dict, list[str]]:
    """Write, verify and check, retrying once with the problems; `step` hears each stage for a progress display.
    Lines removed from the final draft because they couldn't be traced to the profile are added to `cut`."""
    profile = with_full_institutions(profile)  # so the letter names "Universiti Teknologi MARA (UiTM)", not just "UiTM"
    problems = None
    for attempt in range(2):
        removed = []
        step("Writing your resume and letter" if attempt == 0 else "Fixing what the check found")
        pack = _pin_to_profile(write_pack(profile, job, llm=llm, problems=problems, removed=removed), profile, removed)
        step("Checking every line against your profile")
        pack, missed = _drop(pack, verify_pack(pack, profile, job, llm=llm), removed)
        if cut is not None:
            cut[:] = removed  # only the draft the student gets counts
        problems = check_pack(pack, profile, job, other_companies) + [f"A flagged line couldn't be removed: {m}" for m in missed]
        if not problems:
            return pack, []
    return pack, problems


def rewrite_paragraph(paragraph: str, profile: dict, job: dict, how: str, llm=None) -> str:
    """Rewrite one letter paragraph as the student asks, still only from their profile."""
    profile = with_full_institutions(profile)
    prompt = (
        "Rewrite this one cover letter paragraph. Use ONLY facts from the PROFILE. Never add employers, skills, numbers, "
        f"dates or achievements.\n{_style(profile)}\nInstruction: {how.strip() or 'make it clearer and more specific to this job'}\n"
        "Return JSON {\"paragraph\": str}.\n\n"
        f"PARAGRAPH:\n{paragraph}\n\nPROFILE:\n{json.dumps(for_model(profile), ensure_ascii=False)}\n\nJOB:\n{json.dumps(job, ensure_ascii=False)}"
    )
    text = ask_json(prompt, llm=llm, schema=PARAGRAPH_SCHEMA).get("paragraph")
    if not isinstance(text, str) or not text.strip():
        raise LLMError("The AI didn't return a paragraph. Please try again.")
    return text.strip()


def trim_to_one_page(pack: dict, page_count, cut: list | None = None) -> dict:
    """Trim leadership first, then the last projects, until page_count(pack) is 1. What goes is added to `cut`."""
    resume = pack["resume"]
    cut = [] if cut is None else cut
    while page_count(pack) > 1:
        bulleted = [item for item in resume.get("leadership", []) if item.get("bullets")]
        if bulleted:
            cut.append(bulleted[-1]["bullets"].pop())
        elif resume.get("leadership"):
            cut.append(resume["leadership"].pop().get("title", ""))
        elif len(resume.get("projects", [])) > 1:
            cut.append(resume["projects"].pop().get("title", ""))
        else:
            break
    return pack
