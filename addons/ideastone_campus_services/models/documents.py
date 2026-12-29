import base64
import secrets

from odoo.exceptions import ValidationError

from odoo import _, fields, models

from .common import OFFICE, require


class DocumentIssue(models.Model):
    _name = "campus.document.issue"
    _description = "Verified college document issued from a student request"
    _inherit = "campus.services.record"
    _order = "id desc"

    request_id = fields.Many2one("campus.service.request", required=True, check_company=True, ondelete="restrict")
    student_id = fields.Many2one(related="request_id.student_id", store=True)
    body = fields.Text(required=True, string="Reviewed certificate text")
    reference = fields.Char(readonly=True, copy=False)
    issued_on = fields.Date(readonly=True)
    issued_by = fields.Many2one("res.users", readonly=True)
    token = fields.Char(readonly=True, copy=False, index=True, groups="ideastone_erp.group_mvp_registrar")
    verification_url = fields.Char(compute="_compute_url")
    document = fields.Binary(attachment=False, readonly=True, copy=False)
    filename = fields.Char(readonly=True)
    revoke_reason = fields.Text()
    state = fields.Selection([("draft", "Office draft"), ("issued", "Issued"), ("revoked", "Revoked")], default="draft", required=True, tracking=True)
    _sql_constraints = [("document_request_unique", "unique(request_id)", "A verified document already exists for this request."), ("document_token_unique", "unique(token)", "Verification references must be unique.")]

    def _protected(self):
        return super()._protected() | {"reference", "issued_on", "issued_by", "token", "document", "filename"}

    def _compute_url(self):
        for rec in self:
            rec.verification_url = f"{rec.get_base_url()}/campus/document/verify/{rec.token}" if rec.token else ""

    def write(self, vals):
        self._lock()
        if "request_id" in vals or any(rec.state != "draft" for rec in self) and set(vals) - {"revoke_reason", "message_follower_ids", "activity_ids"}:
            raise ValidationError(_("Retain the original request and issued document. Revoke it with a reason if needed."))
        return super().write(vals)

    def action_issue(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state == "issued":
                continue
            rec.request_id._lock()
            if rec.state != "draft" or rec.request_id.state != "approved" or rec.request_id.portal_type_id.kind != "certificate" or not rec.student_id:
                raise ValidationError(_("Issue a document only for an approved student certificate request."))
            rec._system_write({"reference": f"DOC/{rec.company_id.id}/{rec.id:06d}", "issued_on": fields.Date.context_today(rec), "issued_by": self.env.uid, "token": secrets.token_urlsafe(32)})
            pdf, _format = self.env["ir.actions.report"].with_context(force_report_rendering=True)._render_qweb_pdf("ideastone_campus_services.report_document", res_ids=rec.ids)
            encoded = base64.b64encode(pdf)
            filename = f"college-document-{rec.id}.pdf"
            rec._system_write({"document": encoded, "filename": filename, "state": "issued"})
            rec.request_id.write({"portal_result_file": encoded, "portal_result_filename": filename, "portal_reply": _("Your reviewed college document is ready. Verify its current status using the link printed on the PDF.")})
            rec.request_id.action_portal_ready()

    def action_revoke(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state != "issued" or not (rec.revoke_reason or "").strip():
                raise ValidationError(_("Revoke an issued document with a reason."))
            rec._system_write({"state": "revoked"})
            rec.request_id.write({"portal_result_file": False, "portal_result_filename": False, "portal_reply": _("The issued document has been revoked. Contact the college office.")})


class StudentDocumentRequest(models.Model):
    _inherit = "campus.service.request"

    def action_prepare_verified_document(self):
        self.ensure_one()
        require(self.env, *OFFICE)
        self.check_access_rule("read")
        if self.state != "approved" or self.portal_type_id.kind != "certificate" or not self.student_id:
            raise ValidationError(_("Approve the student's certificate request first."))
        existing = self.env["campus.document.issue"].search([("request_id", "=", self.id)], limit=1)
        return {"type": "ir.actions.act_window", "name": _("Prepare verified college document"), "res_model": "campus.document.issue", "res_id": existing.id,
                "view_mode": "form", "context": {"default_request_id": self.id, "default_company_id": self.company_id.id,
                    "default_name": self.portal_type_id.name, "default_body": _("This is to certify that %s is a student of this institution.\n\nThe college office must review and complete this text before issuing.") % self.student_id.name}}
