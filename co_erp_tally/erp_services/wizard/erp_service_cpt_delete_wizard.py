# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class ErpServiceCptDeleteWizard(models.TransientModel):
    _name = "erp.service.cpt.delete.wizard"
    _description = "Delete CPT — also delete tasks?"

    contract_ids = fields.Many2many("erp.service.contract", string="CPT Registers")
    forecast_id = fields.Many2one("erp.forecast", string="Forecast")
    task_count = fields.Integer(compute="_compute_task_count")

    @api.depends("contract_ids", "contract_ids.task_ids")
    def _compute_task_count(self):
        for wizard in self:
            wizard.task_count = len(wizard.contract_ids.mapped("task_ids"))

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if self.env.context.get("active_model") == "erp.service.contract":
            ids = self.env.context.get("active_ids") or []
            if not ids and self.env.context.get("active_id"):
                ids = [self.env.context["active_id"]]
            if ids:
                res["contract_ids"] = [(6, 0, ids)]
        return res

    def _omit_from_forecast(self, also_tasks=False):
        self.ensure_one()
        forecast = self.forecast_id
        if not forecast or not self.contract_ids:
            return
        omit = [(4, cid) for cid in self.contract_ids.ids]
        vals = {"income_omitted_contract_ids": omit}
        if also_tasks:
            tasks = self.contract_ids.mapped("task_ids")
            if tasks:
                vals["income_omitted_task_ids"] = [(4, tid) for tid in tasks.ids]
        forecast.write(vals)
        lines = self.env["erp.forecast.line"].search([
            ("forecast_id", "=", forecast.id),
            ("contract_id", "in", self.contract_ids.ids),
        ])
        if lines:
            lines.with_context(skip_forecast_spt_omit=True).unlink()
        forecast._refresh_income_grouping()

    def action_delete_cpt_only(self):
        self.ensure_one()
        self._omit_from_forecast(also_tasks=False)
        self.contract_ids.with_context(skip_cpt_delete_wizard=True).unlink()
        return {"type": "ir.actions.act_window_close"}

    def action_delete_cpt_and_tasks(self):
        self.ensure_one()
        self._omit_from_forecast(also_tasks=True)
        tasks = self.contract_ids.mapped("task_ids")
        if tasks:
            tasks.with_context(skip_forecast_line_sync=True).unlink()
        self.contract_ids.with_context(skip_cpt_delete_wizard=True).unlink()
        return {"type": "ir.actions.act_window_close"}
