# -*- coding: utf-8 -*-
from odoo import models


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def _synchronize_from_moves(self, changed_fields):
        if self._context.get('cpabooks_aml_merge_super_power'):
            return
        return super()._synchronize_from_moves(changed_fields)
