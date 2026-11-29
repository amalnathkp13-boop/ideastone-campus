from math import isfinite

from odoo.addons.account_payment.controllers.payment import PaymentPortal
from odoo.addons.account_payment.controllers.portal import PortalAccount
from odoo.exceptions import AccessError, ValidationError
from odoo.http import request, route

from odoo import _


class StudentFeeInvoice(PortalAccount):
    @route()
    def portal_my_invoice_detail(self, invoice_id, access_token=None, **kwargs):
        invoice = request.env["account.move"].sudo().browse(invoice_id).exists()
        if invoice.campus_student_id:
            request.update_context(campus_record_currency=True)
            if not kwargs.get("report_type") and not request.env.user._is_public():
                service = request.env["campus.student.portal"]
                try:
                    student = service._identity()
                except AccessError:
                    pass
                else:
                    if invoice in service._invoices(student):
                        if invoice.currency_id == request.env.ref("base.INR") and invoice._has_to_be_paid():
                            return request.redirect(f"/my/campus/student/fees/checkout/{invoice.id}")
                        return request.redirect("/my/campus/student/fees#student_yearly_payments")
        return super().portal_my_invoice_detail(invoice_id, access_token, **kwargs)


class StudentFeePayment(PaymentPortal):
    @route()
    def invoice_transaction(self, invoice_id, access_token, **kwargs):
        service = request.env["campus.student.portal"]
        user = request.env.user
        invoice = super()._document_check_access("account.move", invoice_id, access_token)
        if not user._is_public() and user.has_group("base.group_portal") and not user.child_ids:
            try:
                student = service._identity()
            except AccessError:
                # An ordinary customer portal user still uses the native invoice flow.
                if invoice.campus_student_id:
                    raise
            else:
                if invoice not in service._invoices(student):
                    raise AccessError(_("This fee invoice is unavailable to your account."))
                # Re-touch the invoice row so concurrent requests retry with a fresh
                # snapshot and see the attempt created by the winning transaction.
                request.env.cr.execute("UPDATE account_move SET write_date = write_date WHERE id = %s", [invoice.id])
                invoice.invalidate_recordset()
                self._validate_student_checkout(service, student, invoice, kwargs)
                kwargs["landing_route"] = "/my/campus/student/fees#student_yearly_payments"
        return super().invoice_transaction(invoice_id, access_token, **kwargs)

    @staticmethod
    def _validate_student_checkout(service, student, invoice, values):
        amount = values.get("amount")
        if (type(amount) not in (int, float) or not isfinite(amount) or values.get("is_validation")
                or invoice.currency_id.compare_amounts(amount, 0) <= 0
                or invoice.currency_id.compare_amounts(amount, invoice.amount_residual) != 0
                or not invoice._has_to_be_paid()):
            raise ValidationError(_("Review the current invoice balance and restart checkout."))
        if service._checkout_pending(invoice.transaction_ids):
            raise ValidationError(_("A recent payment attempt is awaiting confirmation. Check its status before retrying."))
        providers, methods = service._checkout_options(invoice, student.partner_id)
        provider = request.env["payment.provider"].sudo().browse(values.get("provider_id"))
        method = request.env["payment.method"].sudo().browse(values.get("payment_method_id"))
        if (values.get("flow") not in ("redirect", "direct") or provider not in providers
                or method not in methods or method not in provider.payment_method_ids):
            raise ValidationError(_("This payment method is unavailable for the selected invoice."))
        values["tokenization_requested"] = False
