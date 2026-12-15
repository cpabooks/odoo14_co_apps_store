import base64
import re
from urllib.parse import quote

from odoo import api, fields, models


SHEET_CHOICES = [
    ('all', 'All Pages'),
    ('actual_cy', 'Actual CY'),
    ('actual_ly', 'Actual LY'),
    ('payment_cyp', 'Payment CYP'),
    ('budget_cy', 'Budget CY'),
    ('budget_ly', 'Budget LY'),
    ('forecast_income', 'Forecast Income'),
    ('forecast_expense', 'Forecast Expense'),
    ('forecast_summary', 'Forecast Section Summary'),
    ('allocations', 'Allocations'),
]


class MisBudgetExportWizard(models.TransientModel):
    _name = 'mis.budget.export.wizard'
    _description = 'MIS Budget Export Wizard'

    mis_id = fields.Many2one('mis.budget', string='MIS')
    sheet_name = fields.Selection(SHEET_CHOICES, string='Sheet Name', default='all', required=True)
    file_name = fields.Char('File Name', readonly=True)
    file_data = fields.Binary('Excel File', readonly=True)

    @api.onchange('sheet_name')
    def _onchange_sheet_name(self):
        for rec in self:
            rec.file_name = rec._build_file_name()

    def _build_file_name(self):
        self.ensure_one()
        safe_name = re.sub(r'[^A-Za-z0-9._-]+', '_', (self.mis_id.name or 'forecast')).strip('._') or 'forecast'
        label = dict(SHEET_CHOICES).get(self.sheet_name, 'Workbook').replace(' ', '_').lower()
        return '%s_%s.xlsx' % (safe_name, label)

    def action_download_file(self):
        self.ensure_one()
        workbook = self.mis_id._build_export_workbook(sheet_mode=self.sheet_name)
        self.write({
            'file_name': self._build_file_name(),
            'file_data': base64.b64encode(workbook),
        })
        file_name = quote(self.file_name or 'mis_budget.xlsx')
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/?model=mis.budget.export.wizard&id=%s&field=file_data&filename_field=file_name&filename=%s&download=true' % (self.id, file_name),
            'target': 'self',
        }

