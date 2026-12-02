from odoo.addons.ideastone_campus.branding import apply_branding

from odoo import SUPERUSER_ID, api


def migrate(cr, _version):
    apply_branding(api.Environment(cr, SUPERUSER_ID, {}))
