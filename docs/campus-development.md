# Campus development

This module adds ten operational workflows to the existing campus services. It
depends on `ideastone_campus_services` and Odoo's native `project` module. The
container startup module list installs/upgrades it with the other campus modules.
The existing main checkout and live database are not changed by the QA preview.

| Workflow | Staff location | What the workflow does |
| --- | --- | --- |
| Automatic timetable | Campus development → Automatic timetable | Generates a bounded first-fit proposal from faculty, rooms, capacity, working hours, daily workload and absence constraints. Staff review it before native sessions are created. Approval rechecks availability and is idempotent. Times use the selected timezone. |
| Graduation eligibility | Graduation policies / Verified credits / Graduation checks | Versions college credit requirements, verifies passing published final results or official transfer evidence, prevents duplicate current subject credits and explains missing core/elective credits. A check is a dated snapshot; student progress is recalculated. Final degree clearance remains with the college. |
| Backup and recovery | Backup & recovery | Queues encrypted database **and referenced filestore** snapshots. A verification decrypts into temporary storage, restores into an isolated temporary PostgreSQL database and checks schema and attachment references. It never restores the live database or starts the restored application's jobs. |
| Course outcomes | Course outcomes / Outcome attainment | Maps questions to outcomes and thresholds. Requires every roster student's question marks and reconciles their totals to the published examination. Produces a locked attainment report. |
| Digital evaluation | Script evaluation / Revaluation requests | Office uploads the original and a genuinely identity-redacted PDF, then attests the redaction. The assigned evaluator sees a masked reference and redacted PDF. A different examination officer moderates. Marks are applied using the native examination reopening/publication audit. Students can request another evaluator through the portal. |
| Internships | Internships / Weekly internship logs | College approves the employer, dates and faculty mentor. Students submit weekly evidence; assigned faculty return or approve logs. A single-use employer link records feedback. Completion checks every week, verified hours, end date and employer review. |
| Mobile app | Student → My development → App & devices | Installable PWA with its own `/my/campus/` service-worker scope, an offline connection screen, private inbox and optional native Odoo Web Push. It never caches private pages, files or API responses. Existing offline faculty attendance remains a separate feature. |
| Access review | Account access reviews / Trusted devices | Reviews roles with a dated snapshot. Local offboarding disables the account, removes API keys and approved browsers, and transfers open activities/tasks to a named successor. Protected recovery/self accounts cannot be disabled through this action. Optional browser policy requires prior approval of at least one browser. |
| Alumni mentoring | Alumni mentors / Mentoring bookings | Publishes only consented, verified mentor introductions and availability. Students reserve an open appointment; the appointed mentor accepts/declines and records agreed actions after the session. Public discovery does not include alumni family/contact records. |
| Research grants | Research grants | Stores the award and approved budget, creates a native project for milestones, records evidence of outputs, and links native vendor bills/refunds. Posted costs are measured in company currency. Concurrent posting is serialized; overspending and invalid refunds are rejected. |

## Roles and boundaries

Existing registrar, examination officer, accountant and faculty roles are reused.
Additional roles are **Anonymous script evaluator**, **Research investigator**,
**Alumni mentoring coordinator**, **Account security reviewer** and **Recovery
administrator**. The last two are initially assigned only to Odoo's designated
administrator. Assign them deliberately through the existing user administration.
Use evaluator-only accounts for blind marking; examination officers retain their
authorized access to original scripts and student identities.

All operational records have college boundaries. Faculty internship access is
limited to assigned mentees, evaluator access to assigned scripts, and researcher
access to their own awards/outputs. Accountants see research finance in their
existing Collections workspace. Student and alumni portal routes resolve the
signed-in identity and validate ownership before narrowly scoped elevated reads
or writes; portal users have no direct access to the staff models.

Local offboarding does not revoke an external Keycloak/other identity-provider
account. Follow the institution's external offboarding procedure as well. Browser
approval is an optional additional control and does not replace passwords, MFA,
device security or the identity provider. A lost approved-browser cookie requires
new enrollment; administrators can disable the policy through normal user
administration to recover access. The device cookie is HttpOnly/SameSite=Lax and
Secure when served over HTTPS.

## Encrypted recovery setup

The runtime image includes the established `age` CLI and the PostgreSQL 16 client
matching this project's database server. Generate/manage a recipient and recovery identity
using your institution's key-management process. Keep the private identity out of
Git, the database, application forms and browser downloads.

Set `CAMPUS_BACKUP_RECIPIENT` to the public age recipient. For automatic restore
verification, mount the private identity read-only into the Odoo container and set
`CAMPUS_BACKUP_IDENTITY_FILE` to that **container** path. An example deployment
override (replace the host path) is:

```yaml
services:
  odoo:
    environment:
      CAMPUS_BACKUP_IDENTITY_FILE: /run/secrets/campus-backup-identity
    volumes:
      - /secure/operator-managed/identity.txt:/run/secrets/campus-backup-identity:ro
```

The Odoo OS user must be able to read the identity. Encrypted backups default to
`/var/lib/odoo/campus-backups` with restricted directory/file permissions. This
location survives container replacement through the Odoo data volume. Operators
must arrange retention, off-site replication and recovery-key custody. No
unconfigured policy runs automatically. Create a policy, check server setup,
queue a trial backup, inspect its verified result, then enable its schedule.

The PostgreSQL connection used by Odoo needs `pg_dump` access and permission to
create/drop the **disposable** restore-check database. If the production role is
intentionally restricted, use an operator maintenance deployment with the needed
privileges rather than granting broad access through a web form. Only generated
`campus_restorecheck_<32 hex>` databases are eligible for cleanup by the tool.

Snapshots hold a share lock on attachment metadata while matching files are
copied. Run large backups in a maintenance window, allow enough temporary disk
space and set appropriate job time limits. A restore-check success means the
database and referenced filestore restored and passed consistency checks; it does
not certify external services, off-site storage or an application boot. Plan
periodic operator-led full-stack recovery drills separately.

## Notifications and mobile setup

Serve the campus over HTTPS outside localhost. Install from the browser's install
menu, or use the offered install button when the browser supports it. Enroll a
browser on **App & devices**, approve it in **Trusted devices**, then explicitly
enable notifications on that browser. Inbox delivery works without push.

Push uses Odoo's native device registry and scheduled queue. Only approved,
opted-in devices are queued. Supported browser push provider endpoints are
restricted to Google FCM, Mozilla, Microsoft and Apple over HTTPS. Lock-screen
messages contain a generic sign-in prompt; private content stays in the inbox.
Delivery also requires native notification cron/network access and browser
permission. Tests never send external push messages.
Trusted notification links also retain their account and supported-provider
boundary if the native device registry is updated after a notice is queued.

## Validation and reproduction

Backend regression tests:

```text
odoo ... -u ideastone_campus_advanced --test-enable \
  --test-tags=/ideastone_campus_advanced --stop-after-init
```

CI installs all modules, runs the existing suites plus the development tests,
checks the owner navigation contract, then seeds a disposable QA database and
runs `docs/qa/campus-development/browser.cjs`. Screenshots and a check summary are
uploaded as the `campus-development-proof` artifact. `recovery.py` performs a real
encrypted snapshot and disposable restore with a temporary identity; the identity
and encrypted QA backup are removed afterward. It never uses production recovery
keys. The preview database is explicitly restricted by the QA seed/restore scripts.

The timetable generator is deterministic first-fit, not a global optimization
solver: an unsatisfied plan stays unpublished and explains that requirements or
availability need adjustment. Academic policies, outcome thresholds, employer
identity and PDF redaction require college review; no regulator or employer
integration is claimed.
