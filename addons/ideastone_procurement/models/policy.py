import base64
import binascii
import math

from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models

ROLES = {
    "hod": "ideastone_erp.group_mvp_hod",
    "manager": "ideastone_erp.group_manager",
    "principal": "ideastone_principal.group_principal",
    "management": "ideastone_erp.group_mvp_owner",
}
HRD_GROUP = "ideastone_erp.group_people"
FACULTY_REQUESTER = "ideastone_procurement.group_requester"
NATIVE_PURCHASE_USER = "purchase.group_purchase_user"
FACULTY_SIGNATURES = ("hod", "principal", "management")
FACULTY_OUTCOMES = {
    "draft": ("Draft", {"draft"}),
    "pending": ("Pending approval", {"hod", "manager", "principal", "management"}),
    "approved": ("Approved", {"raise_indent", "indent_approved", "collecting", "vendor_review",
                              "vendor_approved", "po_created"}),
    "returned": ("Returned for correction", {"returned"}),
    "rejected": ("Not approved", {"rejected", "cancelled"}),
}
STAGES = [
    ("draft", "Draft"), ("hod", "Pending HOD signature"), ("manager", "Pending Manager signature"),
    ("principal", "Pending Principal signature"), ("management", "Pending Management approval"),
    ("raise_indent", "Approved · HOD to raise indent"),
    ("indent_approved", "Indent approved · assign coordinator"), ("collecting", "Collecting vendor quotations"),
    ("vendor_review", "Quotations submitted · Management review"), ("vendor_approved", "Vendor approved"),
    ("po_created", "Purchase order prepared"), ("returned", "Returned for correction"),
    ("rejected", "Rejected"), ("cancelled", "Cancelled"),
]


class ProcurementReadonlyGuard(models.AbstractModel):
    _inherit = "base"

    def _mvp_readonly_guard(self):
        # Existing HOD/Principal reporting roles remain read-only everywhere else.
        # These models implement explicit authority, stage and immutable-history checks.
        if self._name in {"campus.procurement.policy", "campus.procurement.audit", "campus.procurement.line",
                          "campus.procurement.quotation", "campus.procurement.quotation.line",
                          "campus.procurement.decision", "campus.procurement.export"}:
            return
        if self._name == "campus.purchase.request" and (not self or all(self.mapped("procurement_workflow"))):
            return
        return super()._mvp_readonly_guard()


def positive_number(value, label, zero=True):
    if not math.isfinite(value) or value < 0 or (not zero and value <= 0):
        raise ValidationError(_("%s must be a finite, positive value.", label))


def discard_empty_chatter(values):
    # Native Odoo form creation includes empty chatter defaults. No client-provided history is accepted.
    for key in ("message_follower_ids", "message_ids", "activity_ids"):
        if key in values and not values[key]:
            values.pop(key)


def validate_document(data, filename):
    if not data:
        return
    try:
        content = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValidationError(_("Upload a valid PDF, PNG or JPEG document.")) from exc
    extension = (filename or "").rsplit(".", 1)[-1].lower()
    valid = (extension == "pdf" and content.startswith(b"%PDF-")) or (
        extension == "png" and content.startswith(b"\x89PNG\r\n\x1a\n")) or (
        extension in {"jpg", "jpeg"} and content.startswith(b"\xff\xd8\xff"))
    if not valid or len(content) > 10 * 1024 * 1024:
        raise ValidationError(_("Use a PDF, PNG or JPEG document of up to 10 MB."))


