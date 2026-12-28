from collections import Counter
from datetime import datetime, timedelta

import pytz
from odoo.addons.ideastone_campus_services.models.common import OFFICE, require
from odoo.exceptions import ValidationError

from odoo import _, api, fields, models


class SchedulePlan(models.Model):
    _name = "campus.schedule.plan"
    _description = "Reviewed automatic timetable proposal"
    _inherit = "campus.services.record"

    batch_id = fields.Many2one("op.batch", required=True, check_company=True)
    start_date = fields.Date(required=True)
    timezone = fields.Selection(selection=lambda self: [(tz, tz) for tz in pytz.common_timezones], default=lambda self: self.env.user.tz or "Asia/Kolkata", required=True)
    days = fields.Integer(default=6, required=True)
    start_hour = fields.Float(default=9, required=True)
    end_hour = fields.Float(default=16, required=True)
    duration = fields.Float(default=1, required=True, help="Hours per teaching period.")
    daily_limit = fields.Integer(default=5, required=True, string="Maximum periods per faculty per day")
    room_ids = fields.Many2many("op.classroom", string="Available rooms", required=True)
    request_ids = fields.One2many("campus.schedule.requirement", "plan_id")
    slot_ids = fields.One2many("campus.schedule.slot", "plan_id", copy=False)
    state = fields.Selection([("draft", "Requirements"), ("generated", "Proposal for review"), ("approved", "Approved timetable")], default="draft", required=True, copy=False, tracking=True)

    @api.constrains("start_hour", "end_hour", "duration", "days", "daily_limit")
    def _check_limits(self):
        for rec in self:
            if not (1 <= rec.days <= 14 and 0 <= rec.start_hour < rec.end_hour <= 24 and 0.25 <= rec.duration <= 4 and 1 <= rec.daily_limit <= 12):
                raise ValidationError(_("Use 1–14 days, valid working hours, 15–240 minute periods and a daily limit of 1–12."))

    def write(self, vals):
        if any(rec.state != "draft" for rec in self) and set(vals) - {"message_follower_ids", "activity_ids"}:
            raise ValidationError(_("Create a new plan to revise a generated or approved schedule."))
        return super().write(vals)

    def _window(self, local_day):
        zone = pytz.timezone(self.timezone)
        try:
            return tuple(zone.localize(datetime.combine(local_day, datetime.min.time()) + timedelta(hours=hour), is_dst=None).astimezone(pytz.UTC).replace(tzinfo=None) for hour in (self.start_hour, self.end_hour))
        except pytz.InvalidTimeError as exc:
            raise ValidationError(_("These working hours cross an ambiguous or missing local time. Adjust the plan's hours or timezone.")) from exc

    def _available(self, faculty, room, begin, end, planned):
        self.ensure_one()
        zone = pytz.timezone(self.timezone)
        local_day = pytz.UTC.localize(begin).astimezone(zone).date()
        day_begin = zone.localize(datetime.combine(local_day, datetime.min.time())).astimezone(pytz.UTC).replace(tzinfo=None)
        day_end = zone.localize(datetime.combine(local_day + timedelta(days=1), datetime.min.time())).astimezone(pytz.UTC).replace(tzinfo=None)
        if not faculty.active or faculty.company_id != self.company_id or not room.active or room not in self.room_ids or room.company_id != self.company_id:
            return False
        count = self.env["op.student.course"].search_count([("batch_id", "=", self.batch_id.id), ("state", "=", "running"),
            ("campus_date_from", "<=", local_day), "|", ("campus_date_to", "=", False), ("campus_date_to", ">=", local_day)])
        if room.capacity < count:
            return False
        # Timetable datetimes use UTC, as do native op.session records.
        sessions = self.env["op.session"].search([("company_id", "=", self.company_id.id), ("active", "=", True), ("state", "!=", "cancel"),
            ("start_datetime", "<", end), ("end_datetime", ">", begin), "|", "|", ("faculty_id", "=", faculty.id), ("classroom_id", "=", room.id), ("batch_id", "=", self.batch_id.id)])
        if sessions or any(item["begin"] < end and item["end"] > begin for item in planned):
            return False
        if faculty.emp_id and self.env["hr.leave"].sudo().search_count([("employee_id", "=", faculty.emp_id.id), ("state", "=", "validate"), ("date_from", "<", end), ("date_to", ">", begin)]):
            return False
        if self.env["campus.faculty.unavailable"].search_count([("faculty_id", "=", faculty.id), ("date_from", "<", end), ("date_to", ">", begin)]):
            return False
        held = self.env["op.session"].search_count([("faculty_id", "=", faculty.id), ("company_id", "=", self.company_id.id), ("active", "=", True), ("state", "!=", "cancel"),
            ("start_datetime", ">=", day_begin), ("start_datetime", "<", day_end)])
        return held + sum(item["faculty"] == faculty.id and day_begin <= item["begin"] < day_end for item in planned) < self.daily_limit

    def action_generate(self):
        require(self.env, *OFFICE)
        self.ensure_one()
        self._lock()
        if self.state != "draft" or not self.request_ids or not self.room_ids:
            raise ValidationError(_("Configure a draft plan with subjects, faculty and rooms."))
        planned = []
        # ponytail: deterministic first-fit proposals; staff can adjust requirements
        # and regenerate a new plan when a more complex timetable needs optimization.
        for request in self.request_ids.sorted(lambda line: (-line.periods, line.id)):
            for _period in range(request.periods):
                placed = False
                for day in range(self.days):
                    local_day = self.start_date + timedelta(days=day)
                    begin, stop = self._window(local_day)
                    while begin + timedelta(hours=self.duration) <= stop:
                        end = begin + timedelta(hours=self.duration)
                        room = next((room for room in self.room_ids.sorted("id") if self._available(request.faculty_id, room, begin, end, planned)), None)
                        if room:
                            planned.append({"faculty": request.faculty_id.id, "subject": request.subject_id.id, "room": room.id, "begin": begin, "end": end})
                            placed = True
                            break
                        begin = end
                    if placed:
                        break
                if not placed:
                    raise ValidationError(_("Could not place all requested periods. Adjust availability, rooms, daily limits or working hours; no official sessions were created."))
        self.slot_ids.unlink()
        self.env["campus.schedule.slot"].create([{"plan_id": self.id, "faculty_id": item["faculty"], "subject_id": item["subject"], "classroom_id": item["room"],
            "start_datetime": item["begin"], "end_datetime": item["end"]} for item in planned])
        self._system_write({"state": "generated"})

    def action_approve(self):
        require(self.env, *OFFICE)
        self.ensure_one()
        self._lock()
        if self.state == "approved":
            return
        if self.state != "generated":
            raise ValidationError(_("Generate and review a proposal first."))
        if Counter((line.faculty_id.id, line.subject_id.id) for line in self.slot_ids) != Counter({(line.faculty_id.id, line.subject_id.id): line.periods for line in self.request_ids}):
            raise ValidationError(_("The proposal must satisfy every requested teaching period."))
        planned = []
        for line in self.slot_ids.sorted("start_datetime"):
            local_start = pytz.UTC.localize(line.start_datetime).astimezone(pytz.timezone(self.timezone))
            window_start, window_end = self._window(local_start.date())
            if not self.start_date <= local_start.date() < self.start_date + timedelta(days=self.days) or line.start_datetime < window_start or line.end_datetime > window_end or abs((line.end_datetime - line.start_datetime).total_seconds() - self.duration * 3600) > 1 or not self._available(line.faculty_id, line.classroom_id, line.start_datetime, line.end_datetime, planned):
                raise ValidationError(_("A proposed allocation is no longer available. Nothing was published."))
            session = self.env["op.session"].create({"course_id": self.batch_id.course_id.id, "batch_id": self.batch_id.id, "subject_id": line.subject_id.id,
                "faculty_id": line.faculty_id.id, "classroom_id": line.classroom_id.id, "start_datetime": line.start_datetime, "end_datetime": line.end_datetime, "state": "confirm"})
            line._system_write({"session_id": session.id})
            # Native session conflict constraints lock faculty, room and batch.
        self._system_write({"state": "approved"})


