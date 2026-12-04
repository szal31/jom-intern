"""The tracker you can edit: dates, a follow-up flag, and saving only what changed."""
from datetime import date

from core.tracker import tracker_changes, tracker_rows

TODAY = date(2026, 12, 20)


def pack(**fields):
    return {"id": "p1", "company": "Acme", "role": "Intern", "status": "Ready", "notes": "", "link": "", "created_at": "2026-12-01T00:00:00",
            "applied_on": None, "deadline": None} | fields


def test_follow_up_after_14_days_and_deadline_warnings():
    rows = tracker_rows([pack(status="Applied", applied_on="2026-12-06"), pack(status="Applied", applied_on="2026-12-10"),
                         pack(deadline="2026-12-18"), pack(deadline="2026-12-24"), pack(status="Interview", applied_on="2026-11-01")], TODAY)
    assert [r["next"] for r in rows] == ["Follow up", "", "Deadline passed", "Apply within 4 days", ""]
    assert rows[0]["applied"] == date(2026, 12, 6) and rows[0]["made"] == date(2026, 12, 1)


def test_only_changed_rows_are_saved_and_applying_fills_in_the_date():
    packs = [pack(id="a"), pack(id="b", notes="keep")]
    rows = tracker_rows(packs, TODAY)
    rows[0] = rows[0] | {"status": "Applied"}
    assert tracker_changes(packs, rows, TODAY) == {"a": {"status": "Applied", "applied_on": "2026-12-20"}}
    rows[0]["applied"], rows[0]["deadline"], rows[0]["notes"] = date(2026, 12, 15), "2027-01-05T00:00:00", "Sent via site"  # text, as an edited empty column can return
    assert tracker_changes(packs, rows, TODAY) == {"a": {"status": "Applied", "applied_on": "2026-12-15", "deadline": "2027-01-05", "notes": "Sent via site"}}
