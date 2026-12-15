from odoo import api, models, fields, _


class BudgetCustomerLine(models.Model):
    _name = 'budget.customer.line'
    _description = 'Budget Customer Line'
    _order = 'sequence, id'

    _month_keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']

    mis_id = fields.Many2one('mis.budget', 'MIS Budget', ondelete='cascade')
    sequence = fields.Integer(string='Sequence', default=10)
    display_type = fields.Selection(
        [('line_section', 'Section')],
        default=False,
        string='Display Type',
    )
    name = fields.Char(string='Section')

    @api.depends('actual_cy_partner')
    def _get_opening(self):
        for rec in self:
            if rec.actual_cy_partner:
                invoices = self.env['account.move'].search([
                    ('partner_id', '=', rec.actual_cy_partner.id),
                    ('move_type', '=', 'out_invoice')
                ])
                rec.opening = sum([inv.amount_residual for inv in invoices]) if invoices else 0.0
            else:
                rec.opening = 0.0

    # Computed Fields for Partner Names
    actual_cy_partner = fields.Many2one('res.partner', 'Customer')
    actual_ly_partner_id = fields.Many2one('res.partner', 'Actual LY', domain=[('customer_rank', '>', 0)], compute='_set_partner')
    payment_cyp_partner = fields.Many2one('res.partner', 'Payment CYP', domain=[('customer_rank', '>', 0)], compute='_set_partner')
    budget_cy_partner = fields.Many2one('res.partner', 'Budget CY', domain=[('customer_rank', '>', 0)], compute='_set_partner')
    budget_ly_partner = fields.Many2one('res.partner', 'Budget LY', domain=[('customer_rank', '>', 0)], compute='_set_partner')
    opening = fields.Float('Opening', compute=_get_opening, digits=(16, 0))

    # Actual CY
    actual_cy_jan = fields.Float('JAN', digits=(16, 0))
    actual_cy_feb = fields.Float('FEB', digits=(16, 0))
    actual_cy_mar = fields.Float('MAR', digits=(16, 0))
    actual_cy_apr = fields.Float('APR', digits=(16, 0))
    actual_cy_may = fields.Float('MAY', digits=(16, 0))
    actual_cy_jun = fields.Float('JUN', digits=(16, 0))
    actual_cy_jul = fields.Float('JUL', digits=(16, 0))
    actual_cy_aug = fields.Float('AUG', digits=(16, 0))
    actual_cy_sep = fields.Float('SEP', digits=(16, 0))
    actual_cy_oct = fields.Float('OCT', digits=(16, 0))
    actual_cy_nov = fields.Float('NOV', digits=(16, 0))
    actual_cy_dec = fields.Float('DEC', digits=(16, 0))

    # Actual LY
    actual_ly_jan = fields.Float('JAN', digits=(16, 0))
    actual_ly_feb = fields.Float('FEB', digits=(16, 0))
    actual_ly_mar = fields.Float('MAR', digits=(16, 0))
    actual_ly_apr = fields.Float('APR', digits=(16, 0))
    actual_ly_may = fields.Float('MAY', digits=(16, 0))
    actual_ly_jun = fields.Float('JUN', digits=(16, 0))
    actual_ly_jul = fields.Float('JUL', digits=(16, 0))
    actual_ly_aug = fields.Float('AUG', digits=(16, 0))
    actual_ly_sep = fields.Float('SEP', digits=(16, 0))
    actual_ly_oct = fields.Float('OCT', digits=(16, 0))
    actual_ly_nov = fields.Float('NOV', digits=(16, 0))
    actual_ly_dec = fields.Float('DEC', digits=(16, 0))

    # Payment CYP
    payment_cyp_jan = fields.Float('JAN', digits=(16, 0))
    payment_cyp_feb = fields.Float('FEB', digits=(16, 0))
    payment_cyp_mar = fields.Float('MAR', digits=(16, 0))
    payment_cyp_apr = fields.Float('APR', digits=(16, 0))
    payment_cyp_may = fields.Float('MAY', digits=(16, 0))
    payment_cyp_jun = fields.Float('JUN', digits=(16, 0))
    payment_cyp_jul = fields.Float('JUL', digits=(16, 0))
    payment_cyp_aug = fields.Float('AUG', digits=(16, 0))
    payment_cyp_sep = fields.Float('SEP', digits=(16, 0))
    payment_cyp_oct = fields.Float('OCT', digits=(16, 0))
    payment_cyp_nov = fields.Float('NOV', digits=(16, 0))
    payment_cyp_dec = fields.Float('DEC', digits=(16, 0))

    # Budget CY
    budget_cy_jan = fields.Float('JAN', digits=(16, 0))
    budget_cy_feb = fields.Float('FEB', digits=(16, 0))
    budget_cy_mar = fields.Float('MAR', digits=(16, 0))
    budget_cy_apr = fields.Float('APR', digits=(16, 0))
    budget_cy_may = fields.Float('MAY', digits=(16, 0))
    budget_cy_jun = fields.Float('JUN', digits=(16, 0))
    budget_cy_jul = fields.Float('JUL', digits=(16, 0))
    budget_cy_aug = fields.Float('AUG', digits=(16, 0))
    budget_cy_sep = fields.Float('SEP', digits=(16, 0))
    budget_cy_oct = fields.Float('OCT', digits=(16, 0))
    budget_cy_nov = fields.Float('NOV', digits=(16, 0))
    budget_cy_dec = fields.Float('DEC', digits=(16, 0))

    # Budget LY
    budget_ly_jan = fields.Float('JAN', digits=(16, 0))
    budget_ly_feb = fields.Float('FEB', digits=(16, 0))
    budget_ly_mar = fields.Float('MAR', digits=(16, 0))
    budget_ly_apr = fields.Float('APR', digits=(16, 0))
    budget_ly_may = fields.Float('MAY', digits=(16, 0))
    budget_ly_jun = fields.Float('JUN', digits=(16, 0))
    budget_ly_jul = fields.Float('JUL', digits=(16, 0))
    budget_ly_aug = fields.Float('AUG', digits=(16, 0))
    budget_ly_sep = fields.Float('SEP', digits=(16, 0))
    budget_ly_oct = fields.Float('OCT', digits=(16, 0))
    budget_ly_nov = fields.Float('NOV', digits=(16, 0))
    budget_ly_dec = fields.Float('DEC', digits=(16, 0))

    # Total Fields
    actual_cy_total = fields.Float('Actual CY Total', compute='_compute_totals', store=True, compute_sudo=True, digits=(16, 0))
    actual_ly_total = fields.Float('Actual LY Total', compute='_compute_totals', store=True, compute_sudo=True, digits=(16, 0))
    payment_cyp_total = fields.Float('Payment CYP Total', compute='_compute_totals', store=True, compute_sudo=True, digits=(16, 0))
    budget_cy_total = fields.Float('Budget CY Total', compute='_compute_totals', store=True, compute_sudo=True, digits=(16, 0))
    budget_ly_total = fields.Float('Budget LY Total', compute='_compute_totals', store=True, compute_sudo=True, digits=(16, 0))
    actual_cy_ytd = fields.Float('YTD', compute='_compute_totals', compute_sudo=True, digits=(16, 0))
    actual_ly_ytd = fields.Float('YTD', compute='_compute_totals', compute_sudo=True, digits=(16, 0))
    payment_cyp_ytd = fields.Float('YTD', compute='_compute_totals', compute_sudo=True, digits=(16, 0))
    budget_cy_ytd = fields.Float('YTD', compute='_compute_totals', compute_sudo=True, digits=(16, 0))
    budget_ly_ytd = fields.Float('YTD', compute='_compute_totals', compute_sudo=True, digits=(16, 0))

    @api.depends('actual_cy_partner')
    def _set_partner(self):
        for rec in self:
            pid = rec.actual_cy_partner.id if rec.actual_cy_partner else False
            rec.actual_ly_partner_id = pid
            rec.payment_cyp_partner = pid
            rec.budget_cy_partner = pid
            rec.budget_ly_partner = pid

    @api.depends('actual_cy_jan', 'actual_cy_feb', 'actual_cy_mar', 'actual_cy_apr', 'actual_cy_may', 'actual_cy_jun',
                 'actual_cy_jul', 'actual_cy_aug', 'actual_cy_sep', 'actual_cy_oct', 'actual_cy_nov', 'actual_cy_dec',
                 'actual_ly_jan', 'actual_ly_feb', 'actual_ly_mar', 'actual_ly_apr', 'actual_ly_may', 'actual_ly_jun',
                 'actual_ly_jul', 'actual_ly_aug', 'actual_ly_sep', 'actual_ly_oct', 'actual_ly_nov', 'actual_ly_dec',
                 'payment_cyp_jan', 'payment_cyp_feb', 'payment_cyp_mar', 'payment_cyp_apr', 'payment_cyp_may', 'payment_cyp_jun',
                 'payment_cyp_jul', 'payment_cyp_aug', 'payment_cyp_sep', 'payment_cyp_oct', 'payment_cyp_nov', 'payment_cyp_dec',
                 'budget_cy_jan', 'budget_cy_feb', 'budget_cy_mar', 'budget_cy_apr', 'budget_cy_may', 'budget_cy_jun',
                 'budget_cy_jul', 'budget_cy_aug', 'budget_cy_sep', 'budget_cy_oct', 'budget_cy_nov', 'budget_cy_dec',
                 'budget_ly_jan', 'budget_ly_feb', 'budget_ly_mar', 'budget_ly_apr', 'budget_ly_may', 'budget_ly_jun',
                 'budget_ly_jul', 'budget_ly_aug', 'budget_ly_sep', 'budget_ly_oct', 'budget_ly_nov', 'budget_ly_dec')
    def _compute_totals(self):
        for rec in self:
            ytd_months = self._month_keys[:fields.Date.context_today(rec).month]
            rec.actual_cy_total = sum(getattr(rec, f'actual_cy_{m}') for m in self._month_keys)
            rec.actual_ly_total = sum(getattr(rec, f'actual_ly_{m}') for m in self._month_keys)
            rec.payment_cyp_total = sum(getattr(rec, f'payment_cyp_{m}') for m in self._month_keys)
            rec.budget_cy_total = sum(getattr(rec, f'budget_cy_{m}') for m in self._month_keys)
            rec.budget_ly_total = sum(getattr(rec, f'budget_ly_{m}') for m in self._month_keys)
            rec.actual_cy_ytd = sum(getattr(rec, f'actual_cy_{m}') for m in ytd_months)
            rec.actual_ly_ytd = sum(getattr(rec, f'actual_ly_{m}') for m in ytd_months)
            rec.payment_cyp_ytd = sum(getattr(rec, f'payment_cyp_{m}') for m in ytd_months)
            rec.budget_cy_ytd = sum(getattr(rec, f'budget_cy_{m}') for m in ytd_months)
            rec.budget_ly_ytd = sum(getattr(rec, f'budget_ly_{m}') for m in ytd_months)

