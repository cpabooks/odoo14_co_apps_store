# -*- coding: utf-8 -*-
import re
from calendar import monthrange
from datetime import date

from odoo import api, fields, models, _
from odoo.tools import html_escape as escape
from lxml import etree

NOTEBOOK_TAB_CODES = {
    'verif_salary': 'salary',
    'verif_utility': 'utility',
    'verif_tel': 'tel',
    'verif_meta': 'meta',
    'verif_top5': 'top5',
}

VERIFICATION_PRESETS = (
    {
        'code': 'salary',
        'page_code': 'salary',
        'title': 'Salary',
        'payable_label': 'Salary & Wages Payable (Bill debit)',
        'expense_label': 'Salary & Wages Expenses (Journal debit)',
        'payable_exact': ('Salary & Wages Payable',),
        'expense_exact': (
            'CTC - Salary & Wages Expenses',
            'CTC - Staff Monthly Salary (Expenses)',
        ),
    },
    {
        'code': 'utility',
        'page_code': 'utility',
        'title': 'Utility — Water & Electricity',
        'payable_label': 'Utility Payable / Accrued (Bill debit)',
        'expense_label': 'Utility Expenses (Journal debit)',
        'payable_ilike': (
            '%water%electric%',
            '%utility%water%',
            '%water%&%electric%',
        ),
        'expense_ilike': (
            '%water%electric%expense%',
            '%utility%water%expense%',
            '%water%&%electric%expense%',
        ),
        'payable_require': ('payable', 'accrued', 'provision'),
        'expense_require': ('expense',),
    },
    {
        'code': 'tel',
        'page_code': 'tel',
        'title': 'Telephone & Internet',
        'payable_label': 'Tel / Internet Payable (Bill debit)',
        'expense_label': 'Tel / Internet Expenses (Journal debit)',
        'payable_ilike': (
            '%telephone%internet%',
            '%tel%internet%',
            '%telephone%and%internet%',
        ),
        'expense_ilike': (
            '%telephone%internet%expense%',
            '%tel%internet%expense%',
        ),
        'payable_require': ('payable', 'accrued', 'provision', 'telephone', 'internet', 'tel'),
        'expense_require': ('expense', 'telephone', 'internet', 'tel'),
    },
    {
        'code': 'meta',
        'page_code': 'meta',
        'title': 'Meta / Facebook Ads',
        'payable_label': 'Meta Ads Payable (Bill debit)',
        'expense_label': 'Meta Ads Expenses (Journal debit)',
        'payable_ilike': (
            '%meta%facebook%',
            '%facebook%ads%',
            '%meta%ads%',
        ),
        'expense_ilike': (
            '%meta%facebook%expense%',
            '%facebook%ads%expense%',
            '%meta%ads%expense%',
        ),
        'payable_require': ('payable', 'accrued', 'provision', 'meta', 'facebook'),
        'expense_require': ('expense', 'meta', 'facebook', 'ads'),
    },
)


