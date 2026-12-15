# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class ForecastLedgerPickWizard(models.TransientModel):
    _name = 'forecast.ledger.pick.wizard'
    _description = 'Forecast Ledger Picker'

    mis_id = fields.Many2one('mis.budget', string='Budget', required=True, ondelete='cascade')
    ledger_kind = fields.Selection(
        [('income', 'Income'), ('expense', 'Expense')],
        string='Ledger Type',
        required=True,
    )
    search_text = fields.Char(string='Search')
    line_ids = fields.One2many('forecast.ledger.pick.line', 'wizard_id', string='Ledgers')
    line_count = fields.Integer(string='Ledgers', compute='_compute_line_count')

    @api.depends('line_ids')
    def _compute_line_count(self):
        for wizard in self:
            wizard.line_count = len(wizard.line_ids)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        ledger_kind = values.get('ledger_kind') or self.env.context.get('default_ledger_kind')
        if mis_id and ledger_kind:
            wizard = self.new({
                'mis_id': mis_id,
                'ledger_kind': ledger_kind,
            })
            values['line_ids'] = wizard._prepare_line_commands()
        return values

    @api.model
    def create(self, vals):
        record = super().create(vals)
        if not record.line_ids and record.mis_id and record.ledger_kind:
            record.write({'line_ids': record._prepare_line_commands()})
        return record

    def _existing_forecast_account_ids(self):
        self.ensure_one()
        if self.ledger_kind == 'income':
            return set(
                self.mis_id.forecast_line.filtered(lambda line: not line.display_type).mapped(
                    'income_account_id'
                ).ids
            )
        return set(
            self.mis_id.forecast_line_expense.filtered(lambda line: not line.display_type).mapped(
                'expense_account_id'
            ).ids
        )

    def _account_matches_search(self, account, needle):
        if not needle:
            return True
        haystack = ' '.join(filter(None, [
            account.code or '',
            account.name or '',
            account.forecast_group_l1_name or '',
            account.forecast_group_l2_name or '',
        ])).lower()
        return needle in haystack

    def _prepare_line_commands(self, selection_by_account=None):
        self.ensure_one()
        selection_by_account = selection_by_account or {}
        needle = (self.search_text or '').strip().lower()
        Account = self.env['account.account']
        accounts = Account.search(
            Account._forecast_ledger_domain(self.ledger_kind),
            order=Account._forecast_ledger_order(),
            limit=2000,
        )
        existing = self._existing_forecast_account_ids()
        commands = []
        for account in accounts:
            if not self._account_matches_search(account, needle):
                continue
            commands.append((0, 0, {
                'account_id': account.id,
                'selected': selection_by_account.get(account.id, False),
                'already_on_forecast': account.id in existing,
            }))
        return commands

    @api.onchange('search_text')
    def _onchange_search_text(self):
        selection_by_account = {line.account_id.id: line.selected for line in self.line_ids}
        self.line_ids = [(5, 0, 0)] + self._prepare_line_commands(selection_by_account)

    def action_select_all_visible(self):
        self.ensure_one()
        self.line_ids.write({'selected': True})
        return self._reopen()

    def action_clear_selection(self):
        self.ensure_one()
        self.line_ids.write({'selected': False})
        return self._reopen()

    def _reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_apply(self):
        self.ensure_one()
        to_add = self.line_ids.filtered(lambda line: line.selected and not line.already_on_forecast)
        if not to_add:
            return {'type': 'ir.actions.act_window_close'}

        if self.ledger_kind == 'income':
            ForecastLine = self.env['forecast.line.income']
            account_field = 'income_account_id'
            forecast_lines = self.mis_id.forecast_line
        else:
            ForecastLine = self.env['forecast.line.expense']
            account_field = 'expense_account_id'
            forecast_lines = self.mis_id.forecast_line_expense

        sequence = (max(forecast_lines.mapped('sequence')) if forecast_lines else 0) + 10
        for pick_line in to_add:
            account = pick_line.account_id
            ForecastLine.create({
                'mis_id': self.mis_id.id,
                'sequence': sequence,
                'name': account.name,
                'line_name': account.name,
                account_field: account.id,
            })
            sequence += 10

        if self.ledger_kind == 'income':
            self.mis_id.forecast_line._refresh_section_lines()
        else:
            self.mis_id.forecast_line_expense._refresh_section_lines()
        return {'type': 'ir.actions.act_window_close'}


class ForecastLedgerPickLine(models.TransientModel):
    _name = 'forecast.ledger.pick.line'
    _description = 'Forecast Ledger Picker Line'
    _order = 'group_l1_name, group_l2_name, account_code, id'

    wizard_id = fields.Many2one('forecast.ledger.pick.wizard', required=True, ondelete='cascade')
    account_id = fields.Many2one('account.account', string='Ledger', required=True)
    account_code = fields.Char(related='account_id.code', readonly=True)
    account_name = fields.Char(related='account_id.name', readonly=True)
    group_l1_id = fields.Many2one(
        'account.group',
        related='account_id.forecast_group_l1_id',
        readonly=True,
    )
    group_l2_id = fields.Many2one(
        'account.group',
        related='account_id.forecast_group_l2_id',
        readonly=True,
    )
    group_l1_name = fields.Char(related='group_l1_id.name', readonly=True)
    group_l2_name = fields.Char(related='group_l2_id.name', readonly=True)
    selected = fields.Boolean(string='Add', default=False)
    already_on_forecast = fields.Boolean(string='Already Added', readonly=True)

