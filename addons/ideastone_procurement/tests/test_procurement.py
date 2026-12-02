import base64
from datetime import timedelta

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo import fields

from ..models.indent import ProcurementIndent


@tagged("post_install", "-at_install")
class TestProcurement(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, no_reset_password=True, mail_create_nosubscribe=True))
        cls.department = cls.env["op.department"].create({"name": "Procurement QA", "code": "PQA"})
        cls.other_department = cls.env["op.department"].create({"name": "Other procurement QA", "code": "PQA2"})
        roles = {
            "requester": "ideastone_procurement.group_requester",
            "hod": "ideastone_erp.group_mvp_hod",
            "manager": "ideastone_erp.group_manager",
            "principal": "ideastone_principal.group_principal",
            "management": "ideastone_erp.group_mvp_owner,purchase.group_purchase_user",
            "other_faculty": "ideastone_procurement.group_requester,openeducat_core.group_op_faculty",
            "purchase": "ideastone_erp.group_purchasing",
            "outsider": "openeducat_core.group_op_faculty",
        }
        for key, group in roles.items():
            user = new_test_user(cls.env, login="procurement_qa_" + key, groups=group)
            user.dept_id = cls.other_department if key == "outsider" else cls.department
            setattr(cls, key, user)
        cls.policy = cls.env["campus.procurement.policy"].create({
            "name": "QA authority policy", "department_id": cls.department.id,
            **{f"{key}_user_id": getattr(cls, key).id for key in ("hod", "manager", "principal", "management")},
        })
        cls.product = cls.env["product.product"].create({"name": "Procurement QA instrument", "purchase_ok": True})
        cls.tax = cls.env["account.tax"].create({"name": "Procurement QA GST", "type_tax_use": "purchase", "amount": 18})
        cls.terms = cls.env["account.payment.term"].create({"name": "QA immediate", "line_ids": [(0, 0, {
            "value": "percent", "value_amount": 100, "nb_days": 0})]})
        cls.vendors = cls.env["res.partner"].create([
            {"name": f"QA vendor {i}", "supplier_rank": 1, "country_id": cls.env.ref("base.in").id} for i in range(4)
        ])
        cls.document = base64.b64encode(b"%PDF-1.4\n% Quotation test fixture\n%%EOF")

    def _indent(self):
        return self.env["campus.purchase.request"].with_user(self.requester).create({
            "procurement_workflow": True, "name": "QA department equipment", "department_id": self.department.id,
            "required_on": fields.Date.today() + timedelta(days=30), "justification": "Teaching laboratory requirement",
            "line_ids": [(0, 0, {"product_id": self.product.id, "specification": "Instrument with approved accessories",
                                 "quantity": 2, "uom_id": self.product.uom_po_id.id, "unit_price": 1000,
                                 "tax_ids": [(6, 0, self.tax.ids)]})],
        })

    def _approved(self):
        row = self._indent()
        row.action_submit()
        for user in (self.hod, self.principal, self.management):
            row.with_user(user).action_sign("QA checked and approved")
        row.with_user(self.hod).action_raise_indent()
        return row

    def _quotes(self, row):
        return self.env["campus.procurement.quotation"].with_user(self.requester).create([{
            "indent_id": row.id, "vendor_id": vendor.id, "reference": f"QA-Q-{i}",
            "valid_until": fields.Date.today() + timedelta(days=14), "document": self.document,
            "document_filename": "quote.pdf", "delivery_terms": "Delivery to campus included",
            "delivery_days": 7, "warranty": "12 months", "payment_term_id": self.terms.id,
            "payment_instructions": "Payment due on delivery",
            "line_ids": [(0, 0, {"indent_line_id": row.line_ids.id, "unit_price": price,
                                 "brand": "QA Instruments", "offered_product": "Model 420",
                                 "tax_ids": [(6, 0, self.tax.ids)]})],
        } for i, (vendor, price) in enumerate(zip(self.vendors, [1000, 1100, 1200, 1300], strict=True))])

    def test_complete_workflow_financials_and_idempotent_po(self):
        row = self._approved()
        self.assertEqual(row.total, 2360)
        faculty_workspace = self.env["campus.procurement.workspace"].with_user(self.requester)
        faculty_row = faculty_workspace.get_data("indents", {"status": "approved"})["rows"][0]
        self.assertEqual(faculty_row["status"], "Approved")
        self.assertTrue(faculty_row["can_collect"])
        self.assertNotIn("purchase_id", faculty_row)
        for view in ["approvals", "comparison", "orders"]:
            with self.assertRaises(AccessError), self.cr.savepoint():
                faculty_workspace.get_data(view)
        self.assertFalse(row.activity_ids.filtered(lambda a: a.user_id == self.requester))
        signatures = row.audit_ids.filtered(lambda a: a.decision == "approved" and a.stage in {"hod", "principal", "management"})
        self.assertEqual(len(signatures), 3)
        quotes = self._quotes(row)
        row.with_user(self.requester).action_submit_quotations()
        self.assertTrue(all(quotes.mapped("locked")))
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.action_revise("Already transferred to Management")
        row.with_user(self.management).action_select_vendor(quotes[0].id)
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.purchase).action_purchase()
        action = row.with_user(self.management).action_purchase()
        second = row.with_user(self.management).action_purchase()
        self.assertEqual(action["res_id"], second["res_id"])
        order = row.purchase_id.with_user(self.management)
        self.assertEqual(order.amount_total, quotes[0].total)
        self.assertEqual(order.payment_term_id, self.terms)
        self.assertEqual(order.origin, row.indent_number)
        self.assertIn("Payment due on delivery", order.notes)
        self.assertIn("QA Instruments · Model 420", order.order_line.name)
        self.assertEqual(order.procurement_selection_snapshot["revision"], 1)
        self.assertEqual(row.procurement_state, "po_created")
        self.assertEqual(order.state, "draft")
        self.assertFalse(row.activity_ids.filtered(lambda a: a.user_id == self.requester))
        with self.assertRaises(AccessError), self.cr.savepoint():
            order.order_line.write({"price_unit": 1})
        with self.assertRaises(AccessError), self.cr.savepoint():
            order.with_user(self.purchase).button_approve()
        order.button_confirm()
        order.button_approve()
        notifications = row.activity_ids.filtered(lambda a: a.user_id == self.requester)
        self.assertEqual(len(notifications), 1)
        self.assertIn(order.name, notifications.summary)
        self.assertEqual(len(row.audit_ids.filtered(lambda a: a.decision == "purchase_order_released")), 1)

    def test_signatures_cannot_be_skipped_or_repeated(self):
        row = self._indent()
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.write({"procurement_state": "vendor_approved"})
        row.action_submit()
        for user in [self.requester, self.manager, self.principal, self.management, self.outsider]:
            with self.assertRaises(AccessError), self.cr.savepoint():
                row.with_user(user).action_sign()
        row.with_user(self.hod).action_sign()
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.hod).action_sign()
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.manager).action_finance_review()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.management).action_purchase()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.hod).action_raise_indent()
        row.with_user(self.principal).action_sign()
        self.assertEqual(row.procurement_state, "management")
        row.with_user(self.management).action_sign()
        self.assertEqual(row.procurement_state, "raise_indent")
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.management).action_raise_indent()
        row.with_user(self.hod).action_raise_indent()
        self.assertTrue(row.reference.startswith("REQ/"))
        self.assertTrue(row.indent_number.startswith("IND/"))
        self.assertEqual(row.assigned_user_id, self.requester)
        self.assertEqual(row.procurement_state, "collecting")

    def test_department_scope_and_summary_do_not_leak(self):
        row = self._indent()
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.outsider).read(["name", "total"])
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.other_faculty).read(["name", "total"])
        data = self.env["campus.procurement.workspace"].with_user(self.outsider).get_data()
        self.assertEqual(data["count"], 0)
        self.assertFalse(data["rows"])
        self.assertTrue(self.env["campus.procurement.workspace"].with_user(self.hod).get_data()["rows"])
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env["campus.procurement.workspace"].with_user(self.outsider).comparison(row.id)

    def test_return_revision_invalidates_prior_signatures(self):
        row = self._indent()
        row.action_submit()
        row.with_user(self.hod).action_sign()
        row.with_user(self.principal).action_decide("returned", "Clarify accessories")
        self.assertEqual(row.procurement_version, 2)
        row.line_ids.with_user(self.requester).write({"quantity": 3})
        row.action_submit()
        self.assertEqual(row.procurement_version, 2)
        self.assertEqual(row.procurement_state, "hod")
        self.assertEqual(len(row.audit_ids.filtered(lambda a: a.decision == "approved")), 1)
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.manager).action_sign()

    def test_three_distinct_complete_vendor_quotations_required(self):
        row = self._approved()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.requester).action_submit_quotations()
        quotes = self._quotes(row)
        international = self.env["res.partner"].create({
            "name": "International vendor QA", "country_id": self.env.ref("base.us").id,
        })
        with self.assertRaises(ValidationError), self.cr.savepoint():
            quotes[2].write({"vendor_id": international.id})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            quotes[2].write({"vendor_id": quotes[0].vendor_id.id})
        quotes[1].write({"document": False})
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.requester).action_submit_quotations()
        quotes[1].write({"document": self.document})
        row.with_user(self.requester).action_submit_quotations()
        with self.assertRaises(AccessError), self.cr.savepoint():
            quotes[0].write({"freight": 10})

    def test_nonlowest_requires_policy_and_justification(self):
        self.policy.allow_nonlowest = True
        row = self._approved()
        quotes = self._quotes(row)
        row.with_user(self.requester).action_submit_quotations()
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.management).action_select_vendor(quotes[1].id)
        row.with_user(self.management).action_select_vendor(quotes[1].id, "Better documented service coverage")
        self.assertEqual(row.selected_quotation_id, quotes[1])
        self.assertTrue(row.selection_reason)

    def test_expired_quote_not_ranked_or_selected(self):
        row = self._approved()
        quotes = self._quotes(row)
        quotes[0].write({"quotation_date": fields.Date.today() - timedelta(days=10),
                         "valid_until": fields.Date.today() - timedelta(days=1)})
        comparison = self.env["campus.procurement.workspace"].with_user(self.management).comparison(row.id)
        self.assertEqual(comparison["lowest"], quotes[1].total)
        self.assertFalse(next(q for q in comparison["quotes"] if q["id"] == quotes[0].id)["eligible"])
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.requester).action_submit_quotations()

    def test_quotation_correction_preserves_original_and_requires_new_decision(self):
        row = self._approved()
        quotes = self._quotes(row)
        row.with_user(self.requester).action_submit_quotations()
        row.with_user(self.management).action_select_vendor(quotes[0].id)
        row.with_user(self.management).action_return_quotations("Update freight and validity")
        action = quotes[0].action_revise()
        revised = self.env["campus.procurement.quotation"].with_user(self.requester).browse(action["res_id"])
        revised.write({"freight": 100})
        self.assertEqual(revised.revision, 2)
        self.assertEqual(quotes[0].freight, 0)
        self.assertTrue(quotes[0].superseded)
        self.assertFalse(row.selected_quotation_id)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            row.with_user(self.management).action_purchase()

    def test_documents_and_audit_are_protected(self):
        row = self._approved()
        quotes = self._quotes(row)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            quotes[0].write({"document": base64.b64encode(b"<script>not a pdf</script>"), "document_filename": "fake.pdf"})
        row.with_user(self.requester).action_submit_quotations()
        attachment = self.env["ir.attachment"].search([("res_model", "=", quotes._name),
                                                     ("res_id", "=", quotes[0].id), ("res_field", "=", "document")])
        with self.assertRaises(AccessError), self.cr.savepoint():
            attachment.with_user(self.requester).unlink()
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.audit_ids[:1].with_user(self.management).write({"note": "Overwrite history"})
        self.assertTrue(all(row.audit_ids.mapped("digest")))

    def test_draft_defaults_cannot_inject_approval(self):
        row = self.env["campus.purchase.request"].with_user(self.requester).with_context(
            default_hod_user_id=self.requester.id, default_procurement_state="po_created").create({
                "procurement_workflow": True, "name": "Context defaults", "department_id": self.department.id,
                "required_on": fields.Date.today(), "justification": "Security fixture"})
        self.assertFalse(row.hod_user_id)
        self.assertEqual(row.procurement_state, "draft")

    def test_historical_indents_retain_workflow_without_granting_hod_access(self):
        # Simulate a pre-install row through the original model implementation.
        source = self.env["campus.purchase.request"].with_user(self.manager)
        legacy = super(ProcurementIndent, source).create({
            "name": "Historical indent", "department_id": self.department.id, "product_id": self.product.id,
            "quantity": 2, "vendor_id": self.vendors[0].id, "unit_price": 1000,
            "required_on": fields.Date.today(), "justification": "Before procurement installation",
            "comparative_quote": "Historical quotation notes",
        })
        self.assertFalse(legacy.procurement_workflow)
        legacy.action_submit()
        legacy.action_department_review()
        legacy.action_finance_review()
        legacy.action_approve()
        legacy.action_purchase()
        self.assertTrue(legacy.purchase_id)
        with self.assertRaises(AccessError), self.cr.savepoint():
            legacy.with_user(self.hod).read(["name"])
        with self.assertRaises(AccessError), self.cr.savepoint():
            source.create({"name": "Bypass", "procurement_workflow": False})
        with self.assertRaises(AccessError), self.cr.savepoint():
            self.env["campus.hostel.room"].with_user(self.hod).create({"name": "Unrelated HOD write", "capacity": 1})

    def test_report_html_and_export_use_real_scoped_records(self):
        row = self._approved()
        content, _kind = self.env["ir.actions.report"].with_user(self.management)._render_qweb_html(
            "ideastone_procurement.report_indent", row.ids)
        self.assertIn(row.reference.encode(), content)
        export = self.env["campus.procurement.workspace"].with_user(self.management).export_csv()
        self.assertIn("/web/content/campus.procurement.export/", export["url"])

    def test_native_quotation_form_prefills_frozen_requirements(self):
        row = self._approved()
        with Form(self.env["campus.procurement.quotation"].with_user(self.requester).with_context(
                default_indent_id=row.id, default_document_filename="native-quote.pdf"),
                view="ideastone_procurement.form_quotation") as form:
            form.reference = "QA native form"
            form.vendor_id = self.vendors[0]
            form.valid_until = fields.Date.today() + timedelta(days=10)
            form.document = self.document
            self.assertEqual(len(form.line_ids), 1)
            with form.line_ids.edit(0) as item:
                self.assertEqual(item.quantity, 2)
                self.assertEqual(item.specification, row.line_ids.specification)
                item.unit_price = 900
        quote = form.record
        self.assertEqual(quote.line_ids.quantity, 2)
        self.assertEqual(quote.line_ids.unit_price, 900)

    def test_native_indent_form_submits_products_without_supporting_file(self):
        source = self.env["campus.purchase.request"].with_user(self.requester).with_context(
            default_procurement_workflow=True, default_department_id=self.department.id)
        with Form(source, view="ideastone_procurement.form_indent") as form:
            form.name = "Native form requirement"
            form.purchase_purpose = "event"
            form.event_name = "QA cultural festival"
            form.required_on = fields.Date.today() + timedelta(days=7)
            form.justification = "Native form procurement workflow verification"
            with form.line_ids.new() as item:
                item.product_id = self.product
                item.quantity = 2
                item.unit_price = 1000
        row = form.record
        self.assertTrue(row.procurement_workflow)
        self.assertTrue(row.reference)
        self.assertEqual(row.event_name, "QA cultural festival")
        self.assertEqual(row.line_ids.product_id, self.product)
        self.assertEqual(row.line_ids.quantity, 2)
        self.assertEqual(row.line_ids.unit_price, 1000)
        self.assertFalse(row.document)
        row.action_submit()
        self.assertEqual(row.procurement_state, "hod")

    def test_workspace_identifies_role_college_and_next_authority(self):
        row = self._indent()
        row.action_submit()
        workspace = self.env["campus.procurement.workspace"]
        review = row.with_user(self.hod).action_review()
        self.assertEqual(review["views"], [(self.env.ref("ideastone_procurement.form_decision").id, "form")])
        self.assertEqual(review["target"], "new")
        self.assertEqual(review["context"]["default_decision"], "approve")
        faculty = workspace.with_user(self.requester).get_data("indents")
        action = workspace.with_user(self.requester).record_action()
        self.assertEqual(action["id"], self.env.ref("ideastone_procurement.action_indent_register").id)
        self.assertEqual(faculty["role"], "Faculty")
        self.assertEqual(faculty["company"], row.company_id.name)
        self.assertEqual(faculty["department"], self.department.name)
        self.assertNotIn("next_owner", next(item for item in faculty["rows"] if item["id"] == row.id))
        for user, label in [(self.hod, "HOD"), (self.principal, "Principal"), (self.management, "Management")]:
            data = workspace.with_user(user).get_data("indents")
            self.assertEqual(data["role"], label)
            if user in self.hod | self.principal:
                self.assertNotIn("orders", dict(data["tabs"]))
                self.assertNotIn("quotations", dict(data["tabs"]))
            request = next(item for item in data["rows"] if item["id"] == row.id)
            self.assertEqual(request["next_owner"], self.hod.name)
            self.assertEqual(request["can_review"], user == self.hod)

    def test_extra_charges_map_to_native_service_line_and_commitment(self):
        self.policy.charge_product_id = self.env["product.product"].create({
            "name": "QA procurement freight service", "detailed_type": "service", "purchase_ok": True})
        row = self._approved()
        quotes = self._quotes(row)
        quotes[0].write({"freight": 100, "charge_tax_ids": [(6, 0, self.tax.ids)]})
        row.with_user(self.requester).action_submit_quotations()
        row.with_user(self.management).action_select_vendor(quotes[0].id)
        row.with_user(self.management).action_purchase()
        order = row.purchase_id.with_user(self.management)
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(order.amount_total, 2478)
        self.assertEqual(row.committed_value, 0)
        order.button_confirm()
        self.assertEqual(row.committed_value, order.amount_total)
        self.assertTrue(row.purchase_date)

    def test_missing_sender_email_does_not_block_approval_activities(self):
        self.requester.email = False
        self.env.company.partner_id.email = False
        row = self._indent()
        row.action_submit()
        self.assertTrue(row.activity_ids.filtered(lambda activity: activity.user_id == self.hod))

    def test_transferred_hod_cannot_sign_for_previous_department(self):
        row = self._indent()
        row.action_submit()
        self.hod.dept_id = self.other_department
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.hod).action_sign()

    def test_revoked_faculty_cannot_modify_or_submit_quotes(self):
        row = self._approved()
        quotes = self._quotes(row)
        self.requester.groups_id = [(3, self.env.ref("ideastone_procurement.group_requester").id)]
        with self.assertRaises(AccessError), self.cr.savepoint():
            quotes[0].write({"freight": 1})
        with self.assertRaises(AccessError), self.cr.savepoint():
            row.with_user(self.requester).action_submit_quotations()
