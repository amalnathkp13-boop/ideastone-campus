import base64
import json
from datetime import datetime

import pytz
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from odoo import fields, http


class CampusDevelopmentPortal(http.Controller):
    def _private(self, response):
        response.headers.update({"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"})
        return response

    def _own(self, model, record_id, student):
        record = request.env[model].sudo().search([("id", "=", int(record_id)), ("student_id", "=", student.id), ("company_id", "=", student.company_id.id)], limit=1)
        if not record:
            raise AccessError("This record is not available to your student account.")
        return record

    @http.route("/my/campus/growth", auth="user", website=True, type="http", methods=["GET", "POST"], csrf=True)
    def growth(self, **kw):
        try:
            student = request.env["campus.student.portal"]._identity()
        except AccessError:
            return request.not_found()
        error = ""
        if request.httprequest.method == "POST":
            try:
                action = kw.get("action")
                if action == "internship":
                    employer = str(kw.get("employer", "")).strip()
                    if not 3 <= len(employer) <= 120 or request.env["campus.internship"].sudo().search_count([("student_id", "=", student.id), ("state", "=", "draft")]) >= 5:
                        raise UserError("Enter an employer name and resolve existing pending internship requests.")
                    request.env["campus.internship"].sudo().create({"name": "Internship — " + student.name, "company_id": student.company_id.id, "student_id": student.id,
                        "employer": employer, "supervisor": str(kw.get("supervisor", ""))[:100], "supervisor_email": str(kw.get("email", ""))[:200],
                        "date_from": kw.get("date_from"), "date_to": kw.get("date_to"), "required_hours": float(kw.get("hours", 160))})
                elif action == "log":
                    internship = self._own("campus.internship", kw.get("internship_id"), student)
                    values = {"hours": float(kw.get("hours", 0)), "work": str(kw.get("work", ""))[:6000]}
                    upload = request.httprequest.files.get("evidence")
                    if upload and upload.filename:
                        values["evidence"] = base64.b64encode(upload.read(5 * 1024 * 1024 + 1))
                    week = fields.Date.to_date(kw.get("week"))
                    line = request.env["campus.internship.week"].sudo().search([("internship_id", "=", internship.id), ("week_start", "=", week)], limit=1)
                    if line:
                        line.write(values)
                    else:
                        line = request.env["campus.internship.week"].sudo().create(dict(values, internship_id=internship.id, week_start=week))
                    line.action_submit()
                elif action == "book":
                    slot = request.env["campus.mentoring.slot"].sudo().search([("id", "=", int(kw.get("slot_id"))), ("company_id", "=", student.company_id.id), ("mentor_id.state", "=", "active")], limit=1)
                    if not slot:
                        raise AccessError("This mentor appointment is unavailable.")
                    request.env["campus.mentoring.booking"].sudo().create({"name": "Mentoring — " + student.name, "company_id": student.company_id.id,
                        "student_id": student.id, "slot_id": slot.id, "goal": str(kw.get("goal", ""))[:3000]})
                elif action == "recheck":
                    script = self._own("campus.script.evaluation", kw.get("script_id"), student)
                    if script.state != "applied" or script.exam_id.campus_state != "published" or len(str(kw.get("reason", "")).strip()) < 10:
                        raise UserError("Request revaluation of a published result and explain the reason.")
                    if request.env["campus.script.recheck"].sudo().search_count([("script_id", "=", script.id), ("student_id", "=", student.id)]):
                        raise UserError("Revaluation has already been requested for this script.")
                    request.env["campus.script.recheck"].sudo().create({"name": "Revaluation — " + student.name, "company_id": student.company_id.id,
                        "student_id": student.id, "script_id": script.id, "reason": str(kw.get("reason", ""))[:3000]})
                elif action == "read":
                    notice = request.env["campus.mobile.notice"].sudo().search([("id", "=", int(kw.get("notice_id"))), ("user_id", "=", request.env.uid), ("state", "=", "sent")], limit=1)
                    if not notice:
                        raise AccessError("This notification is unavailable.")
                    notice._system_write({"state": "read"})
                elif action in {"cancel_booking", "mentor_feedback"}:
                    booking = self._own("campus.mentoring.booking", kw.get("booking_id"), student)
                    booking._lock()
                    if action == "cancel_booking":
                        if booking.slot_id.date_from <= fields.Datetime.now():
                            raise UserError("Contact the college office to change an appointment that has started.")
                        booking.action_decline()
                    else:
                        score = int(kw.get("score", 0))
                        if booking.state != "done" or booking.feedback_score or not 1 <= score <= 5:
                            raise UserError("Rate a completed mentoring session once, from 1 to 5.")
                        booking._system_write({"feedback_score": score})
                else:
                    raise UserError("Choose a supported student action.")
                return self._private(request.redirect("/my/campus/growth?saved=1"))
            except (UserError, ValueError, TypeError) as exc:
                request.env.cr.rollback()
                error = str(exc)
        domain = [("student_id", "=", student.id), ("company_id", "=", student.company_id.id)]
        courses = request.env["op.student.course"].sudo().search(domain).course_id
        plans = request.env["campus.graduation.plan"].sudo().search([("course_id", "in", courses.ids), ("company_id", "=", student.company_id.id), ("state", "=", "active")])
        progress = [(plan.name, plan._progress_for(student)) for plan in plans]
        values = {"student": student, "progress": progress, "error": error, "saved": kw.get("saved"),
            "internships": request.env["campus.internship"].sudo().search(domain),
            "slots": request.env["campus.mentoring.slot"].sudo().search([("company_id", "=", student.company_id.id), ("mentor_id.state", "=", "active"), ("state", "=", "open"), ("date_from", ">", fields.Datetime.now())], limit=100),
            "bookings": request.env["campus.mentoring.booking"].sudo().search(domain),
            "scripts": request.env["campus.script.evaluation"].sudo().search(domain + [("state", "=", "applied"), ("exam_id.campus_state", "=", "published")]),
            "rechecks": request.env["campus.script.recheck"].sudo().search(domain),
            "notices": request.env["campus.mobile.notice"].sudo().search([("user_id", "=", request.env.uid), ("state", "in", ["sent", "read"])], limit=100)}
        return self._private(request.render("ideastone_campus_advanced.portal_growth", values))

    @http.route("/my/campus/mentoring", auth="user", website=True, type="http", methods=["GET", "POST"], csrf=True)
    def mentoring(self, **kw):
        profiles = request.env["campus.mentor.profile"].sudo().search([("user_id", "=", request.env.uid), ("company_id", "in", request.env.user.company_ids.ids), ("state", "=", "active")])
        if not profiles:
            return request.not_found()
        error = ""
        if request.httprequest.method == "POST":
            try:
                if kw.get("action") == "slot":
                    profile = profiles.filtered(lambda rec: rec.id == int(kw.get("profile_id")))
                    if not profile:
                        raise AccessError("Choose your own approved mentor profile.")
                    begin, end = (datetime.fromisoformat(kw.get(key, "")) for key in ("date_from", "date_to"))
                    if begin.tzinfo or end.tzinfo:
                        raise UserError("Enter local appointment times without a timezone suffix. Your profile timezone is applied.")
                    zone = pytz.timezone(request.env.user.tz or "Asia/Kolkata")
                    try:
                        begin, end = (zone.localize(value, is_dst=None).astimezone(pytz.UTC).replace(tzinfo=None) for value in (begin, end))
                    except pytz.InvalidTimeError as exc:
                        raise UserError("Choose appointment times outside the missing or ambiguous daylight-saving hour.") from exc
                    request.env["campus.mentoring.slot"].sudo().create({"mentor_id": profile.id, "date_from": begin, "date_to": end})
                else:
                    booking = request.env["campus.mentoring.booking"].sudo().search([("id", "=", int(kw.get("booking_id"))), ("slot_id.mentor_id", "in", profiles.ids)], limit=1)
                    if not booking:
                        raise AccessError("This booking is not assigned to you.")
                    if kw.get("action") == "accept":
                        booking.action_accept()
                    elif kw.get("action") == "decline":
                        booking.action_decline()
                    elif kw.get("action") == "complete":
                        booking.write({"agreed_actions": str(kw.get("actions", ""))[:4000]})
                        booking.action_complete()
                    else:
                        raise UserError("Choose a supported mentoring action.")
                return self._private(request.redirect("/my/campus/mentoring?saved=1"))
            except (UserError, ValueError, TypeError) as exc:
                request.env.cr.rollback()
                error = str(exc)
        return self._private(request.render("ideastone_campus_advanced.portal_mentoring", {"profiles": profiles, "error": error,
            "bookings": request.env["campus.mentoring.booking"].sudo().search([("slot_id.mentor_id", "in", profiles.ids)])}))

    @http.route("/campus/internship/review/<string:token>", auth="public", website=True, type="http", methods=["GET", "POST"], csrf=True, sitemap=False)
    def employer(self, token, **kw):
        internship = request.env["campus.internship"].sudo().search([("feedback_token", "=", token), ("state", "=", "active")], limit=1) if 40 <= len(token) <= 60 else False
        if not internship:
            return request.not_found()
        error = ""
        if request.httprequest.method == "POST":
            try:
                internship._employer_feedback(int(kw.get("score", 0)), str(kw.get("feedback", "")))
                return self._private(request.make_response("Thank you. Your internship feedback has been recorded."))
            except (UserError, ValueError, TypeError) as exc:
                request.env.cr.rollback()
                error = str(exc)
        return self._private(request.render("ideastone_campus_advanced.employer_feedback", {"internship": internship, "error": error}))

    @http.route("/my/campus/devices", auth="user", website=True, type="http", methods=["GET", "POST"], csrf=True)
    def devices(self, **kw):
        device_model = request.env["campus.trusted.device"]
        token = request.httprequest.cookies.get("campus_device")
        current = device_model._current(token)
        error = ""
        if request.httprequest.method == "POST":
            try:
                if kw.get("action") == "enroll":
                    if current and current.state != "revoked":
                        raise UserError("This browser is already enrolled. Ask your college security reviewer to approve it.")
                    _device, token = device_model._enroll(kw.get("label", "My browser"))
                    response = self._private(request.redirect("/my/campus/devices"))
                    response.set_cookie("campus_device", token, max_age=365 * 86400, httponly=True, secure=request.httprequest.scheme == "https", samesite="Lax")
                    return response
                if kw.get("action") == "revoke":
                    own = device_model.sudo().search([("id", "=", int(kw.get("device_id"))), ("user_id", "=", request.env.uid)], limit=1)
                    if not own:
                        raise AccessError("Choose your own browser device.")
                    own._revoke()
                elif kw.get("action") == "subscribe":
                    current._subscribe(json.loads(kw.get("subscription", "{}")), kw.get("public_key"))
                else:
                    raise UserError("Choose a supported device action.")
                return self._private(request.redirect("/my/campus/devices?saved=1"))
            except (UserError, ValueError, TypeError) as exc:
                request.env.cr.rollback()
                error = str(exc)
        public_key = request.env["mail.partner.device"].get_web_push_vapid_public_key() if current.state == "approved" else ""
        return self._private(request.render("ideastone_campus_advanced.portal_devices", {"current": current, "error": error, "public_key": public_key,
            "devices": device_model.sudo().search([("user_id", "=", request.env.uid)])}))

    @http.route("/my/campus/mobile.webmanifest", auth="public", type="http", methods=["GET"], sitemap=False)
    def manifest(self):
        return request.make_json_response({"id": "/my/campus/growth", "name": "Ideastone Campus", "short_name": "Campus", "start_url": "/my/campus/growth", "scope": "/my/campus/",
            "display": "standalone", "background_color": "#f5f7fb", "theme_color": "#0b2c45", "icons": [{"src": "/ideastone_campus/static/src/img/icons/android-chrome-192x192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/ideastone_campus/static/src/img/icons/android-chrome-512x512.png", "sizes": "512x512", "type": "image/png"}]}, headers={"Content-Type": "application/manifest+json"})

    @http.route("/my/campus/mobile-worker.js", auth="public", type="http", methods=["GET"], sitemap=False)
    def worker(self):
        from odoo.modules.module import get_resource_path
        with open(get_resource_path("ideastone_campus_advanced", "static", "src", "mobile-worker.js"), encoding="utf-8") as source:
            return request.make_response(source.read(), headers=[("Content-Type", "application/javascript"), ("Cache-Control", "no-cache"), ("Service-Worker-Allowed", "/my/campus/")])
