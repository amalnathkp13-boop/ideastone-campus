import base64
import csv
import io
from collections import defaultdict
from datetime import timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.osv import expression

from odoo import _, api, fields, models

from .policy import FACULTY_OUTCOMES, HRD_GROUP, ROLES, STAGES

TABS = [("overview", "Overview"), ("indents", "Requests & indents"), ("approvals", "Approvals"),
        ("quotations", "Quotations"), ("comparison", "Vendor Comparison"), ("orders", "Purchase Orders"),
        ("vendors", "Vendor Directory"), ("reports", "Reports")]


class ProcurementNavigation(models.AbstractModel):
    _inherit = "campus.dashboard"

    def _client_action_models(self):
        return dict(super()._client_action_models(), **{
            f"ideastone_procurement.action_{key}": "campus.purchase.request" for key, _ in TABS})

    @api.model
    def get_overview(self):
        data = super().get_overview()
        service = self.env["campus.procurement.workspace"]
        if service._authorized():
            entries = [{"label": label, "action": f"ideastone_procurement.action_{key}",
                        "action_id": self.env.ref(f"ideastone_procurement.action_{key}").id,
                        "model": "campus.purchase.request", "group": "Indent & Procurement", "allowed": True}
                       for key, label in service._tabs()]
            data["faculty_modules"] = [m for m in data.get("faculty_modules", []) if m["key"] != "procurement"]
            data["faculty_modules"].insert(min(2, len(data["faculty_modules"])), {
                "key": "procurement", "label": "Indent & Procurement", "icon": "shopping-bag", "items": entries})
            data["navigation"] += entries
        return data


