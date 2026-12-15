# -*- coding: utf-8 -*-

import re



from odoo import api, fields, models, _

from odoo.exceptions import ValidationError



SYSTEM_PAGES = (

    ('salary', 'Salary', 10),

    ('utility', 'Utility — Water & Electricity', 20),

    ('tel', 'Telephone & Internet', 30),

    ('meta', 'Meta / Facebook Ads', 40),

    ('top5', 'Top 5 Ledgers', 50),

)





class TallyLedgerVerificationConfig(models.Model):

    _name = 'tally.ledger.verification.config'

    _description = 'Tally Ledger Verifications — saved pages and selections'

    _rec_name = 'user_id'



    user_id = fields.Many2one(

        'res.users',

        string='User',

        required=True,

        ondelete='cascade',

        index=True,

        default=lambda self: self.env.user,

    )

    page_ids = fields.One2many(

        'tally.ledger.verification.page',

        'config_id',

        string='Pages',

    )

    selection_ids = fields.One2many(

        'tally.ledger.verification.selection',

        'config_id',

        string='Add Ledgers',

    )

    custom_page_ids = fields.One2many(

        'tally.ledger.verification.page',

        'config_id',

        string='Custom Pages',

        domain=[('is_system', '=', False)],

    )



    _sql_constraints = [

        (

            'user_uniq',

            'unique(user_id)',

            'Each user can have only one verifications setup.',

        ),

    ]



    @api.model

    def get_for_current_user(self):

        config = self.search([('user_id', '=', self.env.user.id)], limit=1)

        if not config:

            config = self.create({'user_id': self.env.user.id})

        config._ensure_system_pages()

        return config



    def _ensure_system_pages(self):

        Page = self.env['tally.ledger.verification.page']

        for code, name, sequence in SYSTEM_PAGES:

            existing = Page.search([

                ('config_id', '=', self.id),

                ('code', '=', code),

            ], limit=1)

            if not existing:

                Page.create({

                    'config_id': self.id,

                    'code': code,

                    'name': name,

                    'sequence': sequence,

                    'is_system': True,

                })



    def _ensure_default_selections(self):
        """Ensure every system page has at least one row; seed preset ledgers per empty page."""
        self.ensure_one()
        self._ensure_system_pages()
        from odoo.addons.co_erp_tally.tally.wizard.tally_ledger_verification_wizard import (
            VERIFICATION_PRESETS,
        )

        wizard = self.env['tally.ledger.verification.wizard'].new({
            'report_id': self.env.context.get('verification_report_id'),
            'config_id': self.id,
        })
        companies = wizard._verification_company_ids()
        Account = self.env['account.account'].sudo()
        Selection = self.env['tally.ledger.verification.selection']
        preset_by_code = {preset['page_code']: preset for preset in VERIFICATION_PRESETS}

        for page in self.page_ids.filtered(lambda p: p.is_system).sorted('sequence'):
            if page.suppress_auto_seed:
                continue
            if page.code == 'top5':
                continue
            if self.selection_ids.filtered(lambda s: s.page_id == page):
                continue
            preset = preset_by_code.get(page.code)
            created = False
            if preset:
                provision_ids = wizard._account_ids_for_preset(companies, preset, 'payable')
                expense_ids = wizard._account_ids_for_preset(companies, preset, 'expense')
                provision_accs = Account.browse(provision_ids)
                expense_accs = Account.browse(expense_ids)
                default_provision = provision_accs[:1]
                seen_expense_names = set()
                for expense in expense_accs:
                    name = (expense.name or '').strip()
                    if not name or name in seen_expense_names:
                        continue
                    seen_expense_names.add(name)
                    Selection.create({
                        'config_id': self.id,
                        'page_id': page.id,
                        'page_name': page.name,
                        'expense_account_id': expense.id,
                        'provision_account_id': default_provision.id if default_provision else False,
                    })
                    created = True
                if not created and provision_accs:
                    for provision in provision_accs:
                        Selection.create({
                            'config_id': self.id,
                            'page_id': page.id,
                            'page_name': page.name,
                            'provision_account_id': provision.id,
                        })
                        created = True
            if not created:
                Selection.create({
                    'config_id': self.id,
                    'page_id': page.id,
                    'page_name': page.name,
                })



    @api.model

    def _slug_page_code(self, name):

        slug = re.sub(r'[^a-z0-9]+', '_', (name or 'page').lower()).strip('_')

        return 'custom_%s' % (slug or 'page')



    def _page_from_name(self, page_name):

        """Find system/custom page by name, or create custom page on the fly."""

        self.ensure_one()

        self._ensure_system_pages()

        Page = self.env['tally.ledger.verification.page']

        label = (page_name or '').strip()

        if not label:

            raise ValidationError(_('Type a page name (e.g. Salary, Utility, or your own).'))

        lowered = label.lower()

        for code, name, _sequence in SYSTEM_PAGES:

            if lowered in (code.lower(), name.lower()):

                page = Page.search([

                    ('config_id', '=', self.id),

                    ('code', '=', code),

                ], limit=1)

                if page:

                    return page

        page = Page.search([

            ('config_id', '=', self.id),

            ('name', '=ilike', label),

        ], limit=1)

        if page:

            return page

        return Page.create({

            'config_id': self.id,

            'name': label,

        })





