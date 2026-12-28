import math

from odoo.addons.ideastone_campus_services.models.common import FINANCE, OFFICE, require, validate_pdf
from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, fields, models


class ResearchGrant(models.Model):
    _name = "campus.research.grant"
    _description = "Research award, project budget and verified outputs"
    _inherit = "campus.services.record"
    sponsor_id = fields.Many2one("res.partner", required=True, check_company=True)
    principal_id = fields.Many2one("res.users", required=True, check_company=True, string="Principal investigator")
    award_reference = fields.Char(required=True)
    award_pdf = fields.Binary(attachment=False, required=True)
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    proposed_budget = fields.Monetary(required=True)
    approved_budget = fields.Monetary(readonly=True, copy=False)
    spent = fields.Monetary(compute="_compute_spent")
    remaining = fields.Monetary(compute="_compute_spent")
    project_id = fields.Many2one("project.project", readonly=True, copy=False, check_company=True)
    output_ids = fields.One2many("campus.research.output", "grant_id")
    bill_ids = fields.One2many("account.move", "campus_research_grant_id", readonly=True, groups=FINANCE[0])
    budget_revision = fields.Integer(readonly=True, copy=False)
    state = fields.Selection([("draft", "Award review"), ("approved", "Approved project"), ("closed", "Closed with outputs")], default="draft", required=True, copy=False)

    def _protected(self):
        return super()._protected() | {"approved_budget", "project_id", "budget_revision", "bill_ids"}

    @api.depends("bill_ids.state", "bill_ids.amount_total_signed", "bill_ids.move_type", "approved_budget")
    def _compute_spent(self):
        for rec in self:
            # Aggregate native company-currency balances, including posted refunds.
            bills = self.env["account.move"].sudo().search([("campus_research_grant_id", "=", rec.id), ("state", "=", "posted")])
            rec.spent = sum(abs(bill.amount_total_signed) * (-1 if bill.move_type == "in_refund" else 1) for bill in bills)
            rec.remaining = rec.approved_budget - rec.spent

    @api.constrains("proposed_budget", "date_from", "date_to", "principal_id", "award_pdf")
    def _check_grant(self):
        for rec in self.with_context(bin_size=False):
            if not math.isfinite(rec.proposed_budget) or rec.proposed_budget <= 0 or rec.date_to < rec.date_from or rec.company_id not in rec.principal_id.company_ids:
                raise ValidationError(_("Check the positive grant budget, award period and college investigator."))
            validate_pdf(rec.award_pdf)

    def write(self, vals):
        if any(rec.state != "draft" for rec in self):
            raise ValidationError(_("Retain the approved grant envelope and award evidence."))
        return super().write(vals)

    def action_approve(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state != "draft" or not rec.principal_id.active or rec.principal_id.share or not rec.principal_id.has_group("ideastone_campus_advanced.group_research"):
                raise ValidationError(_("Approve a new award with an active college staff investigator holding the Campus research role."))
            project = self.env["project.project"].sudo().create({"name": rec.name, "company_id": rec.company_id.id, "user_id": rec.principal_id.id, "privacy_visibility": "followers"})
            project.message_subscribe(partner_ids=[rec.principal_id.partner_id.id, self.env.user.partner_id.id])
            rec._system_write({"approved_budget": rec.proposed_budget, "project_id": project.id, "state": "approved"})

    def action_close(self):
        require(self.env, *OFFICE)
        self._lock()
        for rec in self:
            if rec.state != "approved" or rec.date_to > fields.Date.context_today(rec) or not rec.output_ids:
                raise ValidationError(_("Close the project after its award period and recording its research outputs."))
            pending = rec.project_id.sudo().task_ids.filtered(lambda task: not task.stage_id.fold)
            if pending:
                raise ValidationError(_("Complete or close the project milestones before closing the grant."))
            rec._system_write({"state": "closed"})

    def action_project(self):
        self.ensure_one()
        self.check_access_rule("read")
        return {"type": "ir.actions.act_window", "name": _("Research milestones"), "res_model": "project.task", "view_mode": "kanban,tree,form", "domain": [("project_id", "=", self.project_id.id)], "context": {"default_project_id": self.project_id.id}}

    def action_bills(self):
        require(self.env, *FINANCE)
        self.ensure_one()
        self.check_access_rule("read")
        return {"type": "ir.actions.act_window", "name": _("Research vendor bills and refunds"), "res_model": "account.move", "view_mode": "tree,form", "domain": [("campus_research_grant_id", "=", self.id)], "context": {"default_campus_research_grant_id": self.id, "default_move_type": "in_invoice"}}


class ResearchOutput(models.Model):
    _name = "campus.research.output"
    _description = "Research publication, prototype or project evidence"
    _check_company_auto = True
    name = fields.Char(required=True)
    grant_id = fields.Many2one("campus.research.grant", required=True, check_company=True, ondelete="restrict")
    company_id = fields.Many2one(related="grant_id.company_id", store=True)
    kind = fields.Selection([("paper", "Publication"), ("prototype", "Prototype"), ("patent", "Patent / IP filing"), ("report", "Project report")], default="report", required=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    identifier = fields.Char(string="DOI / filing / report reference")
    evidence = fields.Binary(attachment=False, required=True)

    @api.constrains("evidence", "grant_id")
    def _check_output(self):
        for rec in self.with_context(bin_size=False):
            if rec.grant_id.state != "approved":
                raise ValidationError(_("Record outputs for an active research project."))
            validate_pdf(rec.evidence)

    def write(self, vals):
        if any(rec.grant_id.state == "closed" for rec in self) or "grant_id" in vals:
            raise ValidationError(_("Retain outputs of the original research project."))
        return super().write(vals)

    def unlink(self):
        if any(rec.grant_id.state == "closed" for rec in self):
            raise ValidationError(_("Retain the closed project's evidence."))
        return super().unlink()


class ResearchVendorBill(models.Model):
    _inherit = "account.move"
    campus_research_grant_id = fields.Many2one("campus.research.grant", check_company=True, copy=False, string="Research grant")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            original = self.browse(vals.get("reversed_entry_id")).exists()
            if original.campus_research_grant_id:
                vals["campus_research_grant_id"] = original.campus_research_grant_id.id
        return super().create(vals_list)

    def write(self, vals):
        if "campus_research_grant_id" in vals and any(rec.reversed_entry_id.campus_research_grant_id and rec.reversed_entry_id.campus_research_grant_id.id != vals["campus_research_grant_id"] for rec in self):
            raise ValidationError(_("A vendor reversal must retain the original research grant."))
        if "campus_research_grant_id" in vals and any(rec.state != "draft" for rec in self):
            raise AccessError(_("Retain the grant allocation of posted accounting entries."))
        return super().write(vals)

    def _post(self, soft=True):
        grants = self.campus_research_grant_id.sorted("id")
        for grant in grants:
            # Serialize against another posting under Odoo's REPEATABLE READ isolation.
            self.env.cr.execute("UPDATE campus_research_grant SET budget_revision=COALESCE(budget_revision,0)+1 WHERE id=%s", [grant.id])
            grant.invalidate_recordset()
            candidates = self.filtered(lambda move, target=grant: move.campus_research_grant_id == target and move.state != "posted")
            if any(move.move_type not in {"in_invoice", "in_refund"} or move.company_id != grant.company_id for move in candidates):
                raise ValidationError(_("Research costs must be this college's vendor bills or vendor refunds."))
            if any(move.reversed_entry_id.campus_research_grant_id and move.reversed_entry_id.campus_research_grant_id != grant for move in candidates):
                raise ValidationError(_("A vendor reversal must retain its original research grant."))
            additional = sum(abs(bill.amount_total_signed) * (-1 if bill.move_type == "in_refund" else 1) for bill in candidates)
            if additional > 0 and grant.state != "approved" or grant.currency_id.compare_amounts(grant.spent + additional, grant.approved_budget) > 0 or grant.currency_id.compare_amounts(grant.spent + additional, 0) < 0:
                raise ValidationError(_("This posting would exceed the approved research budget, or the project is closed."))
        return super()._post(soft=soft)
