"""Tidy internship cards: a short structured summary of each ad (made once, when the job is added) and a logo URL."""
import re

from core.llm import LLMError, ask_json

FACTS = ("duration", "work_mode", "degree", "allowance")
SCHEMA = {"type": "object", "required": ["summary", "duties", "wants"], "properties": {
    "summary": {"type": "string"}, **{f: {"type": "string"} for f in FACTS},
    "duties": {"type": "array", "items": {"type": "string"}}, "wants": {"type": "array", "items": {"type": "string"}}}}
DOMAIN = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def summarise_job(job: dict, llm=None) -> dict | None:
    """{"summary", "facts", "duties", "wants"} from the ad alone, or None if the model fails (the card then shows the ad itself)."""
    prompt = (
        "Summarise this internship ad for a student scanning a list. Use ONLY what the ad says; never guess or add anything. "
        "summary: one plain sentence, at most 20 words, on what the intern will do. "
        "duration, work_mode (on-site, hybrid or remote), degree (fields of study wanted) and allowance: a few words each, "
        "or an empty string when the ad doesn't say. Write 'Not stated' nowhere except as the duration when the ad gives none. "
        "duties: 3 to 5 short bullets on what the intern will do. wants: 3 to 5 short bullets on what they look for. "
        "Bullets start with a verb or a noun, no full stops, at most 12 words.\n"
        "Return JSON {\"summary\", \"duration\", \"work_mode\", \"degree\", \"allowance\", \"duties\": [], \"wants\": []}.\n\n"
        f"AD:\n{job.get('role', '')} at {job.get('company', '')}\n{job.get('posting_text', '')}"
    )
    try:
        raw = ask_json(prompt, llm=llm, schema=SCHEMA)
    except LLMError:
        return None
    text = lambda v: v.strip() if isinstance(v, str) else ""
    lines = lambda v: [s.strip() for s in v if isinstance(s, str) and s.strip()][:5] if isinstance(v, list) else []
    return {"summary": text(raw.get("summary")), "facts": {f: text(raw.get(f)) for f in FACTS if text(raw.get(f))},
            "duties": lines(raw.get("duties")), "wants": lines(raw.get("wants"))}


def logo_url(domain: str) -> str | None:
    """The company's website icon from Google's public favicon service; None unless the domain is a plain host name."""
    host = re.sub(r"^https?://", "", (domain or "").strip().lower()).split("/")[0]
    return f"https://www.google.com/s2/favicons?domain={host}&sz=128" if DOMAIN.match(host) else None
