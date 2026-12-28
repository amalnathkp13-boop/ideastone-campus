import json
import logging
import os
import subprocess
import sys
import uuid
from datetime import timedelta
from pathlib import Path

from odoo.addons.ideastone_campus_services.models.common import require
from odoo.exceptions import ValidationError
from odoo.tools import config

from odoo import _, api, fields, models

RECOVERY = "ideastone_campus_advanced.group_recovery"
_logger = logging.getLogger(__name__)


class BackupPolicy(models.Model):
    _name = "campus.backup.policy"
    _description = "Encrypted database and filestore recovery policy"
    name = fields.Char(required=True, default="Campus database and filestore")
    enabled = fields.Boolean()
    next_run = fields.Datetime(default=fields.Datetime.now, required=True)
    interval_days = fields.Integer(default=1, required=True)
    verify_restore = fields.Boolean(default=True, help="Decrypt and restore into a disposable database; never starts its HTTP server or scheduled jobs.")
    configured = fields.Boolean(compute="_compute_configured")
    run_ids = fields.One2many("campus.backup.run", "policy_id", readonly=True)

    def _compute_configured(self):
        for rec in self:
            rec.configured = bool(os.environ.get("CAMPUS_BACKUP_RECIPIENT") and (not rec.verify_restore or os.environ.get("CAMPUS_BACKUP_IDENTITY_FILE")))

    @api.constrains("interval_days")
    def _check_interval(self):
        if any(not 1 <= rec.interval_days <= 30 for rec in self):
            raise ValidationError(_("Schedule backups every 1–30 days."))

    def _queue(self):
        self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ["campus-backup:" + self.env.cr.dbname])
        for rec in self:
            self.env.cr.execute("SELECT id FROM campus_backup_policy WHERE id=%s FOR UPDATE", [rec.id])
            if not rec.configured:
                raise ValidationError(_("Configure the public age recipient and recovery identity mount on the server first."))
            if self.env["campus.backup.run"].search_count([("state", "=", "queued")]):
                raise ValidationError(_("A database backup is already queued."))
            self.env["campus.backup.run"].sudo().with_context({}).create({"policy_id": rec.id, "name": uuid.uuid4().hex, "state": "queued"})

    def action_queue(self):
        require(self.env, RECOVERY)
        self._queue()
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {"title": _("Backup queued"), "message": _("The recovery worker will record the result here."), "sticky": False}}

    @api.model
    def _cron_backup(self):
        # One worker per database, including concurrent manual/cron invocations.
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", ["campus-backup:" + self.env.cr.dbname])
        if not self.env.cr.fetchone()[0]:
            return
        queued = self.env["campus.backup.run"].search([("state", "=", "queued")], limit=1)
        if not queued:
            policy = self.search([("enabled", "=", True), ("next_run", "<=", fields.Datetime.now())], limit=1)
            if not policy or not policy.configured:
                return
            policy._queue()
            queued = policy.run_ids.filtered(lambda run: run.state == "queued")
        queued._execute()


class BackupRun(models.Model):
    _name = "campus.backup.run"
    _description = "Recovery job result (no backup download access)"
    _order = "id desc"
    policy_id = fields.Many2one("campus.backup.policy", required=True, ondelete="restrict")
    name = fields.Char(default=lambda self: uuid.uuid4().hex, required=True, readonly=True)
    started = fields.Datetime(readonly=True)
    completed = fields.Datetime(readonly=True)
    state = fields.Selection([("queued", "Queued"), ("done", "Encrypted backup completed"), ("failed", "Failed — investigate")], default="queued", required=True)
    verified = fields.Boolean(readonly=True, string="Database + filestore restore verified")
    size_bytes = fields.Float(readonly=True, digits=(20, 0))
    filename = fields.Char(readonly=True)
    details = fields.Text(readonly=True)

    def _execute(self):
        self.ensure_one()
        if self.state != "queued":
            return
        self.write({"started": fields.Datetime.now()})
        environment = dict(os.environ, PGHOST=str(config["db_host"] or "db"), PGPORT=str(config["db_port"] or 5432), PGUSER=str(config["db_user"]),
            PGPASSWORD=str(config["db_password"]), CAMPUS_DATA_DIR=str(config["data_dir"]))
        directory = Path(os.environ.get("CAMPUS_BACKUP_DIR", "/var/lib/odoo/campus-backups"))
        environment["CAMPUS_BACKUP_DIAGNOSTICS"] = str(directory / (self.name + ".error.log"))
        args = [sys.executable, str(Path(__file__).parent.parent / "tools" / "backup.py"), self.env.cr.dbname, self.name]
        if self.policy_id.verify_restore:
            args.append("--verify")
        try:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            result = subprocess.run(args, env=environment, capture_output=True, timeout=2700, check=False)
            if result.returncode:
                # No credentials or unredacted subprocess stderr in database/UI logs.
                try:
                    detail = json.loads(result.stdout).get("error")
                except ValueError:
                    detail = ""
                raise RuntimeError(detail or "Backup or restore verification failed. Check restricted server diagnostics and configuration.")
            data = json.loads(result.stdout)
            self.write({"state": "done", "verified": data["verified"], "filename": data["filename"], "size_bytes": data["bytes"],
                "details": "Encrypted snapshot stored in the restricted server backup directory. " + ("Disposable PostgreSQL restore and referenced filestore checks passed. No restored application or cron was started." if data["verified"] else "Restore verification was not requested.")})
        except (OSError, ValueError, subprocess.TimeoutExpired, RuntimeError) as exc:
            _logger.warning("Campus recovery job %s failed: %s", self.name, type(exc).__name__)
            self.write({"state": "failed", "details": (str(exc) if isinstance(exc, RuntimeError) else "Backup or restore verification failed. Check server configuration, tools, free space and database privileges.") + " No production restore was attempted."})
        self.write({"completed": fields.Datetime.now()})
        self.policy_id.next_run = fields.Datetime.now() + timedelta(days=self.policy_id.interval_days)
