# -*- coding: utf-8 -*-
"""Minimal mis.budget owned by ERP Services.

The budget package extends this same model with the real fields and views.
"""
from odoo import fields, models


class MisBudgetStub(models.Model):
    _name = "mis.budget"
    _description = "MIS Budget"
    _order = "id desc"

    name = fields.Char(string="Name")
