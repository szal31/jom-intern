# Jom Intern! design

The one design for the app (chosen December 2026). Change this file first if the look should change, then `assets/jom.css` and `.streamlit/config.toml` to match. Colours adapted from Wise's DESIGN.md in VoltAgent/awesome-design-md: bright lime on white, deep forest ink, soft sage neutrals. Shapes from the earlier Loom-based version. No Wise logo, name or font.

## Feel
Fresh, friendly and confident. Flat surfaces, no glass, no gradients, no glow. Lime marks the one thing to do next; forest and near-black carry the text; neutrals are sage-tinted, never cool grey.

## Colour
| Token | Light | Dark | Use |
|---|---|---|---|
| accent (lime) | #9FE870 | #9FE870 | Fills only: primary buttons, the selected nav pill, the preview badge |
| on-accent (forest) | #163300 | #163300 | Text and icons on lime. Never white on lime: it can't be read |
| accent-ink | forest, about #163300 | lime, about #9FE870 | Accent-coloured text: tags, selected tab, figures, focus ring |
| accent-soft | lime at 30% | lime at 30% | Tags, selected tab, figure tiles, the new-pack panel |
| ink | #0E0F0C | #E8EBE6 | Text |
| paper | #FFFFFF | #121410 | Page |
| surface-soft | #E8EBE6 | #1D211B | Secondary surfaces (sage, not grey) |
| hairline | ink at 12% | ink at 12% | Borders |
| Streamlit primary | #163300 | #9FE870 | Checkboxes, progress bars, links |
| applied | #2F6FB0 | | Status pill and bar |
| interview | #C79100 | | Status pill and bar |
| offer | #2EAD4B | | Status pill and bar |

Text on a tint mixes the tint's colour toward the ink, so it reads in both modes.

## Type
Plus Jakarta Sans (Google Fonts) for everything; weights 400, 600 and 700. Sentence case. Headings tracked tight (-0.025em), the login title tighter.

## Shape
- Buttons, nav, tabs, tags: full pill (999px).
- Cards, expanders, forms: 20px.
- Fields: 12px.
- Borders: 1px hairline. Shadows: none, except focus.

## Structure
- Nav: Home, Internships, Applications, Profile (plus Admin for Sanad). My account and the language switch live in the menu under the student's name.
- One job, one place: Internship cards open a job page (summary, Check my fit, the pack, the ad). Each pack opens a full pack page (status, downloads, Review with a tick-list of lines to check, Real PDF, Edit, Answers).
- One lime button per screen: lists use quiet "View details" / "Review" buttons; the lime action lives on the job or pack page.
- Phones: the nav becomes a bottom tab bar, icon over label.
- New students: upload, check details, make a first pack. Stories and the rest come later from Home's next steps.
- Interface text goes through `t()`; Malay lives in `assets/ms.json`. New text needs a Malay entry, or it shows in English.

## Components
- Primary button: lime fill, forest label. At most one per view.
- Secondary button: transparent, accent-ink hairline and label.
- Top nav: soft track; the selected page is a solid lime pill with a forest label, which slides between pages.
- Tabs: grey track; the selected tab is an accent-soft pill with accent text.
- Status pills: tinted per stage (applied, interview, offer), grey for rejected.
- Pack preview sheets stay white paper in both modes, like a document viewer.
- Login: two columns (pitch with three numbered steps, a small resume-preview drawing and a trust line; the sign-in card on a faint accent wash). Stacks on phones.
- Home: greeting, four figure tiles on accent-soft, a "Next steps" card with one Open button per row, three "New this week" cards.
- Internship cards: a 40px accent-soft initial tile, bold role, muted company and place, small tags (MNC/GLC blue, new green, pack made grey). Two per row, grouped under state headings; a pill search box and filter pills above.
- Empty pages: a dashed soft card with an icon heading, one sentence and one primary button. Never a blank page.
- Tracker: one bar per stage, coloured like the status pills, above the table.

## Rules
- Touch targets at least 44px.
- Focus ring: 3px accent outline, shown instantly.
- Respect reduced motion.
