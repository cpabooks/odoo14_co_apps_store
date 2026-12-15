# -*- coding: utf-8 -*-
from odoo import api, fields, models


class AccountAccount(models.Model):
    _inherit = 'account.account'

    # Used by Budget forecast ledger picker / tree. Map to CoA group so
    # erp_services can load without co_erp_tally.
    forecast_group_l1_id = fields.Many2one(
        'account.group',
        related='group_id',
        readonly=True,
    )
    forecast_group_l2_id = fields.Many2one(
        'account.group',
        related='group_id.parent_id',
        readonly=True,
    )
    forecast_group_l1_name = fields.Char(
        related='group_id.name',
        readonly=True,
    )
    forecast_group_l2_name = fields.Char(
        related='group_id.parent_id.name',
        readonly=True,
    )

    @api.model
    def _forecast_ledger_domain(self, kind):
        kind = (kind or '').strip().lower()
        if kind == 'income':
            return [('internal_group', '=', 'income')]
        return [('internal_group', '=', 'expense')]

    @api.model
    def _forecast_ledger_order(self):
        return 'group_id, code'
