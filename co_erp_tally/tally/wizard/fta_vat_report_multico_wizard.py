import base64
import io
from datetime import date
from urllib.parse import quote

from markupsafe import escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .fta_vat_report_wizard import FTA_REPORT_ROWS, QUARTER_SELECTION


class FtaVatReportMulticoWizard(models.TransientModel):
    _name = 'fta.vat.report.multico.wizard'
    _description = 'Run FTA VAT Report (Multico)'
    _inherit = 'vat.report.period.mixin'

    company_ids = fields.Many2many(
        'res.company',
        'fta_vat_report_multico_company_rel',
        'wizard_id',
        'company_id',
        string='Companies',
        required=True,
        default=lambda self: self.env.user.company_ids.ids or [self.env.company.id],
    )
    cycle_year = fields.Date(string='Year', required=True, default=fields.Date.context_today)
    quarter = fields.Selection(QUARTER_SELECTION, string='Quarter', required=True, default='1')
    date_start = fields.Date(string='Start Date', required=True)
    date_end = fields.Date(string='End Date', required=True)
    period_label = fields.Char(string='Period', compute='_compute_period_meta', store=False)
    report_title = fields.Char(string='Report Title', compute='_compute_period_meta', store=False)
    preview_html = fields.Html(string='Preview', sanitize=False, readonly=True)
    line_ids = fields.One2many('fta.vat.report.multico.wizard.line', 'wizard_id', string='Summary Lines', readonly=True)
    company_line_ids = fields.One2many('fta.vat.report.multico.wizard.company.line', 'wizard_id', string='Company Lines', readonly=True)
    detail_ids = fields.One2many('fta.vat.report.multico.wizard.detail', 'wizard_id', string='Detail Lines', readonly=True)
    file_name = fields.Char(string='File Name', readonly=True)
    file_data = fields.Binary(string='File', readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        company_ids = self._extract_company_ids(vals.get('company_ids'))
        if not company_ids:
            company_ids = self.env.user.company_ids.ids or [self.env.company.id]
        companies = self.env['res.company'].browse(company_ids)
        defaults = self._get_default_period_values(companies[:1] or self.env.company)
        vals.update(defaults)
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._reload_report_data()
        return records

    @api.model
    def action_open_wizard(self):
        wizard = self.create({})
        return wizard._open_form_action()

    @api.depends('company_ids', 'cycle_year', 'quarter', 'date_start', 'date_end')
    def _compute_period_meta(self):
        for rec in self:
            quarter = int(rec.quarter or '1')
            company = rec.company_ids[:1] or self.env.company
            date_start = rec.date_start
            date_end = rec.date_end
            if not date_start or not date_end:
                date_start, date_end = rec._get_selected_period_dates(company=company)
            rec.period_label = rec._build_period_label(quarter, date_start, date_end, company=company)
            rec.report_title = 'VAT Return (Multico) - %s' % (rec.period_label or '')

    @api.onchange('company_ids')
    def _onchange_company_ids(self):
        if self.company_ids:
            defaults = self._get_default_period_values(self.company_ids[:1])
            self.cycle_year = defaults['cycle_year']
            self.quarter = defaults['quarter']
            self._apply_selected_period_dates()

    @api.onchange('cycle_year', 'quarter')
    def _onchange_period_selector(self):
        if self.cycle_year and self.quarter:
            self._apply_selected_period_dates()

    def _get_company_stagger_type(self, company):
        self.env['vat.report.setting'].sudo().ensure_default_settings()
        company = company or self.env.company
        setting = self.env['vat.report.setting'].sudo().search([
            ('company_id', '=', company.id),
            ('active', '=', True),
        ], limit=1)
        if not setting:
            setting = self.env['vat.report.setting'].sudo().search([('active', '=', True)], limit=1)
        return setting.stagger_type if setting else 'stagger_1'

    def _extract_company_ids(self, company_value):
        if not company_value:
            return []
        if isinstance(company_value, models.BaseModel):
            return company_value.ids
        if isinstance(company_value, int):
            return [company_value]
        company_ids = []
        for item in company_value:
            if isinstance(item, int):
                company_ids.append(item)
                continue
            if not isinstance(item, (list, tuple)) or not item:
                continue
            command = item[0]
            if command == 6 and len(item) > 2:
                company_ids.extend(item[2] or [])
            elif command == 4 and len(item) > 1:
                company_ids.append(item[1])
        return company_ids

    def _get_today_date(self):
        today = fields.Date.context_today(self)
        if isinstance(today, str):
            return fields.Date.from_string(today)
        return today

    def _get_cycle_year_value(self):
        self.ensure_one()
        cycle_year = self.cycle_year or self._get_today_date()
        if isinstance(cycle_year, str):
            cycle_year = fields.Date.from_string(cycle_year)
        return cycle_year.year

    def _get_selected_period_dates(self, company=False):
        self.ensure_one()
        company = company or self.company_ids[:1] or self.env.company
        stagger_type = self._get_company_stagger_type(company)
        quarter = int(self.quarter or '1')
        year = self._get_cycle_year_value()
        return self._get_period_dates(year, quarter, stagger_type)

    def _apply_selected_period_dates(self):
        for rec in self:
            date_start, date_end = rec._get_selected_period_dates()
            rec.date_start = date_start
            rec.date_end = date_end

    def _year_date_value(self, year):
        return date(year, 1, 1)

    def _get_default_period_values(self, company):
        today = self._get_today_date()
        stagger_type = self._get_company_stagger_type(company)
        for cycle_year in range(today.year - 1, today.year + 2):
            for quarter in range(1, 5):
                date_start, date_end = self._get_period_dates(cycle_year, quarter, stagger_type)
                if date_start <= today <= date_end:
                    return {
                        'cycle_year': self._year_date_value(cycle_year),
                        'quarter': str(quarter),
                        'date_start': date_start,
                        'date_end': date_end,
                    }
        date_start, date_end = self._get_period_dates(today.year, 1, stagger_type)
        return {
            'cycle_year': self._year_date_value(today.year),
            'quarter': '1',
            'date_start': date_start,
            'date_end': date_end,
        }

    def _build_period_label(self, quarter, date_start, date_end, company=False):
        if not date_start or not date_end:
            return False
        default_start, default_end = self._get_selected_period_dates(company=company)
        if date_start != default_start or date_end != default_end:
            return '%s to %s' % (
                fields.Date.to_string(date_start),
                fields.Date.to_string(date_end),
            )
        start_label = date_start.strftime('%b')
        end_label = date_end.strftime('%b')
        if date_start.year == date_end.year:
            return 'Q%s, %s to %s - %s' % (quarter, start_label, end_label, date_start.year)
        return 'Q%s, %s %s to %s %s' % (
            quarter,
            start_label,
            date_start.year,
            end_label,
            date_end.year,
        )

    def _get_company_wizard_values(self, company):
        self.ensure_one()
        return {
            'company_id': company.id,
            'cycle_year': self.cycle_year,
            'quarter': self.quarter,
            'date_start': self.date_start,
            'date_end': self.date_end,
        }

    def _build_preview_html(self):
        self.ensure_one()
        companies = self.company_ids.sorted(lambda company: company.display_name.lower())
        company_map = {company.id: company for company in companies}
        row_map = {}
        for company_line in self.company_line_ids:
            row_map.setdefault(company_line.line_code, {})[company_line.company_id.id] = company_line

        def render_amount_cell(company_line):
            if not company_line:
                return '<div class="cpa_fta_multico_cell"><span>Amt</span><strong>0.00</strong><span>VAT</span><strong>0.00</strong><span>Adj</span><strong>0.00</strong></div>'
            return (
                '<div class="cpa_fta_multico_cell">'
                '<span>Amt</span><strong>%s</strong>'
                '<span>VAT</span><strong>%s</strong>'
                '<span>Adj</span><strong>%s</strong>'
                '</div>'
            ) % (
                company_line._format_amount(company_line.amount),
                company_line._format_amount(company_line.vat_amount),
                company_line._format_amount(company_line.adjustment),
            )

        def render_rows(section_key):
            html_rows = []
            for line in self.line_ids.filtered(lambda row: row.section_key == section_key).sorted('sequence'):
                css_class = ''
                if line.line_style == 'total':
                    css_class = 'cpa_fta_multico_total'
                elif line.line_style == 'highlight':
                    css_class = 'cpa_fta_multico_highlight'
                company_cells = ''.join(
                    '<td>%s</td>' % render_amount_cell(row_map.get(line.line_code, {}).get(company.id))
                    for company in companies
                )
                total_cell = render_amount_cell(line)
                html_rows.append(
                    '<tr class="%s"><td class="cpa_fta_multico_code">%s</td><td>%s</td>%s<td>%s</td></tr>' % (
                        css_class,
                        escape(line.line_code or ''),
                        escape(line.description or ''),
                        company_cells,
                        total_cell,
                    )
                )
            return ''.join(html_rows)

        header_cells = ''.join('<th>%s</th>' % escape(company.display_name) for company in companies)
        company_list = ', '.join(escape(company_map[company_id].display_name) for company_id in company_map)
        return """
        <div class="cpa_fta_multico_preview">
            <style type="text/css">
                .cpa_fta_multico_preview {font-family: Arial, sans-serif; color: #243447; margin: 8px 0 20px;}
                .cpa_fta_multico_title {font-size: 22px; font-weight: 700; text-align: center; margin-bottom: 14px;}
                .cpa_fta_multico_meta {display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap;}
                .cpa_fta_multico_meta span {background: #eef4ff; border: 1px solid #cad8f4; border-radius: 10px; padding: 8px 14px; font-weight: 600;}
                .cpa_fta_multico_note {margin: 0 0 16px; color: #516178; font-size: 12px;}
                .cpa_fta_multico_block {margin-bottom: 18px; overflow-x: auto;}
                .cpa_fta_multico_block h3 {font-size: 16px; margin: 0 0 8px; color: #143b7a;}
                .cpa_fta_multico_table {width: 100%%; border-collapse: collapse; font-size: 12px; min-width: 860px;}
                .cpa_fta_multico_table th {background: #d9dde5; border: 1px solid #bcc5d2; padding: 7px 8px; text-align: left; white-space: nowrap;}
                .cpa_fta_multico_table td {border: 1px solid #d9dee8; padding: 7px 8px; vertical-align: top;}
                .cpa_fta_multico_code {width: 60px; font-weight: 700;}
                .cpa_fta_multico_total td {background: #eef2f7; font-weight: 700;}
                .cpa_fta_multico_highlight td {background: #fff45a; font-weight: 700;}
                .cpa_fta_multico_cell {display: grid; grid-template-columns: auto 1fr; gap: 2px 8px; min-width: 120px;}
                .cpa_fta_multico_cell span {color: #6c7a92; font-size: 11px;}
                .cpa_fta_multico_cell strong {text-align: right; font-variant-numeric: tabular-nums;}
            </style>
            <div class="cpa_fta_multico_title">%s</div>
            <div class="cpa_fta_multico_meta">
                <span>Companies: %s</span>
                <span>Period: %s</span>
            </div>
            <div class="cpa_fta_multico_note">Use the Summary, Company Breakdown, and Details tabs below to drill down to company totals and source documents.</div>
            <div class="cpa_fta_multico_block">
                <h3>VAT on Sales and All Other Outputs</h3>
                <table class="cpa_fta_multico_table">
                    <thead>
                        <tr>
                            <th style="width: 7%%;">Code</th>
                            <th>Description</th>
                            %s
                            <th>Grand Total</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            <div class="cpa_fta_multico_block">
                <h3>VAT on Expenses and All Other Inputs</h3>
                <table class="cpa_fta_multico_table">
                    <thead>
                        <tr>
                            <th style="width: 7%%;">Code</th>
                            <th>Description</th>
                            %s
                            <th>Grand Total</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            <div class="cpa_fta_multico_block">
                <h3>Net VAT Due</h3>
                <table class="cpa_fta_multico_table">
                    <thead>
                        <tr>
                            <th style="width: 7%%;">Code</th>
                            <th>Description</th>
                            %s
                            <th>Grand Total</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
        </div>
        """ % (
            escape(self.report_title or ''),
            company_list,
            escape(self.period_label or ''),
            header_cells,
            render_rows('sales'),
            header_cells,
            render_rows('expenses'),
            header_cells,
            render_rows('net'),
        )

    def _reload_report_data(self):
        single_wizard_model = self.env['fta.vat.report.wizard'].sudo()
        for wizard in self:
            wizard.line_ids.unlink()
            wizard.company_line_ids.unlink()
            wizard.detail_ids.unlink()

            companies = wizard.company_ids.sorted(lambda company: company.display_name.lower())
            if not companies:
                wizard.preview_html = False
                continue

            grand_totals = {}
            company_line_vals = []
            detail_vals = []
            single_wizards = single_wizard_model.browse()

            for company in companies:
                company_wizard = single_wizard_model.create(wizard._get_company_wizard_values(company))
                single_wizards |= company_wizard
                line_map = {line.line_code: line for line in company_wizard.line_ids}
                for sequence, (section_key, code, description, detail_key, line_style) in enumerate(FTA_REPORT_ROWS, start=1):
                    line = line_map.get(code)
                    amount = line.amount if line else 0.0
                    vat_amount = line.vat_amount if line else 0.0
                    adjustment = line.adjustment if line else 0.0
                    grand_totals.setdefault(code, {'amount': 0.0, 'vat_amount': 0.0, 'adjustment': 0.0})
                    grand_totals[code]['amount'] += amount
                    grand_totals[code]['vat_amount'] += vat_amount
                    grand_totals[code]['adjustment'] += adjustment
                    company_line_vals.append({
                        'wizard_id': wizard.id,
                        'sequence': sequence,
                        'section_key': section_key,
                        'line_code': code,
                        'description': description,
                        'detail_key': detail_key,
                        'line_style': line_style,
                        'company_id': company.id,
                        'amount': amount,
                        'vat_amount': vat_amount,
                        'adjustment': adjustment,
                        'has_detail': bool(line and line.has_detail),
                    })
                for detail in company_wizard.detail_ids.sorted('sequence'):
                    detail_vals.append({
                        'wizard_id': wizard.id,
                        'sequence': len(detail_vals) + 1,
                        'line_code': detail.summary_line_id.line_code,
                        'description': detail.description,
                        'source_line_id': detail.source_line_id.id,
                        'move_id': detail.move_id.id,
                        'company_id': detail.company_id.id,
                        'period_start': detail.period_start,
                        'period_end': detail.period_end,
                        'amount': detail.amount,
                        'vat_amount': detail.vat_amount,
                    })

            line_vals = []
            detail_line_codes = {vals['line_code'] for vals in detail_vals}
            for sequence, (section_key, code, description, detail_key, line_style) in enumerate(FTA_REPORT_ROWS, start=1):
                totals = grand_totals.get(code, {})
                line_vals.append({
                    'wizard_id': wizard.id,
                    'sequence': sequence,
                    'section_key': section_key,
                    'line_code': code,
                    'description': description,
                    'detail_key': detail_key,
                    'line_style': line_style,
                    'amount': totals.get('amount', 0.0),
                    'vat_amount': totals.get('vat_amount', 0.0),
                    'adjustment': totals.get('adjustment', 0.0),
                    'has_detail': code in detail_line_codes,
                })

            summary_lines = self.env['fta.vat.report.multico.wizard.line'].create(line_vals)
            line_by_code = {line.line_code: line for line in summary_lines}
            company_lines = self.env['fta.vat.report.multico.wizard.company.line'].create([
                dict(vals, summary_line_id=line_by_code[vals['line_code']].id)
                for vals in company_line_vals
            ])
            if detail_vals:
                self.env['fta.vat.report.multico.wizard.detail'].create([
                    dict(vals, summary_line_id=line_by_code[vals['line_code']].id)
                    for vals in detail_vals
                ])

            wizard.write({
                'preview_html': wizard._build_preview_html(),
            })
            if single_wizards:
                single_wizards.unlink()

    def _open_form_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Run FTA VAT Report (Multico)'),
            'res_model': 'fta.vat.report.multico.wizard',
            'view_mode': 'form',
            'view_id': self.env.ref('co_erp_tally.view_fta_vat_report_multico_wizard_form').id,
            'res_id': self.id,
            'target': 'current',
            'context': {
                'form_view_initial_mode': 'edit',
            },
        }

    def action_refresh_report(self):
        self.ensure_one()
        self._reload_report_data()
        return self._open_form_action()

    def action_open_details(self, line_code=False, company_id=False):
        self.ensure_one()
        self._reload_report_data()
        action = self.env.ref('co_erp_tally.action_fta_vat_report_multico_detail_lines').read()[0]
        action['domain'] = [('wizard_id', '=', self.id)]
        if line_code:
            action['domain'].append(('line_code', '=', line_code))
            line = self.line_ids.filtered(lambda row: row.line_code == line_code)[:1]
            if line:
                action['name'] = '%s - %s' % (self.report_title, line.description)
        if company_id:
            action['domain'].append(('company_id', '=', company_id))
            company = self.env['res.company'].browse(company_id)
            action['name'] = '%s - %s' % (action.get('name') or self.report_title, company.display_name)
        return action

    def _get_section_lines(self, section_key):
        self.ensure_one()
        return self.line_ids.filtered(lambda line: line.section_key == section_key).sorted('sequence')

    def _build_export_workbook(self):
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError('xlsxwriter is required to export Excel files.') from exc

        companies = self.company_ids.sorted(lambda company: company.display_name.lower())
        company_line_map = {}
        for company_line in self.company_line_ids:
            company_line_map.setdefault(company_line.line_code, {})[company_line.company_id.id] = company_line

        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True})
        title_fmt = workbook.add_format({'bold': True, 'font_size': 14, 'font_color': '#FFFFFF', 'bg_color': '#1F4E78'})
        meta_fmt = workbook.add_format({'bold': True, 'bg_color': '#EAF0FA', 'border': 1})
        header_fmt = workbook.add_format({'bold': True, 'bg_color': '#D9DDE5', 'border': 1, 'align': 'center'})
        text_fmt = workbook.add_format({'border': 1})
        amount_fmt = workbook.add_format({'border': 1, 'num_format': '#,##0.00'})
        total_fmt = workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#EEF2F7', 'num_format': '#,##0.00'})
        total_text_fmt = workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#EEF2F7'})
        highlight_fmt = workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#FFF45A', 'num_format': '#,##0.00'})
        highlight_text_fmt = workbook.add_format({'border': 1, 'bold': True, 'bg_color': '#FFF45A'})

        summary_sheet = workbook.add_worksheet('FTA VAT Multico')
        summary_sheet.write(0, 0, self.report_title or 'FTA VAT Report (Multico)', title_fmt)
        summary_sheet.write(2, 0, 'Period', meta_fmt)
        summary_sheet.write(2, 1, self.period_label or '', text_fmt)
        summary_sheet.write(2, 2, 'Companies', meta_fmt)
        summary_sheet.write(2, 3, ', '.join(companies.mapped('display_name')), text_fmt)

        row = 4
        for section_key, section_title in [('sales', 'VAT on Sales and All Other Outputs'), ('expenses', 'VAT on Expenses and All Other Inputs'), ('net', 'Net VAT Due')]:
            summary_sheet.write(row, 0, section_title, meta_fmt)
            row += 1
            headers = ['Code', 'Description']
            for company in companies:
                headers.extend([
                    '%s Amount' % company.display_name,
                    '%s VAT' % company.display_name,
                    '%s Adj' % company.display_name,
                ])
            headers.extend(['Grand Total Amount', 'Grand Total VAT', 'Grand Total Adj'])
            for col, header in enumerate(headers):
                summary_sheet.write(row, col, header, header_fmt)
            row += 1
            for line in self._get_section_lines(section_key):
                current_text_fmt = text_fmt
                current_amount_fmt = amount_fmt
                if line.line_style == 'total':
                    current_text_fmt = total_text_fmt
                    current_amount_fmt = total_fmt
                elif line.line_style == 'highlight':
                    current_text_fmt = highlight_text_fmt
                    current_amount_fmt = highlight_fmt
                summary_sheet.write(row, 0, line.line_code or '', current_text_fmt)
                summary_sheet.write(row, 1, line.description or '', current_text_fmt)
                col = 2
                for company in companies:
                    company_line = company_line_map.get(line.line_code, {}).get(company.id)
                    summary_sheet.write_number(row, col, company_line.amount if company_line else 0.0, current_amount_fmt)
                    summary_sheet.write_number(row, col + 1, company_line.vat_amount if company_line else 0.0, current_amount_fmt)
                    summary_sheet.write_number(row, col + 2, company_line.adjustment if company_line else 0.0, current_amount_fmt)
                    col += 3
                summary_sheet.write_number(row, col, line.amount or 0.0, current_amount_fmt)
                summary_sheet.write_number(row, col + 1, line.vat_amount or 0.0, current_amount_fmt)
                summary_sheet.write_number(row, col + 2, line.adjustment or 0.0, current_amount_fmt)
                row += 1
            row += 1

        summary_sheet.set_column(0, 1, 24)
        summary_sheet.set_column(2, 60, 16)

        detail_sheet = workbook.add_worksheet('Details')
        detail_sheet.write(0, 0, self.report_title or 'FTA VAT Multico Details', title_fmt)
        headers = ['Seq', 'Line', 'Description', 'Company', 'Period Start', 'Period End', 'Amount', 'VAT Amount']
        for col, header in enumerate(headers):
            detail_sheet.write(2, col, header, header_fmt)
        for row, detail in enumerate(self.detail_ids.sorted('sequence'), start=3):
            detail_sheet.write_number(row, 0, detail.sequence or 0, text_fmt)
            detail_sheet.write(row, 1, detail.line_code or '', text_fmt)
            detail_sheet.write(row, 2, detail.description or '', text_fmt)
            detail_sheet.write(row, 3, detail.company_id.display_name or '', text_fmt)
            detail_sheet.write(row, 4, detail.period_start.isoformat() if detail.period_start else '', text_fmt)
            detail_sheet.write(row, 5, detail.period_end.isoformat() if detail.period_end else '', text_fmt)
            detail_sheet.write_number(row, 6, detail.amount or 0.0, amount_fmt)
            detail_sheet.write_number(row, 7, detail.vat_amount or 0.0, amount_fmt)

        detail_sheet.set_column(0, 1, 10)
        detail_sheet.set_column(2, 3, 28)
        detail_sheet.set_column(4, 5, 14)
        detail_sheet.set_column(6, 7, 18)

        workbook.close()
        return output.getvalue()

    def action_export_excel(self):
        self.ensure_one()
        self._reload_report_data()
        file_name = 'fta_vat_report_multico_%s.xlsx' % self.period_label.replace(' ', '_').replace(',', '').lower()
        self.write({
            'file_name': file_name,
            'file_data': base64.b64encode(self._build_export_workbook()),
        })
        quoted = quote(file_name)
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/?model=fta.vat.report.multico.wizard&id=%s&field=file_data&filename_field=file_name&filename=%s&download=true' % (self.id, quoted),
            'target': 'self',
        }


