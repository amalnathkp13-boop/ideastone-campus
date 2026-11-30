from collections import defaultdict

from odoo.exceptions import AccessError, ValidationError

from odoo import Command, _, fields, models


class StudentEducation(models.Model):
    _inherit = "campus.student.education"

    instruction_medium = fields.Char("Medium of instruction")


class StudentElectiveRegistration(models.Model):
    _inherit = "op.subject.registration"

    campus_portal_enrolment_id = fields.Many2one(
        "op.student.course", string="Submitting enrolment", readonly=True, copy=False, ondelete="restrict")

    def action_approve(self):
        # Native approval searches by course only. Portal submissions must update
        # the original enrolment even when a student has moved to another batch.
        portal_registrations = self.filtered("campus_portal_enrolment_id")
        super(StudentElectiveRegistration, self - portal_registrations).action_approve()
        for registration in portal_registrations:
            placement = registration.campus_portal_enrolment_id
            if (placement.student_id != registration.student_id or placement.course_id != registration.course_id
                    or placement.batch_id != registration.batch_id or placement.state != "running"):
                raise ValidationError(_("The submitting enrolment has changed. Review this registration before approving."))
            subjects = registration.compulsory_subject_ids | registration.elective_subject_ids
            placement.write({"subject_ids": [Command.set(subjects.ids)]})
            registration.state = "approved"


class StudentAcademicRecords(models.AbstractModel):
    _inherit = "campus.student.portal"

    def _elective_offerings(self, placement):
        return placement.course_id.subject_ids.filtered(
            lambda subject: subject.active and subject.subject_type == "elective"
            and (not subject.company_id or subject.company_id == placement.company_id)
            and (not subject.campus_term_id or subject.campus_term_id == placement.academic_term_id)
        ).sorted(lambda subject: (subject.code or "", subject.name))

    def _registration_scope(self, student, placement):
        return [("student_id", "=", student.id), ("course_id", "=", placement.course_id.id),
                ("batch_id", "=", placement.batch_id.id)]

    def _academic_records(self, snapshot):
        student, placement = self._portal_context(snapshot["placement"]["id"])[:2]
        staff = defaultdict(set)
        for period in snapshot["schedule"]:
            if period["status"] == "confirm" and period["faculty"]:
                staff[period["code"]].add(period["faculty"])
        education = self._records("campus.student.education", [
            ("student_id", "=", student.id), ("company_id", "=", student.company_id.id), ("state", "=", "done"),
        ], order="completion_year desc, id desc")
        # The ORM exposes an unset Float as 0. Preserve a genuinely recorded zero.
        scored = set()
        if education:
            education.flush_recordset(["score"])
            self.env.cr.execute("SELECT id FROM campus_student_education WHERE id IN %s AND score IS NOT NULL",
                                [tuple(education.ids)])
            scored = {row[0] for row in self.env.cr.fetchall()}
        offerings = self._elective_offerings(placement)
        registrations = self._records("op.subject.registration", self._registration_scope(student, placement),
                                      order="id desc") if placement and placement.batch_id else self.env["op.subject.registration"]
        can_submit = bool(placement and placement.state == "running" and offerings)
        company_scope = [("company_id", "in", [False, student.company_id.id])]
        enrolled = placement.subject_ids.filtered_domain(company_scope + [("subject_type", "=", "elective")])
        registration_rows = []
        for registration in registrations:
            choices = registration.elective_subject_ids.filtered_domain(company_scope)
            registration_rows.append({
                "id": registration.id, "name": registration.name, "status": registration.state,
                "choices": choices.mapped("name"), "choice_ids": choices.ids,
                "editable": can_submit and registration.state == "draft",
            })
        return {
            "staff": [{"code": row["code"], "name": row["name"], "faculty": ", ".join(sorted(staff[row["code"]]))}
                      for row in snapshot["subjects"]],
            "education": [{"qualification": item.qualification, "institution": item.institution,
                           "medium": item.instruction_medium, "board": item.board,
                           "year": item.completion_year, "score": item.score if item.id in scored else None,
                           "maximum": item.maximum} for item in education],
            "offerings": [{"id": item.id, "name": item.name, "code": item.code} for item in offerings],
            "enrolled": enrolled.mapped("name"),
            "registrations": registration_rows,
        }

    def _submit_student_electives(self, enrolment, registration_id, subject_ids):
        student, placement = self._portal_context(enrolment)[:2]
        try:
            registration_id = int(registration_id)
            selected_ids = {int(value) for value in subject_ids}
        except (ValueError, TypeError) as exc:
            raise ValidationError(_("Choose a valid elective registration and subjects.")) from exc
        if not placement or not placement.batch_id:
            raise AccessError(_("No eligible enrolment was found."))
        registration = self.env["op.subject.registration"].sudo().search(
            self._registration_scope(student, placement) + [("id", "=", registration_id)], limit=1)
        if not registration:
            raise AccessError(_("This registration is unavailable for your enrolment."))
        self.env.cr.execute("SELECT id FROM op_subject_registration WHERE id = %s FOR UPDATE", [registration.id])
        registration.invalidate_recordset(["state", "elective_subject_ids"])
        if registration.state == "submitted" and set(registration.elective_subject_ids.ids) == selected_ids:
            return
        if registration.state != "draft" or placement.state != "running":
            raise ValidationError(_("This registration is closed for student selections."))
        offerings = self._elective_offerings(placement)
        if not selected_ids or not selected_ids.issubset(offerings.ids):
            raise ValidationError(_("Select one or more electives offered for your enrolment."))
        selected = offerings.filtered(lambda subject: subject.id in selected_ids)
        if registration.min_unit_load or registration.max_unit_load:
            subjects = registration.compulsory_subject_ids | selected
            if any(subject.campus_credits <= 0 for subject in subjects):
                raise ValidationError(_("Ask the academic office to complete the course credits before submitting."))
            credits = sum(subjects.mapped("campus_credits"))
            if credits < registration.min_unit_load or (registration.max_unit_load and credits > registration.max_unit_load):
                raise ValidationError(_("The selected subjects fall outside the registration's permitted credit load."))
        registration.write({"elective_subject_ids": [Command.set(selected.ids)], "campus_portal_enrolment_id": placement.id})
        registration.action_submitted()
