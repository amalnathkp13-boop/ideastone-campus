from odoo.exceptions import AccessError, ValidationError

from odoo import _, api, models


class ReviewedChild(models.AbstractModel):
    _name = "campus.advanced.child"
    _description = "Editable lines of a reviewed campus workflow"
    _parent_field = "plan_id"
    _editable_states = {"draft"}
    _server_fields = set()

    def _guard(self):
        parents = self.mapped(self._parent_field)
        parents._lock()
        if any(parent.state not in self._editable_states for parent in parents):
            raise ValidationError(_("The reviewed record must be reopened before changing its details."))

    @api.model_create_multi
    def create(self, vals_list):
        if any(set(vals) & self._server_fields for vals in vals_list) or any("default_" + key in self.env.context for key in self._server_fields):
            raise AccessError(_("Workflow references are assigned by the server."))
        records = super().create(vals_list)
        records._guard()
        return records

    def write(self, vals):
        if set(vals) & (self._server_fields | {self._parent_field}):
            raise AccessError(_("Keep the original parent and workflow references."))
        self._guard()
        return super().write(vals)

    def unlink(self):
        self._guard()
        return super().unlink()

    def _system_write(self, vals):
        return super().write(vals)
