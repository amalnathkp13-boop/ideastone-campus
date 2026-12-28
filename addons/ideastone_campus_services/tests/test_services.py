import base64
import io
import uuid
import zipfile
from datetime import timedelta

from freezegun import freeze_time
from odoo.addons.ideastone_erp.tests.test_owner_mvp import OwnerMVPFixture
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestCampusServices(OwnerMVPFixture, TransactionCase):
    @classmethod
    @freeze_time("2026-06-15 12:00:00")
    def setUpClass(cls):
        super().setUpClass()

    def setUp(self):
        super().setUp()
        self.student = self.enrolled().student_id
        self.peer = self.enrolled().student_id
        self.student.register_no = "SERVICES-STUDENT"
        self.user = new_test_user(self.env, login="services_student", groups="base.group_portal", partner_id=self.student.partner_id.id)
        self.student.user_id = self.user
        self.reviewer = new_test_user(self.env, login="services_reviewer", groups="ideastone_erp.group_mvp_registrar")
        self.bank = self.env["account.journal"].create({"name": "Services test bank", "code": "TSRVB", "type": "bank", "default_account_id": self.cash_account.id})
        self.bank.inbound_payment_method_line_ids.payment_account_id = self.cash_account
        self.pdf = base64.b64encode(b"%PDF-1.4\nCollege test evidence\n%%EOF")

    def scheme(self, kind="grant"):
        return self.env["campus.scholarship.scheme"].with_user(self.owner).create({"name": "College support", "kind": kind,
            "deadline": self.today + timedelta(days=20), "eligibility": "Review enrolment and supporting evidence.", "evidence_required": False})

    def award(self, kind="grant", amount=100):
        fee = self.fee(self.student)
        record = self.env["campus.scholarship.application"].with_user(self.owner).create({"name": "Student support", "scheme_id": self.scheme(kind).id,
            "student_id": self.student.id, "fee_id": fee.id, "purpose": "Support for study", "requested_amount": amount, "sanction_amount": amount, "review_note": "Verified by college."})
        record.action_submit()
        record.action_approve()
        return record

    def bank_entry(self, invoice, reference="SERVICES-REF", amount=100, **vals):
        return self.env["campus.bank.entry"].with_user(self.owner).create({"name": "Verified bank credit", "reference": reference, "date": self.today,
            "amount": amount, "journal_id": self.bank.id, "invoice_id": invoice.id, **vals})

    def attendance(self):
        register = self.env["op.attendance.register"].create({"name": "Services register", "code": "SRV", "course_id": self.course.id, "batch_id": self.section.id})
        sheet = self.env["op.attendance.sheet"].with_user(self.teacher).create({"register_id": register.id, "session_id": self.session().id,
            "faculty_id": self.faculty.id, "attendance_date": self.today, "campus_managed": True})
        return sheet, self.env["campus.offline.attendance"].with_user(self.teacher)

    def test_evidence_review_sources_export_and_immutability(self):
        rec = self.env["campus.accreditation.evidence"].with_user(self.owner).create({"name": "Enrolment evidence", "department_id": self.department.id,
            "year_id": self.year.id, "template_version": "College 2026 v1", "metric_code": "ENROLMENT", "deadline": self.today,
            "description": "Current enrolled student records", "source": "students", "file": self.pdf, "review_note": "Checked source and PDF"})
        rec.action_submit()
        self.assertEqual(rec.source_count, 2)
        with self.assertRaises(AccessError):
            rec.action_approve()
        with self.assertRaises(ValidationError):
            rec.write({"file": False})
        rec._system_write({"source_count": 0})  # A submitter's record rules may expose only a subset.
        rec.with_user(self.reviewer).action_approve()
        self.assertEqual(rec.source_count, 2)
        self.assertEqual(rec.reviewed_by, self.reviewer)
        export = rec.action_export()
        data = self.env["campus.services.export"].browse(export["res_id"]).file
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(data))) as archive:
            self.assertEqual(set(archive.namelist()), {"manifest.csv", f"evidence-{rec.id}.pdf"})
            self.assertIn(b"College 2026 v1", archive.read("manifest.csv"))

    def test_evidence_submitter_cannot_review_someone_elses_draft(self):
        rec = self.env["campus.accreditation.evidence"].with_user(self.owner).create({
            "name": "Office-created evidence", "department_id": self.department.id, "year_id": self.year.id,
            "assigned_id": self.reviewer.id, "template_version": "College 2026 v1", "metric_code": "REVIEW",
            "deadline": self.today, "description": "Evidence completed by the assigned reviewer",
            "file": self.pdf, "review_note": "Checked evidence"})
        rec.with_user(self.reviewer).action_submit()
        self.assertEqual(rec.submitted_by, self.reviewer)
        self.assertTrue(rec.submitted_on)
        with self.assertRaises(AccessError):
            rec.with_user(self.reviewer).write({"submitted_by": self.owner.id})
        with self.assertRaises(AccessError):
            rec.with_user(self.reviewer).action_approve()
        with self.assertRaises(AccessError):
            rec.with_user(self.reviewer).action_return()
        independent = new_test_user(self.env, login="services_independent_reviewer", groups="ideastone_erp.group_mvp_registrar")
        # Earlier submissions have no submitter metadata: return and resubmit rather than guessing it.
        rec._system_write({"submitted_by": False, "submitted_on": False})
        with self.assertRaises(ValidationError):
            rec.with_user(independent).action_approve()
        rec.with_user(independent).action_return()
        rec.with_user(self.reviewer).action_submit()
        rec.with_user(independent).action_approve()
        self.assertEqual(rec.state, "approved")
        self.assertEqual(rec.reviewed_by, independent)

    def test_workflow_fields_cannot_be_forged(self):
        award = self.award()
        with self.assertRaises(AccessError):
            award.write({"state": "received"})
        with self.assertRaises(AccessError):
            self.env["campus.bank.entry"].with_user(self.owner).create({"name": "Forged", "reference": "FAKE", "amount": 1,
                "journal_id": self.bank.id, "state": "matched"})
        with self.assertRaises(AccessError):
            self.env["campus.scholarship.application"].with_user(self.user).search([])
        with self.assertRaises(ValidationError):
            self.award(amount=600)
        with self.assertRaises(AccessError):
            self.env["campus.bank.entry"].with_user(self.owner).with_context(default_state="matched").create({"name": "Forged default", "reference": "FAKE-DEFAULT", "amount": 1, "journal_id": self.bank.id})

    def test_student_scholarship_submission_uses_authenticated_identity(self):
        scheme = self.scheme()
        app_id = self.env["campus.scholarship.application"].with_user(self.user).portal_apply(scheme.id, "Education support", "120")
        rec = self.env["campus.scholarship.application"].browse(app_id)
        self.assertEqual((rec.student_id, rec.company_id, rec.state), (self.student, self.student.company_id, "submitted"))
        with self.assertRaises(ValidationError):
            self.env["campus.scholarship.application"].with_user(self.user).portal_apply(scheme.id, "Education support", "nan")
        self.assertEqual(self.env["campus.scholarship.application"].with_user(self.user).portal_apply(scheme.id, "Education support", "120"), app_id)
        with self.assertRaises(ValidationError):
            scheme.kind = "concession"
        expired = self.scheme()
        expired.deadline = self.today - timedelta(days=1)
        with self.assertRaises(ValidationError):
            self.env["campus.scholarship.application"].with_user(self.user).portal_apply(expired.id, "Education support", "120")

    def test_concession_uses_existing_approval_and_is_idempotent(self):
        award = self.award("concession")
        award.action_apply_concession()
        award.action_apply_concession()
        self.assertEqual(award.fee_id.campus_concession, 100)
        self.assertTrue(award.fee_id.campus_approved_by)
        award.fee_id.action_campus_post()
        self.assertEqual(award.invoice_id.amount_total, 400)

    def test_grant_receipt_posts_native_payment_and_retries_safely(self):
        award = self.award()
        award.fee_id.action_campus_post()
        entry = self.bank_entry(award.invoice_id, scholarship_id=award.id)
        entry.action_post()
        payment = entry.payment_id
        entry.action_post()
        self.assertEqual(entry.payment_id, payment)
        self.assertEqual(payment.state, "posted")
        self.assertEqual(award.received_amount, 100)
        self.assertEqual(award.funding_status, "received")
        self.assertEqual(award.invoice_id.amount_residual, 400)
        with self.assertRaises(ValidationError):
            self.bank_entry(award.invoice_id, reference="OVER-SANCTION", scholarship_id=award.id).action_post()

    def test_bank_import_idempotence_and_ambiguous_matches(self):
        fee = self.fee(self.student)
        fee.action_campus_post()
        raw = f"reference,date,amount,register_number\nCSV-REF,{self.today},500,SERVICES-STUDENT\n".encode()
        wizard = self.env["campus.bank.import"].with_user(self.owner).create({"file": base64.b64encode(raw), "journal_id": self.bank.id})
        first = wizard.action_import()
        self.assertEqual(wizard.action_import()["domain"], first["domain"])
        entry = self.env["campus.bank.entry"].search(first["domain"]).with_user(self.owner)
        entry.action_suggest()
        self.assertEqual(entry.invoice_id, fee.invoice_id)
        self.assertFalse(entry.payment_id)
        other_fee = self.fee(self.student)
        other_fee.action_campus_post()
        entry.action_suggest()
        self.assertFalse(entry.invoice_id)

    def test_partial_funding_and_reversal_follow_native_accounting(self):
        award = self.award()
        award.fee_id.action_campus_post()
        first = self.bank_entry(award.invoice_id, reference="GRANT-PART-1", amount=60, scholarship_id=award.id)
        first.action_post()
        self.assertEqual(award.funding_status, "partial")
        second = self.bank_entry(award.invoice_id, reference="GRANT-PART-2", amount=40, scholarship_id=award.id)
        second.action_post()
        self.assertEqual(award.funding_status, "received")
        first.payment_id.campus_reversal_reason = "Grant credit returned"
        first.payment_id.action_campus_reverse()
        self.assertEqual(first.payment_status, "reversed")
        self.assertEqual(award.received_amount, 40)
        self.assertEqual(award.funding_status, "partial")
        self.assertEqual(award.invoice_id.amount_residual, 460)

    def test_bank_does_not_accept_wrong_student_or_existing_reference(self):
        fee = self.fee(self.student)
        fee.action_campus_post()
        with self.assertRaises(ValidationError):
            with self.env.cr.savepoint():
                self.bank_entry(fee.invoice_id, register_number="DIFFERENT-STUDENT")
        entry = self.bank_entry(fee.invoice_id)
        entry.action_post()
        duplicate = self.bank_entry(fee.invoice_id, reference="OTHER-REFERENCE")
        duplicate.reference = "SERVICES-REF-OTHER"
        duplicate._system_write({"reference": " services-ref "})
        # Native payment normalization also rejects a differently-spaced duplicate.
        with self.assertRaises(ValidationError):
            duplicate.action_post()

    def test_offline_attendance_conflict_retains_server_marks(self):
        sheet, service = self.attendance()
        data = service.load(sheet.id)
        marks = [{"id": row["id"], "status": "absent"} for row in data["rows"]]
        sheet.attendance_line[:1].campus_status = "late"
        self.assertEqual(service.sync(sheet.id, data["version"], marks)["status"], "conflict")
        self.assertEqual(sheet.state, "draft")
        self.assertEqual(sheet.attendance_line[:1].campus_status, "late")

    def test_offline_attendance_submit_retry_and_permissions(self):
        sheet, service = self.attendance()
        data = service.load(sheet.id)
        marks = [{"id": row["id"], "status": "absent"} for row in data["rows"]]
        self.assertEqual(service.sync(sheet.id, data["version"], marks)["status"], "submitted")
        self.assertEqual(service.sync(sheet.id, data["version"], marks)["status"], "submitted")
        self.assertEqual(sheet.state, "done")
        self.assertEqual(sheet.campus_submitted_by, self.teacher)
        with self.assertRaises(AccessError):
            service.with_user(self.outsider).load(sheet.id)
        with self.assertRaises(ValidationError):
            service.sync(sheet.id, data["version"], marks + marks)

    def test_offline_version_detects_changes_even_when_marks_return_to_original_values(self):
        sheet, service = self.attendance()
        data = service.load(sheet.id)
        sheet.attendance_line[:1].campus_status = "late"
        sheet.attendance_line[:1].campus_status = "present"
        marks = [{"id": row["id"], "status": "absent"} for row in data["rows"]]
        self.assertEqual(service.sync(sheet.id, data["version"], marks)["status"], "conflict")
        self.assertEqual(sheet.state, "draft")
        with self.assertRaises(AccessError):
            sheet.campus_offline_revision = 0

    def test_documents_require_approval_and_freeze_issued_pdf(self):
        portal = self.env["campus.student.portal"].with_user(self.user)
        response = portal.act("request", {"type_id": self.env.ref("ideastone_erp.student_request_bonafide").id,
            "key": uuid.uuid4().hex, "title": "Bonafide for scholarship", "description": "For scholarship application."})
        request = self.env["campus.service.request"].search([("portal_reference", "=", response["reference"])]).with_user(self.owner)
        with self.assertRaises(ValidationError):
            request.action_prepare_verified_document()
        request.action_approve()
        action = request.action_prepare_verified_document()
        context = action["context"]
        document = self.env["campus.document.issue"].with_user(self.owner).create({key[8:]: value for key, value in context.items() if key.startswith("default_")})
        document.action_issue()
        self.assertTrue(base64.b64decode(document.document).startswith(b"%PDF-"))
        self.assertEqual(request.state, "ready")
        self.assertTrue(document.token)
        original = document.document
        document.action_issue()
        self.assertEqual(document.document, original)
        with self.assertRaises(ValidationError):
            document.body = "Changed after issue"
        document.revoke_reason = "Correction requested"
        document.action_revoke()
        self.assertFalse(request.portal_result_file)
        self.assertEqual(document.state, "revoked")

    def test_college_boundary_and_navigation_roles(self):
        second = self.env["res.company"].create({"name": "Services other college"})
        scheme = self.env["campus.scholarship.scheme"].sudo().create({"name": "Other grant", "company_id": second.id, "deadline": self.today,
            "eligibility": "Other college only"})
        with self.assertRaises(AccessError):
            scheme.with_user(self.owner).read(["name"])
        with self.assertRaises(ValidationError):
            self.env["campus.scholarship.application"].with_user(self.user).portal_apply(scheme.id, "Education support", 100)
        data = self.env["campus.dashboard"].with_user(self.owner).get_overview()
        module = next(item for item in data["faculty_modules"] if item["key"] == "campus_services")
        self.assertIn("Bank / UPI reconciliation", [item["label"] for item in module["items"]])
        accountant = self.env["campus.dashboard"].with_user(self.accountant).get_overview()
        self.assertNotIn("campus_services", [item["key"] for item in accountant["faculty_modules"]])
        collections = next(item for item in accountant["faculty_modules"] if item["key"] == "collections")
        self.assertIn("Bank / UPI reconciliation", [item["label"] for item in collections["items"]])
        self.assertEqual(collections["items"][-1]["page"], "accountant-collections-exports")
        outsider = self.env["campus.dashboard"].with_user(self.outsider).get_overview()
        self.assertNotIn("campus_services", [item["key"] for item in outsider["faculty_modules"]])
