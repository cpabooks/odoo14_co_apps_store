# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api


def post_init_hook(cr, registry):
    """Number the leads that existed before this app was installed.

    Odoo fills new columns with the field defaults, so the enquiry date and the
    next action date of these leads are corrected here as well.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    leads = env['crm.lead'].with_context(active_test=False, tracking_disable=True).search(
        [('enquiry_number', 'in', (False, 'New'))], order='id')
    for lead in leads:
        created = lead.create_date.date()
        lead.write({
            'enquiry_number': lead._next_enquiry_number(
                company_id=lead.company_id.id, sequence_date=created),
            'crm_date': created,
            'next_action_date': False,
        })
