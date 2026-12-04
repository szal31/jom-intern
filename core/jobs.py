"""Sanad's weekly internship list, and the picks shown to each student."""
import csv
import io
import re
from datetime import date, timedelta

JOB_COLUMNS = ["company", "role", "link", "location", "posting_text", "date_found", "company_type"]
OPTIONAL_COLUMNS = ["domain"]  # the company's website, for its logo
MAX_AGE_DAYS = 30


def load_jobs(csv_bytes: bytes) -> list[dict]:
    reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig")))
    missing = [c for c in JOB_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"The job list is missing columns: {', '.join(missing)}")
    return [{c: (row.get(c) or "").strip() for c in JOB_COLUMNS + OPTIONAL_COLUMNS} for row in reader if (row.get("company") or "").strip()]


REGIONS = [  # first match wins; postings write places many ways
    ("Remote", ("remote",)),
    ("Kuala Lumpur", ("kuala lumpur", "klcc", "kl sentral", "bangsar", "mid valley", "cheras", "kepong", "wilayah persekutuan")),
    ("Putrajaya", ("putrajaya",)),
    ("Selangor", ("selangor", "petaling", "shah alam", "subang", "klang", "cyberjaya", "puchong", "damansara", "sunway", "kajang", "bangi", "serdang")),
    ("Penang", ("penang", "pulau pinang", "bayan lepas", "bukit mertajam", "batu kawan", "seberang", "simpang ampat", "george town")),
    ("Johor", ("johor", "iskandar", "pasir gudang", "tanjung pelepas")),
]


def region(location: str) -> str:
    place = (location or "").lower()
    if re.search(r"\bkl\b", place):  # "KL" as a word, never inside "Klang"
        return "Kuala Lumpur"
    for name, words in REGIONS:
        if any(w in place for w in words):
            return name
    last = place.split(",")[-1].strip()
    return last.title() if last else "Other"


def by_region(jobs: list[dict], preferred: str) -> list[tuple[str, list[dict]]]:
    """Jobs grouped by state: the student's preferred places first, then the biggest groups. Order inside a group is kept."""
    groups: dict[str, list[dict]] = {}
    for job in jobs:
        groups.setdefault(region(job["location"]), []).append(job)
    wanted = [region(p) for p in preferred.split(",") if p.strip()]
    return sorted(groups.items(), key=lambda item: (item[0] not in wanted, wanted.index(item[0]) if item[0] in wanted else 0, -len(item[1])))


KINDS = [  # the role title decides first; the posting only when the title says nothing (e.g. just "Intern")
    ("Finance and actuarial", ("actuar", "pricing", "finance", "fp&a", "audit", "assurance", "account")),
    ("Supply chain", ("supply chain", "logistic", "procure", "purchas", "sourcing", "warehouse", "planner", "scm")),
    ("Data and analytics", ("data", "analytic", "analyst", "business intelligence", "(bi)", "insight")),
    ("Business and operations", ("operation", "strategy", "consult", "project", "process", "business", "transformation")),
]


def job_kind(job: dict) -> str:
    for text in (job.get("role", ""), (job.get("posting_text") or "")[:600]):
        lowered = text.lower()
        for name, words in KINDS:
            if any(w in lowered for w in words):
                return name
    return "Other"


def recommend(jobs: list[dict], profile: dict, today: date) -> list[dict]:
    """Every job found in the last 30 days, biggest companies first. No location filter: students can apply anywhere."""
    cutoff = today - timedelta(days=MAX_AGE_DAYS)
    picks = []
    for job in jobs:
        try:
            if date.fromisoformat(job["date_found"]) < cutoff:
                continue
        except ValueError:
            continue
        picks.append(job)
    return sorted(picks, key=lambda j: j["company_type"] or "9")
