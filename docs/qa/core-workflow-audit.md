# Core workflow audit — 27 December 2026

## Confirmed fixes

| Problem | Result |
| --- | --- |
| Retrying approval overwrote the original approver and approval time, including previously approved rows in a mixed batch. | Approval evidence is written only for records transitioning into approval. |
| An examination's maximum could be reduced below marks already entered, producing percentages above 100%. | Changing the maximum now validates existing results; valid maximum changes still recalculate percentages. |
| Changing only a timetable session's programme bypassed its section validation. | Programme, subject and college edits now trigger session validation. |

Four regression cases reproduced these failures before the fixes and pass afterward.

## Verification

- All **319 Odoo tests** pass with zero failures and zero errors, covering ERP, AI, principal and procurement modules together.
- All **17 JavaScript tests** pass, along with navigation reconciliation, Ruff and whitespace checks.
- All **185 addon XML files** parse successfully.
- Real Chromium checks pass for faculty, owner, student, parent, finance/coursework and cross-tab sessions.
- Browser coverage includes saved tasks and diaries, leave requests, assessment PDFs, admissions, fee collection and duplicate-payment protection, student requests, document downloads, parent child isolation, coursework review, session changes and responsive navigation.
- On the restored `campus` database, admin authentication and the authenticated backend return HTTP 200. SSO discovery returns 200; the LMS returns its login redirect.

The existing attendance-projection fixture now keeps future classes inside its academic term at year end. The legacy procurement test now checks that legacy intake is blocked when the replacement procurement module is installed; the replacement lifecycle retains its own tests. No tests were skipped to obtain the passing result.

Tests and browser fixtures used disposable databases, separate from `campus`. The local Docker VM memory limit was increased from 2 GiB to approximately 4 GiB after the original limit caused the engine to stall under the combined workload.

External payment-provider settlement and live external AI/LMS provisioning were not exercised by this audit. The passing results describe the workflows above, rather than a guarantee that no undiscovered defects remain.