class FtaVatReportMulticoWizardLine(models.TransientModel):
    _name = 'fta.vat.report.multico.wizard.line'
    _description = 'FTA VAT Report Multico Summary Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('fta.vat.report.multico.wizard', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    section_key = fields.Selection([
        ('sales', 'Sales'),
        ('expenses', 'Expenses'),
        ('net', 'Net VAT'),
    ], required=True)
    line_code = fields.Char(string='Code')
    description = fields.Char(required=True)
    detail_key = fields.Char(string='Detail Key')
    line_style = fields.Selection([
        ('data', 'Data'),
        ('total', 'Total'),
        ('summary', 'Summary'),
        ('highlight', 'Highlight'),
    ], default='data')
    amount = fields.Float(string='Grand Total Amount')
    vat_amount = fields.Float(string='Grand Total VAT')
    adjustment = fields.Float(string='Grand Total Adjustment')
    has_detail = fields.Boolean(string='Has Detail')
    company_line_ids = fields.One2many('fta.vat.report.multico.wizard.company.line', 'summary_line_id', string='Company Totals')

    def _format_amount(self, value):
        return '{:,.2f}'.format(value or 0.0)

    def action_open_details(self):
        self.ensure_one()
        if not self.has_detail:
            return False
        return self.wizard_id.action_open_details(line_code=self.line_code)


