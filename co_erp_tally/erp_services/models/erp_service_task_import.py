# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class ErpServiceTaskImportWizard(models.TransientModel):
    _name = "erp.service.task.import.wizard"
    _description = "Attach Existing Project Tasks To Contract"

    contract_id = fields.Many2one("erp.service.contract", required=True, readonly=True)
    project_id = fields.Many2one("project.project", required=True, string="Existing Project")
    task_ids = fields.Many2many("project.task", string="Project Tasks")

    def action_import_tasks(self):
        self.ensure_one()
        if not self.task_ids:
            raise UserError(_("Select at least one task to attach."))

        contract = self.contract_id.sudo()
        project = self.project_id.sudo()
        partner = project.partner_id.commercial_partner_id or project.partner_id
        update_vals = {
            "project_link_ids": [(4, project.id)],
        }
        if partner:
            update_vals["customer_id"] = partner.id
        contract.write(update_vals)

        for task in self.task_ids.sudo():
            vals = {
                "service_contract_id": contract.id,
                "service_profile_contract_id": project.service_profile_contract_id.id,
                "partner_id": contract.customer_id.id or partner.id if partner else False,
            }
            if not task.project_id:
                vals["project_id"] = project.id
            task.write(vals)

        contract._sync_contract_financials()
        return {"type": "ir.actions.act_window_close"}
