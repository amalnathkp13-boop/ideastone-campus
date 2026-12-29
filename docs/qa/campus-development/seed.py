"""Disposable QA database only. Run after campus-services/seed.py."""
import base64
import io
import json
import os
from datetime import datetime, time, timedelta

from odoo import fields
from odoo.tests import new_test_user
from reportlab.pdfgen import canvas

assert env.cr.dbname == "ci" or "advanced_qa" in env.cr.dbname, "Disposable QA database required"  # noqa: F821
env = env(context=dict(env.context, no_reset_password=True, mail_create_nosubscribe=True, mail_notrack=True))  # noqa: F821
password = os.environ["ADVANCED_QA_PASSWORD"]
base = json.loads(env["ir.config_parameter"].sudo().get_param("campus_services.qa.ids"))
assert not env["res.users"].search_count([("login", "=", "advanced.owner.qa")]), "Use a fresh QA snapshot."
owner = new_test_user(env, login="advanced.owner.qa", name="Development Coordinator", password=password, tz="Asia/Kolkata",
    groups="ideastone_erp.group_mvp_owner,ideastone_campus_advanced.group_security,ideastone_campus_advanced.group_recovery,ideastone_campus_advanced.group_research")
valuer = new_test_user(env, login="advanced.valuer.qa", name="Anonymous Script Evaluator", password=password, groups="ideastone_campus_advanced.group_valuer")
coe = new_test_user(env, login="advanced.coe.qa", name="QA Examination Controller", password=password, groups="ideastone_erp.group_coe_admin")
mentor = new_test_user(env, login="advanced.mentor.qa", name="QA Alumni Mentor", password=password, groups="base.group_portal", tz="Asia/Kolkata")
for login in ("services.student.qa", "services.peer.qa", "services.faculty.qa"):
    env["res.users"].search([("login", "=", login)]).password = password
student = env["op.student"].browse(base["student"])
peer = env["op.student"].search([("user_id.login", "=", "services.peer.qa")], limit=1)
enrolment = student.course_detail_ids.filtered(lambda line: line.state == "running")[:1]
faculty = env["op.faculty"].search([("user_id.login", "=", "services.faculty.qa")], limit=1)
today = fields.Date.context_today(owner)
subject = enrolment.course_id.subject_ids[:1]
def pdf(text):
    stream = io.BytesIO()
    page = canvas.Canvas(stream)
    page.drawString(72, 750, text)
    page.save()
    return base64.b64encode(stream.getvalue())
evidence = pdf("Synthetic QA evidence - not an official academic record")
room = env["op.classroom"].create({"name": "Development teaching room", "code": "ADVQA", "capacity": 60})
schedule = env["campus.schedule.plan"].with_user(owner).create({"name": "Engineering teaching proposal", "batch_id": enrolment.batch_id.id,
    "start_date": today + timedelta(days=1), "timezone": "Asia/Kolkata", "days": 3, "room_ids": [(6, 0, room.ids)],
    "request_ids": [(0, 0, {"subject_id": subject.id, "faculty_id": faculty.id, "periods": 3})]})
schedule.action_generate()
elective = env["op.subject"].create({"name": "Applied project elective", "code": "ADVQA", "department_id": faculty.main_department_id.id})
policy = env["campus.graduation.plan"].with_user(owner).create({"name": "Engineering degree — 2026 curriculum", "course_id": enrolment.course_id.id,
    "version": "College policy v1", "minimum_credits": 6, "elective_credits": 3, "line_ids": [
        (0, 0, {"subject_id": subject.id, "kind": "core", "credits": 3}), (0, 0, {"subject_id": elective.id, "kind": "elective", "credits": 3})]})
policy.action_activate()
credit = env["campus.credit.award"].with_user(owner).create({"name": "Verified core credit", "plan_id": policy.id, "student_id": student.id,
    "subject_id": subject.id, "evidence": evidence, "review_note": "Official transfer transcript checked against the approved curriculum."})
credit.action_verify()
check = env["campus.graduation.check"].with_user(owner).create({"name": "Explained graduation review", "plan_id": policy.id, "student_id": student.id})
check.action_check()
exam_type = env["op.exam.type"].create({"name": "Development final examination", "code": "ADVQA"})
exam_session = env["op.exam.session"].create({"name": "Engineering final examination", "exam_code": "ADVQA", "course_id": enrolment.course_id.id,
    "batch_id": enrolment.batch_id.id, "campus_year_id": enrolment.academic_years_id.id, "exam_type": exam_type.id, "start_date": today, "end_date": today})
