# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ErpPendingPrintWizard(models.TransientModel):
    """Print Pending Task popup: pick the date (Today / Yesterday sections follow it) and the users."""

    _name = "erp.pending.print.wizard"
    _description = "Print Pending Task"

    dashboard_id = fields.Many2one("erp.service.dashboard", required=True, ondelete="cascade")
    print_date = fields.Date(string="Date", required=True, default=fields.Date.context_today)
    user_ids = fields.Many2many(
        "res.users", string="Users", domain=[("share", "=", False)],
        help="Leave empty for all users.")

    def action_print(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": "/erp_services/dashboard/%s/pending_print?design=p1&date=%s&users=%s" % (
                self.dashboard_id.id,
                fields.Date.to_string(self.print_date),
                ",".join(str(uid) for uid in self.user_ids.ids) or "all",
            ),
            "target": "new",
        }
