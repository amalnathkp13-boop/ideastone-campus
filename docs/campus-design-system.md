# Campus visual system · version 2

A calm daily workspace for campus staff and students. Preserve Ideastone's logo,
navy navigation and blue actions. Give recorded academic progress visual emphasis.

The shared stylesheet is `ideastone_campus/static/src/scss/design_system.scss`,
registered in frontend and backend bundles. Visual overrides belong in its
existing `campus-theme` layer. Module templates own permissions, field guards,
routes, data and actions; those contracts must survive visual changes.

| Token | Value |
| --- | --- |
| Text font | Inter, Nirmala UI, Noto Sans Tamil/Devanagari, Segoe UI, Arial |
| Page heading | 28px / 600; 24px below 768px |
| Section heading | 18px / 600; dashboard context heading 24px |
| Item / panel heading | 16px / 500; established panel titles 17px / 600 |
| Body / table cell / metadata | 14px / 13px / 12px; body weight 400 |
| Text / secondary text | #172b40 / #566577 |
| Canvas / card / border | #f6f7f9 / white / #e3e7ec |
| Action / sidebar / selected navigation | #1769e8 / #102b42 / #204662 |
| Card / control radius | 12px / 8px |
| Spacing | 4px grid; 24px page gutters, 16–24px panel padding |
| Controls | At least 40px; navigation 36px desktop, 44px touch |

Headings use sentence case and normal tracking. Numbers use tabular figures;
owned dashboard displays use Indian grouping. Native locale-aware accounting
inputs and stored values retain their existing handling. Tamil/Hindi fallbacks
use installed fonts; this change does not translate existing page content.
The existing profile and placement reference skins keep their own typography
and card treatments, covered by explicit assertions in the shared theme checker.

Use neutral surfaces and a single blue action accent. Semantic success, warning
and error colors must have adjacent text. Keep chart series distinguishable.
FontAwesome/Odoo glyph fonts are excluded from text-font overrides. Preserve
visible focus and reduced motion. Transitions name their affected properties.

Owner and student dashboards have compact context headers. The activity chart
retains actual data and receives more space than the admissions funnel. Quiet
KPI icons leave attention on numbers. Unavailable attendance stays an em dash
with its explanation instead of a fabricated zero.

The owner dashboard follows the supplied visual reference: white summary cards,
32px pastel icon badges, 28px/700 summary numbers and bold section headings.
Fleet tiles use soft mint, amber, rose and blue surfaces with dark matching text.
The compact header, chart layout and other workspaces retain their approved design.

Private development, mentoring and device pages share a campus header.
Graduation progress uses verified credits and college policy. Internship steps
reflect saved state; evidence, faculty feedback and next action stay together.
Local field hints supplement native validation. Narrow weekly-log tables become
labelled rows; native editable Odoo grids retain scrolling behavior.

Rendered theme assertions are in `docs/qa/campus-theme.cjs`. Real before/after
screenshots, capture instructions and scope notes are in `docs/qa/unslop/`.

Adapted from **Unslop by Damir Sokolovsky**, https://heydamir.design/unslop,
licensed CC BY 4.0: https://creativecommons.org/licenses/by/4.0/. This adaptation
applies its spacing, color, icons, copy, type, layout, details, visuals and motion
passes to the existing Ideastone/Odoo interface.
