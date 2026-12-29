from datetime import timedelta

from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models


class AttendanceRevision(models.Model):
    _inherit = "op.attendance.sheet"

    campus_offline_revision = fields.Integer(default=0, readonly=True, copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        if "default_campus_offline_revision" in self.env.context or any("campus_offline_revision" in vals for vals in vals_list):
            raise AccessError(_("Attendance versions are assigned by the server."))
        return super().create(vals_list)

    def write(self, vals):
        if "campus_offline_revision" in vals:
            raise AccessError(_("Attendance versions are assigned by the server."))
        return super().write(vals)

    def _touch_offline_revision(self):
        self = self.filtered("campus_managed")
        if not self:
            return
        self.check_access_rights("write")
        self.check_access_rule("write")
        self._check_teaching_allocation()
        if self.ids:
            self.env.cr.execute("SELECT id FROM op_attendance_sheet WHERE id IN %s ORDER BY id FOR UPDATE", [tuple(self.ids)])
            self.env.cr.execute("UPDATE op_attendance_sheet SET campus_offline_revision=COALESCE(campus_offline_revision,0)+1 WHERE id IN %s", [tuple(self.ids)])
            self.invalidate_recordset()


class AttendanceLineRevision(models.Model):
    _inherit = "op.attendance.line"

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.attendance_id._touch_offline_revision()
        return records

    def write(self, vals):
        self.attendance_id._touch_offline_revision()
        return super().write(vals)

    def unlink(self):
        self.attendance_id._touch_offline_revision()
        return super().unlink()


class OfflineAttendance(models.AbstractModel):
    _name = "campus.offline.attendance"
    _description = "Conflict-aware offline attendance synchronization"

    def _faculty(self):
        if not self.env.user.has_group("openeducat_attendance.group_op_attendance_user"):
            raise AccessError(_("Attendance permission is required."))
        return self.env["op.faculty"].search([("user_id", "=", self.env.uid), ("company_id", "=", self.env.company.id)], limit=1)

    def _sheet(self, sheet_id):
        faculty = self._faculty()
        if type(sheet_id) is not int or not faculty:
            raise AccessError(_("Choose one of your assigned attendance sheets."))
        sheet = self.env["op.attendance.sheet"].browse(sheet_id).exists()
        sheet.check_access_rights("write")
        sheet.check_access_rule("write")
        if not sheet or not sheet.campus_managed or sheet.company_id != self.env.company or sheet.faculty_id != faculty:
            raise AccessError(_("Choose one of your assigned attendance sheets."))
        sheet._check_teaching_allocation()
        return sheet

    def _version(self, sheet):
        # Exact server values, including every roster line; no browser clock is used.
        return {"revision": sheet.campus_offline_revision, "sheet": fields.Datetime.to_string(sheet.write_date), "state": sheet.state,
                "lines": [[line.id, fields.Datetime.to_string(line.write_date), line.campus_status] for line in sheet.attendance_line.sorted("id")]}

    @api.model
    def sessions(self):
        faculty = self._faculty()
        today = fields.Date.context_today(self)
        sheets = self.env["op.attendance.sheet"].search([("company_id", "=", self.env.company.id), ("faculty_id", "=", faculty.id if faculty else 0),
            ("campus_managed", "=", True), ("state", "in", ["draft", "start"]), ("attendance_date", ">=", today - timedelta(days=14)), ("attendance_date", "<=", today)], limit=100, order="attendance_date desc,id desc")
        return {"identity": {"uid": self.env.uid, "company": self.env.company.id, "db": self.env.cr.dbname},
                "sheets": [{"id": sheet.id, "label": f"{sheet.attendance_date} · {sheet.batch_id.name} · {sheet.session_id.subject_id.name or sheet.campus_manual_subject_id.name}"} for sheet in sheets]}

    @api.model
    def load(self, sheet_id):
        sheet = self._sheet(sheet_id)
        # A parent write forces an Odoo retry if a native roster mutation committed
        # while this REPEATABLE READ transaction waited. A SELECT lock alone cannot.
        self.env.cr.execute("UPDATE op_attendance_sheet SET campus_offline_revision=campus_offline_revision WHERE id=%s", [sheet.id])
        sheet.invalidate_recordset()
        sheet._mvp_lock()
        if sheet.state not in {"draft", "start"} or sheet.attendance_date > fields.Date.context_today(self):
            raise ValidationError(_("Load a draft attendance sheet up to today."))
        sheet.action_campus_roster()
        if not sheet.attendance_line:
            raise ValidationError(_("No students are enrolled for this class date."))
        if len(sheet.attendance_line) > 1000:
            raise ValidationError(_("Use online Take attendance for a roster exceeding 1000 students."))
        return {"id": sheet.id, "label": f"{sheet.attendance_date} · {sheet.batch_id.name}", "version": self._version(sheet),
                "rows": [{"id": line.id, "name": line.student_id.name, "register": line.student_id.register_no or "", "status": line.campus_status} for line in sheet.attendance_line.sorted("id")]}

    @api.model
    def sync(self, sheet_id, version, marks):
        sheet = self._sheet(sheet_id)
        self.env.cr.execute("UPDATE op_attendance_sheet SET campus_offline_revision=campus_offline_revision WHERE id=%s", [sheet.id])
        sheet.invalidate_recordset()
        sheet._mvp_lock()
        # Lock child rows too: native mark entry must not race with the comparison.
        if sheet.attendance_line:
            self.env.cr.execute("SELECT id FROM op_attendance_line WHERE id IN %s ORDER BY id FOR UPDATE", [tuple(sheet.attendance_line.ids)])
            sheet.attendance_line.invalidate_recordset()
        if not isinstance(marks, list) or len(marks) != len(sheet.attendance_line) or any(not isinstance(mark, dict) or type(mark.get("id")) is not int or mark.get("status") not in {"present", "absent", "late", "excused"} for mark in marks):
            raise ValidationError(_("Send exactly one valid mark for each roster student."))
        by_id = {mark["id"]: mark["status"] for mark in marks}
        if len(by_id) != len(marks) or set(by_id) != set(sheet.attendance_line.ids):
            raise ValidationError(_("The roster changed. Reload it before submitting."))
        # A lost response can be retried safely; a different submitted result is a conflict.
        same = all(by_id[line.id] == line.campus_status for line in sheet.attendance_line)
        if sheet.state == "done" and same and sheet.campus_submitted_by == self.env.user:
            return {"status": "submitted", "id": sheet.id}
        if sheet.state not in {"draft", "start"} or version != self._version(sheet):
            return {"status": "conflict", "message": _("Attendance changed on the server. Your local marks are retained. Reload and review; nothing was overwritten.")}
        for line in sheet.attendance_line:
            line.campus_status = by_id[line.id]
        sheet.attendance_done()
        return {"status": "submitted", "id": sheet.id}
