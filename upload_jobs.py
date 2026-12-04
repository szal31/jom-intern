"""Add the weekly internship list straight to the app, instead of uploading the CSV on the admin page.

Usage (from C:\\Intern Application):
  student-app\\.venv\\Scripts\\python student-app\\upload_jobs.py jobs_export.csv
      adds new jobs, each with a Gemini summary for its card and its company's domain (for the logo)
  student-app\\.venv\\Scripts\\python student-app\\upload_jobs.py --fill-in domains.json
      fills in summaries for listed jobs that have none, and domains from {"Company name": "company.com"}
Reads the Supabase and Gemini keys from .streamlit/secrets.toml on this computer.
"""
import json
import os
import sys
import time
import tomllib
from pathlib import Path

from core import db
from core.job_cards import summarise_job
from core.jobs import MAX_AGE_DAYS, load_jobs

secrets = tomllib.loads((Path(__file__).parent / ".streamlit" / "secrets.toml").read_text(encoding="utf-8"))
for name in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "GEMINI_API_KEY", "GEMINI_MODEL"):
    if name in secrets:
        os.environ.setdefault(name, secrets[name])


def with_card(row: dict) -> dict:
    card = summarise_job(row)
    time.sleep(1)  # gentle on the free Gemini quota
    print(f"  {'summarised' if card else 'NO SUMMARY (shows the ad instead)'}: {row['company']} - {row['role']}")
    return {**row, "card": card}


admin = db.service_client()
if sys.argv[1] == "--fill-in":
    domains = {k.casefold(): v for k, v in json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")).items()}
    filled = 0
    for job in admin.table("jobs").select("*").execute().data:
        fields = {}
        if not job.get("card"):
            fields["card"] = with_card(job)["card"]
        if not job.get("domain") and domains.get(job["company"].casefold()):
            fields["domain"] = domains[job["company"].casefold()]
        if fields:
            admin.table("jobs").update(fields).eq("id", job["id"]).execute()
            filled += 1
    print(f"Filled in {filled} jobs.")
else:
    rows = load_jobs(Path(sys.argv[1]).read_bytes())
    added, removed = db.add_jobs(admin, rows, MAX_AGE_DAYS, enrich=with_card)
    print(f"{len(rows)} jobs in the file: {added} added, {len(rows) - added} already listed. Removed {removed} older than {MAX_AGE_DAYS} days.")
