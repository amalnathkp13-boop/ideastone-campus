import base64
import binascii
import csv
import io
import math

from odoo.exceptions import ValidationError

from odoo import _, api, fields, models

from .common import FINANCE, require


class BankEntry(models.Model):
    _name = "campus.bank.entry"
    _description = "Imported bank or UPI receipt to reconcile"
    _inherit = "campus.services.record"
    _order = "date desc, id desc"

    reference = fields.Char(required=True, index=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    amount = fields.Monetary(required=True)
    method = fields.Selection([("bank", "Bank transfer"), ("upi", "UPI")], default="bank", required=True)
    journal_id = fields.Many2one("account.journal", required=True, check_company=True, domain="[('company_id','=',company_id),('type','=','bank')]")
    register_number = fields.Char(string="University register number")
    invoice_id = fields.Many2one("account.move", check_company=True, ondelete="restrict", domain="[('company_id','=',company_id),('state','=','posted'),('move_type','=','out_invoice'),('campus_student_id','!=',False)]")
    scholarship_id = fields.Many2one("campus.scholarship.application", check_company=True, ondelete="restrict")
    payment_id = fields.Many2one("account.payment", readonly=True, copy=False)
    payment_status = fields.Selection([("pending", "Not posted"), ("posted", "Posted"), ("reversed", "Reversed")], compute="_compute_payment_status")
    note = fields.Text()
    state = fields.Selection([("draft", "Unmatched"), ("matched", "Receipt recorded"), ("ignored", "Excluded with reason")], default="draft", required=True, tracking=True)
    _sql_constraints = [("bank_reference_unique", "unique(company_id,reference)", "This bank reference is already imported for the college.")]

    def _protected(self):
        return super()._protected() | {"payment_id"}

    @api.depends("payment_id.state", "payment_id.campus_reversal_id")
    def _compute_payment_status(self):
        for rec in self:
            rec.payment_status = "reversed" if rec.payment_id.campus_reversal_id else "posted" if rec.payment_id.state == "posted" else "pending"

    @api.model_create_multi
    def create(self, vals_list):
        require(self.env, *FINANCE)
        return super().create([dict(vals, reference=" ".join(str(vals.get("reference") or "").split()).upper()) for vals in vals_list])

    def write(self, vals):
        self._lock()
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Keep processed bank evidence unchanged."))
        if "reference" in vals:
            vals = dict(vals, reference=" ".join(str(vals["reference"] or "").split()).upper())
        return super().write(vals)

    @api.constrains("amount", "date", "reference", "journal_id", "invoice_id", "register_number")
    def _check_entry(self):
        for rec in self:
            if not math.isfinite(rec.amount) or rec.currency_id.compare_amounts(rec.amount, 0) <= 0 or rec.date > fields.Date.context_today(rec):
                raise ValidationError(_("Use a positive amount and a received-payment date up to today."))
            if not rec.reference or len(rec.reference) > 100 or any(ord(c) < 32 for c in rec.reference):
                raise ValidationError(_("Use a transaction reference of at most 100 characters."))
            if rec.journal_id.type != "bank" or rec.journal_id.currency_id and rec.journal_id.currency_id != rec.currency_id:
                raise ValidationError(_("Choose a bank journal using the college's currency."))
            if rec.invoice_id and (rec.invoice_id.company_id != rec.company_id or not rec.invoice_id.campus_student_id
                    or rec.invoice_id.currency_id != rec.currency_id or rec.register_number and rec.invoice_id.campus_student_id.register_no != rec.register_number):
                raise ValidationError(_("The fee invoice, currency and student reference must match this bank entry."))

    def _existing_payment(self):
        normalized = " ".join(self.reference.split()).upper()
        return self.env["account.payment"].search([("campus_transaction_key", "=", f"{self.company_id.id}:{self.journal_id.id}:{normalized}")], limit=1)

    def action_suggest(self):
        require(self.env, *FINANCE)
        self._lock()
        for rec in self:
            if rec.state != "draft":
                continue
            if rec._existing_payment():
                rec.note = _("A payment already uses this reference. Review it and exclude this import; do not post again.")
                continue
            if not rec.register_number:
                rec.note = _("No student reference supplied. Select and review the invoice manually.")
                continue
            candidates = self.env["account.move"].search([("company_id", "=", rec.company_id.id), ("state", "=", "posted"),
                ("move_type", "=", "out_invoice"), ("campus_student_id.register_no", "=", rec.register_number), ("amount_residual", ">", 0)])
            candidates = candidates.filtered(lambda invoice, entry=rec: invoice.currency_id == entry.currency_id and entry.currency_id.compare_amounts(invoice.amount_residual, entry.amount) == 0)
            rec.write({"invoice_id": candidates.id if len(candidates) == 1 else False, "note": _("Suggested exact student/amount match. Review before posting.") if len(candidates) == 1 else _("No unique exact match. Review manually.")})

    def action_post(self):
        require(self.env, *FINANCE)
        self._lock()
        for rec in self:
            if rec.state == "matched":
                continue
            if rec.state != "draft" or not rec.invoice_id or rec._existing_payment():
                raise ValidationError(_("Select an unpaid fee invoice and check that this reference has not already been received."))
            award = rec.scholarship_id
            if award:
                award._lock()
                if award.state != "approved" or award.scheme_id.kind != "grant" or award.invoice_id != rec.invoice_id or rec.currency_id.compare_amounts(rec.amount, award.approved_amount - award.received_amount) > 0:
                    raise ValidationError(_("Match funds to this grant's invoice without exceeding its approved balance."))
            wizard = self.env["campus.fee.payment.wizard"].create({"invoice_id": rec.invoice_id.id, "journal_id": rec.journal_id.id,
                "amount": rec.amount, "date": rec.date, "method": rec.method, "reference": rec.reference})
            wizard.action_pay()
            rec._system_write({"payment_id": wizard.payment_id.id, "state": "matched"})

    def action_ignore(self):
        require(self.env, *FINANCE)
        self._lock()
        if any(rec.state != "draft" or not (rec.note or "").strip() for rec in self):
            raise ValidationError(_("Exclude an unmatched entry only with a reason."))
        self._system_write({"state": "ignored"})


class BankImport(models.TransientModel):
    _name = "campus.bank.import"
    _description = "Import a bank/UPI CSV for review"

    file = fields.Binary(required=True)
    filename = fields.Char()
    journal_id = fields.Many2one("account.journal", required=True, domain="[('type','=','bank')]")
    method = fields.Selection([("bank", "Bank transfer"), ("upi", "UPI")], default="bank", required=True)

    def action_import(self):
        self.ensure_one()
        require(self.env, *FINANCE)
        if self.journal_id.company_id != self.env.company or self.journal_id.type != "bank" or len(self.file) > 7 * 1024 * 1024:
            raise ValidationError(_("Choose this college's bank journal and a CSV of at most 5 MB."))
        try:
            raw = base64.b64decode(self.file, validate=True)
            if len(raw) > 5 * 1024 * 1024:
                raise ValueError("size")
            reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
            if not {"reference", "date", "amount"}.issubset(reader.fieldnames or []):
                raise ValueError("columns")
            ids = []
            for index, row in enumerate(reader, 1):
                if index > 500:
                    raise ValueError("rows")
                reference = " ".join(str(row["reference"] or "").split()).upper()
                # Reimporting a statement returns the existing entry; it never posts a receipt.
                existing = self.env["campus.bank.entry"].search([("company_id", "=", self.env.company.id), ("reference", "=", reference)], limit=1)
                amount = float(row["amount"])
                date = fields.Date.to_date(row["date"])
                if not date or not math.isfinite(amount) or amount <= 0:
                    raise ValueError("values")
                if existing:
                    if existing.amount != amount or existing.date != date or existing.journal_id != self.journal_id:
                        raise ValidationError(_("A repeated reference has different statement details. Review the original entry."))
                    ids.append(existing.id)
                else:
                    ids.append(self.env["campus.bank.entry"].create({"name": reference, "reference": reference, "date": date,
                        "amount": amount, "journal_id": self.journal_id.id, "method": self.method, "register_number": row.get("register_number") or False}).id)
            if not ids:
                raise ValueError("empty")
        except (ValueError, TypeError, KeyError, UnicodeError, binascii.Error, csv.Error) as exc:
            raise ValidationError(_("Use UTF-8 CSV with reference,date,amount and optional register_number; ISO dates, positive amounts, maximum 500 rows.")) from exc
        return {"type": "ir.actions.act_window", "name": _("Imported payments: review before posting"), "res_model": "campus.bank.entry", "view_mode": "tree,form", "domain": [("id", "in", ids)]}
