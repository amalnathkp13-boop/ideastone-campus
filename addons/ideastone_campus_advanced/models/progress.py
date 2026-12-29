import json
import math

from odoo.addons.ideastone_campus_services.models.common import OFFICE, require, validate_pdf
from odoo.exceptions import ValidationError

from odoo import _, api, fields, models


class GraduationPlan(models.Model):
    _name = "campus.graduation.plan"
    _description = "Versioned college graduation rules"
    _inherit = "campus.services.record"

    course_id = fields.Many2one("op.course", required=True, check_company=True)
    version = fields.Char(required=True)
    minimum_credits = fields.Float(required=True)
    elective_credits = fields.Float(default=0)
    line_ids = fields.One2many("campus.graduation.subject", "plan_id")
    state = fields.Selection([("draft", "Draft policy"), ("active", "Approved college policy")], default="draft", required=True, copy=False)

    @api.constrains("minimum_credits", "elective_credits")
    def _check_values(self):
        if any(not math.isfinite(rec.minimum_credits) or not math.isfinite(rec.elective_credits) or not 0 <= rec.elective_credits <= rec.minimum_credits or rec.minimum_credits <= 0 for rec in self):
            raise ValidationError(_("Use a positive credit requirement and an elective requirement within it."))

    def write(self, vals):
        if any(rec.state == "active" for rec in self):
            raise ValidationError(_("Create a new policy version to change approved graduation rules."))
        return super().write(vals)

    def action_activate(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if not rec.line_ids or sum(rec.line_ids.mapped("credits")) < rec.minimum_credits or sum(rec.line_ids.filtered(lambda line: line.kind == "elective").mapped("credits")) < rec.elective_credits:
                raise ValidationError(_("The curriculum must supply the required credits."))
            rec._system_write({"state": "active"})

    def _progress_for(self, student):
        self.ensure_one()
        self._check_student(student)
        awards = self.env["campus.credit.award"].search([("student_id", "=", student.id), ("plan_id", "=", self.id), ("state", "=", "verified")]).filtered("source_valid")
        passed = set(awards.subject_id.ids)
        earned = sum(line.credits for line in self.line_ids if line.subject_id.id in passed)
        electives = sum(line.credits for line in self.line_ids if line.kind == "elective" and line.subject_id.id in passed)
        missing = self.line_ids.filtered(lambda line: line.kind == "core" and line.subject_id.id not in passed)
        reasons = [_('Required subject not passed: %s') % line.subject_id.name for line in missing]
        if earned < self.minimum_credits:
            reasons.append(_("Credits still required: %s") % (self.minimum_credits - earned))
        if electives < self.elective_credits:
            reasons.append(_("Elective credits still required: %s") % (self.elective_credits - electives))
        return {"eligible": not reasons, "earned": earned, "required": self.minimum_credits, "electives": electives,
                "reasons": reasons, "policy": self.version, "award_ids": awards.ids}

    def _check_student(self, student):
        self.ensure_one()
        if student.company_id != self.company_id or not self.env["op.student.course"].search_count([("student_id", "=", student.id), ("course_id", "=", self.course_id.id)]):
            raise ValidationError(_("The student must have an enrolment in this college and curriculum course."))


class GraduationSubject(models.Model):
    _name = "campus.graduation.subject"
    _description = "Curriculum subject and credits"
    _inherit = "campus.advanced.child"
    _check_company_auto = True
    plan_id = fields.Many2one("campus.graduation.plan", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="plan_id.company_id", store=True)
    subject_id = fields.Many2one("op.subject", required=True, check_company=True)
    kind = fields.Selection([("core", "Required core"), ("elective", "Elective")], default="core", required=True)
    credits = fields.Float(default=3, required=True)
    _sql_constraints = [("subject_once", "unique(plan_id,subject_id)", "A subject can appear only once in a curriculum."), ("credits_positive", "check(credits > 0 AND credits <= 30)", "Use 0–30 positive credits per subject.")]

    @api.constrains("credits")
    def _check_credits(self):
        if any(not math.isfinite(rec.credits) or not 0 < rec.credits <= 30 for rec in self):
            raise ValidationError(_("Use finite, positive subject credits up to 30."))


class CreditAward(models.Model):
    _name = "campus.credit.award"
    _description = "Verified academic credit award"
    _inherit = "campus.services.record"

    plan_id = fields.Many2one("campus.graduation.plan", required=True, check_company=True)
    student_id = fields.Many2one("op.student", required=True, check_company=True)
    subject_id = fields.Many2one("op.subject", required=True, check_company=True)
    result_id = fields.Many2one("op.result.line", check_company=True, string="Published final examination result")
    evidence = fields.Binary(attachment=False, string="Transfer / official transcript PDF")
    review_note = fields.Text(required=True)
    withdrawal_note = fields.Text()
    reviewed_by = fields.Many2one("res.users", readonly=True, copy=False)
    reviewed_on = fields.Datetime(readonly=True, copy=False)
    source_valid = fields.Boolean(compute="_compute_source_valid", string="Source result still valid")
    state = fields.Selection([("draft", "Pending verification"), ("verified", "Credit verified"), ("withdrawn", "Withdrawn")], default="draft", required=True, copy=False)
    def init(self):
        self.env.cr.execute("ALTER TABLE campus_credit_award DROP CONSTRAINT IF EXISTS campus_credit_award_credit_once")
        self.env.cr.execute("CREATE UNIQUE INDEX IF NOT EXISTS campus_credit_award_current_unique ON campus_credit_award(plan_id,student_id,subject_id) WHERE state != 'withdrawn'")

    @api.depends("result_id.marks", "result_id.exam_id.state", "result_id.exam_id.campus_state", "result_id.exam_id.min_marks")
    def _compute_source_valid(self):
        for rec in self:
            exam = rec.result_id.exam_id
            rec.source_valid = not rec.result_id or (exam.state == "done" and (not exam.campus_managed or exam.campus_state == "published") and rec.result_id.marks >= exam.min_marks)

    def write(self, vals):
        if any(rec.state != "draft" for rec in self) and set(vals) - {"withdrawal_note"}:
            raise ValidationError(_("Withdraw an incorrect award; retain its verification evidence."))
        return super().write(vals)

    def action_verify(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self.with_context(bin_size=False):
            rec.plan_id._check_student(rec.student_id)
            if rec.state != "draft" or rec.plan_id.state != "active" or rec.subject_id not in rec.plan_id.line_ids.subject_id or not (rec.review_note or "").strip():
                raise ValidationError(_("Review a draft award against an active curriculum."))
            if rec.result_id:
                result = rec.result_id
                exam = result.exam_id
                if result.student_id != rec.student_id or exam.subject_id != rec.subject_id or exam.session_id.course_id != rec.plan_id.course_id or exam.state != "done" or exam.campus_managed and exam.campus_state != "published" or exam.campus_exam_kind not in {"university", "autonomous"} or result.marks < exam.min_marks:
                    raise ValidationError(_("Use this student's passing, published final university/autonomous examination result."))
            elif not rec.evidence:
                raise ValidationError(_("A transferred credit needs an official transcript PDF and a verification reason."))
            validate_pdf(rec.evidence)
            rec._system_write({"state": "verified", "reviewed_by": self.env.uid, "reviewed_on": fields.Datetime.now()})

    def action_withdraw(self):
        require(self.env, *OFFICE)
        self._lock()
        if any(rec.state != "verified" or not (rec.withdrawal_note or "").strip() for rec in self):
            raise ValidationError(_("Record a withdrawal reason for a verified award."))
        self._system_write({"state": "withdrawn"})


class GraduationCheck(models.Model):
    _name = "campus.graduation.check"
    _description = "Explained graduation eligibility review"
    _inherit = "campus.services.record"
    plan_id = fields.Many2one("campus.graduation.plan", required=True, check_company=True)
    student_id = fields.Many2one("op.student", required=True, check_company=True)
    explanation = fields.Text(readonly=True, copy=False)
    eligible = fields.Boolean(readonly=True, copy=False)
    checked_on = fields.Datetime(readonly=True, copy=False)
    state = fields.Selection([("draft", "Not checked"), ("checked", "Checked — college review required")], default="draft", required=True, copy=False)

    def _protected(self):
        return super()._protected() | {"explanation", "eligible", "checked_on"}

    def write(self, vals):
        if any(rec.state == "checked" for rec in self):
            raise ValidationError(_("Retain the eligibility snapshot; create a new check to refresh it."))
        return super().write(vals)

    def action_check(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state != "draft" or rec.plan_id.state != "active":
                raise ValidationError(_("Select an approved college curriculum."))
            data = rec.plan_id._progress_for(rec.student_id)
            rec._system_write({"explanation": json.dumps(data, ensure_ascii=False, indent=2), "eligible": data["eligible"], "checked_on": fields.Datetime.now(), "state": "checked"})
