# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools.sql import column_exists, create_column


class ErpDocumentPaymentPlanLinePaid(models.Model):
    """Dedicated inherit so esd_paid_amount registers even on partial server deploys."""

    _inherit = 'erp.document.payment.plan.line'

    esd_paid_amount = fields.Float(string='Paid', default=0.0)
    forecast_board_settled = fields.Boolean(
        string='Forecast Board Settled',
        default=False,
        index=True,
        help='Set when Payment done is used on the forecast board. '
             'The Paid column alone does not remove an L1 row.',
    )
    is_open_plan = fields.Boolean(
        string='Open Plan',
        compute='_compute_is_open_plan',
        store=True,
        index=True,
        help='False when Paid covers ESD Amount — hide from Cont. Order Payment Plan.',
    )

    @api.depends('esd_amount', 'esd_paid_amount')
    def _compute_is_open_plan(self):
        for line in self:
            amount = line.esd_amount or 0.0
            paid = line.esd_paid_amount or 0.0
            # New / empty lines stay visible; fully paid lines are hidden.
            line.is_open_plan = amount <= 0.004 or paid + 0.004 < amount

    @api.model
    def _clear_false_default_paid_on_cpt_orders(self):
        """Wipe Paid that was wrongly copied from ESD on unpaid Cont. Orders."""
        self.env.cr.execute(
            """
            UPDATE erp_document_payment_plan_line AS l
               SET esd_paid_amount = 0,
                   forecast_board_settled = FALSE
              FROM erp_service_contract_line AS cl
         LEFT JOIN account_move AS m ON m.id = cl.invoice_id
             WHERE l.service_contract_line_id = cl.id
               AND COALESCE(l.esd_paid_amount, 0) > 0
               AND abs(COALESCE(l.esd_paid_amount, 0) - COALESCE(l.esd_amount, 0)) < 0.01
               AND (
                    cl.invoice_id IS NULL
                    OR COALESCE(m.payment_state, '') NOT IN ('paid', 'in_payment')
                    OR COALESCE(cl.payment_amount, 0) < 0.01
               )
            """
        )
        return self.env.cr.rowcount

    def _auto_init(self):
        res = super()._auto_init()
        if not column_exists(self.env.cr, self._table, 'forecast_board_settled'):
            create_column(self.env.cr, self._table, 'forecast_board_settled', 'boolean')
        if not column_exists(self.env.cr, self._table, 'is_open_plan'):
            create_column(self.env.cr, self._table, 'is_open_plan', 'boolean')
        return res
