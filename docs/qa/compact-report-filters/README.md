# Compact owner report filters

The owner dashboard's Report filters dialog follows the approved reference: two date fields on one row, academic year on a full row, and Apply filters / Cancel filling the action row in a 2:1 ratio. Desktop width is capped at 590px. Below 360px the date fields stack; Odoo's full-screen mobile dialog is retained.

The native Dialog, footer slot, associated submit form, required dates and busy controls remain in use. This keeps Escape, Close, Cancel, native validation and Ctrl+Enter submission working. Styles are scoped to this dialog.

## Academic-year regression

Before this change, selecting a year and applying it sent the correct RPC value, but reopening the dialog displayed “All academic years.” The same failure was reproduced with the unchanged `origin/main` template and styles. Owl compares dynamic option values strictly: numeric year IDs did not match the string value stored by the select. Rendering each option ID as a string fixes the selection display without changing the filter API.

## Verification

Checked on 27 December 2026 using a disposable copy of the local database and an isolated Odoo container:

- Real Chromium/Odoo flows: Cancel discards edits; Escape and Close dismiss; missing required dates block submission; reversed dates show an error and allow retry; all controls disable while applying; dates and year reach the RPC; a selected year remains selected on reopening; Ctrl+Enter submits; “All academic years” clears the year filter.
- Layout checks at 1920, 1440, 768, 390 and 320px: no horizontal overflow, action row aligned with the fields, 2:1 button widths and at least 44px button height.
- No browser page errors during those checks.
- `ideastone_erp` upgrade on the disposable database completed with exit code 0. Existing model/view warnings were emitted. The browser checks passed again after the upgrade.
- Ruff passed for `addons/` and `scripts/`; all 185 add-on XML files parsed; navigation checks and all seven session-sync tests passed; `git diff --check` passed.

The complete backend suite and a clean installation were not run locally for this UI change; GitHub CI performs the installation checks.

The first CI run exposed two existing date-sensitive Success Radar assertions: near New Year, the fixture's December 31 term boundary excluded some of its next 10–12 classes. `TestSuccessRadar.setUpClass` now freezes the fixture date at June 15 so both past attendance and future classes fall within its calendar-year term. Production projection logic and the assertions remain unchanged. All 13 Success Radar tests passed locally after this fixture correction.

## Run the browser checks

Use a disposable database with an owner/admin login and at least one academic year. Install Playwright and Chromium in a temporary tools directory; point `NODE_PATH` to its `node_modules` if they are not already available. Set `QA_URL`, `QA_DB`, `QA_LOGIN` (defaults to `admin`), `QA_PASSWORD`, and `FILTERS_QA_OUT` (an output directory), then run:

```text
node docs/qa/compact-report-filters/check.cjs after
```

The script changes dashboard date/year filters and saves screenshots plus a JSON result in the output directory. Use the `before` argument against the baseline checkout to capture the original dialog.

## Screenshots

Actual browser captures cropped to the dialog. Desktop captures use the same viewport and initial dates.

Before:

![Original report filters](before-desktop.png)

After:

![Compact report filters](after-desktop.png)

Mobile (390px; native full-screen dialog):

![Mobile report filters](after-mobile.png)
