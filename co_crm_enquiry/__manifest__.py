# -*- coding: utf-8 -*-
{
    'name': 'CRM Enquiry Manager',
    'summary': 'CRM lead number and opportunity sequence, enquiry (inquiry) tracking, '
               'next action follow-up, consultant and client details, project link',
    'description': """
CRM Enquiry Manager
===================
Number, follow up and link every CRM enquiry in Odoo 19:

* Lead number sequence: an automatic enquiry number on every lead and
  opportunity, for example ENQ/2026/00001, restarting each year.
  Existing leads are numbered at install.
* Lead follow-up: next action, next action date, last action, summary note
  and a "Next Action Due" filter.
* Customer reference (RFQ number) and enquiry date.
* Consultant company and client company with address, filled in from the contact.
* Link from the lead to its project, and the CRM amount on the project.
* Enquiry number on the quotation and sales order.

Depends on standard Odoo apps only: CRM, Sales and Project.
    """,
    'version': '19.0.1.0.0',
    'category': 'Sales/CRM',
    'author': 'CPA Books',
    'website': 'https://www.cpabooks.co',
    'support': 'info@cpabooks.org',
    'license': 'LGPL-3',
    'price': 0.00,
    'currency': 'USD',
    'images': ['static/description/crm_enquiry_banner.jpg'],
    'live_test_url': 'https://cpabooks.org/contactus?debug=1',
    'depends': [
        'crm',
        'sale_crm',
        'project',
    ],
    'data': [
        'data/ir_sequence_data.xml',
        'views/crm_lead_views.xml',
        'views/project_project_views.xml',
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'post_init_hook': 'post_init_hook',
}
