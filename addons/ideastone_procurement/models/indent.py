import hashlib
import json
from datetime import timedelta

from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models

from .policy import (
    FACULTY_OUTCOMES,
    FACULTY_REQUESTER,
    FACULTY_SIGNATURES,
    HRD_GROUP,
    NATIVE_PURCHASE_USER,
    ROLES,
    STAGES,
    discard_empty_chatter,
    positive_number,
    validate_document,
)

ORDER_TOKEN = object()  # A private Python capability; a JSON/RPC context cannot reproduce it.


class ProcurementIndent(models.Model):
    """Extend campus indents; pre-existing single-item records retain their workflow."""
    _inherit = "campus.purchase.request"

    procurement_workflow = fields.Boolean(default=False, copy=False, index=True)
    procurement_state = fields.Selection(STAGES, default="draft", required=True, readonly=True, copy=False, tracking=True, index=True)
    procurement_version = fields.Integer(default=1, readonly=True, copy=False)
    indent_date = fields.Date(default=fields.Date.context_today, required=True)
    reference = fields.Char(readonly=True, copy=False, index=True)
    request_intake = fields.Boolean(readonly=True, copy=False)
    faculty_quote_flow = fields.Boolean(readonly=True, copy=False)
    department_id = fields.Many2one(default=lambda self: self.env.user.dept_id)
    indent_number = fields.Char(readonly=True, copy=False, index=True)
    laboratory_id = fields.Many2one("op.classroom", string="Laboratory / location", check_company=True)
    asset_id = fields.Many2one("maintenance.equipment", string="Existing asset", check_company=True)
    requirement_type = fields.Selection([("new", "New purchase"), ("replacement", "Replacement"), ("repair", "Repair")],
                                      default="new", required=True)
    purchase_purpose = fields.Selection([("department", "Department / laboratory"), ("event", "Campus event")],
                                        default="department", required=True)
    event_name = fields.Char(string="Event name")
    priority = fields.Selection([("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")], default="normal", required=True)
    requester_employee_id = fields.Many2one("hr.employee", readonly=True, copy=False, default=lambda self:
        self.env["hr.employee"].sudo().search([("user_id", "=", self.env.uid),
                                              ("company_id", "=", self.env.company.id)], limit=1))
    product_id = fields.Many2one(required=False)
    vendor_id = fields.Many2one(required=False)
    comparative_quote = fields.Text(required=False)
    line_ids = fields.One2many("campus.procurement.line", "indent_id", copy=True, domain=[("active", "=", True)])
    total = fields.Monetary(compute="_compute_total", store=True)
    approved_value = fields.Monetary(related="selected_quotation_id.total", store=True)
    committed_value = fields.Monetary(compute="_compute_commitment", store=True)
    purchase_date = fields.Date(compute="_compute_commitment", store=True)
    policy_id = fields.Many2one("campus.procurement.policy", readonly=True, copy=False)
    hod_user_id = fields.Many2one("res.users", readonly=True, copy=False)
    manager_user_id = fields.Many2one("res.users", readonly=True, copy=False)
    principal_user_id = fields.Many2one("res.users", readonly=True, copy=False)
    management_user_id = fields.Many2one("res.users", readonly=True, copy=False)
    allow_nonlowest = fields.Boolean(readonly=True, copy=False)
    assigned_user_id = fields.Many2one("res.users", string="Quotation owner", readonly=True, copy=False)
    quotation_ids = fields.One2many("campus.procurement.quotation", "indent_id", copy=False)
    selected_quotation_id = fields.Many2one("campus.procurement.quotation", readonly=True, copy=False)
    selection_reason = fields.Text(readonly=True, copy=False)
    audit_ids = fields.One2many("campus.procurement.audit", "indent_id", readonly=True, copy=False)
    document = fields.Binary(attachment=True, string="Supporting document", copy=False)
    document_filename = fields.Char(copy=False)
    can_edit = fields.Boolean(compute="_compute_permissions")
    can_review_stage = fields.Boolean(compute="_compute_permissions")
    can_raise_indent = fields.Boolean(compute="_compute_permissions")
    can_prepare_order = fields.Boolean(compute="_compute_permissions")
    is_collector = fields.Boolean(compute="_compute_permissions")
    faculty_view = fields.Boolean(compute="_compute_faculty_view")
    approval_outcome = fields.Char(compute="_compute_faculty_view")

    @api.depends_context("uid")
    @api.depends("procurement_state")
    def _compute_faculty_view(self):
        restricted = self.env["campus.procurement.workspace"]._faculty_only()
        for row in self:
            row.faculty_view = restricted
            row.approval_outcome = row._faculty_outcome()[1]

    def _faculty_outcome(self):
        self.ensure_one()
        return next((key, label) for key, (label, stages) in FACULTY_OUTCOMES.items()
                    if (self.procurement_state or "draft") in stages)

    @api.depends_context("uid")
    @api.depends("requester_id", "procurement_state", "assigned_user_id", "hod_user_id", "manager_user_id",
                 "principal_user_id", "management_user_id")
    def _compute_permissions(self):
        for row in self:
            row.can_edit = row.requester_id == self.env.user and row.procurement_state in {"draft", "returned"}
            key = "management" if row.procurement_state in {"vendor_review", "indent_approved"} else row.procurement_state
            row.can_review_stage = bool(key in ROLES and row[f"{key}_user_id"] == self.env.user
                                        and row.requester_id != self.env.user)
            row.can_raise_indent = row.procurement_state == "raise_indent" and row.hod_user_id == self.env.user
            row.can_prepare_order = row.procurement_state in {"vendor_approved", "po_created"} and row._order_authorized()
            row.is_collector = row._collector_allowed() and row.procurement_state == "collecting"

    @api.constrains("document", "document_filename")
    def _check_document(self):
        for row in self.filtered("procurement_workflow"):
            validate_document(row.document, row.document_filename)

    @api.depends("procurement_workflow", "line_ids.total", "line_ids.active", "quantity", "unit_price")
    def _compute_total(self):
        for row in self:
            row.total = sum(row.line_ids.mapped("total")) if row.procurement_workflow else row.quantity * row.unit_price

    @api.depends("purchase_id.state", "purchase_id.amount_total", "purchase_id.date_approve", "purchase_id.date_order")
    def _compute_commitment(self):
        for row in self:
            confirmed = row.purchase_id.state in {"purchase", "done"}
            row.committed_value = row.purchase_id.amount_total if confirmed else 0
            row.purchase_date = fields.Date.to_date(row.purchase_id.date_approve or row.purchase_id.date_order) if confirmed else False

    def _business_fields(self):
        return {"name", "department_id", "laboratory_id", "asset_id", "requirement_type", "priority", "indent_date",
                "required_on", "justification", "line_ids", "document", "document_filename", "purchase_purpose", "event_name"}

    @api.model_create_multi
    def create(self, vals_list):
        protected = self._protected_fields()
        for vals in vals_list:
            discard_empty_chatter(vals)
            if vals.get("procurement_workflow", self.env.context.get("default_procurement_workflow", False)):
                if not self.env.user.has_group(FACULTY_REQUESTER):
                    raise AccessError(_("An authorized faculty requester must start the purchase request."))
                if set(vals) & protected or vals.get("requester_id", self.env.uid) != self.env.uid:
                    raise AccessError(_("Workflow evidence and requester identity are set by the server."))
                if set(vals) - (self._business_fields() | {"procurement_workflow", "requester_id", "company_id"}):
                    raise AccessError(_("Only requirement details may be supplied for a new indent."))
                vals.update(procurement_workflow=True, procurement_state="draft", procurement_version=1, state="draft",
                            requester_id=self.env.uid, company_id=vals.get("company_id", self.env.company.id),
                            unit_price=0, quantity=1, request_intake=True, faculty_quote_flow=True)
                vals["reference"] = self.env["ir.sequence"].next_by_code("campus.procurement.request")
                employee = self.env["hr.employee"].sudo().search([
                    ("user_id", "=", self.env.uid), ("company_id", "=", vals.get("company_id", self.env.company.id)),
                ], limit=1)
                vals["requester_employee_id"] = employee.id
            else:
                raise AccessError(_("All new indents must use the Indent & Procurement workflow. Historical records remain readable."))
        default_fields = self._business_fields() | {"procurement_workflow", "requester_id", "company_id"}
        clean_context = {key: value for key, value in self.env.context.items()
                         if not (key.startswith("default_") and key[8:] not in default_fields)}
        rows = super(ProcurementIndent, self.with_context(clean_context, mail_create_nosubscribe=True)).create(vals_list)
        for row in rows.filtered("procurement_workflow"):
            row._validate_scope()
            row._audit("created", "Draft created")
        return rows

    def _protected_fields(self):
        return {"reference", "procurement_state", "procurement_version", "policy_id", "hod_user_id", "manager_user_id",
                "principal_user_id", "management_user_id", "allow_nonlowest", "assigned_user_id", "selected_quotation_id",
                "selection_reason", "audit_ids", "quotation_ids", "purchase_id", "approved_by", "approved_on", "state",
                "department_reviewer_id", "finance_reviewer_id", "requester_employee_id", "request_intake",
                "faculty_quote_flow", "indent_number"}

    def _validate_scope(self):
        for row in self:
            if row.company_id not in self.env.companies or row.department_id.company_id != row.company_id:
                raise AccessError(_("Choose a department within the current college."))
            if row.requester_id.dept_id != row.department_id:
                raise ValidationError(_("The requester must belong to the selected academic department."))
            if row.laboratory_id and row.laboratory_id.company_id != row.company_id:
                raise ValidationError(_("The laboratory must belong to the same college."))

    def write(self, vals):
        managed = self.filtered("procurement_workflow")
        legacy = self - managed
        if "procurement_workflow" in vals:
            raise AccessError(_("The indent workflow cannot be switched after creation."))
        if managed:
            if set(vals) & (self._protected_fields() | {"requester_id", "company_id"}):
                raise AccessError(_("Use the procurement actions to change workflow records."))
            business = set(vals) - {"message_follower_ids", "message_ids", "activity_ids"}
            if business:
                if business - self._business_fields():
                    raise AccessError(_("Only draft requirement details can be edited."))
                managed._editable()
            managed._set_system_values(vals)
            managed._validate_scope()
            if business:
                for row in managed:
                    row._audit("edited", ", ".join(sorted(business)))
        return super(ProcurementIndent, legacy).write(vals) if legacy else True

    def _editable(self):
        self._lock()
        for row in self:
            if not row.procurement_workflow or row.requester_id != self.env.user or row.procurement_state not in {"draft", "returned"}:
                raise AccessError(_("Only the requester can edit a draft or returned indent. Request a revision first."))

    def _snapshot(self):
        self.ensure_one()
        return {"reference": self.reference, "indent_number": self.indent_number,
                "title": self.name, "requester": self.requester_id.name,
                "department": self.department_id.name, "laboratory": self.laboratory_id.display_name,
                "type": self.requirement_type, "priority": self.priority, "required_on": str(self.required_on),
                "purpose": self.purchase_purpose, "event_name": self.event_name,
                "justification": self.justification, "currency": self.currency_id.name,
                "document": self.document_filename,
                "document_sha256": hashlib.sha256(self.document or b"").hexdigest(),
                "lines": [{"id": line.id, "product": line.product_id.display_name, "specification": line.specification,
                           "quantity": line.quantity, "uom": line.uom_id.name, "unit_price": line.unit_price,
                           "tax_ids": line.tax_ids.ids, "total": line.total} for line in self.line_ids]}

    def _audit(self, decision, note="", stage=None, snapshot=None, approval_key=None):
        self.ensure_one()
        payload = self._snapshot() if snapshot is None else snapshot
        self.env["campus.procurement.audit"].sudo().create({
            "indent_id": self.id, "version": self.procurement_version, "actor_id": self.env.uid,
            "actor_name": self.env.user.name, "designation": {
                "hod": "HOD", "raise_indent": "HOD", "manager": "Manager", "principal": "Principal", "management": "Management",
                "indent_approved": "Management", "vendor_review": "Management", "vendor_approved": "Management",
                "collecting": "Faculty" if self.faculty_quote_flow else "Quotation coordinator",
                "po_created": "Management" if self.faculty_quote_flow else "Purchasing",
            }.get(stage or self.procurement_state, "Requester"),
            "stage": stage or self.procurement_state, "decision": decision, "note": note,
            "signed_at": fields.Datetime.now(), "snapshot": payload, "approval_key": approval_key,
            "digest": hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest(),
        })

    def _notify(self, user, summary, *, order_released=False):
        self.ensure_one()
        if not user or (self.faculty_quote_flow and user == self.requester_id and not order_released):
            return
        sender = self.env.user.partner_id.email_formatted or self.company_id.partner_id.email_formatted
        if sender:
            notify = self.message_notify if self.faculty_quote_flow else self.message_post
            notify(body=summary, partner_ids=user.partner_id.ids, email_from=sender)
        self.with_context(mail_activity_quick_update=not bool(sender)).activity_schedule(
            "mail.mail_activity_data_todo", user_id=user.id, summary=summary)

    def _finish_activities(self):
        self.activity_ids.filtered(lambda a: a.user_id == self.env.user).action_done()

    def _authority(self, stage=None):
        self.ensure_one()
        stage = stage or self.procurement_state
        key = {"raise_indent": "hod", "indent_approved": "management", "vendor_review": "management",
               "vendor_approved": "management"}.get(stage, stage)
        if key not in ROLES:
            raise ValidationError(_("No approval is pending at this stage."))
        user = self[f"{key}_user_id"]
        if user != self.env.user or not user.active or not user.has_group(ROLES[key]):
            raise AccessError(_("Only the designated approval authority can decide this request."))
        if self.requester_id == user:
            raise AccessError(_("Requesters cannot approve their own indents."))
        if key == "hod" and user.dept_id != self.department_id:
            raise AccessError(_("The signing HOD must still belong to this department."))
        return key

    def _collector_allowed(self):
        self.ensure_one()
        return self.assigned_user_id == self.env.user and self._eligible_collector(self.env.user)

    def _eligible_collector(self, user):
        if self.faculty_quote_flow:
            return bool(user == self.requester_id and user.active and user.dept_id == self.department_id
                        and self.company_id in user.company_ids and user.has_group(FACULTY_REQUESTER))
        group = HRD_GROUP if self.request_intake else "openeducat_core.group_op_faculty"
        return bool(user.active and self.company_id in user.company_ids and user.has_group(group)
                    and (self.request_intake or user.dept_id == self.department_id))

    def _check_collector(self):
        if not self._collector_allowed():
            raise AccessError(_("Only the assigned, authorized quotation coordinator can perform this action."))

    def _require_managed(self):
        self.ensure_one()
        if not self.procurement_workflow:
            raise ValidationError(_("Use the existing purchase-indent actions for legacy records."))
        self._lock()

    def action_submit(self):
        if not self.procurement_workflow:
            return super().action_submit()
        self.ensure_one()
        self._editable()
        self._validate_scope()
        if not self.line_ids or not (self.justification or "").strip() or self.required_on < self.indent_date:
            raise ValidationError(_("Add products, a justification and a delivery date on or after the indent date."))
        if self.purchase_purpose == "event" and not (self.event_name or "").strip():
            raise ValidationError(_("Enter the event name before submitting an event purchase request."))
        validate_document(self.document, self.document_filename)
        policy = self.env["campus.procurement.policy"].search([
            ("company_id", "=", self.company_id.id), ("department_id", "=", self.department_id.id)], limit=1)
        if not policy:
            raise ValidationError(_("An administrator must configure this department's procurement authorities first."))
        policy._check_authorities()
        stages = FACULTY_SIGNATURES if self.faculty_quote_flow else ("hod", "manager", "principal")
        signers = policy._check_request_signers(stages) | policy.management_user_id
        if self.requester_id in signers:
            raise ValidationError(_("Configure independent authorities: an approver cannot sign their own indent."))
        values = {f"{key}_user_id": policy[f"{key}_user_id"].id if key != "manager" or not self.faculty_quote_flow
                  else False for key in ROLES}
        values.update(policy_id=policy.id, allow_nonlowest=policy.allow_nonlowest, procurement_state="hod", state="submitted")
        self._set_system_values(values)
        self._audit("submitted", "Requirements frozen for sequential signatures")
        self._notify(self.hod_user_id, _("Faculty request awaiting HOD signature: %s", self.reference))
        return True

    def _check_signatures(self, required):
        signed = self.audit_ids.filtered(lambda a: a.version == self.procurement_version and a.decision == "approved")
        if not set(required).issubset(signed.mapped("stage")):
            raise ValidationError(_("All preceding signatures on this version are mandatory."))

    def action_sign(self, remark=""):
        self._require_managed()
        stage = self._authority()
        if self.faculty_quote_flow:
            if stage not in FACULTY_SIGNATURES:
                raise ValidationError(_("Use the action for the current stage."))
            index = FACULTY_SIGNATURES.index(stage)
            self._check_signatures(FACULTY_SIGNATURES[:index])
            next_stage = (*FACULTY_SIGNATURES[1:], "raise_indent")[index]
            self._record_signature(stage, next_stage, remark)
            return True
        if stage not in {"hod", "manager", "principal", "management"}:
            raise ValidationError(_("Use the vendor decision action at this stage."))
        required = ["hod", "manager", "principal"][:["hod", "manager", "principal", "management"].index(stage)]
        self._check_signatures(required)
        if stage == "management" and self.request_intake and not self.indent_number:
            raise ValidationError(_("The HOD must raise the indent before Management can approve it."))
        next_stage = {"hod": "manager", "manager": "principal", "principal": "management", "management": "indent_approved"}[stage]
        if stage == "principal" and self.request_intake:
            next_stage = "raise_indent"
        self._record_signature(stage, next_stage, remark)
        return True

    def _record_signature(self, stage, next_stage, remark):
        self._audit("approved", remark.strip(), stage=stage, approval_key=stage)
        self._set_system_values({"procurement_state": next_stage})
        self._finish_activities()
        user = self.hod_user_id if next_stage == "raise_indent" else (
            self[f"{next_stage}_user_id"] if next_stage in ROLES else self.management_user_id)
        self._notify(user, _("Request %s: %s", self.reference, dict(STAGES)[next_stage]))

    def action_raise_indent(self):
        self._require_managed()
        if not self.request_intake or self.procurement_state != "raise_indent":
            raise ValidationError(_("Only a fully signed faculty request can become an indent."))
        self._authority()
        self._check_signatures(FACULTY_SIGNATURES if self.faculty_quote_flow else ("hod", "manager", "principal"))
        number = self.env["ir.sequence"].next_by_code("campus.procurement.indent")
        values = {"indent_number": number, "procurement_state": "management"}
        if self.faculty_quote_flow:
            if not self._eligible_collector(self.requester_id):
                raise ValidationError(_("The originating faculty member must still be authorized to collect quotations."))
            values.update(procurement_state="collecting", assigned_user_id=self.requester_id.id)
        self._set_system_values(values)
        self._audit("indent_raised", number, stage="raise_indent", approval_key="raise_indent")
        self._finish_activities()
        if self.faculty_quote_flow:
            self._notify(self.requester_id, _("Indent %s raised. Collect at least three Indian vendor quotations.", number))
        else:
            self._notify(self.management_user_id, _("Indent %s is ready for Management approval.", number))
        return True

    def action_decide(self, decision, reason):
        self._require_managed()
        if decision not in {"returned", "rejected"} or not isinstance(reason, str) or not reason.strip():
            raise ValidationError(_("A return or rejection requires a written reason."))
        self._authority()
        self._audit(decision, reason.strip())
        values = {"procurement_state": decision, "state": "cancelled", "selected_quotation_id": False,
                  "selection_reason": False, "assigned_user_id": False}
        if decision == "returned":
            values["procurement_version"] = self.procurement_version + 1
            values["indent_number"] = False
        self._set_system_values(values)
        self._finish_activities()
        self._notify(self.requester_id, _("Indent %s: %s", self.reference, dict(STAGES)[decision]))
        return True

    def action_revise(self, reason):
        self._require_managed()
        if self.faculty_quote_flow and self.faculty_view:
            raise AccessError(_("Only a request returned by an approver may be revised."))
        if self.requester_id != self.env.user or self.procurement_state in {"draft", "returned", "cancelled", "po_created"}:
            raise AccessError(_("Only the requester can recall an active indent before a purchase order is prepared."))
        self._check_faculty_handoff()
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError(_("Explain why this indent needs a new revision."))
        self._audit("revision_requested", reason.strip())
        self._set_system_values({"procurement_state": "returned", "state": "cancelled", "selected_quotation_id": False,
                                 "assigned_user_id": False, "selection_reason": False,
                                 "indent_number": False,
                                 "procurement_version": self.procurement_version + 1})
        return True

    def action_assign(self, user_id):
        self._require_managed()
        self._authority("indent_approved")
        if self.procurement_state != "indent_approved":
            raise ValidationError(_("Complete Management indent approval before assigning HRD."))
        user = self.env["res.users"].browse(int(user_id)).exists()
        if not self._eligible_collector(user):
            raise ValidationError(_("Select an active, authorized quotation coordinator from this college."))
        self._set_system_values({"assigned_user_id": user.id, "procurement_state": "collecting"})
        self._audit("assigned", user.name)
        self._notify(user, _("Request quotes from at least three Indian vendors for %s", self.indent_number or self.reference))
        return True

    def action_submit_quotations(self):
        self._require_managed()
        self._check_collector()
        if self.procurement_state != "collecting":
            raise AccessError(_("Only the assigned coordinator can submit quotations while collection is open."))
        quotes = self._current_quotes()
        if len(quotes) < 3 or len(set(quotes.mapped("vendor_id.commercial_partner_id").ids)) != len(quotes):
            raise ValidationError(_("Submit at least three quotations from distinct vendor organizations."))
        for quote in quotes:
            quote._validate_complete()
        quotes._freeze()
        self._audit("quotations_submitted", snapshot={"quotations": [q._snapshot() for q in quotes]})
        self._set_system_values({"procurement_state": "vendor_review"})
        self._finish_activities()
        self._notify(self.management_user_id, _("Compare the quotations and select a vendor: %s", self.reference))
        return True

    def _current_quotes(self):
        return self.quotation_ids.filtered(lambda q: q.indent_version == self.procurement_version and not q.superseded)

    def action_return_quotations(self, reason):
        self._require_managed()
        self._authority("vendor_review")
        if self.procurement_state not in {"vendor_review", "vendor_approved"} or not (reason or "").strip():
            raise ValidationError(_("Give a correction reason before reopening the quotation collection."))
        self._audit("quotation_correction", reason.strip())
        self._set_system_values({"procurement_state": "collecting", "selected_quotation_id": False,
                                 "selection_reason": False, "state": "submitted"})
        self._notify(self.assigned_user_id, _("Quotation corrections requested: %s", self.reference))
        return True

    def action_select_vendor(self, quotation_id, reason=""):
        self._require_managed()
        self._authority("vendor_review")
        if self.procurement_state != "vendor_review":
            raise ValidationError(_("Submit the quotations for Management review before selecting a vendor."))
        quotes = self._current_quotes()
        if len(quotes) < 3:
            raise ValidationError(_("At least three current vendor quotations are required."))
        quote = quotes.filtered(lambda q: q.id == int(quotation_id))
        if not quote:
            raise ValidationError(_("Select a current quotation belonging to this indent."))
        quote._validate_complete()
        eligible = quotes.filtered(lambda q: not q._ineligible_reason())
        if len(eligible) < 3:
            raise ValidationError(_("At least three eligible quotations are required. Return them to the quotation owner for correction."))
        lowest = min(eligible.mapped("total"))
        if self.currency_id.compare_amounts(quote.total, lowest) > 0 and (
                not self.allow_nonlowest or not (reason or "").strip()):
            raise ValidationError(_("Selecting above the lowest eligible quote requires policy permission and justification."))
        self._set_system_values({"selected_quotation_id": quote.id, "selection_reason": reason.strip(),
                                 "procurement_state": "vendor_approved", "state": "approved",
                                 "approved_by": self.env.uid, "approved_on": fields.Datetime.now()})
        self._audit("vendor_approved", reason.strip(), snapshot=quote._snapshot())
        self._finish_activities()
        if self.faculty_quote_flow:
            self._notify(self.management_user_id, _("Vendor selected for %s. Create the purchase order.", self.indent_number))
        else:
            self._notify(self.assigned_user_id, _("Vendor selected for %s. Purchasing may prepare the order.", self.reference))
        return True

    def _order_authorized(self):
        if self.faculty_quote_flow:
            return (self.management_user_id == self.env.user and self.env.user.has_group(ROLES["management"])
                    and self.env.user.has_group(NATIVE_PURCHASE_USER))
        return self.env.user.has_group("ideastone_erp.group_purchasing")

    def action_purchase(self):
        self.ensure_one()
        if not self.procurement_workflow:
            return super().action_purchase()
        self._require_managed()
        if not self._order_authorized():
            raise AccessError(_("Only the designated Management account may create this purchase order."))
        if self.purchase_id:
            return {"type": "ir.actions.act_window", "res_model": "purchase.order", "res_id": self.purchase_id.id,
                    "view_mode": "form"}
        if self.procurement_state != "vendor_approved":
            raise ValidationError(_("Management must explicitly approve a vendor before order preparation."))
        quote = self.selected_quotation_id
        quote._validate_complete()
        planned = fields.Datetime.now() + timedelta(days=quote.delivery_days)
        lines = [(0, 0, {"product_id": line.indent_line_id.product_id.id,
                          "name": line._purchase_description(), "product_qty": line.quantity,
                          "product_uom": line.indent_line_id.uom_id.id,
                          "price_unit": line.unit_price * (1 - line.discount / 100),
                          "taxes_id": [(6, 0, line.tax_ids.ids)], "date_planned": planned,
                          "procurement_quote_line_id": line.id}) for line in quote.line_ids]
        if quote.freight + quote.additional_charges:
            product = self.policy_id.charge_product_id
            if not product:
                raise ValidationError(_("Configure the policy's charge product before preparing an order with extra charges."))
            lines.append((0, 0, {"product_id": product.id, "name": _("Freight and additional charges"),
                                 "product_qty": 1, "product_uom": product.uom_po_id.id,
                                 "price_unit": quote.freight + quote.additional_charges,
                                 "taxes_id": [(6, 0, quote.charge_tax_ids.ids)], "date_planned": planned}))
        order = self.env["purchase.order"].with_context(procurement_order_token=ORDER_TOKEN).create({
            "partner_id": quote.vendor_id.id, "company_id": self.company_id.id, "currency_id": self.currency_id.id,
            "origin": self.indent_number or self.reference, "partner_ref": quote.reference,
            "payment_term_id": quote.payment_term_id.id,
            "notes": quote._purchase_terms(), "order_line": lines,
            "procurement_indent_id": self.id, "procurement_quotation_id": quote.id,
            "procurement_selection_snapshot": quote._snapshot(),
        })
        if not self.currency_id.is_zero(order.amount_total - quote.total):
            raise ValidationError(_("The native order total differs from the approved quotation. Review tax configuration."))
        self._set_system_values({"purchase_id": order.id, "procurement_state": "po_created", "state": "done"})
        self._finish_activities()
        self._audit("purchase_order_prepared", order.name, snapshot={"purchase_order_id": order.id,
                                                                   "quotation": quote._snapshot()})
        return {"type": "ir.actions.act_window", "res_model": "purchase.order", "res_id": order.id, "view_mode": "form"}

    def action_approve(self):
        return self.action_sign() if self.procurement_workflow else super().action_approve()

    def action_review(self):
        self._require_managed()
        if self.faculty_quote_flow and self.faculty_view:
            raise AccessError(_("Approval decisions are available to the assigned approvers."))
        return {"type": "ir.actions.act_window", "res_model": "campus.procurement.decision", "view_mode": "form",
                "name": _("Review procurement request"),
                "views": [(self.env.ref("ideastone_procurement.form_decision").id, "form")],
                "target": "new", "context": {"default_indent_id": self.id,
                    "default_decision": "revise" if self.requester_id == self.env.user else
                                        "select" if self.procurement_state == "vendor_review" else
                                        "assign" if self.procurement_state == "indent_approved" else "approve"}}

    def action_print_indent(self):
        return self.env.ref("ideastone_procurement.report_indent").report_action(self)

    def action_print_comparison(self):
        return self.env.ref("ideastone_procurement.report_comparison").report_action(self)

    def action_print_rfq(self):
        self._require_managed()
        self._check_collector()
        if self.procurement_state != "collecting":
            raise ValidationError(_("Open quotation collection before issuing a request to suppliers."))
        return self.env.ref("ideastone_procurement.report_rfq").report_action(self)

    def action_print_selection(self):
        return self.env.ref("ideastone_procurement.report_selection").report_action(self)

    def action_department_review(self):
        return self.action_sign() if self.procurement_workflow else super().action_department_review()

    def action_finance_review(self):
        if self.procurement_workflow:
            raise AccessError(_("This indent requires HOD, Manager, Principal and Management approval in sequence."))
        return super().action_finance_review()

    def action_done(self):
        if self.procurement_workflow:
            raise ValidationError(_("Prepare the approved native purchase order to complete the indent handoff."))
        return super().action_done()

    def action_reset(self):
        if self.procurement_workflow:
            raise ValidationError(_("Use Request revision to preserve the approval history."))
        return super().action_reset()

    def action_cancel(self):
        if not self.procurement_workflow:
            return super().action_cancel()
        self._require_managed()
        if self.faculty_quote_flow and self.faculty_view:
            raise AccessError(_("Only request submission and assigned vendor quotations are available in this workspace."))
        if self.requester_id != self.env.user or self.purchase_id:
            raise AccessError(_("Only the requester may cancel an indent before order preparation."))
        self._check_faculty_handoff()
        self._audit("cancelled", "Cancelled by requester")
        self._set_system_values({"procurement_state": "cancelled", "state": "cancelled"})
        return True

    def _check_faculty_handoff(self):
        if self.faculty_quote_flow and self.procurement_state in {"vendor_review", "vendor_approved", "po_created"}:
            raise AccessError(_("Management owns this request after quotations are submitted."))

    def unlink(self):
        if self.filtered("procurement_workflow"):
            raise AccessError(_("Cancel procurement indents to preserve their history."))
        return super().unlink()

    def copy(self, default=None):
        if self.procurement_workflow:
            raise ValidationError(_("Create a new indent to obtain a fresh reference and independent approval history."))
        return super().copy(default)


