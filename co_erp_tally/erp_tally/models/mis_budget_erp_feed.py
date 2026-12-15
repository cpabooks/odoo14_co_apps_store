# -*- coding: utf-8 -*-
"""Re-attach ERP feed actions after Tally's _name = 'mis.budget' replaces the model.

ERP Services defines mis.budget (stub) plus Feed Data / Load Task methods.
Tally also uses _name = 'mis.budget' (not _inherit), which Odoo treats as a new
base class and overwrites the registry entry — dropping those methods.
This glue class loads last (depends on both modules) and puts them back.
"""
from odoo.addons.co_erp_tally.erp_services.models.mis_budget_erp_feed import (
    MisBudgetErpFeed,
)


class MisBudgetErpFeedTally(MisBudgetErpFeed):
    _inherit = "mis.budget"
