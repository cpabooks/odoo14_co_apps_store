# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    crm_lead_ids = fields.One2many(
        'crm.lead', 'project_id', string='CRM Leads', groups='sales_team.group_sale_salesman')
    crm_amount = fields.Monetary(
        string='CRM Amount', compute='_compute_crm_amount', compute_sudo=True,
        currency_field='currency_id', groups='sales_team.group_sale_salesman',
        help='Total expected revenue of the active leads linked to this project.')

    @api.depends('crm_lead_ids.expected_revenue', 'crm_lead_ids.active')
    def _compute_crm_amount(self):
        for project in self:
            project.crm_amount = sum(
                project.crm_lead_ids.filtered('active').mapped('expected_revenue'))
