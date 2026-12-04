"""Supabase: accounts, each student's own rows (row-level security) and files."""
import os
from datetime import date, datetime, timedelta, timezone

import httpx
from postgrest.exceptions import APIError
from storage3.exceptions import StorageApiError
from supabase import create_client

PACK_LIMIT_PER_DAY = 10
# Network failures (a paused project's address stops resolving) and database or storage errors: the app shows one plain message for these.
DB_ERRORS = (httpx.HTTPError, APIError, StorageApiError)


def friendly_error(error: Exception) -> str:
    text = str(error)
    if "pilot_full" in text or "Database error saving new user" in text:
        return "The pilot is full."
    if "Invalid login credentials" in text:
        return "Wrong email or password."
    if "already registered" in text:
        return "That email already has an account. Log in instead."
    if "For security purposes" in text:  # same email again within 60 seconds: the first request already made the account and sent the email
        return "We've already sent your confirmation email. Check your inbox and spam folder, click the link, then log in here."
    if "rate limit exceeded" in text.lower():
        return "Too many emails sent in the last hour. Please try again in an hour."
    if "Email not confirmed" in text:
        return "Your email isn't confirmed yet. Click the link in the email we sent you, or send it again below."
    if "expired or is invalid" in text:
        return "That code is wrong or has expired. Send yourself a new one."
    if "should be different" in text:
        return "Choose a password that's different from your old one."
    if "Password should be" in text:
        return "Your password needs at least 8 characters."
    return "Something went wrong. Please try again in a minute."


def client():
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_ANON_KEY"])


def service_client():
    """Admin-only client that bypasses row-level security. Never used for student pages."""
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])


def seats_left(db) -> int:
    return int(db.rpc("pilot_seats_left").execute().data)


def sign_up(db, email: str, password: str):
    return db.auth.sign_up({"email": email, "password": password})


def sign_in(db, email: str, password: str):
    return db.auth.sign_in_with_password({"email": email, "password": password}).user


def send_reset_code(db, email: str):
    """Email a one-time code; the Reset password email template must show {{ .Token }} (see README)."""
    db.auth.reset_password_for_email(email)


def reset_password(db, email: str, code: str, password: str):
    """Check the emailed code, which signs the student in, then set the new password; returns the user."""
    user = db.auth.verify_otp({"email": email, "token": code, "type": "recovery"}).user
    db.auth.update_user({"password": password})
    return user


def resend_confirmation(db, email: str):
    db.auth.resend({"type": "signup", "email": email})


def restore(db, refresh_token: str):
    """Swap a remembered refresh token for a fresh session; returns the user."""
    return db.auth.refresh_session(refresh_token).user


def session_token(db) -> str | None:
    """The current refresh token, which rotates whenever the session refreshes."""
    session = db.auth.get_session()
    return session.refresh_token if session else None


def sign_out(db):
    db.auth.sign_out()


def load_profile(db, user_id: str) -> dict | None:
    rows = db.table("profiles").select("data, consent_at").eq("user_id", user_id).execute().data
    return rows[0] if rows else None


def save_profile(db, user_id: str, data: dict, consent: bool = False):
    row = {"user_id": user_id, "data": data}
    if consent:
        row["consent_at"] = datetime.now(timezone.utc).isoformat()
    db.table("profiles").upsert(row).execute()


def packs_today(db, user_id: str) -> int:
    rows = db.table("usage").select("packs").eq("user_id", user_id).eq("day", date.today().isoformat()).execute().data
    return rows[0]["packs"] if rows else 0


def save_pack(db, user_id: str, meta: dict, files: dict[str, bytes]) -> dict:
    """Upload the pack's files, record it, and count it towards today's limit."""
    row = db.table("packs").insert({"user_id": user_id, "status": "Ready", **meta}).execute().data[0]
    paths = {}
    for name, data in files.items():
        path = f"{user_id}/{row['id']}/{name}"
        db.storage.from_("packs").upload(path, data, {"upsert": "true"})
        paths[name] = path
    db.table("packs").update({"files": paths}).eq("id", row["id"]).execute()
    db.table("usage").upsert({"user_id": user_id, "day": date.today().isoformat(), "packs": packs_today(db, user_id) + 1}).execute()
    return {**row, "files": paths}


def list_packs(db, user_id: str) -> list[dict]:
    return db.table("packs").select("*").eq("user_id", user_id).order("created_at", desc=True).execute().data


