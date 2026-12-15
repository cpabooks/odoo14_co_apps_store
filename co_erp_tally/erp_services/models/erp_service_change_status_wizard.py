# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceChangeStatusWizard(models.TransientModel):
    _name = "erp.service.change.status.wizard"
    _description = "Change CPT Cont. Register Status"

    contract_ids = fields.Many2many("erp.service.contract", string="CPT Cont. Register", required=True)
    contract_count = fields.Integer(string="Selected", compute="_compute_contract_count")
    current_status_summary = fields.Char(string="Current statuses", compute="_compute_current_status_summary")
    contract_status = fields.Selection(
        selection="_selection_contract_status",
        string="New status",
        required=True,
    )

    @api.model
    def _selection_contract_status(self):
        return self.env["erp.service.contract"].fields_get(["contract_status"])["contract_status"]["selection"]

    @api.depends("contract_ids")
    def _compute_contract_count(self):
        for wizard in self:
            wizard.contract_count = len(wizard.contract_ids)

    @api.depends("contract_ids", "contract_ids.contract_status")
    def _compute_current_status_summary(self):
        Contract = self.env["erp.service.contract"]
        labels = dict(Contract.fields_get(["contract_status"])["contract_status"]["selection"])
        for wizard in self:
            if not wizard.contract_ids:
                wizard.current_status_summary = False
                continue
            counts = {}
            for contract in wizard.contract_ids:
                key = contract.contract_status or "draft"
                counts[key] = counts.get(key, 0) + 1
            wizard.current_status_summary = ", ".join(
                "%s (%s)" % (labels.get(key, key), count)
                for key, count in sorted(counts.items(), key=lambda item: labels.get(item[0], item[0]))
            )

    def action_apply(self):
        self.ensure_one()
        if not self.contract_ids:
            raise UserError(_("No CPT Cont. Register records selected."))
        if not self.contract_status:
            raise UserError(_("Select a status first."))
        self.contract_ids.with_context(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
        ).write({"contract_status": self.contract_status})
        return {"type": "ir.actions.act_window_close"}
