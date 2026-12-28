import math
import uuid

from odoo.addons.ideastone_campus_services.models.common import require, validate_pdf
from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models

EXAMS = "ideastone_erp.group_mvp_exams"


class ScriptEvaluation(models.Model):
    _name = "campus.script.evaluation"
    _description = "Anonymous answer-script evaluation and moderation"
    _check_company_auto = True
    # No mail.thread: evaluator access must never expose identity in message history.
    name = fields.Char(readonly=True, copy=False)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    exam_id = fields.Many2one("op.exam", required=True, check_company=True, groups=EXAMS)
    maximum = fields.Float(readonly=True, copy=False)
    student_id = fields.Many2one("op.student", required=True, check_company=True, groups=EXAMS)
    original_pdf = fields.Binary(attachment=False, required=True, groups=EXAMS)
    redacted_pdf = fields.Binary(attachment=False, required=True, string="Identity-redacted script PDF")
    identity_checked = fields.Boolean(string="Office confirms names/register numbers were removed", groups=EXAMS)
    evaluator_id = fields.Many2one("res.users", required=True, check_company=True)
    marks = fields.Float(string="Evaluator marks")
    score_entered = fields.Boolean(readonly=True, copy=False)
    feedback = fields.Text(string="Marking explanation")
    moderation_marks = fields.Float(string="Moderator's proposed marks", groups=EXAMS)
    moderation_note = fields.Text(groups=EXAMS)
    final_marks = fields.Float(readonly=True, copy=False)
    moderated_by = fields.Many2one("res.users", readonly=True, copy=False)
    prior_id = fields.Many2one("campus.script.evaluation", readonly=True, groups=EXAMS)
    state = fields.Selection([("draft", "Office redaction"), ("assigned", "Assigned anonymously"), ("marked", "Evaluator submitted"), ("moderated", "Moderated"), ("applied", "Applied to examination")], default="draft", required=True, copy=False)

    def _protected(self):
        return {"name", "state", "score_entered", "final_marks", "moderated_by", "prior_id", "maximum"}

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, access_rights_uid=None):
        if not self.env.su and not self.env.user.has_group(EXAMS):
            hidden = {"student_id", "exam_id", "original_pdf", "identity_checked", "prior_id"}
            if any(isinstance(term, (list, tuple)) and term and str(term[0]).split(".")[0] in hidden for term in domain) or any(field in (order or "") for field in hidden):
                raise AccessError(_("Evaluator searches cannot inspect script identity."))
        return super()._search(domain, offset=offset, limit=limit, order=order, access_rights_uid=access_rights_uid)

    @api.model_create_multi
    def create(self, vals_list):
        require(self.env, EXAMS)
        if any(set(vals) & self._protected() for vals in vals_list) or any("default_" + key in self.env.context for key in self._protected()):
            raise AccessError(_("Script references and workflow evidence are server assigned."))
        return super().create([dict(vals, name="SCRIPT-" + uuid.uuid4().hex[:16].upper(), maximum=self.env["op.exam"].browse(vals.get("exam_id")).total_marks) for vals in vals_list])

    def _lock(self):
        self.check_access_rights("write")
        self.check_access_rule("write")
        if self.ids:
            self.env.cr.execute("SELECT id FROM campus_script_evaluation WHERE id IN %s ORDER BY id FOR UPDATE", [tuple(self.ids)])
            self.invalidate_recordset()

    def write(self, vals):
        self._lock()
        if set(vals) & (self._protected() | {"exam_id", "student_id", "company_id"}):
            raise AccessError(_("Retain script identity and use the evaluation actions."))
        for rec in self:
            if rec.state == "draft":
                require(self.env, EXAMS)
                if set(vals) - {"original_pdf", "redacted_pdf", "identity_checked", "evaluator_id"}:
                    raise ValidationError(_("Prepare the redacted script before marking."))
            elif rec.state == "assigned" and rec.evaluator_id == self.env.user:
                if set(vals) - {"marks", "feedback"}:
                    raise AccessError(_("Evaluators can change only their marks and explanation."))
            elif rec.state == "marked":
                require(self.env, EXAMS)
                if set(vals) - {"moderation_marks", "moderation_note"}:
                    raise ValidationError(_("Retain the evaluator's original marks."))
            else:
                raise ValidationError(_("This evaluation is locked."))
        if "marks" in vals:
            vals = dict(vals, score_entered=True)
        return super().write(vals)

    @api.constrains("marks", "moderation_marks", "original_pdf", "redacted_pdf")
    def _check_marks(self):
        for rec in self.with_context(bin_size=False):
            values = (rec.marks, rec.moderation_marks) if self.env.user.has_group(EXAMS) or self.env.su else (rec.marks,)
            if not all(math.isfinite(value) and 0 <= value <= rec.maximum for value in values):
                raise ValidationError(_("Marks must be within this paper's maximum."))
            validate_pdf(rec.redacted_pdf)
            if self.env.user.has_group(EXAMS) or self.env.su:
                validate_pdf(rec.original_pdf)

    def action_assign(self):
        require(self.env, EXAMS)
        self._lock()
        for rec in self:
            if rec.state != "draft" or not rec.identity_checked or not rec.redacted_pdf or rec.evaluator_id.share or not rec.evaluator_id.active or rec.company_id not in rec.evaluator_id.company_ids or not (rec.evaluator_id.has_group(EXAMS) or rec.evaluator_id.has_group("ideastone_campus_advanced.group_valuer")):
                raise ValidationError(_("Review redaction and select a staff evaluator from this college."))
            if rec.student_id not in rec.exam_id.campus_result_ids.student_id:
                raise ValidationError(_("The student must be in the examination roster."))
            super(ScriptEvaluation, rec).write({"state": "assigned"})

    def action_submit(self):
        self._lock()
        if any(rec.state != "assigned" or rec.evaluator_id != self.env.user or not rec.score_entered or not (rec.feedback or "").strip() for rec in self):
            raise ValidationError(_("The assigned evaluator must enter marks, including zero, and an explanation."))
        super().write({"state": "marked"})

    def action_moderate(self):
        require(self.env, EXAMS)
        self._lock()
        if any(rec.state != "marked" or rec.evaluator_id == self.env.user or not (rec.moderation_note or "").strip() for rec in self):
            raise ValidationError(_("A different examination officer must moderate the submitted marks with a reason."))
        for rec in self:
            super(ScriptEvaluation, rec).write({"state": "moderated", "final_marks": rec.moderation_marks, "moderated_by": self.env.uid})

    def action_apply(self):
        require(self.env, EXAMS)
        self._lock()
        for rec in self:
            if rec.state == "applied":
                continue
            if rec.state != "moderated":
                raise ValidationError(_("Moderate the script before applying the mark."))
            exam = rec.exam_id
            exam._mvp_lock()
            was_published = exam.campus_managed and exam.campus_state == "published"
            if exam.campus_managed and exam.campus_state not in {"draft", "entry"}:
                exam.campus_reopen_reason = rec.moderation_note
                exam.action_campus_reopen()
            if exam.campus_managed:
                exam.action_campus_roster()
            result = exam.campus_result_ids.filtered(lambda line, target=rec.student_id: line.student_id == target)
            if len(result) != 1:
                raise ValidationError(_("Use an examination with one roster entry for this student."))
            result.write({"marks": rec.final_marks})
            if was_published:
                exam.action_campus_submit()
                exam.action_campus_lock()
                exam.action_campus_publish()
            super(ScriptEvaluation, rec).write({"state": "applied"})

    def unlink(self):
        require(self.env, EXAMS)
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain submitted valuation history."))
        return super().unlink()


