import time

from streamlit.testing.v1 import AppTest

from core import remember
from core.profile import empty_profile
from tests.fake_db import install_fake_db
from tests.test_checker import PROFILE


def by_label(widgets, label):
    return next(w for w in widgets if w.label == label)


def start(monkeypatch, profile=None, cookie=None):
    store = install_fake_db(monkeypatch)
    if profile is not None:
        store["profiles"]["u1"] = {"data": profile, "consent_at": "now"}
    monkeypatch.setattr(remember, "read", lambda: cookie)
    monkeypatch.setattr(remember, "read_until", lambda: time.time() + 3600 if cookie else None)
    return AppTest.from_file("../app.py").run(timeout=30), store


def log_in(app, keep=False):
    app.text_input[0].input("student@example.com")
    app.text_input[1].input("secret123")
    if keep:
        app.checkbox[0].check()
    app.button[0].click().run(timeout=30)


def html_of(app):
    return " ".join(str(h.proto.body) for h in app.get("html"))


def test_remembered_session_logs_straight_back_in(monkeypatch):
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True), cookie="remembered-token")
    assert not app.exception
    assert app.title[0].value.startswith("Hi ")  # returning students land on Home


def test_stale_cookie_shows_the_login_page_and_clears_it(monkeypatch):
    app, _ = start(monkeypatch, cookie="expired-token")
    assert not app.exception
    assert any(b.label == "Log in" for b in app.button)
    assert "Max-Age=0" in html_of(app)


def test_keep_me_logged_in_writes_the_cookie_only_when_ticked(monkeypatch):
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    assert "jom_session=" not in html_of(app)
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app, keep=True)
    assert "jom_session=fresh-token" in html_of(app)


def test_sign_up_needs_the_invite_code_when_one_is_set(monkeypatch):
    from core import db
    app, _ = start(monkeypatch)
    monkeypatch.setenv("INVITE_CODE", "JOM2027")
    calls = []
    monkeypatch.setattr(db, "sign_up", lambda _db, email, password: calls.append(email) or type("R", (), {"session": None})())
    app.run(timeout=30)
    app.tabs[1].text_input[0].input("friend@example.com")
    app.tabs[1].text_input[1].input("secret123")
    app.tabs[1].text_input[2].input("wrong")
    by_label(app.button, "Create account").click().run(timeout=30)
    assert calls == [] and any("invite code" in e.value for e in app.error)
    app.tabs[1].text_input[2].input("JOM2027")
    by_label(app.button, "Create account").click().run(timeout=30)
    assert calls == ["friend@example.com"]


def test_nav_is_at_the_top_not_in_a_sidebar(monkeypatch):
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    assert not app.sidebar.radio
    assert app.radio(key="page").value == "Home"
    assert any(b.label == "Log out" for b in app.button)


def test_guided_setup_walks_the_steps(monkeypatch):
    app, store = start(monkeypatch, profile=empty_profile())
    log_in(app)
    assert "Step 1 of 3" in app.get("progress")[0].proto.text
    by_label(app.button, "Next").click().run(timeout=30)
    assert "Step 2 of 3" in app.get("progress")[0].proto.text
    by_label(app.text_input, "Name").input("Jane Tan")
    by_label(app.button, "Next").click().run(timeout=30)
    assert store["profiles"]["u1"]["data"]["contact"]["name"] == "Jane Tan"
    assert "Step 3 of 3: Make your first pack" in app.get("progress")[0].proto.text
    by_label(app.button, "Skip for now").click().run(timeout=30)
    assert store["profiles"]["u1"]["data"]["setup_done"] is True
    assert app.title[0].value == "Profile"


