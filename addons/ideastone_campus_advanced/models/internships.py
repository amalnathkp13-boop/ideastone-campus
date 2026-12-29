import math
import secrets
from datetime import timedelta

from odoo.addons.ideastone_campus_services.models.common import OFFICE, require, validate_pdf
from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models


class Internship(models.Model):
    _name = "campus.internship"
    _description = "Reviewed student internship and employer outcome"
    _inherit = "campus.services.record"
    student_id = fields.Many2one("op.student", required=True, check_company=True)
    employer = fields.Char(required=True)
    supervisor = fields.Char(required=True)
    supervisor_email = fields.Char(required=True)
    mentor_id = fields.Many2one("op.faculty", check_company=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    required_hours = fields.Float(default=160, required=True)
    weekly_ids = fields.One2many("campus.internship.week", "internship_id")
    feedback_score = fields.Integer(readonly=True, copy=False)
    employer_feedback = fields.Text(readonly=True, copy=False)
    feedback_token = fields.Char(readonly=True, copy=False, groups="ideastone_erp.group_mvp_registrar")
    feedback_url = fields.Char(compute="_feedback_url", groups="ideastone_erp.group_mvp_registrar")
    state = fields.Selection([("draft", "Student proposal"), ("active", "College approved"), ("completed", "Verified completion")], default="draft", required=True, copy=False)

    def _protected(self):
        return super()._protected() | {"feedback_score", "employer_feedback", "feedback_token"}

    def _feedback_url(self):
        for rec in self:
            rec.feedback_url = f"{rec.get_base_url()}/campus/internship/review/{rec.feedback_token}" if rec.feedback_token else ""

    @api.constrains("date_from", "date_to", "required_hours", "supervisor_email")
    def _check_values(self):
        if any(rec.date_to < rec.date_from or (rec.date_to - rec.date_from).days > 730 or not math.isfinite(rec.required_hours) or not 0 < rec.required_hours <= 5000 or "@" not in rec.supervisor_email for rec in self):
            raise ValidationError(_("Check the internship dates (maximum two years), required hours and supervisor email."))

    def write(self, vals):
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain an approved internship's dates, employer and supervision details."))
        return super().write(vals)

    def action_approve(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state != "draft" or not rec.mentor_id or not rec.mentor_id.active or rec.mentor_id.company_id != rec.company_id:
                raise ValidationError(_("Approve a draft internship after verifying the employer and supervisor."))
            rec._system_write({"state": "active", "feedback_token": secrets.token_urlsafe(32)})

    def _employer_feedback(self, score, feedback):
        self.ensure_one()
        self._lock()
        try:
            score = int(score)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_("Select a score from 1 to 5.")) from exc
        if self.state != "active" or self.feedback_score or not 1 <= score <= 5 or not isinstance(feedback, str) or not 10 <= len(feedback.strip()) <= 3000:
            raise ValidationError(_("Submit one employer review with a 1–5 score and 10–3000 characters of feedback."))
        self._system_write({"feedback_score": score, "employer_feedback": feedback.strip(), "feedback_token": False})

    def action_complete(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state != "active" or rec.date_to > fields.Date.context_today(rec) or not rec.feedback_score:
                raise ValidationError(_("Complete the internship after its end date and employer review."))
            expected = set()
            monday = rec.date_from - timedelta(days=rec.date_from.weekday())
            while monday <= rec.date_to:
                expected.add(monday)
                monday += timedelta(days=7)
            accepted = rec.weekly_ids.filtered(lambda line: line.state == "approved")
            if set(accepted.mapped("week_start")) != expected or sum(accepted.mapped("hours")) < rec.required_hours:
                raise ValidationError(_("Approve every weekly log and verify the required total hours."))
            rec._system_write({"state": "completed"})


class InternshipWeek(models.Model):
    _name = "campus.internship.week"
    _description = "Student weekly internship log and faculty review"
    _check_company_auto = True
    internship_id = fields.Many2one("campus.internship", required=True, ondelete="restrict")
    company_id = fields.Many2one(related="internship_id.company_id", store=True)
    week_start = fields.Date(required=True, string="Week starting Monday")
    hours = fields.Float(required=True)
    work = fields.Text(required=True, string="Work completed and skills practised")
    evidence = fields.Binary(attachment=False)
    faculty_response = fields.Text()
    reviewed_by = fields.Many2one("res.users", readonly=True, copy=False)
    state = fields.Selection([("draft", "Draft"), ("submitted", "Awaiting mentor"), ("approved", "Approved"), ("returned", "Returned")], default="draft", required=True)
    _sql_constraints = [("week_once", "unique(internship_id,week_start)", "Update the existing weekly log instead of submitting twice.")]

    @api.constrains("week_start", "hours", "evidence")
    def _check_week(self):
        for rec in self.with_context(bin_size=False):
            internship = rec.internship_id
            first = internship.date_from - timedelta(days=internship.date_from.weekday())
            if rec.week_start.weekday() or not first <= rec.week_start <= internship.date_to or not math.isfinite(rec.hours) or not 0 <= rec.hours <= 80:
                raise ValidationError(_("Use a Monday within the internship period and 0–80 hours."))
            validate_pdf(rec.evidence)

    @api.model_create_multi
    def create(self, vals_list):
        if any(set(vals) & {"state", "reviewed_by"} for vals in vals_list) or "default_state" in self.env.context or "default_reviewed_by" in self.env.context:
            raise AccessError(_("Weekly logs start in draft; use submit and review actions."))
        records = super().create(vals_list)
        if any(rec.internship_id.state != "active" for rec in records):
            raise ValidationError(_("Add logs only to a college-approved internship."))
        return records

    def write(self, vals):
        self.check_access_rule("write")
        if set(vals) & {"state", "reviewed_by", "internship_id", "company_id", "week_start"}:
            raise AccessError(_("Retain weekly log identity and use the review actions."))
        for rec in self:
            rec.internship_id._lock()
            if rec.internship_id.state != "active" or rec.state == "approved":
                raise ValidationError(_("Retain approved logs and completed internship evidence."))
            if "faculty_response" in vals and not self.env.su and not self.env.user.has_group("ideastone_erp.group_mvp_registrar") and rec.internship_id.mentor_id.user_id != self.env.user:
                raise AccessError(_("Only the assigned mentor may record the faculty response."))
            if rec.state not in {"draft", "returned"} and set(vals) != {"faculty_response"}:
                raise ValidationError(_("Retain submitted logs; return them for correction."))
        return super().write(vals)

    def action_submit(self):
        self.check_access_rights("write")
        self.check_access_rule("write")
        for rec in self:
            rec.internship_id._lock()
            if rec.state not in {"draft", "returned"} or rec.internship_id.state != "active" or len((rec.work or "").strip()) < 10:
                raise ValidationError(_("Describe the completed work before submitting an active internship log."))
            super(InternshipWeek, rec).write({"state": "submitted"})

    def _review(self, target):
        self.check_access_rights("write")
        self.check_access_rule("write")
        for rec in self:
            rec.internship_id._lock()
            if not self.env.user.has_group("ideastone_erp.group_mvp_registrar") and rec.internship_id.mentor_id.user_id != self.env.user:
                raise AccessError(_("Only the assigned faculty mentor or registrar can review this log."))
            if rec.state != "submitted" or not (rec.faculty_response or "").strip():
                raise ValidationError(_("Review a submitted log and record a response."))
            super(InternshipWeek, rec).write({"state": target, "reviewed_by": self.env.uid})

    def action_approve(self):
        self._review("approved")

    def action_return(self):
        self._review("returned")

    def unlink(self):
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain submitted internship history."))
        return super().unlink()
