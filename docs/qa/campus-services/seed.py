"""Synthetic records for a disposable database; run using Odoo shell."""
import base64
import io
import json
import os
import uuid
from datetime import datetime, time, timedelta

from odoo.tests import new_test_user
from PyPDF2 import PdfFileWriter

from odoo import fields

assert env.cr.dbname in {"ci", "campus_services_qa", "campus_services_browser_qa"}, "Disposable QA database required"  # noqa: F821
env = env(context=dict(env.context, no_reset_password=True, mail_create_nosubscribe=True, mail_notrack=True))  # noqa: F821
password = os.environ["SERVICES_QA_PASSWORD"]
owner = new_test_user(env, login="services.owner.qa", name="Campus Services Coordinator", password=password, groups="ideastone_erp.group_mvp_owner", tz="Asia/Kolkata")
teacher = new_test_user(env, login="services.faculty.qa", name="Services Faculty", password=password, groups="openeducat_core.group_op_faculty,openeducat_attendance.group_op_attendance_user", tz="Asia/Kolkata")
today = fields.Date.context_today(owner)
year = env["op.academic.year"].create({"name": "Services QA academic year", "code": "SRVQA", "start_date": today - timedelta(days=60), "end_date": today + timedelta(days=180)})
department = env["op.department"].create({"name": "Services QA Engineering", "code": "SRVQA"})
course = env["op.course"].create({"name": "B.E. Services QA", "code": "SRVQA", "department_id": department.id})
term = env["op.academic.term"].create({"name": "Services QA semester", "academic_year_id": year.id, "campus_course_id": course.id, "term_start_date": year.start_date, "term_end_date": year.end_date})
batch = env["op.batch"].create({"name": "Services QA Section A", "code": "SRVQA", "course_id": course.id, "campus_year_id": year.id, "campus_term_id": term.id, "start_date": year.start_date, "end_date": year.end_date})
subject = env["op.subject"].create({"name": "Engineering fundamentals", "code": "SRVQA", "department_id": department.id})
course.subject_ids = subject
faculty = env["op.faculty"].create({"first_name": "Services", "last_name": "Faculty", "birth_date": "1990-01-01", "gender": "female", "main_department_id": department.id,
    "partner_id": env["res.partner"].create({"name": "Services Faculty", "company_id": env.company.id, "user_id": teacher.id}).id})
students = env["op.student"]
for index, last in enumerate(["Asha", "Arun"], 1):
    partner = env["res.partner"].create({"name": "QA " + last, "company_id": env.company.id})
    student = env["op.student"].create({"first_name": "QA", "last_name": last, "gender": "o", "gr_no": f"SRVQA{index}", "register_no": f"SERVICES-QA-{index}", "partner_id": partner.id})
    env["op.student.course"].create({"student_id": student.id, "course_id": course.id, "batch_id": batch.id, "academic_years_id": year.id,
        "academic_term_id": term.id, "state": "running", "campus_date_from": today - timedelta(days=2)})
    students |= student
student_user = new_test_user(env, login="services.student.qa", name="QA Asha", password=password, partner_id=students[0].partner_id.id, groups="base.group_portal")
students[0].user_id = student_user
peer_user = new_test_user(env, login="services.peer.qa", name="QA Arun", password=password, partner_id=students[1].partner_id.id, groups="base.group_portal")
students[1].user_id = peer_user
income = env["account.account"].create({"name": "Services QA tuition", "code": "SRV9701", "account_type": "income", "company_id": env.company.id})
receivable = env["account.account"].create({"name": "Services QA receivable", "code": "SRV9702", "account_type": "asset_receivable", "reconcile": True, "company_id": env.company.id})
bank_account = env["account.account"].create({"name": "Services QA bank", "code": "SRV9703", "account_type": "asset_cash", "company_id": env.company.id})
env["account.journal"].create({"name": "Services QA invoices", "code": "SRVS", "type": "sale", "default_account_id": income.id})
bank = env["account.journal"].create({"name": "Services QA bank", "code": "SRVB", "type": "bank", "default_account_id": bank_account.id})
bank.inbound_payment_method_line_ids.payment_account_id = bank_account
product = env["product.product"].create({"name": "Services QA tuition", "type": "service", "campus_fee_head": True, "property_account_income_id": income.id, "taxes_id": [(5, 0, 0)]})
students.partner_id.property_account_receivable_id = receivable
fee = env["op.student.fees.details"].with_user(owner).create({"student_id": students[0].id, "amount": 5000, "product_id": product.id,
    "course_id": course.id, "batch_id": batch.id, "campus_year_id": year.id, "date": today, "campus_managed": True})
