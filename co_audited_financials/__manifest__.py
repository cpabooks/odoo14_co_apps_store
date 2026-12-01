# -*- coding: utf-8 -*-
{
    'name': 'Financial Audit Reports',
    'summary': 'Audited financial statements from the trial balance: IFRS profit and loss, balance sheet, cash flow, changes in equity, PPE schedule, notes and year-end audit pack',
    'description': """
CPABooks Audited Financials (AFG)
=================================
From trial balance to the full pack: Profit or Loss, Financial Position,
Equity, Cash Flow, PPE schedule, notes and UAE Corporate Tax.

Keywords: audited financial statements, IFRS financial reports, balance sheet, profit and loss, cash flow statement, statement of financial position, changes in equity, trial balance, year-end closing, audit report, UAE corporate tax.
""",
    'version': '19.0.1.0.267',
    'category': 'Accounting',
    'author': 'CPA Books',
    'website': 'https://www.cpabooks.co',
    'support': 'info@cpabooks.org',
    'price': 0.0,
    'currency': 'USD',
    'live_test_url': 'https://cpabooks.org/contactus?debug=1',
    'images': [
        'static/description/financials_banner.jpg',
    ],
    'license': 'LGPL-3',
    'depends': [
        'account',
        'co_account_compat',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/audited_financial_security.xml',
        'data/multico_client_actions.xml',
        'views/audited_financials_views.xml',
        'views/account_account_views.xml',
        'views/audited_financial_ledger_merge_views.xml',
        'views/audited_financial_l1_print_wizard_views.xml',
        'views/audited_financial_print_setup_wizard_views.xml',
        'views/afg_journal_items_views.xml',
        'views/audited_financial_iso_coa_wizard_views.xml',
        'views/res_company_views.xml',
        'report/afg_audit_report.xml',
        'data/menu_cleanup_legacy_statements.xml',
    ],
    'assets': {
        'web.assets_backend': [
            ('include', 'web._assets_jquery'),
            'co_audited_financials/static/src/css/audited_financials_dashboard.css',
            'co_audited_financials/static/src/css/audited_financial_app_shell.css',
            'co_audited_financials/static/src/css/afg_map_list.css',
            'co_audited_financials/static/src/xml/audited_financials_dashboard.xml',
            'co_audited_financials/static/src/js/audited_financials_dashboard.js',
            'co_audited_financials/static/src/js/afg_map_list.js',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
    'pre_init_hook': 'pre_init_hook',
    'post_init_hook': 'post_init_hook',
}
