# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class SaleOrderErpCreate(models.Model):
    _inherit = 'sale.order'

    def _cpabooks_erp_commercial_partner(self):
        self.ensure_one()
        partner = self.partner_id
        if not partner:
            return self.env['res.partner']
        return partner.commercial_partner_id or partner

    def _cpabooks_erp_order_date(self):
        self.ensure_one()
        if self.date_order:
            return fields.Datetime.context_timestamp(
                self, self.date_order,
            ).date()
        return fields.Date.context_today(self)

    def _cpabooks_erp_service_amount(self):
        self.ensure_one()
        if self.amount_total:
            return self.amount_total
        if self.esd_amount:
            return self.esd_amount
        return 0.0

    def _cpabooks_erp_base_context(self):
        """Shared defaults for ERP task / project / CPT popups from this quotation."""
        self.ensure_one()
        partner = self._cpabooks_erp_commercial_partner()
        order_date = self._cpabooks_erp_order_date()
        amount = self._cpabooks_erp_service_amount()
        scope = self.cpabooks_billing_scope_id
        ctx = {
            'default_cpabooks_sale_order_id': self.id,
            'default_company_id': self.company_id.id,
            'default_currency_id': self.currency_id.id,
            'cpabooks_sale_order_create': True,
        }
        if partner:
            ctx['default_partner_id'] = partner.id
        if scope:
            ctx['default_contract_scope_id'] = scope.id
            ctx['default_cpabooks_billing_scope_id'] = scope.id
        if self.opportunity_id:
            ctx['default_crm_lead_id'] = self.opportunity_id.id
            ctx['default_crm_id'] = self.opportunity_id.id
        if self.esd_payment_date:
            ctx['default_esd_payment_date'] = self.esd_payment_date
        if self.esd_amount:
            ctx['default_esd_amount'] = self.esd_amount
        ctx.update({
            'default_service_amount': amount,
            'default_amount': amount,
            'default_service_yearly_amount': amount,
            'default_contract_amount': amount,
            'default_invoice_value': amount,
            'default_contract_initiated_date': order_date,
            'default_contract_start_date': order_date,
            'default_date_start': order_date,
        })
        remarks = _('Quotation: %s') % (self.name or '')
        if self.client_order_ref:
            remarks = '%s | %s' % (remarks, self.client_order_ref)
        ctx['default_remarks'] = remarks
        return ctx

    def _cpabooks_erp_display_title(self):
        self.ensure_one()
        partner_name = self.partner_id.display_name if self.partner_id else _('Customer')
        if self.cpabooks_billing_scope_id:
            return '%s | %s' % (partner_name, self.cpabooks_billing_scope_id.name)
        return partner_name or self.name or _('Quotation')

    def action_cpabooks_erp_create_task(self):
        self.ensure_one()
        ctx = self._cpabooks_erp_base_context()
        ctx.update({
            'default_name': self._cpabooks_erp_display_title(),
            'default_project_id': self.project_id.id if self.project_id else False,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('L2 Create Task'),
            'res_model': 'project.task',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': ctx,
        }

    def action_cpabooks_erp_create_project(self):
        self.ensure_one()
        ctx = self._cpabooks_erp_base_context()
        ctx.update({
            'default_name': self._cpabooks_erp_display_title(),
            'default_user_id': self.user_id.id or self.env.user.id,
            'default_privacy_visibility': 'employees',
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Create Project'),
            'res_model': 'project.project',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': ctx,
        }

    def action_cpabooks_erp_create_cpt_register(self):
        self.ensure_one()
        ctx = self._cpabooks_erp_base_context()
        partner = self._cpabooks_erp_commercial_partner()
        ctx.update({
            'default_customer_id': partner.id if partner else False,
            'default_source_project_id': self.project_id.id if self.project_id else False,
            'form_view_initial_mode': 'edit',
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('L3 Create Contract'),
            'res_model': 'erp.service.contract',
            'view_mode': 'form',
            'views': [(self.env.ref('co_erp_tally.erp_service_contract_form_view').id, 'form')],
            'target': 'new',
            'context': ctx,
        }

    def action_cpabooks_erp_create_crm(self):
        self.ensure_one()
        ctx = self._cpabooks_erp_base_context()
        amount = self._cpabooks_erp_service_amount()
        ctx.update({
            'default_name': self._cpabooks_erp_display_title(),
            'default_type': 'opportunity',
            'default_expected_revenue': amount,
            'default_user_id': self.user_id.id or self.env.user.id,
            'default_date_deadline': self.esd_payment_date or self._cpabooks_erp_order_date(),
            'default_description': _('Quotation %s — %s') % (
                self.name or '',
                self.partner_id.display_name if self.partner_id else '',
            ),
        })
        if self.cpabooks_billing_scope_id:
            ctx['default_erp_service_scope_id'] = self.cpabooks_billing_scope_id.id
        if 'team_id' in self._fields and self.team_id:
            ctx['default_team_id'] = self.team_id.id
        erp_form = self.env.ref(
            'co_erp_tally.crm_lead_view_form_inherit_erp_service_cpt',
            raise_if_not_found=False,
        )
        views = [(erp_form.id, 'form')] if erp_form else [(False, 'form')]
        return {
            'type': 'ir.actions.act_window',
            'name': _('L1 Create CRM'),
            'res_model': 'crm.lead',
            'view_mode': 'form',
            'views': views,
            'target': 'new',
            'context': ctx,
        }


class CpabooksSaleOrderLinkMixin(models.AbstractModel):
    _name = 'cpabooks.sale.order.link.mixin'
    _description = 'Link back to originating sale quotation'

    cpabooks_sale_order_id = fields.Many2one(
        'sale.order',
        string='Quotation',
        index=True,
        copy=False,
        ondelete='set null',
    )


class ProjectProjectSaleOrderLink(models.Model):
    _name = 'project.project'
    _inherit = ['project.project', 'cpabooks.sale.order.link.mixin']


class ProjectTaskSaleOrderLink(models.Model):
    _name = 'project.task'
    _inherit = ['project.task', 'cpabooks.sale.order.link.mixin']


class ErpServiceContractSaleOrderLink(models.Model):
    _name = 'erp.service.contract'
    _inherit = ['erp.service.contract', 'cpabooks.sale.order.link.mixin']


class CrmLeadSaleOrderLink(models.Model):
    _name = 'crm.lead'
    _inherit = ['crm.lead', 'cpabooks.sale.order.link.mixin']

    @api.model_create_multi
    def create(self, vals_list):
        leads = super().create(vals_list)
        if not self.env.context.get('cpabooks_sale_order_create'):
            return leads
        for lead, vals in zip(leads, vals_list):
            order_id = vals.get('cpabooks_sale_order_id')
            if not order_id:
                continue
            order = self.env['sale.order'].browse(order_id)
            if order.exists() and not order.opportunity_id:
                order.write({'opportunity_id': lead.id})
        return leads
