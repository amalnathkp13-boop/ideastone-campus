import base64
import csv
import io
import zipfile

from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models

from .common import OFFICE, REVIEW, require, validate_pdf


class Evidence(models.Model):
    _name = "campus.accreditation.evidence"
    _description = "Accreditation and institutional evidence"
    _inherit = "campus.services.record"
    _order = "deadline, id desc"

    department_id = fields.Many2one("op.department", required=True, check_company=True)
    year_id = fields.Many2one("op.academic.year", required=True, check_company=True)
    framework = fields.Selection([("internal", "Institutional"), ("naac", "NAAC"), ("nba", "NBA"), ("aishe", "AISHE")], default="internal", required=True)
    template_version = fields.Char(required=True, help="The college's reporting template/version; verify current external requirements before submission.")
    metric_code = fields.Char(required=True)
    assigned_id = fields.Many2one("res.users", default=lambda self: self.env.user, required=True, check_company=True)
    deadline = fields.Date(required=True)
    description = fields.Text(required=True)
    file = fields.Binary(attachment=False, string="Evidence PDF")
    filename = fields.Char()
    source = fields.Selection([("manual", "Document only"), ("students", "Student records"), ("faculty", "Faculty records"), ("results", "Published results")], default="manual", required=True)
    source_count = fields.Integer(readonly=True)
    counted_on = fields.Datetime(readonly=True)
    review_note = fields.Text()
    submitted_by = fields.Many2one("res.users", readonly=True, copy=False)
    submitted_on = fields.Datetime(readonly=True, copy=False)
    reviewed_by = fields.Many2one("res.users", readonly=True)
    reviewed_on = fields.Datetime(readonly=True)
    state = fields.Selection([("draft", "Draft"), ("submitted", "Awaiting review"), ("approved", "Approved"), ("returned", "Returned")], default="draft", required=True, tracking=True)
    missing_file = fields.Boolean(compute="_compute_missing", store=True)

    @api.depends("file")
    def _compute_missing(self):
        for rec in self:
            rec.missing_file = not rec.file

    def _protected(self):
        return super()._protected() | {"source_count", "counted_on", "submitted_by", "submitted_on"}

    @api.constrains("file", "assigned_id", "department_id", "year_id")
    def _check_evidence(self):
        for rec in self.with_context(bin_size=False):
            validate_pdf(rec.file)
            if rec.company_id not in rec.assigned_id.company_ids:
                raise ValidationError(_("Assign a staff member of this college."))

    def write(self, vals):
        if set(vals) & self._protected():
            return super().write(vals)
        self._lock()
        for rec in self:
            allowed = {"review_note", "message_follower_ids", "activity_ids"} if rec.state == "submitted" else {"message_follower_ids", "activity_ids"}
            if rec.state not in {"draft", "returned"} and set(vals) - allowed:
                raise ValidationError(_("Return submitted evidence before changing its contents."))
        return super().write(vals)

    def _source_action(self):
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        domain = [("company_id", "=", self.company_id.id)]
        if self.source == "students":
            model = "op.student.course"
            domain += [("academic_years_id", "=", self.year_id.id), ("course_id.department_id", "=", self.department_id.id)]
        elif self.source == "faculty":
            model = "op.faculty"
            domain += [("main_department_id", "=", self.department_id.id), ("active", "=", True)]
        elif self.source == "results":
            model = "op.result.line"
            domain += [("exam_id.campus_year_id", "=", self.year_id.id), ("exam_id.session_id.course_id.department_id", "=", self.department_id.id), ("exam_id.state", "=", "done")]
        else:
            raise ValidationError(_("Choose a source for the metric."))
        self.env[model].check_access_rights("read")
        return model, domain

    def action_source(self):
        model, domain = self._source_action()
        return {"type": "ir.actions.act_window", "name": self.name, "res_model": model, "view_mode": "tree,form", "domain": domain}

    def action_count(self):
        self._lock()
        for rec in self:
            if rec.state not in {"draft", "returned"}:
                raise ValidationError(_("Refresh metrics before submitting the evidence."))
            model, domain = rec._source_action()
            rec._system_write({"source_count": self.env[model].search_count(domain), "counted_on": fields.Datetime.now()})

    def action_submit(self):
        self._lock()
        for rec in self:
            if rec.state not in {"draft", "returned"} or not rec.file:
                raise ValidationError(_("Attach evidence to a draft or returned submission."))
            if rec.source != "manual":
                rec.action_count()
            rec._system_write({"state": "submitted", "submitted_by": self.env.uid, "submitted_on": fields.Datetime.now()})

    def _review(self, target):
        require(self.env, *REVIEW)
        self._lock()
        for rec in self:
            if rec.state != "submitted" or not (rec.review_note or "").strip():
                raise ValidationError(_("Review a submitted record and enter a review note."))
            if self.env.user in (rec.create_uid, rec.submitted_by):
                raise AccessError(_("A second staff member must review the submission."))
            if target == "approved" and not rec.submitted_by:
                raise ValidationError(_("Return this earlier submission for correction and resubmit it to record the submitter before approval."))
            if not self.env.user.has_group(OFFICE[0]) and rec.department_id != self.env.user.dept_id:
                raise AccessError(_("Department heads can review only their assigned department."))
            if target == "approved" and rec.source != "manual":
                model, domain = rec._source_action()
                rec._system_write({"source_count": self.env[model].search_count(domain), "counted_on": fields.Datetime.now()})
            rec._system_write({"state": target, "reviewed_by": self.env.uid, "reviewed_on": fields.Datetime.now()})

    def action_approve(self):
        self._review("approved")

    def action_return(self):
        self._review("returned")

    def action_export(self):
        require(self.env, *OFFICE)
        self.check_access_rights("read")
        self.check_access_rule("read")
        if not self or len(self) > 500 or any(rec.state != "approved" for rec in self):
            raise ValidationError(_("Select up to 500 approved evidence records."))
        text, binary = io.StringIO(), io.BytesIO()
        writer = csv.writer(text)
        writer.writerow(["Record", "College", "Department", "Year", "Framework", "Template version", "Metric", "Count", "Counted at", "Reviewer", "Reviewed at", "File"])
        total = 0
        with zipfile.ZipFile(binary, "w", zipfile.ZIP_DEFLATED) as archive:
            for record_id in self.ids:
                rec = self.browse(record_id).with_prefetch([record_id]).with_context(bin_size=False)
                raw = base64.b64decode(rec.file)
                total += len(raw)
                if total > 25 * 1024 * 1024:
                    raise ValidationError(_("Export at most 25 MB of evidence at a time. Select fewer records."))
                filename = f"evidence-{rec.id}.pdf"
                row = [rec.id, rec.company_id.name, rec.department_id.name, rec.year_id.name, rec.framework, rec.template_version,
                       rec.metric_code, rec.source_count if rec.source != "manual" else "", rec.counted_on or "", rec.reviewed_by.name, rec.reviewed_on, filename]
                writer.writerow(["'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value for value in row])
                archive.writestr(filename, raw)
            archive.writestr("manifest.csv", text.getvalue().encode("utf-8-sig"))
        export = self.env["campus.services.export"].create({"file": base64.b64encode(binary.getvalue()), "filename": "college-evidence.zip"})
        return {"type": "ir.actions.act_window", "res_model": export._name, "res_id": export.id, "view_mode": "form", "target": "new"}
