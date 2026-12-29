import base64

from odoo.exceptions import AccessError, UserError
from odoo.http import request

from odoo import fields, http


class CampusServicePortal(http.Controller):
    def _private(self, response):
        response.headers.update({"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
        return response

    @http.route("/my/campus/scholarships", auth="user", website=True, type="http", methods=["GET", "POST"], csrf=True)
    def scholarships(self, **kw):
        try:
            student = request.env["campus.student.portal"]._identity()
        except AccessError:
            return request.not_found()
        error = ""
        if request.httprequest.method == "POST":
            try:
                upload = request.httprequest.files.get("evidence")
                raw = upload.read(5 * 1024 * 1024 + 1) if upload and upload.filename else None
                request.env["campus.scholarship.application"].portal_apply(kw.get("scheme_id"), kw.get("purpose"), kw.get("amount"), base64.b64encode(raw) if raw else False)
                return self._private(request.redirect("/my/campus/scholarships?saved=1"))
            except (UserError, ValueError, TypeError) as exc:
                request.env.cr.rollback()
                error = str(exc)
        schemes = request.env["campus.scholarship.scheme"].sudo().search([("company_id", "=", student.company_id.id), ("deadline", ">=", fields.Date.context_today(student))])
        applications = request.env["campus.scholarship.application"].sudo().search([("company_id", "=", student.company_id.id), ("student_id", "=", student.id)])
        return self._private(request.render("ideastone_campus_services.portal_scholarships", {"schemes": schemes, "applications": applications, "error": error, "saved": kw.get("saved")}))

    @http.route("/campus/document/verify/<string:token>", auth="public", website=True, type="http", methods=["GET"], sitemap=False)
    def verify_document(self, token):
        record = request.env["campus.document.issue"].sudo().search([("token", "=", token), ("state", "in", ["issued", "revoked"])], limit=1) if 40 <= len(token) <= 60 else False
        # Public verification confirms only issuer, title, date and current validity.
        # Student identity and the PDF remain behind authenticated student/office access.
        titles = {"bonafide": "Bonafide certificate", "conduct": "Conduct certificate", "transfer": "Transfer certificate", "tc": "Transfer certificate",
                  "transcript": "Transcript", "course_completion": "Course completion certificate"}
        title = titles.get(record.request_id.portal_type_id.code, "College-issued certificate") if record else ""
        values = {"found": bool(record), "valid": bool(record and record.state == "issued"), "title": title,
                  "college": record.company_id.name if record else "", "date": record.issued_on if record else ""}
        return self._private(request.render("ideastone_campus_services.document_verification", values, status=200 if record else 404))
