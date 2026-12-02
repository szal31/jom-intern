"""Word and PDF files for a pack, styled after Sanad's Word templates. No Word needed."""
import html
import io
import re
from datetime import date
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from fpdf import FPDF

from core.profile import full_institution

FONTS = Path(__file__).resolve().parent.parent / "assets" / "fonts"
# Carlito and Tinos have the same letter widths as Calibri and Times New Roman, so the PDFs match the Word files.
# shortcut: neither font has Chinese, Tamil or Arabic letters; bundle a Noto font as a fallback if a student needs them.
BOLD = re.compile(r"\*\*(.+?)\*\*")


def availability(profile: dict) -> str:
    window = profile.get("window") or {}
    if not (window.get("start") and window.get("end")):
        return ""
    weeks = f"{window['weeks']}-week " if window.get("weeks") else ""
    return f"Available for a {weeks}internship, {window['start'].strip().title()} to {window['end'].strip().title()}."


def _contact_line(profile: dict) -> str:
    contact = profile.get("contact") or {}
    keys = ("location", "phone", "email", "linkedin", "github")
    return " | ".join(contact[k] for k in keys if contact.get(k))


def _resume_blocks(profile: dict, pack: dict) -> list[tuple[str, object]]:
    """The resume as (kind, content) blocks shared by Word, PDF and the on-screen sheet."""
    resume = pack["resume"]
    summary = " ".join(p for p in (resume.get("summary", ""), availability(profile)) if p)
    blocks = [("name", (profile.get("contact") or {}).get("name", "")), ("contact", _contact_line(profile)), ("text", summary)]
    if profile.get("education"):
        blocks.append(("heading", "EDUCATION"))
    for e in profile.get("education", []):
        blocks.append(("entry", (full_institution(e.get("institution", "")), e.get("dates", ""))))
        degree = " | ".join(x for x in (e.get("qualification"), e.get("grade")) if x)
        if degree:
            blocks.append(("subtitle", degree))
    sections = [("EXPERIENCE", resume.get("experience", [])), ("SKILLS", resume.get("skills", [])),
                ("PROJECTS", resume.get("projects", [])), ("LEADERSHIP & ACTIVITIES", resume.get("leadership", []))]
    for heading, items in sections:
        if not items:
            continue
        blocks.append(("heading", heading))
        for item in items:
            if isinstance(item, str):
                blocks.append(("skill" if heading == "SKILLS" else "text", item))
            else:
                blocks.append(("entry", (item.get("title", ""), item.get("dates", ""))))
                blocks += [("bullet", b) for b in item.get("bullets", []) if b]
    blocks += [("heading", "REFERENCES"), ("text", "References available upon request.")]
    return blocks


def _skill_markup(text: str) -> str:
    """'Label: items' becomes '**Label:** items' so the label prints bold."""
    label, sep, rest = text.partition(":")
    return f"**{label}:**{rest}" if sep and label.strip() and "**" not in text else text


def _letter_lines(profile: dict, job: dict, pack: dict) -> list[str]:
    contact = profile.get("contact") or {}
    today = date.today()
    header = [contact.get("name", ""), contact.get("location", ""), contact.get("phone", ""), contact.get("email", ""), "",
              f"{today.day} {today:%B %Y}", "", "Hiring Manager", job.get("company", ""), job.get("address", ""), "", "Dear Hiring Manager,", ""]
    body = []
    for paragraph in pack["letter"]:
        body += [paragraph, ""]
    return [line for line in header if line is not None] + body + ["Sincerely,", "", contact.get("name", "")]


def _letter_bold(lines: list[str]) -> set[int]:
    """Name, date, greeting and signature, as in Sanad's letter template."""
    return {0, 5, 11, len(lines) - 1}


# ---------- Word ----------

def _new_document(font: str, size: float, margin_mm: float) -> docx.Document:
    document = docx.Document()
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(margin_mm)
    section.top_margin = section.bottom_margin = Mm(12 if margin_mm < 20 else 20)
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = font, Pt(size)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), font)
    normal.paragraph_format.space_after = Pt(0)
    return document


def _runs(paragraph, text: str, italic: bool = False):
    """Add text to a paragraph, making **segments** bold."""
    for i, part in enumerate(BOLD.split(text)):
        if part:
            run = paragraph.add_run(part)
            run.bold = i % 2 == 1 or None
            run.italic = italic or None


def _rule_below(paragraph):
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", "000000")):
        bottom.set(qn(f"w:{key}"), value)
    border.append(bottom)
    paragraph._p.get_or_add_pPr().append(border)


def resume_docx(profile: dict, pack: dict) -> bytes:
    document = _new_document("Calibri", 10, 15)
    right_edge = Mm(180)
    for kind, content in _resume_blocks(profile, pack):
        if kind == "name":
            p = document.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(content.upper())
            run.bold, run.font.size = True, Pt(16)
        elif kind == "contact":
            p = document.add_paragraph(content)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "heading":
            p = document.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run(content)
            run.bold, run.font.size = True, Pt(11)
            _rule_below(p)
        elif kind == "entry":
            p = document.add_paragraph()
            p.paragraph_format.tab_stops.add_tab_stop(right_edge, WD_TAB_ALIGNMENT.RIGHT)
            p.add_run(content[0]).bold = True
            p.add_run(f"\t{content[1]}")
        elif kind == "subtitle":
            _runs(document.add_paragraph(), content, italic=True)
        elif kind == "bullet":
            _runs(document.add_paragraph(style="List Bullet"), content)
        elif kind == "skill":
            _runs(document.add_paragraph(), _skill_markup(content))
        elif content:
            _runs(document.add_paragraph(), content)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def letter_docx(profile: dict, job: dict, pack: dict) -> bytes:
    document = _new_document("Times New Roman", 11, 22)
    lines = _letter_lines(profile, job, pack)
    bold = _letter_bold(lines)
    for i, line in enumerate(lines):
        p = document.add_paragraph()
        p.add_run(line).bold = i in bold or None
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# ---------- PDF ----------

