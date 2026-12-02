import hashlib
from datetime import timedelta

from markupsafe import Markup, escape
from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models

from .indent import ORDER_TOKEN
from .policy import HRD_GROUP, discard_empty_chatter, positive_number, validate_document


class ProcurementQuotation(models.Model):
    _name = "campus.procurement.quotation"
    _description = "Versioned campus vendor quotation"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _rec_name = "reference"
    _check_company_auto = True

    indent_id = fields.Many2one("campus.purchase.request", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="indent_id.company_id", store=True)
    currency_id = fields.Many2one(related="indent_id.currency_id")
    indent_version = fields.Integer(readonly=True, copy=False)
    revision = fields.Integer(default=1, readonly=True, copy=False)
    superseded = fields.Boolean(readonly=True, copy=False)
    locked = fields.Boolean(readonly=True, copy=False)
    expiry_notified = fields.Boolean(readonly=True, copy=False)
    vendor_id = fields.Many2one("res.partner", required=True, check_company=True)
    domestic_only = fields.Boolean(related="indent_id.request_intake")
    india_id = fields.Many2one("res.country", compute="_compute_india")
    reference = fields.Char(required=True)
    quotation_date = fields.Date(required=True, default=fields.Date.context_today)
    valid_until = fields.Date(required=True)
    document = fields.Binary(attachment=True, copy=True)
    document_filename = fields.Char()
    line_ids = fields.One2many("campus.procurement.quotation.line", "quotation_id", copy=True)
    freight = fields.Monetary(default=0)
    additional_charges = fields.Monetary(default=0)
    charge_tax_ids = fields.Many2many("account.tax", check_company=True,
                                    domain="[('type_tax_use','=','purchase'),('company_id','=',company_id)]")
    delivery_terms = fields.Text()
    delivery_days = fields.Integer(string="Delivery lead time (days)")
    warranty = fields.Char(string="Warranty / service terms")
    payment_term_id = fields.Many2one("account.payment.term", check_company=True)
    payment_instructions = fields.Text(string="Vendor payment instructions")
    compliance_note = fields.Text(string="Specification exception / disqualification reason")
    total = fields.Monetary(compute="_compute_total", store=True)
    tax_total = fields.Monetary(compute="_compute_total", store=True)
    can_edit = fields.Boolean(compute="_compute_permissions")

    def _compute_india(self):
        self.india_id = self.env.ref("base.in")

    @api.depends_context("uid")
    @api.depends("indent_id.assigned_user_id", "indent_id.procurement_state", "locked", "superseded")
    def _compute_permissions(self):
        for quote in self:
            quote.can_edit = bool(quote.indent_id and quote.indent_id._collector_allowed()
                                  and quote.indent_id.procurement_state == "collecting" and not quote.locked
                                  and not quote.superseded)

    @api.depends("line_ids.total", "line_ids.tax_total", "freight", "additional_charges", "charge_tax_ids", "currency_id")
    def _compute_total(self):
        for quote in self:
            charges = quote.charge_tax_ids.compute_all(quote.freight + quote.additional_charges, quote.currency_id)
            quote.total = sum(quote.line_ids.mapped("total")) + charges["total_included"]
            quote.tax_total = sum(quote.line_ids.mapped("tax_total")) + charges["total_included"] - charges["total_excluded"]

    def _editable(self):
        self.indent_id._require_managed()
        self.indent_id._check_collector()
        for quote in self:
            if (quote.indent_id.assigned_user_id != self.env.user or quote.indent_id.procurement_state != "collecting"
                    or quote.indent_version != quote.indent_id.procurement_version or quote.superseded or quote.locked):
                raise AccessError(_("Only the assigned coordinator may edit an unlocked, current quotation during collection."))

    def _business_fields(self):
        return {"vendor_id", "reference", "quotation_date", "valid_until", "document", "document_filename", "line_ids",
                "freight", "additional_charges", "charge_tax_ids", "delivery_terms", "delivery_days", "warranty",
                "payment_term_id", "payment_instructions", "compliance_note"}

    @api.onchange("indent_id")
    def _onchange_indent(self):
        if self.indent_id and not self._origin.id:
            self.line_ids = [(5, 0, 0)] + [(0, 0, {"indent_line_id": item.id, "product_id": item.product_id.id,
                "specification": item.specification, "quantity": item.quantity, "uom_id": item.uom_id.id,
                "unit_price": 0, "tax_ids": [(6, 0, item.tax_ids.ids)]}) for item in self.indent_id.line_ids]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            discard_empty_chatter(vals)
            if set(vals) - (self._business_fields() | {"indent_id"}):
                raise AccessError(_("Quotation versions are maintained by workflow actions."))
            parent = self.env["campus.purchase.request"].browse(vals.get("indent_id")).exists()
            parent._require_managed()
            parent._check_collector()
            if parent.assigned_user_id != self.env.user or parent.procurement_state != "collecting":
                raise AccessError(_("Quotation collection opens when the approved indent is assigned to you."))
            vals.update(indent_version=parent.procurement_version, revision=1, locked=False, superseded=False, expiry_notified=False)
        allowed_defaults = self._business_fields() | {"indent_id"}
        clean_context = {key: value for key, value in self.env.context.items()
                         if not (key.startswith("default_") and key[8:] not in allowed_defaults)}
        rows = super(ProcurementQuotation, self.with_context(clean_context)).create(vals_list)
        for quote in rows:
            quote._check_vendor()
            quote.indent_id._audit("quotation_created", quote.reference, snapshot=quote._snapshot())
        return rows

    def _check_vendor(self):
        for quote in self:
            current = quote.indent_id._current_quotes()
            if len(current.filtered(lambda q, vendor=quote.vendor_id.commercial_partner_id:
                                    q.vendor_id.commercial_partner_id == vendor)) > 1:
                raise ValidationError(_("Each current quotation must come from a different vendor organization."))
            if not quote.vendor_id.active or quote.vendor_id.company_id not in (self.env["res.company"], quote.company_id):
                raise ValidationError(_("Select an active vendor available to this college."))
            if quote.domestic_only and quote.vendor_id.commercial_partner_id.country_id != self.env.ref("base.in"):
                raise ValidationError(_("Select an Indian vendor with India set on its company record."))

    @api.constrains("document", "document_filename")
    def _check_document(self):
        for quote in self:
            validate_document(quote.document, quote.document_filename)

    def _freeze(self):
        super().write({"locked": True})

    def _mark_expiry_notified(self):
        super().write({"expiry_notified": True})

    def action_print(self):
        return self.env.ref("ideastone_procurement.report_quotation").report_action(self)

    @api.constrains("freight", "additional_charges", "delivery_days", "charge_tax_ids", "quotation_date", "valid_until")
    def _check_values(self):
        for quote in self:
            positive_number(quote.freight, "Freight")
            positive_number(quote.additional_charges, "Additional charges")
            if quote.delivery_days < 0 or quote.valid_until < quote.quotation_date:
                raise ValidationError(_("Check the quotation validity dates and delivery lead time."))
            if any(t.company_id != quote.company_id or t.type_tax_use != "purchase" for t in quote.charge_tax_ids):
                raise ValidationError(_("Select purchase taxes belonging to this college."))

    def write(self, vals):
        if set(vals) - self._business_fields():
            raise AccessError(_("Quotation workflow evidence cannot be edited directly."))
        self._editable()
        result = super().write(vals)
        self._check_vendor()
        for quote in self:
            quote.indent_id._audit("quotation_edited", ", ".join(sorted(vals)), snapshot=quote._snapshot())
        return result

    def unlink(self):
        raise AccessError(_("Revise quotations to retain original vendor documents and history."))

    def action_revise(self):
        self.ensure_one()
        self.indent_id._require_managed()
        self.indent_id._check_collector()
        if (self.indent_id.assigned_user_id != self.env.user or self.indent_id.procurement_state != "collecting"
                or self.superseded or self.indent_version != self.indent_id.procurement_version):
            raise AccessError(_("Only the assigned coordinator can revise the current quotation during collection."))
        values = self.copy_data()[0]
        values = {key: value for key, value in values.items() if key in self._business_fields() | {"indent_id"}}
        super(ProcurementQuotation, self).write({"superseded": True})
        new = self.create(values)
        super(ProcurementQuotation, new).write({"revision": self.revision + 1})
        self.indent_id._audit("quotation_revised", self.reference, snapshot={"previous_id": self.id, "new_id": new.id})
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": new.id, "view_mode": "form"}

    def _ineligible_reason(self):
        self.ensure_one()
        if self.superseded or self.indent_version != self.indent_id.procurement_version:
            return _("Superseded or belongs to an older indent revision")
        if self.quotation_date > fields.Date.context_today(self):
            return _("Quotation date is in the future")
        if self.valid_until < fields.Date.context_today(self):
            return _("Quotation validity expired")
        if not self.document:
            return _("Original quotation document missing")
        if self.compliance_note:
            return self.compliance_note
        if not self.delivery_terms or not self.warranty or not self.payment_term_id:
            return _("Delivery, warranty or payment terms missing")
        if self.domestic_only and self.vendor_id.commercial_partner_id.country_id != self.env.ref("base.in"):
            return _("The vendor company must be registered in the directory with India as its country")
        if set(self.line_ids.mapped("indent_line_id").ids) != set(self.indent_id.line_ids.ids):
            return _("Every approved indent item must be quoted")
        for line in self.line_ids:
            item = line.indent_line_id
            if self.domestic_only and (not (line.brand or "").strip() or not (line.offered_product or "").strip()):
                return _("Record the offered brand and product or model for every line")
            if (line.quantity != item.quantity or line.product_id != item.product_id or line.uom_id != item.uom_id
                    or line.specification != item.specification):
                return _("Quoted specifications or quantities differ from the approved indent")
        return ""

    def _validate_complete(self):
        self.ensure_one()
        reason = self._ineligible_reason()
        if reason:
            raise ValidationError(_("Quotation %s: %s", self.reference, reason))
        self._check_vendor()
        self._check_values()
        self.line_ids._check_values()
        validate_document(self.document, self.document_filename)

    def _snapshot(self):
        self.ensure_one()
        return {"id": self.id, "revision": self.revision, "indent_version": self.indent_version,
                "vendor_id": self.vendor_id.id, "vendor": self.vendor_id.display_name, "reference": self.reference,
                "quotation_date": str(self.quotation_date), "valid_until": str(self.valid_until),
                "document": self.document_filename, "document_sha256": hashlib.sha256(self.document or b"").hexdigest(),
                "total": self.total, "tax_total": self.tax_total, "freight": self.freight,
                "additional_charges": self.additional_charges, "charge_tax_ids": self.charge_tax_ids.ids,
                "delivery_terms": self.delivery_terms, "delivery_days": self.delivery_days, "warranty": self.warranty,
                "payment_terms": self.payment_term_id.name, "payment_instructions": self.payment_instructions,
                "lines": [{"id": line.id, "indent_line_id": line.indent_line_id.id, "product": line.product_id.display_name,
                           "specification": line.specification, "quantity": line.quantity, "unit_price": line.unit_price,
                           "brand": line.brand, "offered_product": line.offered_product,
                           "discount": line.discount, "tax_ids": line.tax_ids.ids, "total": line.total}
                          for line in self.line_ids]}

    def _purchase_terms(self):
        self.ensure_one()
        details = [
            (_("Delivery"), self.delivery_terms),
            (_("Lead time"), _("Same day") if not self.delivery_days else _("%s days", self.delivery_days)),
            (_("Payment terms"), self.payment_term_id.name),
            (_("Vendor payment instructions"), self.payment_instructions),
            (_("Warranty"), self.warranty),
        ]
        return Markup("<br/>").join(
            Markup("<strong>{}</strong> {}").format(label + ":", escape(value)) for label, value in details if value
        )