class FtaVatReportMulticoWizardCompanyLine(models.TransientModel):
    _name = 'fta.vat.report.multico.wizard.company.line'
    _description = 'FTA VAT Report Multico Company Line'
    _order = 'sequence, company_id, id'

    wizard_id = fields.Many2one('fta.vat.report.multico.wizard', required=True, ondelete='cascade')
    summary_line_id = fields.Many2one('fta.vat.report.multico.wizard.line', string='Summary Line', ondelete='cascade')
    sequence = fields.Integer(default=10)
    section_key = fields.Selection([
        ('sales', 'Sales'),
        ('expenses', 'Expenses'),
        ('net', 'Net VAT'),
    ], required=True)
    line_code = fields.Char(string='Code')
    description = fields.Char(required=True)
    detail_key = fields.Char(string='Detail Key')
    line_style = fields.Selection([
        ('data', 'Data'),
        ('total', 'Total'),
        ('summary', 'Summary'),
        ('highlight', 'Highlight'),
    ], default='data')
    company_id = fields.Many2one('res.company', string='Company', required=True)
    amount = fields.Float(string='Amount')
    vat_amount = fields.Float(string='VAT Amount')
    adjustment = fields.Float(string='Adjustment')
    has_detail = fields.Boolean(string='Has Detail')

    def _format_amount(self, value):
        return '{:,.2f}'.format(value or 0.0)

    def action_open_details(self):
        self.ensure_one()
        if not self.has_detail:
            return False
        return self.wizard_id.action_open_details(line_code=self.line_code, company_id=self.company_id.id)


