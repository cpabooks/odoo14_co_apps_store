# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceCrmResetClosingDateWizard(models.TransientModel):
    _name = "erp.service.crm.reset.closing.date.wizard"
    _description = "Reset CRM Expected Closing Date"

    closing_date = fields.Date(
        string="Closing Date",
        required=True,
        default=lambda self: fields.Date.context_today(self),
    )
    lead_count = fields.Integer(string="Opportunities", readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if not fields_list or "lead_count" in fields_list:
            res["lead_count"] = len(self._get_target_leads_from_context())
        return res

    @api.model
    def _get_target_leads_from_context(self):
        Lead = self.env["crm.lead"]
        ctx = self.env.context
        if ctx.get("active_model") == "crm.lead" and ctx.get("active_ids"):
            return Lead.browse(ctx["active_ids"]).exists()
        domain = list(ctx.get("active_domain") or [])
        if domain:
            return Lead.search(domain)
        return Lead.search([("type", "=", "opportunity")])

    def _get_target_leads(self):
        self.ensure_one()
        return self._get_target_leads_from_context()

    def action_apply(self):
        self.ensure_one()
        leads = self._get_target_leads()
        if not leads:
            raise UserError(_("No opportunities found to update."))
        leads._reset_closing_dates(self.closing_date)
        return {"type": "ir.actions.client", "tag": "reload"}
