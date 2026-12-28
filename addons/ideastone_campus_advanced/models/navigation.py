from odoo import api, models

ENTRIES = [
    ("Automatic timetable", "schedule_plan", "campus.schedule.plan"),
    ("Faculty availability", "faculty_unavailable", "campus.faculty.unavailable"),
    ("Graduation policies", "graduation_plan", "campus.graduation.plan"),
    ("Verified credits", "credit_award", "campus.credit.award"),
    ("Graduation checks", "graduation_check", "campus.graduation.check"),
    ("Course outcomes", "course_outcome", "campus.course.outcome"),
    ("Outcome attainment", "outcome_assessment", "campus.outcome.assessment"),
    ("Script evaluation", "script_evaluation", "campus.script.evaluation"),
    ("Revaluation requests", "script_recheck", "campus.script.recheck"),
    ("Internships", "internship", "campus.internship"),
    ("Weekly internship logs", "internship_week", "campus.internship.week"),
    ("Alumni mentors", "mentor_profile", "campus.mentor.profile"),
    ("Mentoring bookings", "mentoring_booking", "campus.mentoring.booking"),
    ("Research grants", "research_grant", "campus.research.grant"),
    ("Account access reviews", "access_review", "campus.access.review"),
    ("Trusted devices", "trusted_device", "campus.trusted.device"),
    ("Campus notifications", "mobile_notice", "campus.mobile.notice"),
    ("Backup & recovery", "backup_policy", "campus.backup.policy"),
]


class CampusDevelopmentNavigation(models.AbstractModel):
    _inherit = "campus.dashboard"

    @api.model
    def get_overview(self):
        result = super().get_overview()
        if not self.env.user.has_group("base.group_user"):
            return result
        items = []
        for title, key, model in ENTRIES:
            if not self.env[model].check_access_rights("read", raise_exception=False):
                continue
            action = self.env.ref("ideastone_campus_advanced.action_" + key).sudo()
            items.append({"label": title, "action": action.get_external_id()[action.id], "action_id": action.id, "model": model, "group": "Campus development", "allowed": True})
        if items:
            if result.get("is_coe_workspace"):
                results = next(module for module in result["faculty_modules"] if module["key"] == "coe-results")
                for item in items:
                    item["group"] = results["label"]
                results["items"].extend(items)
            elif result.get("is_accountant_workspace"):
                collection = next(module for module in result["faculty_modules"] if module["key"] == "collections")
                index = next((i for i, item in enumerate(collection["items"]) if item.get("page") == "accountant-collections-exports"), len(collection["items"]))
                for item in items:
                    item["group"] = collection["label"]
                collection["items"][index:index] = items
            else:
                result.setdefault("faculty_modules", []).append({"key": "campus_development", "label": "Campus development", "icon": "graduation-cap", "items": items})
            result.setdefault("navigation", []).extend(items)
        return result
