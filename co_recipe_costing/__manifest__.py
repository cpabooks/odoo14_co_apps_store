# -*- coding: utf-8 -*-
{
    'name': 'Restaurant Recipe Costing',
    'summary': 'Restaurant recipe book and food cost: ingredient cost per dish, selling price and margin, theoretical consumption, actual vs theoretical variance and closing stock',
    'description': """
Recipe Book for restaurants on Odoo 19.

* Link each menu item to a sales product and store ingredients per portion.
* Compare budget food cost with the current recipe cost and margin.
* Build theoretical ingredient consumption from confirmed sales.
* Enter chef closing stock and see variance against theoretical use.
* Load sample recipes, then clone them into live recipes.

Keywords: recipe costing, food cost, restaurant, recipe book, menu costing, ingredients, kitchen, F&B, food and beverage, stock variance.
""",
    'version': '19.0.1.0.46',
    'category': 'Operations/Restaurant',
    'author': 'CPA Books',
    'website': 'https://www.cpabooks.co',
    'license': 'LGPL-3',
    'price': 0.0,
    'currency': 'USD',
    'support': 'info@cpabooks.org',
    'live_test_url': 'https://cpabooks.org/contactus?debug=1',
    'depends': [
        'base',
        'product',
        'sale_management',
        'stock',
        'purchase',
    ],
    'data': [
        'security/recipe_security.xml',
        'security/ir.model.access.csv',
        'views/recipe_views.xml',
        'views/product_recipe_views.xml',
        'views/consumption_views.xml',
        'views/dashboard_views.xml',
        'wizard/closing_stock_wizard_views.xml',
        'wizard/demo_wizard_views.xml',
        'views/menu.xml',
    ],
    'assets': {
        'web.assets_backend': [
            ('include', 'web._assets_jquery'),
            'co_recipe_costing/static/src/css/recipe_list.css',
            'co_recipe_costing/static/src/css/dashboard.css',
            'co_recipe_costing/static/src/css/key_results.css',
            'co_recipe_costing/static/src/js/legacy_compat.js',
            'co_recipe_costing/static/src/js/nav_toggle.js',
            'co_recipe_costing/static/src/js/dashboard.js',
            'co_recipe_costing/static/src/js/key_results.js',
            'co_recipe_costing/static/src/xml/dashboard.xml',
            'co_recipe_costing/static/src/xml/key_results.xml',
        ],
    },
    'images': [
        'static/description/costing_banner.jpg',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
