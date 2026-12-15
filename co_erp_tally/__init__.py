# -*- coding: utf-8 -*-
from . import activity
from . import project_extend
from . import sequences
from . import erp_services
from . import tally
from . import erp_tally


def pre_init_hook(cr):
    erp_services.pre_init_hook(cr)
    tally.pre_init_hook(cr)


def post_init_hook(cr, registry):
    from odoo import api, SUPERUSER_ID
    api.Environment(cr, SUPERUSER_ID, {})['project.task.type'].init()
    project_extend.post_init_hook(cr, registry)
    erp_services.post_init_hook(cr, registry)
    tally.post_init_hook(cr, registry)
