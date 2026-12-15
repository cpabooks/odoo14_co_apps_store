import base64
import io
import zipfile

from odoo import fields, models
from odoo.exceptions import UserError

from ..model_mis_budget.mis_budget import MONTH_KEYS


class MisBudgetImportWizard(models.TransientModel):
    _name = 'mis.budget.import.wizard'
    _description = 'MIS Budget Import Wizard'

    SHEET_CHOICES = [
        ('all', 'All Forecast Sheets'),
        ('forecast_income', 'Forecast Income'),
        ('forecast_expense', 'Forecast Expense'),
    ]

    mis_id = fields.Many2one('mis.budget', string='MIS', required=True)
    sheet_name = fields.Selection(SHEET_CHOICES, string='Import Target', default='all', required=True)
    import_file = fields.Binary('Excel File', required=True)
    file_name = fields.Char('File Name', readonly=True)

    def _load_workbook(self):
        self.ensure_one()
        if not self.import_file:
            raise UserError('Please choose an .xlsx file first.')
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise UserError('openpyxl is required to import Excel files.') from exc

        try:
            return load_workbook(io.BytesIO(base64.b64decode(self.import_file)), data_only=True)
        except zipfile.BadZipFile as exc:
            raise UserError('Please upload a real .xlsx file exported from this screen.') from exc

    def _normalize_header(self, value):
        return (str(value or '').strip().lower().replace('\n', ' ').replace('_', ' '))

    def _to_float(self, value):
        if value in (None, ''):
            return None
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip().replace(',', '')
        if not text:
            return None
        try:
            return float(text)
        except Exception:
            return None

    def action_import_file(self):
        self.ensure_one()
        workbook = self._load_workbook()
        imported_income = 0
        imported_expense = 0
        if self.sheet_name in ('all', 'forecast_income'):
            imported_income = self._import_forecast_sheet(
                workbook,
                ['Forecast Income', 'Income Forecast', 'Income'],
                self.mis_id.forecast_line,
                'income',
            )
        if self.sheet_name in ('all', 'forecast_expense'):
            imported_expense = self._import_forecast_sheet(
                workbook,
                ['Forecast Expense', 'Expense Forecast', 'Expense'],
                self.mis_id.forecast_line_expense,
                'expense',
            )
        total_imported = imported_income + imported_expense
        if not total_imported:
            raise UserError('No rows were imported. Use the exported Forecast Income / Forecast Expense file, or a simple sheet with Sr., Name, Ledger, CM, NM.')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'Import completed',
                'message': 'Imported %s rows. Income: %s, Expense: %s.' % (total_imported, imported_income, imported_expense),
                'type': 'success',
                'sticky': False,
            },
        }

    def _match_line(self, lines, sequence, ledger_code, ledger_name):
        line = lines.filtered(lambda rec: rec.sequence == sequence and (rec.ledger_code or '') == (ledger_code or ''))[:1]
        if line:
            return line
        for candidate in lines:
            account = getattr(candidate, 'actual_cy_account', False) or getattr(candidate, 'income_account_id', False) or getattr(candidate, 'expense_account_id', False)
            if account and account.display_name == (ledger_name or ''):
                return candidate
        return lines.browse()

    def _import_budget_sheet(self, workbook, sheet_name, lines, prefix):
        if sheet_name not in workbook.sheetnames:
            return
        sheet = workbook[sheet_name]
        for row in sheet.iter_rows(min_row=4, values_only=True):
            if not row or row[0] in (None, ''):
                continue
            line = self._match_line(lines, int(row[0]), row[2] or '', row[3] or '')
            if not line:
                continue
            values = {
                'section_name': row[1] or line.section_name,
                'line_name': row[4] or line.line_name,
            }
            for index, month in enumerate(MONTH_KEYS, start=6):
                values['%s_%s' % (prefix, month)] = float(row[index] or 0.0)
            line.write(values)

    def _sheet_looks_like_target(self, sheet, candidate_names):
        normalized_title = self._normalize_header(sheet.title)
        if any(self._normalize_header(name) in normalized_title for name in candidate_names):
            return True
        candidate_rows = list(sheet.iter_rows(min_row=1, max_row=5, values_only=True))
        normalized_headers = ' '.join(
            self._normalize_header(value)
            for row in candidate_rows
            for value in (row or [])
            if value not in (None, '')
        )
        if 'cm' not in normalized_headers or 'nm' not in normalized_headers:
            return False
        target_tokens = {'income'} if 'income' in ' '.join(self._normalize_header(name) for name in candidate_names) else {'expense'}
        return any(token in normalized_title or token in normalized_headers for token in target_tokens)

    def _sheet_target_hint(self, sheet):
        normalized_title = self._normalize_header(sheet.title)
        candidate_rows = list(sheet.iter_rows(min_row=1, max_row=5, values_only=True))
        normalized_headers = ' '.join(
            self._normalize_header(value)
            for row in candidate_rows
            for value in (row or [])
            if value not in (None, '')
        )
        combined = '%s %s' % (normalized_title, normalized_headers)
        if 'expense' in combined:
            return 'expense'
        if 'income' in combined:
            return 'income'
        return False

    def _find_budget_line(self, prefix, ledger_value, name_value, sequence_value):
        budget_lines = self.mis_id.income_budget_line_ids if prefix == 'income' else self.mis_id.expense_budget_line_ids
        budget_lines = budget_lines.filtered(lambda rec: not rec.display_type)
        budget_line = budget_lines.browse()
        if sequence_value not in (None, ''):
            try:
                budget_line = budget_lines.filtered(lambda rec: rec.sequence == int(sequence_value))[:1]
            except Exception:
                budget_line = budget_lines.browse()
        if not budget_line and ledger_value not in (None, ''):
            ledger_text = str(ledger_value).strip()
            budget_line = budget_lines.filtered(lambda rec: (
                (rec.ledger_code or '').strip() == ledger_text or
                (rec.actual_cy_account and rec.actual_cy_account.display_name == ledger_text)
            ))[:1]
        if not budget_line and name_value not in (None, ''):
            name_text = str(name_value).strip()
            budget_line = budget_lines.filtered(lambda rec: ((rec.line_name or rec.name or '').strip() == name_text))[:1]
        return budget_line

    def _find_account(self, prefix, ledger_value):
        if ledger_value in (None, ''):
            return self.env['account.account']
        ledger_text = str(ledger_value).strip()
        account_model = self.env['account.account']
        account = account_model.search([('code', '=', ledger_text)], limit=1)
        if account:
            return account
        return account_model.search([('display_name', '=', ledger_text)], limit=1)

    def _create_or_match_forecast_line(self, lines, prefix, sequence_value, ledger_value, name_value):
        line = lines.browse()
        if sequence_value not in (None, ''):
            try:
                line = lines.filtered(lambda rec: not rec.display_type and rec.sequence == int(sequence_value))[:1]
            except Exception:
                line = lines.browse()
        if not line and ledger_value not in (None, ''):
            ledger_text = str(ledger_value).strip()
            line = lines.filtered(lambda rec: not rec.display_type and (
                (rec.ledger_code or '').strip() == ledger_text or
                ((rec.income_account_id.display_name if hasattr(rec, 'income_account_id') and rec.income_account_id else rec.expense_account_id.display_name if hasattr(rec, 'expense_account_id') and rec.expense_account_id else '') == ledger_text)
            ))[:1]
        if not line and name_value not in (None, ''):
            line_name_text = str(name_value).strip()
            line = lines.filtered(lambda rec: not rec.display_type and ((rec.line_name or rec.name or '').strip() == line_name_text))[:1]
        if line:
            return line

        budget_line = self._find_budget_line(prefix, ledger_value, name_value, sequence_value)
        if budget_line:
            create_vals = {
                'mis_id': self.mis_id.id,
                'sequence': budget_line.sequence,
                'name': budget_line.name or budget_line.line_name,
                'line_name': budget_line.line_name,
                'partner_id': budget_line.partner_id.id or False,
            }
            if prefix == 'income':
                create_vals['income_account_id'] = budget_line.actual_cy_account.id or False
                return self.env['forecast.line.income'].create(create_vals)
            create_vals['expense_account_id'] = budget_line.actual_cy_account.id or False
            return self.env['forecast.line.expense'].create(create_vals)

        account = self._find_account(prefix, ledger_value)
        next_sequence = max(lines.mapped('sequence') or [0]) + 10
        create_vals = {
            'mis_id': self.mis_id.id,
            'sequence': int(sequence_value) if sequence_value not in (None, '') else next_sequence,
            'name': str(name_value or ledger_value or 'New Line').strip(),
            'line_name': str(name_value or ledger_value or 'New Line').strip(),
        }
        if prefix == 'income':
            create_vals['income_account_id'] = account.id or False
            return self.env['forecast.line.income'].create(create_vals)
        create_vals['expense_account_id'] = account.id or False
        return self.env['forecast.line.expense'].create(create_vals)

    def _import_forecast_sheet(self, workbook, candidate_names, lines, prefix):
        exact_titles = [name for name in candidate_names if name in workbook.sheetnames]
        if exact_titles:
            candidate_sheets = [workbook[name] for name in exact_titles]
        else:
            candidate_sheets = [sheet for sheet in workbook.worksheets if self._sheet_looks_like_target(sheet, candidate_names)]
        imported = 0
        for sheet in candidate_sheets:
            sheet_hint = self._sheet_target_hint(sheet)
            if sheet_hint and sheet_hint != prefix:
                continue
            imported += self._import_forecast_rows(sheet, lines, prefix)
        return imported

    def _import_forecast_rows(self, sheet, lines, prefix):
        rows = list(sheet.iter_rows(values_only=True))
        if len(rows) < 2:
            return 0

        header_row_index = 0
        header_map = {}
        for idx, row in enumerate(rows[:5]):
            normalized = {self._normalize_header(value): pos for pos, value in enumerate(row or []) if self._normalize_header(value)}
            if any(key in normalized for key in ('ledger', 'ledger name', 'name', 'description', 'cm', 'nm', 'net due', 'pending')):
                header_row_index = idx
                header_map = normalized
                break
        if not header_map:
            raise UserError('Headers were not recognized. Use the exported Forecast sheet, or columns like Sr., Name, Ledger, CM, NM.')

        imported = 0
        fallback_lines = lines.filtered(lambda rec: not rec.display_type).sorted('sequence')
        fallback_index = 0
        for row in rows[header_row_index + 1:]:
            if not row:
                continue
            sequence_value = row[header_map['sr.']] if 'sr.' in header_map else row[header_map['sr']] if 'sr' in header_map else row[header_map['serial number']] if 'serial number' in header_map else None
            ledger_value = row[header_map['ledger']] if 'ledger' in header_map else row[header_map['ledger name']] if 'ledger name' in header_map else None
            name_value = row[header_map['name']] if 'name' in header_map else row[header_map['description']] if 'description' in header_map else None
            cm_value = self._to_float(row[header_map['cm']]) if 'cm' in header_map else None
            nm_value = self._to_float(row[header_map['nm']]) if 'nm' in header_map else None
            pm_value = self._to_float(row[header_map['pm']]) if 'pm' in header_map else self._to_float(row[header_map['cyp']]) if 'cyp' in header_map else None

            if all(value in (None, '') for value in (sequence_value, ledger_value, name_value, cm_value, nm_value, pm_value)):
                continue
            if str(name_value or '').strip().upper().startswith('SECT') or str(name_value or '').strip().upper() == 'GRAND TOTAL':
                continue

            line = self._create_or_match_forecast_line(lines, prefix, sequence_value, ledger_value, name_value)
            if not line and fallback_index < len(fallback_lines):
                line = fallback_lines[fallback_index]
            fallback_index += 1
            if not line or getattr(line, 'display_type', False):
                continue

            values = {}
            if name_value not in (None, ''):
                values['line_name'] = str(name_value).strip()
            if cm_value is not None:
                values['%s_cy' % prefix] = cm_value
            if nm_value is not None:
                values['%s_nm' % prefix] = nm_value
            if pm_value is not None:
                values['%s_cyp' % prefix] = pm_value
            if any(key in values for key in ('%s_cy' % prefix, '%s_nm' % prefix, '%s_cyp' % prefix)):
                line.write(values)
                imported += 1
        return imported

