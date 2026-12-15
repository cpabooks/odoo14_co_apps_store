import base64
import io
from datetime import date
from urllib.parse import quote

from markupsafe import escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.vat_books_report import STAGGER_SELECTION


FTA_REPORT_ROWS = [
    ('sales', '1a', 'Standard rated supplies in Abu Dhabi*', '1a', 'data'),
    ('sales', '1b', 'Standard rated supplies in Dubai*', '1b', 'data'),
    ('sales', '1c', 'Standard rated supplies in Sharjah*', '1c', 'data'),
    ('sales', '1d', 'Standard rated supplies in Ajman*', '1d', 'data'),
    ('sales', '1e', 'Standard rated supplies in Umm Al Quwain*', '1e', 'data'),
    ('sales', '1f', 'Standard rated supplies in Ras Al Khaimah*', '1f', 'data'),
    ('sales', '1g', 'Standard rated supplies in Fujairah*', '1g', 'data'),
    ('sales', '2', 'Tax Refunds provided to Tourists under the Tax Refunds for Tourists Scheme*', '2', 'data'),
    ('sales', '3', 'Supplies subject to the reverse charge provisions*', '3', 'data'),
    ('sales', '4', 'Zero rated supplies*', '4', 'data'),
    ('sales', '5', 'Exempt supplies*', '5', 'data'),
    ('sales', '6', 'Goods imported into the UAE*', '6', 'data'),
    ('sales', '7', 'Adjustments to goods imported into the UAE*', False, 'data'),
    ('sales', '8', 'Totals', False, 'total'),
    ('expenses', '9', 'Standard rated expenses*', '9', 'data'),
    ('expenses', '10', 'Supplies subject to reverse charge provisions*', '10', 'data'),
    ('expenses', '11', 'Totals', False, 'total'),
    ('net', '12', 'Total value of due tax for the period', False, 'summary'),
    ('net', '13', 'Total value of recoverable tax for the period', False, 'summary'),
    ('net', '14', 'Payable tax for the period', False, 'highlight'),
]

SALES_BUCKET_MAP = {
    'VAT 5% (Abu Dhabi)': '1a',
    'VAT 5% (Dubai)': '1b',
    'VAT 5% (Sharjah)': '1c',
    'VAT 5% (Ajman)': '1d',
    'VAT 5% (Umm Al Quwain)': '1e',
    'VAT 5% (Ras Al-Khaima)': '1f',
    'VAT 5% (Fujairah)': '1g',
}

SALES_REVERSE_CHARGE_MAP = {
    'Reverse Charge Provision (Abu Dhabi)': '1a',
    'Reverse Charge Provision (Dubai)': '1b',
    'Reverse Charge Provision (Sharjah)': '1c',
    'Reverse Charge Provision (Ajman)': '1d',
    'Reverse Charge Provision (Umm Al Quwain)': '1e',
    'Reverse Charge Provision (Ras Al-Khaima)': '1f',
    'Reverse Charge Provision (Fujairah)': '1g',
}

QUARTER_SELECTION = [
    ('1', 'Q1'),
    ('2', 'Q2'),
    ('3', 'Q3'),
    ('4', 'Q4'),
]

YES_NO_SELECTION = [
    ('yes', 'Yes'),
    ('no', 'No'),
]


