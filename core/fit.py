"""Which of a posting's requirements a student's profile covers.

The model sees each profile item under a number (S1, P2...) and may only answer with those numbers; the app turns
them back into the items' real names, so it can't invent evidence. A number that doesn't exist counts as missing.
"""
import json

from core.llm import ask_json

SCHEMA = {"type": "object", "required": ["requirements"], "properties": {"requirements": {"type": "array", "items": {
    "type": "object", "required": ["requirement", "must", "evidence"], "properties": {
        "requirement": {"type": "string"}, "must": {"type": "boolean"}, "evidence": {"type": "array", "items": {"type": "string"}}}}}}}

SECTIONS = [("E", "experience", "Experience"), ("P", "projects", "Project"), ("L", "leadership", "Activity"), ("T", "stories", "Story")]


def profile_items(profile: dict) -> dict[str, tuple[str, object]]:
    """{number: (name shown to the student, content shown to the model)}."""
    items = {f"S{i}": (f"Skills: {s}", s) for i, s in enumerate(profile.get("skills") or [], 1)}
    window = profile.get("window") or {}
    if window.get("start") and window.get("end"):
        weeks = f", {window['weeks']} weeks" if window.get("weeks") else ""
        items["W1"] = (f"Internship dates: {window['start']} to {window['end']}{weeks}", f"available {window['start']} to {window['end']}{weeks}")
    if profile.get("languages"):
        items["G1"] = ("Languages: " + ", ".join(profile["languages"]), profile["languages"])
    for i, e in enumerate(profile.get("education") or [], 1):
        items[f"D{i}"] = ("Education: " + ", ".join(x for x in (e.get("qualification"), e.get("institution")) if x), e)
    for prefix, section, label in SECTIONS:
        for i, item in enumerate(profile.get(section) or [], 1):
            items[f"{prefix}{i}"] = (f"{label}: {item.get('title') or item.get('situation', '')[:60]}", item)
    return items


def check_fit(profile: dict, job: dict, llm=None) -> list[dict]:
    items = profile_items(profile)
    prompt = (
        "List what this job posting asks of an intern: skills, tools, knowledge, qualifications, languages and other requirements, "
        "each as a short phrase, in the posting's order. Mark must=true for required ones and must=false for 'preferred', 'a plus' "
        "or 'nice to have'. For each, give the numbers of the profile items that clearly show the student has it, or an empty list. "
        "Use only the numbers given. Don't stretch: a related skill is not the same skill.\n"
        "Return JSON {\"requirements\": [{\"requirement\": str, \"must\": bool, \"evidence\": [numbers]}]}.\n\n"
        f"PROFILE ITEMS:\n{json.dumps({key: content for key, (_, content) in items.items()}, ensure_ascii=False)}\n\n"
        f"POSTING:\n{job.get('role', '')} at {job.get('company', '')}\n{job.get('posting_text', '')}"
    )
    fit = []
    for row in ask_json(prompt, llm=llm, schema=SCHEMA).get("requirements") or []:
        if isinstance(row, dict) and isinstance(row.get("requirement"), str) and row["requirement"].strip():
            evidence = [e for e in row.get("evidence") or [] if isinstance(e, str)]
            fit.append({"requirement": row["requirement"].strip(), "must": row.get("must") is not False,
                        "covered_by": [items[e][0] for e in dict.fromkeys(evidence) if e in items]})
    return fit


def fit_summary(fit: list[dict]) -> str:
    covered = sum(bool(r["covered_by"]) for r in fit)
    missing = sum(r["must"] and not r["covered_by"] for r in fit)
    return f"Your profile covers {covered} of {len(fit)}." + (f" Must-haves missing: {missing}." if missing else "")
