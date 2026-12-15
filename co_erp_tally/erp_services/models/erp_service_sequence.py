# -*- coding: utf-8 -*-
from odoo import fields, models


class IrSequence(models.Model):
    _inherit = "ir.sequence"

    sequence_for = fields.Selection(selection_add=[("project_center", "Project Center"), ("cpt_contract_order", "CPT Contract Order")])
