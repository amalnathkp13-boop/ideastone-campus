"""Odoo shell fixture for a disposable procurement_preview database, never production."""
import base64
import io
import json
import os
from datetime import timedelta

from reportlab.pdfgen import canvas

from odoo import fields

env = globals()["env"]  # Supplied by `odoo shell`, never connect to a database implicitly.
if env.cr.dbname != "procurement_preview" or os.environ.get("PROCUREMENT_QA_ALLOW_SEED") != "1":
    raise RuntimeError("This fixture is restricted to the disposable procurement_preview database.")
passwords = json.loads(os.environ.get("PROCUREMENT_QA_PASSWORDS", "{}"))
if env["res.users"].search_count([("login", "=", "procurement.faculty.lab@example.invalid")]):
    raise RuntimeError("The disposable procurement fixture already exists; do not duplicate it.")
env = env(context=dict(env.context, no_reset_password=True, mail_create_nosubscribe=True, mail_notrack=True))
company = env.company
company.write({"campus_demo": True, "currency_id": env.ref("base.INR").id})
env["ir.config_parameter"].set_param("report.url", "http://127.0.0.1:8069")
departments = env["op.department"]
for department in [
    {"name": "Electronics Engineering · Demo", "code": "PROC-ECE"},
    {"name": "Computer Science · Demo", "code": "PROC-CSE"},
]:
    departments |= env["op.department"].create(department)
users = {}
groups = {
    "requester": ["ideastone_procurement.group_requester", "openeducat_core.group_op_faculty"],
    "event_faculty": ["ideastone_procurement.group_requester", "openeducat_core.group_op_faculty"],
    "hod": ["ideastone_erp.group_od_hod_approver"],
    "principal": ["ideastone_principal.group_principal"],
    "management": ["ideastone_erp.group_mvp_owner", "purchase.group_purchase_user"],
}
for role, ids in groups.items():
    label = {"requester": "Faculty · Electronics Lab", "event_faculty": "Faculty · Campus Events", "hod": "HOD"}.get(role, role.title())
    alias = {"requester": "faculty.lab", "event_faculty": "faculty.events"}.get(role, role)
    login = f"procurement.{alias}@example.invalid"
    user = env["res.users"].create({
        "name": f"Demo {label}", "login": login, "password": passwords.get(role) or os.environ["PROCUREMENT_QA_PASSWORD"],
        "email": login, "notification_type": "inbox",
        "company_id": company.id, "company_ids": [(6, 0, company.ids)], "dept_id": departments[0].id,
        "groups_id": [(6, 0, [env.ref(group).id for group in ["base.group_user", *ids]])],
    })
    employee = env["hr.employee"].create({"name": user.name, "user_id": user.id, "company_id": company.id})
    if user.has_group("openeducat_core.group_op_faculty"):
        user.partner_id.user_id = user
        env["op.faculty"].create({"first_name": "Demo", "last_name": label, "gender": "male",
                                  "birth_date": "1990-01-01", "partner_id": user.partner_id.id,
                                  "emp_id": employee.id, "main_department_id": departments[0].id})
    users[role] = user
policy = env["campus.procurement.policy"].create({
    "name": "Demo electronics procurement", "department_id": departments[0].id,
    "allow_nonlowest": True,
    **{f"{role}_user_id": users[role].id for role in ("hod", "principal", "management")},
})
tax = env["account.tax"].create({"name": "Procurement demo GST 18%", "amount": 18, "type_tax_use": "purchase"})
immediate = env["account.payment.term"].create({"name": "Demo · Immediate", "line_ids": [(0, 0, {
    "value": "percent", "value_amount": 100, "nb_days": 0})]})
split = env["account.payment.term"].create({"name": "Demo · 50% now, 50% in 30 days", "line_ids": [
    (0, 0, {"value": "percent", "value_amount": 50, "nb_days": days}) for days in (0, 30)
]})
vendors = env["res.partner"].create([{"name": name, "supplier_rank": 1, "is_company": True,
    "country_id": env.ref("base.in").id,
    "email": f"demo-vendor-{i}@example.invalid", "city": "Erode"} for i, name in enumerate([
        "Demo Precision Instruments", "Demo Academic Technologies", "Demo Campus Supplies"])])
room = env["op.classroom"].create({"name": "Demo Electronics", "code": "PROC-LAB", "capacity": 40})
product = env["product.product"].create({"name": "Demo digital laboratory instrument", "purchase_ok": True,
    "standard_price": 15000, "supplier_taxes_id": [(6, 0, tax.ids)]})
