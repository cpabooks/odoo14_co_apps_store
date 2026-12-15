# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ErpServiceContractPaymentPlan(models.Model):
    _name = 'erp.service.contract'
    _inherit = ['erp.service.contract', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'service_contract_id',
        string='Payment Plan Lines',
    )


class ErpServiceContractLinePaymentPlan(models.Model):
    _name = 'erp.service.contract.line'
    _inherit = ['erp.service.contract.line', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'service_contract_line_id',
        string='Payment Plan Lines',
    )
    allocated_amount = fields.Monetary(
        string='Allocated',
        compute='_compute_payment_plan_allocated_totals',
        store=True,
        currency_field='currency_id',
    )
    pending_allocated_amount = fields.Monetary(
        string='Pending Allocated',
        compute='_compute_payment_plan_allocated_totals',
        store=True,
        currency_field='currency_id',
    )
    esd_paid_total = fields.Monetary(
        string='Paid',
        compute='_compute_payment_plan_allocated_totals',
        store=True,
        currency_field='currency_id',
    )
    esd_due_amount = fields.Monetary(
        string='Due',
        compute='_compute_payment_plan_allocated_totals',
        store=True,
        currency_field='currency_id',
    )

    @api.depends('amount', 'payment_plan_line_ids.esd_allocated_amount', 'payment_plan_line_ids.esd_paid_amount')
    def _compute_payment_plan_allocated_totals(self):
        for line in self:
            amount = line.amount or 0.0
            allocated = sum(line.payment_plan_line_ids.mapped('esd_allocated_amount'))
            paid = sum(line.payment_plan_line_ids.mapped('esd_paid_amount'))
            line.allocated_amount = allocated
            line.pending_allocated_amount = max(amount - allocated, 0.0)
            line.esd_paid_total = paid
            line.esd_due_amount = max(amount - paid, 0.0)
