import math

from odoo.exceptions import ValidationError

from odoo import _, api, fields, models

from .common import FINANCE, OFFICE, require, validate_pdf


class ScholarshipScheme(models.Model):
    _name = "campus.scholarship.scheme"
    _description = "College scholarship and concession scheme"
    _check_company_auto = True

    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    active = fields.Boolean(default=True)
    kind = fields.Selection([("grant", "Scholarship grant"), ("concession", "College fee concession")], required=True, default="grant")
    deadline = fields.Date(required=True)
    eligibility = fields.Text(required=True, help="College-reviewed rules and required documents. Eligibility is reviewed by staff, never inferred from community or other sensitive attributes.")
    evidence_required = fields.Boolean(default=True)

    def write(self, vals):
        if {"company_id", "kind"}.intersection(vals) and self.env["campus.scholarship.application"].sudo().search_count([("scheme_id", "in", self.ids)]):
            raise ValidationError(_("Retain the college and funding type once a scheme has applications. Create a new scheme instead."))
        return super().write(vals)


class ScholarshipApplication(models.Model):
    _name = "campus.scholarship.application"
    _description = "Scholarship and concession application"
    _inherit = "campus.services.record"
    _order = "id desc"

    scheme_id = fields.Many2one("campus.scholarship.scheme", required=True, check_company=True, ondelete="restrict")
    funding_kind = fields.Selection(related="scheme_id.kind")
    student_id = fields.Many2one("op.student", required=True, check_company=True, ondelete="restrict")
    fee_id = fields.Many2one("op.student.fees.details", check_company=True, ondelete="restrict")
    invoice_id = fields.Many2one(related="fee_id.invoice_id")
    purpose = fields.Text(required=True)
    requested_amount = fields.Monetary(required=True)
    sanction_amount = fields.Monetary(string="Amount proposed by reviewer")
    approved_amount = fields.Monetary(readonly=True)
    received_amount = fields.Monetary(compute="_compute_received")
    funding_status = fields.Selection([("unapproved", "Not sanctioned"), ("pending", "Awaiting funds"), ("partial", "Partially received"), ("received", "Fully received"), ("applied", "Concession applied")], compute="_compute_received")
    fee_balance = fields.Monetary(related="invoice_id.amount_residual")
    evidence = fields.Binary(attachment=False)
    filename = fields.Char()
    review_note = fields.Text()
    reviewed_by = fields.Many2one("res.users", readonly=True)
    reviewed_on = fields.Datetime(readonly=True)
    applied_on = fields.Datetime(readonly=True)
    bank_line_ids = fields.One2many("campus.bank.entry", "scholarship_id", readonly=True)
    state = fields.Selection([("draft", "Draft"), ("submitted", "Under review"), ("approved", "Sanction approved"), ("received", "Concession applied"), ("rejected", "Rejected")], default="draft", required=True, tracking=True)
    _sql_constraints = [("student_scheme_unique", "unique(scheme_id,student_id)", "An application already exists for this student and scheme. Review its history.")]

    def _protected(self):
        return super()._protected() | {"approved_amount", "applied_on", "bank_line_ids"}

    @api.depends("bank_line_ids.payment_id.state", "bank_line_ids.payment_id.campus_reversal_id", "bank_line_ids.amount", "approved_amount", "applied_on", "state")
    def _compute_received(self):
        for rec in self:
            rec.received_amount = sum(rec.bank_line_ids.filtered(lambda line: line.payment_id.state == "posted" and not line.payment_id.campus_reversal_id).mapped("amount"))
            rec.funding_status = "applied" if rec.applied_on else "unapproved" if rec.state != "approved" else "received" if rec.approved_amount and rec.currency_id.compare_amounts(rec.received_amount, rec.approved_amount) >= 0 else "partial" if rec.received_amount else "pending"

    @api.constrains("requested_amount", "sanction_amount", "evidence", "fee_id", "student_id")
    def _check_application(self):
        for rec in self.with_context(bin_size=False):
            if not all(math.isfinite(amount) for amount in (rec.requested_amount, rec.sanction_amount)) or rec.requested_amount <= 0 or not 0 <= rec.sanction_amount <= rec.requested_amount:
                raise ValidationError(_("Request a positive amount; the sanction cannot exceed it."))
            if rec.fee_id and rec.fee_id.student_id != rec.student_id:
                raise ValidationError(_("Select this student's fee account."))
            validate_pdf(rec.evidence)

    def write(self, vals):
        if set(vals) & self._protected():
            return super().write(vals)
        self._lock()
        for rec in self:
            allowed = {"review_note", "sanction_amount", "fee_id", "message_follower_ids", "activity_ids"} if rec.state == "submitted" else {"message_follower_ids", "activity_ids"}
            if rec.state != "draft" and set(vals) - allowed:
                raise ValidationError(_("Retain the submitted application and approved award."))
        return super().write(vals)

    def action_submit(self):
        self._lock()
        for rec in self:
            if rec.state != "draft" or not rec.scheme_id.active or rec.scheme_id.deadline < fields.Date.context_today(rec):
                raise ValidationError(_("Submit a draft application before the scheme deadline."))
            if rec.scheme_id.evidence_required and not rec.evidence:
                raise ValidationError(_("Attach the required supporting PDF."))
            rec._system_write({"state": "submitted"})

    def action_approve(self):
        require(self.env, "ideastone_erp.group_mvp_concession")
        self._lock()
        for rec in self:
            if rec.state != "submitted" or rec.sanction_amount <= 0 or not (rec.review_note or "").strip():
                raise ValidationError(_("Review the application, enter the sanction amount and record the reason."))
            if not rec.fee_id:
                raise ValidationError(_("Link the student's fee account before approving funding."))
            fee_limit = rec.invoice_id.amount_residual if rec.invoice_id and rec.invoice_id.state == "posted" else rec.fee_id.amount - rec.fee_id.campus_concession
            if rec.currency_id.compare_amounts(rec.sanction_amount, fee_limit) > 0:
                raise ValidationError(_("The sanctioned amount cannot exceed the linked fee's outstanding amount."))
            rec._system_write({"state": "approved", "approved_amount": rec.sanction_amount, "reviewed_by": self.env.uid, "reviewed_on": fields.Datetime.now()})

    def action_reject(self):
        require(self.env, *OFFICE)
        self._lock()
        if any(rec.state != "submitted" or not (rec.review_note or "").strip() for rec in self):
            raise ValidationError(_("Review a submitted application and record the reason."))
        self._system_write({"state": "rejected", "reviewed_by": self.env.uid, "reviewed_on": fields.Datetime.now()})

    def action_apply_concession(self):
        require(self.env, *FINANCE)
        self._lock()
        for rec in self:
            if rec.applied_on:
                continue
            if rec.state != "approved" or rec.scheme_id.kind != "concession":
                raise ValidationError(_("Apply an approved college concession."))
            rec.fee_id._mvp_lock()
            if rec.fee_id.invoice_id or rec.fee_id.campus_concession:
                raise ValidationError(_("Use an uninvoiced fee without an existing concession."))
            rec.fee_id.write({"campus_concession": rec.approved_amount, "campus_concession_reason": rec.review_note})
            rec.fee_id.action_campus_concession()
            rec._system_write({"applied_on": fields.Datetime.now(), "state": "received"})

    def action_record_funds(self):
        self.ensure_one()
        require(self.env, *FINANCE)
        self.check_access_rule("read")
        if self.state != "approved" or self.scheme_id.kind != "grant" or self.invoice_id.state != "posted" or self.received_amount >= self.approved_amount:
            raise ValidationError(_("Record grant funds against the approved award's posted fee invoice."))
        return {"type": "ir.actions.act_window", "name": _("Scholarship funds received"), "res_model": "campus.bank.entry", "view_mode": "form",
                "context": {"default_scholarship_id": self.id, "default_invoice_id": self.invoice_id.id,
                            "default_amount": self.approved_amount - self.received_amount, "default_name": self.name}}

    @api.model
    def portal_apply(self, scheme_id, purpose, amount, evidence=False, filename=False):
        student = self.env["campus.student.portal"]._identity()
        try:
            scheme_id, amount = int(scheme_id), float(amount)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_("Choose a scheme and a positive amount.")) from exc
        scheme = self.env["campus.scholarship.scheme"].sudo().search([("id", "=", scheme_id), ("company_id", "=", student.company_id.id), ("active", "=", True)], limit=1)
        if not scheme or not isinstance(purpose, str) or not 5 <= len(purpose.strip()) <= 3000 or not math.isfinite(amount) or amount <= 0:
            raise ValidationError(_("Check the scheme, purpose and requested amount."))
        validate_pdf(evidence)
        existing = self.sudo().search([("scheme_id", "=", scheme.id), ("student_id", "=", student.id)], limit=1)
        if existing:
            return existing.id
        # The authenticated portal identity supplies student/college; the caller cannot choose either.
        application = self.sudo().create({"name": scheme.name, "company_id": student.company_id.id, "scheme_id": scheme.id,
            "student_id": student.id, "purpose": purpose.strip(), "requested_amount": amount, "evidence": evidence, "filename": "support.pdf" if evidence else False})
        application.action_submit()
        return application.id
