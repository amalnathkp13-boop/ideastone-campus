import base64
from datetime import timedelta
from urllib.parse import urlencode

from markupsafe import Markup
from odoo.addons.ideastone_campus.currency_display import format_amount
from odoo.exceptions import AccessError, UserError
from odoo.http import content_disposition, request
from odoo.tools.misc import format_amount as format_invoice_amount

from odoo import fields, http

from .portal import CampusPortal


class StudentWorkspace(CampusPortal):
    def _student_login(self):
        user = request.env.user
        return user.has_group("base.group_portal") and not user.has_group("base.group_user") and not user.child_ids

    def _private(self, response):
        response.headers.update({"Cache-Control": "private, no-store, max-age=0", "Pragma": "no-cache", "Expires": "0", "Vary": "Cookie", "X-Content-Type-Options": "nosniff"})
        return response

    @http.route()
    def campus(self, student=None, page=1, **kw):
        if self._student_login():
            return self.student_page("dashboard", **kw)
        return super().campus(student, page, **kw)

    @http.route("/my/campus/student/<string:section>", type="http", auth="user", website=True, methods=["GET"])
    def student_page(self, section="dashboard", **kw):
        return self._render_student_page(section, kw)

    def _render_student_page(self, section, kw, checkout=None):
        service = request.env["campus.student.portal"]
        if section == "timetable" and not kw.get("date_from") and not kw.get("date_to"):
            today = fields.Date.context_today(service)
            monday = today - timedelta(days=today.weekday())
            kw["date_from"] = str(monday)
            kw["date_to"] = str(monday + timedelta(days=6))
        data, error, placements = None, "", None
        status = 200
        try:
            scoped_service = service.with_context(campus_fee_inr=True) if section == "fees" else service
            data = scoped_service.snapshot(kw.get("enrolment"), kw.get("date_from"), kw.get("date_to"))
            if section not in {item[0] for item in data["navigation"]}:
                return request.not_found()
            if section == "complaints":
                data["complaints"] = request.env["campus.complaints.ui"].get_page_data()
            if section == "placements":
                placements = service._placement_overview(kw.get("enrolment"))
            if section == "academics":
                data["academic_records"] = service._academic_records(data)
            if section == "help":
                data["help_ui"]["questionnaires"] = service._student_questionnaires()
            if section == "fees":
                data["yearly_payments"] = scoped_service._yearly_payments()
                student = service._identity()
                data["legacy_fees"] = bool(service._invoices(student) - scoped_service._invoices(student))
            if section == "exams":
                data["exam_applications"] = service._exam_application_data(kw.get("enrolment"))
                data["exam_certificates"] = service._issued_certificates("exam")
        except AccessError as exc:
            data = None
            error, status = str(exc), 403 if request.httprequest.path != "/my/campus" else 200
        except UserError as exc:
            data = None
            error, status = str(exc), 400
        filters = data["filters"] if data else {}
        suffix = "?" + urlencode(filters) if filters else ""
        company = service._identity().company_id if data else request.env.company
        amount_formatter = format_invoice_amount if section == "fees" else format_amount
        currency = request.env.ref("base.INR") if section == "fees" else company.currency_id

        def student_url_for(page):
            if page == "timetable" and section != "timetable" and filters.get("enrolment"):
                return "/my/campus/student/timetable?" + urlencode({"enrolment": filters["enrolment"]})
            return "/my/campus/student/" + page + suffix
        response = request.render("ideastone_erp.student_workspace", {
            "portal_data": data, "portal_error": error, "section": section,
            "placement_data": placements,
            "checkout_unavailable": section == "fees" and kw.get("checkout") == "unavailable",
            "fee_checkout": checkout,
            "fee_currency_symbol": currency.symbol,
            "saved": bool(kw.get("saved")), "form_error": str(kw.get("form_error") or "")[:500],
            "student_url_for": student_url_for,
            "money": lambda amount, record_currency=None: amount_formatter(request.env, amount, record_currency or currency),
            "notice_body": lambda text: Markup(text), "enrolment_value": kw.get("enrolment", ""),
        }, status=status)
        return self._private(response)

    @http.route("/my/campus/student/fees/checkout/<int:invoice_id>", type="http",
                auth="user", website=True, methods=["GET"])
    def student_fee_checkout(self, invoice_id):
        service = request.env["campus.student.portal"].with_context(campus_fee_inr=True)
        try:
            student = service._identity()
            invoice = service._invoices(student).filtered(lambda item: item.id == invoice_id)
        except AccessError:
            return request.not_found()
        if not invoice:
            return request.not_found()
        if not invoice._has_to_be_paid() or service._checkout_pending(invoice.transaction_ids):
            return self._private(request.redirect("/my/campus/student/fees?checkout=unavailable#student_yearly_payments"))
        providers, methods = service._checkout_options(invoice, student.partner_id)
        checkout = {
            "invoice": invoice,
            "lines": service._fee_lines(invoice),
            "providers": providers,
            "methods": methods,
            "no_charge_demo": bool(providers) and all(provider.code == "demo" for provider in providers),
            "access_token": invoice._portal_ensure_token() if methods else None,
        }
        return self._render_student_page("fees", {}, checkout)

    @http.route("/my/campus/student/action", type="http", auth="user", website=True, methods=["POST"], csrf=True)
    def student_action(self, operation="", return_to="dashboard", **kw):
        placement_operation = operation in ("placement_apply", "placement_profile", "placement_consent")
        allowed = {"dashboard", "profile", "academics", "timetable", "attendance", "exams", "fees", "notices", "requests", "complaints", "on-duty", "library", "help", "account", "placements"}
        if placement_operation:
            return_to = "placements"
        destinations = {"student_electives": ("academics", "#student_choice_electives"),
                        "exam_apply": ("exams", "#student_exam_applications")}
        fragment = ""
        if operation in destinations:
            return_to, fragment = destinations[operation]
        return_to = return_to if return_to in allowed else "dashboard"
        service = request.env["campus.student.portal"]
        try:
            student = service._identity()
            if operation == "profile":
                ignored = {"csrf_token", "enrolment", "date_from", "date_to"}
                payload = {key: value for key, value in kw.items() if key not in ignored}
            elif operation == "preferences":
                payload = {"notice_badge": kw.get("notice_badge") == "on"}
                if kw.get("preferences_version") == "2":
                    payload.update({key: kw.get(key) == "on" for key in ("academic_reminders", "compact_cards")})
            else:
                payload = {key: value for key, value in kw.items() if key not in {"csrf_token", "enrolment", "date_from", "date_to", "file"}}
                if operation == "notice":
                    payload["read"] = kw.get("read") != "false"
            upload = request.httprequest.files.get("file")
            if upload and upload.filename:
                # Bound before allocating/encoding untrusted multipart data.
                raw = upload.read(10 * 1024 * 1024 + 1)
                payload.update(file=base64.b64encode(raw), filename=upload.filename)
            if operation == "complaint_submit":
                payload["evidence"] = payload.pop("file", False)
                payload["evidence_filename"] = payload.pop("filename", False)
                request.env["campus.complaints.ui"].submit(payload)
            elif operation == "complaint_act":
                request.env["campus.complaints.ui"].act(payload.get("case_id"), payload.get("case_action"), payload)
            elif placement_operation:
                service.with_company(student.company_id)._save_placement(operation, payload, kw.get("enrolment"))
            elif operation == "student_electives":
                service._submit_student_electives(kw.get("enrolment"), kw.get("registration_id"),
                                                  request.httprequest.form.getlist("elective_ids"))
            elif operation == "exam_apply":
                service._apply_for_exam(kw.get("enrolment"), kw.get("session_id"))
            else:
                service.with_company(student.company_id).act(operation, payload)
            query = {"saved": "1"}
        except (UserError, ValueError, TypeError) as exc:
            query = {"form_error": str(exc)}
        query.update({key: kw[key] for key in ["enrolment", "date_from", "date_to"] if kw.get(key)})
        return self._private(request.redirect("/my/campus/student/" + return_to + "?" + urlencode(query) + fragment))

    @http.route("/my/campus/student/download/<string:kind>/<int:record_id>", type="http", auth="user", methods=["GET"])
    def student_download(self, kind, record_id, **kw):
        if kind == "receipt":
            request.update_context(campus_record_currency=True)
        try:
            data, name, mimetype = request.env["campus.student.portal"]._download(kind, record_id)
        except (AccessError, UserError):
            return self._private(request.make_response("This document is not available.", status=404))
        return self._private(request.make_response(data, headers=[("Content-Type", mimetype), ("Content-Disposition", content_disposition(name))]))

    @http.route()
    def service_request(self, student=None, kind="grievance", title="", description="", **kw):
        if self._student_login():
            return self._private(request.redirect("/my/campus/student/requests"))
        return super().service_request(student, kind, title, description, **kw)

    @http.route()
    def feedback(self, student=None, period="", score=None, comments="", **kw):
        if self._student_login():
            return self.student_action("feedback", "help", period=period, score=score, comments=comments, **kw)
        return super().feedback(student, period, score, comments, **kw)

    @http.route()
    def resource(self, resource_id, **kw):
        if self._student_login():
            return self.student_download("resource", resource_id)
        return super().resource(resource_id, **kw)

    @http.route()
    def library(self, search="", page=1, **kw):
        if self._student_login():
            try:
                request.env["campus.student.portal"]._identity()
            except AccessError:
                return self._private(request.render("ideastone_erp.portal_library", {
                    "books": request.env["op.media"].browse(), "resources": request.env["campus.digital.resource"].browse(),
                    "search": "", "page": 1, "next_page": None}))
            return self.student_page("library", **kw)
        return super().library(search, page, **kw)
