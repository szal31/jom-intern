"""Jom Intern!: a tailored, checked resume and cover letter for each internship."""
import copy
import hashlib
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
from core.fit import check_fit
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
- You can delete everything, including your account, at any time from **My account** (the menu under your name)."""
PRIVACY_MS = """**Sebelum anda mula**
- Ini ialah perintis untuk sehingga 10 pelajar, dikendalikan oleh Sanad.
- Profil anda, resume dan surat yang anda buat, serta penjejak anda disimpan dalam pangkalan data peribadi. Hanya anda boleh melihatnya dalam aplikasi.
- Sebagai pemilik pangkalan data, Sanad secara teknikal boleh membaca data itu, dan hanya akan melihat data anda jika anda meminta bantuan.
- Profil anda (bukan nama, telefon, e-mel atau pautan anda) dihantar kepada AI Gemini Google untuk menulis dokumen anda. Pada peringkat percuma, Google mungkin menggunakan apa yang dihantar untuk menambah baik produknya, dan kakitangan Google mungkin membacanya.
- Anda mesti berumur 18 tahun ke atas untuk menggunakan Jom Intern!, kerana terma Gemini percuma Google memerlukannya.
- Anda boleh memadam semuanya, termasuk akaun anda, pada bila-bila masa daripada **Akaun saya** (menu di bawah nama anda)."""


def privacy_text(account=False):
    """The privacy note in the chosen language; on My account it points below instead of to the menu, and says "Your data"."""
    text = PRIVACY_MS if state.get("language") == "Bahasa Melayu" else PRIVACY
    if account:
        text = (text.replace("**Before you start**", "**Your data**").replace(" at any time from **My account** (the menu under your name)", " at any time, below")
                .replace("**Sebelum anda mula**", "**Data anda**").replace(", pada bila-bila masa daripada **Akaun saya** (menu di bawah nama anda)", ", pada bila-bila masa, di bawah"))
    return text


PITCH_MS = '''<div class="jom-hero"><p class="jom-eyebrow">Perintis latihan industri untuk pelajar Malaysia</p><h1>Jom Intern!</h1>
      <p>Tukar resume anda kepada resume dan surat iringan yang disesuaikan untuk setiap latihan industri, dalam kira-kira seminit.</p></div>
      <ol class="jom-how">
        <li><b>Muat naik resume anda sekali.</b> Ia menjadi profil anda: satu-satunya sumber fakta.</li>
        <li><b>Pilih latihan industri.</b> Yang baharu daripada JobStreet dan LinkedIn setiap minggu, atau tampal iklan sendiri.</li>
        <li><b>Dapatkan pek anda.</b> Resume satu halaman dan surat, setiap baris disemak dengan profil anda.</li>
      </ol>
      <div class="jom-preview" aria-hidden="true"><div class="jom-preview-sheet"><i></i><i></i><i class="short"></i><i></i><i class="short"></i></div>
        <span class="jom-preview-badge">Disemak dengan profil anda</span></div>
      <p class="jom-trust">Percuma semasa perintis · Hanya fakta anda sendiri · Padam data anda bila-bila masa</p>'''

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
SETUP = ["Upload your resume", "Check your details", "Make your first pack"]


def is_admin(email):
    return (email or "").casefold() == os.environ["ADMIN_EMAIL"].casefold()


def status_tag(status):
    """Blue applied, yellow interview, red offer: the primaries code the stage and nothing else."""
    kind = status.lower() if status in STATUSES else "ready"
    return f'<span class="jom-status jom-status--{kind}">{html.escape(t(status))}</span>'


MALAY = json.loads((Path(__file__).parent / "assets" / "ms.json").read_text(encoding="utf-8"))


def t(text):
    """The interface in the student's language: English by default, Bahasa Melayu when chosen. Unknown strings stay English."""
    return MALAY.get(text, text) if state.get("language") == "Bahasa Melayu" else text


def set_language(key):
    state.language = state[key]  # a plain setting: widget values are forgotten on runs where the widget isn't drawn
    if "page" in state:  # relabelled nav options make Streamlit treat the nav as a new widget, which would jump back to Home
        state.goto = state.page


def language_switch(key):
    st.segmented_control(t("Language"), ["English", "Bahasa Melayu"], default=state.get("language", "English"), key=key,
                         label_visibility="collapsed", on_change=set_language, args=(key,), required=True)


def go_to(page):
    """Button callback: switch the page before the nav is drawn, closing any job or pack view."""
    state.page = page
    state.pop("view", None)


def open_view(kind, ref):
    """Button callback: show one job ("job", its key) or one pack ("pack", its id) over the current page."""
    state.view = (kind, ref)


def close_view():
    state.pop("view", None)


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
            label = t(FILE_LABELS[name].replace(".pdf", " PDF").replace(".docx", " Word"))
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
    pitch.html(PITCH_MS if state.get("language") == "Bahasa Melayu" else '''<div class="jom-hero"><p class="jom-eyebrow">Internship pilot for Malaysian students</p><h1>Jom Intern!</h1>
      <p>Turn your resume into a tailored resume and cover letter for each internship, in about a minute.</p></div>
      <ol class="jom-how">
        <li><b>Upload your resume once.</b> It becomes your profile: the only source of facts.</li>
        <li><b>Pick an internship.</b> New ones from JobStreet and LinkedIn every week, or paste your own.</li>
        <li><b>Get your pack.</b> A one-page resume and letter, every line checked against your profile.</li>
      </ol>
      <div class="jom-preview" aria-hidden="true"><div class="jom-preview-sheet"><i></i><i></i><i class="short"></i><i></i><i class="short"></i></div>
        <span class="jom-preview-badge">Checked against your profile</span></div>
      <p class="jom-trust">Free during the pilot · Only your own facts · Delete your data anytime</p>''')
    with forms:
        language_switch("lang_login")
    log_in, sign_up, reset = forms.container(key="loginforms", border=True).tabs([t("Log in"), t("Sign up"), t("Forgot password")])
    with log_in:
        with st.form("login"):
            email, password = st.text_input(t("Email")), st.text_input(t("Password"), type="password")
            keep = st.checkbox(t("Keep me logged in on this device for 7 days"), help=t("Leave this off on shared or lab computers."))
            if st.form_submit_button(t("Log in"), type="primary"):
                try:
                    state.user = db.sign_in(state.db, email, password)
                    state.remember_until = time.time() + remember.WEEK if keep else None
                    st.rerun()
                except Exception as error:
                    st.error(db.friendly_error(error))
                    if "Email not confirmed" in str(error):
                        state.unconfirmed = email
        if state.get("unconfirmed") and st.button(t("Send the confirmation email again")):
            try:
                db.resend_confirmation(state.db, state.unconfirmed)
                st.success(t("Sent to {email}. Check your inbox and spam folder.").format(email=state.pop("unconfirmed")))
            except Exception as error:
                st.error(db.friendly_error(error))
    with reset:
        reset_password_form()
    with sign_up:
        seats = db.seats_left(state.db)
        if seats == 0:
            st.info(t("The pilot is full."))
            return
        st.caption(t("{n} of 10 places left.").format(n=seats))
        with st.form("signup"):
            email, password = st.text_input(t("Email")), st.text_input(t("Password (8+ characters)"), type="password")
            invite = st.text_input(t("Invite code"), help=t("Ask Sanad for the pilot's invite code.")) if os.environ.get("INVITE_CODE") else ""
            if st.form_submit_button(t("Create account"), type="primary"):
                if os.environ.get("INVITE_CODE") and not hmac.compare_digest(invite.strip(), os.environ["INVITE_CODE"]):
                    st.error(t("That invite code isn't right. Ask Sanad for the pilot's code."))
                    return
                try:
                    with st.spinner(t("Creating your account and sending the confirmation email. This takes about 10 seconds...")):
                        result = db.sign_up(state.db, email, password)
                    if result.session:
                        state.user = result.user
                        st.rerun()
                    st.success(t("Account created. Check your email to confirm it, then log in."))
                except Exception as error:
                    st.error(db.friendly_error(error))