def _pdf(family: str, styles: str) -> FPDF:
    pdf = FPDF(format="A4")
    for style in styles:
        suffix = {"": "Regular", "B": "Bold", "I": "Italic"}[style]
        pdf.add_font(family, style, str(FONTS / f"{family}-{suffix}.ttf"))
    pdf.MARKDOWN_ITALICS_MARKER = pdf.MARKDOWN_UNDERLINE_MARKER = "\x00"  # only **bold** is markup; "--" in a student's text stays as typed
    return pdf


def resume_pdf(profile: dict, pack: dict) -> tuple[bytes, int]:
    pdf = _pdf("Carlito", ("", "B", "I"))
    pdf.set_margins(15, 12, 15)
    pdf.set_auto_page_break(True, margin=12)
    pdf.add_page()
    width, line = pdf.epw, 4.6
    for kind, content in _resume_blocks(profile, pack):
        if kind == "name":
            pdf.set_font("Carlito", "B", 16)
            pdf.cell(width, 7.5, content.upper(), align="C", new_x="LMARGIN", new_y="NEXT")
        elif kind == "contact":
            pdf.set_font("Carlito", "", 9.5)
            pdf.multi_cell(width, 4.4, content, align="C", new_x="LMARGIN", new_y="NEXT")
        elif kind == "heading":
            pdf.ln(1.8)
            pdf.set_font("Carlito", "B", 11)
            pdf.cell(width, 5.2, content, border="B", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(0.8)
        elif kind == "entry":
            pdf.set_font("Carlito", "", 10)
            date_width = pdf.get_string_width(content[1]) + 3
            if pdf.get_y() + 2 * line > pdf.page_break_trigger:  # start a two-line title on a fresh page rather than split it from its date
                pdf.add_page()
            top = pdf.get_y()
            pdf.set_font("Carlito", "B", 10)  # the title wraps in the space the date leaves, so long titles never run into it
            pdf.multi_cell(width - date_width, line, content[0], align="L", new_x="LMARGIN", new_y="NEXT")
            bottom = pdf.get_y()
            pdf.set_xy(pdf.l_margin + width - date_width, top)
            pdf.set_font("Carlito", "", 10)
            pdf.cell(date_width, line, content[1], align="R")
            pdf.set_xy(pdf.l_margin, bottom)
        elif kind == "subtitle":
            pdf.set_font("Carlito", "I", 10)
            pdf.multi_cell(width, line, content, align="L", new_x="LMARGIN", new_y="NEXT")
        elif kind == "bullet":
            pdf.set_font("Carlito", "", 10)
            pdf.set_x(pdf.l_margin + 2)
            pdf.cell(3.5, line, "•")
            pdf.multi_cell(width - 5.5, line, content, align="L", markdown=True, new_x="LMARGIN", new_y="NEXT")  # wrapped lines hang under the text
        elif content:
            pdf.set_font("Carlito", "", 10)
            text = _skill_markup(content) if kind == "skill" else content
            pdf.multi_cell(width, line, text, align="L", markdown=True, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output()), pdf.page


def letter_pdf(profile: dict, job: dict, pack: dict) -> bytes:
    pdf = _pdf("Tinos", ("", "B"))
    pdf.set_margins(22, 20, 22)
    pdf.add_page()
    lines = _letter_lines(profile, job, pack)
    bold = _letter_bold(lines)
    for i, line in enumerate(lines):
        pdf.set_font("Tinos", "B" if i in bold else "", 11)
        pdf.multi_cell(pdf.epw, 5.5, line, align="L", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


# ---------- On-screen sheets ----------

def _mark(text: str, marked) -> str:
    """Escape text and wrap each line to check in <mark>."""
    safe = html.escape(text or "")
    for line in sorted(marked, key=len, reverse=True):
        escaped = html.escape(line)
        if escaped and escaped in safe:
            safe = safe.replace(escaped, f"<mark>{escaped}</mark>", 1)
    return safe


def resume_html(profile: dict, pack: dict, marked=frozenset()) -> str:
    """An on-screen sheet of the resume, from the same blocks the PDF uses."""
    parts = []
    for kind, content in _resume_blocks(profile, pack):
        if kind == "name":
            parts.append(f"<h4>{html.escape(content)}</h4>")
        elif kind == "contact":
            parts.append(f'<p class="jom-sheet-contact">{html.escape(content)}</p>')
        elif kind == "heading":
            parts.append(f"<h5>{html.escape(content)}</h5>")
        elif kind == "entry":
            parts.append(f'<p class="jom-sheet-entry"><b>{html.escape(content[0])}</b><span>{html.escape(content[1])}</span></p>')
        elif kind == "subtitle":
            parts.append(f"<p><i>{html.escape(content)}</i></p>")
        elif kind == "bullet":
            parts.append(f'<p class="jom-sheet-bullet">{_mark(content, marked)}</p>')
        elif content:
            parts.append(f"<p>{_mark(content, marked)}</p>")
    return f'<div class="jom-sheet">{"".join(parts)}</div>'


def letter_html(profile: dict, job: dict, pack: dict, marked=frozenset()) -> str:
    """An on-screen sheet of the cover letter."""
    lines = "".join(f"<p>{_mark(line, marked)}</p>" if line else '<p class="jom-sheet-gap"></p>' for line in _letter_lines(profile, job, pack))
    return f'<div class="jom-sheet jom-sheet-letter">{lines}</div>'
