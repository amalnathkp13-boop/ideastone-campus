import base64
import binascii

from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models


def require(env, *groups):
    if not env.su and not any(env.user.has_group(group) for group in groups):
        raise AccessError(_("Your college role cannot perform this action."))


OFFICE = ("ideastone_erp.group_mvp_registrar",)
FINANCE = ("ideastone_erp.group_mvp_accountant",)
REVIEW = (*OFFICE, "ideastone_erp.group_od_hod_approver")


def validate_pdf(value):
    if not value:
        return
    if len(value) > 7 * 1024 * 1024:
        raise ValidationError(_("PDF files must be at most 5 MB."))
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValidationError(_("Upload a valid PDF.")) from exc
    if not raw.startswith(b"%PDF-") or len(raw) > 5 * 1024 * 1024:
        raise ValidationError(_("Upload a PDF of at most 5 MB."))


class ServiceRecord(models.AbstractModel):
    _name = "campus.services.record"
    _description = "College service workflow record"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related="company_id.currency_id")

    def _protected(self):
        return {"state", "reviewed_by", "reviewed_on"}

    @api.model_create_multi
    def create(self, vals_list):
        if any("default_" + key in self.env.context for key in self._protected()):
            raise AccessError(_("Workflow evidence cannot be supplied through default values."))
        if any((set(vals) & self._protected()) - {"state"} or vals.get("state", "draft") != "draft" for vals in vals_list):
            raise AccessError(_("Create a draft and use the workflow actions."))
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) & self._protected():
            raise AccessError(_("Status and workflow evidence are maintained by the service actions."))
        self._lock()
        if "company_id" in vals and any(rec.company_id.id != vals["company_id"] for rec in self):
            raise ValidationError(_("Retain the original college."))
        return super().write(vals)

    def _lock(self):
        self.check_access_rights("write")
        self.check_access_rule("write")
        if self.ids:
            self.env.cr.execute(f'SELECT id FROM "{self._table}" WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(self.ids)])
            self.invalidate_recordset()

    def _system_write(self, vals):
        return super().write(vals)

    def unlink(self):
        self._lock()
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain submitted and processed service records."))
        return super().unlink()


class ServiceExport(models.TransientModel):
    _name = "campus.services.export"
    _description = "Download a college evidence export"

    file = fields.Binary(readonly=True)
    filename = fields.Char(readonly=True)
