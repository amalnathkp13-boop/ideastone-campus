from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models


class ExamSession(models.Model):
    _inherit = "op.exam.session"

    portal_apply_from = fields.Date(string="Applications open")
    portal_apply_until = fields.Date(string="Applications close")
    portal_online_exam = fields.Boolean(string="Online examination")

    @api.constrains("portal_apply_from", "portal_apply_until")
    def _check_application_dates(self):
        for session in self:
            start, end = session.portal_apply_from, session.portal_apply_until
            if bool(start) != bool(end) or (start and start > end):
                raise ValidationError(_("Set both application dates in chronological order."))


class StudentExamRequest(models.Model):
    _inherit = "campus.service.request"

    kind = fields.Selection(selection_add=[("exam_application", "Exam application")], ondelete={"exam_application": "set default"})
    portal_exam_session_id = fields.Many2one("op.exam.session", readonly=True, copy=False, ondelete="restrict")


class StudentRequestType(models.Model):
    _inherit = "campus.student.request.type"

    kind = fields.Selection(selection_add=[("exam_application", "Exam application")], ondelete={"exam_application": "set default"})


class StudentExamApplications(models.AbstractModel):
    _inherit = "campus.student.portal"

    def _open_exam_papers(self, student, placement):
        if not placement or placement.state != "running":
            return self.env["op.exam"].sudo().browse()
        today = fields.Date.context_today(self)
        scope = [("session_id.course_id", "=", placement.course_id.id),
                 ("session_id.active", "=", True), ("session_id.state", "=", "schedule"),
                 ("session_id.portal_apply_from", "<=", today), ("session_id.portal_apply_until", ">=", today),
                 ("start_time", ">", fields.Datetime.now())]
        if placement.academic_years_id:
            scope += ["|", ("session_id.campus_year_id", "=", False),
                      ("session_id.campus_year_id", "=", placement.academic_years_id.id)]
        return self._released_exams(student, placement, scope)

    def _exam_application_data(self, enrolment):
        student, placement = self._portal_context(enrolment)[:2]
        papers = self._open_exam_papers(student, placement)
        history = self._requests(student).filtered("portal_exam_session_id")
        if placement:
            history = history.filtered(lambda r: r.portal_exam_session_id.batch_id == placement.batch_id
                                       and r.portal_exam_session_id.course_id == placement.course_id
                                       and (not r.portal_exam_session_id.campus_year_id or not placement.academic_years_id
                                            or r.portal_exam_session_id.campus_year_id == placement.academic_years_id))
        states = dict(self.env["campus.service.request"]._fields["state"].selection)
        sessions = []
        if self._types(student).filtered(lambda t: t.code == "exam_application"):
            applied = history.filtered(lambda r: r.state not in ("cancelled", "rejected")).portal_exam_session_id
            for session in papers.session_id - applied:
                subjects = papers.filtered(lambda p, s=session: p.session_id == s).subject_id
                sessions.append({"id": session.id, "name": session.name, "deadline": self._dates(session.portal_apply_until),
                                 "subjects": ", ".join(subjects.mapped("name"))})
        return {"open": sessions, "history": [{"name": r.portal_exam_session_id.name, "reference": r.portal_reference,
                "status": states[r.state], "date": self._dates(r.date)} for r in history]}

    def _apply_for_exam(self, enrolment, session_id):
        student, placement = self._portal_context(enrolment)[:2]
        self._serialize(student)
        papers = self._open_exam_papers(student, placement).filtered(lambda p: p.session_id.id == int(session_id or 0))
        kind = self._types(student).filtered(lambda t: t.code == "exam_application")[:1]
        if not papers or not kind:
            raise AccessError(_("This examination is not accepting applications for your enrolment."))
        session = papers.session_id
        existing = self._requests(student).filtered(lambda r: r.portal_exam_session_id == session
                                                    and r.state not in ("cancelled", "rejected"))
        if existing:
            return
        record = self.env["campus.service.request"].sudo().create({
            "name": _("Exam application: %s", session.name), "description": ", ".join(papers.subject_id.mapped("name")),
            "student_id": student.id, "company_id": student.company_id.id, "requester_id": self.env.uid,
            "portal_type_id": kind.id, "kind": kind.kind, "portal_exam_session_id": session.id,
            "portal_requested_office": "examinations",
        })
        record.action_submit()

    def _create_request(self, student, payload):
        if self._types(student).filtered(lambda t: t.id == int(payload.get("type_id") or 0) and t.code == "exam_application"):
            raise ValidationError(_("Select an open session under Examinations & Results to apply."))
        return super()._create_request(student, payload)