class ProcurementWorkspace(models.AbstractModel):
    _name = "campus.procurement.workspace"
    _description = "Permission-scoped campus procurement workspace"

    @api.model
    def _cron_quote_expiry(self):
        today = fields.Date.context_today(self)
        quotes = self.env["campus.procurement.quotation"].search([
            ("superseded", "=", False), ("expiry_notified", "=", False), ("valid_until", ">=", today),
            ("valid_until", "<=", today + timedelta(days=3)),
            ("indent_id.procurement_state", "in", ["collecting", "vendor_review", "vendor_approved"]),
        ], limit=500)
        for quote in quotes:
            parent = quote.indent_id
            parent._lock()
            if quote not in parent._current_quotes() or quote.expiry_notified:
                continue
            for user in parent.assigned_user_id | parent.management_user_id:
                parent._notify(user, _("Quotation %s expires on %s", quote.reference, quote.valid_until))
            quote._mark_expiry_notified()
            parent._audit("quotation_expiry_alert", quote.reference)

    def _authorized(self):
        user = self.env.user
        return user.has_group("base.group_user") and any(user.has_group(group) for group in [
            "ideastone_procurement.group_requester", "openeducat_core.group_op_faculty",
            "ideastone_erp.group_purchasing", HRD_GROUP, *ROLES.values()])

    def _require(self):
        if not self._authorized():
            raise AccessError(_("Procurement access is not assigned to this account."))

    def _faculty_only(self):
        return not any(self.env.user.has_group(group)
                       for group in ["ideastone_erp.group_purchasing", HRD_GROUP, *ROLES.values()])

    def _tabs(self):
        if self._faculty_only():
            tabs = [("indents", _("My requests"))]
            if self.env["campus.purchase.request"].search_count([
                ("procurement_workflow", "=", True), ("company_id", "=", self.env.company.id),
                ("assigned_user_id", "=", self.env.uid), ("procurement_state", "=", "collecting"),
            ], limit=1):
                tabs.append(("quotations", _("Vendor quotations")))
            return tabs
        if not any(self.env.user.has_group(group) for group in [
            "ideastone_erp.group_mvp_owner", "ideastone_erp.group_purchasing", "ideastone_erp.group_manager",
        ]) and any(self.env.user.has_group(group) for group in [
            "ideastone_erp.group_mvp_hod", "ideastone_principal.group_principal",
        ]):
            return [(key, title) for key, title in TABS if key in {"overview", "indents", "approvals", "reports"}]
        broad = any(self.env.user.has_group(g) for g in ["ideastone_erp.group_purchasing", *ROLES.values()])
        return TABS if broad else [(key, title) for key, title in TABS if key not in {"approvals", "orders", "reports"}]

    def _domain(self, filters=None):
        self._require()
        filters = filters or {}
        if not isinstance(filters, dict):
            raise ValidationError(_("Use valid procurement filters."))
        domain = [("procurement_workflow", "=", True), ("company_id", "=", self.env.company.id)]
        query = str(filters.get("search", "")).strip()[:120]
        if query:
            domain += ["|", "|", "|", "|", ("reference", "ilike", query), ("indent_number", "ilike", query),
                       ("name", "ilike", query), ("event_name", "ilike", query),
                       ("department_id.name", "ilike", query)]
        if filters.get("status"):
            status = filters["status"]
            if self._faculty_only() and status in FACULTY_OUTCOMES:
                domain.append(("procurement_state", "in", sorted(FACULTY_OUTCOMES[status][1])))
            elif not self._faculty_only() and status in dict(STAGES):
                domain.append(("procurement_state", "=", status))
            else:
                raise ValidationError(_("Select a valid indent status."))
        try:
            if filters.get("department_id"):
                domain.append(("department_id", "=", int(filters["department_id"])))
            for key, operator in [("date_from", ">="), ("date_to", "<=")]:
                if filters.get(key):
                    domain.append(("indent_date", operator, fields.Date.to_date(filters[key])))
            if filters.get("date_from") and filters.get("date_to") and filters["date_from"] > filters["date_to"]:
                raise ValueError("Dates out of order")
        except (TypeError, ValueError) as exc:
            raise ValidationError(_("Select a valid department and reporting period.")) from exc
        return domain

    def _queue_domain(self):
        return expression.OR([[("procurement_state", "=", key), (f"{key}_user_id", "=", self.env.uid)]
                              for key in ROLES] + [
                                  [("procurement_state", "=", "raise_indent"), ("hod_user_id", "=", self.env.uid)],
                                  [("procurement_state", "in", ["vendor_review", "indent_approved"]),
                                   ("management_user_id", "=", self.env.uid)],
                              ])

    def _row(self, row):
        stage = row.procurement_state
        key = "management" if stage in {"vendor_review", "indent_approved"} else stage
        authority = row[f"{key}_user_id"] if key in ROLES else False
        next_owner = row.hod_user_id if stage == "raise_indent" else (
            row.assigned_user_id if stage == "collecting" else authority)
        return {"id": row.id, "reference": row.reference, "indent_number": row.indent_number,
                "next_owner": next_owner.name if next_owner else "",
                "name": row.name, "department": row.department_id.name,
                "event_name": row.event_name if row.purchase_purpose == "event" else False,
                "laboratory": row.laboratory_id.display_name or "—", "requester": row.requester_id.name,
                "required_on": str(row.required_on), "date": str(row.indent_date), "priority": row.priority,
                "stage": stage, "status": dict(STAGES)[stage], "total": row.total,
                "approved_value": row.approved_value, "version": row.procurement_version,
                "quotes": len(row._current_quotes()), "assigned": row.assigned_user_id.name or "Unassigned",
                "can_review": bool(authority == self.env.user and row.requester_id != self.env.user),
                "can_raise_indent": row.can_raise_indent,
                "can_prepare_order": row.can_prepare_order,
                "can_collect": row.is_collector,
                "purchase_name": row.purchase_id.sudo().name if row.purchase_id else "",
                "purchase_id": row.purchase_id.id, "purchase_state": row.purchase_id.sudo().state if row.purchase_id else ""}

    @api.model
    def get_data(self, view="overview", filters=None):
        domain = self._domain(filters)
        tabs = self._tabs()
        faculty = self._faculty_only()
        user = self.env.user
        role = _("Faculty") if faculty else next(
            (label for group, label in [
                ("ideastone_erp.group_mvp_owner", _("Management")),
                ("ideastone_principal.group_principal", _("Principal")),
                ("ideastone_erp.group_mvp_hod", _("HOD")),
                ("ideastone_erp.group_manager", _("Manager")),
                ("ideastone_erp.group_purchasing", _("Purchasing")),
            ] if user.has_group(group)), _("Procurement"))
        workspace = {"role": role, "user": user.name, "department": user.dept_id.name or "",
                     "can_configure": user.has_group("base.group_system")}
        if view not in dict(tabs) and not (faculty and view == "overview"):
            raise AccessError(_("This procurement tab is unavailable to your account."))
        source = self.env["campus.purchase.request"]
        if faculty:
            domain += [("requester_id", "=", self.env.uid)]
            if view == "quotations":
                domain += [("procurement_state", "=", "collecting"), ("assigned_user_id", "=", self.env.uid)]
            records = source.search(domain, limit=40, order="create_date desc, id desc")
            rows = []
            for row in records:
                status, label = row._faculty_outcome()
                rows.append({"id": row.id, "reference": row.reference, "name": row.name, "event_name": row.event_name,
                             "department": row.department_id.name, "required_on": str(row.required_on),
                             "total": row.total, "stage": status, "status": label, "can_collect": row.is_collector})
            return {**workspace, "company": self.env.company.name, "currency": self.env.company.currency_id.name,
                    "is_demo": self.env.company.campus_demo, "faculty": True, "tabs": tabs,
                    "can_create": self.env.user.has_group("ideastone_procurement.group_requester"),
                    "states": [(key, label) for key, (label, _stages) in FACULTY_OUTCOMES.items()],
                    "rows": rows, "count": source.search_count(domain)}
        queue = expression.AND([domain, self._queue_domain()])
        display_domain = list(queue if view == "approvals" else domain)
        if view == "quotations":
            display_domain += [("procurement_state", "in", ["collecting", "vendor_review", "vendor_approved"])]
        if view == "comparison":
            display_domain += [("procurement_state", "in", ["vendor_review", "vendor_approved", "po_created"])]
        if view == "orders":
            display_domain += [("procurement_state", "in", ["vendor_approved", "po_created"])]
        records = source.search(display_domain, limit=40, order="create_date desc, id desc")
        by_state = source.read_group(domain, ["procurement_state"], ["procurement_state"])
        approved = source.read_group(domain + [("procurement_state", "in", ["vendor_approved", "po_created"])],
                                     ["approved_value:sum"], [])
        departments = source.read_group(domain, ["department_id", "approved_value:sum", "committed_value:sum"], ["department_id"])
        quotes = self.env["campus.procurement.quotation"].search([
            ("company_id", "=", self.env.company.id), ("superseded", "=", False),
            ("valid_until", ">=", fields.Date.context_today(self)),
            ("valid_until", "<=", fields.Date.context_today(self) + timedelta(days=7)),
            ("indent_id.procurement_state", "in", ["collecting", "vendor_review", "vendor_approved"]),
        ], limit=5, order="valid_until")
        vendors = []
        if view == "vendors":
            partners = self.env["res.partner"].search([
                ("supplier_rank", ">", 0), ("company_id", "in", [False, self.env.company.id]),
                ("commercial_partner_id.country_id", "=", self.env.ref("base.in").id),
            ], limit=40, order="name")
            vendors = [{"id": p.id, "name": p.name, "email": p.email or "—", "phone": p.phone or "—",
                        "tax_id": p.vat or "—", "location": p.city or "—"} for p in partners]
        return {
            **workspace,
            "company": self.env.company.name, "user": self.env.user.name, "today": str(fields.Date.context_today(self)),
            "is_demo": self.env.company.campus_demo, "currency": self.env.company.currency_id.name,
            "tabs": tabs, "states": STAGES, "can_create": self.env.user.has_group("ideastone_procurement.group_requester"),
            "can_configure": self.env.user.has_group("base.group_system"),
            "policy_count": self.env["campus.procurement.policy"].search_count([("company_id", "=", self.env.company.id)]),
            "stats": {"total": source.search_count(domain), "pending": source.search_count(queue),
                      "collecting": source.search_count(domain + [("procurement_state", "=", "collecting")]),
                      "approved_value": approved[0].get("approved_value", 0) if approved else 0},
            "rows": [self._row(row) for row in records], "count": source.search_count(display_domain),
            "queue": [self._row(row) for row in source.search(queue, limit=5, order="required_on,id")],
            "status_groups": [{"key": g["procurement_state"], "label": dict(STAGES)[g["procurement_state"]],
                               "count": g["procurement_state_count"]} for g in by_state],
            "departments": [{"id": g["department_id"][0], "name": g["department_id"][1],
                             "value": g.get("approved_value", 0), "committed": g.get("committed_value", 0),
                             "count": g["department_id_count"]} for g in departments],
            "expiring": [{"id": q.id, "reference": q.reference, "vendor": q.vendor_id.name,
                          "valid_until": str(q.valid_until), "indent_id": q.indent_id.id} for q in quotes],
            "vendors": vendors,
        }

    def _indent(self, indent_id):
        self._require()
        row = self.env["campus.purchase.request"].browse(int(indent_id)).exists()
        row.check_access_rights("read")
        row.check_access_rule("read")
        if not row or not row.procurement_workflow or row.company_id != self.env.company:
            raise AccessError(_("This procurement indent is unavailable."))
        return row

    @api.model
    def record_action(self, indent_id=False):
        self._require()
        if indent_id:
            self._indent(indent_id)
        elif not self.env.user.has_group("ideastone_procurement.group_requester"):
            raise AccessError(_("Procurement requester permission is required."))
        return {"id": self.env.ref("ideastone_procurement.action_indent_register").id,
                "type": "ir.actions.act_window", "res_model": "campus.purchase.request", "res_id": indent_id or False,
                "name": _("Purchase request / indent"),
                "views": [(self.env.ref("ideastone_procurement.form_indent").id, "form")],
                "context": {"default_procurement_workflow": True, "default_department_id": self.env.user.dept_id.id}}

    @api.model
    def comparison(self, indent_id):
        row = self._indent(indent_id)
        if self._faculty_only():
            raise AccessError(_("Vendor comparisons are available to the procurement review team."))
        quotes = row._current_quotes()
        eligible = quotes.filtered(lambda q: not q._ineligible_reason())
        lowest = min(eligible.mapped("total"), default=0)
        highest = max(eligible.mapped("total"), default=0)
        items = defaultdict(dict)
        for quote in quotes:
            for item in quote.line_ids:
                items[item.indent_line_id.id][quote.id] = {"total": item.total, "unit_price": item.unit_price,
                                                          "brand": item.brand, "product": item.offered_product}
        return {"indent": self._row(row), "lowest": lowest, "highest": highest,
                "savings": highest - lowest, "against_estimate": row.total - lowest if eligible else None,
                "quotes": [{**q._snapshot(), "eligible": not q._ineligible_reason(), "reason": q._ineligible_reason(),
                            "lowest": not q._ineligible_reason() and row.currency_id.is_zero(q.total - lowest),
                            "selected": q == row.selected_quotation_id} for q in quotes.sorted("total")],
                "items": [{"id": line.id, "name": line.product_id.display_name, "specification": line.specification,
                           "quantity": line.quantity, "uom": line.uom_id.name, "offers": items[line.id]} for line in row.line_ids]}

    @api.model
    def export_csv(self, filters=None):
        domain = self._domain(filters)
        if "reports" not in dict(self._tabs()):
            raise AccessError(_("Procurement reporting permission is required."))
        source = self.env["campus.purchase.request"]
        if source.search_count(domain) > 10000:
            raise ValidationError(_("Narrow the reporting period to export at most 10,000 indents."))
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(["Request", "Indent", "Title", "Date", "Department", "Laboratory", "Stage", "Estimate",
                         "Approved value", "Confirmed PO commitment", "Currency", "Version"])
        for row in source.search(domain, order="indent_date,id"):
            cells = [row.reference, row.indent_number or "", row.name, str(row.indent_date), row.department_id.name,
                     row.laboratory_id.display_name or "", dict(STAGES)[row.procurement_state], row.total,
                     row.approved_value, row.committed_value, row.currency_id.name, row.procurement_version]
            writer.writerow(["'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v for v in cells])
        export = self.env["campus.procurement.export"].create({"document": base64.b64encode(stream.getvalue().encode("utf-8-sig"))})
        return {"type": "ir.actions.act_url", "url": f"/web/content/campus.procurement.export/{export.id}/document/procurement.csv?download=true",
                "target": "download"}


class ProcurementExport(models.TransientModel):
    _name = "campus.procurement.export"
    _description = "Private procurement CSV export"

    document = fields.Binary(readonly=True)
