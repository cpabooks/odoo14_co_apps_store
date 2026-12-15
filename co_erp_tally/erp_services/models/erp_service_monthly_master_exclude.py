# -*- coding: utf-8 -*-
from odoo import fields, models

class CrmLead(models.Model):
    _inherit = "crm.lead"
    exclude_from_monthly_master = fields.Boolean("Exclude from Monthly Master", default=False)

class ProjectTask(models.Model):
    _inherit = "project.task"
    exclude_from_monthly_master = fields.Boolean("Exclude from Monthly Master", default=False)

class ErpServiceContractLine(models.Model):
    _inherit = "erp.service.contract.line"
    exclude_from_monthly_master = fields.Boolean("Exclude from Monthly Master", default=False)


class ErpServiceContract(models.Model):
    _inherit = "erp.service.contract"
    exclude_from_monthly_master = fields.Boolean("Exclude from Monthly Master", default=False)


class SaleOrder(models.Model):
    _inherit = "sale.order"
    exclude_from_monthly_master = fields.Boolean("Exclude from Monthly Master", default=False)

class AccountMove(models.Model):
    _inherit = "account.move"
    exclude_from_monthly_master = fields.Boolean("Exclude from Monthly Master", default=False)