class TallyLedgerVerificationWizard(models.TransientModel):
    _name = 'tally.ledger.verification.wizard'
    _description = 'Tally Ledger — Provisions vs Actual Verifications'

    report_id = fields.Many2one('tally.ledger.report', string='Ledger Report', ondelete='cascade')
    config_id = fields.Many2one(
        'tally.ledger.verification.config',
        string='Saved Setup',
        required=True,
        ondelete='cascade',
    )
    year = fields.Integer(string='Period (Year)', required=True)
    date_from = fields.Date(string='Date From')
    date_to = fields.Date(string='Date To')
    company_ids = fields.Many2many(
        'res.company',
        'tally_ledger_verif_wiz_company_rel',
        'wizard_id',
        'company_id',
        string='Companies',
        required=True,
        help='Select branches to include in verification totals.',
    )
    line_ids = fields.One2many(
        'tally.ledger.verification.line',
        'wizard_id',
        string='Comparison Lines',
        readonly=True,
    )
    salary_html = fields.Html(string='Salary', sanitize=False, readonly=True)
    utility_html = fields.Html(string='Utility', sanitize=False, readonly=True)
    tel_html = fields.Html(string='Telephone', sanitize=False, readonly=True)
    meta_html = fields.Html(string='Meta', sanitize=False, readonly=True)
    top5_html = fields.Html(string='Top 5', sanitize=False, readonly=True)
    custom_html = fields.Html(string='Custom Pages', sanitize=False, readonly=True)
    club_mode = fields.Selection(
        [
            ('monthly', 'Monthly'),
            ('ledger', 'Ledger Wise'),
            ('branch', 'Branch Wise'),
        ],
        string='Club Mode',
        default='monthly',
        required=True,
    )

    @api.model
    def fields_view_get(self, view_id=None, view_type='form', toolbar=False, submenu=False):
        res = super().fields_view_get(
            view_id=view_id, view_type=view_type, toolbar=toolbar, submenu=submenu,
        )
        if view_type != 'form':
            return res
        config = self.env['tally.ledger.verification.config'].get_for_current_user()
        names_by_code = {page.code: page.name for page in config.page_ids}
        arch = etree.fromstring(res['arch'])
        for page_node in arch.xpath('//notebook/page[@name]'):
            page_code = NOTEBOOK_TAB_CODES.get(page_node.get('name'))
            if page_code and names_by_code.get(page_code):
                page_node.set('string', names_by_code[page_code])
        res['arch'] = etree.tostring(arch, encoding='unicode')
        return res

    def _render_verification_table(self, wizard_id, page_code, rows, show_page=False):
        club = 'monthly'
        rec = self[:1] if self else self
        if rec and rec._name == 'tally.ledger.verification.wizard' and rec.club_mode:
            club = rec.club_mode
        if club == 'ledger':
            return rec._render_club_ledger(wizard_id, page_code, rows, show_page)
        if club == 'branch':
            return rec._render_club_branch(wizard_id, page_code, rows, show_page)
        return self._render_monthly_table(wizard_id, page_code, rows, show_page)

    @api.model
    def _render_monthly_table(self, wizard_id, page_code, rows, show_page=False):
        if not rows:
            return '<p class="text-muted">No data for this page.</p>'

        def fmt_amount(value):
            return '{:,.0f}'.format(round(value or 0.0))

        def amount_cell(side, row, amount):
            return (
                '<td class="text-right">'
                '<a href="#" class="cpa_verif_drill cpa_verif_col_amt" '
                'data-wizard-id="%s" data-page-code="%s" data-month="%s" data-side="%s">%s</a>'
                '</td>'
            ) % (
                wizard_id,
                escape(page_code or row.get('page_code') or ''),
                row.get('month_num') or 0,
                side,
                fmt_amount(amount),
            )

        total_exp_dr = total_exp_cr = total_prov_dr = total_prov_cr = 0.0
        body_rows = []
        for row in sorted(rows, key=lambda item: item.get('serial') or 0):
            exp_dr = row.get('expense_dr') or 0.0
            exp_cr = row.get('expense_cr') or 0.0
            prov_dr = row.get('provision_dr') or 0.0
            prov_cr = row.get('provision_cr') or 0.0
            variance = round((exp_dr - exp_cr) - (prov_dr - prov_cr))
            total_exp_dr += exp_dr
            total_exp_cr += exp_cr
            total_prov_dr += prov_dr
            total_prov_cr += prov_cr
            cells = []
            if show_page:
                cells.append('<td class="text-left cpa_verif_col_page">%s</td>' % escape(row.get('page_code') or ''))
            cells.extend([
                '<td class="text-center cpa_verif_col_sr">%s</td>' % escape(str(row.get('serial') or '')),
                '<td class="text-left cpa_verif_col_month">%s</td>' % escape(row.get('month_label') or ''),
                amount_cell('exp_dr', row, exp_dr),
                amount_cell('exp_cr', row, exp_cr),
                amount_cell('prov_dr', row, prov_dr),
                amount_cell('prov_cr', row, prov_cr),
                '<td class="text-right cpa_verif_col_amt">%s</td>' % fmt_amount(variance),
            ])
            body_rows.append('<tr>%s</tr>' % ''.join(cells))

        total_var = round((total_exp_dr - total_exp_cr) - (total_prov_dr - total_prov_cr))
        head = [
            '<th class="text-center cpa_verif_col_sr">Sr</th>',
            '<th class="text-left cpa_verif_col_month">Month</th>',
            '<th class="text-right cpa_verif_col_amt">Exp Dr.</th>',
            '<th class="text-right cpa_verif_col_amt">Exp Cr.</th>',
            '<th class="text-right cpa_verif_col_amt">Prov Dr.</th>',
            '<th class="text-right cpa_verif_col_amt">Prov Cr.</th>',
            '<th class="text-right cpa_verif_col_amt">Variance</th>',
        ]
        if show_page:
            head.insert(0, '<th class="text-left cpa_verif_col_page">Page</th>')
        foot_colspan = 3 if show_page else 2
        foot_cells = [
            '<td colspan="%d" class="text-right cpa_verif_col_label"><strong>Total</strong></td>' % foot_colspan,
            '<td class="text-right cpa_verif_col_amt"><strong>%s</strong></td>' % fmt_amount(total_exp_dr),
            '<td class="text-right cpa_verif_col_amt"><strong>%s</strong></td>' % fmt_amount(total_exp_cr),
            '<td class="text-right cpa_verif_col_amt"><strong>%s</strong></td>' % fmt_amount(total_prov_dr),
            '<td class="text-right cpa_verif_col_amt"><strong>%s</strong></td>' % fmt_amount(total_prov_cr),
            '<td class="text-right cpa_verif_col_amt"><strong>%s</strong></td>' % fmt_amount(total_var),
        ]
        return (
            '<table class="table table-sm table-striped o_list_view table-hover cpa_verif_table">'
            '<thead><tr>%s</tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot><tr>%s</tr></tfoot>'
            '</table>'
        ) % (''.join(head), ''.join(body_rows), ''.join(foot_cells))

    @staticmethod
    def _fmt_verif_amount(value):
        return '{:,.0f}'.format(round(value or 0.0))

    def _verif_amount_cell(self, wizard_id, page_code, month_num, side, amount,
                           company_ids=None, account_ids=None):
        extra = ''
        if company_ids:
            extra += ' data-company-ids="%s"' % ','.join(str(i) for i in company_ids)
        if account_ids:
            extra += ' data-account-ids="%s"' % ','.join(str(i) for i in account_ids)
        return (
            '<td class="text-right">'
            '<a href="#" class="cpa_verif_drill cpa_verif_col_amt" '
            'data-wizard-id="%s" data-page-code="%s" data-month="%s" data-side="%s"%s>%s</a>'
            '</td>'
        ) % (
            wizard_id,
            escape(page_code or ''),
            month_num or 0,
            side,
            extra,
            self._fmt_verif_amount(amount),
        )

    def _selections_for_page_code(self, page_code):
        self.ensure_one()
        sels = self.config_id.selection_ids
        if page_code == 'custom':
            return sels.filtered(lambda s: (s.page_id.code or '').startswith('custom_'))
        return sels.filtered(lambda s: s.page_id.code == page_code)

    def _named_ledgers_for_page(self, page_code, side='expense'):
        self.ensure_one()
        field = 'expense_account_id' if side == 'expense' else 'provision_account_id'
        seen = {}
        for sel in self._selections_for_page_code(page_code):
            acc = getattr(sel, field)
            if not acc:
                continue
            name = (acc.name or acc.display_name or '').strip()
            if not name or name in seen:
                continue
            seen[name] = {
                'name': name,
                'account_ids': self._unique_account_ids_by_name(acc),
            }
        return list(seen.values())

    def _month_row_totals(self, row):
        exp_dr = row.get('expense_dr') or 0.0
        exp_cr = row.get('expense_cr') or 0.0
        prov_dr = row.get('provision_dr') or 0.0
        prov_cr = row.get('provision_cr') or 0.0
        variance = round((exp_dr - exp_cr) - (prov_dr - prov_cr))
        return exp_dr, exp_cr, prov_dr, prov_cr, variance

    def _render_amount_row_cells(self, wizard_id, page_code, month_num, exp_dr, exp_cr,
                                 prov_dr, prov_cr, company_ids=None, exp_ids=None, prov_ids=None):
        variance = round((exp_dr - exp_cr) - (prov_dr - prov_cr))
        return ''.join([
            self._verif_amount_cell(
                wizard_id, page_code, month_num, 'exp_dr', exp_dr,
                company_ids=company_ids, account_ids=exp_ids,
            ),
            self._verif_amount_cell(
                wizard_id, page_code, month_num, 'exp_cr', exp_cr,
                company_ids=company_ids, account_ids=exp_ids,
            ),
            self._verif_amount_cell(
                wizard_id, page_code, month_num, 'prov_dr', prov_dr,
                company_ids=company_ids, account_ids=prov_ids,
            ),
            self._verif_amount_cell(
                wizard_id, page_code, month_num, 'prov_cr', prov_cr,
                company_ids=company_ids, account_ids=prov_ids,
            ),
            '<td class="text-right cpa_verif_col_amt">%s</td>' % self._fmt_verif_amount(variance),
        ])

    def _render_club_ledger(self, wizard_id, page_code, rows, show_page=False):
        """Month first; expand month to see expense / provision ledgers."""
        self.ensure_one()
        if not rows:
            return '<p class="text-muted">No data for this page.</p>'
        year = self.year or (self.date_from.year if self.date_from else fields.Date.today().year)
        expense_ledgers = self._named_ledgers_for_page(page_code, 'expense')
        provision_ledgers = self._named_ledgers_for_page(page_code, 'provision')
        blocks = []
        for row in sorted(rows, key=lambda item: item.get('serial') or 0):
            month_num = row.get('month_num') or 0
            exp_dr, exp_cr, prov_dr, prov_cr, variance = self._month_row_totals(row)
            inner_rows = []
            for led in expense_ledgers:
                l_dr = self._monthly_side_total(
                    led['account_ids'], year, month_num, ['entry'], balance_side='debit',
                )
                l_cr = self._monthly_side_total(
                    led['account_ids'], year, month_num, ['entry'], balance_side='credit',
                )
                inner_rows.append(
                    '<tr class="cpa_verif_club_child">'
                    '<td class="cpa_verif_col_month">%s</td>%s</tr>' % (
                        escape(led['name']),
                        self._render_amount_row_cells(
                            wizard_id, page_code, month_num, l_dr, l_cr, 0.0, 0.0,
                            exp_ids=led['account_ids'],
                        ),
                    )
                )
            for led in provision_ledgers:
                p_dr = self._monthly_side_total(
                    led['account_ids'], year, month_num, ['in_invoice'], balance_side='debit',
                )
                p_cr = self._monthly_side_total(
                    led['account_ids'], year, month_num, ['in_invoice'], balance_side='credit',
                )
                inner_rows.append(
                    '<tr class="cpa_verif_club_child">'
                    '<td class="cpa_verif_col_month">%s</td>%s</tr>' % (
                        escape(_('Prov: %s') % led['name']),
                        self._render_amount_row_cells(
                            wizard_id, page_code, month_num, 0.0, 0.0, p_dr, p_cr,
                            prov_ids=led['account_ids'],
                        ),
                    )
                )
            if not inner_rows:
                inner_rows.append(
                    '<tr><td colspan="6" class="text-muted">No ledgers on this page.</td></tr>'
                )
            page_bit = ''
            if show_page:
                page_bit = '<span class="text-muted">%s — </span>' % escape(row.get('page_code') or '')
            blocks.append(
                '<details class="cpa_verif_club" open>'
                '<summary>'
                '<span class="cpa_verif_club_title">%s%s</span>'
                '<span class="cpa_verif_club_tot">Exp Dr. %s · Prov Dr. %s · Var %s</span>'
                '</summary>'
                '<table class="table table-sm cpa_verif_table">'
                '<thead><tr>'
                '<th>Ledger</th><th class="text-right">Exp Dr.</th><th class="text-right">Exp Cr.</th>'
                '<th class="text-right">Prov Dr.</th><th class="text-right">Prov Cr.</th>'
                '<th class="text-right">Variance</th>'
                '</tr></thead><tbody>%s</tbody></table></details>' % (
                    page_bit,
                    escape(row.get('month_label') or ''),
                    self._fmt_verif_amount(exp_dr),
                    self._fmt_verif_amount(prov_dr),
                    self._fmt_verif_amount(variance),
                    ''.join(inner_rows),
                )
            )
        return '<div class="cpa_verif_club_wrap">%s</div>' % ''.join(blocks)

    def _render_club_branch(self, wizard_id, page_code, rows, show_page=False):
        """Branch first; expand branch to monthly table."""
        self.ensure_one()
        if not rows:
            return '<p class="text-muted">No data for this page.</p>'
        year = self.year or (self.date_from.year if self.date_from else fields.Date.today().year)
        companies = self._verification_company_ids()
        exp_ids = []
        for led in self._named_ledgers_for_page(page_code, 'expense'):
            exp_ids.extend(led['account_ids'])
        prov_ids = []
        for led in self._named_ledgers_for_page(page_code, 'provision'):
            prov_ids.extend(led['account_ids'])
        sample = rows[0] if rows else {}
        if not exp_ids:
            exp_ids = [
                int(p) for p in (sample.get('expense_account_ids_csv') or '').split(',') if p
            ]
        if not prov_ids:
            prov_ids = [
                int(p) for p in (sample.get('provision_account_ids_csv') or '').split(',') if p
            ]
        blocks = []
        for company in companies:
            cids = [company.id]
            month_trs = []
            tot_ed = tot_ec = tot_pd = tot_pc = 0.0
            for month_num in range(1, 13):
                month_start = date(year, month_num, 1)
                exp_dr = self._monthly_side_total(
                    exp_ids, year, month_num, ['entry'], balance_side='debit', company_ids=cids,
                )
                exp_cr = self._monthly_side_total(
                    exp_ids, year, month_num, ['entry'], balance_side='credit', company_ids=cids,
                )
                prov_dr = self._monthly_side_total(
                    prov_ids, year, month_num, ['in_invoice'], balance_side='debit', company_ids=cids,
                )
                prov_cr = self._monthly_side_total(
                    prov_ids, year, month_num, ['in_invoice'], balance_side='credit', company_ids=cids,
                )
                tot_ed += exp_dr
                tot_ec += exp_cr
                tot_pd += prov_dr
                tot_pc += prov_cr
                month_trs.append(
                    '<tr><td class="cpa_verif_col_sr">%s</td>'
                    '<td class="cpa_verif_col_month">%s</td>%s</tr>' % (
                        month_num,
                        month_start.strftime('%B %Y'),
                        self._render_amount_row_cells(
                            wizard_id, page_code, month_num, exp_dr, exp_cr, prov_dr, prov_cr,
                            company_ids=cids, exp_ids=exp_ids, prov_ids=prov_ids,
                        ),
                    )
                )
            tot_var = round((tot_ed - tot_ec) - (tot_pd - tot_pc))
            blocks.append(
                '<details class="cpa_verif_club" open>'
                '<summary>'
                '<span class="cpa_verif_club_title">%s</span>'
                '<span class="cpa_verif_club_tot">Exp Dr. %s · Prov Dr. %s · Var %s</span>'
                '</summary>'
                '<table class="table table-sm cpa_verif_table">'
                '<thead><tr>'
                '<th>Sr</th><th>Month</th><th class="text-right">Exp Dr.</th>'
                '<th class="text-right">Exp Cr.</th><th class="text-right">Prov Dr.</th>'
                '<th class="text-right">Prov Cr.</th><th class="text-right">Variance</th>'
                '</tr></thead><tbody>%s</tbody>'
                '<tfoot><tr><td colspan="2" class="text-right"><strong>Total</strong></td>'
                '<td class="text-right"><strong>%s</strong></td>'
                '<td class="text-right"><strong>%s</strong></td>'
                '<td class="text-right"><strong>%s</strong></td>'
                '<td class="text-right"><strong>%s</strong></td>'
                '<td class="text-right"><strong>%s</strong></td></tr></tfoot>'
                '</table></details>' % (
                    escape(company.display_name or company.name or ''),
                    self._fmt_verif_amount(tot_ed),
                    self._fmt_verif_amount(tot_pd),
                    self._fmt_verif_amount(tot_var),
                    ''.join(month_trs),
                    self._fmt_verif_amount(tot_ed),
                    self._fmt_verif_amount(tot_ec),
                    self._fmt_verif_amount(tot_pd),
                    self._fmt_verif_amount(tot_pc),
                    self._fmt_verif_amount(tot_var),
                )
            )
        return '<div class="cpa_verif_club_wrap">%s</div>' % ''.join(blocks)

    def _html_vals_for_grouped(self, grouped):
        self.ensure_one()
        custom_rows = []
        for page_code, rows in grouped.items():
            if page_code.startswith('custom_'):
                custom_rows.extend(rows)
        wiz_id = self.id
        return {
            'salary_html': self._render_verification_table(
                wiz_id, 'salary', grouped.get('salary') or [],
            ),
            'utility_html': self._render_verification_table(
                wiz_id, 'utility', grouped.get('utility') or [],
            ),
            'tel_html': self._render_verification_table(
                wiz_id, 'tel', grouped.get('tel') or [],
            ),
            'meta_html': self._render_verification_table(
                wiz_id, 'meta', grouped.get('meta') or [],
            ),
            'top5_html': self._render_verification_table(
                wiz_id, 'top5', grouped.get('top5') or [],
            ),
            'custom_html': self._render_verification_table(
                wiz_id, 'custom', custom_rows, show_page=True,
            ),
        }

    def _grouped_from_line_ids(self):
        self.ensure_one()
        grouped = {}
        for line in self.line_ids:
            grouped.setdefault(line.page_code or 'other', []).append({
                'page_code': line.page_code,
                'serial': line.serial,
                'month_num': line.month_num,
                'month_label': line.month_label,
                'expense_dr': line.expense_dr,
                'expense_cr': line.expense_cr,
                'provision_dr': line.provision_dr,
                'provision_cr': line.provision_cr,
                'expense_account_ids_csv': line.expense_account_ids_csv,
                'provision_account_ids_csv': line.provision_account_ids_csv,
            })
        return grouped

    def _reload_wizard_action(self):
        self.ensure_one()
        ctx = dict(self.env.context)
        # Keep company switcher aligned with Companies field after Refresh.
        if self.company_ids:
            ctx['allowed_company_ids'] = self.company_ids.ids
        return {
            'type': 'ir.actions.act_window',
            'name': _('Verifications'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
            'context': ctx,
            'flags': {'mode': 'edit'},
        }

    def action_club_ledger(self):
        self.ensure_one()
        self.club_mode = 'monthly' if self.club_mode == 'ledger' else 'ledger'
        if not self.line_ids:
            return self.action_refresh()
        self.write(self._html_vals_for_grouped(self._grouped_from_line_ids()))
        return self._reload_wizard_action()

    def action_club_branch(self):
        self.ensure_one()
        self.club_mode = 'monthly' if self.club_mode == 'branch' else 'branch'
        if not self.line_ids:
            return self.action_refresh()
        self.write(self._html_vals_for_grouped(self._grouped_from_line_ids()))
        return self._reload_wizard_action()

    @api.model
    def _group_line_vals_by_page(self, line_vals_list):
        grouped = {}
        for vals in line_vals_list:
            grouped.setdefault(vals.get('page_code') or 'other', []).append(vals)
        return grouped

    @staticmethod
    def _round_amount(value):
        return round(value or 0.0, 2)

    def _verification_company_ids(self):
        """Prefer Companies field on this wizard (not company slide)."""
        self.ensure_one()
        if self.company_ids:
            return self.company_ids
        helper = self._report_helper()
        company_ids = helper.with_context(
            allowed_company_ids=self.env.context.get('allowed_company_ids'),
        )._ledger_company_ids()
        return self.env['res.company'].browse(company_ids)

    def _report_helper(self):
        self.ensure_one()
        if self.report_id:
            return self.report_id
        return self.env['tally.ledger.report'].new({
            'company_id': self.env.company.id,
            'date_from': self.date_from,
            'date_to': self.date_to,
        })

    def _unique_account_ids_by_name(self, accounts):
        """Merge same ledger name across multico branches (Tally pattern)."""
        self.ensure_one()
        helper = self._report_helper()
        company_ids = self._verification_company_ids().ids
        seen_names = set()
        result = []
        for account in accounts.sorted(key=lambda acc: acc.name or ''):
            name = (account.name or '').strip()
            if not name or name in seen_names:
                continue
            seen_names.add(name)
            result.extend(helper._ledger_matched_account_ids(account, company_ids=company_ids))
        return list(set(result))

    def _account_ids_for_preset(self, companies, preset, side):
        Account = self.env['account.account'].sudo()
        accounts = Account
        exact_key = '%s_exact' % side
        ilike_key = '%s_ilike' % side
        exact_names = preset.get(exact_key) or ()
        ilike_patterns = preset.get(ilike_key) or ()
        require_tokens = preset.get('%s_require' % side) or ()

        for company in companies:
            for name in exact_names:
                accounts |= Account.search([
                    ('company_id', '=', company.id),
                    ('name', '=', name),
                    ('deprecated', '=', False),
                ], limit=1)
            for pattern in ilike_patterns:
                candidates = Account.search([
                    ('company_id', '=', company.id),
                    ('name', 'ilike', pattern),
                    ('deprecated', '=', False),
                ])
                if require_tokens:
                    lowered = [token.lower() for token in require_tokens]
                    candidates = candidates.filtered(
                        lambda acc: any(token in (acc.name or '').lower() for token in lowered)
                    )
                if side == 'payable':
                    candidates = candidates.filtered(
                        lambda acc: 'expense' not in (acc.name or '').lower()
                        or any(token in (acc.name or '').lower() for token in ('payable', 'accrued', 'provision'))
                    )
                elif side == 'expense':
                    candidates = candidates.filtered(
                        lambda acc: 'expense' in (acc.name or '').lower()
                        or acc.internal_group == 'expense'
                    )
                accounts |= candidates
        return self._unique_account_ids_by_name(accounts)

    def _monthly_side_total(self, account_ids, year, month_num, move_types, balance_side='debit', partner=None, company_ids=None):
        if not account_ids and not partner:
            return 0.0
        month_start = date(year, month_num, 1)
        month_end = date(year, month_num, monthrange(year, month_num)[1])
        if company_ids is None:
            company_ids = self._verification_company_ids().ids
        amount_field = 'credit' if balance_side == 'credit' else 'debit'
        domain = [
            ('parent_state', '=', 'posted'),
            ('date', '>=', month_start),
            ('date', '<=', month_end),
            ('company_id', 'in', company_ids or [0]),
            (amount_field, '>', 0),
            ('move_id.move_type', 'in', move_types),
        ]
        if account_ids:
            domain.append(('account_id', 'in', account_ids))
        if partner:
            commercial = partner.commercial_partner_id or partner
            domain.append(('partner_id', 'child_of', commercial.id))
        grouped = self.env['account.move.line'].sudo().read_group(
            domain,
            ['%s:sum' % amount_field],
            [],
        )
        if not grouped:
            return 0.0
        return self._round_amount(grouped[0].get(amount_field) or 0.0)

    def _build_lines_for_preset(self, preset, year):
        companies = self._verification_company_ids()
        payable_ids = preset.get('payable_account_ids')
        expense_ids = preset.get('expense_account_ids')
        partner = preset.get('partner')
        if payable_ids is None:
            payable_ids = self._account_ids_for_preset(companies, preset, 'payable')
        if expense_ids is None:
            expense_ids = self._account_ids_for_preset(companies, preset, 'expense')
        lines = []
        for month_num in range(1, 13):
            month_start = date(year, month_num, 1)
            exp_dr = self._monthly_side_total(
                expense_ids, year, month_num, ['entry'], balance_side='debit', partner=partner,
            )
            exp_cr = self._monthly_side_total(
                expense_ids, year, month_num, ['entry'], balance_side='credit', partner=partner,
            )
            prov_dr = self._monthly_side_total(
                payable_ids, year, month_num, ['in_invoice'], balance_side='debit', partner=partner,
            )
            prov_cr = self._monthly_side_total(
                payable_ids, year, month_num, ['in_invoice'], balance_side='credit', partner=partner,
            )
            lines.append({
                'page_code': preset.get('page_code') or preset['code'],
                'category_code': preset['code'],
                'category_title': preset['title'],
                'serial': month_num,
                'month_num': month_num,
                'month_label': month_start.strftime('%B %Y'),
                'expense_dr': exp_dr,
                'expense_cr': exp_cr,
                'provision_dr': prov_dr,
                'provision_cr': prov_cr,
                'payable_bill_debit': prov_dr,
                'expense_journal_debit': exp_dr,
                'expense_account_ids_csv': ','.join(str(i) for i in (expense_ids or [])),
                'provision_account_ids_csv': ','.join(str(i) for i in (payable_ids or [])),
            })
        return lines

    def _tokenize_name(self, name):
        name = (name or '').lower()
        name = re.sub(r'[^a-z0-9]+', ' ', name)
        stop = {'expenses', 'expense', 'payable', 'accrued', 'provision', 'the', 'and', 'for'}
        return {token for token in name.split() if token and token not in stop}

    def _guess_payable_for_expense(self, expense_acc, companies):
        Account = self.env['account.account'].sudo()
        expense_tokens = self._tokenize_name(expense_acc.name)
        if not expense_tokens:
            return Account
        best = Account
        best_score = 0
        for company in companies:
            if expense_acc.company_id and expense_acc.company_id != company:
                continue
            candidates = Account.search([
                ('company_id', '=', company.id),
                ('deprecated', '=', False),
                ('internal_type', 'in', ('payable', 'other')),
            ])
            candidates = candidates.filtered(
                lambda acc: 'expense' not in (acc.name or '').lower()
                and (
                    'payable' in (acc.name or '').lower()
                    or 'accrued' in (acc.name or '').lower()
                    or 'provision' in (acc.name or '').lower()
                )
            )
            for candidate in candidates:
                score = len(expense_tokens & self._tokenize_name(candidate.name))
                if score > best_score:
                    best_score = score
                    best = candidate
        return best if best_score >= 1 else Account

    def _unique_display_name(self, account):
        return (account.name or account.display_name or '').strip()

    def _build_top5_presets(self, companies, year):
        Account = self.env['account.account'].sudo()
        company_ids = companies.ids
        year_start = date(year, 1, 1)
        year_end = date(year, 12, 31)
        grouped = self.env['account.move.line'].sudo().read_group(
            [
                ('parent_state', '=', 'posted'),
                ('date', '>=', year_start),
                ('date', '<=', year_end),
                ('company_id', 'in', company_ids),
                ('move_id.move_type', '=', 'entry'),
                ('debit', '>', 0),
                ('account_id.internal_group', '=', 'expense'),
            ],
            ['debit:sum'],
            ['account_id'],
            lazy=False,
        )
        grouped.sort(key=lambda row: row.get('debit') or 0.0, reverse=True)
        presets = []
        used_expense_names = set()
        used_payable_names = set()
        for row in grouped[:40]:
            if len(presets) >= 5:
                break
            if not row.get('account_id'):
                continue
            expense_acc = Account.browse(row['account_id'][0])
            expense_name = self._unique_display_name(expense_acc)
            if not expense_name or expense_name in used_expense_names:
                continue
            payable_acc = self._guess_payable_for_expense(expense_acc, companies)
            if not payable_acc:
                continue
            payable_name = self._unique_display_name(payable_acc)
            if not payable_name or payable_name in used_payable_names:
                continue
            code = 'top%d' % (len(presets) + 1)
            presets.append({
                'code': code,
                'page_code': 'top5',
                'title': expense_name,
                'payable_label': _('%s (Bill debit)') % payable_name,
                'expense_label': _('%s (Journal debit)') % expense_name,
                'payable_account_ids': self._unique_account_ids_by_name(payable_acc),
                'expense_account_ids': self._unique_account_ids_by_name(expense_acc),
            })
            used_expense_names.add(expense_name)
            used_payable_names.add(payable_name)
        return presets

    def _presets_from_config_selections(self):
        """One comparison block per page — merge all Expenses / Provisions rows on same page."""
        self.ensure_one()
        page_map = {}
        for sel in self.config_id.selection_ids:
            if not sel.page_id:
                continue
            bucket = page_map.setdefault(sel.page_id.id, {
                'page_code': sel.page_id.code,
                'code': sel.page_id.code,
                'title': sel.page_id.name,
                'expense_account_ids': [],
                'payable_account_ids': [],
            })
            if sel.expense_account_id:
                bucket['expense_account_ids'].extend(
                    self._unique_account_ids_by_name(sel.expense_account_id)
                )
            if sel.provision_account_id:
                bucket['payable_account_ids'].extend(
                    self._unique_account_ids_by_name(sel.provision_account_id)
                )
        presets = []
        for data in page_map.values():
            expense_ids = list(set(data['expense_account_ids']))
            provision_ids = list(set(data['payable_account_ids']))
            if not expense_ids and not provision_ids:
                continue
            presets.append({
                'code': data['code'],
                'page_code': data['page_code'],
                'title': data['title'],
                'payable_label': _('Provisions'),
                'expense_label': _('Expenses'),
                'payable_account_ids': provision_ids,
                'expense_account_ids': expense_ids,
            })
        return presets

    def action_refresh(self):
        self.ensure_one()
        if not self.company_ids:
            # Keep at least current company so refresh never runs empty.
            self.company_ids = self.env.company
        # Totals must follow Companies field, not only the navbar company slide.
        company_ids = self.company_ids.ids
        wizard = self.with_context(allowed_company_ids=company_ids)
        year = wizard.year or (
            wizard.date_from.year if wizard.date_from else fields.Date.today().year
        )
        wizard.config_id._ensure_system_pages()
        presets = wizard._presets_from_config_selections()
        line_cmds = [(5, 0, 0)]
        all_line_vals = []
        for preset in presets:
            preset_lines = wizard._build_lines_for_preset(preset, year)
            all_line_vals.extend(preset_lines)
            line_cmds.extend((0, 0, vals) for vals in preset_lines)
        grouped = wizard._group_line_vals_by_page(all_line_vals)
        wizard.write({
            'year': year,
            'company_ids': [(6, 0, company_ids)],
            'line_ids': line_cmds,
        })
        wizard.write(wizard._html_vals_for_grouped(grouped))
        return wizard._reload_wizard_action()

    def _verification_drill_ledger_domain(self, page_code, month_num, side, extra=None):
        """Filtered ledger lines for one verification cell (Exp/Prov Dr/Cr)."""
        self.ensure_one()
        extra = extra or {}
        side = (side or '').strip().lower()
        month_num = int(month_num or 0)
        year = self.year or (self.date_from.year if self.date_from else fields.Date.today().year)
        line = self.line_ids.filtered(
            lambda row: row.page_code == page_code and row.month_num == month_num
        )[:1]
        if not line:
            return False, False, False
        drill_map = {
            'exp_dr': ('expense_account_ids_csv', ['entry'], 'debit', _('Exp Dr. — %s')),
            'exp_cr': ('expense_account_ids_csv', ['entry'], 'credit', _('Exp Cr. — %s')),
            'prov_dr': ('provision_account_ids_csv', ['in_invoice'], 'debit', _('Prov Dr. — %s')),
            'prov_cr': ('provision_account_ids_csv', ['in_invoice'], 'credit', _('Prov Cr. — %s')),
            'expenses': ('expense_account_ids_csv', ['entry'], 'debit', _('Exp Dr. — %s')),
            'provisions': ('provision_account_ids_csv', ['in_invoice'], 'debit', _('Prov Dr. — %s')),
        }
        cfg = drill_map.get(side)
        if not cfg:
            return False, False, False
        csv_field, move_types, balance_side, title_tmpl = cfg
        account_ids = [
            int(part) for part in (getattr(line, csv_field) or '').split(',') if part
        ]
        extra_accounts = extra.get('account_ids') or []
        if extra_accounts:
            account_ids = [int(x) for x in extra_accounts if x]
        if not account_ids:
            return False, False, False
        month_start = date(year, month_num, 1)
        month_end = date(year, month_num, monthrange(year, month_num)[1])
        company_ids = self._verification_company_ids().ids
        extra_companies = extra.get('company_ids') or []
        if extra_companies:
            company_ids = [int(x) for x in extra_companies if x]
        amount_field = 'credit' if balance_side == 'credit' else 'debit'
        domain = [
            ('parent_state', '=', 'posted'),
            ('date', '>=', month_start),
            ('date', '<=', month_end),
            ('company_id', 'in', company_ids or [0]),
            (amount_field, '>', 0),
            ('account_id', 'in', account_ids),
            ('move_id.move_type', 'in', move_types),
        ]
        return domain, title_tmpl % (line.month_label or ''), line

    def _action_verification_drill(self, page_code, month_num, side, view_mode='vouchers', extra=None):
        """Drill list: flat vouchers by default; optional branch/ledger/journal_items via buttons."""
        self.ensure_one()
        view_mode = (view_mode or 'vouchers').strip().lower()
        if view_mode not in ('vouchers', 'branch', 'ledger', 'journal_items'):
            view_mode = 'vouchers'
        ledger_domain, title, _line = self._verification_drill_ledger_domain(
            page_code, month_num, side, extra=extra or {},
        )
        if not ledger_domain:
            return False
        if view_mode == 'journal_items':
            move_ids = self.env['account.move.line'].sudo().search(ledger_domain).mapped('move_id').ids
            domain = [('move_id', 'in', move_ids or [0])]
            name = _('Journal Items — %s') % (title.split('—')[-1].strip() if '—' in title else title)
            tree_xmlid = 'co_erp_tally.view_account_move_line_verif_journal_items_tree'
            group_by = []
        else:
            domain = ledger_domain
            name = title
            tree_xmlid = 'co_erp_tally.view_account_move_line_verif_ledger_tree'
            if view_mode == 'branch':
                group_by = ['company_id']
                name = _('Branch Wise — %s') % title
            elif view_mode == 'ledger':
                group_by = ['account_id']
                name = _('Ledger Wise — %s') % title
            else:
                group_by = []
        tree_view = self.env.ref(tree_xmlid)
        ctx = {
            'cpa_verif_drill': True,
            'cpa_verif_wizard_id': self.id,
            'cpa_verif_page_code': page_code or '',
            'cpa_verif_month_num': int(month_num or 0),
            'cpa_verif_side': (side or '').strip().lower(),
            'cpa_verif_view': view_mode,
            'cpa_verif_extra': extra or {},
            # keep old key for button label compat
            'cpa_verif_mode': 'journal_items' if view_mode == 'journal_items' else 'ledger',
        }
        if group_by:
            ctx['group_by'] = group_by
        return {
            'name': name,
            'type': 'ir.actions.act_window',
            'res_model': 'account.move.line',
            'view_mode': 'tree,form',
            'views': [(tree_view.id, 'tree'), (False, 'form')],
            'domain': domain,
            'target': 'current',
            'context': ctx,
        }

    def action_drill_verification(self, page_code, month_num, side, extra=None):
        """Default: flat voucher / line list (no fold)."""
        self.ensure_one()
        return self._action_verification_drill(
            page_code, month_num, side, view_mode='vouchers', extra=extra,
        )

    def action_verif_set_drill_view(self, page_code, month_num, side, view_mode, extra=None):
        """Button toggle: vouchers | branch | ledger | journal_items."""
        self.ensure_one()
        return self._action_verification_drill(
            page_code, month_num, side, view_mode=view_mode or 'vouchers', extra=extra,
        )

    def action_toggle_verif_journal_items(self, page_code, month_num, side, current_mode):
        """Backward-compatible JI toggle."""
        self.ensure_one()
        current = (current_mode or 'ledger').strip().lower()
        next_mode = 'vouchers' if current == 'journal_items' else 'journal_items'
        return self._action_verification_drill(page_code, month_num, side, view_mode=next_mode)

    def action_open_selections(self):
        self.ensure_one()
        self.config_id.with_context(
            verification_report_id=self.report_id.id if self.report_id else False,
            allowed_company_ids=self._verification_company_ids().ids,
        )._ensure_default_selections()
        return {
            'name': _('Add Ledgers'),
            'type': 'ir.actions.act_window',
            'res_model': 'tally.ledger.verification.config',
            'res_id': self.config_id.id,
            'view_mode': 'form',
            'target': 'new',
            'views': [(
                self.env.ref('co_erp_tally.view_tally_ledger_verification_config_selections_form').id,
                'form',
            )],
        }

    def action_open_from_report(self):
        self.ensure_one()
        return {
            'name': _('Verifications'),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }


class TallyLedgerVerificationLine(models.TransientModel):
    _name = 'tally.ledger.verification.line'
    _description = 'Tally Ledger Verification Monthly Line'
    _order = 'page_code, category_code, serial, id'

    wizard_id = fields.Many2one(
        'tally.ledger.verification.wizard',
        required=True,
        ondelete='cascade',
        index=True,
    )
    page_code = fields.Char(string='Page Code', required=True, index=True)
    category_code = fields.Char(string='Category Code', required=True, index=True)
    category_title = fields.Char(string='Ledger / Partner', readonly=True)
    payable_label = fields.Char(string='Payable Column', readonly=True)
    expense_label = fields.Char(string='Expense Column', readonly=True)
    serial = fields.Integer(string='Sr', required=True)
    month_num = fields.Integer(string='Month', required=True)
    month_label = fields.Char(string='Month', readonly=True)
    payable_bill_debit = fields.Float(
        string='Provisions (Bill debit)',
        digits=(16, 2),
        readonly=True,
    )
    expense_journal_debit = fields.Float(
        string='Exp Dr.',
        digits=(16, 2),
        readonly=True,
    )
    expense_dr = fields.Float(string='Exp Dr.', digits=(16, 2), readonly=True)
    expense_cr = fields.Float(string='Exp Cr.', digits=(16, 2), readonly=True)
    provision_dr = fields.Float(string='Prov Dr.', digits=(16, 2), readonly=True)
    provision_cr = fields.Float(string='Prov Cr.', digits=(16, 2), readonly=True)
    expense_account_ids_csv = fields.Char(string='Expense Accounts', readonly=True)
    provision_account_ids_csv = fields.Char(string='Provision Accounts', readonly=True)
    variance = fields.Float(
        string='Variance (Exp − Prov)',
        compute='_compute_variance',
        digits=(16, 2),
        readonly=True,
        help='Positive = expenses exceed provisions; negative = under-provisioned.',
    )

    @api.depends('expense_dr', 'expense_cr', 'provision_dr', 'provision_cr',
                 'payable_bill_debit', 'expense_journal_debit')
    def _compute_variance(self):
        for line in self:
            exp_dr = line.expense_dr if line.expense_dr else (line.expense_journal_debit or 0.0)
            exp_cr = line.expense_cr or 0.0
            prov_dr = line.provision_dr if line.provision_dr else (line.payable_bill_debit or 0.0)
            prov_cr = line.provision_cr or 0.0
            line.variance = round((exp_dr - exp_cr) - (prov_dr - prov_cr), 2)
