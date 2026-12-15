from odoo import api, models, fields, _
from odoo.tools.sql import column_exists, create_column


class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    document_number = fields.Char('Document Number', compute='_get_document_number')
    plan_time = fields.Float(string='Est Time', default=1.0)

    def _auto_init(self):
        """Ensure stored columns exist so invoice post (analytic lines) does not SQL-fail."""
        cr = self.env.cr
        specs = (
            ('plan_time', 'double precision'),
            ('name_tree', 'text'),
        )
        for col, col_type in specs:
            if not column_exists(cr, 'account_analytic_line', col):
                create_column(cr, 'account_analytic_line', col, col_type)
        return super()._auto_init()

    def _get_document_number(self):
        for rec in self:
            if rec.move_id and rec.move_id.move_id:
                print(rec.move_id.move_id.name)
                rec.document_number = rec.move_id.move_id.name
            else:
                rec.document_number = False