class FtaVatReportWizard(models.TransientModel):
    _name = 'fta.vat.report.wizard'
    _description = 'Run FTA VAT Report'
    _inherit = 'vat.report.period.mixin'

    company_id = fields.Many2one('res.company', string='Company', required=True, default=lambda self: self.env.company)
    stagger_type = fields.Selection(STAGGER_SELECTION, string='VAT Stagger Type', compute='_compute_period_meta', store=False)
    cycle_year = fields.Date(string='Year', required=True, default=fields.Date.context_today)
    quarter = fields.Selection(QUARTER_SELECTION, string='Quarter', required=True, default='1')
    period_label = fields.Char(string='Period', compute='_compute_period_meta', store=False)
    date_start = fields.Date(string='Start Date', required=True)
    date_end = fields.Date(string='End Date', required=True)
    report_title = fields.Char(string='Report Title', compute='_compute_period_meta', store=False)
    source_books_node_id = fields.Many2one('vat.report.books.node', string='Books Source', readonly=True)
    preview_html = fields.Html(string='Preview', sanitize=False, readonly=True)
    request_refund = fields.Selection(YES_NO_SELECTION, string='Request Refund', default='no', required=True)
    profit_margin_scheme = fields.Selection(YES_NO_SELECTION, string='Profit Margin Scheme', default='no', required=True)
    line_ids = fields.One2many('fta.vat.report.wizard.line', 'wizard_id', string='Summary Lines', readonly=True)
    detail_ids = fields.One2many('fta.vat.report.wizard.detail', 'wizard_id', string='Detail Lines', readonly=True)
    file_name = fields.Char(string='File Name', readonly=True)
    file_data = fields.Binary(string='File', readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        company = self.env['res.company'].browse(vals.get('company_id') or self.env.company.id)
        vals.update(self._get_default_period_values(company))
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

    @api.depends('company_id', 'cycle_year', 'quarter', 'date_start', 'date_end')
    def _compute_period_meta(self):
        for rec in self:
            stagger_type = rec._get_company_stagger_type(rec.company_id)
            quarter = int(rec.quarter or '1')
            date_start = rec.date_start
            date_end = rec.date_end
            if not date_start or not date_end:
                date_start, date_end = rec._get_selected_period_dates()
            rec.stagger_type = stagger_type
            rec.period_label = rec._build_period_label(quarter, date_start, date_end)
            rec.report_title = 'VAT Return - %s (%s)' % (
                rec.company_id.display_name or self.env.company.display_name,
                rec.period_label,
            )

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if self.company_id:
            defaults = self._get_default_period_values(self.company_id)
            self.cycle_year = defaults['cycle_year']
            self.quarter = defaults['quarter']
            self._apply_selected_period_dates()

    @api.onchange('cycle_year', 'quarter')
    def _onchange_period_selector(self):
        if self.cycle_year and self.quarter:
            self._apply_selected_period_dates()

    @api.onchange('request_refund', 'profit_margin_scheme')
    def _onchange_question_values(self):
        if self.id:
            self.preview_html = self._build_preview_html()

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

    def _get_selected_period_dates(self):
        self.ensure_one()
        stagger_type = self._get_company_stagger_type(self.company_id)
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

    def _build_period_label(self, quarter, date_start, date_end):
        if not date_start or not date_end:
            return False
        default_start, default_end = self._get_selected_period_dates()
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

    def _prepare_summary_rows(self, totals):
        values = []
        payable_tax = totals['12']['amount'] - totals['13']['amount']

        for sequence, (section_key, code, description, detail_key, line_style) in enumerate(FTA_REPORT_ROWS, start=1):
            line_total = totals.get(code, {})
            amount = line_total.get('amount', 0.0)
            vat_amount = line_total.get('vat_amount', 0.0)
            adjustment = line_total.get('adjustment', 0.0)
            if code == '14':
                amount = payable_tax
            values.append({
                'sequence': sequence,
                'section_key': section_key,
                'line_code': code,
                'description': description,
                'detail_key': detail_key,
                'line_style': line_style,
                'amount': amount,
                'vat_amount': vat_amount,
                'adjustment': adjustment,
                'has_detail': bool(detail_key and abs(amount) > 0.00001),
            })
        return values

    def _line_amounts(self, line, sign):
        amount = sign * (line.price_subtotal or 0.0)
        vat_amount = sign * ((line.price_total or 0.0) - (line.price_subtotal or 0.0))
        return amount, vat_amount

    def _normalize_tax_names(self, invoice_line):
        return [name.strip().lower() for name in invoice_line.tax_ids.mapped('name') if name]

    def _match_name_contains(self, names, needle):
        needle = needle.lower()
        return any(needle in name for name in names)

    def _get_books_company_node(self):
        self.ensure_one()
        default_start, default_end = self._get_selected_period_dates()
        if self.date_start != default_start or self.date_end != default_end:
            return False
        books_model = self.env['vat.report.books.node'].sudo()
        books_model._ensure_tree_ready()
        return books_model.search([
            ('level_type', '=', 'company'),
            ('company_id', '=', self.company_id.id),
            ('year', '=', self._get_cycle_year_value()),
            ('quarter', '=', int(self.quarter or '1')),
        ], limit=1)

    def _get_books_detail_domain(self):
        self.ensure_one()
        return [
            ('node_id.level_type', '=', 'company'),
            ('node_id.company_id', '=', self.company_id.id),
            ('move_id', '!=', False),
            ('move_date', '>=', self.date_start),
            ('move_date', '<=', self.date_end),
        ]

    def _get_books_move_ids(self):
        self.ensure_one()
        books_model = self.env['vat.report.books.node'].sudo()
        books_model._ensure_tree_ready()
        detail_model = self.env['vat.report.books.detail'].sudo()
        return detail_model.search(self._get_books_detail_domain(), order='move_date, id').mapped('move_id').ids

    def _get_fallback_sales_bucket(self):
        state_name = (self.company_id.partner_id.state_id.name or '').lower()
        state_to_code = [
            ('abu dhabi', '1a'),
            ('dubai', '1b'),
            ('sharjah', '1c'),
            ('ajman', '1d'),
            ('umm al quwain', '1e'),
            ('ras al', '1f'),
            ('fujairah', '1g'),
        ]
        for needle, line_code in state_to_code:
            if needle in state_name:
                return line_code
        return '1b'

    def _apply_books_fallback(self, totals):
        books_node = self._get_books_company_node()
        if not books_node:
            return

        sales_amount = sum(totals[code]['amount'] for code in ('1a', '1b', '1c', '1d', '1e', '1f', '1g', '2', '3', '4', '5'))
        sales_vat = sum(totals[code]['vat_amount'] for code in ('1a', '1b', '1c', '1d', '1e', '1f', '1g'))
        if abs(sales_amount) < 0.00001 and abs(books_node.sales or 0.0) > 0.00001:
            fallback_code = self._get_fallback_sales_bucket()
            self._accumulate_line_total(totals, fallback_code, books_node.sales or 0.0, books_node.sale_tax or 0.0)
        elif abs((books_node.sales or 0.0) - sales_amount) > 0.00001 or abs((books_node.sale_tax or 0.0) - sales_vat) > 0.00001:
            fallback_code = self._get_fallback_sales_bucket()
            self._accumulate_line_total(
                totals,
                fallback_code,
                (books_node.sales or 0.0) - sales_amount,
                (books_node.sale_tax or 0.0) - sales_vat,
            )

        purchase_amount = sum(totals[code]['amount'] for code in ('9', '10', '6'))
        purchase_vat = sum(totals[code]['vat_amount'] for code in ('9', '6'))
        if abs(purchase_amount) < 0.00001 and abs(books_node.purchase or 0.0) > 0.00001:
            self._accumulate_line_total(totals, '9', books_node.purchase or 0.0, books_node.purchase_tax or 0.0)
        elif abs((books_node.purchase or 0.0) - purchase_amount) > 0.00001 or abs((books_node.purchase_tax or 0.0) - purchase_vat) > 0.00001:
            self._accumulate_line_total(
                totals,
                '9',
                (books_node.purchase or 0.0) - purchase_amount,
                (books_node.purchase_tax or 0.0) - purchase_vat,
            )

    def _empty_line_totals(self):
        return {'amount': 0.0, 'vat_amount': 0.0, 'adjustment': 0.0}

    def _init_line_totals(self):
        return {row[1]: self._empty_line_totals() for row in FTA_REPORT_ROWS}

    def _accumulate_line_total(self, totals, line_code, amount=0.0, vat_amount=0.0, adjustment=0.0):
        totals.setdefault(line_code, self._empty_line_totals())
        totals[line_code]['amount'] += amount
        totals[line_code]['vat_amount'] += vat_amount
        totals[line_code]['adjustment'] += adjustment

    def _append_detail_row(self, detail_rows, line_code, move, invoice_line, amount, vat_amount):
        if abs(amount) < 0.00001 and abs(vat_amount) < 0.00001:
            return
        detail_rows.append({
            'line_code': line_code,
            'description': '%s - %s' % (move.name or move.ref or move.id, invoice_line.name or invoice_line.product_id.display_name or ''),
            'move_id': move.id,
            'company_id': move.company_id.id,
            'period_start': move.date,
            'period_end': move.date,
            'amount': amount,
            'vat_amount': vat_amount,
        })

    def _collect_tax_report_data(self):
        self.ensure_one()
        totals = self._init_line_totals()
        detail_rows = []
        move_ids = self._get_books_move_ids()
        if not move_ids:
            self._apply_books_fallback(totals)
            totals['12']['amount'] = 0.0
            totals['13']['amount'] = 0.0
            totals['14']['amount'] = 0.0
            return totals, detail_rows
        moves = self.env['account.move'].sudo().search([
            ('id', 'in', move_ids),
        ], order='date, id')

        for move in moves:
            if move.move_type in ('out_invoice', 'out_receipt'):
                sign = 1.0
            elif move.move_type == 'out_refund':
                sign = -1.0
            elif move.move_type in ('in_invoice', 'in_receipt'):
                sign = 1.0
            else:
                sign = -1.0

            for invoice_line in move.invoice_line_ids.filtered(lambda line: not line.display_type and line.tax_ids):
                tax_names = set(invoice_line.tax_ids.mapped('name'))
                normalized_tax_names = self._normalize_tax_names(invoice_line)
                amount, vat_amount = self._line_amounts(invoice_line, sign)

                if move.move_type in ('out_invoice', 'out_refund', 'out_receipt'):
                    matched = False
                    for tax_name, line_code in SALES_BUCKET_MAP.items():
                        if tax_name in tax_names or self._match_name_contains(normalized_tax_names, tax_name):
                            self._accumulate_line_total(totals, line_code, amount, vat_amount)
                            self._append_detail_row(detail_rows, line_code, move, invoice_line, amount, vat_amount)
                            matched = True
                            break
                    if matched:
                        continue
                    for tax_name, line_code in SALES_REVERSE_CHARGE_MAP.items():
                        if tax_name in tax_names or self._match_name_contains(normalized_tax_names, tax_name):
                            self._accumulate_line_total(totals, line_code, amount, vat_amount)
                            self._accumulate_line_total(totals, '3', amount, 0.0)
                            self._append_detail_row(detail_rows, line_code, move, invoice_line, amount, vat_amount)
                            self._append_detail_row(detail_rows, '3', move, invoice_line, amount, 0.0)
                            matched = True
                            break
                    if matched:
                        continue
                    if 'VAT 0%' in tax_names or 'Export Tax 0%' in tax_names or self._match_name_contains(normalized_tax_names, 'vat 0%') or self._match_name_contains(normalized_tax_names, 'export tax 0%'):
                        self._accumulate_line_total(totals, '4', amount, 0.0)
                        self._append_detail_row(detail_rows, '4', move, invoice_line, amount, 0.0)
                    elif 'Exempted Tax' in tax_names or self._match_name_contains(normalized_tax_names, 'exempt'):
                        self._accumulate_line_total(totals, '5', amount, 0.0)
                        self._append_detail_row(detail_rows, '5', move, invoice_line, amount, 0.0)
                else:
                    if 'Import Tax 5%' in tax_names or self._match_name_contains(normalized_tax_names, 'import tax'):
                        self._accumulate_line_total(totals, '6', amount, vat_amount)
                        self._append_detail_row(detail_rows, '6', move, invoice_line, amount, vat_amount)
                    elif 'Reverse Charge Provision' in tax_names or self._match_name_contains(normalized_tax_names, 'reverse charge provision'):
                        self._accumulate_line_total(totals, '10', amount, 0.0)
                        self._append_detail_row(detail_rows, '10', move, invoice_line, amount, 0.0)
                    elif 'VAT 5%' in tax_names or self._match_name_contains(normalized_tax_names, 'vat 5%'):
                        self._accumulate_line_total(totals, '9', amount, vat_amount)
                        self._append_detail_row(detail_rows, '9', move, invoice_line, amount, vat_amount)

        self._apply_books_fallback(totals)

        for emirate_code in ('1a', '1b', '1c', '1d', '1e', '1f', '1g'):
            self._accumulate_line_total(
                totals,
                '8',
                totals[emirate_code]['amount'],
                totals[emirate_code]['vat_amount'],
            )
        for extra_code in ('2', '3', '4', '5', '6', '7'):
            self._accumulate_line_total(
                totals,
                '8',
                totals[extra_code]['amount'],
                totals[extra_code]['vat_amount'],
                totals[extra_code]['adjustment'],
            )
        for expense_code in ('9', '10'):
            self._accumulate_line_total(
                totals,
                '11',
                totals[expense_code]['amount'],
                totals[expense_code]['vat_amount'],
            )

        total_due_tax = (
            totals['8']['vat_amount']
            + totals['6']['vat_amount']
            + totals['7']['adjustment']
        )
        total_recoverable_tax = totals['11']['vat_amount']
        totals['12']['amount'] = total_due_tax
        totals['13']['amount'] = total_recoverable_tax
        totals['14']['amount'] = total_due_tax - total_recoverable_tax
        return totals, detail_rows

    def _prepare_detail_rows(self, summary_lines, detail_rows):
        line_map = {line.line_code: line for line in summary_lines}
        values = []
        for sequence, detail in enumerate(detail_rows, start=1):
            summary_line = line_map.get(detail['line_code'])
            if not summary_line:
                continue
            values.append({
                'sequence': sequence,
                'summary_line_id': summary_line.id,
                'description': detail['description'],
                'move_id': detail.get('move_id'),
                'company_id': detail['company_id'],
                'period_start': detail['period_start'],
                'period_end': detail['period_end'],
                'amount': detail['amount'],
                'vat_amount': detail['vat_amount'],
                'detail_key': summary_line.detail_key,
            })
        return values

    def _format_amount(self, value):
        return '{:,.2f}'.format(value or 0.0)

    def _get_section_lines(self, section_key):
        self.ensure_one()
        return self.line_ids.filtered(lambda line: line.section_key == section_key).sorted('sequence')

    def _build_preview_html(self):
        self.ensure_one()

        def render_rows(section_key):
            rows = []
            for line in self._get_section_lines(section_key):
                row_class = 'cpa_fta_total' if line.line_style == 'total' else ''
                if line.line_style == 'highlight':
                    row_class = 'cpa_fta_highlight'
                rows.append(
                    '<tr class="%s"><td class="cpa_fta_code">%s</td><td>%s</td><td class="cpa_fta_amount">%s</td>'
                    '<td class="cpa_fta_amount">%s</td><td class="cpa_fta_amount">%s</td></tr>' % (
                        row_class,
                        escape(line.line_code),
                        escape(line.description),
                        line._format_amount(line.amount),
                        line._format_amount(line.vat_amount),
                        line._format_amount(line.adjustment),
                    )
                )
            return ''.join(rows)

        label_map = dict(self._fields['stagger_type'].selection)
        return """
        <div class="cpa_fta_preview">
            <style type="text/css">
                .cpa_fta_preview {font-family: Arial, sans-serif; color: #243447; margin: 8px 0 20px;}
                .cpa_fta_title {font-size: 22px; font-weight: 700; text-align: left; margin-bottom: 14px;}
                .cpa_fta_meta {display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap;}
                .cpa_fta_meta span {background: #eef4ff; border: 1px solid #cad8f4; border-radius: 10px; padding: 8px 14px; font-weight: 600;}
                .cpa_fta_block {margin-bottom: 18px;}
                .cpa_fta_block h3 {font-size: 16px; margin: 0 0 8px; color: #143b7a;}
                .cpa_fta_table {width: 100%%; border-collapse: collapse; font-size: 13px;}
                .cpa_fta_table th {background: #d9dde5; border: 1px solid #bcc5d2; padding: 7px 8px; text-align: left;}
                .cpa_fta_table td {border: 1px solid #d9dee8; padding: 7px 8px;}
                .cpa_fta_code {width: 60px; font-weight: 700;}
                .cpa_fta_amount {text-align: right; font-variant-numeric: tabular-nums;}
                .cpa_fta_total td {background: #eef2f7; font-weight: 700;}
                .cpa_fta_highlight td {background: #fff45a; font-weight: 700;}
                .cpa_fta_question {background: #eef2f7; border: 1px solid #d9dee8; padding: 12px 14px; margin-top: 8px;}
                .cpa_fta_answer {font-weight: 700; margin-top: 6px;}
            </style>
            <div class="cpa_fta_title">%s</div>
            <div class="cpa_fta_meta">
                <span>Company: %s</span>
                <span>Period: %s</span>
                <span>Stagger: %s</span>
            </div>
            <div class="cpa_fta_block">
                <h3>VAT on Sales and All Other Outputs</h3>
                <table class="cpa_fta_table">
                    <thead>
                        <tr>
                            <th colspan="2">Description</th>
                            <th class="cpa_fta_amount">Amount (AED)</th>
                            <th class="cpa_fta_amount">VAT Amount (AED)</th>
                            <th class="cpa_fta_amount">Adjustment (AED)</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            <div class="cpa_fta_block">
                <h3>VAT on Expenses and All Other Inputs</h3>
                <table class="cpa_fta_table">
                    <thead>
                        <tr>
                            <th colspan="2">Description</th>
                            <th class="cpa_fta_amount">Amount (AED)</th>
                            <th class="cpa_fta_amount">VAT Amount (AED)</th>
                            <th class="cpa_fta_amount">Adjustment (AED)</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            <div class="cpa_fta_block">
                <h3>Net VAT Due</h3>
                <table class="cpa_fta_table">
                    <thead>
                        <tr>
                            <th colspan="2">Description</th>
                            <th class="cpa_fta_amount">Amount (AED)</th>
                            <th class="cpa_fta_amount">VAT Amount (AED)</th>
                            <th class="cpa_fta_amount">Adjustment (AED)</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            <div class="cpa_fta_question">
                <div><strong>Do you wish to request a refund for the above amount of excess recoverable tax?</strong></div>
                <div class="cpa_fta_answer">%s</div>
            </div>
            <div class="cpa_fta_question">
                <div><strong>Did you apply the profit margin scheme in respect of any supplies made during the tax period?</strong></div>
                <div class="cpa_fta_answer">%s</div>
            </div>
        </div>
        """ % (
            escape(self.report_title or ''),
            escape(self.company_id.display_name or ''),
            escape(self.period_label or ''),
            escape(label_map.get(self.stagger_type, self.stagger_type or '')),
            render_rows('sales'),
            render_rows('expenses'),
            render_rows('net'),
            'Y' if self.request_refund == 'yes' else 'N',
            'Y' if self.profit_margin_scheme == 'yes' else 'N',
        )

    def _reload_report_data(self):
        for wizard in self:
            books_node = wizard._get_books_company_node()
            wizard.line_ids.unlink()
            wizard.detail_ids.unlink()
            totals, detail_rows = wizard._collect_tax_report_data()
            line_records = wizard.env['fta.vat.report.wizard.line'].create([
                dict(values, wizard_id=wizard.id)
                for values in wizard._prepare_summary_rows(totals)
            ])
            detail_vals = wizard._prepare_detail_rows(line_records, detail_rows)
            if detail_vals:
                wizard.env['fta.vat.report.wizard.detail'].create([
                    dict(values, wizard_id=wizard.id)
                    for values in detail_vals
                ])
            wizard.write({
                'source_books_node_id': books_node.id if books_node else False,
                'preview_html': wizard._build_preview_html(),
            })

    def _open_form_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Run FTA VAT Report'),
            'res_model': 'fta.vat.report.wizard',
            'view_mode': 'form',
            'view_id': self.env.ref('co_erp_tally.view_fta_vat_report_wizard_form').id,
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

    def action_open_source_report(self):
        self.ensure_one()
        self._reload_report_data()
        if not self.source_books_node_id:
            return False
        return {
            'name': _('VAT Reports - Books'),
            'type': 'ir.actions.act_window',
            'res_model': 'vat.report.books.node',
            'view_mode': 'form',
            'res_id': self.source_books_node_id.id,
            'target': 'current',
            'context': {
                'default_company_id': self.company_id.id,
                'allowed_company_ids': [self.company_id.id],
            },
        }

    def action_open_details(self, summary_line=False, line_code=False):
        self.ensure_one()
        line_code = line_code or (summary_line.line_code if summary_line else False)
        self._reload_report_data()
        action = self.env.ref('co_erp_tally.action_fta_vat_report_detail_lines').read()[0]
        action['domain'] = [('wizard_id', '=', self.id)]
        if line_code:
            current_line = self.line_ids.filtered(lambda line: line.line_code == line_code)[:1]
            if current_line:
                action['domain'].append(('summary_line_id', '=', current_line.id))
                action['name'] = '%s - %s' % (self.report_title, current_line.description)
        else:
            action['name'] = '%s - %s' % (self.report_title, _('Details'))
        return action

    def action_print_pdf(self):
        self.ensure_one()
        self._reload_report_data()
        return self.env.ref('co_erp_tally.action_report_fta_vat_run_pdf').report_action(self)

    def _build_export_workbook(self):
        self.ensure_one()
        try:
            import xlsxwriter
        except ImportError as exc:
            raise UserError('xlsxwriter is required to export Excel files.') from exc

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

        summary_sheet = workbook.add_worksheet('FTA VAT Report')
        summary_sheet.write(0, 0, self.report_title or 'FTA VAT Report', title_fmt)
        summary_sheet.write(2, 0, 'Company', meta_fmt)
        summary_sheet.write(2, 1, self.company_id.display_name or '', text_fmt)
        summary_sheet.write(2, 2, 'Period', meta_fmt)
        summary_sheet.write(2, 3, self.period_label or '', text_fmt)
        summary_sheet.write(2, 4, 'Stagger', meta_fmt)
        summary_sheet.write(2, 5, dict(self._fields['stagger_type'].selection).get(self.stagger_type, self.stagger_type or ''), text_fmt)

        row = 4
        sections = [
            ('sales', 'VAT on Sales and All Other Outputs'),
            ('expenses', 'VAT on Expenses and All Other Inputs'),
            ('net', 'Net VAT Due'),
        ]
        for section_key, section_title in sections:
            summary_sheet.write(row, 0, section_title, meta_fmt)
            row += 1
            headers = ['Code', 'Description', 'Amount (AED)', 'VAT Amount (AED)', 'Adjustment (AED)']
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
                summary_sheet.write_number(row, 2, line.amount or 0.0, current_amount_fmt)
                summary_sheet.write_number(row, 3, line.vat_amount or 0.0, current_amount_fmt)
                summary_sheet.write_number(row, 4, line.adjustment or 0.0, current_amount_fmt)
                row += 1
            row += 1

        summary_sheet.write(row, 0, 'Request Refund', meta_fmt)
        summary_sheet.write(row, 1, 'Y' if self.request_refund == 'yes' else 'N', text_fmt)
        row += 1
        summary_sheet.write(row, 0, 'Profit Margin Scheme', meta_fmt)
        summary_sheet.write(row, 1, 'Y' if self.profit_margin_scheme == 'yes' else 'N', text_fmt)

        summary_sheet.set_column(0, 0, 10)
        summary_sheet.set_column(1, 1, 58)
        summary_sheet.set_column(2, 4, 18)

        detail_sheet = workbook.add_worksheet('Details')
        detail_sheet.write(0, 0, self.report_title or 'FTA VAT Details', title_fmt)
        detail_headers = ['Seq', 'Line', 'Description', 'Company', 'Period Start', 'Period End', 'Amount', 'VAT Amount']
        for col, header in enumerate(detail_headers):
            detail_sheet.write(2, col, header, header_fmt)
        for row, detail in enumerate(self.detail_ids.sorted('sequence'), start=3):
            detail_sheet.write_number(row, 0, detail.sequence or 0, text_fmt)
            detail_sheet.write(row, 1, detail.summary_line_id.line_code or '', text_fmt)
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
        file_name = 'fta_vat_report_%s_%s.xlsx' % (
            (self.company_id.name or 'company').replace(' ', '_').lower(),
            self.period_label.replace(' ', '_').replace(',', '').lower(),
        )
        self.write({
            'file_name': file_name,
            'file_data': base64.b64encode(self._build_export_workbook()),
        })
        quoted = quote(file_name)
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/?model=fta.vat.report.wizard&id=%s&field=file_data&filename_field=file_name&filename=%s&download=true' % (self.id, quoted),
            'target': 'self',
        }


