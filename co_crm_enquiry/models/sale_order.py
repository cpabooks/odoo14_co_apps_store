# -*- coding: utf-8 -*-
from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    enquiry_number = fields.Char(
        related='opportunity_id.enquiry_number', string='Enquiry Number')
