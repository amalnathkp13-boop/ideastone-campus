from datetime import datetime, timedelta

from odoo import _, api, fields, models


class StudentFeesUI(models.AbstractModel):
    _inherit = "campus.student.portal"

    def _checkout_options(self, invoice, partner):
        provider_model = self.env["payment.provider"].sudo()
        method_model = self.env["payment.method"].sudo()
        if invoice.currency_id != self.env.ref("base.INR"):
            return provider_model.browse(), method_model.browse()
        providers = provider_model._get_compatible_providers(
            invoice.company_id.id, partner.id, invoice.amount_residual, currency_id=invoice.currency_id.id
        ).filtered(lambda provider: provider.is_published and (invoice.company_id.campus_demo or provider.state == "enabled"))
        methods = method_model._get_compatible_payment_methods(
            providers.ids, partner.id, currency_id=invoice.currency_id.id
        )
        return providers.filtered(lambda provider: bool(provider.payment_method_ids & methods)), methods

    def _checkout_pending(self, transactions):
        recent = fields.Datetime.now() - timedelta(minutes=15)
        return transactions.filtered(lambda tx: tx.state in ("pending", "authorized")
                                     or tx.state == "done" and not tx.is_post_processed
                                     or tx.state == "draft" and tx.create_date >= recent)

    def _yearly_payments(self):
        student = self._identity()
        invoices = self._invoices(student)
        assessments = self.env["op.student.fees.details"].sudo().search([
            ("invoice_id", "in", invoices.ids), ("student_id", "=", student.id), ("company_id", "=", student.company_id.id),
        ])
        old_terms = {item.invoice_id.id: item.fees_line_id.fees_id.campus_term_id for item in assessments
                     if item.fees_line_id.fees_id.campus_term_id}
        transactions = self.env["payment.transaction"].sudo().search([
            ("invoice_ids", "in", invoices.ids), ("company_id", "=", student.company_id.id),
        ], order="create_date desc, id desc")
        attempts_by_invoice = {}
        for transaction in transactions:
            for invoice_id in transaction.invoice_ids.ids:
                attempts_by_invoice.setdefault(invoice_id, []).append(transaction.id)
        groups = {}
        today = fields.Date.context_today(self)
        category_names = dict(invoices._fields["campus_fee_category"]._description_selection(self.env))
        for invoice in invoices:
            term = invoice.campus_fee_term_id or old_terms.get(invoice.id)
            year = invoice.campus_year_id or (term and term.academic_year_id)
            key = (year.id if year else 0, invoice.currency_id.id)
            group = groups.setdefault(key, {"year": year.name if year else _("Academic year not assigned"),
                "start": year.start_date if year else fields.Date.to_date("0001-01-01"),
                "currency": invoice.currency_id, "assessed": 0, "settled": 0, "due": 0, "rows": []})
            attempts = transactions.browse(attempts_by_invoice.get(invoice.id, []))
            pending = bool(self._checkout_pending(attempts))
            latest = attempts[:1]
            due = invoice.amount_residual
            overdue = bool(due and invoice.invoice_date_due and invoice.invoice_date_due < today)
            group["assessed"] += invoice.amount_total
            group["settled"] += invoice.amount_total - due
            group["due"] += due
            lines = self._fee_lines(invoice)
            group["rows"].append({
                "id": invoice.id, "name": invoice.name, "due_date": self._dates(invoice.invoice_date_due),
                "balance": due, "paid": invoice.amount_total - due,
                "label": category_names.get(invoice.campus_fee_category) or (lines[0]["name"] if lines else _("College fee")),
                "lines": lines,
                "checkout": not pending and due > 0 and invoice._has_to_be_paid()
                    and bool(self._checkout_options(invoice, student.partner_id)[1]),
                "status": "Confirming payment" if pending else "Paid" if due <= 0 else "Overdue" if overdue else "Amount due",
                "last_attempt": {"cancel": "Cancelled", "error": "Unsuccessful"}.get(latest.state) if latest else False,
            })
        return sorted(groups.values(), key=lambda group: group["start"], reverse=True)

    @staticmethod
    def _fee_lines(invoice):
        return [{"name": line.name, "total": line.price_total}
                for line in invoice.invoice_line_ids.filtered(lambda line: line.display_type == "product")]

    @api.model
    def _fee_ui_projection(self, fees):
        """Present only the ledger and receipts already scoped by the portal."""
        invoices = []
        for source in fees["invoices"]:
            row = dict(source)
            row["status"] = "Paid" if row["balance"] <= 0 else "Partially paid" if row["paid"] > 0 else "Outstanding"
            row["tone"] = "good" if row["balance"] <= 0 else "bad" if row["overdue"] else "warn"
            row["progress"] = min(100, max(0, row["paid"] * 100 / row["total"])) if row["total"] else 0
            invoices.append(row)
        def due_key(row):
            return datetime.strptime(row["due_date"], "%d %b %Y") if row["due_date"] else datetime.max
        dues = sorted([row for row in invoices if row["balance"] > 0], key=due_key)
        methods = {"cash": "Cash", "bank": "Bank transfer", "upi": "UPI", "card": "Card", "other": "Other"}
        payments = [dict(row, method_label=methods.get(row["method"], row["method"] or "Not recorded")) for row in fees["payments"]]
        posted = [row for row in payments if row["status"] == "Posted"]
        return {"invoices": invoices, "dues": dues, "next_due": (dues[0]["due_date"] or "Not assigned") if dues else "No dues" if fees["recorded"] else "Not recorded",
                "status": "Not recorded" if not fees["recorded"] else "Paid" if fees["due"] <= 0 else "Partially paid" if fees["paid"] > 0 else "Outstanding",
                "tone": "neutral" if not fees["recorded"] else "good" if fees["due"] <= 0 else "warn",
                "periods": sorted({row["year"] for row in invoices}), "payments": payments,
                "methods": sorted({row["method_label"] for row in payments}), "posted_count": len(posted),
                "posted_total": sum(row["amount"] for row in posted), "adjustments": [row for row in invoices if row["concession"] > 0],
                "concession": sum(row["concession"] for row in invoices)}

    @api.model
    def snapshot(self, enrolment=None, date_from=None, date_to=None):
        data = super().snapshot(enrolment, date_from, date_to)
        data["fee_ui"] = self._fee_ui_projection(data["fees"])
        return data