def test_making_a_pack_shows_progress_then_preview_and_rewrite(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    assert not app.tabs  # nothing recommended: the paste form shows straight away
    by_label(app.text_input, "Company").input("Acme Malaysia")
    by_label(app.text_input, "Role (exact title)").input("Data Analyst Intern")
    by_label(app.text_area, "Paste the job description").input("SQL reporting.")
    [b for b in app.button if b.label == "Make my pack"][-1].click().run(timeout=60)
    assert not app.exception
    assert app.status[0].label in ("Your pack is ready", "Saved, with things to fix")

    app.radio(key="page").set_value("Applications").run(timeout=30)
    app.button(key="reviewp0").click().run(timeout=30)
    assert not app.exception
    assert html_of(app).count("jom-sheet") >= 2
    assert "Your resume fits on one page." in app.success[0].value and "of 450 words" in app.success[0].value
    app.button(key="rw0p00").click().run(timeout=30)
    assert not app.exception
    assert app.text_area(key="lp0p01").value.startswith("I built a sales report in Power BI")


def test_recommended_tab_shows_when_there_are_jobs(monkeypatch):
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    job = {"company": "Acme", "role": "Data Intern", "link": "", "location": "Kuala Lumpur", "posting_text": "SQL.",
           "date_found": "2026-11-10", "company_type": "1 MNC"}
    monkeypatch.setattr("core.db.load_job_list", lambda _db: [job])
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    assert [t.label for t in app.tabs] == ["Recommended · 1", "Paste my own"]
    assert "Kuala Lumpur · 1 internship" in [h.value for h in app.subheader]


def test_repeat_signup_says_the_email_was_already_sent(monkeypatch):
    """A second click while the first sign-up is still sending hits Supabase's 60-second limit; the account and email already exist."""
    from core import db
    from core.db import friendly_error
    error = Exception("For security purposes, you can only request this after 47 seconds.")
    assert "already sent" in friendly_error(error)
    assert "hour" in friendly_error(Exception("email rate limit exceeded"))
    app, _ = start(monkeypatch)
    monkeypatch.setattr(db, "sign_up", lambda _db, email, password: (_ for _ in ()).throw(error))
    app.tabs[1].text_input[0].input("friend@example.com")
    app.tabs[1].text_input[1].input("secret123")
    by_label(app.button, "Create account").click().run(timeout=30)
    assert any("already sent" in e.value for e in app.error)


def test_unsaved_profile_edits_are_saved_when_leaving_the_page(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    app.radio(key="page").set_value("Profile").run(timeout=30)
    by_label(app.text_input, "Phone").input("019-999 0000")
    app.radio(key="page").set_value("Internships").run(timeout=30)
    assert not app.exception
    assert store["profiles"]["u1"]["data"]["contact"]["phone"] == "019-999 0000"


def test_new_pack_shows_downloads_and_letter_text_where_it_was_made(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    by_label(app.text_input, "Company").input("Acme Malaysia")
    by_label(app.text_input, "Role (exact title)").input("Data Analyst Intern")
    by_label(app.text_area, "Paste the job description").input("SQL reporting.")
    [b for b in app.button if b.label == "Make my pack"][-1].click().run(timeout=60)
    assert not app.exception
    assert app.subheader[0].value == "Acme Malaysia: Data Analyst Intern"
    assert len(app.get("download_button")) == 4
    assert any("Acme Malaysia" in c.value for c in app.code)


def test_database_outage_shows_a_plain_message(monkeypatch):
    import httpx
    from core import db
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    monkeypatch.setattr(db, "load_profile", lambda _db, uid: (_ for _ in ()).throw(httpx.ConnectError("getaddrinfo failed")))
    log_in(app)
    assert not app.exception
    assert "can't reach its database" in app.error[0].value


def test_forgot_password_with_an_emailed_code_logs_the_student_in(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    reset = app.tabs[2]
    by_label(reset.text_input, "Your account's email").input("student@example.com")
    by_label(reset.button, "Email me a code").click().run(timeout=30)
    assert store["emails"] == [("reset", "student@example.com")]
    by_label(app.text_input, "Code from the email").input("000000")
    by_label(app.text_input, "New password (8+ characters)").input("newpass123")
    by_label(app.text_input, "New password again").input("newpass123")
    by_label(app.button, "Set new password").click().run(timeout=30)
    assert "wrong or has expired" in app.error[0].value
    by_label(app.text_input, "Code from the email").input("123456")
    by_label(app.button, "Set new password").click().run(timeout=30)
    assert not app.exception
    assert app.title[0].value.startswith("Hi ")


def test_unconfirmed_email_offers_to_resend(monkeypatch):
    from core import db
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    monkeypatch.setattr(db, "sign_in", lambda _db, e, p: (_ for _ in ()).throw(Exception("Email not confirmed")))
    log_in(app)
    assert "isn't confirmed" in app.error[0].value
    by_label(app.button, "Send the confirmation email again").click().run(timeout=30)
    assert store["emails"] == [("confirm", "student@example.com")]


def test_check_my_fit_shows_the_checklist_once_per_job(monkeypatch):
    import core.fit
    calls = []
    real = core.fit.check_fit
    monkeypatch.setattr(core.fit, "check_fit", lambda *a, **k: calls.append(1) or real(*a, **k))
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    by_label(app.text_input, "Company").input("Acme Malaysia")
    by_label(app.text_input, "Role (exact title)").input("Data Analyst Intern")
    by_label(app.text_area, "Paste the job description").input("Power BI required. Tableau a plus.")
    by_label(app.button, "Check my fit").click().run(timeout=30)
    assert not app.exception
    text = " ".join(m.value for m in app.markdown)
    assert "Your profile covers 1 of 2." in text and "Skills: Analytics: Power BI, Excel" in text and "not in your profile" in text
    by_label(app.button, "Check my fit").click().run(timeout=30)
    assert len(calls) == 1 and not store["packs"]


def test_answers_tab_drafts_why_this_company_and_why_you(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    by_label(app.text_input, "Company").input("Acme Malaysia")
    by_label(app.text_input, "Role (exact title)").input("Data Analyst Intern")
    by_label(app.text_area, "Paste the job description").input("SQL reporting.")
    [b for b in app.button if b.label == "Make my pack"][-1].click().run(timeout=60)
    app.radio(key="page").set_value("Applications").run(timeout=30)
    app.button(key="reviewp0").click().run(timeout=30)
    by_label(app.text_input, "Another question from the form (optional)").input("What do you hope to learn?")
    by_label(app.button, "Draft my answers").click().run(timeout=30)
    assert not app.exception
    labels = [t.label for t in app.text_area]
    assert "Why do you want to work at Acme Malaysia?" in labels and "Why are you a good fit for this role?" in labels
    assert "What do you hope to learn?" in labels


def test_home_shows_figures_and_next_steps(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    assert app.title[0].value == "Hi Jane"
    page = html_of(app)
    assert "packs made" in page and "new internships this week" in page
    assert any("Make your first pack" in m.value for m in app.markdown)
    by_label(app.button, "Open").click().run(timeout=30)
    assert not app.exception


def test_internship_search_narrows_the_cards(monkeypatch):
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    jobs = [{"company": c, "role": r, "link": "", "location": "Kuala Lumpur", "posting_text": "SQL.", "date_found": __import__("datetime").date.today().isoformat(), "company_type": "1 MNC"}
            for c, r in [("Acme", "Data Intern"), ("Beta", "Logistics Intern")]]
    monkeypatch.setattr("core.db.load_job_list", lambda _db: jobs)
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    assert "Kuala Lumpur · 2 internships" in [h.value for h in app.subheader]
    app.text_input(key="jobsearch").input("beta").run(timeout=30)
    assert not app.exception
    assert "Kuala Lumpur · 1 internship" in [h.value for h in app.subheader]


def test_internship_card_shows_logo_summary_and_tidy_lists(monkeypatch):
    import datetime
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    card = {"summary": "Price group insurance quotes.", "facts": {"duration": "Not stated", "work_mode": "On-site"},
            "duties": ["Prepare quotes"], "wants": ["Actuarial degree"]}
    jobs = [{"company": "Allianz", "role": "EB Pricing intern", "link": "", "location": "Kuala Lumpur", "posting_text": "Responsibilities:\nQuote.",
             "date_found": datetime.date.today().isoformat(), "company_type": "1 MNC", "domain": "allianz.com.my", "card": card},
            {"company": "Beta", "role": "Intern", "link": "", "location": "Kuala Lumpur", "posting_text": "Duties:\nHelp.",
             "date_found": datetime.date.today().isoformat(), "company_type": "3 Smaller"}]
    monkeypatch.setattr("core.db.load_job_list", lambda _db: jobs)
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    assert not app.exception
    page = html_of(app)
    assert "favicons?domain=allianz.com.my" in page and "Price group insurance quotes." in page and "On-site" in page
    assert "jom-initial" in page  # Beta has no domain: the initial tile stays
    assert not [b for b in app.button if b.label == "Make my pack" and not b.form_id]  # the list stays quiet: packs are made on the job page
    app.button(key="view0").click().run(timeout=30)  # Allianz's own page
    assert not app.exception
    assert "Prepare quotes" in " ".join(m.value for m in app.markdown) and any(b.label == "Make my pack" for b in app.button)
    app.button(key="jobback").click().run(timeout=30)
    app.button(key="view1").click().run(timeout=30)  # Beta: no summary, so its ad is tidied into paragraphs
    assert "**Duties:**" in " ".join(m.value for m in app.markdown)


def test_setup_ends_with_a_first_pack_and_opens_it(monkeypatch):
    import datetime
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=False, stories=[]))
    jobs = [{"company": "Acme", "role": "Data Intern", "link": "https://a", "location": "Kuala Lumpur", "posting_text": "SQL.",
             "date_found": datetime.date.today().isoformat(), "company_type": "1 MNC"}]
    monkeypatch.setattr("core.db.load_job_list", lambda _db: jobs)
    log_in(app)
    assert app.title[0].value == "Set up your profile"
    by_label(app.button, "Next").click().run(timeout=30)
    by_label(app.button, "Next").click().run(timeout=30)
    by_label(app.button, "Make my first pack").click().run(timeout=60)
    assert not app.exception
    assert len(store["packs"]) == 1 and store["profiles"]["u1"]["data"]["setup_done"] is True
    assert app.title[0].value == "Data Intern"  # straight into reviewing the new pack


def test_review_checklist_counts_ticked_lines(monkeypatch):
    app, store = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    log_in(app)
    app.radio(key="page").set_value("Internships").run(timeout=30)
    by_label(app.text_input, "Company").input("Acme Malaysia")
    by_label(app.text_input, "Role (exact title)").input("Data Analyst Intern")
    by_label(app.text_area, "Paste the job description").input("SQL reporting.")
    [b for b in app.button if b.label == "Make my pack"][-1].click().run(timeout=60)
    app.button(key="open_fresh").click().run(timeout=30)
    boxes = [c for c in app.checkbox if c.key and c.key.startswith("chkp0")]
    assert boxes, "the review tab lists the lines to check"
    for box in boxes:
        box.check()
    app.run(timeout=30)
    assert any("All checked" in s.value for s in app.success)


def test_the_interface_switches_to_bahasa_melayu(monkeypatch):
    app, _ = start(monkeypatch, profile=dict(PROFILE, setup_done=True))
    app.session_state["language"] = "Bahasa Melayu"
    app.run(timeout=30)
    assert any(t.label == "Log masuk" for t in app.tabs)  # the login page follows the choice
    log_in(app)
    assert not app.exception
    assert app.title[0].value == "Hai Jane"
    labels = app.radio(key="page").options  # shown with their formatted (translated) labels
    assert any("Latihan Industri" in label for label in labels) and any("Permohonan" in label for label in labels)
