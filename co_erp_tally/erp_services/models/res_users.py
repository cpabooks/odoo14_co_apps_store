# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    available_est_time_monthly = fields.Float(
        related="partner_id.available_est_time_monthly",
        string="Available Est Time. Monthly",
        digits=(16, 1),
        readonly=False,
    )

    def _erp_services_grant_manager_to_internal_users(self):
        manager_group = self.env.ref("co_erp_tally.group_erp_service_manager", raise_if_not_found=False)
        if not manager_group:
            return
        users = self.with_context(active_test=False).search([("share", "=", False)])
        manager_group.write({"users": [(4, user.id) for user in users]})

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        manager_group = self.env.ref("co_erp_tally.group_erp_service_manager", raise_if_not_found=False)
        if manager_group:
            internal_users = users.filtered(lambda user: not user.share)
            if internal_users:
                manager_group.write({"users": [(4, user.id) for user in internal_users]})
        return users