class FtaVatReportMulticoWizardDetail(models.TransientModel):
    _name = 'fta.vat.report.multico.wizard.detail'
    _description = 'FTA VAT Report Multico Detail'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('fta.vat.report.multico.wizard', required=True, ondelete='cascade')
    summary_line_id = fields.Many2one('fta.vat.report.multico.wizard.line', string='Summary Line', ondelete='cascade')
    source_line_id = fields.Many2one('vat.summary.report.line', string='Source Line', readonly=True)
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True)
    sequence = fields.Integer(default=10)
    line_code = fields.Char(string='Line')
    description = fields.Char(required=True)
    company_id = fields.Many2one('res.company', string='Company')
    period_start = fields.Date(string='Period Start')
    period_end = fields.Date(string='Period End')
    amount = fields.Float(string='Amount')
    vat_amount = fields.Float(string='VAT Amount')

    def action_open_source_report(self):
        self.ensure_one()
        if self.move_id:
            return {
                'name': _('Journal Entry'),
                'type': 'ir.actions.act_window',
                'res_model': 'account.move',
                'view_mode': 'form',
                'res_id': self.move_id.id,
                'target': 'current',
                'context': {
                    'allowed_company_ids': [self.move_id.company_id.id],
                },
            }
        if not self.source_line_id or not self.source_line_id.vat_id:
            return False
        return {
            'name': _('FTA Source Report'),
            'type': 'ir.actions.act_window',
            'res_model': 'vat.summary.report',
            'view_mode': 'form',
            'res_id': self.source_line_id.vat_id.id,
            'target': 'current',
            'context': {
                'default_company_id': self.company_id.id,
                'allowed_company_ids': [self.company_id.id] if self.company_id else self.env.user.company_ids.ids,
            },
        }