def reset_password_form():
    """Two steps: email a code, then the code and a new password, which also logs the student in."""
    if not state.get("reset_email"):
        with st.form("reset_send"):
            email = st.text_input(t("Your account's email"))
            if st.form_submit_button(t("Email me a code"), type="primary") and email.strip():
                try:
                    db.send_reset_code(state.db, email.strip())
                    state.reset_email = email.strip()
                    st.rerun()
                except Exception as error:
                    st.error(db.friendly_error(error))
        return
    st.caption(t("We emailed a code to {email}. It can take a minute; check your spam folder too.").format(email=state.reset_email))
    with st.form("reset_set"):
        code = st.text_input(t("Code from the email"))
        password, again = st.text_input(t("New password (8+ characters)"), type="password"), st.text_input(t("New password again"), type="password")
        if st.form_submit_button(t("Set new password"), type="primary"):
            if len(password) < 8 or password != again:
                st.error(t("The two passwords must match and have at least 8 characters."))
            else:
                try:
                    state.user = db.reset_password(state.db, state.reset_email, code.strip(), password)
                    state.pop("reset_email")
                    st.rerun()
                except Exception as error:
                    st.error(db.friendly_error(error))
    st.button(t("Use a different email"), type="tertiary", on_click=lambda: state.pop("reset_email", None))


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
    steps = [(t("Finish your profile: {step}").format(step=t(step).lower()), "Profile") for step, ok in profile_steps(profile) if not ok][:2]
    steps += [(line, "Applications") for line in to_do(rows, today)]
    ready = sum(r["status"] == "Ready" for r in rows)
    if not packs:
        steps.append((t("Make your first pack: pick an internship and get a tailored resume and letter"), "Internships"))
    elif ready:
        steps.append(((t("1 pack ready to send: mark it Applied once you've sent it") if ready == 1 else t("{n} packs ready to send: mark each one Applied once you've sent it").format(n=ready)), "Applications"))
    st.title(t("Hi {name}").format(name=name) if name else t("Welcome back"))
    st.caption((t("1 thing needs you.") if len(steps) == 1 else t("{n} things need you.").format(n=len(steps))) if steps else t("You're all caught up."))
    cells = [(len(packs), t("packs made")), (sum(r["status"] in SENT for r in rows), t("applied")),
             (sum(r["status"] == "Interview" for r in rows), t("interviews")), (len(new_jobs), t("new internships this week"))]
    st.html('<div class="jom-cells">' + "".join(f'<div class="jom-cell"><b>{n}</b><span>{label}</span></div>' for n, label in cells) + "</div>")
    if steps:
        st.subheader(t("Next steps"))
        with st.container(border=True, key="steps"):
            for i, (text, page) in enumerate(steps[:6]):
                left, right = st.columns([5, 1], vertical_alignment="center")
                left.write(text)
                right.button(t("Open"), on_click=go_to, args=(page,), key=f"step{i}", width="stretch")
    if new_jobs:
        st.subheader(t("New this week"))
        columns = st.columns(3)
        for n, (column, job) in enumerate(zip(columns, new_jobs[:3])):
            with column.container(border=True, key=f"homecard{n}"):
                st.html(job_card_head(job))
                st.button(t("View details"), on_click=open_job, args=(job,), key=f"homeview{n}", type="tertiary", icon=":material/arrow_forward:")
        st.button(t("See all internships"), on_click=go_to, args=("Internships",), type="primary", key="home_all")


def job_card_head(job, made=False):
    """Logo (or initial tile), role, company and place, and tags: the top of an internship card."""
    tags = [("MNC" if "MNC" in job.get("company_type", "") else "GLC" if "GLC" in job.get("company_type", "") else "", "blue"),
            (t("new") if (date.today() - date.fromisoformat(job["date_found"])).days <= 7 else "", "green"), (t("pack made") if made else "", "grey")]
    logo = logo_url(job.get("domain") or "")
    tile = (f'<span class="jom-logo"><img src="{html.escape(logo)}" alt="{html.escape(job["company"])} logo" loading="lazy"></span>' if logo
            else f'<span class="jom-initial">{html.escape(job["company"][:1].upper())}</span>')
    return (f'<div class="jom-card-head">{tile}<div>'
            f'<p class="jom-card-role">{html.escape(job["role"])}</p><p class="jom-card-meta">{html.escape(job["company"])} · {html.escape(job["location"])}</p>'
            + "".join(f'<span class="jom-tag jom-tag--{tone}">{text}</span>' for text, tone in tags if text) + "</div></div>")  # tag text is translated where the tags are built


FACT_LABELS = {"duration": "Duration", "work_mode": "Work", "degree": "Degree", "allowance": "Allowance"}


