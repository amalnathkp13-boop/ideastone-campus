# Unslop campus UI review

Direction: a calm, precise, approachable daily workspace. Preserve Ideastone's
logo, navy navigation and blue actions. Use the academic context and actual
recorded progress as the visual focus, rather than decorative greeting banners.

Adapted from **Unslop by Damir Sokolovsky**, [heydamir.design/unslop](https://heydamir.design/unslop),
licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Changes

| Pass | Applied change |
| --- | --- |
| Spacing | 4px grid, compact context headers, consistent panel spacing and controls |
| Color | Neutral canvas and cards, navy navigation, blue actions, semantic states with text |
| Icons | Existing icon family preserved; quieter KPI icons and consistent navigation alignment |
| Copy | Sentence case workspace labels, direct dashboard title, useful unavailable-data explanations |
| Type | Inter with Tamil/Hindi fallbacks, weights 400–600, tabular numbers, normal heading tracking |
| Layout | Main activity chart wider than admissions funnel; compact supporting fleet metrics |
| Details | Field hints, visible focus, labelled mobile evidence rows, aligned numeric columns |
| Visuals | Real verified-credit progress and saved internship steps; no invented chart data |
| Motion | Explicit 140ms property transitions, no hover lift, reduced-motion support retained |

Private student development, mentoring and device pages now use a campus header
instead of public marketing navigation. Graduation progress uses the existing
college policy and verified credits, with missing requirements still shown.
Internship evidence, review feedback and next action stay together. The native
internship form groups placement, dates, employer contact and employer review.
All field readonly rules, role groups, actions, routes and server validation stay
attached to the original controls. Dashboard numbers use Indian grouping; native
accounting inputs and stored values retain their existing handling.

The existing profile and placement reference skins retain their specialist
typography. The shared assertions check those explicit contracts as well as the
new common tokens; their exceptions are not a reason to skip module checks.

The dashboard follows the supplied font and colour reference: bold numbers and
section headings, white summary cards with pastel icon badges, and mint, amber,
rose and blue fleet tiles. The compact layout and other workspace styling stay
intact. Latest desktop/mobile and filter-cancel results are in
`after/dashboard-verification.json`.

## Evidence

`before/` and `after/` contain unedited browser screenshots at the same viewport
sizes. These are synthetic records from isolated QA databases, not production
student information. `index.html` presents the image pairs. The live app on port
80 and its checkout were preserved; the new preview uses port 18078.

Run the read-only capture with a disposable QA account:

```powershell
$env:NODE_PATH = Join-Path $env:TEMP 'ideastone-qa-tools\node_modules'
$env:UI_QA_URL = 'http://127.0.0.1:18078'
$env:UI_QA_DB = 'campus_advanced_qa_unslop'
# Set UI_QA_PASSWORD in the current process; no credentials belong in Git.
node docs/qa/unslop/capture.cjs after
```

The capture checks successful rendering, document overflow, JavaScript errors,
Odoo error dialogs, filter cancellation, removal of the public header, accessible
credit values and matching progress fill, and the weekly-hours limit. Further
regression results are recorded in `regression.json` when available. These
checks reduce regression risk; they do not establish that every possible bug is
absent. No new service, npm runtime dependency or business model is introduced.

## Local verification results

- Nine image pairs captured at 1440×1000 and 390×900, without document overflow
  or JavaScript/Odoo error dialogs. The credits pair was recaptured directly
  after correcting an asynchronous navigation wait in the capture script.
- All 16 student modules checked at desktop and 319px, including the LMS frame.
- Five additional interaction groups passed: native invalid-hours recovery;
  private device navigation and mobile evidence; peer isolation and mentor
  access; dashboard filter apply/refresh; native field/action guards and unchanged
  saved internship data. See `regression.json` for the full list.
- 30 existing JavaScript checks and navigation reconciliation passed.
- Ruff, 198 addon XML files, manifest parsing, changed JavaScript syntax and
  `git diff --check` passed. Three changed modules upgraded successfully on the
  isolated database and their frontend/backend assets rendered.
- Every native form field and button retained its original XML attributes,
  including readonly conditions, role groups and actions.

The broader backend and role workflow suites remain in GitHub CI; these local
results cover the presentation change and its affected interactions.

## Merge validation

The complete faculty, owner, student and parent browser suites also passed on an
isolated `ci` database. Owner coverage included 45 views, admission conversion,
payments, CSV exports and receipt PDFs. Student coverage included saved forms,
CSRF/record isolation, retries and logout; parent coverage included 24 destinations,
requests, receipts and child isolation. Evidence is stored locally under
`%TEMP%/ideastone-merge-qa/`.

The role assertions now use the approved theme values while preserving the
faculty diary's specialist typography. Shared transitions apply only when the
browser permits motion, so reduced-motion preferences retain immediate states.
