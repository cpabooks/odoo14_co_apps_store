from odoo import models


class IrModelFieldsSelection(models.Model):
    _inherit = 'ir.model.fields.selection'

    def _process_ondelete(self):
        valid = self.browse()
        for selection in self:
            model_name = selection.field_id.model
            if model_name not in self.env:
                continue
            model = self.env[model_name]
            field = model._fields.get(selection.field_id.name)
            # Skip stale selection rows pointing to fields that are no longer Selection fields.
            if not field or not hasattr(field, 'ondelete'):
                continue
            valid |= selection
        return super(IrModelFieldsSelection, valid)._process_ondelete()