class ScheduleRequirement(models.Model):
    _name = "campus.schedule.requirement"
    _description = "Teaching periods requested for a timetable"
    _inherit = "campus.advanced.child"
    _check_company_auto = True
    plan_id = fields.Many2one("campus.schedule.plan", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="plan_id.company_id", store=True)
    subject_id = fields.Many2one("op.subject", required=True, check_company=True)
    faculty_id = fields.Many2one("op.faculty", required=True, check_company=True)
    periods = fields.Integer(default=3, required=True)
    _sql_constraints = [("subject_faculty_unique", "unique(plan_id,subject_id,faculty_id)", "Use one requirement per subject/faculty."), ("periods_positive", "check(periods BETWEEN 1 AND 30)", "Use 1–30 periods per subject.")]

    @api.constrains("plan_id", "subject_id")
    def _check_subject(self):
        if any(rec.subject_id not in rec.plan_id.batch_id.course_id.subject_ids for rec in self):
            raise ValidationError(_("Use a subject from the section's configured programme."))


class ScheduleSlot(models.Model):
    _name = "campus.schedule.slot"
    _description = "Proposed timetable allocation"
    _inherit = "campus.advanced.child"
    _editable_states = {"draft", "generated"}
    _server_fields = {"session_id"}
    _check_company_auto = True
    plan_id = fields.Many2one("campus.schedule.plan", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="plan_id.company_id", store=True)
    subject_id = fields.Many2one("op.subject", required=True, check_company=True)
    faculty_id = fields.Many2one("op.faculty", required=True, check_company=True)
    classroom_id = fields.Many2one("op.classroom", required=True, check_company=True)
    start_datetime = fields.Datetime(required=True)
    end_datetime = fields.Datetime(required=True)
    session_id = fields.Many2one("op.session", readonly=True, copy=False)


class FacultyUnavailable(models.Model):
    _name = "campus.faculty.unavailable"
    _description = "Declared faculty timetable unavailability"
    _check_company_auto = True
    name = fields.Char(required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    faculty_id = fields.Many2one("op.faculty", required=True, check_company=True)
    date_from = fields.Datetime(required=True)
    date_to = fields.Datetime(required=True)

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        if any(rec.date_to <= rec.date_from for rec in self):
            raise ValidationError(_("End time must follow start time."))
        if self.faculty_id:
            self.env.cr.execute("UPDATE op_faculty SET id=id WHERE id IN %s", [tuple(self.faculty_id.ids)])


class SerializedTeachingSession(models.Model):
    _inherit = "op.session"

    @api.constrains("start_datetime", "end_datetime", "faculty_id", "batch_id", "classroom_id", "state", "active")
    def _check_mvp_session(self):
        # A SELECT lock alone leaves a stale REPEATABLE READ snapshot on a
        # concurrent insert. Touch resource row versions so Odoo retries it.
        for table, records in (("op_faculty", self.faculty_id), ("op_batch", self.batch_id), ("op_classroom", self.classroom_id)):
            if records:
                self.env.cr.execute(f'UPDATE "{table}" SET id=id WHERE id IN %s', [tuple(sorted(records.ids))])
        return super()._check_mvp_session()
