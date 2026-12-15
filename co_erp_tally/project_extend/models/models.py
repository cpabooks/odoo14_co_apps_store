# -*- coding: utf-8 -*-

# from odoo import models, fields, api


# class co_erp_tally(models.Model):
#     _name = 'co_erp_tally.co_erp_tally'
#     _description = 'co_erp_tally.co_erp_tally'

#     name = fields.Char()
#     value = fields.Integer()
#     value2 = fields.Float(compute="_value_pc", store=True)
#     description = fields.Text()
#
#     @api.depends('value')
#     def _value_pc(self):
#         for record in self:
#             record.value2 = float(record.value) / 100