class ProcurementLine(models.Model):
    _name = "campus.procurement.line"
    _description = "Campus indent specification and estimate"
    _rec_name = "specification"
    _check_company_auto = True

    active = fields.Boolean(default=True)
    indent_id = fields.Many2one("campus.purchase.request", required=True, ondelete="restrict", index=True)
    company_id = fields.Many2one(related="indent_id.company_id", store=True)
    currency_id = fields.Many2one(related="indent_id.currency_id")
    product_id = fields.Many2one("product.product", required=True, check_company=True)
    specification = fields.Text(required=True)
    quantity = fields.Float(required=True, default=1)
    uom_id = fields.Many2one("uom.uom", required=True)
    unit_price = fields.Monetary(required=True)
    tax_ids = fields.Many2many("account.tax", domain="[('type_tax_use','=','purchase'),('company_id','=',company_id)]")
    total = fields.Monetary(compute="_compute_total", store=True)

    @api.depends("quantity", "unit_price", "tax_ids", "currency_id", "product_id")
    def _compute_total(self):
        for line in self:
            line.total = line.tax_ids.compute_all(line.unit_price, line.currency_id, line.quantity,
                                                  product=line.product_id)["total_included"]

    @api.onchange("product_id")
    def _onchange_product(self):
        self.uom_id = self.product_id.uom_po_id
        self.specification = self.product_id.display_name
        self.unit_price = self.product_id.standard_price
        self.tax_ids = self.product_id.supplier_taxes_id.filtered(lambda t: t.company_id == self.company_id)

    @api.constrains("quantity", "unit_price", "uom_id", "product_id", "tax_ids", "specification")
    def _check_values(self):
        for line in self:
            positive_number(line.quantity, "Quantity", zero=False)
            positive_number(line.unit_price, "Unit price")
            if not line.specification.strip() or line.uom_id.category_id != line.product_id.uom_id.category_id:
                raise ValidationError(_("Use a product specification and a compatible unit of measure."))
            if any(t.company_id != line.company_id or t.type_tax_use != "purchase" for t in line.tax_ids):
                raise ValidationError(_("Select purchase taxes belonging to this college."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(set(v) - {"indent_id", "product_id", "specification", "quantity", "uom_id", "unit_price", "tax_ids"}
               for v in vals_list):
            raise AccessError(_("Computed estimate fields are maintained by the server."))
        parents = self.env["campus.purchase.request"].browse([v.get("indent_id") for v in vals_list]).exists()
        parents._editable()
        rows = super().create(vals_list)
        for parent in rows.indent_id:
            parent._audit("line_added")
        return rows

    def write(self, vals):
        if set(vals) - {"product_id", "specification", "quantity", "uom_id", "unit_price", "tax_ids"}:
            raise AccessError(_("Indent lines cannot be moved between requests."))
        self.indent_id._editable()
        result = super().write(vals)
        for row in self.indent_id:
            row._audit("line_edited", ", ".join(sorted(vals)))
        return result

    def unlink(self):
        self.indent_id._editable()
        for parent in self.indent_id:
            removed = self.filtered(lambda line, p=parent: line.indent_id == p).mapped("specification")
            parent._audit("line_removed", ", ".join(removed))
        # Old quotation versions retain their requirement FK and frozen specification.
        return super().write({"active": False})
