"""Jom Intern!: a tailored, checked resume and cover letter for each internship."""
import copy
import hmac
import html
import json
import os
import time
from pathlib import Path
from datetime import date, datetime

import streamlit as st

from core import db, remember
from core.answers import answer_problems, draft_answers
from core.checker import LETTER_MAX_WORDS, check_pack, lines_to_check
from core.fit import check_fit, fit_summary
from core.job_cards import logo_url
from core.jobs import MAX_AGE_DAYS, by_region, job_kind, load_jobs, recommend
from core.llm import LLMError
from core.pack import build_pack, rewrite_paragraph, trim_to_one_page
from core.profile import empty_profile, extract_profile, merge_profile
from core.render import letter_docx, letter_html, letter_pdf, resume_docx, resume_html, resume_pdf
from core.resume_text import read_resume
from core.tracker import FOLLOW_UP_DAYS, SENT, to_do, tracker_changes, tracker_rows, tracker_xlsx

SECRETS = ["GEMINI_API_KEY", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY", "ADMIN_EMAIL"]
STATUSES = ["Ready", "Applied", "Interview", "Rejected", "Offer"]
PRIVACY = """**Before you start**
- This is a pilot for up to 10 students, run by Sanad.
- Your profile, the resumes and letters you make, and your tracker are stored in a private database. Only you can see them in the app.
- As the database owner, Sanad can technically read the data, and will only look at yours if you ask for help.
- Your profile (not your name, phone, email or links) is sent to Google's Gemini AI to write your documents. On the free tier, Google may use what's sent to improve its products, and people at Google may read it.
- You must be 18 or older to use Jom Intern!, because Google's free Gemini terms require it.
- You can delete everything, including your account, at any time from **My account**."""

st.set_page_config(page_title="Jom Intern!", page_icon=":material/work:", layout="wide")
st.html(f"<style>{(Path(__file__).parent / 'assets' / 'jom.css').read_text(encoding='utf-8')}</style>")

try:
    secrets = dict(st.secrets)
except Exception:  # no secrets file yet: fall through to the "not set up" message
    secrets = {}
for name in SECRETS + ["GEMINI_MODEL", "USE_FAKE_LLM", "INVITE_CODE"]:
    if name not in os.environ and name in secrets:
        os.environ[name] = str(secrets[name])
missing = [n for n in SECRETS if not os.environ.get(n)]
if missing:
    st.error(f"The app isn't set up yet. Missing settings: {', '.join(missing)}")
    st.stop()

LLM = None
if os.environ.get("USE_FAKE_LLM") == "1":
    from core.fake_llm import fake_llm as LLM

state = st.session_state
if "db" not in state:
    state.db = db.client()
    state.user = None
if not state.user and not state.get("cookie_checked"):  # a reload starts a new session: log back in from the remembered token
    state.cookie_checked = True
    token = remember.read()
    if token:
        try:
            state.user = db.restore(state.db, token)
            state.remember_until = remember.read_until()  # keeps the original 7-day limit, not a fresh one
        except Exception:
            state.forget_cookie = True
SETUP = ["Upload your resume", "Check your details", "Add your stories", "Your internship window"]


def is_admin(email):
    return (email or "").casefold() == os.environ["ADMIN_EMAIL"].casefold()


def status_tag(status):
    """Blue applied, yellow interview, red offer: the primaries code the stage and nothing else."""
    kind = status.lower() if status in STATUSES else "ready"
    return f'<span class="jom-status jom-status--{kind}">{html.escape(status)}</span>'


def go_to(page):
    """Button callback: switch the page before the nav is drawn."""
    state.page = page


def save_profile(data, consent=False):
    db.save_profile(state.db, state.user.id, data, consent=consent)
    state.pop("record", None)  # reloaded once on the next run


def my_packs():
    """The student's packs, loaded once and reloaded after any change (state.pop("packs"))."""
    if "packs" not in state:
        state.packs = db.list_packs(state.db, state.user.id)
    return state.packs


def job_list():
    """The weekly list is the same for everyone and changes weekly: reload at most every 10 minutes."""
    if time.time() - state.get("jobs_at", 0) > 600:
        state.jobs, state.jobs_at = db.load_job_list(state.db), time.time()
    return state.jobs


FILE_LABELS = {"resume.pdf": "Resume.pdf", "resume.docx": "Resume.docx", "letter.pdf": "Cover letter.pdf", "letter.docx": "Cover letter.docx"}


def file_name(profile, company, name):
    """'Jane Tan - Acme - Resume.pdf': employers see the attachment's name."""
    student = (profile.get("contact") or {}).get("name", "").strip()
    return " - ".join(p for p in (student, company, FILE_LABELS[name]) if p)


def download_row(profile, company, files, key):
    """The four files as download buttons; downloading doesn't reload the page."""
    for column, name in zip(st.columns(4), FILE_LABELS):
        if name in files:
            label = FILE_LABELS[name].replace(".pdf", " PDF").replace(".docx", " Word")
            column.download_button(label, files[name], file_name=file_name(profile, company, name),
                                   key=f"{key}{name}", on_click="ignore", width="stretch")


def bullet_list(lines):
    return "\n".join(f"- {line}" for line in lines)


def parse_date(text):
    for pattern in ("%d %B %Y", "%d %b %Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime((text or "").strip(), pattern).date()
        except ValueError:
            pass
    return None


def log_out():
    """Clear the session; the next run (the login page) also clears the remembered cookie."""
    state.clear()
    state.cookie_checked, state.forget_cookie = True, True


def profile_steps(profile):
    contact, window = profile.get("contact") or {}, profile.get("window") or {}
    return [("Name and email", bool(contact.get("name") and contact.get("email"))),
            ("Education", bool(profile.get("education"))),
            ("Experience or projects", bool(profile.get("experience") or profile.get("projects"))),
            ("At least one story", bool(profile.get("stories"))),
            ("Internship dates", bool(window.get("start") and window.get("end")))]


def login_page():
    if state.pop("forget_cookie", False):
        remember.clear()
    pitch, forms = st.container(key="loginpage").columns([1.15, 1], gap="large")
    pitch.html('''<div class="jom-hero"><p class="jom-eyebrow">Internship pilot for Malaysian students</p><h1>Jom Intern!</h1>
      <p>Turn your resume into a tailored resume and cover letter for each internship, in about a minute.</p></div>
      <ol class="jom-how">
        <li><b>Upload your resume once.</b> It becomes your profile: the only source of facts.</li>
        <li><b>Pick an internship.</b> New ones from JobStreet and LinkedIn every week, or paste your own.</li>
        <li><b>Get your pack.</b> A one-page resume and letter, every line checked against your profile.</li>
      </ol>
      <div class="jom-preview" aria-hidden="true"><div class="jom-preview-sheet"><i></i><i></i><i class="short"></i><i></i><i class="short"></i></div>
        <span class="jom-preview-badge">Checked against your profile</span></div>
      <p class="jom-trust">Free during the pilot · Only your own facts · Delete your data anytime</p>''')
    log_in, sign_up, reset = forms.container(key="loginforms", border=True).tabs(["Log in", "Sign up", "Forgot password"])
    with log_in:
        with st.form("login"):
            email, password = st.text_input("Email"), st.text_input("Password", type="password")
            keep = st.checkbox("Keep me logged in on this device for 7 days", help="Leave this off on shared or lab computers.")
            if st.form_submit_button("Log in", type="primary"):
                try:
                    state.user = db.sign_in(state.db, email, password)
                    state.remember_until = time.time() + remember.WEEK if keep else None
                    st.rerun()
                except Exception as error:
                    st.error(db.friendly_error(error))
                    if "Email not confirmed" in str(error):
                        state.unconfirmed = email
        if state.get("unconfirmed") and st.button("Send the confirmation email again"):
            try:
                db.resend_confirmation(state.db, state.unconfirmed)
                st.success(f"Sent to {state.pop('unconfirmed')}. Check your inbox and spam folder.")
            except Exception as error:
                st.error(db.friendly_error(error))
    with reset:
        reset_password_form()
    with sign_up:
        seats = db.seats_left(state.db)
        if seats == 0:
            st.info("The pilot is full.")
            return
        st.caption(f"{seats} of 10 places left.")
        with st.form("signup"):
            email, password = st.text_input("Email"), st.text_input("Password (8+ characters)", type="password")
            invite = st.text_input("Invite code", help="Ask Sanad for the pilot's invite code.") if os.environ.get("INVITE_CODE") else ""
            if st.form_submit_button("Create account", type="primary"):
                if os.environ.get("INVITE_CODE") and not hmac.compare_digest(invite.strip(), os.environ["INVITE_CODE"]):
                    st.error("That invite code isn't right. Ask Sanad for the pilot's code.")
                    return
                try:
                    with st.spinner("Creating your account and sending the confirmation email. This takes about 10 seconds..."):
                        result = db.sign_up(state.db, email, password)
                    if result.session:
                        state.user = result.user
                        st.rerun()
                    st.success("Account created. Check your email to confirm it, then log in.")
                except Exception as error:
                    st.error(db.friendly_error(error))


def reset_password_form():
    """Two steps: email a code, then the code and a new password, which also logs the student in."""
    if not state.get("reset_email"):
        with st.form("reset_send"):
            email = st.text_input("Your account's email")
            if st.form_submit_button("Email me a code", type="primary") and email.strip():
                try:
                    db.send_reset_code(state.db, email.strip())
                    state.reset_email = email.strip()
                    st.rerun()
                except Exception as error:
                    st.error(db.friendly_error(error))
        return
    st.caption(f"We emailed a code to {state.reset_email}. It can take a minute; check your spam folder too.")
    with st.form("reset_set"):
        code = st.text_input("Code from the email")
        password, again = st.text_input("New password (8+ characters)", type="password"), st.text_input("New password again", type="password")
        if st.form_submit_button("Set new password", type="primary"):
            if len(password) < 8 or password != again:
                st.error("The two passwords must match and have at least 8 characters.")
            else:
                try:
                    state.user = db.reset_password(state.db, state.reset_email, code.strip(), password)
                    state.pop("reset_email")
                    st.rerun()
                except Exception as error:
                    st.error(db.friendly_error(error))
    st.button("Use a different email", type="tertiary", on_click=lambda: state.pop("reset_email", None))


def empty_state(icon, title, text, button, page, key):
    """An invitation, not a blank page: what goes here and the next button to press."""
    with st.container(border=True, key=f"empty{key}"):
        st.markdown(f"### :material/{icon}: {title}")
        st.write(text)
        st.button(button, on_click=go_to, args=(page,), type="primary", key=f"emptybtn{key}")


def home_page(profile):
    name = ((profile.get("contact") or {}).get("name") or "").split(" ")[0]
    packs, today = my_packs(), date.today()
    rows = tracker_rows(packs, today)
    jobs = recommend(job_list(), profile, today)
    new_jobs = [j for j in jobs if (today - date.fromisoformat(j["date_found"])).days <= 7]
    steps = [(f"Finish your profile: {step.lower()}", "My profile") for step, ok in profile_steps(profile) if not ok][:2]
    steps += [(line, "Tracker") for line in to_do(rows, today)]
    ready = sum(r["status"] == "Ready" for r in rows)
    if not packs:
        steps.append(("Make your first pack: pick an internship and get a tailored resume and letter", "Internships"))
    elif ready:
        steps.append((f"{ready} pack{'s' if ready > 1 else ''} ready to send: mark each one Applied once you've sent it", "Tracker"))
    st.title(f"Hi {name}" if name else "Welcome back")
    st.caption(f"{len(steps)} thing{'s' if len(steps) != 1 else ''} need{'s' if len(steps) == 1 else ''} you." if steps else "You're all caught up.")
    cells = [(len(packs), "packs made"), (sum(r["status"] in SENT for r in rows), "applied"),
             (sum(r["status"] == "Interview" for r in rows), "interviews"), (len(new_jobs), "new internships this week")]
    st.html('<div class="jom-cells">' + "".join(f'<div class="jom-cell"><b>{n}</b><span>{label}</span></div>' for n, label in cells) + "</div>")
    if steps:
        st.subheader("Next steps")
        with st.container(border=True, key="steps"):
            for i, (text, page) in enumerate(steps[:6]):
                left, right = st.columns([5, 1], vertical_alignment="center")
                left.write(text)
                right.button("Open", on_click=go_to, args=(page,), key=f"step{i}", width="stretch")
    if new_jobs:
        st.subheader("New this week")
        columns = st.columns(3)
        for column, job in zip(columns, new_jobs[:3]):
            with column.container(border=True):
                st.html(job_card_head(job))
        st.button("See all internships", on_click=go_to, args=("Internships",), type="primary", key="home_all")


def job_card_head(job, made=False):
    """Logo (or initial tile), role, company and place, and tags: the top of an internship card."""
    tags = [("MNC" if "MNC" in job.get("company_type", "") else "GLC" if "GLC" in job.get("company_type", "") else "", "blue"),
            ("new" if (date.today() - date.fromisoformat(job["date_found"])).days <= 7 else "", "green"), ("pack made" if made else "", "grey")]
    logo = logo_url(job.get("domain") or "")
    tile = (f'<span class="jom-logo"><img src="{html.escape(logo)}" alt="{html.escape(job["company"])} logo" loading="lazy"></span>' if logo
            else f'<span class="jom-initial">{html.escape(job["company"][:1].upper())}</span>')
    return (f'<div class="jom-card-head">{tile}<div>'
            f'<p class="jom-card-role">{html.escape(job["role"])}</p><p class="jom-card-meta">{html.escape(job["company"])} · {html.escape(job["location"])}</p>'
            + "".join(f'<span class="jom-tag jom-tag--{tone}">{text}</span>' for text, tone in tags if text) + "</div></div>")


FACT_LABELS = {"duration": "Duration", "work_mode": "Work", "degree": "Degree", "allowance": "Allowance"}


def job_card_body(job):
    """The card's one-line summary and quick facts, when the job has a summary."""
    card = job.get("card") or {}
    if not card.get("summary"):
        return ""
    facts = "".join(f'<span class="jom-fact"><b>{FACT_LABELS[k]}</b> {html.escape(v)}</span>' for k, v in (card.get("facts") or {}).items() if k in FACT_LABELS)
    return f'<p class="jom-card-summary">{html.escape(card["summary"])}</p>' + (f'<div class="jom-facts">{facts}</div>' if facts else "")


def tidy_ad(text):
    """An ad with no summary, as short paragraphs: one per line, headings ending in ':' in bold."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return "\n\n".join(f"**{line}**" if line.endswith(":") and len(line) < 60 else line for line in lines)


def job_details(job, key):
    """Inside a card: what you'll do and what they want, the full ad on request, and the link."""
    card = job.get("card") or {}
    if card.get("duties") or card.get("wants"):
        for title, items in (("What you'll do", card.get("duties")), ("What they want", card.get("wants"))):
            if items:
                st.markdown(f"**{title}**\n" + "\n".join(f"- {item}" for item in items))
        if st.toggle("Show the full ad", key=f"fullad{key}"):
            st.markdown(tidy_ad(job["posting_text"]))
    else:
        st.markdown(tidy_ad(job["posting_text"]))
    if job["link"]:
        st.link_button("Open the posting", job["link"], icon=":material/open_in_new:")


def consent_page(record):
    st.title("Welcome")
    st.markdown(PRIVACY)
    if st.checkbox("I understand and agree") and st.button("Continue"):
        save_profile((record or {}).get("data") or empty_profile(), consent=True)
        st.rerun()


def edit_items(label, section, fields, key, changes):
    """Edit a list of entries in the working profile; bullets are one per line. Add/remove go to `changes`."""
    st.subheader(label)
    v, bulleted = state.profile_version, key in ("exp", "proj", "lead")
    items = state.profile.get(section) or []
    for i, item in enumerate(items):
        with st.expander(item.get(fields[0]) or f"{label} {i + 1}", expanded=not item.get(fields[0])):
            for f in fields:
                item[f] = st.text_input(f.title(), item.get(f, ""), key=f"{key}{v}_{i}{f}")
            if bulleted:
                item["bullets"] = [b for b in st.text_area("Bullets (one per line)", "\n".join(item.get("bullets", [])), key=f"{key}{v}_{i}b").splitlines() if b.strip()]
            if st.button("Remove", key=f"{key}{v}_{i}rm"):
                changes.append(lambda i=i: items.pop(i))
    state.profile[section] = items
    if st.button(f"Add {label.lower()}", key=f"{key}{v}add"):
        changes.append(lambda: items.append({f: "" for f in fields} | ({"bullets": []} if bulleted else {})))


def apply_changes(changes):
    """Add/remove clicks run after every field is read, so nothing typed is lost; new keys stop stale widget values."""
    if changes:
        for change in changes:
            change()
        state.profile_version += 1
        st.rerun()


def upload_box(profile, then_step=None):
    with st.container(key="uploadbox"):
        upload = st.file_uploader("Upload your resume or your LinkedIn profile (PDF or Word) to fill this in", type=["pdf", "docx"])
        with st.expander(":material/badge: Got a LinkedIn profile? Use it instead of a resume"):
            st.markdown("LinkedIn can save your whole profile as a PDF: experience, education, skills and certifications.\n"
                        "1. On a computer, open your LinkedIn profile (the LinkedIn phone app can't do this).\n"
                        "2. Under your name, click **Resources** (on some layouts **More**), then **Save to PDF**.\n"
                        "3. Upload the downloaded PDF above and press **Read my resume**.")
            st.caption("Your LinkedIn PDF is read the same way as a resume: nothing is fetched from LinkedIn, and only what's in the file is used.")
        st.caption("Reading a resume replaces the sections it contains. Your stories, internship window and any field the resume leaves out are kept.")
        read = upload and st.button("Read my resume", type="primary" if then_step is not None else "secondary")
    if read:
        try:
            text = read_resume(upload.getvalue(), upload.name)
            if not text:
                st.warning("Couldn't read any text from that file. It may be a scanned image. Please fill in the sections yourself.")
            else:
                with st.spinner("Reading your resume..."):
                    state.profile = merge_profile(profile, extract_profile(text, llm=LLM))
                save_profile(state.profile)
                state.profile_version += 1
                if then_step is not None:
                    state.setup_step = then_step
                st.rerun()
        except (ValueError, LLMError) as error:
            st.error(str(error))
        except db.DB_ERRORS:
            raise
        except Exception:  # a damaged or password-protected file: the PDF and Word readers raise many kinds of error
            st.error("Couldn't open that file. It may be damaged or password-protected. Try saving it again as a PDF, or fill in the sections yourself.")


def contact_fields(profile, v):
    contact = profile.get("contact") or {}
    left, right = st.columns(2)
    labels = {"linkedin": "LinkedIn", "github": "GitHub"}
    profile["contact"] = {f: (left if i % 2 == 0 else right).text_input(labels.get(f, f.title()), contact.get(f, ""), key=f"c{v}{f}")
                          for i, f in enumerate(("name", "email", "phone", "location", "linkedin", "github"))}
    profile["summary"] = st.text_area("A line about you (optional)", profile.get("summary", ""), key=f"sum{v}")


def background_fields(changes):
    edit_items("Education", "education", ["institution", "qualification", "dates", "grade"], "edu", changes)
    edit_items("Experience", "experience", ["title", "dates"], "exp", changes)
    edit_items("Projects", "projects", ["title", "dates", "tools"], "proj", changes)
    edit_items("Leadership & activities", "leadership", ["title", "dates"], "lead", changes)


def skills_fields(profile, v):
    profile["skills"] = [s for s in st.text_area("Skills, one group per line (e.g. Analytics: Power BI, Excel)", "\n".join(profile.get("skills", [])), key=f"sk{v}", height=180).splitlines() if s.strip()]
    profile["languages"] = [s for s in st.text_area("Languages, one per line", "\n".join(profile.get("languages", [])), key=f"lang{v}").splitlines() if s.strip()]
    profile["no_certificates"] = st.checkbox("Leave certificates out of my resumes and letters", profile.get("no_certificates", False), key=f"nocert{v}",
                                             help="Some students prefer to show projects and results instead of course certificates.")


def stories_fields(changes):
    st.caption("3 to 5 real experiences for cover letters: a challenge, what you did, what happened.")
    edit_items("Story", "stories", ["situation", "action", "result"], "story", changes)


def window_fields(profile, v):
    window = profile.get("window") or {}
    left, right = st.columns(2)
    # Pickers, not free text: the date checks only understand "15 March 2027", and a typed "15/03/2027" silently turned them off.
    start = left.date_input("Start date", parse_date(window.get("start")), format="DD/MM/YYYY", key=f"ws{v}")
    end = right.date_input("End date", parse_date(window.get("end")), format="DD/MM/YYYY", key=f"we{v}")
    for typed in (window.get("start"), window.get("end")):
        if typed and not parse_date(typed):
            st.caption(f"Your saved date \"{typed}\" couldn't be read. Please pick it again.")
    as_text = lambda day: f"{day.day} {day:%B %Y}" if day else ""
    profile["window"] = {
        "start": as_text(start),
        "end": as_text(end),
        "weeks": left.text_input("Length in weeks (e.g. 14 to 16)", window.get("weeks", ""), key=f"ww{v}"),
        "locations": right.text_input("Preferred locations, shown first (optional, e.g. Kuala Lumpur, Selangor)", window.get("locations", ""), key=f"wl{v}"),
    }


def needs_setup(profile):
    return not profile.get("setup_done") and not state.get("setup_skipped") and not all(ok for _, ok in profile_steps(profile))


def finish_setup(profile):
    profile["setup_done"] = True
    save_profile(profile)
    state.setup_skipped, state.setup_step = True, 0
    st.rerun()


def setup_page():
    """First visit: the profile one step at a time instead of one long form."""
    profile, v, changes = state.profile, state.profile_version, []
    step = state.get("setup_step", 0)
    st.title("Set up your profile")
    st.progress((step + 1) / len(SETUP), text=f"Step {step + 1} of {len(SETUP)}: {SETUP[step]}")
    if step == 0:
        st.write("Start with the resume you already have. We read it into sections you can check on the next step.")
        upload_box(profile, then_step=1)
    elif step == 1:
        st.write("Check what we read, and fill in anything missing. Your resume and letters use only what's here.")
        contact_fields(profile, v)
        background_fields(changes)
        skills_fields(profile, v)
    elif step == 2:
        stories_fields(changes)
    else:
        st.write("Your real internship dates. Letters always state these, whatever a posting asks for.")
        window_fields(profile, v)
    apply_changes(changes)
    row = st.container(horizontal=True, key="setupnav")
    back = forward = skip = row
    if step > 0 and back.button("Back", key="setup_back"):
        save_profile(profile)
        state.setup_step = step - 1
        st.rerun()
    if forward.button("Finish" if step == len(SETUP) - 1 else "Next", type="primary", key="setup_next"):
        if step == len(SETUP) - 1:
            finish_setup(profile)
        save_profile(profile)
        state.setup_step = step + 1
        st.rerun()
    if skip.button("Skip setup", type="tertiary", key="setup_skip"):
        finish_setup(profile)


def profile_page():
    profile, v, changes = state.profile, state.profile_version, []
    st.title("My profile")
    st.caption("Everything in your resume and letters comes from here. Nothing else is added.")
    steps = profile_steps(profile)
    done = sum(ok for _, ok in steps)
    st.progress(done / len(steps), text=f"Profile {done} of {len(steps)} done")
    if done < len(steps):
        st.caption("Still to fill in: " + ", ".join(name for name, ok in steps if not ok))
    upload_box(profile)
    basics, background, skills, stories, window_tab = st.tabs(["Contact", "Education & experience", "Skills", "Stories", "Internship window"])
    with basics:
        contact_fields(profile, v)
    with background:
        background_fields(changes)
    with skills:
        skills_fields(profile, v)
    with stories:
        stories_fields(changes)
    with window_tab:
        window_fields(profile, v)
    apply_changes(changes)
    st.caption("Your changes save when you press Save profile or go to another page.")
    if st.button("Save profile", type="primary"):
        save_profile(profile)
        st.success("Saved.")


def make_pack(profile, job):
    if db.packs_today(state.db, state.user.id) >= db.PACK_LIMIT_PER_DAY:
        st.warning(f"You've made {db.PACK_LIMIT_PER_DAY} packs today. Come back tomorrow.")
        return False
    others = sorted({p["company"] for p in my_packs()} | {j["company"] for j in job_list()})
    cut, trimmed = [], []
    try:
        with st.status("Making your pack. This usually takes under a minute, and up to 3 when Gemini is busy.", expanded=True) as progress:
            pack, problems = build_pack(profile, job, others, llm=LLM, step=st.write, cut=cut)
            st.write("Fitting your resume on one page")
            pack = trim_to_one_page(pack, lambda p: resume_pdf(profile, p)[1], trimmed)
            files = {"resume.pdf": resume_pdf(profile, pack)[0], "resume.docx": resume_docx(profile, pack),
                     "letter.pdf": letter_pdf(profile, job, pack), "letter.docx": letter_docx(profile, job, pack),
                     "pack.json": json.dumps({"pack": pack, "job": job}).encode()}
            st.write("Saving your files")
            db.save_pack(state.db, state.user.id, {"company": job["company"], "role": job["role"], "link": job.get("link", ""), "problems": problems}, files)
            state.pop("packs", None)
            progress.update(label="Saved, with things to fix" if problems else "Your pack is ready", state="complete", expanded=False)
    except LLMError as error:
        db.log_event(state.db, "llm_error", str(error)[:200])
        st.error(f"{error} Nothing was saved, and this didn't count towards today's limit.")
        return False
    except Exception as error:
        db.log_event(state.db, "pack_error", type(error).__name__)
        st.error("Something went wrong making this pack. Please try again in a minute.")
        return False
    if problems:
        db.log_event(state.db, "checker", f"{len(problems)} problems")  # counts only: problems quote the student's text
    state.fresh = {"company": job["company"], "role": job["role"], "letter": pack["letter"], "problems": problems, "cut": cut, "trimmed": trimmed,
                   "files": {name: data for name, data in files.items() if name in FILE_LABELS}}
    return True


def close_fresh():
    state.pop("fresh", None)


def fresh_pack(profile):
    """The pack just made, where it was made: what was cut, the downloads and the letter as plain text."""
    fresh = state.get("fresh")
    if not fresh:
        return
    with st.container(border=True, key="fresh"):
        st.subheader(f"{fresh['company']}: {fresh['role']}")
        if fresh["problems"]:
            st.warning("Saved, but please fix these before you use it (Open My packs, then Open pack, then Edit):\n" + bullet_list(fresh["problems"]))
        else:
            st.success("Your pack is ready. Read it once against your profile before you send it.")
        if fresh["cut"]:
            st.info("Left out because they couldn't be traced to your profile:\n" + bullet_list(fresh["cut"]))
        if fresh["trimmed"]:
            st.info("Left out to fit your resume on one page:\n" + bullet_list(fresh["trimmed"]))
        download_row(profile, fresh["company"], fresh["files"], "fresh")
        with st.expander("Cover letter as plain text, for online application forms"):
            st.code("\n\n".join(fresh["letter"]), language=None, wrap_lines=True)
        row = st.container(horizontal=True)
        row.button("Open My packs", on_click=go_to, args=("My packs",), key="open_fresh", help="See the highlighted lines and edit the pack.")
        row.button("Close", on_click=close_fresh, key="close_fresh", type="tertiary")


def fit_box(profile, job, clicked):
    """The requirement checklist for one job: worked out on click, then kept for the session (one Gemini call per job and profile)."""
    key = json.dumps([job.get("company"), job.get("role"), job.get("posting_text"), profile], sort_keys=True)
    fits = state.setdefault("fits", {})
    if clicked and key not in fits:
        try:
            with st.spinner("Reading what the posting asks for..."):
                fits[key] = check_fit(profile, job, llm=LLM)
        except LLMError as error:
            st.error(str(error))
    fit = fits.get(key)
    if fit is None:
        return
    with st.container(border=True):
        if not fit:
            st.write("Couldn't find any requirements in this posting.")
            return
        st.markdown(f"**{fit_summary(fit)}**")
        for row in fit:
            need = "must-have" if row["must"] else "nice to have"
            found = "covered by " + "; ".join(row["covered_by"]) if row["covered_by"] else "not in your profile"
            st.markdown(f"{':material/check_circle:' if row['covered_by'] else ':material/cancel:'} **{row['requirement']}** ({need}): {found}")
        st.caption("Missing items stay out of your pack: it only uses what's in your profile. If you do have one, add it to My profile first.")


def internships_page(profile):
    st.title("Internships")
    if not (profile.get("contact") or {}).get("name"):
        empty_state("person", "Start with your profile", "Your resumes and letters are written only from your profile, so fill it in first. "
                    "Uploading your current resume does most of it for you.", "Go to My profile", "My profile", "internships")
        return
    st.caption("Pick an internship and get a pack: a resume and cover letter written for that one job, only from your profile.")
    panel = st.container()  # filled last, so a pack made further down this page shows here straight away
    picks = recommend(job_list(), profile, date.today())
    made = {(p["company"], p["role"]) for p in my_packs()}
    if picks:
        recommended, own = st.tabs([f"Recommended · {len(picks)}", "Paste my own"])
    else:
        empty_state("work", "New internships arrive every week", "None are listed right now. Paste any job ad you find, from LinkedIn, "
                    "JobStreet or a company site, and you get a pack for it all the same.", "Go to Home", "Home", "nojobs")
        recommended, own = None, st.container()
    if picks:
        grouped = [(name, job) for name, jobs in by_region(picks, (profile.get("window") or {}).get("locations", "")) for job in jobs]
        with recommended:
            search = st.text_input("Search", placeholder="Search a company or role", label_visibility="collapsed", key="jobsearch")
            states = [name for name, _ in by_region(picks, (profile.get("window") or {}).get("locations", ""))]
            kinds = sorted({job_kind(j) for j in picks}, key=lambda k: (k == "Other", k))
            state_pick = st.pills("State", states, key="jobstate", label_visibility="collapsed")
            kind_pick = st.pills("Kind", kinds, key="jobkind", label_visibility="collapsed")
        shown = [(i, name, job) for i, (name, job) in enumerate(grouped)
                 if (not state_pick or name == state_pick) and (not kind_pick or job_kind(job) == kind_pick)
                 and (not search or search.casefold() in f"{job['company']} {job['role']}".casefold())]
        if not shown:
            recommended.write("No internships match. Clear a filter or the search to see more.")
        for name in dict.fromkeys(n for _, n, _ in shown):  # a heading per state, its cards in a two-column grid
            group = [(i, job) for i, n, job in shown if n == name]
            recommended.subheader(f"{name} · {len(group)} internship{'s' if len(group) > 1 else ''}", divider="gray")
            columns = recommended.columns(2)
            for slot, (i, job) in enumerate(group):
                done = (job["company"], job["role"]) in made
                with columns[slot % 2].container(border=True, key=f"jobcard{i}"):
                    st.html(job_card_head(job, done) + job_card_body(job))
                    row = st.container(horizontal=True)
                    make = row.button("Make another pack" if done else "Make my pack", key=f"rec{i}", type="secondary" if done else "primary")
                    check = row.button("Check my fit", key=f"fit{i}")
                    with st.expander("What you'll do and what they want" if (job.get("card") or {}).get("duties") else "Read the posting"):
                        job_details(job, i)
                    fit_box(profile, job, check)
                    if make:
                        make_pack(profile, {k: job[k] for k in ("company", "role", "link", "posting_text")} | {"address": job["location"]})
    with own:
        with st.form("own"):
            job = {"company": st.text_input("Company"), "role": st.text_input("Role (exact title)"), "link": st.text_input("Link (optional)"),
                   "address": st.text_input("Office address (optional)"), "posting_text": st.text_area("Paste the job description")}
            st.caption("Paste the full job ad: the letter uses what the team does.")
            row = st.container(horizontal=True)
            make, check = row.form_submit_button("Make my pack", type="primary"), row.form_submit_button("Check my fit")
        if (make or check) and not (job["company"] and job["role"] and job["posting_text"]):
            st.error("Company, role and job description are needed.")
        elif job["posting_text"]:
            fit_box(profile, job, check)
            if make:
                make_pack(profile, job)
    with panel:
        fresh_pack(profile)


def packs_page(profile):
    st.title("My packs")
    packs = my_packs()
    if not packs:
        empty_state("folder_open", "Your packs will live here", "Each internship you pick gets its own resume and cover letter, "
                    "checked against your profile. Make one and it appears here, ready to preview, edit and download.",
                    "Find an internship", "Internships", "packs")
    for row in packs:
        flag = " (needs fixes)" if row.get("problems") else ""
        with st.expander(f"**{row['company']}**: {row['role']}{flag}"):
            pack_row(row, profile)


@st.fragment
def pack_row(row, profile):
    """One pack; its toggles and buttons rerun only this part of the page."""
    st.html(f"{status_tag(row['status'])}<span class='jom-meta'>made {html.escape(row['created_at'][:10])}</span>")
    files = row.get("files") or {}
    for problem in row.get("problems") or []:
        st.warning(problem)
    if "pack.json" in files and st.toggle("Open pack", key=f"open{row['id']}"):
        pack_view(row, profile)
    if st.toggle("Show downloads", key=f"dl{row['id']}"):
        key = f"bytes{row['id']}"
        if key not in state:  # fetched once per session; Save edits clears it
            state[key] = {name: db.download(state.db, files[name]) for name in FILE_LABELS if name in files}
        download_row(profile, row["company"], state[key], row["id"])
    left, right, button = st.columns([1, 2, 1], vertical_alignment="bottom")
    status = left.selectbox("Status", STATUSES, STATUSES.index(row["status"]) if row["status"] in STATUSES else 0, key=f"s{row['id']}")
    notes = right.text_input("Notes", row.get("notes") or "", key=f"n{row['id']}")
    if button.button("Save status", key=f"save{row['id']}"):
        changes = tracker_changes([row], [tracker_rows([row], date.today())[0] | {"status": status, "notes": notes}], date.today())
        if changes:  # same rule as the Tracker: marking it Applied fills in the date
            db.update_pack(state.db, row["id"], **changes[row["id"]])
        state.pop("packs", None)
        st.rerun()


def pack_view(row, profile):
    """The pack on screen: resume and letter side by side with lines to check marked, and an editor beside the job ad."""
    key = f"pk{row['id']}"
    if key not in state:  # downloaded once per session; edits live here until saved
        saved = json.loads(db.download(state.db, row["files"]["pack.json"]))
        state[key] = {"pack": saved["pack"], "job": saved["job"], "v": 0,
                      "items": {s: copy.deepcopy(saved["pack"]["resume"].get(s) or []) for s in ("experience", "projects", "leadership")}}
    data = state[key]
    preview, real, edit, answers = st.tabs(["Preview", "Real PDF", "Edit", "Answers"], key=f"tabs{row['id']}")
    with edit:  # drawn first so the preview shows this run's edits
        edit_pack(row, profile, data)
    with answers:
        answers_tab(row, profile, data)
    pack, job = data["pack"], data["job"]
    trimmed = []  # what the downloaded resume will leave out to fit one page, exactly as Save edits does it
    fitted = trim_to_one_page(copy.deepcopy(pack), lambda p: resume_pdf(profile, p)[1], trimmed)
    with real:
        st.caption("The files exactly as they'll download, built from your current edits. On a phone, scroll sideways or download the file.")
        which = st.segmented_control("Show", ["Resume", "Cover letter"], default="Resume", key=f"pdfw{row['id']}", label_visibility="collapsed")
        # one at a time, full width: side by side, each page was cropped
        st.pdf(letter_pdf(profile, job, fitted) if which == "Cover letter" else resume_pdf(profile, fitted)[0], height=820, key=f"pdf{row['id']}")
    with preview:
        words = len(" ".join(pack["letter"]).split())
        fit_note = ("Your resume fits on one page." if not trimmed else
                    "To fit your resume on one page, these will be left out of the download:\n" + bullet_list(trimmed))
        (st.success if not trimmed else st.info)(fit_note + f"\n\nCover letter: {words} of {LETTER_MAX_WORDS} words.")
        marked = lines_to_check(pack, profile)
        st.caption("Highlighted lines were reworded by the AI or state a fact. Read each one against your profile before you send anything.")
        left, right = st.columns(2)
        left.html(resume_html(profile, pack, marked))
        right.html(letter_html(profile, job, pack, marked))
        with st.expander("Cover letter as plain text, for online application forms"):
            st.code("\n\n".join(pack["letter"]), language=None, wrap_lines=True)


def answers_tab(row, profile, data):
    """Draft answers to the questions most forms ask, on request (one Gemini call), then edit and save them with the pack."""
    pack, job, v, rid = data["pack"], data["job"], data["v"], row["id"]
    st.caption("Most application forms ask why this company and why you. Draft answers here from your profile, then edit them and paste them into the form.")
    extra = st.text_input("Another question from the form (optional)", key=f"q{rid}", placeholder="e.g. What do you hope to learn in this internship?")
    if st.button("Draft again" if pack.get("answers") else "Draft my answers", key=f"da{rid}{v}", type="secondary" if pack.get("answers") else "primary"):
        try:
            with st.spinner("Writing your answers..."):
                pack["answers"] = draft_answers(profile, job, extra, llm=LLM)
            data["v"] += 1
            st.rerun()
        except LLMError as error:
            st.error(str(error))
    if not pack.get("answers"):
        return
    for i, answer in enumerate(pack["answers"]):
        answer["answer"] = st.text_area(answer["question"], answer["answer"], key=f"ans{i}{rid}{v}", height=160)
    others = sorted({p["company"] for p in my_packs()} | {j["company"] for j in job_list()})
    for problem in answer_problems(pack["answers"], profile, job, others):
        st.warning(problem)
    if st.button("Save answers", key=f"sa{rid}{v}"):
        state.db.storage.from_("packs").upload(row["files"]["pack.json"], json.dumps({"pack": pack, "job": job}).encode(), {"upsert": "true"})
        st.success("Saved with this pack.")


def edit_pack(row, profile, data):
    pack, job, v, rid = data["pack"], data["job"], data["v"], row["id"]
    resume = pack["resume"]
    main, side = st.columns([3, 2], gap="large")
    rewrite = None
    with side:
        st.markdown("**Job ad**")
        st.write(job.get("posting_text") or "No job ad was saved with this pack.")
        if job.get("link"):
            st.link_button("Open posting", job["link"])
    with main:
        resume["summary"] = st.text_area("Resume summary", resume.get("summary", ""), key=f"rs{rid}{v}")
        resume["skills"] = [s for s in st.text_area("Resume skills, one group per line", "\n".join(resume.get("skills", [])), key=f"rk{rid}{v}").splitlines() if s.strip()]
        for section, label in (("experience", "Experience"), ("projects", "Projects"), ("leadership", "Leadership & activities")):
            items = data["items"][section]
            if not items:
                continue
            order = st.multiselect(f"{label} on the resume, in order", list(range(len(items))), default=list(range(len(items))),
                                   format_func=lambda i, items=items: items[i].get("title", ""), key=f"ord{section}{rid}{v}",
                                   help="Remove an entry to leave it out. Remove it and add it back to move it to the end.")
            for i in order:
                items[i]["bullets"] = [b for b in st.text_area(f"{items[i].get('title', '')}: bullets, one per line", "\n".join(items[i].get("bullets", [])),
                                                                key=f"b{section}{i}{rid}{v}").splitlines() if b.strip()]
            resume[section] = [items[i] for i in order]
        st.markdown("**Cover letter**")
        for i, paragraph in enumerate(pack["letter"]):
            pack["letter"][i] = st.text_area(f"Paragraph {i + 1}", paragraph, key=f"lp{i}{rid}{v}", height=120)
            ask, go = st.columns([3, 1], vertical_alignment="bottom")
            how = ask.text_input("How should it change? (optional)", key=f"how{i}{rid}{v}", placeholder="e.g. shorter, or mention my RAG project")
            if go.button("Rewrite", key=f"rw{i}{rid}{v}"):
                rewrite = (i, how)
    if rewrite:
        i, how = rewrite
        try:
            with st.spinner("Rewriting the paragraph..."):
                pack["letter"][i] = rewrite_paragraph(pack["letter"][i], profile, job, how, llm=LLM)
            data["v"] += 1
            st.rerun()
        except LLMError as error:
            st.error(str(error))
    pack["letter"] = [p for p in pack["letter"] if p.strip()]
    problems = check_pack(pack, profile, job, [])
    for problem in problems:
        st.warning(problem)
    if st.checkbox("I've checked this and it's true", key=f"ok{rid}{v}") and st.button("Save edits", key=f"sl{rid}{v}", type="primary"):
        files, trimmed = row.get("files") or {}, []
        saved = trim_to_one_page(copy.deepcopy(pack), lambda p: resume_pdf(profile, p)[1], trimmed)
        for name, content in {"resume.pdf": resume_pdf(profile, saved)[0], "resume.docx": resume_docx(profile, saved),
                              "letter.pdf": letter_pdf(profile, job, saved), "letter.docx": letter_docx(profile, job, saved),
                              "pack.json": json.dumps({"pack": saved, "job": job}).encode()}.items():
            if name in files:
                state.db.storage.from_("packs").upload(files[name], content, {"upsert": "true"})
        db.update_pack(state.db, rid, problems=problems)
        state.pop("packs", None)
        state.pop(f"bytes{rid}", None)
        st.success("Saved. Your downloads now have these edits.")
        if trimmed:
            st.info("Left out of the downloaded resume to fit one page:\n" + bullet_list(trimmed))


def tracker_page():
    st.title("Tracker")
    packs = my_packs()
    if not packs:
        empty_state("table_chart", "Track every application in one place", "Each pack you make shows up here. Mark it Applied when you send it, "
                    "add deadlines, and the app reminds you to follow up after 14 days.", "Find an internship", "Internships", "tracker")
        return
    today = date.today()
    rows = tracker_rows(packs, today)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    need_you = sum(bool(r["next"]) for r in rows)
    st.caption(f"{need_you} need{'s' if need_you == 1 else ''} you: see the Next column." if need_you else "Nothing needs you right now.")
    biggest = max(counts.values()) or 1
    st.html('<div class="jom-funnel">' + "".join(
        f'<div class="jom-funnel-row"><span>{s}</span><div class="jom-funnel-track"><div class="jom-funnel-bar jom-funnel-bar--{s.lower()}" '
        f'style="width:{max(4, round(100 * n / biggest)) if n else 0}%"></div></div><b>{n}</b></div>' for s, n in counts.items()) + "</div>")
    edited = st.data_editor(
        rows, key=f"tracker{state.get('tracker_v', 0)}", hide_index=True, width="stretch", disabled=["company", "role", "next", "link", "made"],
        column_config={
            "company": "Company", "role": "Role",
            "status": st.column_config.SelectboxColumn("Status", options=STATUSES, required=True),
            "applied": st.column_config.DateColumn("Date applied", format="D MMM YYYY", help="Filled in when you mark a pack Applied."),
            "deadline": st.column_config.DateColumn("Deadline", format="D MMM YYYY"),
            "next": st.column_config.TextColumn("Next", help=f"Follow up {FOLLOW_UP_DAYS} days after applying with no reply; deadlines within a week."),
            "notes": st.column_config.TextColumn("Notes"),
            "link": st.column_config.LinkColumn("Posting", display_text="Open"),
            "made": st.column_config.DateColumn("Made", format="D MMM YYYY"),
        })
    changes = tracker_changes(packs, edited, today)
    if changes:
        st.caption(f"{len(changes)} row{'s' if len(changes) > 1 else ''} changed.")
        if st.button("Save changes", type="primary"):
            for pack_id, fields in changes.items():
                db.update_pack(state.db, pack_id, **fields)
            state.pop("packs", None)
            state.tracker_v = state.get("tracker_v", 0) + 1  # a fresh editor shows the saved rows
            st.rerun()
    st.download_button("Download as Excel", tracker_xlsx(packs), file_name="jom_intern_tracker.xlsx", on_click="ignore")


def account_page():
    st.title("My account")
    st.caption(f"Signed in as {state.user.email}")
    st.markdown(PRIVACY.replace("**Before you start**", "**Your data**").replace(" at any time from **My account**", " at any time, below"))
    st.subheader("Delete my data")
    if st.text_input("Type DELETE to remove your profile, packs, files and account") == "DELETE" and st.button("Delete everything"):
        try:
            db.delete_my_data(state.db, db.service_client(), state.user.id)
        except Exception as error:
            db.log_event(state.db, "delete_error", type(error).__name__)
            st.error("Couldn't finish deleting. Please try again, or ask Sanad to remove your account.")
            return
        log_out()
        st.rerun()


def admin_page():
    st.title("Admin")
    admin = db.service_client()
    accounts = db.admin_accounts(admin)
    stats = db.admin_stats(admin)
    st.html(f'''<div class="jom-cells">
      <div class="jom-cell"><b>{len(accounts) - 1} of 10</b><span>students signed up</span></div>
      <div class="jom-cell"><b>{sum(row["packs"] for row in stats["usage"])}</b><span>packs made</span></div>
      <div class="jom-cell"><b>{len(stats["events"])}</b><span>recent errors and checker failures</span></div>
    </div>''')
    for account in accounts:
        left, right = st.columns([4, 1])
        left.write(f"{account['email']} (joined {account['created_at']})")
        if not is_admin(account["email"]) and right.checkbox("Delete", key=f"del{account['id']}") and right.button("Confirm", key=f"conf{account['id']}", type="primary"):
            try:
                db.admin_delete_account(admin, account["id"])
                st.rerun()
            except Exception as error:
                st.error(f"Couldn't delete that account: {type(error).__name__}. Try again.")
    st.subheader("Packs per student per day")
    if stats["usage"]:
        st.dataframe(stats["usage"], width="stretch")
    else:
        st.write("No packs made yet.")
    st.subheader("Recent errors and checker failures")
    if stats["events"]:
        st.dataframe(stats["events"], width="stretch")
    else:
        st.write("No errors or checker failures yet.")
    st.subheader("Weekly job list")
    st.caption("Claude adds each week's list with upload_jobs.py. Use this only as a backup.")
    upload = st.file_uploader("Upload `jobs_export.csv`", type="csv")
    if upload and st.button("Add to job list"):
        try:
            rows = load_jobs(upload.getvalue())
            added, removed = db.add_jobs(admin, rows, MAX_AGE_DAYS)
            state.pop("jobs_at", None)
            st.success(f"Added {added} new jobs ({len(rows) - added} were already listed). Removed {removed} older than {MAX_AGE_DAYS} days.")
        except ValueError as error:
            st.error(str(error))


ICONS = {"Home": "home", "My profile": "person", "Internships": "work", "My packs": "folder_open", "Tracker": "table_chart", "My account": "manage_accounts", "Admin": "admin_panel_settings"}


def nav_changed():
    """Leaving the profile page: draw it once more, so what was just typed reaches the working copy, then save and move on."""
    if state.get("shown_page") == "My profile" and state.page != "My profile":
        state.next_page, state.page = state.page, "My profile"


def main():
    if not state.user:
        login_page()
        return
    if "record" not in state:  # loaded once; save_profile clears it
        state.record = db.load_profile(state.db, state.user.id)
    record = state.record
    if not record or not record.get("consent_at"):
        consent_page(record)
        return

    profile = record["data"] or empty_profile()
    if state.get("profile_user") != state.user.id:  # working copy for the profile page; other pages use what's saved
        state.profile, state.profile_version, state.profile_user = json.loads(json.dumps(profile)), 0, state.user.id
    pages = ["Home", "My profile", "Internships", "My packs", "Tracker", "My account"] + (["Admin"] if is_admin(state.user.email) else [])
    if "page" not in state:  # first page after logging in: a new student sets up their profile; everyone else starts at Home
        state.page = "My profile" if needs_setup(state.profile) else "Home"
    try:  # the refresh token rotates; keep the browser's copy current so a reload logs straight back in
        token = db.session_token(state.db)
    except Exception:
        token = None
    if token and state.get("remember_until") and token != state.get("saved_token"):
        remember.write(token, state.remember_until)
        state.saved_token = token
    with st.container(key="topbar", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center", wrap=False):
        st.html('<p class="jom-brand">Jom Intern!</p>', width="content")
        if st.button("Log out", key="logout"):
            db.sign_out(state.db)
            log_out()
            st.rerun()
    if "goto" in state:
        state.page = state.pop("goto")
    page = st.container(key="nav").radio("Go to", pages, key="page", horizontal=True, width="stretch", label_visibility="collapsed",
                                         format_func=lambda p: f":material/{ICONS[p]}: {p}", on_change=nav_changed)
    state.shown_page = page
    if state.pop("profile_saved_note", False):
        st.toast("Saved your profile changes.")

    if page == "My profile":
        if needs_setup(state.profile):
            setup_page()
        else:
            profile_page()
        if "next_page" in state:  # edits left unsaved on the profile page: packs must use them
            if state.profile != profile:
                save_profile(state.profile)
                state.profile_saved_note = True
            state.goto = state.pop("next_page")
            st.rerun()
    elif page == "Home":
        home_page(profile)
    elif page == "Internships":
        internships_page(profile)
    elif page == "My packs":
        packs_page(profile)
    elif page == "Tracker":
        tracker_page()
    elif page == "My account":
        account_page()
    else:
        admin_page()


try:
    main()
except db.DB_ERRORS:  # usually the free database pausing after a quiet week, or waking up
    st.error("Jom Intern! can't reach its database right now. It may be waking up after a quiet spell. "
             "Please try again in a minute, and tell Sanad if it keeps happening.")
    st.button("Try again")
