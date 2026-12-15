# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class ErpServiceProjectAllocationWizard(models.TransientModel):
    _name = "erp.service.project.allocation.wizard"
    _description = "Allocate Project Under Contract"

    profile_id = fields.Many2one("erp.service.contract", string="Profile", required=True, readonly=True)
    contract_id = fields.Many2one(
        "erp.service.profile.contract",
        string="Contract",
        domain="[('profile_id', '=', profile_id)]",
    )
    create_new_contract = fields.Boolean(string="Create New Contract")
    new_contract_name = fields.Char(string="Contract Name")
    scope_id = fields.Many2one("erp.service.contract.scope", string="Scope Name")

    def action_confirm(self):
        self.ensure_one()
        contract = self.contract_id
        if self.create_new_contract:
            if not self.new_contract_name and not self.scope_id:
                raise UserError(_("Enter a contract name or choose a scope to create a contract."))
            vals = {
                "profile_id": self.profile_id.id,
                "scope_id": self.scope_id.id,
                "customer_id": self.profile_id.customer_id.id,
                "crm_lead_id": self.profile_id.crm_lead_id.id,
            }
            if self.new_contract_name:
                vals["name"] = self.new_contract_name
            contract = self.env["erp.service.profile.contract"].create(vals)
        if not contract:
            raise UserError(_("Select an existing contract or create a new one."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Project"),
            "res_model": "project.project",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_service_contract_id": self.profile_id.id,
                "default_service_profile_contract_id": contract.id,
                "default_partner_id": self.profile_id.customer_id.id,
                "default_name": contract.name or self.profile_id.name,
            },
        }
