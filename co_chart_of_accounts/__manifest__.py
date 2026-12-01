# -*- coding: utf-8 -*-
{
    'name': 'IFRS Ledger Management',
    'summary': 'IFRS chart of accounts with type, group and ledger codes: automatic account code, COA reset, merge ledgers, delete unused accounts and opening balance',
    'description': """
CPA Books Chart of Accounts
===========================
IFRS-structured chart of accounts for Odoo 19 Accounting:
type / group / ledger coding, automatic ledger codes, COA reset and
regenerate wizards, merge and delete of unused ledgers, opening balance
entry, correspondent Dr/Cr ledgers and product COA codes.

Keywords: chart of accounts, COA, account code, account group, IFRS, ledger, opening balance, merge accounts, accounting setup, general ledger.
""",
    'author': 'CPA Books',
    'website': 'https://www.cpabooks.co',
    'support': 'info@cpabooks.org',
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.1',
    'license': 'LGPL-3',
    'price': 0.0,
    'currency': 'USD',
    'live_test_url': 'https://cpabooks.org/contactus?debug=1',
    'images': [
        'static/description/accounts_banner.jpg',
    ],
    'depends': [
        'base',
        'web',
        'mail',
        'product',
        'account',
        'purchase',
        'co_account_compat',
    ],
    'data': [
        'security/account_group_security.xml',
        'security/ir.model.access.csv',
        'data/data.xml',
        'data/disable_legacy_coa_views.xml',
        'data/initialize_coa_code_digits.xml',
        'views/coa_legacy/coa_create.xml',
        'views/coa_legacy/inherit_account_account.xml',
        'views/coa_bulk_actions_wizard.xml',
        'views/coa_legacy/account_account.xml',
        'views/coa_legacy/chart_of_account_list.xml',
        'views/coa_legacy/productTemplate.xml',
        'views/templates.xml',
        'views/coa_ifrs_coding_wizard.xml',
        'views/account_account_views.xml',
        'views/account_correspondent.xml',
        'views/coa_setup_file_views.xml',
        'views/account_account_search_views.xml',
        'views/account_opening_balance_views.xml',
        'views/product_with_analytic_acc_config.xml',
        'views/account_move.xml',
        'views/res_config_settings_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}