event_product = env["product.product"].create({"name": "Demo event audio and lighting kit", "purchase_ok": True,
    "standard_price": 8000, "supplier_taxes_id": [(6, 0, tax.ids)]})
today = fields.Date.today()
rows = []
names = ["Precision measurement kits", "Stage microphones and stands", "Workshop safety equipment", "Soldering stations",
         "Network testing instruments", "Lighting and power equipment", "Electronics laboratory oscilloscopes",
         "Smart classroom presentation kit", "Project fabrication accessories"]
targets = ["hod", "hod", "principal", "raise_indent", "management", "collecting", "vendor_review", "po_created", "rejected"]
for index, (name, target) in enumerate(zip(names, targets, strict=True)):
    is_event = index in (1, 5)
    requester = users["event_faculty" if is_event else "requester"]
    item = event_product if is_event else product
    indent = env["campus.purchase.request"].with_user(requester).create({
        "procurement_workflow": True, "name": name, "department_id": departments[0].id,
        "laboratory_id": False if is_event else room.id, "required_on": today + timedelta(days=14 + index),
        "priority": "normal", "purchase_purpose": "event" if is_event else "department",
        "event_name": "Campus cultural festival" if is_event else False,
        "justification": "Equipment for the college cultural programme." if is_event else "Equipment for teaching and lab sessions.",
        "line_ids": [(0, 0, {"product_id": item.id, "specification": name + " with approved accessories",
            "quantity": 4, "uom_id": item.uom_po_id.id, "unit_price": item.standard_price, "tax_ids": [(6, 0, tax.ids)]})],
    })
    indent.action_submit()
    for stage in ("hod", "principal", "management", "raise_indent"):
        if target == stage or target == "rejected":
            break
        if stage == "raise_indent":
            indent.with_user(users["hod"]).action_raise_indent()
        else:
            indent.with_user(users[stage]).action_sign("Demo requirements reviewed and approved")
    if target == "rejected":
        indent.with_user(users["hod"]).action_decide("rejected", "Demo: clarify the requirement before reapplying")
    if target in {"vendor_review", "po_created"}:
        quotes = env["campus.procurement.quotation"]
        for i, (vendor, unit_price) in enumerate(zip(vendors, [14250, 15750, 16500], strict=True)):
            delivery = ["Immediate delivery to campus", "Delivery within three days", "Delivery within seven days"][i]
            payment = ["Payment due on delivery", "Immediate payment", "50% advance, balance in 30 days"][i]
            stream = io.BytesIO()
            pdf = canvas.Canvas(stream)
            pdf.drawString(48, 800, vendor.name + " - DEMO QUOTATION")
            pdf.drawString(48, 770, indent.reference + " / " + indent.name)
            pdf.drawString(48, 740, f"4 units at INR {unit_price:,.2f} plus GST 18%")
            pdf.drawString(48, 710, "This document is synthetic preview data.")
            pdf.drawString(48, 680, delivery + " / " + payment)
            pdf.save()
            quotes |= env["campus.procurement.quotation"].with_user(requester).create({
                "indent_id": indent.id, "vendor_id": vendor.id, "reference": f"DEMO-Q-{indent.id}-{vendor.id}",
                "valid_until": today + timedelta(days=5), "document": base64.b64encode(stream.getvalue()),
                "document_filename": "demo-quotation.pdf", "delivery_terms": delivery,
                "delivery_days": [0, 3, 7][i], "warranty": "12 months", "payment_instructions": payment,
                "payment_term_id": (split if i == 2 else immediate).id,
                "line_ids": [(0, 0, {"indent_line_id": indent.line_ids.id, "unit_price": unit_price,
                    "brand": ["Demo Precision", "Demo Academic", "Demo Campus"][i], "offered_product": f"Lab Series {i + 1}",
                    "tax_ids": [(6, 0, tax.ids)]})],
            })
        indent.action_submit_quotations()
        if target == "po_created":
            indent.with_user(users["management"]).action_select_vendor(quotes.sorted("total")[0].id)
            indent.with_user(users["management"]).action_purchase()
            indent.purchase_id.with_user(users["management"]).button_confirm()
    rows.append({"id": indent.id, "reference": indent.reference, "title": name, "stage": indent.procurement_state})
env.cr.commit()
print(json.dumps({"url": f"http://127.0.0.1:{os.getenv('PROCUREMENT_QA_PORT', '18091')}/web/login?db=procurement_preview", "users": {
    role: user.login for role, user in users.items()}, "indents": rows,
    "actions": {tab: env.ref(f"ideastone_procurement.action_{tab}").id for tab in [
        "overview", "indents", "approvals", "quotations", "comparison", "orders", "vendors", "reports"]}}))
