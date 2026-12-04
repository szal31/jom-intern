"""Home page next steps and the job kinds used as Internships filters."""
from datetime import date

from core.jobs import job_kind
from core.tracker import tracker_rows, to_do

TODAY = date(2026, 12, 20)


def test_job_kind_reads_the_role_first_then_the_posting():
    kinds = [job_kind({"role": r, "posting_text": p}) for r, p in [
        ("Data Analyst Intern", ""), ("Business Intelligence (BI) Intern", ""), ("Logistics Intern", "reports and dashboards"),
        ("Internship, EB Pricing", ""), ("Intern - Assurance", ""), ("Intern, Strategy & Planning", ""),
        ("Intern", "Support TPM deployment and analyse supply chain data"), ("Intern", "Help the marketing team"),
    ]]
    assert kinds == ["Data and analytics", "Data and analytics", "Supply chain", "Finance and actuarial", "Finance and actuarial",
                     "Business and operations", "Supply chain", "Other"]


def test_to_do_lists_follow_ups_and_deadlines_with_the_company():
    packs = [{"id": "a", "company": "Acme", "role": "Intern", "status": "Applied", "applied_on": "2026-12-01", "created_at": "2026-11-30"},
             {"id": "b", "company": "Beta", "role": "Intern", "status": "Ready", "deadline": "2026-12-23", "created_at": "2026-12-10"},
             {"id": "c", "company": "Gamma", "role": "Intern", "status": "Ready", "created_at": "2026-12-10"}]
    assert to_do(tracker_rows(packs, TODAY), TODAY) == ["Acme: follow up (applied 19 days ago)", "Beta: apply within 3 days"]


def test_admin_funnel_counts_each_student_once_per_step(monkeypatch):
    from types import SimpleNamespace
    from core import db
    monkeypatch.setenv("ADMIN_EMAIL", "boss@example.com")
    data = {"profiles": [{"user_id": "a", "data": {"contact": {"name": "A"}, "education": [1], "projects": [1]}},
                         {"user_id": "b", "data": {"contact": {"name": "B"}}}, {"user_id": "boss", "data": {"contact": {"name": "Boss"}, "education": [1], "projects": [1]}}],
            "packs": [{"user_id": "a", "status": "Interview"}, {"user_id": "a", "status": "Ready"}, {"user_id": "b", "status": "Ready"}, {"user_id": "boss", "status": "Offer"}]}
    table = lambda name: SimpleNamespace(select=lambda cols: SimpleNamespace(execute=lambda: SimpleNamespace(data=data[name])))
    accounts = [{"id": "a", "email": "a@x.com"}, {"id": "b", "email": "b@x.com"}, {"id": "c", "email": "c@x.com"}, {"id": "boss", "email": "Boss@example.com"}]
    assert db.admin_funnel(SimpleNamespace(table=table), accounts) == [
        ("Signed up", 3), ("Profile filled", 1), ("Made a pack", 2), ("Marked one Applied", 1), ("Got an interview or offer", 1)]