class ProcurementQuotationLine(models.Model):
    _name = "campus.procurement.quotation.line"
    _description = "Vendor price against a frozen indent requirement"
    _check_company_auto = True

    quotation_id = fields.Many2one("campus.procurement.quotation", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="quotation_id.company_id", store=True)
    currency_id = fields.Many2one(related="quotation_id.currency_id")
    indent_line_id = fields.Many2one("campus.procurement.line", required=True, ondelete="restrict")
    product_id = fields.Many2one("product.product", required=True, readonly=True)
    specification = fields.Text(required=True, readonly=True)
    quantity = fields.Float(required=True, readonly=True)
    uom_id = fields.Many2one("uom.uom", required=True, readonly=True)
    unit_price = fields.Monetary(required=True)
    brand = fields.Char(string="Offered brand")
    offered_product = fields.Char(string="Offered product / model")
    discount = fields.Float(default=0)
    tax_ids = fields.Many2many("account.tax", check_company=True,
                             domain="[('type_tax_use','=','purchase'),('company_id','=',company_id)]")
    total = fields.Monetary(compute="_compute_total", store=True)
    tax_total = fields.Monetary(compute="_compute_total", store=True)

    _sql_constraints = [("item_unique", "unique(quotation_id,indent_line_id)", "Quote each indent item once.")]

    def _purchase_description(self):
        self.ensure_one()
        return "\n".join(part for part in [
            self.specification, " · ".join(part for part in [self.brand, self.offered_product] if part),
        ] if part)

    @api.onchange("indent_line_id")
    def _onchange_indent_line(self):
        item = self.indent_line_id
        self.product_id = item.product_id
        self.specification = item.specification
        self.quantity = item.quantity
        self.uom_id = item.uom_id

    @api.depends("quantity", "unit_price", "discount", "tax_ids", "currency_id")
    def _compute_total(self):
        for line in self:
            totals = line.tax_ids.compute_all(line.unit_price * (1 - line.discount / 100), line.currency_id,
                                              line.quantity, product=line.product_id,
                                              partner=line.quotation_id.vendor_id)
            line.total = totals["total_included"]
            line.tax_total = totals["total_included"] - totals["total_excluded"]

    @api.constrains("unit_price", "discount", "tax_ids")
    def _check_values(self):
        for line in self:
            positive_number(line.unit_price, "Unit price")
            positive_number(line.discount, "Discount")
            if line.discount > 100 or any(t.company_id != line.company_id or t.type_tax_use != "purchase" for t in line.tax_ids):
                raise ValidationError(_("Use a discount of 0–100% and purchase taxes belonging to this college."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if set(vals) - {"quotation_id", "indent_line_id", "unit_price", "discount", "tax_ids", "brand", "offered_product"}:
                raise AccessError(_("Product specifications and quantities come from the approved indent."))
            quote = self.env["campus.procurement.quotation"].browse(vals.get("quotation_id")).exists()
            quote._editable()
            line = self.env["campus.procurement.line"].browse(vals.get("indent_line_id")).exists()
            if not line or line.indent_id != quote.indent_id:
                raise ValidationError(_("Choose an item from this approved indent."))
            vals.update(product_id=line.product_id.id, specification=line.specification,
                        quantity=line.quantity, uom_id=line.uom_id.id)
        rows = super().create(vals_list)
        for quote in rows.quotation_id:
            quote.indent_id._audit("quotation_line_added", snapshot=quote._snapshot())
        return rows

    def copy_data(self, default=None):
        return [{"indent_line_id": row.indent_line_id.id, "unit_price": row.unit_price,
                 "brand": row.brand, "offered_product": row.offered_product,
                 "discount": row.discount, "tax_ids": [(6, 0, row.tax_ids.ids)], **(default or {})} for row in self]

    def write(self, vals):
        if set(vals) - {"unit_price", "discount", "tax_ids", "brand", "offered_product"}:
            raise AccessError(_("Quoted products and quantities must match the approved indent."))
        self.quotation_id._editable()
        result = super().write(vals)
        for quote in self.quotation_id:
            quote.indent_id._audit("quotation_line_edited", snapshot=quote._snapshot())
        return result

    def unlink(self):
        self.quotation_id._editable()
        for quote in self.quotation_id:
            quote.indent_id._audit("quotation_line_removed", snapshot=quote._snapshot())
        return super().unlink()


class ProcurementDecision(models.TransientModel):
    _name = "campus.procurement.decision"
    _description = "Explicit procurement decision with remarks"

    indent_id = fields.Many2one("campus.purchase.request", required=True, readonly=True)
    indent_version = fields.Integer(related="indent_id.procurement_version")
    request_intake = fields.Boolean(related="indent_id.request_intake")
    department_id = fields.Many2one(related="indent_id.department_id")
    company_id = fields.Many2one(related="indent_id.company_id")
    collector_group_id = fields.Many2one("res.groups", compute="_compute_collector_group")
    decision = fields.Selection([
        ("approve", "Sign / approve this stage"), ("returned", "Return indent for correction"),
        ("rejected", "Reject request / indent"), ("assign", "Assign quotation coordinator"),
        ("select", "Approve selected vendor"), ("quotes_return", "Return quotations for correction"),
        ("revise", "Request a new indent revision"),
    ], required=True, default="approve")
    remark = fields.Text("Remarks / justification")
    user_id = fields.Many2one("res.users", string="Quotation coordinator")
    quotation_id = fields.Many2one("campus.procurement.quotation", string="Selected vendor quotation")

    @api.depends("indent_id.request_intake")
    def _compute_collector_group(self):
        for decision in self:
            group = HRD_GROUP if decision.indent_id.request_intake else "openeducat_core.group_op_faculty"
            decision.collector_group_id = self.env.ref(group)

    def action_apply(self):
        self.ensure_one()
        row = self.indent_id
        actions = {
            "approve": lambda: row.action_sign(self.remark or ""),
            "returned": lambda: row.action_decide("returned", self.remark),
            "rejected": lambda: row.action_decide("rejected", self.remark),
            "assign": lambda: row.action_assign(self.user_id.id),
            "select": lambda: row.action_select_vendor(self.quotation_id.id, self.remark or ""),
            "quotes_return": lambda: row.action_return_quotations(self.remark),
            "revise": lambda: row.action_revise(self.remark),
        }
        actions[self.decision]()
        return {"type": "ir.actions.act_window_close"}


class ProcurementPurchaseOrder(models.Model):
    _inherit = "purchase.order"

    procurement_indent_id = fields.Many2one("campus.purchase.request", readonly=True, copy=False, ondelete="restrict")
    procurement_quotation_id = fields.Many2one("campus.procurement.quotation", readonly=True, copy=False, ondelete="restrict")
    procurement_selection_snapshot = fields.Json(readonly=True, copy=False)
    _sql_constraints = [("procurement_indent_unique", "unique(procurement_indent_id)",
                         "A purchase order has already been prepared for this indent.")]

    def button_confirm(self):
        for order in self.filtered(lambda current: current.state in {"draft", "sent"}
                                   and current.procurement_indent_id.faculty_quote_flow):
            if not order.procurement_indent_id._order_authorized():
                raise AccessError(_("Only the designated Management account may confirm this purchase order."))
        return super().button_confirm()

    def button_approve(self, force=False):
        releasing = self.filtered(lambda order: order.procurement_indent_id.faculty_quote_flow
                                  and order.state in {"draft", "sent", "to approve"} and order._approval_allowed())
        for order in releasing:
            if not order.procurement_indent_id._order_authorized():
                raise AccessError(_("Only the designated Management account may release this purchase order."))
        if releasing:
            releasing.procurement_indent_id._lock()
        for order in self:
            if (order.procurement_indent_id.request_intake and order.state in {"draft", "sent", "to approve"}
                    and order._approval_allowed()):
                lead_days = order.procurement_quotation_id.delivery_days
                order.order_line.write({"date_planned": fields.Datetime.now() + timedelta(days=lead_days)})
        result = super().button_approve(force=force)
        for order in releasing.filtered(lambda current: current.state in {"purchase", "done"}):
            indent = order.procurement_indent_id
            if not indent.audit_ids.filtered(lambda entry: entry.decision == "purchase_order_released"):
                indent._audit("purchase_order_released", order.name, approval_key="purchase_order_released")
                indent._notify(indent.requester_id, _("Purchase order %s released for your request %s.",
                                                     order.name, indent.reference), order_released=True)
        return result

    @api.model_create_multi
    def create(self, vals_list):
        if any(v.get("procurement_indent_id") or v.get("procurement_quotation_id") or v.get("procurement_selection_snapshot")
               for v in vals_list) and self.env.context.get("procurement_order_token") is not ORDER_TOKEN:
            raise AccessError(_("Prepare procurement orders through the approved indent handoff."))
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) & {"procurement_indent_id", "procurement_quotation_id", "procurement_selection_snapshot"}:
            raise AccessError(_("Approved indent and quotation references are immutable."))
        if self.filtered("procurement_indent_id") and set(vals) & {
                "partner_id", "currency_id", "company_id", "order_line", "payment_term_id", "fiscal_position_id"}:
            raise ValidationError(_("This order is tied to an approved quotation. Start a new indent for material changes."))
        return super().write(vals)

    def unlink(self):
        if self.filtered("procurement_indent_id"):
            raise ValidationError(_("Cancel the native purchase order to retain its procurement audit references."))
        return super().unlink()


class ProcurementPurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    procurement_quote_line_id = fields.Many2one("campus.procurement.quotation.line", readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get("procurement_order_token") is not ORDER_TOKEN:
            for vals in vals_list:
                if vals.get("procurement_quote_line_id") or self.env["purchase.order"].browse(
                        vals.get("order_id")).procurement_indent_id:
                    raise AccessError(_("Approved procurement order lines cannot be added manually."))
        return super().create(vals_list)

    def write(self, vals):
        if "procurement_quote_line_id" in vals or (self.order_id.filtered("procurement_indent_id") and set(vals) & {
                "order_id", "product_id", "product_qty", "product_uom", "price_unit", "taxes_id"}):
            raise AccessError(_("Approved procurement quantities, prices and taxes are locked to the selected quotation."))
        return super().write(vals)

    def unlink(self):
        if self.order_id.filtered("procurement_indent_id"):
            raise AccessError(_("Retain the approved procurement order lines for audit."))
        return super().unlink()


class ProcurementAttachment(models.Model):
    _inherit = "ir.attachment"

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            model = vals.get("res_model")
            if model in {"campus.purchase.request", "campus.procurement.quotation"} and vals.get("res_id"):
                parent = self.env[model].browse(vals["res_id"]).exists()
                parent.check_access_rights("read")
                parent.check_access_rule("read")
                managed = model == "campus.procurement.quotation" or parent.procurement_workflow
                if managed:
                    vals.update(public=False, access_token=False)
                    if vals.get("res_field") == "document":
                        parent._editable()
        return super().create(vals_list)

    def _procurement_document_guard(self):
        for attachment in self:
            if attachment.res_field != "document" or not attachment.res_id:
                continue
            if attachment.res_model == "campus.purchase.request":
                parent = self.env[attachment.res_model].browse(attachment.res_id).exists()
                if parent.procurement_workflow:
                    parent._editable()
            elif attachment.res_model == "campus.procurement.quotation":
                self.env[attachment.res_model].browse(attachment.res_id)._editable()

    def write(self, vals):
        protected = self.filtered(lambda a: a.res_model == "campus.procurement.quotation" or (
            a.res_model == "campus.purchase.request" and a.res_id and
            self.env["campus.purchase.request"].browse(a.res_id).procurement_workflow))
        if protected and set(vals) & {"public", "access_token", "res_model", "res_id", "res_field"}:
            raise AccessError(_("Procurement attachments must remain private and linked to their original record."))
        if set(vals) & {"datas", "raw", "name", "mimetype", "store_fname"}:
            protected._procurement_document_guard()
        return super().write(vals)

    def unlink(self):
        self._procurement_document_guard()
        return super().unlink()
