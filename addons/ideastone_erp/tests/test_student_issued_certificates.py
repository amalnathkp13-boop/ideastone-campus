import base64
from io import BytesIO

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from PyPDF2 import PdfFileWriter

from .test_owner_mvp import OwnerMVPFixture


@tagged("post_install", "-at_install")
class TestStudentIssuedCertificates(OwnerMVPFixture, TransactionCase):
    def test_release_is_private_and_does_not_require_a_request(self):
        student = self.enrolled().student_id
        student.user_id = new_test_user(self.env, login="certificate_student", groups="base.group_portal",
                                        partner_id=student.partner_id.id)
        portal = self.env["campus.student.portal"].with_user(student.user_id)
        other = self.enrolled().student_id
        pdf = BytesIO()
        writer = PdfFileWriter()
        writer.addBlankPage(200, 80)
        writer.write(pdf)
        model = self.env["campus.student.issued.certificate"].with_user(self.owner)
        vals = {"name": "Annual science symposium", "student_id": student.id,
                "kind": "event", "document": base64.b64encode(pdf.getvalue())}
        with self.assertRaises(AccessError):
            model.with_user(student.user_id).create(vals)
        with self.assertRaises(ValidationError):
            model.create(dict(vals, document=base64.b64encode(b"Not a PDF")))
        issued = model.create(vals)
        self.assertEqual(portal._issued_certificates(), [])
        with self.assertRaises(AccessError):
            portal._download("certificate", issued.id)
        issued.action_release()
        another = model.create(dict(vals, student_id=other.id, kind="exam"))
        another.action_release()
        self.assertEqual([row["id"] for row in portal._issued_certificates("event")], [issued.id])
        self.assertEqual(portal._issued_certificates("exam"), [])
        self.assertEqual(portal._download("certificate", issued.id)[0], pdf.getvalue())
        with self.assertRaises(AccessError):
            portal._download("certificate", another.id)
        issued.action_withdraw()
        self.assertEqual(portal._issued_certificates(), [])
        with self.assertRaises(AccessError):
            portal._download("certificate", issued.id)