fee.action_campus_post()
scheme = env["campus.scholarship.scheme"].with_user(owner).create({"name": "College Education Support — QA", "kind": "grant", "deadline": today + timedelta(days=20),
    "eligibility": "Current enrolled students may apply. College staff review the student's purpose and supporting documents.", "evidence_required": False})
buffer = io.BytesIO()
writer = PdfFileWriter()
writer.addBlankPage(width=595, height=842)
writer.write(buffer)
evidence = env["campus.accreditation.evidence"].with_user(teacher).create({"name": "Engineering enrolment evidence", "department_id": department.id, "year_id": year.id,
    "framework": "aishe", "template_version": "College reporting 2026 v1", "metric_code": "ENROLMENT", "deadline": today + timedelta(days=7),
    "description": "Verified enrolment records for the reporting period.", "source": "students", "file": base64.b64encode(buffer.getvalue()), "filename": "enrolment-evidence.pdf"})
evidence.action_submit()
entry = env["campus.bank.entry"].with_user(owner).create({"name": "Bank statement credit for review", "reference": "SERVICES-QA-UPI-001", "amount": 1000,
    "date": today, "journal_id": bank.id, "method": "upi", "register_number": students[0].register_no, "invoice_id": fee.invoice_id.id})
register = env["op.attendance.register"].create({"name": "Services QA attendance", "code": "SRVQA", "course_id": course.id, "batch_id": batch.id})
sheets = env["op.attendance.sheet"]
for hour in [1, 3]:
    session = env["op.session"].create({"course_id": course.id, "batch_id": batch.id, "subject_id": subject.id, "faculty_id": faculty.id,
        "start_datetime": datetime.combine(today, time(hour)), "end_datetime": datetime.combine(today, time(hour + 1)), "state": "confirm"})
    sheets |= env["op.attendance.sheet"].with_user(teacher).create({"register_id": register.id, "session_id": session.id,
        "faculty_id": faculty.id, "attendance_date": today, "campus_managed": True})
response = env["campus.student.portal"].with_user(student_user).act("request", {"type_id": env.ref("ideastone_erp.student_request_bonafide").id,
    "key": uuid.uuid4().hex, "title": "Bonafide for scholarship", "description": "For the college scholarship application."})
request = env["campus.service.request"].search([("portal_reference", "=", response["reference"])]).with_user(owner)
request.action_approve()
context = request.action_prepare_verified_document()["context"]
document = env["campus.document.issue"].with_user(owner).create({key[8:]: value for key, value in context.items() if key.startswith("default_")})
document.body = "This is to certify that QA Asha is enrolled in B.E. Services QA at this institution. This certificate is issued for a scholarship application."
document.name = "Bonafide certificate for QA Asha"  # Public verification must not disclose this private title.
ids = {"evidence": evidence.id, "bank": entry.id, "scheme": scheme.id, "fee": fee.id, "invoice": fee.invoice_id.id,
       "document": document.id, "sheets": sheets.ids, "student": students[0].id, "company": env.company.id}
env["ir.config_parameter"].sudo().set_param("campus_services.qa.ids", json.dumps(ids))
env["ir.config_parameter"].sudo().set_param("web.base.url", os.environ.get("SERVICES_QA_URL", "http://127.0.0.1:18075"))
env["ir.config_parameter"].sudo().set_param("report.url", os.environ.get("SERVICES_REPORT_URL", os.environ.get("SERVICES_QA_URL", "http://127.0.0.1:8069")))
env.cr.commit()
print("Campus services synthetic records seeded.")
