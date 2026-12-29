# Campus services

The `ideastone_campus_services` add-on introduces five connected workflows. It depends on `ideastone_erp`, uses its accounting and attendance actions, and installs automatically with it. The Docker entrypoint and CI installation/upgrade lists include the module explicitly.

## Accreditation and evidence centre

Faculty submit a PDF with a department, academic year, framework, college template version, metric code, assignee and deadline. A different registrar or the assigned department's HOD reviews it with a note. Approval refreshes source counts under the reviewer's record access. Student enrolments, faculty and published results link directly to their source records. Missing evidence, pending review and overdue filters identify unfinished work.

The registrar can select approved records and export a ZIP containing a CSV manifest and PDFs. Exports retain the template version, count timestamp and reviewer. Exports are bounded to 500 records / 25 MB. Reports support college preparation; they do not submit to AISHE, NAAC or NBA or certify compliance with an external framework. The college supplies and verifies the applicable reporting template.

## Scholarships and concessions

Registrars configure schemes, deadlines, required documents and written eligibility rules. Students follow the Scholarships link on their Fees page to apply and view only their own applications. Staff link the student's fee account, propose a sanction and record a review reason. A concession approver sanctions the amount.

For a college concession, an accountant who also has concession-approval permission applies it to an uninvoiced fee using the existing concession action. An existing concession cannot be silently replaced. For a grant, record bank credits against the award's posted fee invoice. Partial funding, remaining fee balances and reversed receipts follow native accounting. Repeated application submissions return the existing application for the same scheme/student. Scheme funding type and college cannot change after applications exist.

Eligibility is reviewed by staff; it is not automatically inferred from community, caste or other sensitive attributes. This release does not connect to government scholarship portals or move money through a bank API.

## Bank and UPI reconciliation

Accountants import UTF-8 CSV using `reference,date,amount` and optional `register_number`. Dates use `YYYY-MM-DD`; amounts use the college currency. Limits: 500 rows / 5 MB. Reimporting the same reference/date/amount/journal returns its original entry; changed details are rejected. References are normalized for whitespace/case and unique within the college.

An exact student-register-number and outstanding-amount match can be suggested. Ambiguous matches remain unselected. Imports never post money automatically. After confirming the actual bank credit and invoice, an accountant posts through `campus.fee.payment.wizard`, creating and reconciling the existing native receipt. Duplicate receipt references, overpayments, another student's invoice, foreign currency and mismatched scholarship funding are rejected. Corrections use the existing receipt reversal workflow; statement evidence remains unchanged and displays the reversal.

## Offline attendance

Faculty open Campus Services → Offline Attendance and load each assigned draft sheet while online. Existing Take attendance screens create the sheets. The roster can then be marked during a connection failure, in English, Tamil or Hindi. Local marks are stored in browser session storage, isolated by database, user and college. Keep the tab open until synchronization succeeds; closing the tab/browser can remove the local copy. This is not an offline cold-start or background-sync PWA.

Submission compares the original sheet and roster values with the server inside the attendance locks. A concurrent change returns a conflict and retains local marks. Reloading/discarding local marks requires confirmation. A lost successful response can be retried without posting another submission. Synchronization uses the existing attendance submission and teaching-allocation checks; it cannot reopen or overwrite completed attendance. A fresh authenticated connection is required before the screen opens cached rosters. The local queue holds up to 100 rosters with up to 1000 students each; submit saved rosters before loading more, and use online attendance for larger classes.

## Verified student documents

Students use the existing Requests & Certificates page to request bonafide, conduct, transfer, transcript or other configured certificates. After approving the request, the registrar chooses Prepare verified PDF, reviews the text and issues it. The generated PDF is retained unchanged, attached to the original request and available through its existing private student download.

Each PDF includes a random verification link. The public page reports issuer, document title, issue date and validity; it does not expose student identity or the PDF. Revocation requires a reason, marks the verification page revoked, and removes the student download. Previously downloaded copies remain with their recipients, who must check current validity. This release provides college-issued PDFs and verification, not a digital signature or DigiLocker integration.

## Roles and rollout

Use existing roles: registrar, concession approver, accountant, HOD and faculty attendance user. Accountants find scholarship and bank tools in their existing Collections workspace; other eligible staff use Campus Services. Portal users have no direct ORM access to the new registers. Global company rules limit records to allowed colleges; workflow actions retain those checks. Draft/processed records and their server-assigned references cannot be forged through ordinary writes.

After code review and merge, update the application using the normal deployment procedure. To install explicitly on a test database, run Odoo with `-i ideastone_campus_services`; upgrade an existing installation with `-u ideastone_campus_services`. Take the normal database/filestore backup before a production upgrade.

QA scripts and synthetic seed data are in `docs/qa/campus-services/`. Seeds refuse production database names. CI installs and tests the add-on, runs the queue checks and browser workflows, and verifies the final module upgrade.
