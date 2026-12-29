from odoo.addons.ideastone_campus_services.models.common import OFFICE, require
from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models


class MentorProfile(models.Model):
    _name = "campus.mentor.profile"
    _description = "College-verified alumni mentor"
    _inherit = "campus.services.record"
    alumni_id = fields.Many2one("campus.alumni", required=True, check_company=True)
    user_id = fields.Many2one("res.users", required=True, check_company=True)
    industry = fields.Char(required=True)
    skills = fields.Char(required=True)
    bio = fields.Text(required=True)
    consent = fields.Boolean(string="Alumnus consents to mentoring profile publication")
    slot_ids = fields.One2many("campus.mentoring.slot", "mentor_id")
    state = fields.Selection([("draft", "Pending college verification"), ("active", "Approved mentor"), ("inactive", "Not accepting bookings")], default="draft", required=True)
    _sql_constraints = [("mentor_user_once", "unique(user_id,company_id)", "This account already has a college mentoring profile.")]

    def write(self, vals):
        require(self.env, *OFFICE)
        if set(vals) & {"alumni_id", "user_id"} and any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain the identity of a verified mentor."))
        result = super().write(vals)
        if vals.get("consent") is False:
            self.filtered(lambda rec: rec.state == "active")._system_write({"state": "inactive"})
        return result

    def action_activate(self):
        require(self.env, *OFFICE)
        self._lock()
        if any(not rec.consent or rec.company_id not in rec.user_id.company_ids or rec.alumni_id.company_id != rec.company_id or rec.alumni_id.student_id.company_id != rec.company_id for rec in self):
            raise ValidationError(_("Verify the alumni record, college account and publication consent."))
        self._system_write({"state": "active"})

    def action_pause(self):
        require(self.env, *OFFICE)
        self._lock()
        self._system_write({"state": "inactive"})


class MentoringSlot(models.Model):
    _name = "campus.mentoring.slot"
    _description = "Alumni mentor appointment availability"
    _check_company_auto = True
    mentor_id = fields.Many2one("campus.mentor.profile", required=True, ondelete="restrict", check_company=True)
    company_id = fields.Many2one(related="mentor_id.company_id", store=True)
    date_from = fields.Datetime(required=True)
    date_to = fields.Datetime(required=True)
    state = fields.Selection([("open", "Open"), ("reserved", "Student request pending"), ("booked", "Mentor accepted"), ("done", "Completed")], default="open", required=True, readonly=True)

    @api.constrains("date_from", "date_to", "mentor_id")
    def _check_dates(self):
        for rec in self:
            if not 900 <= (rec.date_to - rec.date_from).total_seconds() <= 7200:
                raise ValidationError(_("Mentoring appointments must be 15–120 minutes."))
            rec.mentor_id._lock()
            if self.search_count([("id", "!=", rec.id), ("mentor_id", "=", rec.mentor_id.id), ("date_from", "<", rec.date_to), ("date_to", ">", rec.date_from)]):
                raise ValidationError(_("This mentor already has an overlapping availability slot."))

    @api.model_create_multi
    def create(self, vals_list):
        if any("state" in vals for vals in vals_list) or "default_state" in self.env.context:
            raise AccessError(_("New mentoring slots start open."))
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) & {"state", "mentor_id", "company_id"} or any(rec.state != "open" for rec in self):
            raise ValidationError(_("Keep reserved appointment details and use the booking actions."))
        return super().write(vals)

    def _set_state(self, state):
        return super().write({"state": state})

    def unlink(self):
        if any(rec.state != "open" for rec in self):
            raise ValidationError(_("Retain mentoring appointment history."))
        return super().unlink()


class MentoringBooking(models.Model):
    _name = "campus.mentoring.booking"
    _description = "Student alumni mentoring request and agreed actions"
    _inherit = "campus.services.record"
    slot_id = fields.Many2one("campus.mentoring.slot", required=True, check_company=True)
    student_id = fields.Many2one("op.student", required=True, check_company=True)
    goal = fields.Text(required=True)
    agreed_actions = fields.Text()
    feedback_score = fields.Integer(readonly=True)
    state = fields.Selection([("draft", "Request"), ("accepted", "Mentor accepted"), ("declined", "Declined / cancelled"), ("done", "Completed")], default="draft", required=True)

    def _protected(self):
        return super()._protected() | {"feedback_score"}

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec.slot_id.mentor_id._lock()
            rec.slot_id.invalidate_recordset()
            if rec.slot_id.mentor_id.state != "active" or rec.slot_id.state != "open" or rec.slot_id.date_from <= fields.Datetime.now():
                raise ValidationError(_("Choose a future, open appointment with an approved mentor."))
            if rec.slot_id.mentor_id.company_id != rec.company_id or len((rec.goal or "").strip()) < 10:
                raise ValidationError(_("Choose a mentor from the college and describe your career goal."))
            rec.slot_id._set_state("reserved")
        return records

    def write(self, vals):
        if set(vals) - {"agreed_actions"} or any(rec.state != "accepted" for rec in self):
            raise ValidationError(_("Keep the request details; record agreed actions on an accepted session."))
        for rec in self:
            rec._mentor_access()
        return super().write(vals)

    def _mentor_access(self):
        if not self.env.su and not self.env.user.has_group(OFFICE[0]) and self.slot_id.mentor_id.user_id != self.env.user:
            raise AccessError(_("Only the appointed mentor or college office can update this session."))

    def _move(self, target):
        self._lock()
        for rec in self:
            rec._mentor_access()
            rec.slot_id.mentor_id._lock()
            if target == "accepted" and rec.state != "draft" or target == "declined" and rec.state not in {"draft", "accepted"} or target == "done" and (rec.state != "accepted" or not (rec.agreed_actions or "").strip() or rec.slot_id.date_to > fields.Datetime.now()):
                raise ValidationError(_("Check the booking status, appointment time and agreed actions."))
            rec._system_write({"state": target})
            rec.slot_id._set_state({"accepted": "booked", "declined": "open", "done": "done"}[target])

    def action_accept(self):
        self._move("accepted")

    def action_decline(self):
        self._move("declined")

    def action_complete(self):
        self._move("done")
