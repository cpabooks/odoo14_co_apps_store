# -*- coding: utf-8 -*-
"""Done date of an activity (Abdus 2026-12-10).

Print Pending Task used write_date as the done date. A module upgrade rewrites
write_date on many old done activities, so they showed in Today Done.
erp_done_on is set once, when the activity becomes done.
"""
from odoo import api, fields, models


class MailActivityDoneOn(models.Model):
    _inherit = "mail.activity"

    erp_done_on = fields.Datetime(string="Done On", copy=False, index=True, readonly=True)

    def write(self, vals):
        if "state" not in vals:
            return super().write(vals)
        if vals.get("state") == "done":
            fresh = self.filtered(lambda a: a.state != "done" or not a.erp_done_on)
            res = super().write(vals)
            if fresh:
                super(MailActivityDoneOn, fresh).write({"erp_done_on": fields.Datetime.now()})
            return res
        vals = dict(vals, erp_done_on=False)
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("state") == "done" and not vals.get("erp_done_on"):
                vals["erp_done_on"] = fields.Datetime.now()
        return super().create(vals_list)