grades = env["op.grade.configuration"].create([{"min_per": 0, "max_per": 39, "result": "F"}, {"min_per": 40, "max_per": 100, "result": "P"}])
exam = env["op.exam"].with_user(owner).create({"name": "Engineering fundamentals — final", "exam_code": "ADVQA", "session_id": exam_session.id,
    "subject_id": subject.id, "campus_exam_kind": "university", "total_marks": 100, "min_marks": 40,
    "start_time": datetime.combine(today, time(14)), "end_time": datetime.combine(today, time(15)), "responsible_id": [(6, 0, faculty.ids)], "campus_grade_ids": [(6, 0, grades.ids)]})
exam.action_campus_roster()
exam.campus_result_ids.write({"marks": 60})
exam.action_campus_submit()
exam.action_campus_lock()
exam.action_campus_publish()
outcome = env["campus.course.outcome"].with_user(owner).create({"name": "Apply engineering principles", "subject_id": subject.id, "code": "ADV-CO1", "description": "Apply engineering concepts to a practical problem."})
attainment = env["campus.outcome.assessment"].with_user(owner).create({"name": "Final examination attainment", "exam_id": exam.id,
    "question_ids": [(0, 0, {"name": "Complete paper", "outcome_id": outcome.id, "maximum": 100})]})
env["campus.outcome.score"].with_user(owner).create([{"assessment_id": attainment.id, "question_id": attainment.question_ids.id, "student_id": line.student_id.id, "marks": 60} for line in exam.campus_result_ids])
attainment.action_compute()
script = env["campus.script.evaluation"].with_user(owner).create({"exam_id": exam.id, "student_id": student.id, "original_pdf": pdf("Original identity: QA Asha / SERVICES-QA-1"),
    "redacted_pdf": pdf("Anonymous answer script. Question 1: Apply the given engineering method."), "identity_checked": True, "evaluator_id": valuer.id})
script.action_assign()
internship = env["campus.internship"].with_user(owner).create({"name": "Engineering practice placement", "student_id": student.id,
    "employer": "Synthetic Engineering Labs", "supervisor": "QA Employer Supervisor", "supervisor_email": "supervisor@example.test", "mentor_id": faculty.id,
    "date_from": today - timedelta(days=7), "date_to": today - timedelta(days=1), "required_hours": 40})
internship.action_approve()
monday = internship.date_from - timedelta(days=internship.date_from.weekday())
week = env["campus.internship.week"].with_user(owner).create({"internship_id": internship.id, "week_start": monday, "hours": 40, "work": "Developed, tested and documented a practical engineering project."})
week.action_submit()
alumni = env["campus.alumni"].create({"name": "QA Alumni Mentor", "student_id": peer.id, "graduation_year": today.year - 1, "family_information": "PRIVATE QA FAMILY INFORMATION"})
profile = env["campus.mentor.profile"].with_user(owner).create({"name": "Ananya — engineering mentor", "alumni_id": alumni.id, "user_id": mentor.id,
    "industry": "Engineering & technology", "skills": "Interview preparation, project planning", "bio": "College-verified alumni mentor supporting the transition from campus to work.", "consent": True})
profile.action_activate()
slot = env["campus.mentoring.slot"].with_user(owner).create({"mentor_id": profile.id, "date_from": datetime.combine(today + timedelta(days=2), time(9)), "date_to": datetime.combine(today + timedelta(days=2), time(10))})
sponsor = env["res.partner"].create({"name": "Synthetic Campus Research Foundation"})
grant = env["campus.research.grant"].with_user(owner).create({"name": "Sustainable campus research", "sponsor_id": sponsor.id, "principal_id": owner.id,
    "award_reference": "QA-GRANT-2026", "award_pdf": evidence, "date_from": today, "date_to": today + timedelta(days=180), "proposed_budget": 150000})
grant.action_approve()
review = env["campus.access.review"].with_user(owner).create({"name": "Quarterly access review", "user_id": valuer.id, "reviewer_id": owner.id,
    "due_date": today + timedelta(days=7), "reason": "Confirm the examiner's college role and continuing assignment."})
notice = env["campus.mobile.notice"].with_user(owner).create({"name": "Your development workspace is ready", "user_id": student.user_id.id,
    "body": "Review your verified credits, submit internship evidence and meet a college-approved alumni mentor."})
notice.action_send()
backup = env["campus.backup.policy"].create({"name": "Campus encrypted recovery", "enabled": False})
ids = {"owner": owner.id, "valuer": valuer.id, "mentor": mentor.id, "student": student.id, "peer": peer.id, "schedule": schedule.id, "policy": policy.id,
    "check": check.id, "outcome": attainment.id, "script": script.id, "exam": exam.id, "internship": internship.id, "week": week.id, "slot": slot.id,
    "grant": grant.id, "review": review.id, "notice": notice.id, "backup": backup.id}
env["ir.config_parameter"].set_param("campus_development.qa.ids", json.dumps(ids))
env.cr.commit()
print("Campus development QA seeded", json.dumps(ids))
