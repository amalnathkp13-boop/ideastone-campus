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
                kwargs["landing_route"] = "/my/campus/student/fees#student_semester_payments"
        return super().invoice_transaction(invoice_id, access_token, **kwargs)

    @staticmethod
    def _validate_student_checkout(service, student, invoice, values):
        amount = values.get("amount")
        if (type(amount) not in (int, float) or not isfinite(amount) or values.get("is_validation")
                or invoice.currency_id.compare_amounts(amount, 0) <= 0
                or invoice.currency_id.compare_amounts(amount, invoice.amount_residual) > 0
                or not invoice._has_to_be_paid()):
            raise ValidationError(_("Review the current invoice balance and restart checkout."))
        if service._checkout_pending(invoice.transaction_ids):
            raise ValidationError(_("A recent payment attempt is awaiting confirmation. Check its status before retrying."))
        providers = service._checkout_providers(invoice, student.partner_id)
        provider = request.env["payment.provider"].sudo().browse(values.get("provider_id"))
        if values.get("flow") == "token":
            token = request.env["payment.token"].sudo().browse(values.get("token_id")).exists()
            provider = token.provider_id
        if provider not in providers:
            raise ValidationError(_("This payment provider is unavailable for the selected invoice."))
