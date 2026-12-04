"""A student's tracker: rows to edit on screen, what changed, and an Excel file."""
import io
from datetime import date

import openpyxl

FOLLOW_UP_DAYS = 14
DEADLINE_WARN_DAYS = 7
SENT = ("Applied", "Interview", "Rejected", "Offer")  # statuses that mean the application went in
COLUMNS = [("Company", "company"), ("Role", "role"), ("Status", "status"), ("Date applied", "applied"), ("Deadline", "deadline"),
           ("Next", "next"), ("Notes", "notes"), ("Link", "link"), ("Date made", "made")]


def _day(value):
    return date.fromisoformat(str(value)[:10]) if value else None


def next_step(status: str, applied, deadline, today: date) -> str:
    if status == "Applied" and applied and (today - applied).days >= FOLLOW_UP_DAYS:
        return "Follow up"
    if status not in SENT and deadline:
        days = (deadline - today).days
        if days < 0:
            return "Deadline passed"
        if days <= DEADLINE_WARN_DAYS:
            return f"Apply within {days} days" if days != 1 else "Apply by tomorrow"
    return ""


def tracker_rows(packs: list[dict], today: date) -> list[dict]:
    rows = []
    for p in packs:
        applied, deadline = _day(p.get("applied_on")), _day(p.get("deadline"))
        rows.append({"company": p["company"], "role": p["role"], "status": p["status"], "applied": applied, "deadline": deadline,
                     "next": next_step(p["status"], applied, deadline, today), "notes": p.get("notes") or "", "link": p.get("link") or "",
                     "made": _day(p.get("created_at"))})
    return rows


def to_do(rows: list[dict], today: date) -> list[str]:
    """The tracker's Next column as sentences for the Home page, follow-ups first."""
    lines = []
    for row in sorted(rows, key=lambda r: r["next"] != "Follow up"):
        if row["next"] == "Follow up":
            lines.append(f"{row['company']}: follow up (applied {(today - row['applied']).days} days ago)")
        elif row["next"]:
            lines.append(f"{row['company']}: {row['next'][0].lower()}{row['next'][1:]}")
    return lines


def tracker_changes(packs: list[dict], rows: list[dict], today: date) -> dict[str, dict]:
    """{pack id: fields to save} for edited rows (rows are in the same order as packs). Marking a pack Applied fills in today's date."""
    changes = {}
    for p, row in zip(packs, rows):
        # the editor may hand back a date, a timestamp or ISO text, especially in a column that started empty
        applied = _day(row.get("applied")) or (today if row["status"] in SENT and row["status"] != p["status"] and not _day(p.get("applied_on")) else None)
        deadline = _day(row.get("deadline"))
        new = {"status": row["status"], "applied_on": applied.isoformat() if applied else None,
               "deadline": deadline.isoformat() if deadline else None, "notes": row.get("notes") or ""}
        old = {"status": p["status"], "applied_on": str(p["applied_on"])[:10] if p.get("applied_on") else None,
               "deadline": str(p["deadline"])[:10] if p.get("deadline") else None, "notes": p.get("notes") or ""}
        diff = {k: v for k, v in new.items() if v != old[k]}
        if diff:
            changes[p["id"]] = diff
    return changes


def tracker_xlsx(packs: list[dict], today: date | None = None) -> bytes:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Applications"
    sheet.append([title for title, _ in COLUMNS])
    for row in tracker_rows(packs, today or date.today()):
        sheet.append([row[key] if row[key] is not None else "" for _, key in COLUMNS])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()