class FtaVatReportWizardLine(models.TransientModel):
    _name = 'fta.vat.report.wizard.line'
    _description = 'FTA VAT Report Summary Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('fta.vat.report.wizard', required=True, ondelete='cascade')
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
    amount = fields.Float(string='Amount')
    vat_amount = fields.Float(string='VAT Amount')
    adjustment = fields.Float(string='Adjustment')
    has_detail = fields.Boolean(string='Has Detail')
    detail_ids = fields.One2many('fta.vat.report.wizard.detail', 'summary_line_id', string='Details')

    def _format_amount(self, value):
        return '{:,.2f}'.format(value or 0.0)

    def action_open_details(self):
        self.ensure_one()
        if not self.has_detail:
            return False
        return self.wizard_id.action_open_details(line_code=self.line_code)


class FtaVatReportWizardDetail(models.TransientModel):
    _name = 'fta.vat.report.wizard.detail'
    _description = 'FTA VAT Report Detail'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('fta.vat.report.wizard', required=True, ondelete='cascade')
    summary_line_id = fields.Many2one('fta.vat.report.wizard.line', string='Summary Line', ondelete='cascade')
    source_line_id = fields.Many2one('vat.summary.report.line', string='Source Line', readonly=True)
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True)
    sequence = fields.Integer(default=10)
    description = fields.Char(required=True)
    company_id = fields.Many2one('res.company', string='Company')
    period_start = fields.Date(string='Period Start')
    period_end = fields.Date(string='Period End')
    amount = fields.Float(string='Amount')
    vat_amount = fields.Float(string='VAT Amount')
    detail_key = fields.Char(string='Detail Key')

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
