from odoo import api, fields, models

STUDENT_MANUAL = {
    "dashboard": "Start here to see your next class and recent updates.",
    "profile": "Check your personal details and enrolment. Use Requests & Certificates for an official record correction.",
    "academics": "Select your enrolment to check your subjects and the staff assigned to teach them.",
    "lms": "Open a course to see its learning materials and activities.",
    "timetable": "Choose a week to find your scheduled classes and rooms.",
    "attendance": "Check attendance by subject and review individual sessions.",
    "exams": "Open the exam timetable for released dates and Results for published marks.",
    "fees": "Open Fee details for charges and Payment history for receipts.",
    "notices": "Read circulars, check campus events and open Holidays to see dates for your academic year.",
    "on-duty": "Review your on-duty requests and track approval progress.",
    "requests": "Choose New request, select the certificate or service you need and track it under My requests.",
    "complaints": "File a concern and follow the updates on your case.",
    "library": "Search the catalogue and check your loans and due dates.",
    "placements": "Check placement drives and follow the status of your applications.",
    "help": "Open My feedback to complete an assigned questionnaire or review your submitted answers.",
    "account": "Review the account preferences available to you.",
}


class StudentFeedbackCategory(models.Model):
    _inherit = "campus.feedback"

    student_category = fields.Selection([
        ("teaching", "Teaching & academics"), ("facilities", "Campus facilities"),
        ("services", "Student services"), ("technical", "ERP / technical issue"),
        ("events", "Events & activities"), ("other", "Other"),
    ], default="other", required=True, string="Student feedback category")


class StudentHelpUI(models.AbstractModel):
    _inherit = "campus.student.portal"

    def _student_questionnaires(self):
        student = self._identity()
        invitations = self._records("survey.user_input", [
            ("partner_id", "=", self.env.user.partner_id.id), ("test_entry", "=", False),
            ("is_session_answer", "=", False), ("survey_id.user_id.company_id", "=", student.company_id.id),
            ("survey_id.access_mode", "=", "token"), ("survey_id.survey_type", "in", ["survey", "custom"]),
            ("survey_id.scoring_type", "=", "no_scoring"),
        ], order="create_date desc, id desc")
        now = fields.Datetime.now()
        rows = []
        for invitation in invitations:
            survey = invitation.survey_id
            done = invitation.state == "done"
            closed = not survey.active or bool(invitation.deadline and invitation.deadline < now)
            answers = []
            if done:
                lines = invitation.user_input_line_ids.filtered(lambda line: not line.skipped)
                for question, responses in lines.grouped("question_id").items():
                    answers.append((question.title, ", ".join(str(line.value_text_box or line.display_name) for line in responses)))
            rows.append({
                "title": survey.title, "kind": "Survey" if survey.survey_type == "survey" else "Questionnaire",
                "assigned": self._dates(invitation.create_date), "deadline": self._dates(invitation.deadline),
                "submitted": self._dates(invitation.end_datetime), "questions": len(invitation.predefined_question_ids),
                "status": "Submitted" if done else "Closed" if closed else "In progress" if invitation.state == "in_progress" else "Open",
                "url": invitation.get_start_url() if not (done or closed) else False, "answers": answers,
            })
        return rows

    @api.model
    def snapshot(self, enrolment=None, date_from=None, date_to=None):
        data = super().snapshot(enrolment, date_from, date_to)
        student = self._identity()
        period = data["placement"]["year"]
        if period == "Not assigned":
            period = str(fields.Date.context_today(self).year)
        categories = dict(self.env["campus.feedback"]._fields["student_category"].selection)
        feedback = self.with_context(active_test=False)._records("campus.feedback", [("company_id", "=", student.company_id.id),
            ("student_id", "=", student.id), ("respondent_id", "=", self.env.uid), ("kind", "=", "student"),
            ("period", "=", period), ("faculty_id", "=", False)], limit=10, order="id desc")[:1]
        data["help_ui"] = {"period": period, "categories": list(categories.items()), "manual": STUDENT_MANUAL,
            "questionnaires": [],
            "feedback": {"category": categories.get(feedback.student_category, "Other"), "score": feedback.score,
                         "comments": feedback.comments or "", "date": self._dates(feedback.create_date)} if feedback else None}
        return data