class ProcurementPolicy(models.Model):
    _name = "campus.procurement.policy"
    _description = "Department procurement approval policy"
    _inherit = ["mail.thread"]
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    department_id = fields.Many2one("op.department", required=True, check_company=True)
    hod_user_id = fields.Many2one("res.users", required=True, tracking=True)
    manager_user_id = fields.Many2one("res.users", string="Manager (earlier workflow)", tracking=True)
    principal_user_id = fields.Many2one("res.users", required=True, tracking=True)
    management_user_id = fields.Many2one("res.users", required=True, tracking=True)
    allow_nonlowest = fields.Boolean("Allow justified selection above the lowest eligible quote", default=False, tracking=True)
    charge_product_id = fields.Many2one("product.product", string="Freight / additional charge product", check_company=True)

    _sql_constraints = [("department_unique", "unique(company_id, department_id)",
                         "Configure one procurement policy per college department.")]

    @api.constrains("department_id", "company_id", "hod_user_id", "manager_user_id", "principal_user_id",
                    "management_user_id", "charge_product_id")
    def _check_authorities(self):
        for policy in self:
            for stage, group in ROLES.items():
                user = policy[f"{stage}_user_id"]
                if stage == "manager" and not user:
                    continue
                if not user.active or not user.has_group(group) or policy.company_id not in user.company_ids:
                    raise ValidationError(_("Every authority must have the corresponding role and college access."))
            if policy.hod_user_id.dept_id != policy.department_id:
                raise ValidationError(_("The HOD must belong to the policy's academic department."))
            if policy.charge_product_id and (not policy.charge_product_id.purchase_ok or
                                             policy.charge_product_id.detailed_type != "service"):
                raise ValidationError(_("Freight and additional charges must use a purchasable service product."))

    def _check_request_signers(self, stages):
        self.ensure_one()
        users = self.env["res.users"]
        for stage in stages:
            user = self[f"{stage}_user_id"]
            if not user or user in users:
                raise ValidationError(_("Configure a different account for each required approval."))
            users |= user
        if stages == FACULTY_SIGNATURES and not self.management_user_id.has_group(NATIVE_PURCHASE_USER):
            raise ValidationError(_("The designated Management account needs native Purchase User access to create orders."))
        return users


class ProcurementAudit(models.Model):
    _name = "campus.procurement.audit"
    _description = "Immutable procurement decision and revision history"
    _order = "id desc"

    indent_id = fields.Many2one("campus.purchase.request", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="indent_id.company_id", store=True)
    version = fields.Integer(required=True)
    actor_id = fields.Many2one("res.users", required=True)
    actor_name = fields.Char(required=True)
    designation = fields.Char(required=True)
    stage = fields.Char(required=True)
    decision = fields.Selection([
        ("created", "Draft created"), ("edited", "Requirements updated"), ("line_added", "Item added"),
        ("line_edited", "Item updated"), ("line_removed", "Item removed"), ("submitted", "Submitted for signatures"),
        ("approved", "Approved"), ("indent_raised", "Indent raised by HOD"),
        ("returned", "Returned for correction"), ("rejected", "Rejected"),
        ("revision_requested", "Revision requested"), ("assigned", "Faculty assigned"),
        ("quotation_created", "Quotation draft created"), ("quotation_edited", "Quotation draft updated"),
        ("quotation_line_added", "Quoted item added"), ("quotation_line_edited", "Quoted price updated"),
        ("quotation_line_removed", "Quoted item removed"), ("quotations_submitted", "Quotations submitted"),
        ("quotation_revised", "New quotation revision"), ("quotation_correction", "Quotation corrections requested"),
        ("vendor_approved", "Vendor selected"), ("purchase_order_prepared", "Purchase order prepared"),
        ("purchase_order_released", "Purchase order released"), ("cancelled", "Cancelled"),
        ("quotation_expiry_alert", "Quotation expiry alert"),
    ], required=True)
    note = fields.Text()
    snapshot = fields.Json()
    digest = fields.Char()
    signed_at = fields.Datetime(required=True)
    approval_key = fields.Char()

    _sql_constraints = [("one_approval", "unique(indent_id,version,approval_key)",
                         "This indent revision has already received this approval.")]

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(_("Procurement history is written only by checked workflow actions."))
        return super().create(vals_list)

    def write(self, vals):
        raise AccessError(_("Procurement history cannot be changed."))

    def unlink(self):
        raise AccessError(_("Procurement history cannot be deleted."))
