# -*- coding: utf-8 -*-
from calendar import monthrange
from datetime import date as date_type

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class TallyLedgerBillJvWizard(models.TransientModel):
    _name = 'tally.ledger.bill.jv.wizard'
    _description = 'Create JV as per Vendor Bill'

    wizard_type = fields.Selection(
        [
            ('vendor_bill', 'Vendor Bill'),
            ('year_closing', 'Year Closing'),
            ('pass_monthly', 'Pass Monthly'),
            ('no_bill', 'Missing Month'),
            ('mej_adj', 'MEJ Adj'),
        ],
        default='vendor_bill',
        required=True,
    )
    report_id = fields.Many2one('tally.ledger.report', ondelete='set null')
    company_id = fields.Many2one('res.company', required=True)
    journal_id = fields.Many2one(
        'account.journal',
        string='Journal',
        required=True,
        domain="[('company_id', '=', company_id), ('type', '=', 'general')]",
    )
    partner_id = fields.Many2one('res.partner', string='Vendor')
    debit_account_id = fields.Many2one(
        'account.account',
        string='Expense (Debit)',
        domain="[('company_id', '=', company_id), ('deprecated', '=', False)]",
    )
    credit_account_id = fields.Many2one(
        'account.account',
        string='Accrued (Credit)',
        domain="[('company_id', '=', company_id), ('deprecated', '=', False)]",
    )
    difference_amount = fields.Float(
        string='Year closing difference',
        digits='Account',
        help='Positive: book more expense. Negative: reverse excess expense.',
    )
    monthly_provision_amount = fields.Float(
        string='Monthly provision',
        digits='Account',
    )
    missed_months_label = fields.Char(
        string='Missing months',
        readonly=True,
    )
    single_date = fields.Date(
        string='Single date',
        help='Used by Pass on single date — every month line posts on this date.',
    )
    repeat_count = fields.Integer(
        string='Repeat months',
        default=1,
    )
    line_ids = fields.One2many(
        'tally.ledger.bill.jv.line', 'wizard_id', string='Monthly JVs',
    )

    @api.onchange('debit_account_id', 'credit_account_id')
    def _onchange_header_accounts(self):
        for line in self.line_ids:
            if self.debit_account_id:
                line.debit_account_id = self.debit_account_id
            if self.credit_account_id:
                line.credit_account_id = self.credit_account_id

    @api.onchange('repeat_count', 'monthly_provision_amount')
    def _onchange_repeat_count(self):
        if self.wizard_type != 'pass_monthly' or not self.line_ids:
            return
        repeat = max(int(self.repeat_count or 1), 1)
        template = self.line_ids[:1]
        if not template:
            return
        first = template[0]
        base_date = first.date
        if not base_date:
            return
        month_names = (
            'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
            'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
        )
        amount = self.monthly_provision_amount or first.amount
        partner_name = self.partner_id.name or ''
        lines = []
        for offset in range(repeat):
            month_index = (
                base_date.year * 12 + base_date.month - 1 + offset
            )
            year = month_index // 12
            month = month_index % 12 + 1
            last_day = monthrange(year, month)[1]
            dt = date_type(year, month, last_day)
            month_label = '%s-%s' % (month_names[month - 1], year)
            lines.append((0, 0, {
                'date': dt,
                'month_label': month_label,
                'amount': amount,
                'debit_account_id': self.debit_account_id.id if self.debit_account_id else False,
                'credit_account_id': self.credit_account_id.id if self.credit_account_id else False,
                'name': _('Monthly provision %s %s') % (partner_name, month_label),
            }))
        self.line_ids = [(5, 0, 0)] + lines

    def action_swap_accounts(self):
        self.ensure_one()
        debit = self.debit_account_id
        credit = self.credit_account_id
        self.write({
            'debit_account_id': credit.id if credit else False,
            'credit_account_id': debit.id if debit else False,
        })
        for line in self.line_ids:
            line_debit = line.debit_account_id
            line_credit = line.credit_account_id
            line.write({
                'debit_account_id': line_credit.id if line_credit else False,
                'credit_account_id': line_debit.id if line_debit else False,
            })
        return self._reopen_wizard()

    def _month_end_for_line(self, line):
        month_names = (
            'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
            'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
        )
        label = (line.month_label or '').replace('/', '-')
        parts = [p.strip() for p in label.split('-') if p.strip()]
        year = month = None
        if len(parts) >= 2:
            try:
                month = month_names.index(parts[0][:3].title()) + 1
                year = int(parts[1])
            except (ValueError, IndexError):
                year = month = None
        if not year or not month:
            dt = line.date
            if not dt:
                return False
            year, month = dt.year, dt.month
        last_day = monthrange(year, month)[1]
        return date_type(year, month, last_day)

    def action_set_month_end_dates(self):
        """Reset every month line to that month's last day."""
        self.ensure_one()
        for line in self.line_ids:
            end = self._month_end_for_line(line)
            if end:
                line.date = end
        return self._reopen_wizard()

    def action_pass_on_single_date(self):
        """Post all months on one date, or first reset each line to month-end."""
        self.ensure_one()
        if self.single_date:
            self.line_ids.write({'date': self.single_date})
        else:
            for line in self.line_ids:
                end = self._month_end_for_line(line)
                if end:
                    line.date = end
        return self.action_confirm()

    def _reopen_wizard(self):
        titles = {
            'vendor_bill': _('Create JV as per Vendor Bill'),
            'year_closing': _('Create JV for Year Closing'),
            'pass_monthly': _('Pass monthly JV'),
            'no_bill': _('Create JV has no bill'),
            'mej_adj': _('MEJ Adj'),
        }
        return {
            'type': 'ir.actions.act_window',
            'name': titles.get(self.wizard_type, self._description),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
            'context': self.env.context,
        }

    def _post_two_line_move(self, move_date, amount, debit_acc, credit_acc, name):
        partner = self.partner_id
        move_vals = {
            'move_type': 'entry',
            'journal_id': self.journal_id.id,
            'date': move_date,
            'ref': name,
            'company_id': self.company_id.id,
            'line_ids': [
                (0, 0, {
                    'name': name,
                    'account_id': debit_acc.id,
                    'debit': amount,
                    'credit': 0.0,
                    'partner_id': partner.id if partner else False,
                }),
                (0, 0, {
                    'name': name,
                    'account_id': credit_acc.id,
                    'debit': 0.0,
                    'credit': amount,
                    'partner_id': partner.id if partner else False,
                }),
            ],
        }
        move = self.env['account.move'].create(move_vals)
        move.action_post()
        return move

    def action_confirm(self):
        self.ensure_one()
        if not self.journal_id:
            raise UserError(_('Select a journal.'))
        created = self.env['account.move']
        if self.wizard_type == 'year_closing':
            amount = abs(self.difference_amount or 0.0)
            if amount < 0.00001 and self.line_ids:
                amount = abs(self.line_ids[0].amount or 0.0)
            if amount < 0.00001:
                raise UserError(_('Year closing difference is zero.'))
            expense = self.debit_account_id
            accrued = self.credit_account_id
            if not expense or not accrued:
                raise UserError(_('Set Expense (Debit) and Accrued (Credit).'))
            line = self.line_ids[:1]
            move_date = line.date if line and line.date else fields.Date.context_today(self)
            name = (line.name if line else False) or _('Year closing JV')
            closing = self.difference_amount or 0.0
            if closing >= 0:
                created |= self._post_two_line_move(
                    move_date, amount, expense, accrued, name,
                )
            else:
                created |= self._post_two_line_move(
                    move_date, amount, accrued, expense, name,
                )
        else:
            partner = self.partner_id
            for line in self.line_ids:
                amount = line.amount or 0.0
                if abs(amount) < 0.00001:
                    continue
                debit_acc = line.debit_account_id or self.debit_account_id
                credit_acc = line.credit_account_id or self.credit_account_id
                if not debit_acc or not credit_acc:
                    raise UserError(
                        _('Set Expense (Debit) and Accrued (Credit) on every month.')
                    )
                if debit_acc.id == credit_acc.id:
                    raise UserError(_('Debit and credit accounts must be different.'))
                name = line.name or _('Expense as per vendor bill')
                if self.wizard_type == 'mej_adj':
                    name = line.name or _('MEJ Adj')
                created |= self._post_two_line_move(
                    line.date, amount, debit_acc, credit_acc, name,
                )
        if not created:
            raise UserError(_('No monthly lines with amount to post.'))
        if self.wizard_type in ('no_bill', 'mej_adj') and self.report_id:
            self.report_id.write({
                'no_bill_jv_considered': True,
                **self.report_id._html_write_vals(),
            })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Created JVs'),
            'res_model': 'account.move',
            'view_mode': 'tree,form',
            'domain': [('id', 'in', created.ids)],
            'target': 'current',
        }


class TallyLedgerBillJvLine(models.TransientModel):
    _name = 'tally.ledger.bill.jv.line'
    _description = 'Create JV as per Vendor Bill Line'
    _order = 'date, id'

    wizard_id = fields.Many2one(
        'tally.ledger.bill.jv.wizard', required=True, ondelete='cascade',
    )
    company_id = fields.Many2one(related='wizard_id.company_id', readonly=True)
    date = fields.Date(required=True)
    month_label = fields.Char(string='Month')
    amount = fields.Float(string='Amount', digits='Account')
    debit_account_id = fields.Many2one(
        'account.account',
        string='Expense (Debit)',
        domain="[('company_id', '=', company_id), ('deprecated', '=', False)]",
    )
    credit_account_id = fields.Many2one(
        'account.account',
        string='Accrued (Credit)',
        domain="[('company_id', '=', company_id), ('deprecated', '=', False)]",
    )
    name = fields.Char(string='Label')
