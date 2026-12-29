from odoo import api, models

ENTRIES = [
    ("Evidence centre", "action_evidence", "campus.accreditation.evidence"),
    ("Scholarships & concessions", "action_scholarships", "campus.scholarship.application"),
    ("Scholarship schemes", "action_schemes", "campus.scholarship.scheme"),
    ("Bank / UPI reconciliation", "action_bank", "campus.bank.entry"),
    ("Import bank CSV", "action_bank_import", "campus.bank.import"),
    ("Verified student documents", "action_documents", "campus.document.issue"),
    ("Student document requests", "ideastone_erp.mvp_student_requests", "campus.service.request"),
    ("Offline attendance", "action_offline_attendance", "op.attendance.sheet"),
]


class CampusServicesNavigation(models.AbstractModel):
    _inherit = "campus.dashboard"

    @api.model
    def get_overview(self):
        result = super().get_overview()
        if not self.env.user.has_group("base.group_user"):
            return result
        items = []
        for title, xmlid, model in ENTRIES:
            if xmlid == "action_offline_attendance" and not self.env.user.has_group("openeducat_attendance.group_op_attendance_user"):
                continue
            if xmlid == "ideastone_erp.mvp_student_requests" and not self.env.user.has_group("ideastone_erp.group_mvp_registrar"):
                continue
            if not self.env[model].check_access_rights("read", raise_exception=False):
                continue
            action = self.env.ref(xmlid if "." in xmlid else "ideastone_campus_services." + xmlid).sudo()
            items.append({"label": title, "action": action.get_external_id()[action.id], "action_id": action.id, "model": model, "group": "Campus services", "allowed": True})
        if items:
            collections = next((module for module in result.get("faculty_modules", []) if module["key"] == "collections"), None)
            if result.get("is_accountant_workspace") and collections:
                for item in items:
                    item["group"] = collections["label"]
                export_index = next((index for index, item in enumerate(collections["items"]) if item.get("page") == "accountant-collections-exports"), len(collections["items"]))
                collections["items"][export_index:export_index] = items
            else:
                result.setdefault("faculty_modules", []).append({"key": "campus_services", "label": "Campus services", "icon": "building-o", "items": items})
            result.setdefault("navigation", []).extend(items)
        return result
