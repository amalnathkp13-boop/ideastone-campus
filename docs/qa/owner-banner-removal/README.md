# Owner greeting banner cleanup

The owner overview greeting retains its blue gradient, decorative curves, dynamic greeting and academic-year label. The right-hand Campus Pulse panel, update timestamp, date/role metadata and building icon have been removed to match the requested design.

The scoped banner minimum height is 144 px, preserving its desktop proportions after removing the status content. The module version is bumped to `17.0.1.0.51` for the template change.

## Before and after

These are real Chromium captures from the same disposable QA database and administrator account. They are banner-only crops captured directly by the browser.

**Before**

![Before: greeting with Campus Pulse and date/role metadata](before-desktop.png)

**After**

![After: greeting on a clean blue gradient](after-desktop.png)

**Mobile after**

![After: responsive greeting at a 390 px viewport](after-mobile.png)

## Validation

- All eight KPI texts and values and the greeting matched the before capture.
- Today, This month and Refresh completed without RPC errors.
- Admissions navigation and returning to the dashboard worked.
- No browser page errors or document overflow at 1920, 1440, 768 and 390 px viewport widths.
- All 185 addon XML files parsed successfully.
- Ruff, whitespace checks, navigation reconciliation and all seven session/navigation JavaScript tests passed.
- Upgrading `ideastone_erp` on the existing QA database completed without errors; the browser checks also passed after the upgrade.
- Checks used an isolated copy of the database and a server mounting this branch. The existing development checkout and running application were left intact.

| Viewport width | Banner width | Banner height before | Banner height after |
| --- | --- | --- | --- |
| 1920 px | 1622 px | 142.36 px | 144 px |
| 1440 px | 1142 px | 142.36 px | 144 px |
| 768 px | 744 px | 233.44 px | 144 px |
| 390 px | 366 px | 186.27 px | 148.88 px |

This change does not modify reporting queries, date-range handlers, financial calculations, access rules or navigation logic. The local checks cover presentation and the existing actions listed above; they do not replace the repository's CI suite.
