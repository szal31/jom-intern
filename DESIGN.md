# Jom Intern! design

The one design for the app (chosen December 2026). Change this file first if the look should change, then `assets/jom.css` and `.streamlit/config.toml` to match. Direction adapted from Loom's DESIGN.md in VoltAgent/awesome-design-md: white paper, one confident cobalt blue, pillowy rounded surfaces. No Loom logo, name or font.

## Feel
Friendly and trustworthy: a tool students and employers both see. Flat surfaces, no glass, no gradients, no glow. One blue does the work; everything else is ink, grey and white.

## Colour
| Token | Light | Dark | Use |
|---|---|---|---|
| accent | #1868DB | #4D8CED | Primary buttons, selected nav and tab, links, focus |
| accent-soft | accent at 12% | accent at 12% | Tags, selected tab, the new-pack panel |
| ink | #292A2E | #F1F2F4 | Text |
| paper | #FFFFFF | #1F1F21 | Page |
| surface-soft | #F0F1F2 | #2B2C2F | Secondary surfaces |
| hairline | ink at 12% | ink at 12% | Borders |
| applied | #1868DB | | Status pill |
| interview | #964AC0 | | Status pill |
| offer | #1E8E3E | | Status pill |

Text on a tint mixes the tint's colour toward the ink, so it reads in both modes. Never put blue text on blue fill.

## Type
Plus Jakarta Sans (Google Fonts) for everything; weights 400, 600 and 700. Sentence case. Headings tracked tight (-0.025em), the login title tighter.

## Shape
- Buttons, nav, tabs, tags: full pill (999px).
- Cards, expanders, forms: 20px.
- Fields: 12px.
- Borders: 1px hairline. Shadows: none, except focus.

## Components
- Primary button: accent fill, white label. At most one per view.
- Secondary button: transparent, accent hairline, accent label.
- Top nav: grey track; the selected page is a solid accent pill with a white label, which slides between pages.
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
