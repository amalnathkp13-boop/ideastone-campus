from odoo.addons.ideastone_campus.branding import apply_branding
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestLegacyBranding(TransactionCase):
    def test_real_college_keeps_its_name(self):
        real = self.env["res.company"].create({"name": "Velalar College of Engineering and Technology"})
        preview = self.env["res.company"].create({"name": "VCET Workspace Preview"})
        demo = self.env["res.company"].create({"name": "VCET Sample College"})
        demo.campus_demo = True
        apply_branding(self.env)
        self.assertEqual(real.name, "Velalar College of Engineering and Technology")
        self.assertEqual(preview.name, "Ideastone Workspace Preview")
        self.assertEqual(demo.name, "Ideastone Sample College")

    def test_window_title_kept_for_real_legacy_college(self):
        self.env["res.company"].create({"name": "VCET"})
        self.env["ir.config_parameter"].sudo().set_param("web.window_title", "VCET Campus")
        apply_branding(self.env)
        self.assertEqual(self.env["ir.config_parameter"].sudo().get_param("web.window_title"), "VCET Campus")