class RevaluationRequest(models.Model):
    _name = "campus.script.recheck"
    _description = "Student revaluation request"
    _inherit = "campus.services.record"
    script_id = fields.Many2one("campus.script.evaluation", required=True, check_company=True)
    student_id = fields.Many2one("op.student", required=True, check_company=True)
    reason = fields.Text(required=True)
    evaluator_id = fields.Many2one("res.users", check_company=True, string="Different revaluation evaluator")
    new_script_id = fields.Many2one("campus.script.evaluation", readonly=True, copy=False)
    state = fields.Selection([("draft", "Requested"), ("assigned", "Revaluation assigned")], default="draft", required=True)
    _sql_constraints = [("request_once", "unique(script_id,student_id)", "This revaluation request is already recorded.")]

    def _protected(self):
        return super()._protected() | {"new_script_id"}

    def action_assign(self):
        require(self.env, EXAMS)
        self._lock()
        for rec in self:
            if rec.state != "draft" or rec.script_id.state != "applied" or rec.student_id != rec.script_id.student_id or not rec.evaluator_id or rec.evaluator_id == rec.script_id.evaluator_id:
                raise ValidationError(_("Select a different evaluator for this student's applied script."))
            original = rec.script_id.with_context(bin_size=False)
            new = self.env["campus.script.evaluation"].create({"exam_id": original.exam_id.id, "student_id": rec.student_id.id, "company_id": rec.company_id.id,
                "original_pdf": original.original_pdf, "redacted_pdf": original.redacted_pdf, "identity_checked": True, "evaluator_id": rec.evaluator_id.id})
            super(ScriptEvaluation, new).write({"prior_id": original.id})
            new.action_assign()
            rec._system_write({"new_script_id": new.id, "state": "assigned"})
