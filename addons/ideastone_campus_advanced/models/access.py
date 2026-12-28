import hashlib
import json
import secrets
from urllib.parse import urlsplit

from odoo.addons.ideastone_campus_services.models.common import require
from odoo.exceptions import AccessDenied, AccessError, ValidationError
from odoo.http import request
from werkzeug.exceptions import Forbidden

from odoo import _, api, fields, models

SECURITY = "ideastone_campus_advanced.group_security"


def valid_push_endpoint(endpoint):
    try:
        parsed = urlsplit(endpoint)
        hosts = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "notify.windows.com", "push.apple.com")
        return (len(endpoint) <= 2048 and parsed.scheme == "https" and parsed.port in (None, 443) and not parsed.username and not parsed.password
            and any(parsed.hostname == host or (parsed.hostname or "").endswith("." + host) for host in hosts))
    except (ValueError, TypeError):
        return False


class AccessReview(models.Model):
    _name = "campus.access.review"
    _description = "College account access review and local offboarding"
    _inherit = "campus.services.record"
    user_id = fields.Many2one("res.users", required=True, check_company=True)
    reviewer_id = fields.Many2one("res.users", required=True, default=lambda self: self.env.user, check_company=True)
    due_date = fields.Date(required=True)
    successor_id = fields.Many2one("res.users", check_company=True)
    reason = fields.Text(required=True)
    role_snapshot = fields.Text(readonly=True, copy=False)
    reviewed_by = fields.Many2one("res.users", readonly=True, copy=False)
    reviewed_on = fields.Datetime(readonly=True, copy=False)
    state = fields.Selection([("draft", "Pending review"), ("retained", "Access retained"), ("offboarded", "Local account disabled")], default="draft", required=True)

    def _protected(self):
        return super()._protected() | {"role_snapshot"}

    def write(self, vals):
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain completed access reviews and create a new review."))
        return super().write(vals)

    def _review(self, offboard=False):
        require(self.env, SECURITY)
        self._lock()
        for rec in self:
            target = rec.user_id.sudo()
            if rec.state != "draft" or rec.reviewer_id != self.env.user or len((rec.reason or "").strip()) < 10:
                raise ValidationError(_("The assigned reviewer must record a meaningful review reason."))
            if not set(target.company_ids.ids) <= set(self.env.user.company_ids.ids):
                raise AccessError(_("A multi-college account needs a reviewer responsible for every assigned college."))
            snapshot = json.dumps({"login": target.login, "groups": sorted(target.groups_id.mapped("display_name")), "companies": target.company_ids.mapped("name")}, ensure_ascii=False, indent=2)
            if offboard:
                if target.id in {1, self.env.uid} or target == self.env.ref("base.user_admin"):
                    raise ValidationError(_("Keep the recovery administrator and your own account active."))
                if not rec.successor_id.active or rec.successor_id == target or rec.successor_id.share or not set(target.company_ids.ids) <= set(rec.successor_id.company_ids.ids):
                    raise ValidationError(_("Choose an active staff successor covering all of the account's colleges."))
                self.env["mail.activity"].sudo().search([("user_id", "=", target.id)]).write({"user_id": rec.successor_id.id})
                tasks = self.env["project.task"].sudo().search([("user_ids", "in", target.id), ("stage_id.fold", "=", False)])
                tasks.write({"user_ids": [(3, target.id), (4, rec.successor_id.id)]})
                target.write({"active": False})
                self.env["res.users.apikeys"].sudo().search([("user_id", "=", target.id)]).unlink()
                self.env["campus.trusted.device"].sudo().search([("user_id", "=", target.id), ("state", "!=", "revoked")])._revoke()
            rec._system_write({"state": "offboarded" if offboard else "retained", "role_snapshot": snapshot, "reviewed_by": self.env.uid, "reviewed_on": fields.Datetime.now()})

    def action_retain(self):
        self._review()

    def action_offboard(self):
        self._review(offboard=True)