def job_card_body(job):
    """The card's one-line summary and quick facts, when the job has a summary."""
    card = job.get("card") or {}
    if not card.get("summary"):
        return ""
    facts = "".join(f'<span class="jom-fact"><b>{t(FACT_LABELS[k])}</b> {html.escape(v)}</span>' for k, v in (card.get("facts") or {}).items() if k in FACT_LABELS)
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
                st.markdown(f"**{t(title)}**\n" + "\n".join(f"- {item}" for item in items))
        if st.toggle(t("Show the full ad"), key=f"fullad{key}"):
            st.markdown(tidy_ad(job["posting_text"]))
    else:
        st.markdown(tidy_ad(job["posting_text"]))
    if job["link"]:
        st.link_button(t("Open the posting"), job["link"], icon=":material/open_in_new:")


def consent_page(record):
    st.title(t("Welcome"))
    st.markdown(privacy_text())
    if st.checkbox(t("I understand and agree")) and st.button(t("Continue")):
        save_profile((record or {}).get("data") or empty_profile(), consent=True)
        st.rerun()


def edit_items(label, section, fields, key, changes):
    """Edit a list of entries in the working profile; bullets are one per line. Add/remove go to `changes`."""
    st.subheader(t(label))
    v, bulleted = state.profile_version, key in ("exp", "proj", "lead")
    items = state.profile.get(section) or []
    for i, item in enumerate(items):
        with st.expander(item.get(fields[0]) or f"{label} {i + 1}", expanded=not item.get(fields[0])):
            for f in fields:
                item[f] = st.text_input(f.title(), item.get(f, ""), key=f"{key}{v}_{i}{f}")
            if bulleted:
                item["bullets"] = [b for b in st.text_area(t("Bullets (one per line)"), "\n".join(item.get("bullets", [])), key=f"{key}{v}_{i}b").splitlines() if b.strip()]
            if st.button(t("Remove"), key=f"{key}{v}_{i}rm"):
                changes.append(lambda i=i: items.pop(i))
    state.profile[section] = items
    if st.button(t("Add {thing}").format(thing=t(label).lower()), key=f"{key}{v}add"):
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
        upload = st.file_uploader(t("Upload your resume or your LinkedIn profile (PDF or Word) to fill this in"), type=["pdf", "docx"])
        with st.expander(":material/badge: Got a LinkedIn profile? Use it instead of a resume"):
            st.markdown(t("LinkedIn can save your whole profile as a PDF: experience, education, skills and certifications.\n"
                        "1. On a computer, open your LinkedIn profile (the LinkedIn phone app can't do this).\n"
                        "2. Under your name, click **Resources** (on some layouts **More**), then **Save to PDF**.\n"
                        "3. Upload the downloaded PDF above and press **Read my resume**."))
            st.caption(t("Your LinkedIn PDF is read the same way as a resume: nothing is fetched from LinkedIn, and only what's in the file is used."))
        st.caption(t("Reading a resume replaces the sections it contains. Your stories, internship window and any field the resume leaves out are kept."))
        read = upload and st.button(t("Read my resume"), type="primary" if then_step is not None else "secondary")
    if read:
        try:
            text = read_resume(upload.getvalue(), upload.name)
            if not text:
                st.warning(t("Couldn't read any text from that file. It may be a scanned image. Please fill in the sections yourself."))
            else:
                with st.spinner(t("Reading your resume...")):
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
            st.error(t("Couldn't open that file. It may be damaged or password-protected. Try saving it again as a PDF, or fill in the sections yourself."))


def contact_fields(profile, v):
    contact = profile.get("contact") or {}
    left, right = st.columns(2)
    labels = {"linkedin": "LinkedIn", "github": "GitHub"}
    profile["contact"] = {f: (left if i % 2 == 0 else right).text_input(labels.get(f, f.title()), contact.get(f, ""), key=f"c{v}{f}")
                          for i, f in enumerate(("name", "email", "phone", "location", "linkedin", "github"))}
    profile["summary"] = st.text_area(t("A line about you (optional)"), profile.get("summary", ""), key=f"sum{v}")


def background_fields(changes):
    edit_items("Education", "education", ["institution", "qualification", "dates", "grade"], "edu", changes)
    edit_items("Experience", "experience", ["title", "dates"], "exp", changes)
    edit_items("Projects", "projects", ["title", "dates", "tools"], "proj", changes)
    edit_items("Leadership & activities", "leadership", ["title", "dates"], "lead", changes)


def skills_fields(profile, v):
    profile["skills"] = [s for s in st.text_area(t("Skills, one group per line (e.g. Analytics: Power BI, Excel)"), "\n".join(profile.get("skills", [])), key=f"sk{v}", height=180).splitlines() if s.strip()]
    profile["languages"] = [s for s in st.text_area(t("Languages, one per line"), "\n".join(profile.get("languages", [])), key=f"lang{v}").splitlines() if s.strip()]
    profile["no_certificates"] = st.checkbox(t("Leave certificates out of my resumes and letters"), profile.get("no_certificates", False), key=f"nocert{v}",
                                             help=t("Some students prefer to show projects and results instead of course certificates."))


def stories_fields(changes):
    st.caption(t("3 to 5 real experiences for cover letters: a challenge, what you did, what happened."))
    edit_items("Story", "stories", ["situation", "action", "result"], "story", changes)


