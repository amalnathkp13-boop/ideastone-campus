from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo import Command

from .test_owner_mvp import OwnerMVPFixture


@tagged("post_install", "-at_install")
class TestStudentAcademicRecords(OwnerMVPFixture, TransactionCase):
    def test_electives_use_the_students_own_draft_and_native_approval(self):
        student = self.enrolled().student_id
        placement = student.course_detail_ids
        user = new_test_user(self.env, login="academic_elective_student", groups="base.group_portal",
                             partner_id=student.partner_id.id)
        student.user_id = user
        service = self.env["campus.student.portal"].with_user(user)
        elective = self.env["op.subject"].create({"name": "QA elective", "code": "QA-ELECT",
                                                   "subject_type": "elective", "campus_term_id": self.term.id})
        self.course.write({"subject_ids": [Command.link(elective.id)]})
        vals = {"student_id": student.id, "course_id": self.course.id, "batch_id": self.section.id,
                "compulsory_subject_ids": [Command.link(self.subject.id)]}
        registration = self.env["op.subject.registration"].create(vals)
        other = self.env["op.subject.registration"].create(dict(vals, student_id=self.enrolled().student_id.id))
        data = service._academic_records(service.snapshot(placement.id))
        self.assertEqual([row["id"] for row in data["registrations"]], [registration.id])
        self.assertTrue(data["registrations"][0]["editable"])
        self.assertEqual([row["id"] for row in data["offerings"]], [elective.id])
        with self.assertRaises(AccessError):
            service._submit_student_electives(placement.id, other.id, [elective.id])
        with self.assertRaises(ValidationError):
            service._submit_student_electives(placement.id, registration.id, [self.subject.id])
        service._submit_student_electives(placement.id, registration.id, [elective.id])
        service._submit_student_electives(placement.id, registration.id, [elective.id])
        self.assertEqual(registration.state, "submitted")
        self.assertEqual(other.state, "draft")
        registration.action_approve()
        self.assertIn(elective, placement.subject_ids)

    def test_confirmed_staff_and_completed_qualifications_are_student_scoped(self):
        student = self.enrolled().student_id
        other = self.enrolled().student_id
        user = new_test_user(self.env, login="academic_history_student", groups="base.group_portal",
                             partner_id=student.partner_id.id)
        student.user_id = user
        self.session()
        model = self.env["campus.student.education"].with_user(self.teacher).sudo()
        vals = {"name": "QA prior studies", "qualification": "Higher secondary", "institution": "QA School",
                "instruction_medium": "English", "completion_year": self.today.year - 1, "score": 86,
                "maximum": 100, "state": "done", "student_id": student.id}
        model.create(vals)
        model.create(dict(vals, qualification="Unfinished", state="planned"))
        model.create(dict(vals, student_id=other.id, qualification="Another student's qualification"))
        service = self.env["campus.student.portal"].with_user(user)
        data = service._academic_records(service.snapshot())
        self.assertEqual([(row["qualification"], row["medium"], row["score"]) for row in data["education"]],
                         [("Higher secondary", "English", 86)])
        self.assertIn(self.faculty.name, [row["faculty"] for row in data["staff"]])
