# -*- coding: utf-8 -*-
# Split from erp_service_dashboard.py so scope helpers always register on the model
# even if the main file is cached, merged oddly, or partially synced on disk.
from odoo import models


class ErpServiceDashboardScope(models.TransientModel):
    _inherit = "erp.service.dashboard"

    def _selected_user_ids(self):
        self.ensure_one()
        # Print Pending Task popup: its users ([] = all users).
        print_ids = self.env.context.get("erp_print_user_ids")
        if print_ids is not None:
            if print_ids:
                return list(print_ids)
            return self.env["res.users"].search([("share", "=", False)]).ids
        if self.assigned_scope == "all":
            return self.env["res.users"].search([("share", "=", False)]).ids
        users = (self.assigned_user_ids or self.env.user).filtered(lambda u: not u.share)
        return users.ids

    def _selected_users(self):
        return self.env["res.users"].browse(self._selected_user_ids())