class TrustedDevice(models.Model):
    _name = "campus.trusted.device"
    _description = "Approved browser device and optional notification subscription"
    _inherit = "campus.services.record"
    user_id = fields.Many2one("res.users", required=True, check_company=True)
    token_hash = fields.Char(required=True, readonly=True, groups=SECURITY, copy=False)
    push_device_id = fields.Many2one("mail.partner.device", readonly=True, groups=SECURITY, copy=False)
    approved_by = fields.Many2one("res.users", readonly=True, copy=False)
    state = fields.Selection([("draft", "Awaiting approval"), ("approved", "Approved"), ("revoked", "Revoked")], default="draft", required=True)
    _sql_constraints = [("device_token_unique", "unique(token_hash)", "A browser token can identify only one device.")]

    def _protected(self):
        return super()._protected() | {"approved_by", "push_device_id"}

    @api.model
    def _enroll(self, label):
        if not self.env.user.active or self.env.user._is_public():
            raise AccessError(_("Sign in before enrolling a device."))
        if self.sudo().search_count([("user_id", "=", self.env.uid), ("state", "!=", "revoked")]) >= 10:
            raise ValidationError(_("Revoke an unused browser before enrolling another device (maximum ten)."))
        token = secrets.token_urlsafe(32)
        device = self.sudo().create({"name": str(label).strip()[:80] or "My browser", "company_id": self.env.company.id,
            "user_id": self.env.uid, "token_hash": hashlib.sha256(token.encode()).hexdigest()})
        return device, token

    @api.model
    def _current(self, token):
        if not token or len(token) > 80:
            return self.sudo().browse()
        return self.sudo().search([("user_id", "=", self.env.uid), ("token_hash", "=", hashlib.sha256(token.encode()).hexdigest())], limit=1)

    def write(self, vals):
        if set(vals) - {"name"}:
            raise AccessError(_("Device ownership and credentials are fixed; use approval or revocation."))
        return super().write(vals)

    def action_approve(self):
        require(self.env, SECURITY)
        self._lock()
        if any(rec.state != "draft" or not rec.user_id.active or not set(rec.user_id.company_ids.ids) <= set(self.env.user.company_ids.ids) for rec in self):
            raise ValidationError(_("Approve a pending device for an active account."))
        self._system_write({"state": "approved", "approved_by": self.env.uid})

    def _revoke(self):
        devices = self.sudo().push_device_id
        self.sudo()._system_write({"state": "revoked", "push_device_id": False})
        devices.unlink()

    def action_revoke(self):
        require(self.env, SECURITY)
        self._lock()
        self._revoke()

    def _subscribe(self, subscription, public_key):
        self.ensure_one()
        if self.sudo().user_id != self.env.user:
            raise AccessError(_("Approve this browser before enabling notifications."))
        self = self.sudo()
        self._lock()
        if self.state != "approved":
            raise AccessError(_("Approve this browser before enabling notifications."))
        endpoint = str(subscription.get("endpoint", ""))
        if not valid_push_endpoint(endpoint):
            raise ValidationError(_("Use a supported browser push service over HTTPS."))
        keys = subscription.get("keys", {})
        if not isinstance(keys, dict) or set(keys) != {"p256dh", "auth"} or any(not isinstance(value, str) or not 8 <= len(value) <= 200 for value in keys.values()):
            raise ValidationError(_("The browser returned an invalid notification subscription."))
        native = self.env["mail.partner.device"]
        if native.sudo().search_count([("endpoint", "=", endpoint), ("partner_id", "!=", self.env.user.partner_id.id)]):
            raise AccessError(_("This subscription belongs to another account."))
        native.register_devices(vapid_public_key=public_key, endpoint=endpoint, keys=keys)
        registered = native.sudo().search([("endpoint", "=", endpoint), ("partner_id", "=", self.env.user.partner_id.id)], limit=1)
        self._system_write({"push_device_id": registered.id})


class CampusNotification(models.Model):
    _name = "campus.mobile.notice"
    _description = "Private campus notification inbox"
    _inherit = "campus.services.record"
    user_id = fields.Many2one("res.users", required=True, check_company=True)
    body = fields.Text(required=True)
    state = fields.Selection([("draft", "Draft"), ("sent", "In inbox"), ("read", "Read")], default="draft", required=True)

    def write(self, vals):
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Keep delivered notifications unchanged."))
        return super().write(vals)

    def action_send(self):
        require(self.env, "ideastone_erp.group_mvp_registrar")
        self._lock()
        for rec in self:
            if rec.state != "draft" or not rec.user_id.active:
                raise ValidationError(_("Send a draft notice to an active college account."))
            rec._system_write({"state": "sent"})
            # Reuse Odoo's established Web Push queue; the lock screen has no private data.
            devices = self.env["campus.trusted.device"].sudo().search([("user_id", "=", rec.user_id.id), ("state", "=", "approved")]).push_device_id
            devices = devices.filtered(lambda device, target=rec.user_id.partner_id: device.partner_id == target and valid_push_endpoint(device.endpoint))
            self.env["mail.notification.web.push"].sudo().create([{"user_device": device.id, "payload": json.dumps({"title": "Ideastone Campus", "body": "A new campus notice is available. Sign in to view it.", "data": {"url": "/my/campus/growth"}})} for device in devices])


class CampusPushDeviceBoundary(models.Model):
    _inherit = "mail.partner.device"

    def write(self, vals):
        # Native registration can update an existing endpoint. A trusted campus
        # link must retain its owner/provider even after a notice was queued.
        linked = self.env["campus.trusted.device"].sudo().search_count([("push_device_id", "in", self.ids)]) if self.ids else 0
        if linked and ("endpoint" in vals and not valid_push_endpoint(vals["endpoint"]) or "partner_id" in vals and any(rec.partner_id.id != vals["partner_id"] for rec in self)):
            raise ValidationError(_("Unregister the trusted notification device before changing its account or push provider."))
        return super().write(vals)


class CampusDevicePolicy(models.Model):
    _inherit = "res.users"
    campus_require_device = fields.Boolean(string="Require an approved campus browser", groups=SECURITY)

    def write(self, vals):
        if "campus_require_device" in vals:
            require(self.env, SECURITY)
            if vals["campus_require_device"]:
                for user in self:
                    if not self.env["campus.trusted.device"].sudo().search_count([("user_id", "=", user.id), ("state", "=", "approved")]):
                        raise ValidationError(_("Approve at least one browser before enforcing the device policy."))
        return super().write(vals)


class CampusDeviceGate(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _authenticate(cls, endpoint):
        result = super()._authenticate(endpoint)
        if request.session.uid:
            # Routes such as /web use auth='none'; their environment has no uid
            # yet even when the native session was successfully authenticated.
            user = request.env["res.users"].sudo().browse(request.session.uid).exists()
            if not user.active:
                request.session.logout(keep_db=True)
                raise AccessDenied()
            path = request.httprequest.path
            allowed = path in {"/web/login", "/web/session/authenticate", "/web/session/logout", "/my/campus/devices"} or path.startswith(("/web/static/", "/web/assets/", "/ideastone_campus_advanced/static/"))
            if user.campus_require_device and not allowed:
                device = request.env["campus.trusted.device"].with_user(user)._current(request.httprequest.cookies.get("campus_device"))
                if device.state != "approved":
                    raise Forbidden("This account requires an approved browser. Open /my/campus/devices to enroll or check approval.")
        return result
