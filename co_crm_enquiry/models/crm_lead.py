# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models

NEW = 'New'
ADDRESS_FIELDS = ('street', 'street2', 'city', 'state_id', 'zip', 'country_id', 'website')


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    enquiry_number = fields.Char(
        string='Enquiry Number', copy=False, index=True, default=NEW, tracking=True)
    can_edit_enquiry_number = fields.Boolean(compute='_compute_can_edit_enquiry_number')
    customer_ref = fields.Char(string='Customer Ref.')
    crm_date = fields.Date(
        string='Enquiry Date', default=fields.Date.context_today, copy=False)
    project_id = fields.Many2one('project.project', string='Project', index=True)

    # Follow-up
    next_action = fields.Char(string='Next Action', tracking=True)
    next_action_date = fields.Date(
        string='Next Action Date', tracking=True, copy=False,
        default=lambda self: fields.Date.context_today(self) + timedelta(days=7))
    last_action = fields.Char(string='Last Action Done', tracking=True)
    summary_note = fields.Text(string='Summary Note', tracking=True)

    # Consultant company
    consultant_company_name = fields.Many2one('res.partner', string='Consultant Company')
    consultant_street = fields.Char(string='Consultant Street')
    consultant_street2 = fields.Char(string='Consultant Street 2')
    consultant_city = fields.Char(string='Consultant City')
    consultant_state_id = fields.Many2one('res.country.state', string='Consultant State')
    consultant_zip = fields.Char(string='Consultant Zip')
    consultant_country_id = fields.Many2one('res.country', string='Consultant Country')
    consultant_website = fields.Char(string='Consultant Website')
    consultant_lang_id = fields.Many2one('res.lang', string='Consultant Language')

    # Client company
    client_company_name = fields.Many2one('res.partner', string='Client Company')
    client_street = fields.Char(string='Client Street')
    client_street2 = fields.Char(string='Client Street 2')
    client_city = fields.Char(string='Client City')
    client_state_id = fields.Many2one('res.country.state', string='Client State')
    client_zip = fields.Char(string='Client Zip')
    client_country_id = fields.Many2one('res.country', string='Client Country')
    client_website = fields.Char(string='Client Website')
    client_lang_id = fields.Many2one('res.lang', string='Client Language')

    @api.depends_context('uid')
    def _compute_can_edit_enquiry_number(self):
        allowed = self.env.user.has_group('sales_team.group_sale_manager')
        for lead in self:
            lead.can_edit_enquiry_number = allowed

    def _fill_company_details(self, prefix):
        """Copy the address, website and language of the chosen company."""
        partner = self[prefix + '_company_name']
        for name in ADDRESS_FIELDS:
            self['%s_%s' % (prefix, name)] = partner[name]
        self[prefix + '_lang_id'] = (
            self.env['res.lang']._lang_get(partner.lang) if partner.lang else False)

    @api.onchange('consultant_company_name')
    def _onchange_consultant_company_name(self):
        self._fill_company_details('consultant')

    @api.onchange('client_company_name')
    def _onchange_client_company_name(self):
        self._fill_company_details('client')

    @api.model
    def _next_enquiry_number(self, company_id=False, sequence_date=None):
        company = self.env['res.company'].browse(company_id) if company_id else self.env.company
        return self.env['ir.sequence'].with_company(company).next_by_code(
            'cpabooks.crm.enquiry', sequence_date=sequence_date) or NEW

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('enquiry_number', NEW) in (False, '', NEW):
                vals['enquiry_number'] = self._next_enquiry_number(vals.get('company_id'))
        return super().create(vals_list)
