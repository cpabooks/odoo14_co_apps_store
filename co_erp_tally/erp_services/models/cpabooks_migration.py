# -*- coding: utf-8 -*-
from odoo import api, models


class CpabooksMigrationHelper(models.AbstractModel):
    """One-time data migrations — avoid re-running heavy jobs on every module upgrade."""

    _name = 'cpabooks.migration.helper'
    _description = 'CPABooks migration helper'

    @api.model
    def _cpabooks_migration_done(self, key):
        return bool(self.env['ir.config_parameter'].sudo().get_param(key))

    @api.model
    def _cpabooks_mark_migration_done(self, key):
        self.env['ir.config_parameter'].sudo().set_param(key, '1')

    @api.model
    def _cpabooks_run_once(self, key, callback):
        if self._cpabooks_migration_done(key):
            return False
        callback()
        self._cpabooks_mark_migration_done(key)
        return True
