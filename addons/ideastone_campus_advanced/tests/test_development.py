import base64
import json
import os
from datetime import datetime, time, timedelta
from unittest.mock import patch

from freezegun import freeze_time
from odoo.addons.ideastone_erp.tests.test_owner_mvp import OwnerMVPFixture
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestCampusDevelopment(OwnerMVPFixture, TransactionCase):
    @classmethod
    @freeze_time("2026-06-15 12:00:00")
    def setUpClass(cls):
        super().setUpClass()

    def setUp(self):
        super().setUp()
        self.student = self.enrolled().student_id
        self.pdf = base64.b64encode(b"%PDF-1.4\nSynthetic college evidence\n%%EOF")
        self.valuer = new_test_user(self.env, login="advanced_valuer", groups="ideastone_campus_advanced.group_valuer")
        self.security = new_test_user(self.env, login="advanced_security", groups="ideastone_campus_advanced.group_security")
        self.researcher = new_test_user(self.env, login="advanced_research", groups="ideastone_campus_advanced.group_research")

    def plan(self, **values):
        room = self.env["op.classroom"].create({"name": "Development room", "code": "ADVROOM", "capacity": 40})
        return self.env["campus.schedule.plan"].with_user(self.owner).create({"name": "Teaching proposal", "batch_id": self.section.id, "start_date": self.today,
            "timezone": "Asia/Kolkata", "days": 1, "start_hour": 9, "end_hour": 12, "daily_limit": 3, "room_ids": [(6, 0, room.ids)],
            "request_ids": [(0, 0, {"subject_id": self.subject.id, "faculty_id": self.faculty.id, "periods": 2})], **values})

    def curriculum(self):
        plan = self.env["campus.graduation.plan"].with_user(self.owner).create({"name": "Degree policy", "course_id": self.course.id, "version": "2026-v1", "minimum_credits": 3,
            "line_ids": [(0, 0, {"subject_id": self.subject.id, "credits": 3, "kind": "core"})]})
        plan.action_activate()
        return plan

    def published_exam(self, marks=60):
        exam = self.exam().with_user(self.owner)
        exam.campus_exam_kind = "university"
        exam.action_campus_roster()
        exam.campus_result_ids.write({"marks": marks})
        exam.action_campus_submit()
        exam.action_campus_lock()
        exam.action_campus_publish()
        return exam

    def test_timetable_proposal_approval_and_late_conflict(self):
        plan = self.plan()
        plan.action_generate()
        self.assertEqual(len(plan.slot_ids), 2)
        self.assertEqual(plan.slot_ids[0].start_datetime.hour, 3)  # 09:00 IST = 03:30 UTC
        self.assertFalse(plan.slot_ids.session_id)
        plan.action_approve()
        sessions = plan.slot_ids.session_id
        plan.action_approve()
        self.assertEqual(len(sessions), 2)
        self.assertEqual(plan.slot_ids.session_id, sessions)
        with self.assertRaises(ValidationError):
            plan.request_ids.write({"periods": 3})

    def test_timetable_rejects_outside_hours_and_absence(self):
        plan = self.plan()
        self.env["campus.faculty.unavailable"].with_user(self.owner).create({"name": "External duty", "faculty_id": self.faculty.id,
            "date_from": datetime.combine(self.today, time(3, 30)), "date_to": datetime.combine(self.today, time(4, 30))})
        plan.action_generate()
        self.assertEqual(plan.slot_ids[0].start_datetime.hour, 4)
        plan.slot_ids[0].start_datetime -= timedelta(days=1)
        plan.slot_ids[0].end_datetime -= timedelta(days=1)
        with self.assertRaises(ValidationError):
            plan.action_approve()
        self.assertFalse(plan.slot_ids.session_id)

    def test_graduation_verified_credits_and_repeated_attempts(self):
        plan = self.curriculum()
        self.assertFalse(plan._progress_for(self.student)["eligible"])
        award = self.env["campus.credit.award"].with_user(self.owner).create({"name": "Published final result credit", "plan_id": plan.id, "student_id": self.student.id,
            "subject_id": self.subject.id, "result_id": self.published_exam().campus_result_ids.id, "review_note": "Verified final result and curriculum mapping."})
        award.action_verify()
        check = self.env["campus.graduation.check"].with_user(self.owner).create({"name": "Final credit review", "plan_id": plan.id, "student_id": self.student.id})
        check.action_check()
        self.assertTrue(check.eligible)
        self.assertEqual(json.loads(check.explanation)["earned"], 3)
        exam = award.result_id.exam_id
        exam.campus_reopen_reason = "Correct the awarded credit's source result."
        exam.action_campus_reopen()
        exam.campus_result_ids.marks = 20
        exam.action_campus_submit()
        exam.action_campus_lock()
        exam.action_campus_publish()
        self.assertFalse(award.source_valid)
        self.assertFalse(plan._progress_for(self.student)["eligible"])
        with self.assertRaises(ValidationError):
            plan.line_ids.write({"credits": 6})
        award.withdrawal_note = "Withdraw credit following transcript correction."
        award.action_withdraw()
        self.assertFalse(plan._progress_for(self.student)["eligible"])
        replacement = self.env["campus.credit.award"].with_user(self.owner).create({"name": "Corrected official transfer credit", "plan_id": plan.id, "student_id": self.student.id,
            "subject_id": self.subject.id, "evidence": self.pdf, "review_note": "Verified corrected official transfer transcript, retaining the withdrawn award."})
        replacement.action_verify()
        self.assertEqual(plan._progress_for(self.student)["earned"], 3)
        with self.assertRaises(ValidationError):
            award.write({"state": "verified"})

    def test_outcome_attainment_reconciles_with_published_totals(self):
        exam = self.published_exam()
        outcome = self.env["campus.course.outcome"].with_user(self.owner).create({"name": "Apply methods", "subject_id": self.subject.id, "code": "CO1", "description": "Apply the course method to a problem."})
        rec = self.env["campus.outcome.assessment"].with_user(self.owner).create({"name": "Verified attainment", "exam_id": exam.id,
            "question_ids": [(0, 0, {"name": "Q1", "outcome_id": outcome.id, "maximum": 100})]})
        score = self.env["campus.outcome.score"].with_user(self.owner).create({"assessment_id": rec.id, "question_id": rec.question_ids.id, "student_id": self.student.id, "marks": 50})
        with self.assertRaises(ValidationError):
            rec.action_compute()
        score.marks = 60
        rec.action_compute()
        self.assertEqual(json.loads(rec.report)[0]["attainment_percent"], 100)
        self.assertFalse(rec.source_changed)
        exam.campus_reopen_reason = "Revaluation changes the source result."
        exam.action_campus_reopen()
        exam.campus_result_ids.marks = 70
        exam.action_campus_submit()
        exam.action_campus_lock()
        exam.action_campus_publish()
        self.assertTrue(rec.source_changed)
        with self.assertRaises(ValidationError):
            score.marks = 70
        with self.assertRaises(ValidationError):
            outcome.student_threshold = 40

    def test_anonymous_valuation_requires_independent_moderation(self):
        exam = self.published_exam()
        rec = self.env["campus.script.evaluation"].with_user(self.owner).create({"exam_id": exam.id, "student_id": self.student.id,
            "original_pdf": self.pdf, "redacted_pdf": self.pdf, "identity_checked": True, "evaluator_id": self.valuer.id})
        rec.action_assign()
        anonymous = rec.with_user(self.valuer)
        self.assertTrue(anonymous.read(["name", "redacted_pdf", "maximum"]))
        with self.assertRaises(AccessError):
            anonymous.read(["student_id", "original_pdf"])
        with self.assertRaises(AccessError):
            anonymous.search_count([("student_id", "=", self.student.id)])
        with self.assertRaises(AccessError):
            anonymous.write({"evaluator_id": self.owner.id})
        anonymous.write({"marks": 0, "feedback": "No answer meets the marking rubric."})
        anonymous.action_submit()
        rec.write({"moderation_marks": 55, "moderation_note": "Independent review confirms partial credit."})
        rec.action_moderate()
        rec.action_apply()
        rec.action_apply()
        self.assertEqual(exam.campus_result_ids.marks, 55)
        self.assertEqual(exam.campus_state, "published")
        self.assertEqual(rec.marks, 0)
        request = self.env["campus.script.recheck"].with_user(self.owner).create({"name": "Revaluation", "script_id": rec.id, "student_id": self.student.id,
            "reason": "Review the partial-credit rubric.", "evaluator_id": self.owner.id})
        request.action_assign()
        self.assertEqual(request.new_script_id.prior_id, rec)
        self.assertNotEqual(request.new_script_id.name, rec.name)

    def test_internship_logs_employer_review_and_completion(self):
        internship = self.env["campus.internship"].with_user(self.owner).create({"name": "Practical training", "student_id": self.student.id, "employer": "QA Employer",
            "supervisor": "QA Supervisor", "supervisor_email": "supervisor@example.test", "mentor_id": self.faculty.id,
            "date_from": self.today - timedelta(days=7), "date_to": self.today - timedelta(days=3), "required_hours": 20})
        internship.action_approve()
        line = self.env["campus.internship.week"].with_user(self.owner).create({"internship_id": internship.id, "week_start": self.today - timedelta(days=7), "hours": 20, "work": "Built and reviewed the training project."})
        line.action_submit()
        with self.assertRaises(ValidationError):
            internship.action_complete()
        line.write({"faculty_response": "Evidence and training hours checked."})
        line.action_approve()
        with self.assertRaises(ValidationError):
            line.write({"hours": 30})
        internship._employer_feedback(4, "Completed assigned tasks with good professional conduct.")
        self.assertFalse(internship.feedback_token)
        with self.assertRaises(ValidationError):
            internship._employer_feedback(5, "Attempt to send a second employer review.")
        internship.action_complete()
        self.assertEqual(internship.state, "completed")

    def test_alumni_booking_reservation_and_private_profile(self):
        alumni = self.env["campus.alumni"].create({"name": "QA Alumnus", "student_id": self.student.id, "graduation_year": 2025})
        profile = self.env["campus.mentor.profile"].with_user(self.owner).create({"name": "Verified alumnus", "alumni_id": alumni.id, "user_id": self.outsider.id,
            "industry": "Engineering", "skills": "Interviews, project planning", "bio": "College alumnus offering practical career guidance.", "consent": True})
        profile.action_activate()
        slot = self.env["campus.mentoring.slot"].with_user(self.owner).create({"mentor_id": profile.id,
            "date_from": datetime.combine(self.today + timedelta(days=1), time(9)), "date_to": datetime.combine(self.today + timedelta(days=1), time(10))})
        booking = self.env["campus.mentoring.booking"].with_user(self.owner).create({"name": "Career guidance", "student_id": self.student.id, "slot_id": slot.id, "goal": "Plan a technical interview preparation schedule."})
        self.assertEqual(slot.state, "reserved")
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env["campus.mentoring.booking"].with_user(self.owner).create({"name": "Duplicate request", "student_id": self.student.id, "slot_id": slot.id, "goal": "Attempt to reserve an occupied appointment."})
        booking.action_accept()
        self.assertEqual(slot.state, "booked")
        booking.action_decline()
        self.assertEqual(slot.state, "open")

    def test_research_budget_posted_costs_refund_and_close(self):
        vendor = self.env["res.partner"].create({"name": "QA research supplier"})
        payable = self.env["account.account"].create({"name": "Research payable", "code": "ADVPAY", "account_type": "liability_payable", "reconcile": True})
        expense = self.env["account.account"].create({"name": "Research expense", "code": "ADVEXP", "account_type": "expense"})
        vendor.property_account_payable_id = payable
        journal = self.env["account.journal"].create({"name": "Research purchases", "code": "ADVP", "type": "purchase", "default_account_id": expense.id})
        grant = self.env["campus.research.grant"].with_user(self.owner).create({"name": "Research award", "sponsor_id": vendor.id, "principal_id": self.researcher.id,
            "award_reference": "QA-AWARD", "award_pdf": self.pdf, "date_from": self.today - timedelta(days=30), "date_to": self.today, "proposed_budget": 100})
        grant.action_approve()
        self.assertTrue(grant.project_id)
        def bill(amount):
            return self.env["account.move"].with_user(self.accountant).create({"move_type": "in_invoice", "partner_id": vendor.id, "journal_id": journal.id,
                "invoice_date": self.today, "campus_research_grant_id": grant.id, "invoice_line_ids": [(0, 0, {"name": "Research supplies", "account_id": expense.id, "quantity": 1, "price_unit": amount, "tax_ids": [(5, 0, 0)]})]})
        first = bill(80)
        first.action_post()
        self.assertEqual(grant.spent, 80)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            bill(30).action_post()
        reversal = first._reverse_moves([{"date": self.today, "invoice_date": self.today}])
        self.assertEqual(reversal.campus_research_grant_id, grant)
        reversal.action_post()
        self.assertEqual(grant.spent, 0)
        self.env["campus.research.output"].with_user(self.researcher).create({"name": "Project report", "grant_id": grant.id, "evidence": self.pdf})
        grant.action_close()
        self.assertEqual(grant.state, "closed")
        with self.assertRaises(ValidationError), self.cr.savepoint():
            bill(1).action_post()

    def test_access_review_and_trusted_browser_revocation(self):
        target = self.outsider
        device, token = self.env["campus.trusted.device"].with_user(target)._enroll("QA browser")
        self.assertNotEqual(device.token_hash, token)
        device.with_user(self.security).action_approve()
        self.assertEqual(self.env["campus.trusted.device"].with_user(target)._current(token), device)
        target.with_user(self.security).sudo().write({"campus_require_device": True})
        review = self.env["campus.access.review"].with_user(self.security).create({"name": "End of employment", "user_id": target.id,
            "reviewer_id": self.security.id, "successor_id": self.owner.id, "due_date": self.today, "reason": "Employment ended; transfer open local work."})
        review.action_offboard()
        self.assertFalse(target.active)
        self.assertEqual(device.state, "revoked")
        self.assertTrue(json.loads(review.role_snapshot)["groups"])
        with self.assertRaises(ValidationError):
            review.write({"state": "draft"})

    def test_notifications_and_cross_role_boundaries(self):
        notice = self.env["campus.mobile.notice"].with_user(self.owner).create({"name": "QA notice", "user_id": self.outsider.id, "body": "Open your campus workspace."})
        notice.action_send()
        self.assertEqual(notice.state, "sent")
        with self.assertRaises(ValidationError):
            notice.action_send()
        for model in ("campus.access.review", "campus.backup.policy", "campus.credit.award", "campus.script.evaluation", "campus.research.grant"):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.outsider).search([])
        device, _token = self.env["campus.trusted.device"].with_user(self.outsider)._enroll("Notification browser")
        device.with_user(self.security).action_approve()
        with self.assertRaises(ValidationError):
            device.with_user(self.outsider)._subscribe({"endpoint": "http://127.0.0.1/internal", "keys": {"p256dh": "x" * 20, "auth": "a" * 20}}, "invalid")
        public_key = self.env["mail.partner.device"].with_user(self.outsider).get_web_push_vapid_public_key()
        device.with_user(self.outsider)._subscribe({"endpoint": "https://fcm.googleapis.com/fcm/send/synthetic-campus-test", "keys": {"p256dh": "x" * 87, "auth": "a" * 24}}, public_key)
        second = self.env["campus.mobile.notice"].with_user(self.owner).create({"name": "Private test title", "user_id": self.outsider.id, "body": "Private test body"})
        second.action_send()
        queued = self.env["mail.notification.web.push"].search([("user_device", "=", device.push_device_id.id)])
        self.assertEqual(len(queued), 1)
        self.assertNotIn("Private test", queued.payload)
        with self.assertRaises(ValidationError):
            device.push_device_id.write({"endpoint": "http://127.0.0.1/internal"})
        with self.assertRaises(ValidationError):
            device.push_device_id.write({"partner_id": self.owner.partner_id.id})
        native = device.push_device_id
        device.with_user(self.security).action_revoke()
        self.assertFalse(native.exists())

    def test_coe_preserves_its_workspace_and_exposes_authorized_results_tools(self):
        coe = new_test_user(self.env, login="advanced_coe", groups="ideastone_erp.group_coe_admin")
        overview = self.env["campus.dashboard"].with_user(coe).get_overview()
        self.assertEqual(len(overview["faculty_modules"]), 8)
        results = next(module for module in overview["faculty_modules"] if module["key"] == "coe-results")
        self.assertIn("Script evaluation", [item["label"] for item in results["items"]])
        self.assertIn("Outcome attainment", [item["label"] for item in results["items"]])

    def test_recovery_queue_ignores_forged_defaults_and_records_storage_failure(self):
        policy = self.env["campus.backup.policy"].create({"name": "Storage failure test", "verify_restore": False})
        with patch.dict(os.environ, CAMPUS_BACKUP_RECIPIENT="age1synthetic-test-recipient"):
            policy.with_context(default_name="f" * 32, default_state="done", default_verified=True).action_queue()
        run = policy.run_ids
        self.assertEqual(run.state, "queued")
        self.assertFalse(run.verified)
        self.assertNotEqual(run.name, "f" * 32)
        with patch("odoo.addons.ideastone_campus_advanced.models.backup.Path.mkdir", side_effect=PermissionError("Synthetic permission failure")), patch("odoo.addons.ideastone_campus_advanced.models.backup.subprocess.run") as process:
            run._execute()
            process.assert_not_called()
        self.assertEqual(run.state, "failed")
        self.assertIn("No production restore was attempted", run.details)
