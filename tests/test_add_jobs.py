"""The weekly job list is added to, never wiped: repeats are skipped and jobs past the 30-day window go."""
from datetime import date, timedelta

from core import db


class FakeJobs:
    """Just enough of the Supabase table API for add_jobs."""

    def __init__(self, rows):
        self.rows, self.op = [dict(r, id=i) for i, r in enumerate(rows)], None

    def table(self, name):
        assert name == "jobs"
        return self

    def select(self, columns):
        self.op = ("select",)
        return self

    def insert(self, rows):
        self.op = ("insert", rows)
        return self

    def delete(self):
        self.op = ("delete",)
        return self

    def in_(self, column, ids):
        self.op = ("delete", set(ids))
        return self

    def execute(self):
        kind, *args = self.op
        if kind == "insert":
            start = len(self.rows) + 100
            self.rows += [dict(r, id=start + i) for i, r in enumerate(args[0])]
        elif kind == "delete":
            self.rows = [r for r in self.rows if r["id"] not in args[0]]
        return type("Result", (), {"data": [dict(r) for r in self.rows]})()


def job(company, role, link, days_ago):
    return {"company": company, "role": role, "link": link, "location": "KL", "posting_text": "",
            "date_found": (date.today() - timedelta(days=days_ago)).isoformat(), "company_type": ""}


def test_repeats_are_skipped_and_old_jobs_removed():
    table = FakeJobs([job("Acme", "Data Intern", "https://a/1", 3), job("Old Co", "Intern", "https://o/1", 45)])
    added, removed = db.add_jobs(table, [job("Acme", "Data Intern", "https://a/1", 0),   # already listed
                                         job("Beta", "Analyst Intern", "https://b/1", 0),
                                         job("Beta", "Analyst Intern", "https://b/1", 0),  # twice in one upload
                                         job("Gamma", "Ops Intern", "", 0)], max_age_days=30)
    assert (added, removed) == (2, 1)
    assert sorted(r["company"] for r in table.rows) == ["Acme", "Beta", "Gamma"]


def test_jobs_without_a_link_match_on_company_and_role():
    table = FakeJobs([job("Gamma", "Ops Intern", "", 1)])
    assert db.add_jobs(table, [job("gamma", "Ops Intern ", "", 0)], max_age_days=30) == (0, 0)
