import json
import math

from odoo.addons.ideastone_campus_services.models.common import require
from odoo.exceptions import ValidationError

from odoo import _, api, fields, models


class CourseOutcome(models.Model):
    _name = "campus.course.outcome"
    _description = "College course outcome and benchmark"
    _check_company_auto = True
    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    subject_id = fields.Many2one("op.subject", required=True, check_company=True)
    code = fields.Char(required=True)
    description = fields.Text(required=True)
    student_threshold = fields.Float(default=60, required=True, string="Student score threshold (%)")
    cohort_target = fields.Float(default=70, required=True, string="Target students attaining outcome (%)")
    _sql_constraints = [("outcome_code", "unique(subject_id,code)", "Use a unique outcome code within the subject.")]

    @api.constrains("student_threshold", "cohort_target")
    def _check_percent(self):
        if any(not all(math.isfinite(value) and 0 <= value <= 100 for value in (rec.student_threshold, rec.cohort_target)) for rec in self):
            raise ValidationError(_("Outcome thresholds must be percentages from 0 to 100."))

    def write(self, vals):
        if self.env["campus.outcome.question"].search_count([("outcome_id", "in", self.ids), ("assessment_id.state", "=", "verified")]):
            raise ValidationError(_("Retain outcomes used by verified reports; create a new outcome version."))
        return super().write(vals)


class OutcomeAssessment(models.Model):
    _name = "campus.outcome.assessment"
    _description = "Outcome attainment from verified question marks"
    _inherit = "campus.services.record"
    exam_id = fields.Many2one("op.exam", required=True, check_company=True)
    question_ids = fields.One2many("campus.outcome.question", "assessment_id")
    score_ids = fields.One2many("campus.outcome.score", "assessment_id")
    report = fields.Text(readonly=True, copy=False)
    source_snapshot = fields.Text(readonly=True, copy=False)
    source_changed = fields.Boolean(compute="_compute_source_changed", string="Source results changed — create revised report")
    state = fields.Selection([("draft", "Question mapping / marks"), ("verified", "Verified attainment report")], default="draft", required=True, copy=False)

    def _protected(self):
        return super()._protected() | {"report", "source_snapshot"}

    def _source_values(self):
        self.ensure_one()
        return json.dumps({"maximum": self.exam_id.total_marks, "marks": sorted((row.student_id.id, row.marks) for row in self.exam_id.campus_result_ids)})

    @api.depends("source_snapshot", "exam_id.total_marks", "exam_id.campus_state", "exam_id.state", "exam_id.campus_result_ids.marks", "exam_id.campus_result_ids.student_id")
    def _compute_source_changed(self):
        for rec in self:
            rec.source_changed = bool(rec.source_snapshot and (rec._source_values() != rec.source_snapshot or rec.exam_id.state != "done" or rec.exam_id.campus_managed and rec.exam_id.campus_state != "published"))

    def write(self, vals):
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain a verified assessment; create a revised assessment instead."))
        return super().write(vals)

    def action_compute(self):
        require(self.env, "ideastone_erp.group_mvp_exams")
        self._lock()
        for rec in self:
            exam = rec.exam_id
            if rec.state != "draft" or exam.state != "done" or exam.campus_managed and exam.campus_state != "published":
                raise ValidationError(_("Verify attainment against a published examination."))
            if not rec.question_ids or abs(sum(rec.question_ids.mapped("maximum")) - exam.total_marks) > 0.001:
                raise ValidationError(_("Map every assessment mark; question maxima must sum to the paper maximum."))
            results = exam.campus_result_ids
            if not results:
                raise ValidationError(_("The published examination has no results."))
            scores = {(line.student_id.id, line.question_id.id): line.marks for line in rec.score_ids}
            expected = {(result.student_id.id, question.id) for result in results for question in rec.question_ids}
            if set(scores) != expected:
                raise ValidationError(_("Enter every student's question marks, including zeros, before calculating attainment."))
            for result in results:
                if abs(sum(scores[(result.student_id.id, question.id)] for question in rec.question_ids) - result.marks) > 0.001:
                    raise ValidationError(_("Question marks must reconcile exactly to each student's published paper total."))
            rows = []
            for outcome in rec.question_ids.outcome_id:
                questions = rec.question_ids.filtered(lambda question, target=outcome: question.outcome_id == target)
                maximum = sum(questions.mapped("maximum"))
                percentages = [sum(scores[(result.student_id.id, question.id)] for question in questions) * 100 / maximum for result in results]
                attained = sum(value >= outcome.student_threshold for value in percentages)
                rows.append({"outcome": outcome.code, "students": len(results), "attained": attained, "attainment_percent": attained * 100 / len(results),
                             "mean_score_percent": sum(percentages) / len(percentages), "threshold": outcome.student_threshold, "target": outcome.cohort_target,
                             "target_met": attained * 100 / len(results) >= outcome.cohort_target})
            rec._system_write({"report": json.dumps(rows, ensure_ascii=False, indent=2), "source_snapshot": rec._source_values(), "state": "verified"})


class OutcomeQuestion(models.Model):
    _name = "campus.outcome.question"
    _description = "Question-to-outcome mapping"
    _inherit = "campus.advanced.child"
    _parent_field = "assessment_id"
    _check_company_auto = True
    assessment_id = fields.Many2one("campus.outcome.assessment", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="assessment_id.company_id", store=True)
    name = fields.Char(required=True, string="Question code")
    outcome_id = fields.Many2one("campus.course.outcome", required=True, check_company=True)
    maximum = fields.Float(required=True)
    _sql_constraints = [("question_once", "unique(assessment_id,name)", "Use one row per question."), ("maximum_positive", "check(maximum > 0)", "Question maximum must be positive.")]

    @api.constrains("outcome_id", "assessment_id", "maximum")
    def _check_subject(self):
        if any(not math.isfinite(rec.maximum) or rec.maximum <= 0 or rec.outcome_id.subject_id != rec.assessment_id.exam_id.subject_id for rec in self):
            raise ValidationError(_("Map outcomes from this examination's subject."))


class OutcomeScore(models.Model):
    _name = "campus.outcome.score"
    _description = "Student question mark used for attainment"
    _inherit = "campus.advanced.child"
    _parent_field = "assessment_id"
    _check_company_auto = True
    assessment_id = fields.Many2one("campus.outcome.assessment", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="assessment_id.company_id", store=True)
    question_id = fields.Many2one("campus.outcome.question", required=True, ondelete="cascade", check_company=True)
    student_id = fields.Many2one("op.student", required=True, check_company=True)
    marks = fields.Float(required=True)
    _sql_constraints = [("question_student_once", "unique(question_id,student_id)", "A student's question mark must appear only once.")]

    @api.constrains("marks", "question_id", "assessment_id")
    def _check_marks(self):
        if any(not math.isfinite(rec.marks) or not 0 <= rec.marks <= rec.question_id.maximum or rec.question_id.assessment_id != rec.assessment_id for rec in self):
            raise ValidationError(_("Use a question from this assessment and marks within its maximum."))
