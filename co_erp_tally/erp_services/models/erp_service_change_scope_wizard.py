# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceChangeScopeWizard(models.TransientModel):
    _name = "erp.service.change.scope.wizard"
    _description = "Change CPT Cont. Register Scope"

    contract_ids = fields.Many2many("erp.service.contract", string="CPT Cont. Register", required=True)
    contract_count = fields.Integer(string="Selected", compute="_compute_contract_count")
    scope_id = fields.Many2one("erp.service.contract.scope", string="New Scope", required=True)
    update_tasks = fields.Boolean(string="Update linked tasks", default=True)
    update_profile_contracts = fields.Boolean(string="Update profile contract lines", default=True)

    @api.depends("contract_ids")
    def _compute_contract_count(self):
        for wizard in self:
            wizard.contract_count = len(wizard.contract_ids)

    def action_apply(self):
        self.ensure_one()
        if not self.contract_ids:
            raise UserError(_("No CPT Cont. Register records selected."))
        if not self.scope_id:
            raise UserError(_("Select a scope first."))
        ctx = dict(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
        )
        for contract in self.contract_ids:
            contract.with_context(**ctx).write({"contract_scope_id": self.scope_id.id})
            if self.update_tasks and contract.all_task_ids:
                contract.all_task_ids.with_context(**ctx).write({"contract_scope_id": self.scope_id.id})
            if self.update_profile_contracts and contract.contract_ids:
                contract.contract_ids.with_context(**ctx).write({"scope_id": self.scope_id.id})
        return {"type": "ir.actions.act_window_close"}
