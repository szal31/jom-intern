from datetime import date
from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_unconfigured_app_explains_instead_of_crashing(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # away from a real .streamlit/secrets.toml
    for name in ("GEMINI_API_KEY", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY", "ADMIN_EMAIL"):
        monkeypatch.delenv(name, raising=False)
    app = AppTest.from_file(str(Path(__file__).parent.parent / "app.py")).run(timeout=30)
    assert not app.exception
    assert "isn't set up yet" in app.error[0].value


def test_full_flow_with_fakes(monkeypatch):
    """Login, profile, pack and tracker against an in-memory stand-in for Supabase."""
    from tests.fake_db import install_fake_db

    store = install_fake_db(monkeypatch)
    app = AppTest.from_file("../app.py").run(timeout=30)
    assert not app.exception
    app.text_input[0].input("student@example.com")
    app.text_input[1].input("secret123")
    app.button[0].click().run(timeout=30)
    assert not app.exception
    assert "Welcome" in app.title[0].value

    app.checkbox[0].check().run(timeout=30)
    by_label(app.button, "Continue").click().run(timeout=30)
    assert app.title[0].value == "Set up your profile"
    by_label(app.button, "Skip setup").click().run(timeout=30)
    assert app.title[0].value == "Profile"

    by_label(app.text_input, "Name").input("Test Student")
    by_label(app.date_input, "Start date").set_value(date(2027, 3, 15))
    by_label(app.date_input, "End date").set_value(date(2027, 7, 4))
    by_label(app.button, "Save profile").click().run(timeout=30)
    assert store["profiles"]["u1"]["data"]["contact"]["name"] == "Test Student"
    assert store["profiles"]["u1"]["data"]["window"]["start"] == "15 March 2027"

    app.radio(key="page").set_value("Internships").run(timeout=30)
    by_label(app.text_input, "Company").input("Acme Malaysia")
    by_label(app.text_input, "Role (exact title)").input("Data Analyst Intern")
    by_label(app.text_area, "Paste the job description").input("SQL and Power BI reporting.")
    [b for b in app.button if b.label == "Make my pack"][-1].click().run(timeout=60)
    assert not app.exception
    assert len(store["packs"]) == 1
    assert store["files"]["u1/p0/resume.pdf"].startswith(b"%PDF")

    app.radio(key="page").set_value("Applications").run(timeout=30)
    assert not app.exception
    app.button(key="reviewp0").click().run(timeout=30)  # the pack's own page has its downloads
    assert not app.exception
    assert app.get("download_button")


def by_label(widgets, label):
    return next(w for w in widgets if w.label == label)



def test_stylesheet_survives_streamlits_html_sanitiser():
    """st.html drops a style block that contains a literal '<', silently unstyling the whole app."""
    css = (Path(__file__).parent.parent / "assets" / "jom.css").read_text(encoding="utf-8")
    assert "<" not in css
