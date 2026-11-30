import base64

from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models

from .student_placements import check_pdf


class StudentIssuedCertificate(models.Model):
    _name = "campus.student.issued.certificate"
    _description = "Issued student certificate"
    _order = "issue_date desc, id desc"
    _check_company_auto = True

    name = fields.Char(string="Certificate title", required=True)
    company_id = fields.Many2one("res.company", string="College", required=True, default=lambda self: self.env.company)
    student_id = fields.Many2one("op.student", required=True, check_company=True, index=True, ondelete="restrict")
    kind = fields.Selection([("exam", "Examination"), ("event", "Special event")], required=True, default="exam")
    issue_date = fields.Date(required=True, default=fields.Date.context_today)
    document = fields.Binary(string="Certificate PDF", required=True, attachment=False, copy=False)
    state = fields.Selection([("draft", "Draft"), ("released", "Released")], required=True, default="draft", copy=False)

    @api.constrains("kind")
    def _check_event_issuer(self):
        if not self.env.su and any(record.kind == "event" for record in self):
            if not self.env.user.has_group("ideastone_erp.group_mvp_registrar"):
                raise AccessError(_("Only the registrar can issue special event certificates."))

    @api.constrains("document")
    def _check_certificate_pdf(self):
        for record in self.with_context(bin_size=False):
            try:
                raw = base64.b64decode(record.document or b"", validate=True)
            except ValueError as exc:
                raise ValidationError(_("Choose a valid PDF file.")) from exc
            check_pdf(raw)

    def action_release(self):
        self.write({"state": "released"})

    def action_withdraw(self):
        self.write({"state": "draft"})


class StudentPortalCertificates(models.AbstractModel):
    _inherit = "campus.student.portal"

    def _released_certificate_records(self, extra_domain):
        student = self._identity()
        return self._records("campus.student.issued.certificate", [
            ("student_id", "=", student.id), ("company_id", "=", student.company_id.id),
            ("state", "=", "released"), *extra_domain,
        ])

    def _issued_certificates(self, kind=None):
        records = self._released_certificate_records([("kind", "=", kind)] if kind else [])
        kinds = dict(records._fields["kind"]._description_selection(self.env))
        return [{
            "id": record.id, "name": record.name, "kind": record.kind,
            "kind_label": kinds[record.kind], "date": fields.Date.to_string(record.issue_date),
            "url": "/my/campus/student/download/certificate/%s" % record.id,
        } for record in records]

    def _download(self, kind, record_id):
        if kind != "certificate":
            return super()._download(kind, record_id)
        record = self._released_certificate_records([("id", "=", record_id)])
        if not record:
            raise AccessError(_("This certificate is not available to your account."))
        return base64.b64decode(record.with_context(bin_size=False).document), "certificate-%s.pdf" % record.id, "application/pdf"