class TallyLedgerVerificationPage(models.Model):

    _name = 'tally.ledger.verification.page'

    _description = 'Tally Verification Notebook Page'

    _order = 'sequence, id'



    config_id = fields.Many2one(

        'tally.ledger.verification.config',

        required=True,

        ondelete='cascade',

        index=True,

    )

    code = fields.Char(required=True, index=True)

    name = fields.Char(string='Page Name', required=True)

    sequence = fields.Integer(default=100)
    is_system = fields.Boolean(default=False)
    suppress_auto_seed = fields.Boolean(
        string='Skip Auto Seed',
        default=False,
        help='Set when user removes all ledger rows for this page — blocks automatic re-add.',
    )



    _sql_constraints = [

        (

            'config_code_uniq',

            'unique(config_id, code)',

            'Page code must be unique per user setup.',

        ),

    ]



    @api.model

    def create(self, vals):

        if not vals.get('config_id') and self.env.context.get('default_config_id'):

            vals['config_id'] = self.env.context.get('default_config_id')

        if not vals.get('code') and vals.get('name'):

            config = self.env['tally.ledger.verification.config'].browse(vals.get('config_id'))

            base = config._slug_page_code(vals['name']) if config else 'custom_page'

            code = base

            seq = 2

            while self.search_count([('config_id', '=', vals.get('config_id')), ('code', '=', code)]):

                code = '%s_%s' % (base, seq)

                seq += 1

            vals['code'] = code

        return super().create(vals)





class TallyLedgerVerificationSelection(models.Model):

    _name = 'tally.ledger.verification.selection'

    _description = 'Tally Verification Expense / Provision Selection'

    _order = 'page_id, sequence, id'



    config_id = fields.Many2one(

        'tally.ledger.verification.config',

        required=True,

        ondelete='cascade',

        index=True,

        default=lambda self: self.env.context.get('default_config_id'),

    )

    page_name = fields.Char(

        string='Page',

        help='Type Salary, Utility, Tel, Meta, or any new page name — created automatically.',

    )

    page_id = fields.Many2one(

        'tally.ledger.verification.page',

        string='Page',

        required=True,

        domain="[('config_id', '=', config_id)]",

        ondelete='cascade',

    )

    sequence = fields.Integer(default=10)

    expense_account_id = fields.Many2one(

        'account.account',

        string='Expenses',

        domain="[('deprecated', '=', False)]",

    )

    provision_account_id = fields.Many2one(

        'account.account',

        string='Provisions',

        domain="[('deprecated', '=', False)]",

    )



    @api.constrains('expense_account_id', 'provision_account_id')
    def _check_accounts(self):
        return

    @api.model

    def default_get(self, fields_list):

        res = super().default_get(fields_list)

        if 'page_name' in fields_list and not res.get('page_name'):

            res['page_name'] = 'Salary'

        return res



    @api.model

    def create(self, vals):

        if not vals.get('config_id') and self.env.context.get('default_config_id'):

            vals['config_id'] = self.env.context.get('default_config_id')

        if not vals.get('page_name') and not vals.get('page_id'):

            vals['page_name'] = self.env.context.get('default_page_name') or 'Salary'

        vals = self._sync_page_vals(vals)

        return super().create(vals)



    def write(self, vals):
        vals = dict(vals or {})
        if 'page_name' in vals and len(self) == 1 and self.page_id.is_system:
            label = (vals.get('page_name') or '').strip()
            if label:
                vals['page_id'] = self.page_id.id
                vals['page_name'] = label
                res = super().write(vals)
                if self.page_id.name != label:
                    self.page_id.write({'name': label})
                return res
        vals = self._sync_page_vals(vals)
        res = super().write(vals)
        for rec in self:
            if rec.page_id and rec.page_id.is_system and rec.page_name:
                label = rec.page_name.strip()
                if label and rec.page_id.name != label:
                    rec.page_id.write({'name': label})
        return res

    def unlink(self):
        touched = [(rec.config_id, rec.page_id) for rec in self]
        res = super().unlink()
        for config, page in touched:
            if not page or not config:
                continue
            remaining = config.selection_ids.filtered(lambda s: s.page_id == page)
            if not remaining:
                page.write({'suppress_auto_seed': True})
        return res

    @api.model
    def _sync_page_vals(self, vals):

        page_name = vals.get('page_name')

        if page_name is None:

            return vals

        vals = dict(vals)

        config_id = vals.get('config_id') or self.env.context.get('default_config_id')

        if not config_id:

            return vals

        config = self.env['tally.ledger.verification.config'].browse(config_id)

        page = config._page_from_name(page_name)

        vals['page_id'] = page.id

        vals['page_name'] = page.name

        return vals


