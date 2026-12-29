# Campus services verification

The add-on delivers evidence review/exports, scholarships and concessions, bank/UPI statement review, offline attendance in English/Tamil/Hindi, and verified student documents. Operator instructions and boundaries are in [the feature guide](../../campus-services.md).

## Automated checks

- `addons/ideastone_campus_services/tests/test_services.py`: 13 Odoo checks covering review separation, source counts under reviewer access, immutable evidence/export, workflow/default-value forgery, portal identity and scheme deadlines, concessions, native grant receipts, partial funding/reversals, idempotent CSV import, ambiguous invoices, wrong students/references, attendance conflicts/retries/versions, certificate issue/revoke and company/role boundaries.
- `node --test docs/qa/campus-services/queue.test.cjs`: identity isolation, local persistence, exact acknowledgements, failures/corruption and retention on conflicts.
- `browser.cjs`: actual Odoo/Chromium workflows, including the student portal, reviewed receipt posting, private peer separation, real PDF generation/public verification/revocation and network-off attendance followed by synchronization. Mobile captures cover Tamil and Hindi; English is checked on desktop. Fails on browser page errors.
- CI includes the add-on in install/tests and final upgrade, runs the queue checks and the seeded browser workflow, and uploads the evidence directory.

Local checks on 27 December 2026: all 13 add-on tests, all 16 JavaScript checks, navigation checks, Ruff and all 193 add-on XML parses passed. The add-on installation and upgrade completed successfully on disposable database copies. Real browser workflows passed with no page errors; final language screenshots were refreshed after the notice translations were adjusted. The issued one-page A4 PDF was rendered with Poppler and visually inspected.

The fixture clock correction in `TestSuccessRadar` is the same correction used in PR #140: keep its existing future-class assertions inside its calendar-year term when CI runs near New Year.

The first full CI run identified an existing accountant-navigation contract. Scholarship and bank tools now extend the accountant's Collections workspace, preserving its module layout. All 13 add-on tests and the exact original accountant regression test passed locally after this integration correction.

## Reproduce

Use a disposable database named `ci`, `campus_services_qa` or `campus_services_browser_qa`. Install `ideastone_campus_services`. Run `seed.py` through Odoo shell with `SERVICES_QA_PASSWORD` set. Seeds create synthetic staff/students and workflow records and refuse other database names.

Install Playwright/Chromium into a temporary tools directory and point `NODE_PATH` at its `node_modules`. Set:

```text
SERVICES_QA_PASSWORD=<same disposable password as the seed>
SERVICES_QA_URL=http://127.0.0.1:18075
SERVICES_QA_DB=campus_services_browser_qa
SERVICES_QA_OUT=<temporary artifact directory>
```

Set `SERVICES_REPORT_URL` during seeding if the Odoo container reaches itself at a different internal URL. Then run:

```text
node docs/qa/campus-services/browser.cjs
```

Use a fresh seed for a complete rerun after success, because the workflow deliberately submits attendance and revokes the sample document. `--capture` refreshes screens from the seeded records without repeating financial/document actions. Synthetic fixture references are distinct from unit-test references so the tests can also run after seeding.

## Screenshots

![Evidence review](evidence.png)

![Scholarship review](scholarship-office.png)

![Student scholarship application](student-scholarships.png)

![Bank receipt reconciliation](bank-reconciliation.png)

![English attendance](attendance-english.png)

![Tamil attendance on mobile](attendance-tamil-mobile.png)

![Hindi attendance on mobile](attendance-hindi-mobile.png)

![Verified document register](verified-document.png)

![Public document verification](document-verification.png)