def download(db, path: str) -> bytes:
    return db.storage.from_("packs").download(path)


def update_pack(db, pack_id: str, **fields):
    db.table("packs").update(fields).eq("id", pack_id).execute()


def log_event(db, kind: str, detail: str):
    try:
        db.table("events").insert({"kind": kind, "detail": detail[:500]}).execute()
    except Exception:
        pass  # logging must never break a student's page


def all_files(db, user_id: str) -> list[str]:
    """Every file in the student's folder, including ones no pack row points to."""
    bucket = db.storage.from_("packs")
    return [f"{user_id}/{folder['name']}/{f['name']}" for folder in bucket.list(user_id) for f in bucket.list(f"{user_id}/{folder['name']}")]


def _erase(db, admin, user_id: str):
    """Files first, then rows, then the account: a failure part-way leaves nothing orphaned behind a live row."""
    files = all_files(admin, user_id)
    if files:
        admin.storage.from_("packs").remove(files)
    for table in ("packs", "usage", "profiles"):
        db.table(table).delete().eq("user_id", user_id).execute()
    admin.auth.admin.delete_user(user_id)


def delete_my_data(db, admin, user_id: str):
    """Remove the student's files, rows and account."""
    _erase(db, admin, user_id)


def admin_stats(admin) -> dict:
    usage = admin.table("usage").select("user_id, day, packs").execute().data
    events = admin.table("events").select("kind, detail, created_at").order("created_at", desc=True).limit(50).execute().data
    return {"usage": usage, "events": events}


def admin_funnel(admin, accounts: list[dict]) -> list[tuple[str, int]]:
    """How many students reached each step, from data the app already keeps (no tracking script).
    Counts only: profile contents are read here to see what's filled, never shown."""
    students = {a["id"] for a in accounts if a["email"].casefold() != os.environ.get("ADMIN_EMAIL", "").casefold()}
    profiles = {r["user_id"]: r["data"] or {} for r in admin.table("profiles").select("user_id, data").execute().data}
    packs = admin.table("packs").select("user_id, status").execute().data
    filled = {u for u in students if (profiles.get(u, {}).get("contact") or {}).get("name") and profiles.get(u, {}).get("education")
              and (profiles.get(u, {}).get("experience") or profiles.get(u, {}).get("projects"))}
    made = {p["user_id"] for p in packs if p["user_id"] in students}
    applied = {p["user_id"] for p in packs if p["user_id"] in students and p["status"] in ("Applied", "Interview", "Rejected", "Offer")}
    heard = {p["user_id"] for p in packs if p["user_id"] in students and p["status"] in ("Interview", "Offer")}
    return [("Signed up", len(students)), ("Profile filled", len(filled)), ("Made a pack", len(made)),
            ("Marked one Applied", len(applied)), ("Got an interview or offer", len(heard))]


def admin_accounts(admin) -> list[dict]:
    return [{"id": u.id, "email": u.email, "created_at": str(u.created_at)[:10]} for u in admin.auth.admin.list_users()]


def admin_delete_account(admin, user_id: str):
    _erase(admin, admin, user_id)


def load_job_list(db) -> list[dict]:
    return db.table("jobs").select("*").execute().data


def job_key(job: dict) -> str:
    return job.get("link") or f"{job.get('company', '').strip().casefold()}|{job.get('role', '').strip().casefold()}"


def add_jobs(admin, rows: list[dict], max_age_days: int, enrich=None) -> tuple[int, int]:
    """Add jobs not listed yet (same link, or same company and role when there's no link), then drop jobs older than
    the students' window. New rows go in before anything is deleted, so a failed upload never empties the list.
    `enrich(row) -> row` runs on new rows only (it adds the card summary). Returns (added, removed)."""
    existing = admin.table("jobs").select("id, company, role, link, date_found").execute().data
    seen, new = {job_key(j) for j in existing}, []
    for row in rows:
        if job_key(row) not in seen:
            seen.add(job_key(row))
            new.append(row)
    if enrich:
        new = [enrich(row) for row in new]
    if new:
        admin.table("jobs").insert(new).execute()
    cutoff = (date.today() - timedelta(days=max_age_days)).isoformat()
    old = [j["id"] for j in existing if (j.get("date_found") or "") < cutoff]  # no date: never shown, so it goes too
    if old:
        admin.table("jobs").delete().in_("id", old).execute()
    return len(new), len(old)
