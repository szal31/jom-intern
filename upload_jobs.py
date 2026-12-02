"""Add the weekly internship list straight to the app, instead of uploading the CSV on the admin page.

Usage (from C:\\Intern Application):  student-app\\.venv\\Scripts\\python student-app\\upload_jobs.py jobs_export.csv
Reads the Supabase keys from .streamlit/secrets.toml on this computer.
"""
import os
import sys
import tomllib
from pathlib import Path

from core import db
from core.jobs import MAX_AGE_DAYS, load_jobs

secrets = tomllib.loads((Path(__file__).parent / ".streamlit" / "secrets.toml").read_text(encoding="utf-8"))
for name in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY"):
    os.environ.setdefault(name, secrets[name])

rows = load_jobs(Path(sys.argv[1]).read_bytes())
added, removed = db.add_jobs(db.service_client(), rows, MAX_AGE_DAYS)
print(f"{len(rows)} jobs in the file: {added} added, {len(rows) - added} already listed. Removed {removed} older than {MAX_AGE_DAYS} days.")
