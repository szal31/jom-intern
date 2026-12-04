"""Tidy internship cards: a Gemini summary made once per job, and a logo from the company's domain."""
from core import db
from core.job_cards import logo_url, summarise_job
from core.jobs import load_jobs
from tests.test_add_jobs import FakeJobs, job
from tests.test_pack import scripted

AD = {"company": "Acme", "role": "Data Intern", "posting_text": "Build dashboards. Clean data. Degree in Statistics. 6 months. Hybrid."}


def test_summary_is_cleaned_and_capped():
    reply = {"summary": "  Build dashboards for the sales team.  ", "duration": "6 months", "work_mode": "Hybrid", "degree": "Statistics",
             "allowance": "", "duties": ["Build dashboards", "", "Clean data", 4, "a", "b", "c", "d"], "wants": ["Statistics degree"]}
    card = summarise_job(AD, llm=scripted(reply))
    assert card["summary"] == "Build dashboards for the sales team."
    assert card["duties"] == ["Build dashboards", "Clean data", "a", "b", "c"]  # text only, at most 5
    assert card["facts"] == {"duration": "6 months", "work_mode": "Hybrid", "degree": "Statistics"}  # blanks dropped


def test_summary_prompt_holds_the_model_to_the_ad():
    llm = scripted({"summary": "x", "duties": [], "wants": []})
    summarise_job(AD, llm=llm)
    assert AD["posting_text"] in llm.prompts[0] and "Not stated" in llm.prompts[0]


def test_a_failed_summary_leaves_the_card_empty():
    assert summarise_job(AD, llm=scripted(RuntimeError("429 quota"))) is None


def test_logo_url_only_for_a_plain_domain():
    assert logo_url("allianz.com.my") == "https://www.google.com/s2/favicons?domain=allianz.com.my&sz=128"
    assert logo_url("") is None
    assert logo_url('evil.com" onerror="x') is None
    assert logo_url("https://www.allianz.com.my/careers") == "https://www.google.com/s2/favicons?domain=www.allianz.com.my&sz=128"


def test_domain_column_is_optional_in_the_csv():
    header = "company,role,link,location,posting_text,date_found,company_type"
    assert load_jobs(f"{header}\nAcme,Intern,https://a,KL,text,2026-12-01,1 MNC\n".encode())[0]["domain"] == ""
    assert load_jobs(f"{header},domain\nAcme,Intern,https://a,KL,text,2026-12-01,1 MNC,acme.com\n".encode())[0]["domain"] == "acme.com"


def test_only_new_jobs_are_summarised():
    seen = []
    table = FakeJobs([job("Acme", "Data Intern", "https://a/1", 1)])
    db.add_jobs(table, [job("Acme", "Data Intern", "https://a/1", 0), job("Beta", "Intern", "https://b/1", 0)], 30,
                enrich=lambda row: seen.append(row["company"]) or {**row, "card": {"summary": "s"}})
    assert seen == ["Beta"] and table.rows[-1]["card"] == {"summary": "s"}