def window_fields(profile, v):
    window = profile.get("window") or {}
    left, right = st.columns(2)
    # Pickers, not free text: the date checks only understand "15 March 2027", and a typed "15/03/2027" silently turned them off.
    start = left.date_input(t("Start date"), parse_date(window.get("start")), format="DD/MM/YYYY", key=f"ws{v}")
    end = right.date_input(t("End date"), parse_date(window.get("end")), format="DD/MM/YYYY", key=f"we{v}")
    for typed in (window.get("start"), window.get("end")):
        if typed and not parse_date(typed):
            st.caption(t("Your saved date \"{date}\" couldn't be read. Please pick it again.").format(date=typed))
    as_text = lambda day: f"{day.day} {day:%B %Y}" if day else ""
    profile["window"] = {
        "start": as_text(start),
        "end": as_text(end),
        "weeks": left.text_input(t("Length in weeks (e.g. 14 to 16)"), window.get("weeks", ""), key=f"ww{v}"),
        "locations": right.text_input(t("Preferred locations, shown first (optional, e.g. Kuala Lumpur, Selangor)"), window.get("locations", ""), key=f"wl{v}"),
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
    st.title(t("Set up your profile"))
    st.progress((step + 1) / len(SETUP), text=t("Step {step} of {total}: {name}").format(step=step + 1, total=len(SETUP), name=t(SETUP[step])))
    if step == 0:
        st.write(t("Start with the resume, or the LinkedIn profile PDF, you already have. We read it into sections you can check next."))
        upload_box(profile, then_step=1)
    elif step == 1:
        st.write(t("Check what we read, and fill in anything missing. Your resume and letters use only what's here."))
        contact_fields(profile, v)
        background_fields(changes)
        skills_fields(profile, v)
        st.subheader(t("Your internship dates"))
        st.caption(t("Letters always state these, whatever a posting asks for. You can add them later too."))
        window_fields(profile, v)
    else:
        first_pack_step(profile)
    apply_changes(changes)
    row = st.container(horizontal=True, key="setupnav")
    back = forward = skip = row
    if step > 0 and back.button(t("Back"), key="setup_back"):
        save_profile(profile)
        state.setup_step = step - 1
        st.rerun()
    if step < len(SETUP) - 1 and forward.button(t("Next"), type="primary", key="setup_next"):
        save_profile(profile)
        state.setup_step = step + 1
        st.rerun()
    if skip.button(t("Skip for now") if step == len(SETUP) - 1 else t("Skip setup"), type="tertiary", key="setup_skip"):
        finish_setup(profile)


def first_pack_step(profile):
    """Setup's last step: something useful straight away. Stories and the rest can wait for Home's next steps."""
    picks = recommend(job_list(), profile, date.today())[:5]
    if not picks:
        st.write(t("No internships are listed right now. Finish here, then paste any job ad on the Internships page to make your first pack."))
        return
    st.write(t("Pick one internship and we'll write your first tailored resume and cover letter now. It takes about a minute."))
    choice = st.radio(t("Internship"), range(len(picks)), format_func=lambda i: f"{picks[i]['role']} · {picks[i]['company']} ({picks[i]['location']})",
                      key="firstpick", label_visibility="collapsed")
    if st.button(t("Make my first pack"), type="primary", key="firstpack"):
        job = picks[choice]
        if make_pack(profile, {k: job[k] for k in ("company", "role", "link", "posting_text")} | {"address": job["location"]}):
            state.goto, state.view = "Applications", ("pack", state.fresh["id"])  # goto: the nav is already drawn this run
            state.pop("fresh", None)
            finish_setup(profile)


def profile_page():
    profile, v, changes = state.profile, state.profile_version, []
    st.title(t("Profile"))
    st.caption(t("Everything in your resume and letters comes from here. Nothing else is added."))
    steps = profile_steps(profile)
    done = sum(ok for _, ok in steps)
    st.progress(done / len(steps), text=f"Profile {done} of {len(steps)} done")
    if done < len(steps):
        st.caption(t("Still to fill in: ") + ", ".join(t(name) for name, ok in steps if not ok))
    upload_box(profile)
    basics, background, skills, stories, window_tab = st.tabs([t(x) for x in ("Contact", "Education & experience", "Skills", "Stories", "Internship window")])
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
    st.caption(t("Your changes save when you press Save profile or go to another page."))
    if st.button(t("Save profile"), type="primary"):
        save_profile(profile)
        st.success(t("Saved."))


def make_pack(profile, job):
    if db.packs_today(state.db, state.user.id) >= db.PACK_LIMIT_PER_DAY:
        st.warning(t("You've made {n} packs today. Come back tomorrow.").format(n=db.PACK_LIMIT_PER_DAY))
        return False
    others = sorted({p["company"] for p in my_packs()} | {j["company"] for j in job_list()})
    cut, trimmed = [], []
    try:
        with st.status(t("Making your pack. This usually takes under a minute, and up to 3 when Gemini is busy."), expanded=True) as progress:
            pack, problems = build_pack(profile, job, others, llm=LLM, step=st.write, cut=cut)
            st.write(t("Fitting your resume on one page"))
            pack = trim_to_one_page(pack, lambda p: resume_pdf(profile, p)[1], trimmed)
            files = {"resume.pdf": resume_pdf(profile, pack)[0], "resume.docx": resume_docx(profile, pack),
                     "letter.pdf": letter_pdf(profile, job, pack), "letter.docx": letter_docx(profile, job, pack),
                     "pack.json": json.dumps({"pack": pack, "job": job}).encode()}
            st.write(t("Saving your files"))
            saved = db.save_pack(state.db, state.user.id, {"company": job["company"], "role": job["role"], "link": job.get("link", ""), "problems": problems}, files)
            state.pop("packs", None)
            progress.update(label="Saved, with things to fix" if problems else "Your pack is ready", state="complete", expanded=False)
    except LLMError as error:
        db.log_event(state.db, "llm_error", str(error)[:200])
        st.error(f"{error}" + t(" Nothing was saved, and this didn't count towards today's limit."))
        return False
    except Exception as error:
        db.log_event(state.db, "pack_error", type(error).__name__)
        st.error(t("Something went wrong making this pack. Please try again in a minute."))
        return False
    if problems:
        db.log_event(state.db, "checker", f"{len(problems)} problems")  # counts only: problems quote the student's text
    state.fresh = {"id": saved["id"], "company": job["company"], "role": job["role"], "letter": pack["letter"], "problems": problems, "cut": cut, "trimmed": trimmed,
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
            st.warning(t("Saved, but please fix these before you use it (Review pack, then Edit):") + "\n" + bullet_list(fresh["problems"]))
        else:
            st.success(t("Your pack is ready. Review it once against your profile before you send it."))
        if fresh["cut"]:
            st.info(t("Left out because they couldn't be traced to your profile:") + "\n" + bullet_list(fresh["cut"]))
        if fresh["trimmed"]:
            st.info(t("Left out to fit your resume on one page:") + "\n" + bullet_list(fresh["trimmed"]))
        download_row(profile, fresh["company"], fresh["files"], "fresh")
        with st.expander(t("Cover letter as plain text, for online application forms")):
            st.code("\n\n".join(fresh["letter"]), language=None, wrap_lines=True)
        row = st.container(horizontal=True)
        row.button(t("Review pack"), on_click=review_fresh, key="open_fresh", type="primary", help=t("Check the highlighted lines, edit, and download."))
        row.button(t("Close"), on_click=close_fresh, key="close_fresh", type="tertiary")


def review_fresh():
    """Button callback: open the pack just made in Applications."""
    state.page, state.view = "Applications", ("pack", state.pop("fresh")["id"])


def fit_box(profile, job, clicked):
    """The requirement checklist for one job: worked out on click, then kept for the session (one Gemini call per job and profile)."""
    key = json.dumps([job.get("company"), job.get("role"), job.get("posting_text"), profile], sort_keys=True)
    fits = state.setdefault("fits", {})
    if clicked and key not in fits:
        try:
            with st.spinner(t("Reading what the posting asks for...")):
                fits[key] = check_fit(profile, job, llm=LLM)
        except LLMError as error:
            st.error(str(error))
    fit = fits.get(key)
    if fit is None:
        return
    with st.container(border=True):
        if not fit:
            st.write(t("Couldn't find any requirements in this posting."))
            return
        covered, missing = sum(bool(r["covered_by"]) for r in fit), sum(r["must"] and not r["covered_by"] for r in fit)
        st.markdown("**" + t("Your profile covers {covered} of {total}.").format(covered=covered, total=len(fit))
                    + (t(" Must-haves missing: {n}.").format(n=missing) if missing else "") + "**")
        for row in fit:
            need = t("must-have") if row["must"] else t("nice to have")
            found = t("covered by {items}").format(items="; ".join(row["covered_by"])) if row["covered_by"] else t("not in your profile")
            st.markdown(f"{':material/check_circle:' if row['covered_by'] else ':material/cancel:'} **{row['requirement']}** ({need}): {found}")
        st.caption(t("Missing items stay out of your pack: it only uses what's in your profile. If you do have one, add it to your Profile first."))


def internships_page(profile):
    st.title(t("Internships"))
    if not (profile.get("contact") or {}).get("name"):
        empty_state("person", t("Start with your profile"), t("Your resumes and letters are written only from your profile, so fill it in first. "
                    "Uploading your current resume does most of it for you."), t("Go to Profile"), "Profile", "internships")
        return
    st.caption(t("Pick an internship and get a pack: a resume and cover letter written for that one job, only from your profile."))
    panel = st.container()  # filled last, so a pack made further down this page shows here straight away
    picks = recommend(job_list(), profile, date.today())
    made = {(p["company"], p["role"]) for p in my_packs()}
    if picks:
        recommended, own = st.tabs([t("Recommended · {n}").format(n=len(picks)), t("Paste my own")])
    else:
        empty_state("work", t("New internships arrive every week"), t("None are listed right now. Paste any job ad you find, from LinkedIn, "
                    "JobStreet or a company site, and you get a pack for it all the same."), t("Go to Home"), "Home", "nojobs")
        recommended, own = None, st.container()
    if picks:
        grouped = [(name, job) for name, jobs in by_region(picks, (profile.get("window") or {}).get("locations", "")) for job in jobs]
        with recommended:
            search = st.text_input(t("Search"), placeholder=t("Search a company or role"), label_visibility="collapsed", key="jobsearch")
            states = [name for name, _ in by_region(picks, (profile.get("window") or {}).get("locations", ""))]
            kinds = sorted({job_kind(j) for j in picks}, key=lambda k: (k == "Other", k))
            state_pick = st.pills(t("State"), states, key=f"jobstate{state.get('language', '')}", label_visibility="collapsed", format_func=t)
            kind_pick = st.pills(t("Kind"), kinds, key=f"jobkind{state.get('language', '')}", label_visibility="collapsed", format_func=t)
        shown = [(i, name, job) for i, (name, job) in enumerate(grouped)
                 if (not state_pick or name == state_pick) and (not kind_pick or job_kind(job) == kind_pick)
                 and (not search or search.casefold() in f"{job['company']} {job['role']}".casefold())]
        if not shown:
            recommended.write(t("No internships match. Clear a filter or the search to see more."))
        for name in dict.fromkeys(n for _, n, _ in shown):  # a heading per state, its cards in a two-column grid
            group = [(i, job) for i, n, job in shown if n == name]
            recommended.subheader((t("{name} · 1 internship") if len(group) == 1 else t("{name} · {n} internships")).format(name=t(name), n=len(group)), divider="gray")
            columns = recommended.columns(2)
            for slot, (i, job) in enumerate(group):
                done = (job["company"], job["role"]) in made
                with columns[slot % 2].container(border=True, key=f"jobcard{i}"):
                    st.html(job_card_head(job, done) + job_card_body(job))
                    # one quiet button per card: the lime "Make my pack" lives on the job page, so a list of 30 isn't 30 lime buttons
                    st.button(t("View details"), on_click=open_job, args=(job,), key=f"view{i}", type="tertiary", icon=":material/arrow_forward:")
    with own:
        with st.form("own"):
            job = {"company": st.text_input(t("Company")), "role": st.text_input(t("Role (exact title)")), "link": st.text_input(t("Link (optional)")),
                   "address": st.text_input(t("Office address (optional)")), "posting_text": st.text_area(t("Paste the job description"))}
            st.caption(t("Paste the full job ad: the letter uses what the team does."))
            row = st.container(horizontal=True)
            make, check = row.form_submit_button(t("Make my pack"), type="primary"), row.form_submit_button(t("Check my fit"))
        if (make or check) and not (job["company"] and job["role"] and job["posting_text"]):
            st.error(t("Company, role and job description are needed."))
        elif job["posting_text"]:
            fit_box(profile, job, check)
            if make:
                make_pack(profile, job)
    with panel:
        fresh_pack(profile)


def open_job(job):
    """Button callback: show one internship on its own page."""
    state.page, state.view = "Internships", ("job", db.job_key(job))


def job_page(profile, job):
    """One internship, one place: what it is, whether you fit, your pack for it, and the ad."""
    packs = [p for p in my_packs() if (p["company"], p["role"]) == (job["company"], job["role"])]
    st.button(t("Back to internships"), on_click=close_view, type="tertiary", icon=":material/arrow_back:", key="jobback")
    with st.container(border=True, key="jobhead"):
        st.html(job_card_head(job, bool(packs)) + job_card_body(job))
    panel = st.container()  # a pack made below shows here straight away
    if packs:
        latest = packs[0]
        st.html(f"<p class='jom-meta-line'>Your pack for this job · {status_tag(latest['status'])}"
                f"<span class='jom-meta'>{t('made')} {html.escape(latest['created_at'][:10])}</span></p>")
    row = st.container(horizontal=True, key="jobactions")
    if packs:
        row.button(t("Review my pack"), on_click=open_view, args=("pack", packs[0]["id"]), type="primary", key="jobreview")
        make = row.button(t("Make another pack"), key="jobmake")
    else:
        make = row.button(t("Make my pack"), type="primary", key="jobmake")
    check = row.button(t("Check my fit"), key="jobfit")
    st.caption(t("Check my fit first: it shows which of the job's requirements your profile covers, before you spend a pack."))
    fit_box(profile, job, check)
    if make:
        make_pack(profile, {k: job[k] for k in ("company", "role", "link", "posting_text")} | {"address": job["location"]})
    with panel:
        fresh_pack(profile)
    st.subheader(t("About the internship"))
    job_details(job, "page")


def applications_page(profile):
    """Every pack and where it stands: a list to work through, or a table to edit in bulk."""
    st.title(t("Applications"))
    packs = my_packs()
    if not packs:
        empty_state("folder_open", t("Your applications will live here"), t("Each internship you pick gets its own resume and cover letter, "
                    "checked against your profile. Mark it Applied when you send it, and the app reminds you to follow up after 14 days."),
                    t("Find an internship"), "Internships", "packs")
        return
    today = date.today()
    rows = tracker_rows(packs, today)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    need_you = sum(bool(r["next"]) for r in rows)
    st.caption((t("1 thing needs you.") if need_you == 1 else t("{n} things need you.").format(n=need_you)) if need_you else t("Nothing needs you right now."))
    biggest = max(counts.values()) or 1
    st.html('<div class="jom-funnel">' + "".join(
        f'<div class="jom-funnel-row"><span>{t(s)}</span><div class="jom-funnel-track"><div class="jom-funnel-bar jom-funnel-bar--{s.lower()}" '
        f'style="width:{max(4, round(100 * n / biggest)) if n else 0}%"></div></div><b>{n}</b></div>' for s, n in counts.items()) + "</div>")
    shape = st.segmented_control(t("View"), ["List", "Table"], default="List", key=f"appsview{state.get('language', '')}", label_visibility="collapsed", format_func=t)
    if shape == "Table":
        tracker_table(packs, rows, today)
        return
    domains = {j["company"]: j.get("domain") for j in job_list()}
    for pack, row in zip(packs, rows):
        with st.container(border=True, key=f"appcard{pack['id']}"):
            left, right = st.columns([4, 1], vertical_alignment="center")
            head = job_card_head({"company": pack["company"], "role": pack["role"], "location": f"made {pack['created_at'][:10]}",
                                  "date_found": "1900-01-01", "domain": domains.get(pack["company"])})
            nxt = f"<span class='jom-next'>{html.escape(row['next'])}</span>" if row["next"] else ""
            fixes = "<span class='jom-next'>needs fixes</span>" if pack.get("problems") else ""
            left.html(head + f"<div class='jom-app-status'>{status_tag(pack['status'])}{nxt}{fixes}</div>")
            right.button(t("Review"), on_click=open_view, args=("pack", pack["id"]), key=f"review{pack['id']}", width="stretch")


def tracker_table(packs, rows, today):
    """Applications as one editable table, for changing many statuses and dates at once."""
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
        if st.button(t("Save changes"), type="primary"):
            for pack_id, fields in changes.items():
                db.update_pack(state.db, pack_id, **fields)
            state.pop("packs", None)
            state.tracker_v = state.get("tracker_v", 0) + 1  # a fresh editor shows the saved rows
            st.rerun()
    st.download_button(t("Download as Excel"), tracker_xlsx(packs), file_name="jom_intern_tracker.xlsx", on_click="ignore")


def pack_page(profile, row):
    """One pack, full page: status, downloads, and review, real PDF, edit and answers."""
    st.button(t("Back to applications"), on_click=close_view, type="tertiary", icon=":material/arrow_back:", key="packback")
    st.title(row["role"])
    st.html(f"<p class='jom-meta-line'><b>{html.escape(row['company'])}</b> · {status_tag(row['status'])}"
            f"<span class='jom-meta'>{t('made')} {html.escape(row['created_at'][:10])}</span></p>")
    for problem in row.get("problems") or []:
        st.warning(problem)
    files = row.get("files") or {}
    with st.container(border=True, key="packbar"):
        left, mid, button = st.columns([1, 2, 1], vertical_alignment="bottom")
        status = left.selectbox(t("Status"), STATUSES, STATUSES.index(row["status"]) if row["status"] in STATUSES else 0, key=f"s{row['id']}{state.get('language', '')}", format_func=t)
        notes = mid.text_input(t("Notes"), row.get("notes") or "", key=f"n{row['id']}")
        if button.button(t("Save status"), key=f"save{row['id']}", width="stretch"):
            changes = tracker_changes([row], [tracker_rows([row], date.today())[0] | {"status": status, "notes": notes}], date.today())
            if changes:  # same rule as the table: marking it Applied fills in the date
                db.update_pack(state.db, row["id"], **changes[row["id"]])
            state.pop("packs", None)
            st.rerun()
    key = f"bytes{row['id']}"
    if key not in state and files:  # fetched once per session; Save edits clears it
        state[key] = {name: db.download(state.db, files[name]) for name in FILE_LABELS if name in files}
    if state.get(key):
        download_row(profile, row["company"], state[key], row["id"])
    if "pack.json" in files:
        pack_view(row, profile)


def pack_view(row, profile):
    """The pack's tabs: review with a line-by-line checklist, the real PDFs, the editor, and draft answers."""
    key = f"pk{row['id']}"
    if key not in state:  # downloaded once per session; edits live here until saved
        saved = json.loads(db.download(state.db, row["files"]["pack.json"]))
        state[key] = {"pack": saved["pack"], "job": saved["job"], "v": 0,
                      "items": {s: copy.deepcopy(saved["pack"]["resume"].get(s) or []) for s in ("experience", "projects", "leadership")}}
    data = state[key]
    preview, real, edit, answers = st.tabs([t(x) for x in ("Review", "Real PDF", "Edit", "Answers")], key=f"tabs{row['id']}")
    with edit:  # drawn first so the preview shows this run's edits
        edit_pack(row, profile, data)
    with answers:
        answers_tab(row, profile, data)
    pack, job = data["pack"], data["job"]
    trimmed = []  # what the downloaded resume will leave out to fit one page, exactly as Save edits does it
    fitted = trim_to_one_page(copy.deepcopy(pack), lambda p: resume_pdf(profile, p)[1], trimmed)
    with real:
        st.caption(t("The files exactly as they'll download, built from your current edits. On a phone, scroll sideways or download the file."))
        which = st.segmented_control(t("Show"), ["Resume", "Cover letter"], default="Resume", key=f"pdfw{row['id']}{state.get('language', '')}", label_visibility="collapsed", format_func=t)
        # one at a time, full width: side by side, each page was cropped
        st.pdf(letter_pdf(profile, job, fitted) if which == "Cover letter" else resume_pdf(profile, fitted)[0], height=820, key=f"pdf{row['id']}")
    with preview:
        words = len(" ".join(pack["letter"]).split())
        fit_note = ("Your resume fits on one page." if not trimmed else
                    "To fit your resume on one page, these will be left out of the download:\n" + bullet_list(trimmed))
        (st.success if not trimmed else st.info)(fit_note + f"\n\nCover letter: {words} of {LETTER_MAX_WORDS} words.")
        marked = lines_to_check(pack, profile)
        sheets, checklist = st.columns([3, 2], gap="large")
        with sheets:
            st.html(resume_html(profile, pack, marked))
            st.html(letter_html(profile, job, pack, marked))
        with checklist, st.container(border=True, key="checklist"):
            # the "read every line" promise as something to do: each highlighted line ticked off against the profile
            lines = sorted(marked)
            ticked = sum(bool(state.get(f"chk{row['id']}{hashlib.sha1(line.encode()).hexdigest()[:10]}")) for line in lines)
            st.markdown("**" + t("Lines to check · {done} of {total}").format(done=ticked, total=len(lines)) + "**")
            st.caption(t("The AI reworded these or they state a fact. Tick each one once you've read it against your profile. "
                        "If one is wrong, fix it in Edit."))
            if lines:
                st.progress(ticked / len(lines))
            for line in lines:
                st.checkbox(line, key=f"chk{row['id']}{hashlib.sha1(line.encode()).hexdigest()[:10]}")
            if lines and ticked == len(lines):
                st.success(t("All checked. Download your files above when you're ready to apply."))
        with st.expander(t("Cover letter as plain text, for online application forms")):
            st.code("\n\n".join(pack["letter"]), language=None, wrap_lines=True)


def answers_tab(row, profile, data):
    """Draft answers to the questions most forms ask, on request (one Gemini call), then edit and save them with the pack."""
    pack, job, v, rid = data["pack"], data["job"], data["v"], row["id"]
    st.caption(t("Most application forms ask why this company and why you. Draft answers here from your profile, then edit them and paste them into the form."))
    extra = st.text_input(t("Another question from the form (optional)"), key=f"q{rid}", placeholder=t("e.g. What do you hope to learn in this internship?"))
    if st.button(t("Draft again") if pack.get("answers") else t("Draft my answers"), key=f"da{rid}{v}", type="secondary" if pack.get("answers") else "primary"):
        try:
            with st.spinner(t("Writing your answers...")):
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
    if st.button(t("Save answers"), key=f"sa{rid}{v}"):
        state.db.storage.from_("packs").upload(row["files"]["pack.json"], json.dumps({"pack": pack, "job": job}).encode(), {"upsert": "true"})
        st.success(t("Saved with this pack."))


def edit_pack(row, profile, data):
    pack, job, v, rid = data["pack"], data["job"], data["v"], row["id"]
    resume = pack["resume"]
    main, side = st.columns([3, 2], gap="large")
    rewrite = None
    with side:
        st.markdown(t("**Job ad**"))
        st.write(job.get("posting_text") or t("No job ad was saved with this pack."))
        if job.get("link"):
            st.link_button(t("Open posting"), job["link"])
    with main:
        resume["summary"] = st.text_area(t("Resume summary"), resume.get("summary", ""), key=f"rs{rid}{v}")
        resume["skills"] = [s for s in st.text_area(t("Resume skills, one group per line"), "\n".join(resume.get("skills", [])), key=f"rk{rid}{v}").splitlines() if s.strip()]
        for section, label in (("experience", "Experience"), ("projects", "Projects"), ("leadership", "Leadership & activities")):
            items = data["items"][section]
            if not items:
                continue
            order = st.multiselect(t("{section} on the resume, in order").format(section=t(label)), list(range(len(items))), default=list(range(len(items))),
                                   format_func=lambda i, items=items: items[i].get("title", ""), key=f"ord{section}{rid}{v}",
                                   help=t("Remove an entry to leave it out. Remove it and add it back to move it to the end."))
            for i in order:
                items[i]["bullets"] = [b for b in st.text_area(t("{title}: bullets, one per line").format(title=items[i].get("title", "")), "\n".join(items[i].get("bullets", [])),
                                                                key=f"b{section}{i}{rid}{v}").splitlines() if b.strip()]
            resume[section] = [items[i] for i in order]
        st.markdown(t("**Cover letter**"))
        for i, paragraph in enumerate(pack["letter"]):
            pack["letter"][i] = st.text_area(t("Paragraph {n}").format(n=i + 1), paragraph, key=f"lp{i}{rid}{v}", height=120)
            ask, go = st.columns([3, 1], vertical_alignment="bottom")
            how = ask.text_input(t("How should it change? (optional)"), key=f"how{i}{rid}{v}", placeholder=t("e.g. shorter, or mention my RAG project"))
            if go.button(t("Rewrite"), key=f"rw{i}{rid}{v}"):
                rewrite = (i, how)
    if rewrite:
        i, how = rewrite
        try:
            with st.spinner(t("Rewriting the paragraph...")):
                pack["letter"][i] = rewrite_paragraph(pack["letter"][i], profile, job, how, llm=LLM)
            data["v"] += 1
            st.rerun()
        except LLMError as error:
            st.error(str(error))
    pack["letter"] = [p for p in pack["letter"] if p.strip()]
    problems = check_pack(pack, profile, job, [])
    for problem in problems:
        st.warning(problem)
    if st.checkbox(t("I've checked this and it's true"), key=f"ok{rid}{v}") and st.button(t("Save edits"), key=f"sl{rid}{v}", type="primary"):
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
        st.success(t("Saved. Your downloads now have these edits."))
        if trimmed:
            st.info(t("Left out of the downloaded resume to fit one page:") + "\n" + bullet_list(trimmed))


def account_page():
    st.button(t("Back"), on_click=close_view, type="tertiary", icon=":material/arrow_back:", key="accountback")
    st.title(t("My account"))
    st.caption(t("Signed in as {email}").format(email=state.user.email))
    st.markdown(privacy_text(account=True))
    st.subheader(t("Delete my data"))
    if st.text_input(t("Type DELETE to remove your profile, packs, files and account")) == "DELETE" and st.button(t("Delete everything")):
        try:
            db.delete_my_data(state.db, db.service_client(), state.user.id)
        except Exception as error:
            db.log_event(state.db, "delete_error", type(error).__name__)
            st.error(t("Couldn't finish deleting. Please try again, or ask Sanad to remove your account."))
            return
        log_out()
        st.rerun()


def admin_page():
    st.title(t("Admin"))
    admin = db.service_client()
    accounts = db.admin_accounts(admin)
    stats = db.admin_stats(admin)
    st.html(f'''<div class="jom-cells">
      <div class="jom-cell"><b>{len(accounts) - 1} of 10</b><span>students signed up</span></div>
      <div class="jom-cell"><b>{sum(row["packs"] for row in stats["usage"])}</b><span>packs made</span></div>
      <div class="jom-cell"><b>{len(stats["events"])}</b><span>recent errors and checker failures</span></div>
    </div>''')
    st.subheader(t("How far students get"))
    st.caption(t("Each student counted once, at every step they've reached. The biggest drop between two steps is where to improve next."))
    funnel = db.admin_funnel(admin, accounts)
    top = max(n for _, n in funnel) or 1
    st.html('<div class="jom-funnel jom-funnel--wide">' + "".join(
        f'<div class="jom-funnel-row"><span>{label}</span><div class="jom-funnel-track"><div class="jom-funnel-bar jom-funnel-bar--applied" '
        f'style="width:{max(4, round(100 * n / top)) if n else 0}%"></div></div><b>{n}</b></div>' for label, n in funnel) + "</div>")
    for account in accounts:
        left, right = st.columns([4, 1])
        left.write(f"{account['email']} (joined {account['created_at']})")
        if not is_admin(account["email"]) and right.checkbox(t("Delete"), key=f"del{account['id']}") and right.button(t("Confirm"), key=f"conf{account['id']}", type="primary"):
            try:
                db.admin_delete_account(admin, account["id"])
                st.rerun()
            except Exception as error:
                st.error(f"Couldn't delete that account: {type(error).__name__}. Try again.")
    st.subheader(t("Packs per student per day"))
    if stats["usage"]:
        st.dataframe(stats["usage"], width="stretch")
    else:
        st.write(t("No packs made yet."))
    st.subheader(t("Recent errors and checker failures"))
    if stats["events"]:
        st.dataframe(stats["events"], width="stretch")
    else:
        st.write(t("No errors or checker failures yet."))
    st.subheader(t("Weekly job list"))
    st.caption(t("Claude adds each week's list with upload_jobs.py. Use this only as a backup."))
    upload = st.file_uploader(t("Upload `jobs_export.csv`"), type="csv")
    if upload and st.button(t("Add to job list")):
        try:
            rows = load_jobs(upload.getvalue())
            added, removed = db.add_jobs(admin, rows, MAX_AGE_DAYS)
            state.pop("jobs_at", None)
            st.success(f"Added {added} new jobs ({len(rows) - added} were already listed). Removed {removed} older than {MAX_AGE_DAYS} days.")
        except ValueError as error:
            st.error(str(error))


ICONS = {"Home": "home", "Internships": "work", "Applications": "folder_open", "Profile": "person", "Admin": "admin_panel_settings"}


def nav_changed():
    """Any nav click closes a job or pack view. Leaving the profile page: draw it once more, so what was just typed
    reaches the working copy, then save and move on."""
    state.pop("view", None)
    if state.get("shown_page") == "Profile" and state.page != "Profile":
        state.next_page, state.page = state.page, "Profile"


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
    pages = ["Home", "Internships", "Applications", "Profile"] + (["Admin"] if is_admin(state.user.email) else [])
    if "page" not in state:  # first page after logging in: a new student sets up their profile; everyone else starts at Home
        state.page = "Profile" if needs_setup(state.profile) else "Home"
    try:  # the refresh token rotates; keep the browser's copy current so a reload logs straight back in
        token = db.session_token(state.db)
    except Exception:
        token = None
    if token and state.get("remember_until") and token != state.get("saved_token"):
        remember.write(token, state.remember_until)
        state.saved_token = token
    with st.container(key="topbar", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center", wrap=False):
        st.html('<p class="jom-brand">Jom Intern!</p>', width="content")
        first = ((profile.get("contact") or {}).get("name") or "Account").split(" ")[0]
        with st.popover(first, icon=":material/account_circle:", key="accountmenu"):
            st.caption(state.user.email)
            language_switch("lang_menu")
            st.button(t("My account and data"), on_click=open_view, args=("account", None), key="openaccount", icon=":material/manage_accounts:", width="stretch")
            if st.button(t("Log out"), key="logout", icon=":material/logout:", width="stretch"):
                db.sign_out(state.db)
                log_out()
                st.rerun()
    if "goto" in state:
        state.page = state.pop("goto")
    page = st.container(key="nav").radio(t("Go to"), pages, key="page", horizontal=True, width="stretch", label_visibility="collapsed",
                                         format_func=lambda p: f":material/{ICONS[p]}: {t(p)}", on_change=nav_changed)
    state.shown_page = page
    if state.pop("profile_saved_note", False):
        st.toast(t("Saved your profile changes."))

    view = state.get("view")
    if (page, view) != state.get("shown_place"):  # a new page or a newly opened job or pack starts at the top, not where the list was scrolled
        state.shown_place = (page, view)
        state.moves = state.get("moves", 0) + 1  # a different script each time, or Streamlit reuses the element and the script doesn't run again
        st.html(f"<script>/* {state.moves} */ setTimeout(() => {{ for (const el of [document.querySelector('[data-testid=\"stMain\"]'), document.scrollingElement]) "
                "el && el.scrollTo({top: 0}); }, 60);</script>", unsafe_allow_javascript=True, width="content")
    if view and view[0] == "account":
        account_page()
    elif view and view[0] == "job" and (job := next((j for j in job_list() if db.job_key(j) == view[1]), None)):
        job_page(profile, job)
    elif view and view[0] == "pack" and (row := next((p for p in my_packs() if p["id"] == view[1]), None)):
        pack_page(profile, row)
    elif page == "Profile":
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
    elif page == "Applications":
        applications_page(profile)
    else:
        admin_page()


try:
    main()
except db.DB_ERRORS:  # usually the free database pausing after a quiet week, or waking up
    st.error(t("Jom Intern! can't reach its database right now. It may be waking up after a quiet spell. "
             "Please try again in a minute, and tell Sanad if it keeps happening."))
    st.button(t("Try again"))
