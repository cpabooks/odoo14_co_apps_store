# -*- coding: utf-8 -*-
import json
import logging
import re
import time
from calendar import monthrange
from collections import OrderedDict
from datetime import date as date_type
from difflib import SequenceMatcher

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

PERIOD_CYCLE = ('last_month', 'last_year', 'before_last_year')


class TallyLedgerReport(models.TransientModel):
    _name = 'tally.ledger.report'
    _description = 'Tally Ledger Vouchers'

    company_id = fields.Many2one(
        'res.company', required=True,
        default=lambda self: self.env.company,
    )
    companies_label = fields.Char(compute='_compute_companies_label')
    date_from = fields.Date(required=True)
    date_to = fields.Date(required=True)
    period_preset = fields.Selection(
        [
            ('last_month', 'Last Month'),
            ('last_year', 'Last Year'),
            ('before_last_year', 'Before last year'),
        ],
    )
    view_mode = fields.Selection(
        [('search', 'Search'), ('vouchers', 'Vouchers')],
        default='search', required=True,
    )
    target_type = fields.Selection(
        [('account', 'Ledger'), ('partner', 'Partner')],
    )
    account_id = fields.Many2one('account.account')
    partner_id = fields.Many2one('res.partner')
    master_target_type = fields.Selection(
        [('account', 'Ledger'), ('partner', 'Partner')],
    )
    master_account_id = fields.Many2one('account.account', string='Master Ledger')
    master_partner_id = fields.Many2one('res.partner', string='Master Partner')
    combo_account_ids = fields.Many2many(
        'account.account',
        'tally_ledger_report_combo_account_rel',
        'report_id',
        'account_id',
        string='Combo ledgers',
        copy=False,
        help='Add expense/payable/provision ledgers to cross-check against the vendor master.',
    )
    ca_exp_drill_account_ids = fields.Many2many(
        'account.account',
        'tally_ledger_report_ca_exp_drill_rel',
        'report_id',
        'account_id',
        string='CL vs. Exp drill ledgers',
        copy=False,
    )
    ca_exp_drill_metric = fields.Selection([
        ('ca_balance', 'CL Balance'),
        ('ca_credit', 'CL Credit'),
        ('ca_debit', 'CL Debit'),
        ('expense_amount', 'Exp Debit'),
    ], copy=False)
    voucher_fold = fields.Selection(
        [
            ('vouchers', 'Show Vouchers'),
            ('journal_items', 'Show Journal Items'),
            ('by_document', 'View by Document'),
            ('by_document_all', 'View by Document - All'),
            ('monthly', 'Fold Monthly'),
            ('yearly', 'Fold Yearly'),
            ('tables', 'Tables'),
            ('gl_view', 'GL View'),
        ],
        default='vouchers',
        required=True,
    )
    show_branch_wise = fields.Boolean(
        string='Show Branch Wise',
        default=False,
        help='Group vouchers and tables by company (branch).',
    )
    show_all_ledgers = fields.Boolean(
        string='Show all ledgers',
        default=False,
        help='When off (default): only expense, matching provision/prepaid/accrued, and vendor.',
    )
    ca_vs_exp_mode = fields.Boolean(
        string='CL vs. Exp',
        default=False,
        help='Compare Current Liability closing balances with similarly named '
             'Profit and Loss expense ledgers.',
    )
    no_bill_jv_considered = fields.Boolean(
        string='No bill JV considered',
        default=False,
        help='Set after Create JV has no bill is posted from this report.',
    )
    company_scope = fields.Char()
    report_html = fields.Html(string='Report', sanitize=False)

    def _auto_init(self):
        from odoo.tools.sql import column_exists, create_column, table_exists
        cr = self.env.cr
        for col in (
            'show_all_ledgers',
            'show_branch_wise',
            'ca_vs_exp_mode',
            'no_bill_jv_considered',
        ):
            if table_exists(cr, self._table) and not column_exists(cr, self._table, col):
                create_column(cr, self._table, col, 'bool')
        return super()._auto_init()

    _REBUILD_FIELDS = frozenset({
        'date_from', 'date_to', 'company_id', 'view_mode',
        'target_type', 'account_id', 'partner_id',
        'master_target_type', 'master_account_id', 'master_partner_id',
        'combo_account_ids', 'ca_exp_drill_account_ids', 'ca_exp_drill_metric',
        'voucher_fold', 'show_branch_wise', 'show_all_ledgers', 'no_bill_jv_considered',
        'ca_vs_exp_mode',
    })

    def _ledger_company_ids(self):
        user_ids = set(self.env.user.company_ids.ids)
        raw = self.env.context.get('allowed_company_ids')
        ctx_ids = []
        if isinstance(raw, str):
            ctx_ids = [int(x) for x in raw.split(',') if str(x).strip().isdigit()]
        elif isinstance(raw, (list, tuple)):
            ctx_ids = [int(x) for x in raw if x not in (None, False, '')]
        elif raw:
            ctx_ids = [int(raw)]
        ctx_ids = [cid for cid in ctx_ids if cid in user_ids]
        if ctx_ids:
            return ctx_ids
        active = self.env.company.id
        if active in user_ids:
            return [active]
        rec = self[:1]
        if rec and rec.company_id:
            return [rec.company_id.id]
        return [self.env.company.id]

    def _company_label(self):
        companies = self.env['res.company'].browse(self._ledger_company_ids())
        if len(companies) == 1:
            return companies.display_name or companies.name or ''
        names = companies.mapped('name')
        return _('%s companies: %s') % (len(companies), ', '.join(names))

    @api.depends('company_id')
    def _compute_companies_label(self):
        for rec in self:
            rec.companies_label = rec._company_label()

    def _scope_key(self):
        return ','.join(str(cid) for cid in sorted(self._ledger_company_ids()))

    def _scope_tag(self):
        return 'cpa-ledger-scope:%s' % self._scope_key()

    def _html_with_scope(self, html):
        return '<!-- %s -->%s' % (self._scope_tag(), html or '')

    def _ledger_scope_stale(self):
        self.ensure_one()
        if (self.company_scope or '') != self._scope_key():
            return True
        active = self.env.company.id
        if active in self._ledger_company_ids() and self.company_id.id != active:
            return True
        return False

    def _html_write_vals(self):
        self.ensure_one()
        return {
            'report_html': self._build_html(),
            'company_scope': self._scope_key(),
        }

    def _ledger_matched_account_ids(self, account, company_ids=None):
        """Same named ledger across report companies (name first, then code).

        Uses sudo so matching is not limited to the company switcher's
        allowed_company_ids — callers pass the companies they want (e.g. wizard).
        """
        if not account:
            return []
        companies = company_ids or self._ledger_company_ids()
        # Bypass company record rules: switcher context often has only 1 company
        # while verification / ledger intentionally selects several branches.
        Account = self.env['account.account'].sudo()
        name_ids = Account.search([
            ('company_id', 'in', companies),
            ('name', '=', account.name),
        ]).ids
        if name_ids:
            return name_ids
        code = account.code
        if code:
            code_ids = Account.search([
                ('company_id', 'in', companies),
                ('code', '=', code),
            ]).ids
            if code_ids:
                same_name_ids = Account.search([
                    ('company_id', 'in', companies),
                    ('code', '=', code),
                    ('name', '=', account.name),
                ]).ids
                return same_name_ids or code_ids
        return [account.id]

    def _matched_account_ids(self):
        self.ensure_one()
        drill_ids = self.env.context.get('cpabooks_tally_drill_account_ids')
        if not drill_ids and self.ca_exp_drill_account_ids:
            drill_ids = self.ca_exp_drill_account_ids.ids
        if drill_ids:
            try:
                ids = [int(value) for value in drill_ids if value]
            except (TypeError, ValueError):
                ids = []
            accounts = self.env['account.account'].sudo().browse(ids).exists()
            allowed = set(self._ledger_company_ids())
            exact_ids = accounts.filtered(
                lambda account: account.company_id.id in allowed
            ).ids
            if exact_ids:
                return exact_ids
        return self._ledger_matched_account_ids(self.account_id)

    def _account_ids_matched(self, account, company_ids=None):
        return self._ledger_matched_account_ids(account, company_ids=company_ids)

    def _master_matched_account_ids(self):
        self.ensure_one()
        return self._ledger_matched_account_ids(self.master_account_id)

    def _master_partner_record(self):
        self.ensure_one()
        if self.master_partner_id:
            return self.master_partner_id.commercial_partner_id or self.master_partner_id
        return self.env['res.partner']

    def _current_partner_record(self):
        self.ensure_one()
        if self.partner_id:
            return self.partner_id.commercial_partner_id or self.partner_id
        return self.env['res.partner']

    def _is_related_view(self):
        self.ensure_one()
        if self.ca_exp_drill_account_ids or self.env.context.get(
                'cpabooks_tally_drill_account_ids'):
            return False
        if not self.master_account_id and not self.master_partner_id:
            return False
        if self.target_type == 'account' and self.account_id and self.master_account_id:
            return set(self._matched_account_ids()) != set(self._master_matched_account_ids())
        if self.target_type == 'partner' and self.partner_id and self.master_partner_id:
            return self._current_partner_record().id != self._master_partner_record().id
        if self.master_target_type and self.target_type:
            return self.master_target_type != self.target_type
        return False

    def _master_line_domain(self):
        self.ensure_one()
        domain = [
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        if self.master_target_type == 'partner' and self.master_partner_id:
            partner = self._master_partner_record()
            domain.append(('partner_id', 'child_of', partner.id))
            arap = domain + [
                ('account_id.internal_type', 'in', ('receivable', 'payable')),
            ]
            if self.env['account.move.line'].search_count(arap):
                return arap
            return domain
        if self.master_account_id:
            domain.append(('account_id', 'in', self._master_matched_account_ids()))
            return domain
        domain.append(('id', '=', False))
        return domain

    def _master_move_ids(self):
        self.ensure_one()
        if not self.master_account_id and not self.master_partner_id:
            return []
        domain = list(self._master_line_domain())
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        return self.env['account.move.line'].search(domain).mapped('move_id').ids

    def _reconciled_move_ids(self, move_ids):
        if not move_ids:
            return []
        AmLine = self.env['account.move.line']
        lines = AmLine.search([
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
        ])
        linked_move_ids = set()
        for line in lines:
            for partial in line.matched_debit_ids:
                credit = partial.credit_move_id
                if credit:
                    linked_move_ids.add(credit.move_id.id)
            for partial in line.matched_credit_ids:
                debit = partial.debit_move_id
                if debit:
                    linked_move_ids.add(debit.move_id.id)
        linked_move_ids -= set(move_ids)
        return list(linked_move_ids)

    def _is_control_account(self, account):
        return account.internal_type in ('receivable', 'payable', 'liquidity')

    def _master_hop_account_ids(self, move_ids, exclude_ids=None):
        """Counterpart GLs on master vouchers that can link accrual JVs.

        Excludes payable/receivable/bank so Taxes Paid does not pull every
        other vendor bill that shares Payables.
        """
        exclude_ids = set(exclude_ids or [])
        exclude_ids |= set(self._master_matched_account_ids())
        if not move_ids:
            return set()
        lines = self.env['account.move.line'].search([
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
        ])
        hop = set()
        for line in lines:
            acc = line.account_id
            if acc.id in exclude_ids or self._is_control_account(acc):
                continue
            hop.add(acc.id)
        return hop

    def _is_tax_account(self, account):
        if not account:
            return False
        name = (account.name or '').lower()
        return 'tax' in name

    def _is_accrual_account(self, account):
        if not account:
            return False
        name = (account.name or '').lower()
        return 'accrued' in name or 'provision' in name

    def _accounts_payable_name(self, name):
        key = re.sub(r'\s+', ' ', (name or '').strip().lower())
        if not key:
            return False
        if key in (
            'account payable', 'accounts payable',
            'trade payable', 'trade payables', 'sundry creditors',
        ):
            return True
        return 'accounts payable' in key or 'account payable' in key

    def _is_generic_accounts_payable(self, account):
        """Trade payable control — vendor party row already shows the credit."""
        if not account or not account.exists():
            return False
        if self._is_accrual_account(account):
            return False
        if self._accounts_payable_name(account.name):
            return True
        return account.internal_type == 'payable'

    def _item_is_generic_accounts_payable(self, item):
        if not item or item.get('kind') != 'account':
            return False
        if self._accounts_payable_name(item.get('name')):
            return True
        account = self.env['account.account'].browse(item.get('id') or 0)
        return self._is_generic_accounts_payable(account)

    def _is_generic_accrued_general(self, account):
        if not account or not account.exists():
            return False
        name = (account.name or '').lower()
        return 'general' in name and (
            'accrued' in name or 'accrual' in name
        )

    def _item_keep_in_few_view(self, item):
        """Expense + correspondent provision/prepaid/accrued + vendor only."""
        if not item:
            return False
        if item.get('kind') == 'partner' or item.get('is_master'):
            return True
        account = self.env['account.account'].browse(item.get('id') or 0)
        if not account.exists():
            return False
        if self._is_tax_account(account) or self._is_generic_accounts_payable(account):
            return False
        if self._is_generic_accrued_general(account):
            return False
        if account.internal_type == 'liquidity':
            return False
        name = (account.name or '').lower()
        if 'prepaid' in name or 'prepayment' in name:
            return True
        if self._is_accrual_account(account):
            return True
        if self._is_expense_ledger_account(account):
            return True
        label, _key = self._classify_ledger_type(item)
        return label in (_('Expense'), _('Provision'))

    def _is_expense_ledger_account(self, account):
        if not account:
            return False
        if self._is_tax_account(account) or self._is_accrual_account(account):
            return False
        if account.internal_type in ('receivable', 'payable', 'liquidity'):
            return False
        name = (account.name or '').lower()
        utype = account.user_type_id.type if account.user_type_id else ''
        if utype in ('expense', 'income') or 'expense' in name or 'utility' in name:
            return True
        label, table_key = self._classify_ledger_type({
            'kind': 'account', 'id': account.id, 'name': account.name,
        })
        return table_key == 'provision_exp' and label != _('Provision')

    def _ecosystem_accrual_account_ids(self):
        self.ensure_one()
        Account = self.env['account.account']
        return {
            acc_id for acc_id in self._vendor_ecosystem_account_ids()
            if self._is_accrual_account(Account.browse(acc_id))
        }

    def _provision_move_matches_vendor(self, move):
        self.ensure_one()
        if not self.master_partner_id:
            return True
        commercial = self.master_partner_id.commercial_partner_id
        for line in move.line_ids:
            if line.partner_id and line.partner_id.commercial_partner_id == commercial:
                return True
        return False

    def _provision_expense_move_ids(self, accrual_acc_ids, company_id=None):
        """JVs that credit provision/accrual with an expense debit on the same move."""
        self.ensure_one()
        if not accrual_acc_ids:
            return []
        AmLine = self.env['account.move.line']
        company_ids = self._table_company_ids(company_id)
        credit_lines = AmLine.search([
            ('account_id', 'in', list(accrual_acc_ids)),
            ('credit', '>', 0),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', company_ids),
        ])
        move_ids = set()
        for line in credit_lines:
            move = line.move_id
            if not self._provision_move_matches_vendor(move):
                continue
            if any(
                self._is_expense_ledger_account(other.account_id)
                and (other.debit or 0.0) > 0.00001
                for other in move.line_ids
                if not other.display_type
            ):
                move_ids.add(move.id)
            elif any(
                self._is_expense_ledger_account(other.account_id)
                and (other.credit or 0.0) > 0.00001
                for other in move.line_ids
                if not other.display_type
            ) and any(
                other.account_id.id in accrual_acc_ids
                and (other.debit or 0.0) > 0.00001
                for other in move.line_ids
                if not other.display_type
            ):
                move_ids.add(move.id)
        return list(move_ids)

    def _provision_moves_for_expense(self, expense_acc_ids, company_id=None):
        """Expense debits paired with a provision/accrual credit on the same move."""
        self.ensure_one()
        if not expense_acc_ids:
            return []
        eco_accrual = self._ecosystem_accrual_account_ids() if self.master_partner_id else None
        AmLine = self.env['account.move.line']
        company_ids = self._table_company_ids(company_id)
        debit_lines = AmLine.search([
            ('account_id', 'in', list(expense_acc_ids)),
            ('debit', '>', 0),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', company_ids),
        ])
        move_ids = set()
        for line in debit_lines:
            move = line.move_id
            if not self._provision_move_matches_vendor(move):
                continue
            accrual_credits = move.line_ids.filtered(
                lambda other: not other.display_type
                and self._is_accrual_account(other.account_id)
                and (other.credit or 0.0) > 0.00001
            )
            if not accrual_credits:
                accrual_credits = move.line_ids.filtered(
                    lambda other: not other.display_type
                    and self._is_accrual_account(other.account_id)
                    and (other.debit or 0.0) > 0.00001
                )
                if not accrual_credits:
                    continue
            if eco_accrual is not None:
                if not any(other.account_id.id in eco_accrual for other in accrual_credits):
                    continue
            move_ids.add(move.id)
        return list(move_ids)

    def _tally_posted_jv_move_ids(self, account_ids, company_id=None):
        """Tally wizard JVs on expense/provision ledgers for the active vendor."""
        self.ensure_one()
        if not account_ids:
            return []
        vendor = self.master_partner_id or self.partner_id
        if not vendor:
            return []
        commercial = vendor.commercial_partner_id or vendor
        company_ids = self._table_company_ids(company_id)
        ref_tokens = (
            'Year closing JV',
            'No bill JV',
            'Monthly provision',
            'Expense as per vendor bill',
        )
        ref_domain = ['|'] * (len(ref_tokens) - 1)
        for token in ref_tokens:
            ref_domain.append(('ref', 'ilike', token))
        domain = [
            ('state', '=', 'posted'),
            ('move_type', '=', 'entry'),
            ('company_id', 'in', company_ids),
            ('line_ids.account_id', 'in', list(account_ids)),
        ] + ref_domain
        moves = self.env['account.move'].search(domain)
        return moves.filtered(
            lambda move: self._provision_move_matches_vendor(move)
        ).ids

    def _provision_expense_account_ids(self, accrual_acc_ids):
        """Expense ledgers debited on moves that credit the given accrual account."""
        self.ensure_one()
        expense_ids = set()
        AmLine = self.env['account.move.line']
        for move_id in self._provision_expense_move_ids(accrual_acc_ids):
            for line in AmLine.search([
                ('move_id', '=', move_id),
                ('display_type', '=', False),
            ]):
                if (
                    self._is_expense_ledger_account(line.account_id)
                    and (line.debit or 0.0) > 0.00001
                ):
                    expense_ids.add(line.account_id.id)
        return expense_ids

    def _ecosystem_provision_expense_account_ids(self):
        """Expense chips: only ledgers booked against vendor-ecosystem accrual credits."""
        self.ensure_one()
        expense_ids = set()
        Account = self.env['account.account']
        for acc_id in self._ecosystem_accrual_account_ids():
            expense_ids |= self._provision_expense_account_ids(
                self._account_ids_matched(Account.browse(acc_id)),
            )
        return expense_ids

    def _gl_account_ids_on_moves(self, move_ids, exclude_ids=None, include_liquidity=False):
        """Non-control GL accounts on vouchers (human cross-check counterparts)."""
        exclude_ids = set(exclude_ids or [])
        if not move_ids:
            return set()
        ids = set()
        for line in self.env['account.move.line'].search([
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
        ]):
            acc = line.account_id
            if acc.id in exclude_ids:
                continue
            if self._is_control_account(acc) and not (
                include_liquidity and acc.internal_type == 'liquidity'
            ):
                continue
            ids.add(acc.id)
        return ids

    def _master_ecosystem_gl_ids(self, expanded):
        """GL accounts that appear on master vouchers (seed for accrual/expense hops)."""
        self.ensure_one()
        master_acc_ids = set(self._master_matched_account_ids())
        return self._gl_account_ids_on_moves(expanded, exclude_ids=master_acc_ids)

    def _move_touches_master_partner(self, move):
        self.ensure_one()
        master = self._master_partner_record()
        if not master or not move:
            return False
        if move.commercial_partner_id and move.commercial_partner_id.id == master.id:
            return True
        for line in move.line_ids:
            if line.display_type:
                continue
            partner = line.partner_id or move.partner_id
            if partner and (partner.commercial_partner_id or partner).id == master.id:
                return True
        return False

    def _partner_hop_move_allowed(self, move, expanded, seed_gl_ids):
        """Hop-linked move OK for partner master: same vendor or shared accrual/expense GL."""
        self.ensure_one()
        if not move:
            return False
        if move.id in expanded:
            return True
        if self._move_touches_master_partner(move):
            return True
        move_gl = self._gl_account_ids_on_moves([move.id])
        if move_gl & seed_gl_ids:
            return True
        return False

    def _accrual_expense_hop_ids(self, hop_ids):
        Account = self.env['account.account']
        return {
            hid for hid in hop_ids
            if self._is_accrual_account(Account.browse(hid))
            or self._is_expense_ledger_account(Account.browse(hid))
        }

    def _counterpart_gl_on_moves(self, move_ids, focus_acc_ids, master_acc_ids=None):
        """Other GL lines on the same vouchers as focus accounts (human cross-check)."""
        focus_acc_ids = set(focus_acc_ids or [])
        master_acc_ids = set(master_acc_ids or [])
        if not move_ids or not focus_acc_ids:
            return set()
        ids = set()
        by_move = {}
        for line in self.env['account.move.line'].search([
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
        ]):
            by_move.setdefault(line.move_id.id, []).append(line)
        for move_id, lines in by_move.items():
            if not any(l.account_id.id in focus_acc_ids for l in lines):
                continue
            for line in lines:
                acc = line.account_id
                if acc.id in focus_acc_ids or acc.id in master_acc_ids:
                    continue
                if self._is_control_account(acc):
                    continue
                if self._is_tax_account(acc):
                    continue
                ids.add(acc.id)
        return ids

    def _chip_scope_move_ids(self, matched_acc_ids, expanded, ecosystem):
        """All vouchers that count for a related-ledger chip amount."""
        self.ensure_one()
        move_ids = set(self._chip_moves_for_account(matched_acc_ids, expanded))
        if self._is_combo_focus_account(matched_acc_ids):
            return list(move_ids)
        if ecosystem:
            move_ids |= set(self.env['account.move.line'].search([
                ('move_id', 'in', ecosystem),
                ('account_id', 'in', matched_acc_ids),
                ('display_type', '=', False),
                ('parent_state', '=', 'posted'),
            ]).mapped('move_id').ids)
        return list(move_ids)

    def _chip_moves_for_account(self, acc_ids, expanded=None, company_id=None):
        """Moves that count toward a related-ledger chip and related drill table."""
        self.ensure_one()
        expanded = expanded or self._expanded_master_move_ids()
        company_ids = self._table_company_ids(company_id)
        if not acc_ids:
            return []
        AmLine = self.env['account.move.line']
        acc_ids = list(acc_ids)
        accounts = self.env['account.account'].browse(acc_ids)
        if self._is_combo_focus_account(acc_ids):
            return list(set(self._combo_focus_period_move_ids(acc_ids)))
        if self.master_partner_id:
            payable_only = accounts and all(
                a.internal_type == 'payable' and not self._is_accrual_account(a)
                for a in accounts
            )
            scope = (
                self._master_move_ids() if payable_only
                else self._strict_scope_move_ids()
            )
            if not scope:
                return []
            moves = set(AmLine.search([
                ('move_id', 'in', scope),
                ('account_id', 'in', acc_ids),
                ('display_type', '=', False),
                ('parent_state', '=', 'posted'),
            ]).mapped('move_id').ids)
            if any(self._is_accrual_account(a) for a in accounts):
                moves |= set(self._provision_expense_move_ids(
                    acc_ids, company_id=company_id,
                ))
            if any(self._is_expense_ledger_account(a) for a in accounts):
                moves |= set(self._provision_moves_for_expense(
                    acc_ids, company_id=company_id,
                ))
            if any(
                self._is_accrual_account(a) or self._is_expense_ledger_account(a)
                for a in accounts
            ):
                moves |= set(self._tally_posted_jv_move_ids(
                    acc_ids, company_id=company_id,
                ))
            if any(self._is_control_account(a) for a in accounts):
                return self._filter_moves_master_partner_on_account(acc_ids, list(moves))
            return list(moves)
        if not expanded:
            return []
        moves = set(AmLine.search([
            ('move_id', 'in', expanded),
            ('account_id', 'in', acc_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
        ]).mapped('move_id').ids)

        accounts = self.env['account.account'].browse(acc_ids)
        if self.master_partner_id and any(self._is_control_account(a) for a in accounts):
            return self._filter_moves_master_partner_on_account(acc_ids, list(moves))

        if any(self._is_tax_account(a) or self._is_control_account(a) for a in accounts):
            return list(moves)

        hop_ids = self._master_hop_account_ids(expanded)
        if not hop_ids:
            return list(moves)

        seed_gl_ids = self._master_ecosystem_gl_ids(expanded)
        cur_domain = [
            ('account_id', 'in', acc_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', company_ids),
        ]
        if self.date_from:
            cur_domain.append(('date', '>=', self.date_from))
        if self.date_to:
            cur_domain.append(('date', '<=', self.date_to))
        for move in AmLine.search(cur_domain).mapped('move_id'):
            if move.id in expanded:
                continue
            move_accs = set(AmLine.search([
                ('move_id', '=', move.id),
                ('display_type', '=', False),
            ]).mapped('account_id').ids)
            if not (move_accs & hop_ids):
                continue
            if self.master_partner_id and not self._partner_hop_move_allowed(
                move, expanded, seed_gl_ids,
            ):
                continue
            moves.add(move.id)
        return list(moves)

    def _strict_scope_payable_account_ids(self):
        """Payable accounts used on master vendor bills + reconciled payments."""
        self.ensure_one()
        move_ids = self._strict_scope_move_ids()
        if not move_ids:
            return set()
        domain = [
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
            ('account_id.internal_type', '=', 'payable'),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        return set(
            self.env['account.move.line'].search(domain).mapped('account_id').ids
        )

    def _merge_related_buckets_by_name(self, buckets):
        merged = OrderedDict()
        for item in buckets:
            key = ' '.join((item.get('name') or '').strip().lower().split())
            if key not in merged:
                merged[key] = dict(item)
                continue
            merged[key]['debit'] = (merged[key].get('debit') or 0.0) + (item.get('debit') or 0.0)
            merged[key]['credit'] = (merged[key].get('credit') or 0.0) + (item.get('credit') or 0.0)
        return list(merged.values())

    def _related_ledger_account_ids(self, expanded, hop_ids, master_acc_ids, ecosystem=None):
        """Accounts on master vendor vouchers only (+ same-voucher counterparts)."""
        self.ensure_one()
        master_acc_ids = set(master_acc_ids or [])
        ids = self._vendor_ecosystem_account_ids() - master_acc_ids
        if self.master_partner_id:
            ids |= self._strict_scope_payable_account_ids()
            ids |= self._ecosystem_provision_expense_account_ids()
        if self.target_type == 'account' and self.account_id:
            cur_ids = set(self._matched_account_ids())
            scope = self._strict_scope_move_ids()
            chip_moves = set(self._chip_moves_for_account(list(cur_ids), scope))
            # Counterpart chips only from vendor bills/payments — not provision JVs.
            strict_moves = chip_moves & set(scope)
            ids |= self._counterpart_gl_on_moves(list(strict_moves), cur_ids, master_acc_ids)
        if (self.master_target_type or self.target_type) == 'partner' and self.master_partner_id:
            return ids
        return ids

    def _chip_debit_credit(self, acc_ids, move_ids):
        self.ensure_one()
        if not move_ids:
            return 0.0, 0.0
        accounts = self.env['account.account'].browse(acc_ids)
        if (
            self.master_partner_id
            and accounts
            and all(
                a.internal_type == 'payable' and not self._is_accrual_account(a)
                for a in accounts
            )
            and not self._is_combo_focus_account(acc_ids)
        ):
            bill_moves = set(self._master_move_ids())
            move_ids = [mid for mid in move_ids if mid in bill_moves]
            if not move_ids:
                return 0.0, 0.0
        domain = [
            ('move_id', 'in', move_ids),
            ('account_id', 'in', list(acc_ids)),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        accounts = self.env['account.account'].browse(acc_ids)
        if self.master_partner_id and any(self._is_control_account(a) for a in accounts):
            master = self._master_partner_record()
            domain += [
                '|',
                ('partner_id', 'child_of', master.id),
                ('move_id.commercial_partner_id', 'child_of', master.id),
            ]
        rows = self.env['account.move.line'].read_group(
            domain, ['debit', 'credit'], [],
        )
        if not rows:
            return 0.0, 0.0
        return rows[0].get('debit') or 0.0, rows[0].get('credit') or 0.0

    def _chip_display_amounts(self, acc_ids, move_ids):
        """Chip Dr/Cr — net balance for expense/payable/combo (matches voucher ledger)."""
        self.ensure_one()
        debit, credit = self._chip_debit_credit(acc_ids, move_ids)
        accounts = self.env['account.account'].browse(acc_ids)
        if not accounts:
            return debit, credit
        use_net = (
            self._is_combo_focus_account(acc_ids)
            or any(self._is_expense_ledger_account(a) for a in accounts)
            or any(a.internal_type in ('payable', 'receivable') for a in accounts)
        )
        if not use_net:
            return debit, credit
        net = debit - credit
        if abs(net) < 0.005:
            return 0.0, 0.0
        if net > 0:
            return net, 0.0
        return 0.0, -net

    def _filter_moves_master_partner_on_account(self, acc_ids, move_ids):
        """Control-account moves scoped to master partner (e.g. ETISALAT bank lines only)."""
        self.ensure_one()
        if not self.master_partner_id or not move_ids:
            return list(move_ids)
        master = self._master_partner_record()
        master_bills = set(self._master_move_ids())
        AmLine = self.env['account.move.line']
        kept = []
        for move in self.env['account.move'].browse(move_ids):
            if move.id in master_bills:
                kept.append(move.id)
                continue
            if move.commercial_partner_id.id == master.id:
                kept.append(move.id)
                continue
            lines = AmLine.search([
                ('move_id', '=', move.id),
                ('account_id', 'in', list(acc_ids)),
                ('display_type', '=', False),
            ])
            for line in lines:
                partner = line.partner_id or move.partner_id
                if partner and (partner.commercial_partner_id or partner).id == master.id:
                    kept.append(move.id)
                    break
        return kept

    def _scoped_control_moves_for_master(self, acc_ids, expanded=None):
        self.ensure_one()
        expanded = expanded or self._expanded_master_move_ids()
        move_ids = self._chip_moves_for_account(acc_ids, expanded)
        if self.master_partner_id:
            move_ids = self._filter_moves_master_partner_on_account(acc_ids, move_ids)
        return move_ids

    def _expanded_master_move_ids(self):
        """Master vouchers plus payments reconciled to those vouchers only."""
        self.ensure_one()
        base = list(self._master_move_ids())
        if not base:
            return base
        reconciled = self._reconciled_move_ids(base)
        if self.master_partner_id:
            Move = self.env['account.move']
            reconciled = [
                mid for mid in reconciled
                if self._move_touches_master_partner(Move.browse(mid))
            ]
        return list(set(base) | set(reconciled))

    def _combo_scope_move_ids(self):
        """Posted vouchers for the vendor master in the selected period."""
        self.ensure_one()
        if not self.master_partner_id:
            return []
        return self._expanded_master_move_ids()

    def _combo_filter_active(self):
        self.ensure_one()
        return bool(self.combo_account_ids)

    def _combo_focus_account_ids(self):
        self.ensure_one()
        ids = set()
        for account in self.combo_account_ids:
            ids |= set(self._account_ids_matched(account))
        return ids

    def _is_combo_focus_account(self, acc_ids):
        self.ensure_one()
        if not acc_ids or not self.combo_account_ids:
            return False
        return bool(set(acc_ids) & self._combo_focus_account_ids())

    def _combo_focus_period_move_ids(self, acc_ids):
        """Posted moves in the report period on user-selected Add Ledgers accounts."""
        self.ensure_one()
        if not acc_ids:
            return []
        domain = [
            ('account_id', 'in', list(acc_ids)),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        return self.env['account.move.line'].search(domain).mapped('move_id').ids

    def _combo_applies_to_voucher_view(self):
        """Combo narrows vouchers on master vendor view only."""
        self.ensure_one()
        if not self._combo_filter_active():
            return False
        if self.master_partner_id and self.target_type == 'partner' and self.partner_id:
            if self._current_partner_record().id == self._master_partner_record().id:
                return True
        return False

    def _vendor_crosscheck_move_ids(self):
        """Vendor bills + linked provision/expense JVs — no payment-chain hop."""
        self.ensure_one()
        moves = set(self._master_move_ids())
        if not self.combo_account_ids:
            return list(moves)
        for account in self.combo_account_ids:
            acc_ids = list(self._account_ids_matched(account))
            moves |= set(self._combo_focus_period_move_ids(acc_ids))
            accounts = self.env['account.account'].browse(acc_ids)
            if any(self._is_accrual_account(a) for a in accounts):
                moves |= set(self._provision_expense_move_ids(acc_ids))
                moves |= set(self._tally_posted_jv_move_ids(acc_ids))
            if any(self._is_expense_ledger_account(a) for a in accounts):
                moves |= set(self._provision_moves_for_expense(acc_ids))
                moves |= set(self._tally_posted_jv_move_ids(acc_ids))
        return list(moves)

    def _combo_filter_move_ids(self):
        """Vendor cross-check moves that contain at least one combo-tagged ledger."""
        self.ensure_one()
        if not self.combo_account_ids:
            return []
        move_ids = self._vendor_crosscheck_move_ids()
        if not move_ids:
            return []
        tag_sets = []
        for account in self.combo_account_ids:
            ids = set(self._account_ids_matched(account))
            if ids:
                tag_sets.append(ids)
        if not tag_sets:
            return []
        Move = self.env['account.move']
        result = []
        for move in Move.browse(move_ids):
            line_acc_ids = set(
                move.line_ids.filtered(
                    lambda line: not line.display_type
                ).mapped('account_id').ids
            )
            if any(line_acc_ids & req for req in tag_sets):
                result.append(move.id)
        return result

    def _combo_sibling_account_ids(self, move_ids, combo_ids):
        """Payable/expense/accrual on vendor cross-check moves (same voucher only)."""
        self.ensure_one()
        if not move_ids:
            return set()
        combo_ids = set(combo_ids or [])
        ids = set()
        master_bills = set(self._master_move_ids())
        for line in self.env['account.move.line'].search([
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ]):
            acc = line.account_id
            if acc.id in combo_ids:
                continue
            if self._is_expense_ledger_account(acc) or self._is_accrual_account(acc):
                if line.move_id.id in master_bills or self._provision_move_matches_vendor(
                    line.move_id,
                ):
                    ids.add(acc.id)
            elif acc.internal_type == 'payable':
                if self._move_touches_master_partner(line.move_id):
                    ids.add(acc.id)
        return ids

    def _combo_voucher_hint_count(self):
        """Voucher count shown next to combo tags (never zero when vendor has moves)."""
        self.ensure_one()
        if not self.combo_account_ids:
            return 0
        narrowed = self._combo_filter_move_ids()
        if narrowed:
            return len(narrowed)
        return len(self._vendor_crosscheck_move_ids())

    def action_combo_add_account(self, account_id):
        self.ensure_one()
        aid = int(account_id)
        if not aid:
            return True
        ids = list(self.combo_account_ids.ids)
        if aid not in ids:
            ids.append(aid)
        self.write({'combo_account_ids': [(6, 0, ids)]})
        return True

    def action_combo_remove_account(self, account_id):
        self.ensure_one()
        aid = int(account_id)
        ids = [x for x in self.combo_account_ids.ids if x != aid]
        self.write({'combo_account_ids': [(6, 0, ids)]})
        return True

    def action_combo_clear(self):
        self.ensure_one()
        self.write({'combo_account_ids': [(5, 0, 0)]})
        return True

    def _strict_scope_seed_gl_ids(self, m0):
        """GL accounts on master vouchers (depth-1 seeds; no child-of-child)."""
        self.ensure_one()
        master_acc_ids = set(self._master_matched_account_ids())
        return self._gl_account_ids_on_moves(
            m0, exclude_ids=master_acc_ids, include_liquidity=True,
        )

    def _strict_scope_move_ids(self):
        """Only master vendor bills + reconciled payments — no GL hop expansion."""
        self.ensure_one()
        return list(self._expanded_master_move_ids())

    def _vendor_ecosystem_account_ids(self):
        """GL accounts on master vendor vouchers only (strict scope)."""
        self.ensure_one()
        move_ids = self._strict_scope_move_ids()
        if not move_ids:
            return set()
        AmLine = self.env['account.move.line']
        domain = [
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        ids = set()
        for line in AmLine.search(domain):
            acc = line.account_id
            if self.master_partner_id and acc.internal_type in ('receivable', 'payable'):
                continue
            ids.add(acc.id)
        return ids

    def _eligible_gl_view_account(self, account):
        if not account:
            return False
        if self.master_partner_id and account.internal_type == 'receivable':
            return False
        return True

    def _table_ecosystem_move_ids(self):
        """Master + reconciled vouchers only for partner master."""
        self.ensure_one()
        if self.master_partner_id:
            return self._strict_scope_move_ids()
        expanded = list(self._expanded_master_move_ids())
        if not expanded:
            return expanded
        hop_ids = self._master_hop_account_ids(expanded)
        all_moves = set(expanded)
        Account = self.env['account.account']
        for hop_id in hop_ids:
            account = Account.browse(hop_id)
            matched = self._account_ids_matched(account) or [hop_id]
            all_moves |= set(self._chip_moves_for_account(matched, expanded))
        return list(all_moves)

    def _table_ecosystem_partners(self):
        """Commercial partners with posted vendor bills in table ecosystem."""
        self.ensure_one()
        move_ids = self._table_ecosystem_move_ids()
        if not move_ids:
            return self.env['res.partner']
        year = self._table_year()
        date_from = self.date_from
        date_to = self.date_to
        moves = self.env['account.move'].search([
            ('id', 'in', move_ids),
            ('state', '=', 'posted'),
            ('move_type', 'in', ('in_invoice', 'in_refund')),
            ('company_id', 'in', self._ledger_company_ids()),
        ], order='date, id')
        partner_ids = []
        seen = set()
        for move in moves:
            dt = move.invoice_date or move.date
            if not dt or dt.year != year:
                continue
            if date_from and dt < date_from:
                continue
            if date_to and dt > date_to:
                continue
            partner = move.commercial_partner_id or move.partner_id
            if partner and partner.id not in seen:
                seen.add(partner.id)
                partner_ids.append(partner.id)
        return self.env['res.partner'].browse(partner_ids).sorted(
            key=lambda p: (p.name or '').lower()
        )

    def _partner_chip_amounts(self, partner):
        stats = self._vendor_bill_stats(partner)
        total = sum(stats.get('gross') or [])
        return total, 0.0

    def _related_scope_move_ids(self):
        """Moves for chips/table: master vouchers, or current ledger scoped moves."""
        self.ensure_one()
        if not self._is_related_view():
            return self._expanded_master_move_ids()
        ecosystem = self._table_ecosystem_move_ids()
        if not ecosystem:
            return []
        if self.target_type == 'account' and self.account_id:
            scope_moves = self._expanded_master_move_ids()
            if self._is_control_account(self.account_id):
                return self._scoped_control_moves_for_master(
                    self._matched_account_ids(), scope_moves,
                )
            return self._chip_moves_for_account(
                self._matched_account_ids(), ecosystem,
            )
        AmLine = self.env['account.move.line']
        if self.target_type == 'partner' and self.partner_id:
            partner = self._current_partner_record()
            commercial = partner.commercial_partner_id or partner
            move_ids = set(AmLine.search([
                ('move_id', 'in', ecosystem),
                ('partner_id', 'child_of', partner.id),
                ('display_type', '=', False),
                ('parent_state', '=', 'posted'),
            ]).mapped('move_id').ids)
            move_ids |= set(self.env['account.move'].search([
                ('id', 'in', ecosystem),
                ('commercial_partner_id', '=', commercial.id),
                ('state', '=', 'posted'),
            ]).ids)
            return list(move_ids)
        return ecosystem

    def _related_line_move_ids(self):
        """Voucher rows when viewing a related ledger under a master."""
        self.ensure_one()
        move_ids = self._related_scope_move_ids()
        return move_ids if move_ids else [0]

    def _related_ledger_items(self):
        self.ensure_one()
        expanded = self._expanded_master_move_ids()
        items = []
        master_kind = self.master_target_type or self.target_type
        if master_kind == 'account' and self.master_account_id:
            items.append({
                'kind': 'account',
                'id': self.master_account_id.id,
                'name': self.master_account_id.name,
                'is_master': True,
                'debit': 0.0,
                'credit': 0.0,
            })
            master_acc_ids = set(self._master_matched_account_ids())
        elif master_kind == 'partner' and self.master_partner_id:
            partner = self._master_partner_record()
            items.append({
                'kind': 'partner',
                'id': partner.id,
                'name': partner.name,
                'is_master': True,
                'debit': 0.0,
                'credit': 0.0,
            })
            master_acc_ids = set()
        else:
            return items
        if not expanded:
            return items
        ecosystem = self._table_ecosystem_move_ids()
        hop_ids = self._master_hop_account_ids(expanded)
        Account = self.env['account.account']
        related_ids = self._related_ledger_account_ids(
            expanded, hop_ids, master_acc_ids, ecosystem,
        )
        combo_force_ids = set()
        if self.combo_account_ids:
            for account in self.combo_account_ids:
                combo_force_ids |= set(self._account_ids_matched(account))
            cross_moves = self._combo_filter_move_ids() or self._vendor_crosscheck_move_ids()
            sibling_ids = self._combo_sibling_account_ids(cross_moves, combo_force_ids)
            Account = self.env['account.account']
            liquidity_ids = {
                aid for aid in related_ids
                if Account.browse(aid).internal_type == 'liquidity'
            }
            related_ids = (
                combo_force_ids | sibling_ids | liquidity_ids | related_ids
            )
        buckets = []
        for acc_id in sorted(related_ids, key=lambda aid: (Account.browse(aid).name or '').lower()):
            account = Account.browse(acc_id)
            if self._is_generic_accounts_payable(account) or self._accounts_payable_name(account.name):
                continue
            matched = self._account_ids_matched(account) or [acc_id]
            move_ids = self._chip_scope_move_ids(matched, expanded, ecosystem)
            if self.master_partner_id and any(
                self._is_control_account(a) for a in Account.browse(matched)
            ):
                move_ids = self._filter_moves_master_partner_on_account(matched, move_ids)
            debit, credit = self._chip_display_amounts(matched, move_ids)
            if acc_id not in combo_force_ids and abs(debit) < 0.005 and abs(credit) < 0.005:
                continue
            buckets.append({
                'kind': 'account',
                'id': acc_id,
                'name': account.name,
                'is_master': False,
                'debit': debit,
                'credit': credit,
            })
        if self.master_partner_id and buckets:
            buckets = self._merge_related_buckets_by_name(buckets)
        partner_buckets = []
        if not self.master_partner_id:
            seen_partner_ids = {item['id'] for item in items if item.get('kind') == 'partner'}
            for partner in self._table_ecosystem_partners():
                if partner.id in seen_partner_ids:
                    continue
                debit, credit = self._partner_chip_amounts(partner)
                partner_buckets.append({
                    'kind': 'partner',
                    'id': partner.id,
                    'name': partner.name,
                    'is_master': False,
                    'debit': debit,
                    'credit': credit,
                })
        return items + buckets + partner_buckets

    def _table_year(self):
        self.ensure_one()
        day = self.date_from or self.date_to
        if hasattr(day, 'date'):
            day = day.date()
        return day.year if day else date_type.today().year

    def _classify_ledger_type(self, item):
        """Return (type_label, table_key). table_key: purchase_pay | provision_exp | skip."""
        if item.get('kind') == 'partner':
            return _('Vendor'), 'purchase_pay'
        account = self.env['account.account'].browse(item.get('id') or 0)
        if not account.exists():
            return _('Purchase'), 'purchase_pay'
        name = (account.name or '').lower()
        utype = account.user_type_id.type if account.user_type_id else ''
        if account.internal_type == 'liquidity':
            return _('Payment'), 'purchase_pay'
        if self._is_tax_account(account):
            return _('Tax'), 'skip'
        if account.internal_type in ('receivable', 'payable'):
            return _('Purchase'), 'purchase_pay'
        if 'accrued' in name or 'provision' in name:
            return _('Provision'), 'provision_exp'
        if utype == 'expense' or 'expense' in name:
            return _('Expense'), 'provision_exp'
        if utype == 'income':
            return _('Expense'), 'provision_exp'
        return _('Purchase'), 'purchase_pay'

    def _table_row_for_related_item(self, item, company_id=None):
        """One monthly table row (voucher ticks) for a chocolate-box chip."""
        if self._item_is_generic_accounts_payable(item):
            return False
        type_label, table_key = self._classify_ledger_type(item)
        if table_key == 'skip':
            return False
        if item.get('kind') == 'partner':
            partner = self.env['res.partner'].browse(item['id'])
            stats = self._vendor_bill_stats(partner, company_id=company_id)
            name = item.get('name') or ''
            if '(w/o tax)' not in name.lower():
                name = _('%s (W/o tax)') % name
            vouchers = []
            for vch in stats['vouchers']:
                nv = dict(vch)
                nv['months'] = list(vch.get('untaxed_months') or vch.get('months') or [])
                vouchers.append(nv)
            return {
                'kind': item['kind'],
                'id': item['id'],
                'name': name,
                'type_label': type_label,
                'months': list(stats['untaxed']),
                'untaxed': stats['untaxed'],
                'vouchers': vouchers,
            }
        return {
            'kind': item['kind'],
            'id': item['id'],
            'name': item.get('name') or '',
            'type_label': type_label,
            'months': self._item_month_nets(
                item, company_id=company_id,
                skip_purchase_side_jv=False,
            ),
            'vouchers': self._account_vouchers(
                item, company_id=company_id,
                skip_purchase_side_jv=False,
            ),
        }

    def _vendor_bill_stats(self, partner, company_id=None):
        """Bills only: gross incl VAT (positive), untaxed, tax, voucher lines."""
        self.ensure_one()
        year = self._table_year()
        empty = [0.0] * 12
        result = {
            'gross': list(empty),
            'untaxed': list(empty),
            'tax': list(empty),
            'vouchers': [],
        }
        if not partner:
            return result
        commercial = partner.commercial_partner_id or partner
        date_from = self.date_from
        date_to = self.date_to
        company_ids = [company_id] if company_id else self._ledger_company_ids()
        domain = [
            ('commercial_partner_id', '=', commercial.id),
            ('state', '=', 'posted'),
            ('move_type', 'in', ('in_invoice', 'in_refund')),
            ('company_id', 'in', company_ids),
        ]
        ecosystem = self._table_ecosystem_move_ids()
        if ecosystem:
            domain.append(('id', 'in', ecosystem))
        for move in self.env['account.move'].search(domain, order='date, id'):
            dt = move.invoice_date or move.date
            if not dt or dt.year != year:
                continue
            if date_from and dt < date_from:
                continue
            if date_to and dt > date_to:
                continue
            sign = -1.0 if move.move_type == 'in_refund' else 1.0
            gross = (move.amount_total or 0.0) * sign
            untaxed = (move.amount_untaxed or 0.0) * sign
            tax = gross - untaxed
            idx = dt.month - 1
            result['gross'][idx] += gross
            result['untaxed'][idx] += untaxed
            result['tax'][idx] += tax
            vmonths = list(empty)
            vmonths[idx] = gross
            umonths = list(empty)
            umonths[idx] = untaxed
            result['vouchers'].append({
                'move_id': move.id,
                'label': '%s %s' % (
                    self._fmt_date(dt), move.name or move.ref or _('Bill'),
                ),
                'months': vmonths,
                'untaxed_months': umonths,
                'positive': True,
                'cvn_eligible': True,
                'move_type': move.move_type,
            })
        return result

    def _vendor_bill_month_nets(self, partner, company_id=None):
        return self._vendor_bill_stats(partner, company_id=company_id)['gross']

    def _account_vouchers(self, item, company_id=None, skip_purchase_side_jv=False):
        self.ensure_one()
        year = self._table_year()
        empty = [0.0] * 12
        vouchers = []
        AmLine = self.env['account.move.line']
        expanded = self._expanded_master_move_ids()
        account = self.env['account.account'].browse(item['id'])
        company_ids = self._table_company_ids(company_id)
        matched = self._account_ids_matched(account, company_ids=company_ids)
        if not matched and (not company_id or account.company_id.id == company_id):
            matched = [item['id']]
        move_ids = self._chip_moves_for_account(
            matched, expanded, company_id=company_id,
        )
        if self.master_partner_id and self._is_control_account(account):
            move_ids = self._filter_moves_master_partner_on_account(matched, move_ids)
        if not move_ids:
            return vouchers
        domain = [
            ('account_id', 'in', matched),
            ('move_id', 'in', move_ids),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
            ('company_id', 'in', company_ids),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        grouped = OrderedDict()
        for line in AmLine.search(domain, order='date, move_id, id'):
            dt = line.date
            if not dt or dt.year != year:
                continue
            mid = line.move_id.id
            if mid not in grouped:
                grouped[mid] = {
                    'move': line.move_id,
                    'date': dt,
                    'net': 0.0,
                }
            grouped[mid]['net'] += (line.debit or 0.0) - (line.credit or 0.0)
        for mid, group in grouped.items():
            vmonths = list(empty)
            vmonths[group['date'].month - 1] = group['net']
            move = group['move']
            if skip_purchase_side_jv and self._tally_is_purchase_side_jv(move):
                continue
            vouchers.append({
                'move_id': mid,
                'label': '%s %s' % (
                    self._fmt_date(group['date']), move.name or _('Voucher'),
                ),
                'months': vmonths,
                'positive': False,
                'cvn_eligible': self._move_cvn_eligible(move),
                'move_type': move.move_type,
            })
        return vouchers

    def _tally_is_purchase_side_jv(self, move):
        """JV that fills Purchase (No bill / as per vendor bill), not Provisions."""
        ref = (move.ref or '').lower()
        return (
            'no bill jv' in ref
            or 'expense as per vendor bill' in ref
        )

    def _purchase_side_jv_vouchers(self, partner, company_id=None):
        """List No-bill / as-per-bill JVs under the vendor row only."""
        self.ensure_one()
        empty = [0.0] * 12
        vouchers = []
        if not partner:
            return vouchers
        commercial = partner.commercial_partner_id or partner
        year = self._table_year()
        company_ids = self._table_company_ids(company_id)
        domain = [
            ('state', '=', 'posted'),
            ('move_type', '=', 'entry'),
            ('company_id', 'in', company_ids),
            '|',
            ('ref', 'ilike', 'No bill JV'),
            ('ref', 'ilike', 'Expense as per vendor bill'),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        for move in self.env['account.move'].search(domain, order='date, id'):
            dt = move.date
            if not dt or dt.year != year:
                continue
            if not any(
                (line.partner_id.commercial_partner_id == commercial)
                for line in move.line_ids
            ):
                continue
            vmonths = list(empty)
            vmonths[dt.month - 1] = sum(move.line_ids.mapped('debit')) or 0.0
            vouchers.append({
                'move_id': move.id,
                'label': '%s %s' % (
                    self._fmt_date(dt), move.name or move.ref or _('JV'),
                ),
                'months': vmonths,
                'positive': True,
                'cvn_eligible': False,
                'move_type': move.move_type,
            })
        return vouchers

    def _item_month_nets(self, item, company_id=None, skip_purchase_side_jv=False):
        """Jan–Dec nets (debit minus credit) for one related ledger."""
        self.ensure_one()
        if item.get('kind') == 'partner':
            return self._vendor_bill_month_nets(
                self.env['res.partner'].browse(item['id']),
                company_id=company_id,
            )
        year = self._table_year()
        months = [0.0] * 12
        AmLine = self.env['account.move.line']
        expanded = self._expanded_master_move_ids()
        account = self.env['account.account'].browse(item['id'])
        company_ids = self._table_company_ids(company_id)
        matched = self._account_ids_matched(account, company_ids=company_ids)
        if not matched and (not company_id or account.company_id.id == company_id):
            matched = [item['id']]
        move_ids = self._chip_moves_for_account(
            matched, expanded, company_id=company_id,
        )
        if self.master_partner_id and self._is_control_account(account):
            move_ids = self._filter_moves_master_partner_on_account(matched, move_ids)
        if not move_ids:
            return months
        domain = [
            ('account_id', 'in', matched),
            ('move_id', 'in', move_ids),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
            ('company_id', 'in', company_ids),
        ]
        domain.append(('date', '>=', date_type(year, 1, 1)))
        domain.append(('date', '<=', date_type(year, 12, 31)))
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        for line in AmLine.search(domain):
            dt = line.date
            if not dt or dt.year != year:
                continue
            if skip_purchase_side_jv and self._tally_is_purchase_side_jv(line.move_id):
                continue
            months[dt.month - 1] += (line.debit or 0.0) - (line.credit or 0.0)
        return months

    def _item_month_debit_credit(self, item, company_id=None):
        """Jan–Dec debit totals and credit totals (not net) for one ledger."""
        self.ensure_one()
        debit = [0.0] * 12
        credit = [0.0] * 12
        if item.get('kind') == 'partner':
            return debit, credit
        year = self._table_year()
        AmLine = self.env['account.move.line']
        expanded = self._expanded_master_move_ids()
        account = self.env['account.account'].browse(item['id'])
        company_ids = self._table_company_ids(company_id)
        matched = self._account_ids_matched(account, company_ids=company_ids)
        if not matched and (not company_id or account.company_id.id == company_id):
            matched = [item['id']]
        move_ids = self._chip_moves_for_account(
            matched, expanded, company_id=company_id,
        )
        if self.master_partner_id and self._is_control_account(account):
            move_ids = self._filter_moves_master_partner_on_account(matched, move_ids)
        if not move_ids:
            return debit, credit
        domain = [
            ('account_id', 'in', matched),
            ('move_id', 'in', move_ids),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
            ('company_id', 'in', company_ids),
        ]
        domain.append(('date', '>=', date_type(year, 1, 1)))
        domain.append(('date', '<=', date_type(year, 12, 31)))
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        for line in AmLine.search(domain):
            dt = line.date
            if not dt or dt.year != year:
                continue
            debit[dt.month - 1] += line.debit or 0.0
            credit[dt.month - 1] += line.credit or 0.0
        return debit, credit

    def _merge_table_rows(self, rows):
        """Merge wrongly split ledgers of the same Type into one row."""
        grouped = OrderedDict()
        for row in rows:
            key = row.get('type_label') or ''
            if key not in grouped:
                grouped[key] = {
                    'kind': row['kind'],
                    'id': row['id'],
                    'names': [],
                    'type_label': row['type_label'],
                    'months': [0.0] * 12,
                }
            bucket = grouped[key]
            name = row.get('name') or ''
            if name and name not in bucket['names']:
                bucket['names'].append(name)
            for i, val in enumerate(row.get('months') or []):
                bucket['months'][i] += val or 0.0
        merged = []
        for bucket in grouped.values():
            merged.append({
                'kind': bucket['kind'],
                'id': bucket['id'],
                'name': ' / '.join(bucket['names']),
                'type_label': bucket['type_label'],
                'months': bucket['months'],
            })
        return merged

    def _fmt_signed_cell(self, amount, force_positive=False):
        try:
            value = float(amount or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if force_positive:
            value = abs(value)
        if abs(value) < 0.00001:
            return '-'
        if value < 0:
            return '(%s)' % '{:,.0f}'.format(-value)
        return '{:,.0f}'.format(value)

    def _table_amt_td_html(self, val, force_positive=False, jv_passed=False):
        try:
            amount = float(val or 0.0)
        except (TypeError, ValueError):
            amount = 0.0
        text = self._esc(self._fmt_signed_cell(val, force_positive=force_positive))
        css = 'o-tally-amt'
        extra = ''
        if jv_passed and abs(amount) >= 0.00001:
            css += ' cpa_tally_jv_passed'
            extra = (
                '<div class="cpa_tally_jv_passed_msg">%s</div>'
                % self._esc(_('JV Passed'))
            )
        return '<td class="%s">%s%s</td>' % (css, text, extra)

    def _fmt_aed(self, amount):
        try:
            value = abs(float(amount or 0.0))
        except (TypeError, ValueError):
            value = 0.0
        return '{:,.0f}'.format(value)

    def _row_has_table_amount(self, months):
        for val in months or []:
            try:
                if abs(float(val or 0.0)) >= 0.00001:
                    return True
            except (TypeError, ValueError):
                continue
        return False

    def _move_cvn_eligible(self, move):
        if not move or move.state != 'posted':
            return False
        if move.move_type in ('in_invoice', 'in_refund'):
            return bool(move.partner_id)
        payment = move.payment_id
        return bool(
            payment
            and payment.payment_type == 'outbound'
            and payment.partner_type == 'supplier'
            and move.partner_id
        )

    def _move_payment_state(self, move):
        if not move:
            return ''
        return getattr(move, 'payment_state', None) or getattr(
            move, 'invoice_payment_state', None,
        ) or ''

    def _move_payment_eligible(self, move):
        if not move or move.state != 'posted':
            return False
        if move.move_type not in ('in_invoice', 'in_refund'):
            return False
        state = self._move_payment_state(move)
        if state in ('paid', 'in_payment', 'reversed'):
            return False
        residual = abs(move.amount_residual or 0.0)
        return residual >= 0.01

    def _move_payment_status_label(self, move):
        if not move or move.move_type not in ('in_invoice', 'in_refund'):
            return ''
        state = self._move_payment_state(move)
        residual = abs(move.amount_residual or 0.0)
        if state in ('paid', 'in_payment') or residual < 0.01:
            return _('Paid')
        return _('Not Paid')

    def _build_voucher_payment_toolbar_html(self, rows):
        self.ensure_one()
        if not any(row.get('pmt_eligible') for row in (rows or [])):
            return ''
        return (
            '<div class="cpa_tally_vch_pmt_toolbar">'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_toolbar_primary'
            ' cpa_tally_vch_make_payment">%s</a>'
            '</div>'
        ) % self._esc(_('Make Payment'))

    def action_open_voucher_payment_wizard(self, move_ids):
        self.ensure_one()
        try:
            ids = [int(x) for x in (move_ids or []) if x]
        except (TypeError, ValueError):
            ids = []
        moves = self.env['account.move'].browse(ids).exists().filtered(
            self._move_payment_eligible,
        )
        if not moves:
            raise UserError(_('Select at least one unpaid vendor bill.'))
        companies = moves.mapped('company_id')
        if len(companies) > 1:
            raise UserError(_('Select bills from one company only.'))
        invoice_dates = [d for d in moves.mapped('invoice_date') if d]
        payment_date = min(invoice_dates) if invoice_dates else fields.Date.context_today(self)
        journal = self.env['account.journal'].search([
            ('company_id', '=', companies.id),
            ('type', 'in', ('bank', 'cash')),
        ], limit=1)
        wiz = self.env['tally.ledger.payment.wizard'].create({
            'report_id': self.id,
            'payment_date': payment_date,
            'journal_id': journal.id if journal else False,
            'use_bill_date': True,
            'line_ids': [(0, 0, {'move_id': move.id}) for move in moves],
        })
        return {
            'name': _('Register payment'),
            'type': 'ir.actions.act_window',
            'res_model': 'tally.ledger.payment.wizard',
            'res_id': wiz.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _build_table_toolbar_html(self):
        no_bill_css = (
            'cpa_tally_table_toolbar_btn cpa_tally_table_toolbar_primary'
            ' cpa_tally_table_no_bill_jv'
        )
        no_bill_label = _('Create JV has no bill')
        if any(self._no_bill_jv_passed_month_flags()):
            no_bill_css += ' cpa_tally_no_bill_jv_passed'
            no_bill_label = _('Create JV has no bill — JV Passed')
        return (
            '<div class="cpa_tally_table_toolbar">'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_merge_selected">'
            '%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_change_vendor">'
            '%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_delete_selected">'
            '%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_toolbar_primary'
            ' cpa_tally_table_create_jv">%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_toolbar_primary'
            ' cpa_tally_table_year_closing_jv">%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_toolbar_primary'
            ' cpa_tally_table_pass_monthly_jv">%s</a>'
            '<a href="#" class="%s">%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_toolbar_primary'
            ' cpa_tally_table_mej_adj_jv">%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_table_undo_last">'
            '%s</a>'
            '</div>'
        ) % (
            self._esc(_('Merge selected')),
            self._esc(_('Change Vendor Name')),
            self._esc(_('Delete selected')),
            self._esc(_('Create JV as per Vendor Bill')),
            self._esc(_('Create JV for Year Closing')),
            self._esc(_('Pass monthly JV')),
            no_bill_css,
            self._esc(no_bill_label),
            self._esc(_('MEJ Adj')),
            self._esc(_('Undo')),
        )

    _TABLE_FIXED_COLS_PX = 466
    _TABLE_MONTH_COL_PX = 56

    def _matrix_table_colgroup_html(self, month_count=12, hide_type=False):
        type_col = '' if hide_type else '<col class="cpa_tally_col_type"/>'
        return (
            '<colgroup>'
            '<col class="cpa_tally_col_sr"/>'
            '%s'
            '<col class="cpa_tally_col_name"/>'
            '<col class="cpa_tally_col_merge"/>'
            '<col class="cpa_tally_col_cvn"/>'
            '<col class="cpa_tally_col_del"/>'
            '%s'
            '<col class="cpa_tally_col_total"/>'
            '</colgroup>'
        ) % (type_col, ''.join(
            '<col class="cpa_tally_col_month"/>' for _ in range(month_count)
        ))

    def _build_one_ledger_table_html(
            self, title, rows, row2_note=None, hide_type=False,
            signed_vendor=False, hide_parent_checks=False):
        month_labels = (
            'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
            'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
        )
        month_count = len(month_labels)
        month_heads = ''.join(
            '<th class="o-tally-amt">%s</th>' % m for m in month_labels
        )
        wrap_style = ''
        if month_count > 12:
            wrap_style = (
                ' style="min-width:%spx"'
                % (self._TABLE_FIXED_COLS_PX + month_count * self._TABLE_MONTH_COL_PX)
            )
        table_style = (
            '--cpa-tally-month-cols:%s;--cpa-tally-fixed-cols:%spx'
            % (month_count, self._TABLE_FIXED_COLS_PX)
        )
        body = []
        col_tot = [0.0] * month_count
        for sr, row in enumerate(rows, 1):
            nets = row['months']
            grand = sum(nets)
            if 'force_positive' in row:
                positive = bool(row.get('force_positive'))
            else:
                positive = (
                    row.get('type_label') == _('Vendor') and not signed_vendor
                )
            for i, val in enumerate(nets):
                col_tot[i] += abs(val) if positive else val
            cells = ''.join(
                self._table_amt_td_html(val, force_positive=positive)
                for val in nets
            )
            expand_key = 't%s-%s-%s-%s' % (
                sr, row.get('kind'), row.get('id'),
                re.sub(r'[^a-z0-9]+', '', (title or '').lower())[:24] or 'tbl',
            )
            merge_parent = ''
            if not hide_parent_checks:
                merge_parent = (
                    '<input type="checkbox" class="cpa_tally_merge_check"'
                    ' data-kind="%s" data-id="%s" data-name="%s"/>'
                    % (
                        self._esc(row.get('kind') or ''),
                        row.get('id') or '',
                        self._esc(row.get('name') or ''),
                    )
                )
            display_name = row['name']
            if row2_note and sr == 2:
                display_name = '%s — %s' % (row['name'], row2_note)
            type_td = (
                '' if hide_type else
                '<td>%s</td>' % self._esc(row['type_label'])
            )
            parent_del = ''
            if not hide_parent_checks:
                parent_del = (
                    '<input type="checkbox" class="cpa_tally_parent_del_check"'
                    ' data-expand="%s" data-kind="%s" data-id="%s"/>'
                    % (
                        self._esc(expand_key),
                        self._esc(row.get('kind') or ''),
                        row.get('id') or '',
                    )
                )
            parent_cls = 'cpa_tally_table_parent'
            if row.get('vouchers_open'):
                parent_cls += ' is-expanded'
            body.append(
                '<tr class="%s" data-expand="%s"'
                ' data-kind="%s" data-id="%s" data-name="%s">'
                '<td>%s</td>%s'
                '<td class="cpa_tally_table_name">%s</td>'
                '<td class="cpa_tally_table_merge">%s</td>'
                '<td class="cpa_tally_table_cvn"></td>'
                '<td class="cpa_tally_table_sel">%s</td>'
                '%s'
                '<td class="o-tally-amt">%s</td>'
                '</tr>' % (
                    parent_cls,
                    self._esc(expand_key),
                    self._esc(row.get('kind') or ''),
                    row.get('id') or '',
                    self._esc(row.get('name') or ''),
                    sr,
                    type_td,
                    self._esc(display_name),
                    merge_parent,
                    parent_del,
                    cells,
                    self._esc(self._fmt_signed_cell(grand, force_positive=positive)),
                )
            )
            for vch in row.get('vouchers') or []:
                vpos = bool(vch.get('positive'))
                vcells = ''.join(
                    self._table_amt_td_html(val, force_positive=vpos)
                    for val in (vch.get('months') or [0.0] * 12)
                )
                vgrand = sum(vch.get('months') or [])
                move_id = vch.get('move_id') or ''
                cvn_cell = ''
                if vch.get('cvn_eligible') and move_id:
                    cvn_cell = (
                        '<input type="checkbox" class="cpa_tally_cvn_check"'
                        ' data-move-id="%s"/>'
                        % move_id
                    )
                type_empty = '' if hide_type else '<td></td>'
                vch_fold = (
                    '' if row.get('vouchers_open') else ' o-tally-fold-collapsed'
                )
                vch_label = (
                    '<a href="#" class="cpa_tally_open_move" data-move-id="%s">%s</a>'
                    % (move_id, self._esc(vch.get('label') or ''))
                    if move_id else self._esc(vch.get('label') or '')
                )
                body.append(
                    '<tr class="cpa_tally_table_vch%s"'
                    ' data-expand="%s" data-move-id="%s">'
                    '<td></td>%s'
                    '<td class="cpa_tally_table_vch_name">%s</td>'
                    '<td class="cpa_tally_table_merge"></td>'
                    '<td class="cpa_tally_table_cvn">%s</td>'
                    '<td class="cpa_tally_table_sel">'
                    '<input type="checkbox" class="cpa_tally_vch_check"'
                    ' data-move-id="%s" data-move-type="%s"/>'
                    '</td>'
                    '%s'
                    '<td class="o-tally-amt">%s</td>'
                    '</tr>' % (
                        vch_fold,
                        self._esc(expand_key),
                        move_id,
                        type_empty,
                        vch_label,
                        cvn_cell,
                        move_id,
                        self._esc(vch.get('move_type') or 'entry'),
                        vcells,
                        self._esc(self._fmt_signed_cell(vgrand, force_positive=vpos)),
                    )
                )
        empty_cols = (5 if hide_type else 6) + month_count + 1
        type_th = '' if hide_type else '<th>Type</th>'
        type_empty = '' if hide_type else '<td></td>'
        if not rows:
            body.append(
                '<tr><td colspan="%s" class="o-tally-empty">No ledgers in this group.</td></tr>'
                % empty_cols
            )
        else:
            tot_cells = ''.join(
                '<td class="o-tally-amt">%s</td>' % self._esc(
                    self._fmt_signed_cell(val, force_positive=False)
                )
                for val in col_tot
            )
            body.append(
                '<tr class="o-tally-foot o-tally-grand">'
                '<td></td>%s<td class="o-tally-foot-label">Total</td>'
                '<td></td><td></td><td></td>'
                '%s<td class="o-tally-amt">%s</td></tr>' % (
                    type_empty,
                    tot_cells,
                    self._esc(self._fmt_signed_cell(sum(col_tot))),
                )
            )
        return (
            '<div class="cpa_tally_matrix_wrap"%s>'
            '<div class="cpa_tally_matrix_title">%s</div>'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_matrix_table"'
            ' data-table-key="%s"'
            ' style="%s">'
            '%s'
            '<thead><tr>'
            '<th>Sr</th>%s<th>Ledger name / Party Name</th>'
            '<th class="cpa_tally_table_merge">'
            '<a href="#" class="cpa_tally_table_sel_all cpa_tally_table_merge_sel_all"'
            ' title="%s">X</a></th>'
            '<th class="cpa_tally_table_cvn">'
            '<a href="#" class="cpa_tally_table_sel_all cpa_tally_table_cvn_sel_all"'
            ' title="%s">X</a></th>'
            '<th class="cpa_tally_table_sel">'
            '<a href="#" class="cpa_tally_table_sel_all cpa_tally_table_del_sel_all"'
            ' title="%s">X</a></th>'
            '%s<th class="o-tally-amt">Total</th>'
            '</tr></thead><tbody>%s</tbody></table></div>'
        ) % (
            wrap_style,
            self._esc(title),
            self._esc(re.sub(r'[^a-z0-9]+', '', (title or '').lower())[:32] or 'tbl'),
            table_style,
            self._matrix_table_colgroup_html(month_count, hide_type=hide_type),
            type_th,
            self._esc(_('Select all ledgers to merge')),
            self._esc(_('Select all vouchers for Change Vendor Name')),
            self._esc(_('Select all vouchers in this table')),
            month_heads,
            ''.join(body),
        )

    def _month_in_table_period(self, year, month):
        first = date_type(year, month, 1)
        last = date_type(year, month, monthrange(year, month)[1])
        if self.date_to and first > self.date_to:
            return False
        if self.date_from and last < self.date_from:
            return False
        return True

    def _table_jv_analysis(self, purchase_rows, expense_rows, company_id=None):
        """Monthly = bills total / booked months. Closing = expected bills − expenses."""
        self.ensure_one()
        vendor = next(
            (row for row in purchase_rows if row.get('type_label') == _('Vendor')),
            None,
        )
        vendor_partner = self._table_vendor_partner(purchase_rows)
        expense = expense_rows[0] if expense_rows else None
        vendor_months = [abs(x or 0.0) for x in ((vendor or {}).get('months') or [0.0] * 12)]
        year = self._table_year()
        expense_amt = 0.0
        if expense:
            expense_amt = abs(sum(expense.get('months') or []))
        booked_total = 0.0
        booked_count = 0
        missed_labels = []
        month_names = self._table_month_names()
        for idx in range(12):
            if not self._month_in_table_period(year, idx + 1):
                continue
            val = vendor_months[idx] if idx < len(vendor_months) else 0.0
            month_name = month_names[idx]
            jv_amount = 0.0
            if vendor_partner and val < 0.00001:
                jv_amount = self._no_bill_jv_month_amount(
                    vendor_partner, month_name, year, company_id=company_id,
                )
            effective = val if val >= 0.00001 else jv_amount
            if effective >= 0.00001:
                booked_total += effective
                booked_count += 1
            else:
                missed_labels.append(month_name)
        monthly_provision = (booked_total / booked_count) if booked_count else 0.0
        expected_provisions = len(missed_labels) * monthly_provision
        expected_bills = booked_total + expected_provisions
        # plus = book more expense; minus = reverse excess expense
        year_closing = expected_bills - expense_amt
        return {
            'month_names': month_names,
            'year': year,
            'vendor_untaxed': vendor_months,
            'vendor_untaxed_total': booked_total,
            'expense_amt': expense_amt,
            'monthly_provision': monthly_provision,
            'missed_labels': missed_labels,
            'expected_provisions': expected_provisions,
            'year_closing': year_closing,
        }

    def _table_month_names(self):
        return (
            'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
            'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
        )

    def _table_company_ids(self, company_id=None):
        """Company scope for table/JV logic (report company, not only UI switcher)."""
        if company_id:
            return [company_id]
        if self.company_id:
            return [self.company_id.id]
        return self._ledger_company_ids()

    def _table_vendor_partner(self, purchase_rows=None):
        self.ensure_one()
        vendor_row = next(
            (
                row for row in (purchase_rows or [])
                if row.get('type_label') == _('Vendor')
            ),
            None,
        )
        if vendor_row and vendor_row.get('kind') == 'partner':
            return self.env['res.partner'].browse(vendor_row['id'])
        if self.master_partner_id:
            return self.master_partner_id
        if self.partner_id and self.target_type == 'partner':
            return self.partner_id
        return self.env['res.partner']

    def _no_bill_months_needed(self, vendor, year, company_id=None):
        self.ensure_one()
        if not vendor:
            return []
        stats = self._vendor_bill_stats(vendor, company_id=company_id)
        needed = []
        for idx, month_name in enumerate(self._table_month_names()):
            if not self._month_in_table_period(year, idx + 1):
                continue
            if abs(stats['gross'][idx] or 0.0) < 0.00001:
                needed.append(month_name)
        return needed

    def _no_bill_jv_posted_for_month(self, vendor, month_name, year, company_id=None):
        self.ensure_one()
        if not vendor:
            return self.env['account.move']
        month_names = self._table_month_names()
        try:
            idx = month_names.index(month_name)
        except ValueError:
            return self.env['account.move']
        first = date_type(year, idx + 1, 1)
        last = date_type(year, idx + 1, monthrange(year, idx + 1)[1])
        month_label = '%s-%s' % (month_name, year)
        company_ids = self._table_company_ids(company_id)
        domain = [
            ('state', '=', 'posted'),
            ('move_type', '=', 'entry'),
            ('company_id', 'in', company_ids),
            ('date', '>=', first),
            ('date', '<=', last),
            ('ref', 'ilike', 'No bill JV'),
            ('ref', 'ilike', month_label),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        moves = self.env['account.move'].search(domain)
        commercial = vendor.commercial_partner_id
        moves = moves.filtered(
            lambda m: any(
                (line.partner_id.commercial_partner_id == commercial)
                for line in m.line_ids
            )
        )
        return moves[:1]

    def _no_bill_jv_passed_month_flags(self, company_id=None):
        """Months where a missed-bill (No bill JV) was posted — detection only."""
        flags = [False] * 12
        year = self._table_year()
        partners = []
        if self.master_partner_id:
            partners.append(self._master_partner_record())
        for item in self._related_ledger_items():
            if item.get('kind') == 'partner':
                partners.append(self.env['res.partner'].browse(item['id']))
        seen = set()
        for vendor in partners:
            if not vendor or not vendor.exists() or vendor.id in seen:
                continue
            seen.add(vendor.id)
            for idx, month_name in enumerate(self._table_month_names()):
                if flags[idx]:
                    continue
                if self._no_bill_jv_posted_for_month(
                    vendor, month_name, year, company_id=company_id,
                ):
                    flags[idx] = True
        return flags

    def _no_bill_jv_month_amount(self, vendor, month_name, year, company_id=None):
        move = self._no_bill_jv_posted_for_month(
            vendor, month_name, year, company_id=company_id,
        )
        if not move:
            return 0.0
        return sum(move.line_ids.mapped('debit')) or 0.0

    def _no_bill_jv_note_text(self, purchase_rows=None, expense_rows=None, company_id=None):
        self.ensure_one()
        if purchase_rows is None:
            purchase_rows, expense_merged, _rows, _other = self._collect_table_rows(
                company_id=company_id,
            )
            expense_rows = expense_merged
        vendor = self._table_vendor_partner(purchase_rows)
        year = self._table_year()
        needed = self._no_bill_months_needed(vendor, year, company_id=company_id)
        if not needed:
            return _('Not considered no bill JV')
        posted = [
            month_name for month_name in needed
            if self._no_bill_jv_posted_for_month(
                vendor, month_name, year, company_id=company_id,
            )
        ]
        if len(posted) >= len(needed):
            return _('Considered no bill JV')
        if posted:
            return _('Considered no bill JV (partial)')
        if self.no_bill_jv_considered:
            return _('Considered no bill JV')
        return _('Not considered no bill JV')

    def _apply_no_bill_jv_vendor_months(self, vendor, months, company_id=None):
        self.ensure_one()
        if not vendor:
            return months
        year = self._table_year()
        result = list(months or [0.0] * 12)
        while len(result) < 12:
            result.append(0.0)
        for idx, month_name in enumerate(self._table_month_names()):
            if abs(result[idx] or 0.0) >= 0.00001:
                continue
            if not self._month_in_table_period(year, idx + 1):
                continue
            amount = self._no_bill_jv_month_amount(
                vendor, month_name, year, company_id=company_id,
            )
            if amount >= 0.00001:
                result[idx] = amount
        return result

    def _bill_text_mentions_month(self, move, month_name, year=None):
        parts = [move.ref or '']
        narration = getattr(move, 'narration', None)
        if narration:
            parts.append(narration)
        parts.extend(move.invoice_line_ids.mapped('name'))
        text = ' '.join(p for p in parts if p).upper()
        month_tokens = {
            'Jan': ('JANUARY', 'JAN'),
            'Feb': ('FEBRUARY', 'FEB'),
            'Mar': ('MARCH', 'MAR'),
            'Apr': ('APRIL', 'APR'),
            'May': ('MAY',),
            'Jun': ('JUNE', 'JUN'),
            'Jul': ('JULY', 'JUL'),
            'Aug': ('AUGUST', 'AUG'),
            'Sep': ('SEPTEMBER', 'SEP'),
            'Oct': ('OCTOBER', 'OCT'),
            'Nov': ('NOVEMBER', 'NOV'),
            'Dec': ('DECEMBER', 'DEC'),
        }
        tokens = list(month_tokens.get(month_name, (month_name.upper(),)))
        if year:
            tokens.append('%s-%s' % (month_name.upper(), year))
            tokens.append('%s %s' % (month_name.upper(), year))
        return any(tok in text for tok in tokens)

    def _december_vendor_bill_amount(self, vendor, year, company_id=None):
        """December bill incl. Jan–Mar next year if bill text is for December."""
        self.ensure_one()
        if not vendor:
            return 0.0
        stats = self._vendor_bill_stats(vendor, company_id=company_id)
        dec_amt = abs(stats['gross'][11] or 0.0)
        if dec_amt >= 0.00001:
            return dec_amt
        commercial = vendor.commercial_partner_id or vendor
        company_ids = self._table_company_ids(company_id)
        next_year = year + 1
        domain = [
            ('commercial_partner_id', '=', commercial.id),
            ('state', '=', 'posted'),
            ('move_type', 'in', ('in_invoice', 'in_refund')),
            ('company_id', 'in', company_ids),
            ('invoice_date', '>=', date_type(next_year, 1, 1)),
            ('invoice_date', '<=', date_type(next_year, 3, 31)),
        ]
        ecosystem = self._table_ecosystem_move_ids()
        if ecosystem:
            domain.append(('id', 'in', ecosystem))
        total = 0.0
        for move in self.env['account.move'].search(domain, order='invoice_date, id'):
            if not self._bill_text_mentions_month(move, 'Dec', year):
                continue
            sign = -1.0 if move.move_type == 'in_refund' else 1.0
            total += abs(move.amount_total or 0.0) * sign
        return abs(total)

    def _tail_consecutive_missed_month_indices(self, vendor_months, year):
        missed = []
        for idx in range(11, -1, -1):
            if not self._month_in_table_period(year, idx + 1):
                continue
            val = vendor_months[idx] if idx < len(vendor_months) else 0.0
            if abs(val or 0.0) >= 0.00001:
                break
            missed.insert(0, idx)
        return missed

    def _month_provision_amount(self, vendor, year, month_idx, monthly_provision, company_id=None):
        month_names = self._table_month_names()
        month_name = month_names[month_idx]
        jv_amount = self._no_bill_jv_month_amount(
            vendor, month_name, year, company_id=company_id,
        )
        if jv_amount >= 0.00001:
            return jv_amount
        return monthly_provision or 0.0

    def _year_closing_provision_info(self, purchase_rows, expense_rows, company_id=None):
        self.ensure_one()
        analysis = self._table_jv_analysis(
            purchase_rows, expense_rows, company_id=company_id,
        )
        year = analysis['year']
        empty = {
            'amount': 0.0,
            'source': 'na',
            'payable': False,
            'missed_count': 0,
        }
        if not self._month_in_table_period(year, 12):
            return empty
        vendor = self._table_vendor_partner(purchase_rows)
        if not vendor:
            return empty
        dec_bill = self._december_vendor_bill_amount(vendor, year, company_id=company_id)
        if dec_bill >= 0.00001:
            return {
                'amount': dec_bill,
                'source': 'dec_bill',
                'payable': True,
                'missed_count': 0,
            }
        vendor_months = analysis['vendor_untaxed']
        monthly = analysis['monthly_provision']
        missed_tail = self._tail_consecutive_missed_month_indices(vendor_months, year)
        if not missed_tail or 11 not in missed_tail:
            return empty
        tail_len = len(missed_tail)
        if tail_len >= 3:
            use_months = missed_tail[-3:]
        elif tail_len >= 2:
            use_months = missed_tail[-2:]
        else:
            use_months = missed_tail
        amounts = [
            self._month_provision_amount(
                vendor, year, idx, monthly, company_id=company_id,
            )
            for idx in use_months
        ]
        amounts = [amt for amt in amounts if amt >= 0.00001]
        if not amounts:
            return empty
        return {
            'amount': sum(amounts) / len(amounts),
            'source': 'avg_missed',
            'payable': True,
            'missed_count': len(use_months),
        }

    def _year_closing_provision_note_text(self, purchase_rows, expense_rows, company_id=None):
        self.ensure_one()
        info = self._year_closing_provision_info(
            purchase_rows, expense_rows, company_id=company_id,
        )
        amt = info.get('amount') or 0.0
        if amt < 0.00001:
            return _('Year closing provision not applicable.')
        source = info.get('source')
        if source == 'dec_bill':
            detail = _('actual December bill, payable')
        elif source == 'avg_missed':
            detail = _(
                'average of last %(count)s consecutive missed month(s), payable'
            ) % {'count': info.get('missed_count') or 2}
        else:
            detail = _('payable')
        return _('Year closing provision AED %s (%s).') % (
            self._fmt_aed(amt),
            detail,
        )

    def _apply_year_closing_provision_vendor_months(
        self, vendor, months, purchase_rows, expense_rows, company_id=None,
    ):
        self.ensure_one()
        result = list(months or [0.0] * 12)
        while len(result) < 12:
            result.append(0.0)
        if abs(result[11] or 0.0) >= 0.00001:
            return result
        info = self._year_closing_provision_info(
            purchase_rows, expense_rows, company_id=company_id,
        )
        if info.get('payable') and (info.get('amount') or 0.0) >= 0.00001:
            result[11] = info['amount']
        return result

    def _build_table_notes_html(self, purchase_rows, expense_rows, company_id=None):
        analysis = self._table_jv_analysis(
            purchase_rows, expense_rows, company_id=company_id,
        )
        monthly = analysis['monthly_provision']
        closing = analysis['year_closing']
        sign_word = _('plus') if closing >= 0 else _('minus')
        bullets = [
            _('1. Monthly provisions as per actual bills booked AED %s.') % (
                self._fmt_aed(monthly),
            ),
            _('2. %s.') % self._no_bill_jv_note_text(
                purchase_rows, expense_rows, company_id=company_id,
            ),
            _('3. Year closing JV AED %s (%s).') % (
                self._fmt_aed(abs(closing)),
                sign_word,
            ),
            _('4. %s') % self._year_closing_provision_note_text(
                purchase_rows, expense_rows, company_id=company_id,
            ),
        ]
        lis = ''.join('<li>%s</li>' % self._esc(text) for text in bullets)
        return (
            '<div class="cpa_tally_table_notes">'
            '<ul>%s</ul>'
            '</div>'
        ) % lis

    def _collect_table_rows(self, company_id=None):
        self.ensure_one()
        if company_id is None and self.company_id:
            company_id = self.company_id.id
        items = self._related_ledger_items()
        purchase_rows = []
        expense_rows = []
        provision_rows = []
        for item in items:
            type_label, table_key = self._classify_ledger_type(item)
            if table_key == 'skip':
                continue
            if item.get('kind') == 'partner':
                partner = self.env['res.partner'].browse(item['id'])
                stats = self._vendor_bill_stats(partner, company_id=company_id)
                months = self._apply_no_bill_jv_vendor_months(
                    partner, stats['gross'], company_id=company_id,
                )
                row = {
                    'kind': item['kind'],
                    'id': item['id'],
                    'name': item.get('name') or '',
                    'type_label': type_label,
                    'months': months,
                    'untaxed': stats['untaxed'],
                    'vouchers': stats['vouchers'] + self._purchase_side_jv_vouchers(
                        partner, company_id=company_id,
                    ),
                }
            else:
                skip_ps = table_key == 'provision_exp'
                row = {
                    'kind': item['kind'],
                    'id': item['id'],
                    'name': item.get('name') or '',
                    'type_label': type_label,
                    'months': self._item_month_nets(
                        item, company_id=company_id,
                        skip_purchase_side_jv=skip_ps,
                    ),
                    'vouchers': self._account_vouchers(
                        item, company_id=company_id,
                        skip_purchase_side_jv=skip_ps,
                    ),
                }
            if type_label == _('Expense'):
                if self._row_has_table_amount(row['months']):
                    expense_rows.append(row)
            elif type_label == _('Provision'):
                if self._row_has_table_amount(row['months']):
                    provision_rows.append(row)
            else:
                if self._row_has_table_amount(row['months']):
                    purchase_rows.append(row)
        expense_merged = [
            row for row in self._merge_table_rows(expense_rows)
            if self._row_has_table_amount(row['months'])
        ]
        provision_merged = [
            row for row in self._merge_table_rows(provision_rows)
            if self._row_has_table_amount(row['months'])
        ]
        if expense_merged and expense_rows:
            expense_merged[0]['vouchers'] = []
            for row in expense_rows:
                expense_merged[0]['vouchers'].extend(row.get('vouchers') or [])
        if provision_merged and provision_rows:
            provision_merged[0]['vouchers'] = []
            for row in provision_rows:
                provision_merged[0]['vouchers'].extend(row.get('vouchers') or [])
        provision_exp_rows = expense_merged + provision_merged
        for row in purchase_rows:
            if row.get('type_label') != _('Vendor') or row.get('kind') != 'partner':
                continue
            partner = self.env['res.partner'].browse(row['id'])
            row['months'] = self._apply_year_closing_provision_vendor_months(
                partner,
                row['months'],
                purchase_rows,
                expense_merged,
                company_id=company_id,
            )
        other_vendor_rows = []
        seen_partner_ids = {
            row['id'] for row in purchase_rows if row.get('kind') == 'partner'
        }
        for partner in self._table_ecosystem_partners():
            if partner.id in seen_partner_ids:
                continue
            stats = self._vendor_bill_stats(partner, company_id=company_id)
            if not any(abs(x) >= 0.00001 for x in stats['gross']):
                continue
            other_vendor_rows.append({
                'kind': 'partner',
                'id': partner.id,
                'name': partner.name or '',
                'type_label': _('Vendor'),
                'months': stats['gross'],
                'untaxed': stats['untaxed'],
                'vouchers': stats['vouchers'] + self._purchase_side_jv_vouchers(
                    partner, company_id=company_id,
                ),
            })
        return purchase_rows, expense_merged, provision_exp_rows, other_vendor_rows

    def _build_branch_tables_section(self, company):
        purchase_rows, expense_merged, provision_exp_rows, other_vendor_rows = (
            self._collect_table_rows(company_id=company.id)
        )
        if not (
            purchase_rows or provision_exp_rows or other_vendor_rows
        ):
            return ''
        other_table = ''
        if other_vendor_rows:
            other_table = self._build_one_ledger_table_html(
                _('Other vendors — Purchase'), other_vendor_rows,
            )
        return (
            '<div class="cpa_tally_branch_section">'
            '<div class="cpa_tally_branch_title">%s</div>'
            '%s%s%s%s'
            '</div>'
        ) % (
            self._esc(company.name or ''),
            self._build_one_ledger_table_html(
                _('Purchase and Payment'), purchase_rows,
                row2_note=self._no_bill_jv_note_text(
                    purchase_rows, expense_merged, company_id=company.id,
                ),
            ),
            other_table,
            self._build_one_ledger_table_html(
                _('Provisions and Expenses'), provision_exp_rows,
            ),
            self._build_table_notes_html(
                purchase_rows, expense_merged, company_id=company.id,
            ),
        )

    def _build_ledger_tables_html(self):
        self.ensure_one()
        if self.show_branch_wise:
            sections = []
            for company in self._table_branch_companies():
                section = self._build_branch_tables_section(company)
                if section:
                    sections.append(section)
            if not sections:
                return (
                    '<div class="cpa_tally_ledger_tables">'
                    '<p class="o-tally-empty">No branch data in this period.</p>'
                    '</div>'
                )
            return (
                '<div class="cpa_tally_ledger_tables cpa_tally_ledger_tables_branch">'
                '%s'
                '</div>'
            ) % ''.join(sections)
        purchase_rows, expense_merged, provision_exp_rows, other_vendor_rows = (
            self._collect_table_rows()
        )
        table_company_id = self.company_id.id if self.company_id else None
        other_table = ''
        if other_vendor_rows:
            other_table = self._build_one_ledger_table_html(
                _('Other vendors — Purchase'), other_vendor_rows,
            )
        return (
            '<div class="cpa_tally_ledger_tables">'
            '%s%s%s%s'
            '</div>'
        ) % (
            self._build_one_ledger_table_html(
                _('Purchase and Payment'), purchase_rows,
                row2_note=self._no_bill_jv_note_text(
                    purchase_rows, expense_merged, company_id=table_company_id,
                ),
            ),
            other_table,
            self._build_one_ledger_table_html(
                _('Provisions and Expenses'), provision_exp_rows,
            ),
            self._build_table_notes_html(
                purchase_rows, expense_merged, company_id=table_company_id,
            ),
        )

    def _vendor_table_row_as_credit(self, row):
        """Show vendor bills as minus so Total nets against accrued/expense."""
        row['months'] = [-(float(v or 0.0)) for v in (row.get('months') or [])]
        if row.get('untaxed') is not None:
            row['untaxed'] = [
                -(float(v or 0.0)) for v in (row.get('untaxed') or [])
            ]
        for vch in row.get('vouchers') or []:
            vch['months'] = [
                -(float(v or 0.0)) for v in (vch.get('months') or [])
            ]
            vch['positive'] = False
        return row

    def _vendor_accrued_line_name(self, items=None):
        account = self.master_account_id
        if account and self._is_accrual_account(account):
            return account.name or _('Accrued')
        for item in items or []:
            if item.get('kind') != 'account':
                continue
            related = self.env['account.account'].browse(item.get('id') or 0)
            if related.exists() and self._is_accrual_account(related):
                return related.name or _('Accrued')
        return _('Accrued')

    def _vendor_split_line_name(self, account):
        if self._is_generic_accounts_payable(account):
            return _('Accounts Payable')
        if self._is_tax_account(account):
            return _('VAT')
        return account.name or ''

    def _vendor_bill_moves_for_tables(self, partner, company_id=None):
        self.ensure_one()
        if not partner:
            return self.env['account.move']
        commercial = partner.commercial_partner_id or partner
        year = self._table_year()
        company_ids = [company_id] if company_id else self._ledger_company_ids()
        domain = [
            ('commercial_partner_id', '=', commercial.id),
            ('state', '=', 'posted'),
            ('move_type', 'in', ('in_invoice', 'in_refund')),
            ('company_id', 'in', company_ids),
        ]
        ecosystem = self._table_ecosystem_move_ids()
        if ecosystem:
            domain.append(('id', 'in', ecosystem))
        moves = self.env['account.move']
        date_from = self.date_from
        date_to = self.date_to
        for move in self.env['account.move'].search(domain, order='date, id'):
            dt = move.invoice_date or move.date
            if not dt or dt.year != year:
                continue
            if date_from and dt < date_from:
                continue
            if date_to and dt > date_to:
                continue
            moves |= move
        return moves

    def _document_all_ledger_dr_cr_rows(self, item, company_id=None):
        type_label, _key = self._classify_ledger_type(item)
        debit, credit = self._item_month_debit_credit(item, company_id=company_id)
        debit_vch = []
        credit_vch = []
        for vch in self._account_vouchers(
            item, company_id=company_id, skip_purchase_side_jv=False,
        ):
            net = sum(vch.get('months') or [])
            nv = dict(vch)
            if net < -0.00001:
                nv['positive'] = False
                credit_vch.append(nv)
            else:
                nv['positive'] = True
                debit_vch.append(nv)
        return [
            {
                'kind': item.get('kind'),
                'id': item.get('id'),
                'name': _('Debit'),
                'type_label': type_label,
                'months': debit,
                'force_positive': True,
                'vouchers': debit_vch,
            },
            {
                'kind': item.get('kind'),
                'id': item.get('id'),
                'name': _('Credit'),
                'type_label': type_label,
                'months': [-(float(v or 0.0)) for v in credit],
                'force_positive': False,
                'vouchers': credit_vch,
            },
        ]

    def _document_all_vendor_split_rows(self, item, company_id=None, accrued_name=None):
        """One row per bill journal account (AP, VAT, Accrued, Accrued accom, …)."""
        partner = self.env['res.partner'].browse(item.get('id') or 0)
        empty = [0.0] * 12
        buckets = OrderedDict()
        vouchers = []
        for move in self._vendor_bill_moves_for_tables(partner, company_id=company_id):
            dt = move.invoice_date or move.date
            idx = dt.month - 1
            sign = -1.0 if move.move_type == 'in_refund' else 1.0
            vmonths = list(empty)
            vmonths[idx] = (move.amount_total or 0.0) * sign
            vouchers.append({
                'move_id': move.id,
                'label': '%s %s' % (
                    self._fmt_date(dt), move.name or move.ref or _('Bill'),
                ),
                'months': vmonths,
                'positive': True,
                'cvn_eligible': True,
                'move_type': move.move_type,
            })
            for line in move.line_ids:
                if line.display_type or not line.account_id:
                    continue
                acc = line.account_id
                if acc.id not in buckets:
                    buckets[acc.id] = {
                        'account': acc,
                        'months': list(empty),
                    }
                buckets[acc.id]['months'][idx] += (
                    (line.debit or 0.0) - (line.credit or 0.0)
                )
        rows = []
        payable_vouchers = vouchers
        ordered = sorted(
            buckets.values(),
            key=lambda b: (
                0 if self._is_generic_accounts_payable(b['account']) else
                1 if self._is_tax_account(b['account']) else 2,
                b['account'].name or '',
                b['account'].id,
            ),
        )
        for bucket in ordered:
            account = bucket['account']
            is_payable = self._is_generic_accounts_payable(account)
            rows.append({
                'kind': 'partner',
                'id': item.get('id'),
                'name': self._vendor_split_line_name(account),
                'type_label': _('Vendor'),
                'months': bucket['months'],
                'force_positive': False,
                'vouchers': payable_vouchers if is_payable else [],
            })
            if is_payable:
                payable_vouchers = []
        return rows

    def _document_all_item_tables_html(self, company_id=None):
        """One matrix table per chocolate-box ledger / vendor."""
        parts = []
        items = self._related_ledger_items()
        accrued_name = self._vendor_accrued_line_name(items)
        for item in items:
            if self._item_is_generic_accounts_payable(item):
                continue
            if item.get('kind') == 'account':
                account = self.env['account.account'].browse(item.get('id') or 0)
                if account.exists() and self._is_tax_account(account):
                    continue
            if not self.show_all_ledgers and not self._item_keep_in_few_view(item):
                continue
            title = item.get('name') or ''
            if item.get('kind') == 'partner':
                rows = self._document_all_vendor_split_rows(
                    item, company_id=company_id, accrued_name=accrued_name,
                )
            else:
                rows = self._document_all_ledger_dr_cr_rows(
                    item, company_id=company_id,
                )
            parts.append(self._build_one_ledger_table_html(
                title,
                rows,
                hide_type=True,
                signed_vendor=True,
                hide_parent_checks=True,
            ))
        return ''.join(parts)

    def _document_all_table_rows(self, company_id=None):
        self.ensure_one()
        purchase_rows, expense_merged, _provision, _other = self._collect_table_rows(
            company_id=company_id,
        )
        rows = []
        for item in self._related_ledger_items():
            if self._item_is_generic_accounts_payable(item):
                continue
            if not self.show_all_ledgers and not self._item_keep_in_few_view(item):
                continue
            row = self._table_row_for_related_item(item, company_id=company_id)
            if not row:
                continue
            if row.get('type_label') == _('Vendor') and row.get('kind') == 'partner':
                partner = self.env['res.partner'].browse(row['id'])
                row['months'] = self._apply_year_closing_provision_vendor_months(
                    partner,
                    row['months'],
                    purchase_rows,
                    expense_merged,
                    company_id=company_id,
                )
                row = self._vendor_table_row_as_credit(row)
            rows.append(row)
        return rows, purchase_rows, expense_merged

    def _build_document_all_tables_html(self):
        """Separate monthly table per chocolate-box ledger/vendor."""
        self.ensure_one()
        table_company_id = self.company_id.id if self.company_id else None
        if self.show_branch_wise:
            sections = []
            for company in self._table_branch_companies():
                tables = self._document_all_item_tables_html(company_id=company.id)
                if not tables:
                    continue
                _rows, purchase_rows, expense_merged = self._document_all_table_rows(
                    company_id=company.id,
                )
                sections.append(
                    '<div class="cpa_tally_branch_section">'
                    '<div class="cpa_tally_branch_title">%s</div>'
                    '%s%s'
                    '</div>' % (
                        self._esc(company.name or ''),
                        tables,
                        self._build_table_notes_html(
                            purchase_rows, expense_merged, company_id=company.id,
                        ),
                    )
                )
            if not sections:
                return (
                    '<div class="cpa_tally_ledger_tables">'
                    '<p class="o-tally-empty">No branch data in this period.</p>'
                    '</div>'
                )
            return (
                '<div class="cpa_tally_ledger_tables cpa_tally_ledger_tables_branch">'
                '%s'
                '</div>'
            ) % ''.join(sections)
        tables = self._document_all_item_tables_html(company_id=table_company_id)
        _rows, purchase_rows, expense_merged = self._document_all_table_rows(
            company_id=table_company_id,
        )
        return (
            '<div class="cpa_tally_ledger_tables">'
            '%s%s'
            '</div>'
        ) % (
            tables,
            self._build_table_notes_html(
                purchase_rows, expense_merged, company_id=table_company_id,
            ),
        )

    def _partner_aml_domain(self):
        self.ensure_one()
        partner = self.partner_id
        if not partner:
            return []
        commercial = partner.commercial_partner_id or partner
        return [('partner_id', 'child_of', commercial.id)]

    @api.model
    def _tally_user_dates_key(self):
        return 'co_erp_tally.ledger_user_dates.%s' % self.env.uid

    @api.model
    def _tally_load_user_dates(self):
        raw = self.env['ir.config_parameter'].sudo().get_param(
            self._tally_user_dates_key(),
        )
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        date_from = fields.Date.from_string(data.get('date_from') or '')
        date_to = fields.Date.from_string(data.get('date_to') or '')
        if not date_from or not date_to:
            return {}
        return {
            'date_from': date_from,
            'date_to': date_to,
            'period_preset': data.get('period_preset') or False,
        }

    def _tally_save_user_dates(self):
        ICP = self.env['ir.config_parameter'].sudo()
        key = self._tally_user_dates_key()
        for rec in self:
            ICP.set_param(key, json.dumps({
                'date_from': fields.Date.to_string(rec.date_from) if rec.date_from else '',
                'date_to': fields.Date.to_string(rec.date_to) if rec.date_to else '',
                'period_preset': rec.period_preset or '',
            }))

    @api.model
    def _tally_year_end_for_start(self, date_from):
        if not date_from:
            return False
        if isinstance(date_from, str):
            date_from = fields.Date.from_string(date_from)
        if date_from and date_from.month == 1 and date_from.day == 1:
            return date_type(date_from.year, 12, 31)
        return False

    @api.model
    def default_get(self, fields_list):
        res = super(TallyLedgerReport, self).default_get(fields_list)
        company = self.env.company
        saved = self._tally_load_user_dates()
        if saved:
            date_from = saved['date_from']
            date_to = saved['date_to']
            preset = saved.get('period_preset') or False
        else:
            date_from, date_to = self._period_preset_dates('last_year')
            preset = 'last_year'
        res.setdefault('company_id', company.id)
        res.setdefault('period_preset', preset)
        res.setdefault('date_from', date_from)
        res.setdefault('date_to', date_to)
        res.setdefault('view_mode', 'search')
        return res

    def write(self, vals):
        if (
            'account_id' in vals
            and 'ca_exp_drill_account_ids' not in vals
            and not self.env.context.get('cpabooks_keep_ca_exp_drill')
        ):
            vals = dict(vals)
            vals.update({
                'ca_exp_drill_account_ids': [(5, 0, 0)],
                'ca_exp_drill_metric': False,
            })
        vals = dict(vals)
        if vals.get('date_from') and 'date_to' not in vals:
            year_end = self._tally_year_end_for_start(vals['date_from'])
            if year_end:
                vals['date_to'] = year_end
        res = super(TallyLedgerReport, self).write(vals)
        if {'date_from', 'date_to', 'period_preset'} & set(vals):
            self._tally_save_user_dates()
        if self.env.context.get('cpabooks_skip_ledger_rebuild'):
            return res
        if self._REBUILD_FIELDS & set(vals) and 'report_html' not in vals:
            for rec in self:
                rec.with_context(cpabooks_skip_ledger_rebuild=True).write(
                    rec._html_write_vals()
                )
        return res

    def name_get(self):
        result = []
        for rec in self:
            label = rec.account_id.name or rec.partner_id.name or _('Ledger')
            result.append((rec.id, label))
        return result

    @api.model
    def action_open(self):
        saved = self._tally_load_user_dates()
        if saved:
            date_from = saved['date_from']
            date_to = saved['date_to']
            preset = saved.get('period_preset') or False
        else:
            date_from, date_to = self._period_preset_dates('last_year')
            preset = 'last_year'
        rec = self.create({
            'view_mode': 'search',
            'company_id': self.env.company.id,
            'period_preset': preset,
            'date_from': date_from,
            'date_to': date_to,
        })
        rec.with_context(cpabooks_skip_ledger_rebuild=True).write(
            rec._html_write_vals()
        )
        rec._tally_save_user_dates()
        return {
            'name': _('Ledger'),
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': rec.id,
            'view_mode': 'form',
            'target': 'current',
            'flags': {'mode': 'edit'},
        }

    def action_refresh(self):
        self.ensure_one()
        self.with_context(cpabooks_skip_ledger_rebuild=True).write(
            self._html_write_vals()
        )
        return True

    def action_show_ca_vs_exp(self):
        self.ensure_one()
        self.write({
            'ca_vs_exp_mode': True,
            'voucher_fold': 'vouchers',
            'ca_exp_drill_account_ids': [(5, 0, 0)],
            'ca_exp_drill_metric': False,
        })
        return True

    def action_show_ledger_search(self):
        self.ensure_one()
        self.write({
            'ca_vs_exp_mode': False,
            'ca_exp_drill_account_ids': [(5, 0, 0)],
            'ca_exp_drill_metric': False,
        })
        return True

    def _ca_exp_action_accounts(self, account_ids):
        self.ensure_one()
        try:
            ids = [int(value) for value in (account_ids or []) if value]
        except (TypeError, ValueError):
            ids = []
        user_company_ids = set(self.env.user.company_ids.ids)
        accounts = self.env['account.account'].sudo().browse(ids).exists()
        accounts = accounts.filtered(
            lambda account: account.company_id.id in user_company_ids
        )
        if not accounts:
            raise UserError(_('The related ledger is no longer available.'))
        return accounts

    def action_open_ca_exp_ledger(
        self, account_ids, metric='ca_balance', date_from=False, date_to=False,
    ):
        """Open linked CL / Expense ledger in Chart of Accounts for editing."""
        accounts = self._ca_exp_action_accounts(account_ids)
        drill_date_from = (
            fields.Date.from_string(date_from) if date_from else self.date_from
        )
        drill_date_to = (
            fields.Date.from_string(date_to) if date_to else self.date_to
        )
        context = {
            'allowed_company_ids': self._ledger_company_ids(),
            'form_view_initial_mode': 'edit',
            'cpabooks_ca_exp_drill': True,
            'cpabooks_tally_report_id': self.id,
            'cpabooks_ca_exp_drill_fold': 'vouchers',
            'cpabooks_ca_exp_account_ids': accounts.ids,
            'cpabooks_ca_exp_metric': metric,
            'cpabooks_ca_exp_date_from': (
                fields.Date.to_string(drill_date_from) if drill_date_from else False
            ),
            'cpabooks_ca_exp_date_to': (
                fields.Date.to_string(drill_date_to) if drill_date_to else False
            ),
        }
        if len(accounts) == 1:
            return {
                'type': 'ir.actions.act_window',
                'name': _('Modify Ledger'),
                'res_model': 'account.account',
                'res_id': accounts.id,
                'view_mode': 'form',
                'views': [(False, 'form')],
                'target': 'current',
                'context': context,
                'flags': {'mode': 'edit'},
            }
        return {
            'type': 'ir.actions.act_window',
            'name': _('Related Ledgers'),
            'res_model': 'account.account',
            'view_mode': 'tree,form',
            'views': [(False, 'tree'), (False, 'form')],
            'domain': [('id', 'in', accounts.ids)],
            'target': 'current',
            'context': context,
        }

    def action_open_ca_exp_mode(self, fold_mode='vouchers'):
        """Return from a CL/Exp drilldown to the requested report grouping."""
        self.ensure_one()
        if fold_mode not in ('vouchers', 'monthly', 'yearly'):
            fold_mode = 'vouchers'
        if (self.voucher_fold or 'vouchers') == fold_mode and fold_mode != 'vouchers':
            fold_mode = 'vouchers'
        self.write({
            'ca_vs_exp_mode': True,
            'voucher_fold': fold_mode,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('CL vs. Exp'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {
                'allowed_company_ids': self._ledger_company_ids(),
            },
        }

    def action_open_ca_exp_drill_mode(
        self, account_ids, metric, date_from=False, date_to=False,
        fold_mode='vouchers',
    ):
        """Show the selected amount in the corresponding Tally register mode."""
        self.ensure_one()
        if fold_mode not in ('vouchers', 'monthly', 'yearly', 'branch'):
            fold_mode = 'vouchers'
        return self.action_open_ca_exp_voucher_register(
            account_ids,
            metric=metric,
            date_from=date_from,
            date_to=date_to,
            fold_mode='vouchers' if fold_mode == 'branch' else fold_mode,
            branch_wise=fold_mode == 'branch',
        )

    def action_open_ca_exp_amount(
        self, account_ids, metric, date_from=False, date_to=False,
    ):
        """Open a clicked CL/Expense number directly in Show Vouchers."""
        return self.action_open_ca_exp_voucher_register(
            account_ids,
            metric=metric,
            date_from=date_from,
            date_to=date_to,
            fold_mode='vouchers',
        )

    def action_open_ca_exp_voucher_register(
        self, account_ids, metric='ca_balance', date_from=False, date_to=False,
        fold_mode='vouchers', branch_wise=False,
    ):
        """Open the selected CL/Expense amount in the standard Tally register."""
        self.ensure_one()
        accounts = self._ca_exp_action_accounts(account_ids)
        if fold_mode not in ('vouchers', 'monthly', 'yearly'):
            fold_mode = 'vouchers'
        drill_date_from = (
            fields.Date.from_string(date_from) if date_from else self.date_from
        )
        drill_date_to = (
            fields.Date.from_string(date_to) if date_to else self.date_to
        )
        company_ids = list(dict.fromkeys(
            list(self._ledger_company_ids()) + accounts.mapped('company_id').ids
        ))
        company_ids = [
            cid for cid in company_ids if cid in set(self.env.user.company_ids.ids)
        ]
        report_context = dict(
            self.env.context,
            allowed_company_ids=company_ids,
            cpabooks_tally_drill_account_ids=accounts.ids,
            cpabooks_ca_exp_drill=True,
            cpabooks_tally_report_id=self.id,
            cpabooks_ca_exp_account_ids=accounts.ids,
            cpabooks_ca_exp_metric=metric,
            cpabooks_ca_exp_date_from=(
                fields.Date.to_string(drill_date_from)
                if drill_date_from else False
            ),
            cpabooks_ca_exp_date_to=(
                fields.Date.to_string(drill_date_to)
                if drill_date_to else False
            ),
        )
        vals = {
            'ca_vs_exp_mode': False,
            'view_mode': 'vouchers',
            'target_type': 'account',
            'account_id': accounts[0].id,
            'partner_id': False,
            'master_target_type': 'account',
            'master_account_id': accounts[0].id,
            'master_partner_id': False,
            'combo_account_ids': [(5, 0, 0)],
            'ca_exp_drill_account_ids': [(6, 0, accounts.ids)],
            'ca_exp_drill_metric': metric,
            'voucher_fold': fold_mode,
            'show_branch_wise': bool(branch_wise),
        }
        if drill_date_from:
            vals['date_from'] = drill_date_from
        if drill_date_to:
            vals['date_to'] = drill_date_to
        self.with_context(report_context).write(vals)
        return {
            'type': 'ir.actions.act_window',
            'name': accounts[0].name or _('Ledger Vouchers'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': report_context,
        }

    def action_open_ca_exp_journal_items(
        self, account_ids, metric, date_from=False, date_to=False,
    ):
        """Open the optional raw Journal Items tree for the clicked amount."""
        accounts = self._ca_exp_action_accounts(account_ids)
        labels = {
            'ca_balance': _('CL Balance'),
            'ca_credit': _('CL Credit'),
            'ca_debit': _('CL Debit'),
            'expense_amount': _('Exp Debit'),
        }
        if metric not in labels:
            raise UserError(_('Unknown CL vs. Exp drilldown.'))
        domain = [
            ('account_id', 'in', accounts.ids),
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        drill_date_from = (
            fields.Date.from_string(date_from) if date_from else self.date_from
        )
        drill_date_to = (
            fields.Date.from_string(date_to) if date_to else self.date_to
        )
        if drill_date_to:
            domain.append(('date', '<=', drill_date_to))
        if metric != 'ca_balance' and drill_date_from:
            domain.append(('date', '>=', drill_date_from))
        if metric == 'ca_credit':
            domain.append(('credit', '>', 0))
        elif metric in ('ca_debit', 'expense_amount'):
            domain.append(('debit', '>', 0))
        return {
            'type': 'ir.actions.act_window',
            'name': labels[metric],
            'res_model': 'account.move.line',
            'view_mode': 'tree,form',
            'views': [(False, 'tree'), (False, 'form')],
            'domain': domain,
            'target': 'current',
            'context': {
                'allowed_company_ids': self._ledger_company_ids(),
                'search_default_posted': 1,
                'create': False,
                'cpabooks_ca_exp_drill': True,
                'cpabooks_tally_report_id': self.id,
                'cpabooks_ca_exp_drill_fold': 'journal',
                'cpabooks_ca_exp_account_ids': accounts.ids,
                'cpabooks_ca_exp_metric': metric,
                'cpabooks_ca_exp_date_from': (
                    fields.Date.to_string(drill_date_from)
                    if drill_date_from else False
                ),
                'cpabooks_ca_exp_date_to': (
                    fields.Date.to_string(drill_date_to)
                    if drill_date_to else False
                ),
            },
        }

    def action_open_ca_pass_monthly_jv(self):
        """Open a blank repeatable monthly provision wizard from CL vs. Exp."""
        self.ensure_one()
        company = self.company_id or self.env.company
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        if not journal:
            raise UserError(_('Create a Miscellaneous Operations journal first.'))
        first_date = self.date_from or fields.Date.context_today(self)
        first_date = date_type(
            first_date.year,
            first_date.month,
            monthrange(first_date.year, first_date.month)[1],
        )
        return self._open_jv_wizard({
            'wizard_type': 'pass_monthly',
            'company_id': company.id,
            'journal_id': journal.id,
            'repeat_count': 1,
            'monthly_provision_amount': 0.0,
            'line_ids': [(0, 0, {
                'date': first_date,
                'month_label': first_date.strftime('%b-%Y'),
                'amount': 0.0,
                'name': _('Monthly provision %s') % first_date.strftime('%b-%Y'),
            })],
        }, _('Pass Monthly JV'))

    def action_open_ca_pass_missing_jv(
        self, account_ids, metric='ca_balance',
        date_from=False, date_to=False,
    ):
        """Prepare editable JVs for months missing activity on the clicked ledger."""
        self.ensure_one()
        accounts = self._ca_exp_action_accounts(account_ids)
        company = self.company_id if self.company_id in accounts.mapped('company_id') else (
            accounts[0].company_id
        )
        scoped = accounts.filtered(lambda account: account.company_id == company)
        clicked = scoped[:1]
        is_expense = bool(
            clicked and clicked.user_type_id.internal_group == 'expense'
        )
        related = self.env['account.account']
        if clicked and 'cpabooks_related_account_ids' in clicked._fields:
            related = clicked.cpabooks_related_account_ids.filtered(
                lambda account: account.company_id == company
            )
        if is_expense:
            debit_account = clicked
            credit_account = related.filtered(
                lambda account: account.user_type_id.internal_group == 'liability'
            )[:1]
        else:
            credit_account = clicked
            debit_account = related.filtered(
                lambda account: account.user_type_id.internal_group == 'expense'
            )[:1]

        drill_from = (
            fields.Date.from_string(date_from) if date_from else self.date_from
        )
        drill_to = fields.Date.from_string(date_to) if date_to else self.date_to
        if not drill_from or not drill_to:
            raise UserError(_('Set Date From and Date To first.'))
        if not debit_account or not credit_account:
            selected_ids = set(accounts.ids)
            for row in self._ca_exp_comparison_rows(
                date_from=drill_from, date_to=drill_to,
            ):
                row_ids = set(
                    row['liability_account_ids'] + row['expense_account_ids']
                )
                if not selected_ids.intersection(row_ids):
                    continue
                if not credit_account:
                    credit_account = self.env['account.account'].sudo().browse(
                        row['liability_account_ids']
                    ).filtered(
                        lambda account: account.company_id == company
                    )[:1]
                if not debit_account:
                    debit_account = self.env['account.account'].sudo().browse(
                        row['expense_account_ids']
                    ).filtered(
                        lambda account: account.company_id == company
                    )[:1]
                break

        month_values = {}
        lines = self.env['account.move.line'].search([
            ('account_id', 'in', scoped.ids),
            ('company_id', '=', company.id),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
            ('date', '>=', drill_from),
            ('date', '<=', drill_to),
        ])
        for line in lines:
            key = (line.date.year, line.date.month)
            value = line.debit if is_expense else line.credit
            month_values[key] = month_values.get(key, 0.0) + value
        booked = [value for value in month_values.values() if abs(value) >= 0.005]
        monthly_amount = sum(booked) / len(booked) if booked else 0.0

        missing = []
        cursor = date_type(drill_from.year, drill_from.month, 1)
        while cursor <= drill_to:
            key = (cursor.year, cursor.month)
            if abs(month_values.get(key, 0.0)) < 0.005:
                missing.append(cursor)
            if cursor.month == 12:
                cursor = date_type(cursor.year + 1, 1, 1)
            else:
                cursor = date_type(cursor.year, cursor.month + 1, 1)
        if not missing:
            raise UserError(_('No missing month found in this period.'))

        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        if not journal:
            raise UserError(_('Create a Miscellaneous Operations journal first.'))
        commands = []
        labels = []
        for month_start in missing:
            month_end = date_type(
                month_start.year,
                month_start.month,
                monthrange(month_start.year, month_start.month)[1],
            )
            month_label = month_start.strftime('%b-%Y')
            labels.append(month_label)
            commands.append((0, 0, {
                'date': month_end,
                'month_label': month_label,
                'amount': monthly_amount,
                'debit_account_id': (
                    debit_account.id if debit_account else False
                ),
                'credit_account_id': (
                    credit_account.id if credit_account else False
                ),
                'name': _('Missing month JV %s') % month_label,
            }))
        return self._open_jv_wizard({
            'wizard_type': 'no_bill',
            'company_id': company.id,
            'journal_id': journal.id,
            'debit_account_id': (
                debit_account.id if debit_account else False
            ),
            'credit_account_id': (
                credit_account.id if credit_account else False
            ),
            'monthly_provision_amount': monthly_amount,
            'missed_months_label': ', '.join(labels),
            'line_ids': commands,
        }, _('Pass Missing JV'))

    def action_open_verifications(self):
        self.ensure_one()
        year = self.date_from.year if self.date_from else fields.Date.context_today(self).year
        config = self.env['tally.ledger.verification.config'].get_for_current_user()
        company_ids = self._ledger_company_ids()
        config.with_context(
            verification_report_id=self.id,
            allowed_company_ids=company_ids,
        )._ensure_default_selections()
        wizard = self.env['tally.ledger.verification.wizard'].with_context(
            allowed_company_ids=company_ids,
        ).create({
            'report_id': self.id,
            'config_id': config.id,
            'year': year,
            'date_from': self.date_from,
            'date_to': self.date_to,
            'company_ids': [(6, 0, company_ids or self.env.company.ids)],
            'club_mode': 'monthly',
        })
        wizard.action_refresh()
        return {
            'name': _('Verifications'),
            'type': 'ir.actions.act_window',
            'res_model': 'tally.ledger.verification.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'current',
            'context': {'allowed_company_ids': company_ids},
            'flags': {'mode': 'edit'},
        }

    def action_refresh_after_payment(self):
        """Rebuild voucher HTML after payment wizard closes (deferred from wizard RPC)."""
        self.ensure_one()
        t0 = time.perf_counter()
        self.with_context(cpabooks_skip_ledger_rebuild=True).write(
            self._html_write_vals()
        )
        _logger.info(
            'Tally payment refresh report_id=%s fold=%s took %.2fs',
            self.id, self.voucher_fold or 'vouchers', time.perf_counter() - t0,
        )
        return True

    def action_set_voucher_fold(self, fold_mode):
        self.ensure_one()
        allowed = (
            'vouchers', 'journal_items', 'by_document', 'by_document_all',
            'monthly', 'yearly', 'tables', 'gl_view',
        )
        if fold_mode not in allowed:
            fold_mode = 'vouchers'
        self.write({'voucher_fold': fold_mode})
        return True

    def action_toggle_show_branch_wise(self):
        self.ensure_one()
        self.write({'show_branch_wise': not self.show_branch_wise})
        return True

    def action_toggle_show_all_ledgers(self):
        self.ensure_one()
        self.write({'show_all_ledgers': not self.show_all_ledgers})
        return True

    def _opening_for_company(self, company_id):
        self.ensure_one()
        if not self.date_from or not company_id:
            return 0.0
        domain = self._line_domain() + [
            ('company_id', '=', company_id),
            ('date', '<', self.date_from),
        ]
        rows = self.env['account.move.line'].read_group(
            domain, ['debit', 'credit'], [],
        )
        if not rows:
            return 0.0
        return (rows[0].get('debit') or 0.0) - (rows[0].get('credit') or 0.0)

    def _table_branch_companies(self):
        self.ensure_one()
        company_ids = self._ledger_company_ids()
        Company = self.env['res.company']
        if len(company_ids) <= 1:
            return Company.browse(company_ids)
        move_ids = self._table_ecosystem_move_ids()
        if not move_ids:
            return Company.browse(company_ids).sorted(
                key=lambda c: (c.name or '').lower()
            )
        active_ids = self.env['account.move'].search([
            ('id', 'in', move_ids),
            ('company_id', 'in', company_ids),
        ]).mapped('company_id').ids
        if not active_ids:
            return Company.browse(company_ids).sorted(
                key=lambda c: (c.name or '').lower()
            )
        return Company.browse(sorted(set(active_ids))).sorted(
            key=lambda c: (c.name or '').lower()
        )

    def action_open_table_change_vendor_wizard(self, move_ids):
        self.ensure_one()
        ids = []
        for raw in move_ids or []:
            try:
                val = int(raw)
                if val and val not in ids:
                    ids.append(val)
            except (TypeError, ValueError):
                continue
        if not ids:
            raise UserError(_('Tick CVN on at least one vendor bill or payment voucher.'))
        moves = self.env['account.move'].browse(ids).exists()
        eligible = moves.filtered(lambda m: self._move_cvn_eligible(m))
        if not eligible:
            raise UserError(_('Selected rows are not vendor bills or outbound payment vouchers.'))
        partners = eligible.mapped('partner_id')
        summary = _('%s voucher(s) selected.') % len(eligible)
        if len(partners) == 1:
            summary += '\n' + _('Current vendor: %s') % partners.display_name
        elif partners:
            summary += '\n' + _('Multiple vendors — pick the new vendor below.')
        summary += '\n\n' + '\n'.join(
            '%s — %s (%s)' % (
                move.name or move.ref or _('Voucher'),
                move.partner_id.display_name or '-',
                move.date or '',
            )
            for move in eligible.sorted(lambda m: (m.date or '', m.id))
        )
        return {
            'name': _('Change Vendor Name'),
            'type': 'ir.actions.act_window',
            'res_model': 'tally.ledger.change.vendor.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_report_id': self.id,
                'default_move_ids': [(6, 0, eligible.ids)],
                'default_summary': summary,
            },
        }

    def _tally_filter_table_delete_moves(self, moves):
        """Keep vendor bills. Also keep Purchase-side JVs unless only those were ticked."""
        journals = moves.filtered(lambda m: m.move_type == 'entry')
        if not journals:
            return moves
        purchase_side = journals.filtered(self._tally_is_purchase_side_jv)
        provision_side = journals - purchase_side
        if provision_side:
            return provision_side
        return journals

    def action_delete_table_moves(self, move_ids):
        self.ensure_one()
        ids = []
        for raw in move_ids or []:
            try:
                val = int(raw)
                if val and val not in ids:
                    ids.append(val)
            except (TypeError, ValueError):
                continue
        if not ids:
            raise UserError(_('Select at least one voucher to delete.'))
        moves = self.env['account.move'].browse(ids).exists()
        moves = self._tally_filter_table_delete_moves(moves)
        missing = len(ids) - len(moves)
        if not moves:
            self.with_context(cpabooks_skip_ledger_rebuild=True).write(
                self._html_write_vals()
            )
            raise UserError(
                _('Selected voucher(s) were already deleted. List refreshed.')
            )
        errors = []
        deleted = 0
        for move in moves:
            label = move.name or str(move.id)
            try:
                move = move.exists()
                if not move:
                    continue
                if move.state == 'posted':
                    move.button_draft()
                if move.state != 'cancel':
                    move.button_cancel()
                move.with_context(force_delete=True).unlink()
                deleted += 1
            except Exception as exc:
                errors.append('%s: %s' % (label, exc))
        self.with_context(cpabooks_skip_ledger_rebuild=True).write(
            self._html_write_vals()
        )
        if errors and not deleted:
            raise UserError(
                _('Could not delete vouchers:\n%s') % '\n'.join(errors)
            )
        if errors:
            raise UserError(
                _('Deleted %s voucher(s). Some failed:\n%s') % (
                    deleted, '\n'.join(errors),
                )
            )
        if missing:
            return {
                'warning': _(
                    'Deleted %s voucher(s). %s were already removed.'
                ) % (deleted, missing),
            }
        return True

    def _table_row_merge_lines(self, kind, res_id):
        """Journal items for one Tables parent row (merge sources)."""
        self.ensure_one()
        ecosystem = self._table_ecosystem_move_ids()
        if not ecosystem:
            return self.env['account.move.line']
        AmLine = self.env['account.move.line']
        domain = [
            ('move_id', 'in', ecosystem),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
            ('company_id', 'in', self._ledger_company_ids()),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        kind = kind or 'account'
        res_id = int(res_id or 0)
        if not res_id:
            return AmLine
        if kind == 'account':
            account = self.env['account.account'].browse(res_id)
            matched = self._account_ids_matched(account) or [res_id]
            domain.append(('account_id', 'in', matched))
            return AmLine.search(domain)
        if kind == 'partner':
            partner = self.env['res.partner'].browse(res_id)
            commercial = partner.commercial_partner_id or partner
            move_ids = self.env['account.move'].search([
                ('id', 'in', ecosystem),
                ('commercial_partner_id', '=', commercial.id),
                ('state', '=', 'posted'),
            ]).ids
            if not move_ids:
                return AmLine
            domain.append(('move_id', 'in', move_ids))
            domain.append(
                ('account_id.internal_type', 'not in', ('receivable', 'payable', 'liquidity'))
            )
            return AmLine.search(domain)
        return AmLine

    def action_open_table_merge_wizard(self, selections):
        self.ensure_one()
        if not selections:
            raise UserError(_('Tick Merge on at least one ledger row.'))
        lines = self.env['account.move.line']
        labels = []
        source_account_ids = set()
        for sel in selections:
            kind = sel.get('kind') or 'account'
            res_id = int(sel.get('id') or 0)
            name = (sel.get('name') or '').strip()
            if not res_id:
                continue
            row_lines = self._table_row_merge_lines(kind, res_id)
            if not row_lines:
                continue
            lines |= row_lines
            labels.append(name or '%s:%s' % (kind, res_id))
            if kind == 'account':
                source_account_ids.add(res_id)
        if not lines:
            raise UserError(_('No journal items found for selected ledgers.'))
        available_ids = []
        for item in self._related_ledger_items():
            if item.get('kind') != 'account':
                continue
            acc_id = item.get('id')
            if acc_id and acc_id not in source_account_ids:
                available_ids.append(acc_id)
        for sel in selections:
            if (sel.get('kind') or '') == 'account':
                acc_id = int(sel.get('id') or 0)
                if acc_id and acc_id not in available_ids:
                    available_ids.append(acc_id)
        if not available_ids:
            raise UserError(_('No target ledger available — select account rows or related ledgers.'))
        suggested = self._merge_wizard_suggested_target(lines, available_ids)
        wiz = self.env['tally.ledger.merge.wizard'].create({
            'report_id': self.id,
            'source_names': ', '.join(labels),
            'line_ids': [(6, 0, lines.ids)],
            'related_account_ids': [(6, 0, available_ids)],
            'target_account_id': suggested,
        })
        return {
            'name': _('Merge ledger'),
            'type': 'ir.actions.act_window',
            'res_model': 'tally.ledger.merge.wizard',
            'res_id': wiz.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _journal_items_move_ids(self):
        """Moves for the active ledger chip — all voucher lines shown below."""
        self.ensure_one()
        move_ids = []
        if self.target_type == 'account' and self.account_id:
            matched = self._matched_account_ids()
            scope = (
                self._table_ecosystem_move_ids()
                if self._is_related_view()
                else list(self._expanded_master_move_ids())
            )
            if not scope and self.master_partner_id:
                scope = self._strict_scope_move_ids()
            move_ids = self._chip_moves_for_account(matched, scope)
        elif self.target_type == 'partner' and self.partner_id:
            move_ids = self._related_line_move_ids()
        if self._combo_applies_to_voucher_view():
            combo_ids = set(self._combo_filter_move_ids())
            if combo_ids:
                move_ids = [mid for mid in move_ids if mid in combo_ids]
        return move_ids or [0]

    def _journal_items_line_domain(self):
        self.ensure_one()
        move_ids = self._journal_items_move_ids()
        if not move_ids:
            return [('id', '=', False)]
        domain = [
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        return domain

    def _journal_items_lines(self):
        self.ensure_one()
        return self.env['account.move.line'].search(
            self._journal_items_line_domain(),
            order='date, move_id, id',
        )

    def _journal_items_by_document_groups(self):
        self.ensure_one()
        groups = OrderedDict()
        for line in self._journal_items_lines():
            mid = line.move_id.id
            if mid not in groups:
                move = line.move_id
                desc = (move.ref or '').strip()
                if not desc and move.partner_id:
                    desc = move.partner_id.display_name
                groups[mid] = {
                    'move': move,
                    'date': line.date,
                    'doc_no': move.name or '',
                    'description': desc,
                    'vch_type': self._vch_type(move),
                    'debit': 0.0,
                    'credit': 0.0,
                    'lines': [],
                }
            bucket = groups[mid]
            bucket['debit'] += line.debit or 0.0
            bucket['credit'] += line.credit or 0.0
            bucket['lines'].append(line)
        return list(groups.values())

    def _ji_search_blob(self, *parts):
        return ' '.join(str(part or '') for part in parts).lower()

    def _ji_search_attr(self, *parts):
        return ' data-search-text="%s"' % self._esc(self._ji_search_blob(*parts))

    def _ji_dr_cr_attrs(self, debit=0.0, credit=0.0):
        return ' data-line-debit="%s" data-line-credit="%s"' % (
            round(debit or 0.0, 6),
            round(credit or 0.0, 6),
        )

    def _journal_items_toolbar_html(self, by_document=False):
        doc_toggle = ''
        if by_document:
            doc_toggle = (
                '<button type="button" class="cpa_tally_doc_fold_toggle">'
                '%s</button>'
            ) % self._esc(_('Expand all documents'))
        return (
            '<div class="cpa_tally_ji_toolbar">'
            '<label class="cpa_tally_ji_search_wrap">'
            '<span class="cpa_tally_ji_search_label">%s</span>'
            '<input type="search" class="cpa_tally_ji_search_input" '
            'placeholder="%s" autocomplete="off"/>'
            '</label>'
            '%s'
            '<span class="cpa_tally_ji_dr_cr_toggle">'
            '<button type="button" class="cpa_tally_ji_dr_cr_btn" '
            'data-dr-cr-filter="credit">%s</button>'
            '<button type="button" class="cpa_tally_ji_dr_cr_btn" '
            'data-dr-cr-filter="debit">%s</button>'
            '<button type="button" class="cpa_tally_ji_dr_cr_btn cpa_tally_ji_dr_cr_exit" '
            'data-dr-cr-filter="all" style="display:none;">%s</button>'
            '</span>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_ji_select_filtered">'
            '%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_ji_merge_selected">'
            '%s</a>'
            '<a href="#" class="cpa_tally_table_toolbar_btn cpa_tally_ji_delete_selected">'
            '%s</a>'
            '</div>'
        ) % (
            self._esc(_('Search')),
            self._esc(_('e.g. vat, etisalat, bill...')),
            doc_toggle,
            self._esc(_('Show Credit')),
            self._esc(_('Show Debit')),
            self._esc(_('Exit Dr. Cr.')),
            self._esc(_('Select filtered')),
            self._esc(_('Merge selected lines')),
            self._esc(_('Delete')),
        )

    def _journal_line_merge_available_accounts(self, lines):
        self.ensure_one()
        source_ids = set(lines.mapped('account_id').ids)
        available_ids = []
        for item in self._related_ledger_items():
            if item.get('kind') != 'account':
                continue
            acc_id = item.get('id')
            if acc_id and acc_id not in available_ids:
                available_ids.append(acc_id)
        for acc_id in source_ids:
            if acc_id and acc_id not in available_ids:
                available_ids.append(acc_id)
        if self.account_id and self.account_id.id not in available_ids:
            available_ids.append(self.account_id.id)
        return available_ids

    def _merge_wizard_suggested_target(self, lines, available_ids):
        """Pick a default merge target, preferring related ledgers over source accounts."""
        self.ensure_one()
        source_ids = set(lines.mapped('account_id').ids)
        candidates = [aid for aid in available_ids if aid not in source_ids]
        if not candidates:
            return False
        amounts = {}
        for line in lines:
            acc = line.account_id
            if not acc:
                continue
            amounts[acc.id] = amounts.get(acc.id, 0.0) + abs(line.balance or 0.0)
        suggested = False
        best = -1.0
        for acc_id in candidates:
            amt = amounts.get(acc_id, 0.0)
            if amt > best:
                best = amt
                suggested = acc_id
        return suggested or candidates[0]

    def action_open_journal_line_merge_wizard(self, line_ids):
        self.ensure_one()
        try:
            ids = [int(x) for x in (line_ids or []) if x]
        except (TypeError, ValueError):
            ids = []
        lines = self.env['account.move.line'].browse(ids).exists()
        if not lines:
            raise UserError(_('Tick at least one journal line to merge.'))
        available_ids = self._journal_line_merge_available_accounts(lines)
        if not available_ids:
            raise UserError(_('No target ledger available for merge.'))
        suggested = self._merge_wizard_suggested_target(lines, available_ids)
        account_labels = ', '.join(
            sorted(set(lines.mapped('account_id.display_name')))
        )
        wiz = self.env['tally.ledger.merge.wizard'].create({
            'report_id': self.id,
            'source_names': account_labels,
            'line_ids': [(6, 0, lines.ids)],
            'related_account_ids': [(6, 0, available_ids)],
            'target_account_id': suggested,
        })
        return {
            'name': _('Merge ledger'),
            'type': 'ir.actions.act_window',
            'res_model': 'tally.ledger.merge.wizard',
            'res_id': wiz.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _build_journal_items_html(self):
        self.ensure_one()
        lines = self._journal_items_lines()
        body = []
        total_dr = 0.0
        total_cr = 0.0
        for line in lines:
            move = line.move_id
            total_dr += line.debit or 0.0
            total_cr += line.credit or 0.0
            acct = line.account_id.display_name if line.account_id else ''
            label = line.name or ''
            partner = line.partner_id.display_name if line.partner_id else ''
            doc_no = move.name or ''
            fdate = self._fmt_date(line.date)
            body.append(
                '<tr class="cpa_tally_ji_row" data-line-id="%s" data-move-id="%s"%s%s>'
                '<td class="cpa_tally_ji_sel">'
                '<input type="checkbox" class="cpa_tally_ji_line_check" '
                'data-line-id="%s" data-move-id="%s"/>'
                '</td>'
                '<td class="o-tally-date">%s</td>'
                '<td class="o-tally-no">%s</td>'
                '<td class="cpa_tally_ji_acct">%s</td>'
                '<td class="o-tally-part">%s</td>'
                '<td class="cpa_tally_ji_partner">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '</tr>' % (
                    line.id,
                    move.id,
                    self._ji_search_attr(fdate, doc_no, acct, label, partner, line.debit, line.credit),
                    self._ji_dr_cr_attrs(line.debit, line.credit),
                    line.id,
                    move.id,
                    self._esc(fdate),
                    self._esc(doc_no),
                    self._esc(acct),
                    self._esc(label),
                    self._esc(partner),
                    self._esc(self._fmt_dash(line.debit)),
                    self._esc(self._fmt_dash(line.credit)),
                )
            )
        if not body:
            body.append(
                '<tr><td colspan="8" class="o-tally-empty">'
                '%s</td></tr>' % self._esc(_('No journal items in this period.'))
            )
        return (
            '%s'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_ji_table">'
            '<thead><tr>'
            '<th class="cpa_tally_ji_sel">'
            '<input type="checkbox" class="cpa_tally_ji_sel_all"/>'
            '</th>'
            '<th>%s</th><th>%s</th><th>%s</th><th>%s</th>'
            '<th>%s</th><th>%s</th><th>%s</th>'
            '</tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot>'
            '<tr class="o-tally-foot o-tally-grand">'
            '<td></td><td colspan="5" class="o-tally-foot-label">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '</tr>'
            '</tfoot>'
            '</table>'
        ) % (
            self._journal_items_toolbar_html(),
            self._esc(_('Date')),
            self._esc(_('Document No')),
            self._esc(_('Account')),
            self._esc(_('Label')),
            self._esc(_('Partner')),
            self._esc(_('Debit')),
            self._esc(_('Credit')),
            ''.join(body),
            self._esc(_('Grand Total :')),
            self._esc(self._fmt_dash(total_dr)),
            self._esc(self._fmt_dash(total_cr)),
        )

    def _build_by_document_html(self):
        self.ensure_one()
        groups = self._journal_items_by_document_groups()
        body = []
        total_dr = 0.0
        total_cr = 0.0
        for group in groups:
            move = group['move']
            doc_key = 'doc-%s' % move.id
            total_dr += group['debit']
            total_cr += group['credit']
            body.append(
                '<tr class="cpa_tally_doc_parent" data-doc-key="%s" data-move-id="%s"%s%s>'
                '<td class="cpa_tally_ji_sel">'
                '<input type="checkbox" class="cpa_tally_doc_check" '
                'data-doc-key="%s" data-move-id="%s"/>'
                '</td>'
                '<td class="o-tally-date">%s</td>'
                '<td class="o-tally-no">%s</td>'
                '<td class="o-tally-type">%s</td>'
                '<td class="cpa_tally_doc_desc" colspan="2">'
                '<b>%s</b>'
                '</td>'
                '<td class="o-tally-amt cpa_tally_doc_total">'
                '<b>%s</b>'
                '</td>'
                '<td class="o-tally-amt cpa_tally_doc_total">'
                '<b>%s</b>'
                '</td>'
                '</tr>' % (
                    doc_key,
                    move.id,
                    self._ji_search_attr(
                        self._fmt_date(group['date']),
                        group['doc_no'],
                        group['vch_type'],
                        group['description'] or group['doc_no'],
                    ),
                    self._ji_dr_cr_attrs(group['debit'], group['credit']),
                    doc_key,
                    move.id,
                    self._esc(self._fmt_date(group['date'])),
                    self._esc(group['doc_no']),
                    self._esc(group['vch_type']),
                    self._esc(group['description'] or group['doc_no']),
                    self._esc(self._fmt_dash(group['debit'])),
                    self._esc(self._fmt_dash(group['credit'])),
                )
            )
            for line in group['lines']:
                acct = line.account_id.display_name if line.account_id else ''
                label = line.name or ''
                body.append(
                    '<tr class="cpa_tally_doc_line o-tally-fold-collapsed" '
                    'data-doc-key="%s" data-line-id="%s" data-move-id="%s"%s%s>'
                    '<td class="cpa_tally_ji_sel">'
                    '<input type="checkbox" class="cpa_tally_ji_line_check" '
                    'data-line-id="%s" data-doc-key="%s" data-move-id="%s"/>'
                    '</td>'
                    '<td class="o-tally-date"></td>'
                    '<td class="o-tally-no"></td>'
                    '<td class="o-tally-type"></td>'
                    '<td class="cpa_tally_ji_acct">%s</td>'
                    '<td class="o-tally-part">%s</td>'
                    '<td class="o-tally-amt">%s</td>'
                    '<td class="o-tally-amt">%s</td>'
                    '</tr>' % (
                        doc_key,
                        line.id,
                        move.id,
                        self._ji_search_attr(acct, label, line.debit, line.credit),
                        self._ji_dr_cr_attrs(line.debit, line.credit),
                        line.id,
                        doc_key,
                        move.id,
                        self._esc(acct),
                        self._esc(label),
                        self._esc(self._fmt_dash(line.debit)),
                        self._esc(self._fmt_dash(line.credit)),
                    )
                )
        if not body:
            body.append(
                '<tr><td colspan="8" class="o-tally-empty">'
                '%s</td></tr>' % self._esc(_('No documents in this period.'))
            )
        return (
            '%s'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_doc_table">'
            '<thead><tr>'
            '<th class="cpa_tally_ji_sel">'
            '<input type="checkbox" class="cpa_tally_ji_sel_all"/>'
            '</th>'
            '<th>%s</th><th>%s</th><th>%s</th>'
            '<th colspan="2">%s</th>'
            '<th>%s</th><th>%s</th>'
            '</tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot>'
            '<tr class="o-tally-foot o-tally-grand">'
            '<td></td><td colspan="5" class="o-tally-foot-label">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '</tr>'
            '</tfoot>'
            '</table>'
        ) % (
            self._journal_items_toolbar_html(by_document=True),
            self._esc(_('Date')),
            self._esc(_('Document No')),
            self._esc(_('Type')),
            self._esc(_('Description / Account / Label')),
            self._esc(_('Debit')),
            self._esc(_('Credit')),
            ''.join(body),
            self._esc(_('Grand Total :')),
            self._esc(self._fmt_dash(total_dr)),
            self._esc(self._fmt_dash(total_cr)),
        )

    def action_open_move(self, move_id):
        try:
            move_id = int(move_id)
        except (TypeError, ValueError):
            raise UserError(_('Invalid voucher reference.'))
        move = self.env['account.move'].browse(move_id).exists()
        if not move:
            raise UserError(
                _('This voucher was deleted or no longer exists. Refresh the table.')
            )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Voucher'),
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _account_for_company(self, account, company):
        if not account or not company:
            return self.env['account.account']
        if account.company_id.id == company.id:
            return account
        same = self.env['account.account'].search([
            ('code', '=', account.code),
            ('name', '=', account.name),
            ('company_id', '=', company.id),
            ('deprecated', '=', False),
        ], limit=1)
        if same:
            return same
        return self.env['account.account'].search([
            ('code', '=', account.code),
            ('company_id', '=', company.id),
            ('deprecated', '=', False),
        ], limit=1)

    def _bill_jv_source(self):
        self.ensure_one()
        items = self._related_ledger_items()
        vendor = self.env['res.partner']
        expense = self.env['account.account']
        accrued = self.env['account.account']
        for item in items:
            type_label, _table_key = self._classify_ledger_type(item)
            if item.get('kind') == 'partner' and not vendor:
                vendor = self.env['res.partner'].browse(item['id'])
            elif item.get('kind') == 'account':
                acc = self.env['account.account'].browse(item['id'])
                if type_label == _('Expense') and not expense:
                    expense = acc
                elif type_label == _('Provision') and not accrued:
                    accrued = acc
        for acc in (self.master_account_id, self.account_id):
            if not acc:
                continue
            label, _key = self._classify_ledger_type({
                'kind': 'account',
                'id': acc.id,
                'name': acc.name,
            })
            if label == _('Expense'):
                expense = acc
            elif label == _('Provision'):
                accrued = acc
        if self.master_partner_id and not vendor:
            vendor = self.master_partner_id
        if self.partner_id and self.target_type == 'partner':
            vendor = self.partner_id
        return vendor, expense, accrued

    def _normalize_jv_accounts(self, expense, accrued):
        """Ensure expense is debit side and provision/accrued is credit side."""
        if not expense or not accrued:
            return expense, accrued
        exp_label, _key = self._classify_ledger_type({
            'kind': 'account',
            'id': expense.id,
            'name': expense.name,
        })
        acc_label, _key = self._classify_ledger_type({
            'kind': 'account',
            'id': accrued.id,
            'name': accrued.name,
        })
        if exp_label == _('Provision') and acc_label == _('Expense'):
            return accrued, expense
        return expense, accrued

        return expense, accrued

    def _jv_wizard_accounts(self):
        self.ensure_one()
        company = self.company_id or self.env.company
        vendor, expense, accrued = self._bill_jv_source()
        if not vendor:
            raise UserError(_('No vendor found in this table to build JVs from bills.'))
        expense = self._account_for_company(expense, company)
        accrued = self._account_for_company(accrued, company)
        expense, accrued = self._normalize_jv_accounts(expense, accrued)
        return company, vendor, expense, accrued

    def _open_jv_wizard(self, wizard_vals, title):
        wizard_vals.setdefault('report_id', self.id)
        wizard = self.env['tally.ledger.bill.jv.wizard'].create(wizard_vals)
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': 'tally.ledger.bill.jv.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _pass_monthly_start_idx(self, vendor_untaxed, year):
        self.ensure_one()
        missed = [
            idx for idx in range(12)
            if self._month_in_table_period(year, idx + 1)
            and abs(vendor_untaxed[idx]) < 0.00001
        ]
        if missed:
            return missed[0]
        for idx in range(11, -1, -1):
            if abs(vendor_untaxed[idx]) >= 0.00001:
                return min(idx + 1, 11)
        return 0

    def action_open_bill_jv_wizard(self):
        self.ensure_one()
        company, vendor, expense, accrued = self._jv_wizard_accounts()
        stats = self._vendor_bill_stats(vendor)
        month_names = (
            'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
            'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
        )
        year = self._table_year()
        line_cmds = []
        for idx, amount in enumerate(stats.get('untaxed') or []):
            if abs(amount or 0.0) < 0.00001:
                continue
            last_day = monthrange(year, idx + 1)[1]
            month_label = '%s-%s' % (month_names[idx], year)
            line_cmds.append((0, 0, {
                'date': date_type(year, idx + 1, last_day),
                'month_label': month_label,
                'amount': abs(amount),
                'debit_account_id': expense.id if expense else False,
                'credit_account_id': accrued.id if accrued else False,
                'name': _('Expense as per vendor bill %s %s') % (
                    vendor.name or '', month_label,
                ),
            }))
        if not line_cmds:
            raise UserError(_('No vendor bill amounts in this period to create JVs.'))
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        return self._open_jv_wizard({
            'wizard_type': 'vendor_bill',
            'company_id': company.id,
            'journal_id': journal.id if journal else False,
            'partner_id': vendor.id,
            'debit_account_id': expense.id if expense else False,
            'credit_account_id': accrued.id if accrued else False,
            'line_ids': line_cmds,
        }, _('Create JV as per Vendor Bill'))

    def action_open_year_closing_jv_wizard(self):
        self.ensure_one()
        company, vendor, expense, accrued = self._jv_wizard_accounts()
        purchase_rows, expense_merged, _rows, _other = self._collect_table_rows()
        analysis = self._table_jv_analysis(purchase_rows, expense_merged)
        closing = analysis['year_closing']
        if abs(closing) < 0.00001:
            raise UserError(_('Year closing difference is zero — nothing to post.'))
        year = analysis['year']
        close_date = self.date_to or date_type(year, 12, 31)
        if hasattr(close_date, 'date'):
            close_date = close_date.date()
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        sign_word = _('plus') if closing >= 0 else _('minus')
        label = _('Year closing JV %s (%s) %s') % (
            vendor.name or '', year, sign_word,
        )
        return self._open_jv_wizard({
            'wizard_type': 'year_closing',
            'company_id': company.id,
            'journal_id': journal.id if journal else False,
            'partner_id': vendor.id,
            'debit_account_id': expense.id if expense else False,
            'credit_account_id': accrued.id if accrued else False,
            'difference_amount': closing,
            'monthly_provision_amount': analysis['monthly_provision'],
            'line_ids': [(0, 0, {
                'date': close_date,
                'month_label': _('Year closing %s') % year,
                'amount': abs(closing),
                'debit_account_id': expense.id if expense else False,
                'credit_account_id': accrued.id if accrued else False,
                'name': label,
            })],
        }, _('Create JV for Year Closing'))

    def action_open_pass_monthly_jv_wizard(self):
        self.ensure_one()
        company, vendor, expense, accrued = self._jv_wizard_accounts()
        purchase_rows, expense_merged, _rows, _other = self._collect_table_rows()
        analysis = self._table_jv_analysis(purchase_rows, expense_merged)
        monthly = analysis['monthly_provision']
        if abs(monthly) < 0.00001:
            raise UserError(_('No monthly provision amount from last 3 vendor bills.'))
        year = analysis['year']
        month_names = analysis['month_names']
        start_idx = self._pass_monthly_start_idx(analysis['vendor_untaxed'], year)
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        line_cmds = []
        repeat = 1
        for offset in range(repeat):
            idx = min(start_idx + offset, 11)
            last_day = monthrange(year, idx + 1)[1]
            month_label = '%s-%s' % (month_names[idx], year)
            line_cmds.append((0, 0, {
                'date': date_type(year, idx + 1, last_day),
                'month_label': month_label,
                'amount': monthly,
                'debit_account_id': expense.id if expense else False,
                'credit_account_id': accrued.id if accrued else False,
                'name': _('Monthly provision %s %s') % (vendor.name or '', month_label),
            }))
        return self._open_jv_wizard({
            'wizard_type': 'pass_monthly',
            'company_id': company.id,
            'journal_id': journal.id if journal else False,
            'partner_id': vendor.id,
            'debit_account_id': expense.id if expense else False,
            'credit_account_id': accrued.id if accrued else False,
            'repeat_count': 1,
            'monthly_provision_amount': monthly,
            'line_ids': line_cmds,
        }, _('Pass monthly JV'))

    def action_open_no_bill_jv_wizard(self):
        self.ensure_one()
        company, vendor, expense, accrued = self._jv_wizard_accounts()
        purchase_rows, expense_merged, _rows, _other = self._collect_table_rows()
        analysis = self._table_jv_analysis(purchase_rows, expense_merged)
        missed = analysis.get('missed_labels') or []
        monthly = analysis.get('monthly_provision') or 0.0
        if not missed:
            raise UserError(_('All months in this period already have vendor bills.'))
        if abs(monthly) < 0.00001:
            raise UserError(_('No booked bill amounts to average — post vendor bills first.'))
        year = analysis['year']
        month_names = analysis['month_names']
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        line_cmds = []
        for month_name in missed:
            try:
                idx = month_names.index(month_name)
            except ValueError:
                continue
            last_day = monthrange(year, idx + 1)[1]
            month_label = '%s-%s' % (month_name, year)
            line_cmds.append((0, 0, {
                'date': date_type(year, idx + 1, last_day),
                'month_label': month_label,
                'amount': monthly,
                'debit_account_id': expense.id if expense else False,
                'credit_account_id': accrued.id if accrued else False,
                'name': _('No bill JV %s %s') % (vendor.name or '', month_label),
            }))
        if not line_cmds:
            raise UserError(_('No months without bills in this period.'))
        return self._open_jv_wizard({
            'wizard_type': 'no_bill',
            'company_id': company.id,
            'journal_id': journal.id if journal else False,
            'partner_id': vendor.id,
            'debit_account_id': expense.id if expense else False,
            'credit_account_id': accrued.id if accrued else False,
            'monthly_provision_amount': monthly,
            'missed_months_label': ', '.join(missed),
            'line_ids': line_cmds,
        }, _('Create JV has no bill'))

    def _mej_adj_accrued_general(self, company):
        """Best-effort: Accrued general, else any ledger with 'general' in the name."""
        Account = self.env['account.account']
        base = [
            ('company_id', '=', company.id),
            ('deprecated', '=', False),
        ]
        for domain in (
            base + [('name', 'ilike', 'accrued general')],
            base + [('name', 'ilike', 'general accrued')],
            base + [('name', 'ilike', 'accrued'), ('name', 'ilike', 'general')],
            base + [('name', 'ilike', 'general')],
        ):
            found = Account.search(domain, order='name', limit=1)
            if found:
                return found
        return Account.browse()

    def action_open_mej_adj_jv_wizard(self):
        """Same popup as vendor-bill JV — open even if a ledger is missing."""
        self.ensure_one()
        company = self.company_id or self.env.company
        vendor = self.env['res.partner']
        expense = self.env['account.account']
        accrued = self.env['account.account']
        try:
            company, vendor, expense, accrued = self._jv_wizard_accounts()
        except UserError:
            vendor, expense, accrued = self._bill_jv_source()
            expense = self._account_for_company(expense, company)
            accrued = self._account_for_company(accrued, company)
        if not accrued and self.account_id and self._is_accrual_account(self.account_id):
            accrued = self._account_for_company(self.account_id, company)
        if not accrued and self.master_account_id and self._is_accrual_account(
            self.master_account_id,
        ):
            accrued = self._account_for_company(self.master_account_id, company)
        general = self._mej_adj_accrued_general(company)
        year = self._table_year()
        month_names = self._table_month_names()
        flags = self._no_bill_jv_passed_month_flags()
        journal = self.env['account.journal'].search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
        line_cmds = []
        labels = []
        for idx, month_name in enumerate(month_names):
            if not self._month_in_table_period(year, idx + 1):
                continue
            amount = abs(self._no_bill_jv_month_amount(
                vendor, month_name, year,
            ) or 0.0)
            if amount < 0.00001 and not flags[idx]:
                continue
            last_day = monthrange(year, idx + 1)[1]
            month_label = '%s-%s' % (month_name, year)
            labels.append(month_label)
            line_cmds.append((0, 0, {
                'date': date_type(year, idx + 1, last_day),
                'month_label': month_label,
                'amount': amount,
                'debit_account_id': accrued.id if accrued else False,
                'credit_account_id': general.id if general else False,
                'name': _('MEJ Adj %s %s') % (
                    accrued.name or _('Accrued'), month_label,
                ),
            }))
        if not line_cmds:
            for idx, month_name in enumerate(month_names):
                if not self._month_in_table_period(year, idx + 1):
                    continue
                last_day = monthrange(year, idx + 1)[1]
                month_label = '%s-%s' % (month_name, year)
                labels.append(month_label)
                line_cmds.append((0, 0, {
                    'date': date_type(year, idx + 1, last_day),
                    'month_label': month_label,
                    'amount': 0.0,
                    'debit_account_id': accrued.id if accrued else False,
                    'credit_account_id': general.id if general else False,
                    'name': _('MEJ Adj %s %s') % (
                        accrued.name or _('Accrued'), month_label,
                    ),
                }))
        return self._open_jv_wizard({
            'wizard_type': 'mej_adj',
            'company_id': company.id,
            'journal_id': journal.id if journal else False,
            'partner_id': vendor.id if vendor else False,
            'debit_account_id': accrued.id if accrued else False,
            'credit_account_id': general.id if general else False,
            'missed_months_label': ', '.join(labels),
            'single_date': False,
            'line_ids': line_cmds,
        }, _('MEJ Adj'))

    def action_sync_company_report(self):
        self.ensure_one()
        if not self._ledger_scope_stale():
            return False
        company_ids = self._ledger_company_ids()
        vals = {}
        active = self.env.company.id
        if active in company_ids and self.company_id.id != active:
            vals['company_id'] = active
        elif company_ids and self.company_id.id not in company_ids:
            vals['company_id'] = company_ids[0]
        vals.update(self._html_write_vals())
        self.with_context(cpabooks_skip_ledger_rebuild=True).write(vals)
        return True

    @api.model
    def _period_preset_dates(self, preset):
        today = fields.Date.context_today(self)
        if hasattr(today, 'date'):
            today = today.date()
        if preset == 'last_month':
            if today.month == 1:
                year, month = today.year - 1, 12
            else:
                year, month = today.year, today.month - 1
            return (
                date_type(year, month, 1),
                date_type(year, month, monthrange(year, month)[1]),
            )
        if preset == 'last_year':
            year = today.year - 1
            return date_type(year, 1, 1), date_type(year, 12, 31)
        if preset == 'before_last_year':
            year = today.year - 2
            return date_type(year, 1, 1), date_type(year, 12, 31)
        return self.date_from, self.date_to

    def action_toggle_period(self):
        self.ensure_one()
        current = self.period_preset or ''
        if current not in PERIOD_CYCLE:
            nxt = 'last_month'
        else:
            nxt = PERIOD_CYCLE[(PERIOD_CYCLE.index(current) + 1) % len(PERIOD_CYCLE)]
        date_from, date_to = self._period_preset_dates(nxt)
        self.write({
            'period_preset': nxt,
            'date_from': date_from,
            'date_to': date_to,
        })
        return True

    def action_change_ledger(self):
        self.ensure_one()
        self.write({
            'view_mode': 'search',
            'target_type': False,
            'account_id': False,
            'partner_id': False,
            'master_target_type': False,
            'master_account_id': False,
            'master_partner_id': False,
            'combo_account_ids': [(5, 0, 0)],
        })
        return True

    def _open_yearly(self, domain, group_by='partner', heading=None):
        self.ensure_one()
        return self.env['account.move.yearly.summary'].action_open_from_domain(
            domain,
            group_by=group_by,
            heading=heading or '',
            date_from=self.date_from,
            date_to=self.date_to,
            tally_ledger_id=self.id,
            period_preset=self.period_preset,
        )

    def _yearly_summary_domain(self):
        self.ensure_one()
        domain = [
            ('company_id', 'in', self._ledger_company_ids()),
            ('state', '!=', 'cancel'),
            ('move_type', 'in', [
                'in_invoice', 'in_refund', 'out_invoice', 'out_refund',
            ]),
        ]
        if self.partner_id:
            commercial = self.partner_id.commercial_partner_id or self.partner_id
            domain.append(('commercial_partner_id', '=', commercial.id))
        elif self.account_id:
            domain.append(('line_ids.account_id', 'in', self._matched_account_ids()))
        if self.date_from:
            domain.append(('date', '>=', fields.Date.to_string(self.date_from)))
        if self.date_to:
            domain.append(('date', '<=', fields.Date.to_string(self.date_to)))
        return domain

    def _base_line_domain(self):
        self.ensure_one()
        domain = [
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        if self.target_type == 'partner' and self.partner_id:
            domain.extend(self._partner_aml_domain())
            return domain
        if self.account_id:
            domain.append(('account_id', 'in', self._matched_account_ids()))
        return domain

    def _ledger_wise_line_domain(self):
        self.ensure_one()
        domain = self._base_line_domain()
        if self.target_type == 'partner' and self.partner_id:
            domain = domain + [
                ('account_id.internal_type', 'not in', ('receivable', 'payable')),
            ]
        if self.date_from:
            domain.append(('date', '>=', fields.Date.to_string(self.date_from)))
        if self.date_to:
            domain.append(('date', '<=', fields.Date.to_string(self.date_to)))
        return domain

    def action_yearly_summary(self):
        self.ensure_one()
        from odoo.exceptions import UserError
        if not self.partner_id and not self.account_id:
            raise UserError(_('Select a ledger first.'))
        if 'account.move.yearly.summary' not in self.env:
            raise UserError(_('Yearly Summary is not available on this database.'))
        return self._open_yearly(self._yearly_summary_domain())

    def action_ledger_wise(self):
        self.ensure_one()
        from odoo.exceptions import UserError
        if not self.partner_id and not self.account_id:
            raise UserError(_('Select a ledger first.'))
        if 'account.move.yearly.summary' not in self.env:
            raise UserError(_('Yearly Summary is not available on this database.'))
        return self._open_yearly(self._ledger_wise_line_domain(), group_by='ledger')

    def _cross_check_hop_account(self, account):
        if not account or account.internal_type == 'liquidity':
            return False
        if account.internal_type in ('receivable', 'payable'):
            return False
        return account.user_type_id.internal_group in (
            'income', 'expense', 'liability', 'asset',
        )

    def _cross_check_partners(self):
        self.ensure_one()
        Partner = self.env['res.partner']
        if self.partner_id:
            return self.partner_id.commercial_partner_id or self.partner_id
        seed_ids = self._associated_move_ids()
        if not seed_ids:
            return Partner
        partners = self.env['account.move.line'].search([
            ('move_id', 'in', seed_ids),
            ('partner_id', '!=', False),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ], limit=8000).mapped('partner_id')
        commercials = partners.mapped('commercial_partner_id') | partners
        return commercials[:40]

    def _cross_check_control_accounts(self):
        self.ensure_one()
        partners = self._cross_check_partners()
        if not partners:
            return self.env['account.account']
        companies = self.env['res.company'].browse(self._ledger_company_ids())
        accounts = self.env['account.account']
        AmLine = self.env['account.move.line']
        date_domain = []
        if self.date_from:
            date_domain.append(('date', '>=', self.date_from))
        if self.date_to:
            date_domain.append(('date', '<=', self.date_to))
        for partner in partners:
            for company in companies:
                rec = partner.with_company(company)
                payable = rec.property_account_payable_id
                if payable and payable.company_id.id == company.id:
                    accounts |= payable
                if rec.customer_rank:
                    receivable = rec.property_account_receivable_id
                    if receivable and receivable.company_id.id == company.id:
                        accounts |= receivable
        used = AmLine.search([
            ('partner_id', 'child_of', partners.ids),
            ('account_id.internal_type', 'in', ('payable', 'receivable')),
            ('company_id', 'in', companies.ids),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ] + date_domain, limit=8000).mapped('account_id')
        accounts |= used
        if not accounts.filtered(lambda acc: acc.internal_type == 'payable'):
            accounts |= self.env['account.account'].search([
                ('company_id', 'in', companies.ids),
                ('internal_type', '=', 'payable'),
                ('deprecated', '=', False),
                '|',
                ('name', 'ilike', 'payable'),
                ('name', 'ilike', 'creditor'),
            ], limit=5)
        return accounts

    def _associated_move_ids(self):
        self.ensure_one()
        domain = self._base_line_domain()
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        lines = self.env['account.move.line'].search(domain, limit=20000)
        return lines.mapped('move_id').ids

    def _cross_check_move_ids(self):
        self.ensure_one()
        seed_ids = self._associated_move_ids()
        if not seed_ids:
            return []
        companies = self._ledger_company_ids()
        AmLine = self.env['account.move.line']
        date_domain = []
        if self.date_from:
            date_domain.append(('date', '>=', self.date_from))
        if self.date_to:
            date_domain.append(('date', '<=', self.date_to))
        on_seed = AmLine.search([
            ('move_id', 'in', seed_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', companies),
        ] + date_domain, limit=50000)
        hop_ids = on_seed.mapped('account_id').filtered(
            self._cross_check_hop_account
        ).ids
        move_ids = set(seed_ids)
        if hop_ids:
            extra_domain = [
                ('account_id', 'in', hop_ids),
                ('company_id', 'in', companies),
                ('parent_state', '=', 'posted'),
                ('display_type', '=', False),
            ] + date_domain
            if self.partner_id:
                extra_domain.append(
                    ('partner_id', 'in', [False, self.partner_id.id])
                )
            extra = AmLine.search(extra_domain, limit=20000)
            move_ids.update(extra.mapped('move_id').ids)
        controls = self._cross_check_control_accounts()
        partners = self._cross_check_partners()
        if controls and partners:
            pay_domain = [
                ('account_id', 'in', controls.ids),
                ('partner_id', 'child_of', partners.ids),
                ('company_id', 'in', companies),
                ('parent_state', '=', 'posted'),
                ('display_type', '=', False),
            ] + date_domain
            pay_lines = AmLine.search(pay_domain, limit=20000)
            move_ids.update(pay_lines.mapped('move_id').ids)
        return list(move_ids)

    def _cross_check_line_domain(self):
        self.ensure_one()
        move_ids = self._cross_check_move_ids()
        domain = [
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        if move_ids:
            domain.append(('move_id', 'in', move_ids))
        else:
            domain.append(('id', '=', False))
        if self.date_from:
            domain.append(('date', '>=', fields.Date.to_string(self.date_from)))
        if self.date_to:
            domain.append(('date', '<=', fields.Date.to_string(self.date_to)))
        return domain

    def action_general_ledger(self):
        self.ensure_one()
        from odoo.exceptions import UserError
        if not self.partner_id and not self.account_id:
            raise UserError(_('Select a ledger first.'))
        if 'account.move.yearly.summary' not in self.env:
            raise UserError(_('General Ledger is not available on this database.'))
        label = self.partner_id.name or self.account_id.display_name or _('Ledger')
        return self._open_yearly(
            self._cross_check_line_domain(),
            group_by='general_ledger',
            heading=label,
        )

    def action_cross_check_me(self):
        self.ensure_one()
        from odoo.exceptions import UserError
        if not self.partner_id and not self.account_id:
            raise UserError(_('Select a ledger first.'))
        if 'account.move.yearly.summary' not in self.env:
            raise UserError(_('Cross Check ME is not available on this database.'))
        label = self.partner_id.name or self.account_id.display_name or _('Ledger')
        return self._open_yearly(
            self._cross_check_line_domain(),
            group_by='cross_check',
            heading=label,
        )

    def action_select_ledger(self, kind, res_id, reset_master=False):
        self.ensure_one()
        kind = 'partner' if kind == 'partner' else 'account'
        res_id = int(res_id)
        vals = {
            'view_mode': 'vouchers',
            'voucher_fold': 'vouchers',
            'target_type': kind,
            'account_id': res_id if kind == 'account' else False,
            'partner_id': res_id if kind == 'partner' else False,
        }
        if reset_master or not (self.master_account_id or self.master_partner_id):
            vals.update({
                'master_target_type': kind,
                'master_account_id': res_id if kind == 'account' else False,
                'master_partner_id': res_id if kind == 'partner' else False,
                'combo_account_ids': [(5, 0, 0)],
            })
        self.write(vals)
        return True

    @staticmethod
    def _company_short_label(company_name):
        words = (company_name or '').split()
        return ' '.join(words[:2]) if words else ''

    @api.model
    def get_ledger_list(self, company_id=None):
        company_ids = self._ledger_company_ids()
        company_names = {
            c.id: c.name
            for c in self.env['res.company'].browse(company_ids)
        }
        accounts = self.env['account.account'].search_read(
            [('company_id', 'in', company_ids), ('deprecated', '=', False)],
            ['name', 'code', 'company_id'],
            order='name',
            limit=8000,
        )
        partners = self.env['res.partner'].search_read(
            [
                ('parent_id', '=', False),
                '|', ('company_id', '=', False), ('company_id', 'in', company_ids),
                '|', ('customer_rank', '>', 0), ('supplier_rank', '>', 0),
            ],
            ['name', 'company_id'],
            order='name',
            limit=8000,
        )
        items = []
        seen_acc = set()
        for acc in accounts:
            name = acc.get('name') or ''
            code = acc.get('code') or ''
            cid = acc['company_id'][0] if acc.get('company_id') else False
            key = (cid, code, name)
            if key in seen_acc:
                continue
            seen_acc.add(key)
            label = name
            company_short = self._company_short_label(company_names.get(cid, ''))
            items.append({
                'kind': 'account',
                'id': acc['id'],
                'name': name,
                'label': label,
                'company_short': company_short,
                'tag': 'Ledger',
            })
        for partner in partners:
            name = partner.get('name') or ''
            cid = partner['company_id'][0] if partner.get('company_id') else False
            company_short = self._company_short_label(company_names.get(cid, ''))
            items.append({
                'kind': 'partner',
                'id': partner['id'],
                'name': name,
                'label': name,
                'company_short': company_short,
                'tag': 'Partner',
            })
        items.sort(key=lambda row: (row.get('label') or '').lower())
        return items

    @api.model
    def _ca_exp_match_key(self, name):
        """Comparable ledger name without accrual / payable bookkeeping words."""
        raw_name = (name or '').lower().strip()
        # P&L ledgers commonly start with report codes such as "GA -", "CTO -".
        raw_name = re.sub(r'^[a-z]{1,4}\s*-\s*', '', raw_name)
        aliases = {
            'accured': 'accrued',
            'taxes': 'tax',
            'wages': 'wage',
            'fees': 'fee',
        }
        ignored = {
            'accrued', 'accrual', 'payable', 'provision', 'provisions',
            'expense', 'expenses', 'current', 'liability', 'liabilities',
            'account', 'accounts', 'closing', 'for', 'of', 'the', 'and',
        }
        words = re.findall(r'[a-z0-9]+', raw_name)
        words = [aliases.get(word, word) for word in words]
        useful = [
            word[:-1] if word.endswith('s') and len(word) > 4 else word
            for word in words if word not in ignored
        ]
        return ' '.join(useful)

    @api.model
    def _ca_exp_similarity(self, liability_name, expense_name):
        left = self._ca_exp_match_key(liability_name)
        right = self._ca_exp_match_key(expense_name)
        if not left or not right:
            return 0.0
        if left == right:
            return 1.0
        left_tokens = set(left.split())
        right_tokens = set(right.split())
        token_score = (
            float(len(left_tokens & right_tokens))
            / max(len(left_tokens), len(right_tokens), 1)
        )
        text_score = SequenceMatcher(None, left, right).ratio()
        contains_score = 0.9 if left in right or right in left else 0.0
        return max(contains_score, (token_score * 0.7) + (text_score * 0.3))

    def _ca_exp_account_rows(self, accounts, date_from=None, date_to=None,
                             liability=False):
        self.ensure_one()
        if not accounts:
            return []
        domain = [
            ('account_id', 'in', accounts.ids),
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        if date_from:
            domain.append(('date', '>=', date_from))
        if date_to:
            domain.append(('date', '<=', date_to))
        grouped = self.env['account.move.line'].sudo().read_group(
            domain, ['debit:sum', 'credit:sum', 'balance:sum'],
            ['account_id'], lazy=False,
        )
        amounts = {
            item['account_id'][0]: {
                'debit': item.get('debit', 0.0),
                'credit': item.get('credit', 0.0),
                'balance': item.get('balance', 0.0),
            }
            for item in grouped if item.get('account_id')
        }

        combined = OrderedDict()
        for account in accounts.sorted(lambda acc: (acc.name or '', acc.code or '')):
            key = re.sub(r'\s+', ' ', (account.name or '').strip().lower())
            if key not in combined:
                combined[key] = {
                    'name': account.name or account.display_name,
                    'amount': 0.0,
                    'debit': 0.0,
                    'credit': 0.0,
                    'account_ids': [],
                }
            combined[key]['account_ids'].append(account.id)
            values = amounts.get(
                account.id, {'debit': 0.0, 'credit': 0.0, 'balance': 0.0},
            )
            combined[key]['debit'] += values['debit']
            combined[key]['credit'] += values['credit']
            combined[key]['amount'] += (
                -values['balance'] if liability else values['balance']
            )
        return list(combined.values())

    def _ca_exp_comparison_rows(self, date_from=None, date_to=None):
        self.ensure_one()
        date_from = date_from or self.date_from
        date_to = date_to or self.date_to
        company_ids = self._ledger_company_ids()
        Account = self.env['account.account'].sudo()
        liability_types = self.env['account.account.type']
        for xmlid in (
            'account.data_account_type_current_liabilities',
            'account.data_account_type_payable',
            'account.data_account_type_credit_card',
        ):
            account_type = self.env.ref(xmlid, raise_if_not_found=False)
            if account_type:
                liability_types |= account_type

        liabilities = Account.search([
            ('company_id', 'in', company_ids),
            ('user_type_id', 'in', liability_types.ids),
            ('deprecated', '=', False),
        ])
        expenses = Account.search([
            ('company_id', 'in', company_ids),
            ('user_type_id.internal_group', '=', 'expense'),
            ('deprecated', '=', False),
        ])
        liability_rows = self._ca_exp_account_rows(
            liabilities, date_to=date_to, liability=True,
        )
        liability_period_rows = self._ca_exp_account_rows(
            liabilities, date_from=date_from, date_to=date_to,
            liability=True,
        )
        liability_period_by_name = {
            re.sub(r'\s+', ' ', (row['name'] or '').strip().lower()): row
            for row in liability_period_rows
        }
        for row in liability_rows:
            period_row = liability_period_by_name.get(
                re.sub(r'\s+', ' ', (row['name'] or '').strip().lower()), {},
            )
            row['debit'] = period_row.get('debit', 0.0)
            row['credit'] = period_row.get('credit', 0.0)
        expense_rows = self._ca_exp_account_rows(
            expenses, date_from=date_from, date_to=date_to,
        )

        # Only liabilities carrying a closing balance need comparison.
        liability_rows = [
            row for row in liability_rows
            if abs(row['amount']) >= 0.005
            and re.sub(r'\s+', ' ', (row['name'] or '').strip().lower())
            not in ('account payable', 'accounts payable')
        ]
        unmatched_expenses = list(expense_rows)
        Account = self.env['account.account'].sudo()
        has_manual_links = 'cpabooks_related_account_ids' in Account._fields
        result = []
        for liability_row in sorted(
                liability_rows, key=lambda row: (row['name'] or '').lower()):
            best = None
            best_score = 0.0
            manual_matches = []
            if has_manual_links:
                related_ids = set(
                    Account.browse(liability_row['account_ids'])
                    .mapped('cpabooks_related_account_ids').ids
                )
                manual_matches = [
                    expense_row for expense_row in expense_rows
                    if related_ids.intersection(expense_row['account_ids'])
                ]
            if not manual_matches:
                for expense_row in unmatched_expenses:
                    score = self._ca_exp_similarity(
                        liability_row['name'], expense_row['name'],
                    )
                    if score > best_score:
                        best = expense_row
                        best_score = score
                if best_score < 0.42:
                    best = None
                elif best:
                    unmatched_expenses.remove(best)
            else:
                for expense_row in manual_matches:
                    if expense_row in unmatched_expenses:
                        unmatched_expenses.remove(expense_row)

            matched_expenses = manual_matches or ([best] if best else [])
            result.append({
                'liability_name': liability_row['name'],
                'liability_account_ids': liability_row['account_ids'],
                'liability_debit': liability_row['debit'],
                'liability_credit': liability_row['credit'],
                'liability_amount': liability_row['amount'],
                'expense_name': ', '.join(
                    row['name'] for row in matched_expenses
                ),
                'expense_account_ids': list({
                    account_id
                    for row in matched_expenses
                    for account_id in row['account_ids']
                }),
                'expense_amount': sum(
                    row['debit'] for row in matched_expenses
                ),
            })
        return result

    def _ca_exp_periods(self):
        self.ensure_one()
        date_from = self.date_from
        date_to = self.date_to
        fold = self.voucher_fold or 'vouchers'
        if not date_from or not date_to or fold not in ('monthly', 'yearly'):
            return [('', date_from, date_to)]
        periods = []
        if fold == 'monthly':
            cursor = date_type(date_from.year, date_from.month, 1)
            while cursor <= date_to:
                end = date_type(
                    cursor.year, cursor.month,
                    monthrange(cursor.year, cursor.month)[1],
                )
                periods.append((
                    cursor.strftime('%b %Y'),
                    max(date_from, cursor),
                    min(date_to, end),
                ))
                if cursor.month == 12:
                    cursor = date_type(cursor.year + 1, 1, 1)
                else:
                    cursor = date_type(cursor.year, cursor.month + 1, 1)
        else:
            for year in range(date_from.year, date_to.year + 1):
                periods.append((
                    str(year),
                    max(date_from, date_type(year, 1, 1)),
                    min(date_to, date_type(year, 12, 31)),
                ))
        return periods

    def _build_ca_exp_controls_html(self):
        self.ensure_one()
        fold = self.voucher_fold or 'vouchers'

        def button(mode, label):
            active = fold == mode
            return (
                '<button type="button" class="cpa_tally_vch_fold_btn%s" '
                'data-fold="%s"%s>%s</button>'
                % (
                    ' is-active' if active else '',
                    mode,
                    ' data-toggle-exit="vouchers"'
                    if active and mode != 'vouchers' else '',
                    self._esc(label),
                )
            )

        return (
            '<div class="cpa_tally_ca_exp_controls">'
            '%s%s%s'
            '<button type="button" class="cpa_tally_ca_pass_monthly_jv">'
            '%s</button></div>'
            % (
                button('monthly', _('Show Monthly')),
                button('vouchers', _('Show Vouchers')),
                button('yearly', _('Show Yearly')),
                self._esc(_('Pass Monthly JV')),
            )
        )

    def _build_ca_exp_table_html(
        self, rows, period_label='', date_from=None, date_to=None,
    ):
        body = []
        debit_total = 0.0
        credit_total = 0.0
        liability_total = 0.0
        expense_total = 0.0
        all_liability_ids = set()
        all_expense_ids = set()

        def ledger_link(name, account_ids, metric):
            if not name or not account_ids:
                return ''
            return (
                '<a href="#" class="cpa_tally_ca_exp_ledger_link" '
                'data-account-ids="%s" data-metric="%s" '
                'data-date-from="%s" data-date-to="%s">%s</a>'
                % (
                    ','.join(str(value) for value in account_ids),
                    metric,
                    fields.Date.to_string(date_from) if date_from else '',
                    fields.Date.to_string(date_to) if date_to else '',
                    self._esc(name),
                )
            )

        def amount_link(amount, account_ids, metric):
            if not account_ids:
                return self._fmt_amt(amount, keep_zero=True)
            return (
                '<a href="#" class="cpa_tally_ca_exp_amount_link" '
                'data-account-ids="%s" data-metric="%s" '
                'data-date-from="%s" data-date-to="%s">%s</a>'
                % (
                    ','.join(str(value) for value in account_ids),
                    metric,
                    fields.Date.to_string(date_from) if date_from else '',
                    fields.Date.to_string(date_to) if date_to else '',
                    self._fmt_amt(amount, keep_zero=True),
                )
            )

        for liability_sr, row in enumerate(rows, 1):
            all_liability_ids.update(row['liability_account_ids'])
            all_expense_ids.update(row['expense_account_ids'])
            debit_total += row['liability_debit']
            credit_total += row['liability_credit']
            liability_total += row['liability_amount']
            expense_total += row['expense_amount']
            body.append(
                '<tr>'
                '<td class="cpa_tally_ca_exp_sr">%s</td>'
                '<td>%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="cpa_tally_ca_exp_sr">%s</td><td>%s</td>'
                '</tr>' % (
                    liability_sr,
                    ledger_link(
                        row['liability_name'], row['liability_account_ids'],
                        'ca_balance',
                    ),
                    amount_link(
                        row['liability_amount'],
                        row['liability_account_ids'],
                        'ca_balance',
                    ),
                    amount_link(
                        row['liability_credit'],
                        row['liability_account_ids'],
                        'ca_credit',
                    ),
                    amount_link(
                        row['liability_debit'],
                        row['liability_account_ids'],
                        'ca_debit',
                    ),
                    (
                        amount_link(
                            row['expense_amount'],
                            row['expense_account_ids'],
                            'expense_amount',
                        )
                        if row['expense_name'] else ''
                    ),
                    liability_sr,
                    ledger_link(
                        row['expense_name'], row['expense_account_ids'],
                        'expense_amount',
                    ) or
                    '<span class="cpa_tally_ca_exp_unmatched">No close match</span>',
                )
            )
        if not body:
            body.append(
                '<tr><td colspan="8" class="cpa_tally_ca_exp_empty">'
                'No Current Liability closing balances found for this period.'
                '</td></tr>'
            )
        return (
            '<div class="cpa_tally_ca_exp_period">'
            '<div class="cpa_tally_ca_exp_period_title">%s</div>'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_ca_exp_table">'
            '<thead><tr>'
            '<th>CL Sr.</th><th>Current Liability Ledger</th>'
            '<th>CL Balance</th><th>CL Credit</th><th>CL Debit</th>'
            '<th>Exp Debit</th><th>Exp Sr.</th>'
            '<th>Expense Ledger (related / best match)</th>'
            '</tr></thead><tbody>%s</tbody>'
            '<tfoot><tr><th colspan="2">Total</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th></th><th>Matched Expense Total</th>'
            '</tr></tfoot></table></div>'
        ) % (
            self._esc(period_label),
            ''.join(body),
            amount_link(
                liability_total, sorted(all_liability_ids), 'ca_balance',
            ),
            amount_link(
                credit_total, sorted(all_liability_ids), 'ca_credit',
            ),
            amount_link(
                debit_total, sorted(all_liability_ids), 'ca_debit',
            ),
            amount_link(
                expense_total, sorted(all_expense_ids), 'expense_amount',
            ),
        )

    def _build_ca_vs_exp_html(self):
        self.ensure_one()
        tables = []
        for period_label, date_from, date_to in self._ca_exp_periods():
            rows = self._ca_exp_comparison_rows(
                date_from=date_from, date_to=date_to,
            )
            tables.append(self._build_ca_exp_table_html(
                rows, period_label, date_from=date_from, date_to=date_to,
            ))
        return (
            '<div class="cpa_tally_ca_exp">'
            '<div class="cpa_tally_ca_exp_title">CL vs. Exp</div>'
            '<div class="cpa_tally_ca_exp_note">'
            'Closing balance as of %s compared with Expense activity from %s to %s. '
            'Related Ledgers are used first, then the closest automatic name match.'
            '</div>'
            '%s%s</div>'
        ) % (
            self._esc(fields.Date.to_string(self.date_to) if self.date_to else ''),
            self._esc(fields.Date.to_string(self.date_from) if self.date_from else ''),
            self._esc(fields.Date.to_string(self.date_to) if self.date_to else ''),
            self._build_ca_exp_controls_html(),
            ''.join(tables),
        )

    def _build_html(self):
        self.ensure_one()
        if self.ca_vs_exp_mode:
            html = self._build_ca_vs_exp_html()
        elif self.view_mode == 'vouchers' and (self.account_id or self.partner_id):
            html = self._build_voucher_html()
        else:
            html = self._build_search_html()
        return self._html_with_scope(html)

    def _esc(self, text):
        return (text or '').replace('&', '&amp;').replace('<', '&lt;').replace(
            '>', '&gt;').replace('"', '&quot;')

    def _fmt_amt(self, amount, keep_zero=False):
        try:
            value = float(amount or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if abs(value) < 0.5:
            return '0' if keep_zero else ''
        return '{:,.0f}'.format(int(round(value)))

    def _fmt_dash(self, amount, decimals=0):
        try:
            value = float(amount or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if abs(value) < 0.5:
            return '-'
        return '{:,.0f}'.format(int(round(value)))

    def _bal_number(self, signed):
        try:
            return abs(float(signed or 0.0))
        except (TypeError, ValueError):
            return 0.0

    def _fmt_bal(self, signed):
        try:
            value = float(signed or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if abs(value) < 0.5:
            return '0'
        if value > 0:
            return '%s Dr' % '{:,.0f}'.format(int(round(value)))
        return '%s Cr' % '{:,.0f}'.format(int(round(abs(value))))

    def _fmt_date(self, day):
        if not day:
            return ''
        return '%s-%s-%s' % (day.day, day.strftime('%b'), day.year)

    def _build_search_html(self):
        return (
            '<div class="cpa_tally_ledger_search">'
            '<div class="cpa_tally_ledger_search_panel">'
            '<div class="cpa_tally_ledger_search_name_title">Name of Ledger</div>'
            '<input type="text" class="cpa_tally_ledger_search_input" '
            'autocomplete="off" spellcheck="false"/>'
            '<div class="cpa_tally_ledger_list_head">List of Ledgers</div>'
            '<div class="cpa_tally_ledger_list_wrap">'
            '<div class="cpa_tally_ledger_list" tabindex="0"></div>'
            '<div class="cpa_tally_ledger_arrows">'
            '<button type="button" class="cpa_tally_ledger_arrow_up" tabindex="-1">&#9650;</button>'
            '<button type="button" class="cpa_tally_ledger_arrow_down" tabindex="-1">&#9660;</button>'
            '</div>'
            '</div>'
            '</div>'
            '</div>'
        )

    def _line_domain(self):
        self.ensure_one()
        if self._is_related_view() and self.target_type == 'partner' and self.partner_id:
            move_ids = self._related_line_move_ids()
            domain = [
                ('company_id', 'in', self._ledger_company_ids()),
                ('parent_state', '=', 'posted'),
                ('display_type', '=', False),
                ('move_id', 'in', move_ids),
            ]
            arap = domain + [
                ('account_id.internal_type', 'in', ('receivable', 'payable')),
            ]
            if self.env['account.move.line'].search_count(arap):
                return arap
            return domain
        domain = self._base_line_domain()
        if self.target_type == 'partner' and self.partner_id:
            arap = domain + [('account_id.internal_type', 'in', ('receivable', 'payable'))]
            if self.env['account.move.line'].search_count(arap):
                domain = arap
        if self._is_related_view():
            domain.append(('move_id', 'in', self._related_line_move_ids()))
        if (
            self._is_related_view()
            and self.target_type == 'account'
            and self.account_id
            and self._is_control_account(self.account_id)
            and self.master_partner_id
        ):
            master = self._master_partner_record()
            domain += [
                '|',
                ('partner_id', 'child_of', master.id),
                ('move_id.commercial_partner_id', 'child_of', master.id),
            ]
        if self._combo_applies_to_voucher_view():
            combo_ids = self._combo_filter_move_ids()
            if combo_ids:
                domain.append(('move_id', 'in', combo_ids))
        drill_metric = (
            self.env.context.get('cpabooks_ca_exp_metric')
            or self.ca_exp_drill_metric
        )
        if self.ca_exp_drill_account_ids or self.env.context.get(
                'cpabooks_tally_drill_account_ids'):
            if drill_metric == 'ca_credit':
                domain.append(('credit', '>', 0))
            elif drill_metric in ('ca_debit', 'expense_amount'):
                domain.append(('debit', '>', 0))
        return domain

    def _vch_type(self, move):
        mapping = {
            'out_invoice': 'Sales',
            'in_invoice': 'Purchase',
            'out_refund': 'Credit Note',
            'in_refund': 'Debit Note',
            'out_receipt': 'Receipt',
            'in_receipt': 'Payment',
        }
        if move.move_type in mapping:
            return mapping[move.move_type]
        jtype = move.journal_id.type
        if jtype == 'bank':
            return 'Bank'
        if jtype == 'cash':
            return 'Cash'
        return 'Journal'

    def _particulars_counterpart_lines(self, move, matched):
        matched = matched or set()
        return move.line_ids.filtered(
            lambda line: not line.display_type
            and (not matched or line.account_id.id not in matched)
            and not self._is_tax_account(line.account_id)
        )

    def _pick_counterpart_particular(self, move, matched):
        lines = self._particulars_counterpart_lines(move, matched)
        if not lines:
            return None
        viewing_control = (
            self.target_type == 'partner'
            or (self.account_id and self._is_control_account(self.account_id))
        )
        viewing_accrual_exp = bool(
            self.account_id
            and (
                self._is_accrual_account(self.account_id)
                or (
                    self.account_id.user_type_id
                    and self.account_id.user_type_id.type == 'expense'
                )
            )
        )
        if viewing_control:
            non_ctrl = lines.filtered(
                lambda line: line.account_id.internal_type not in ('receivable', 'payable')
            )
            if non_ctrl:
                acc = non_ctrl[0].account_id
                return acc.name, 'account', acc.id
        if viewing_accrual_exp:
            expense_lines = lines.filtered(
                lambda line: self._is_expense_ledger_account(line.account_id)
                and (line.debit or 0.0) > 0.00001
            )
            if expense_lines:
                acc = expense_lines[0].account_id
                return acc.name, 'account', acc.id
            ctrl = lines.filtered(
                lambda line: line.account_id.internal_type in ('receivable', 'payable')
            )
            if ctrl:
                acc = ctrl[0].account_id
                return acc.name, 'account', acc.id
        bank = lines.filtered(
            lambda line: line.account_id.internal_type == 'liquidity'
        )
        if bank:
            acc = bank[0].account_id
            return acc.name, 'account', acc.id
        acc = lines[0].account_id
        return acc.name, 'account', acc.id

    def _ecosystem_has_tax(self):
        self.ensure_one()
        if not self.master_partner_id:
            return False
        Account = self.env['account.account']
        for acc_id in self._vendor_ecosystem_account_ids():
            if self._is_tax_account(Account.browse(acc_id)):
                return True
        return False

    def _voucher_row_amounts(self, move, debit, credit):
        """Vendor master bill rows: untaxed only when tax has its own ledger chip."""
        self.ensure_one()
        if self._is_related_view():
            return debit, credit
        if not self.master_partner_id or self.target_type != 'partner':
            return debit, credit
        if move.move_type not in ('in_invoice', 'in_refund'):
            return debit, credit
        if not self._ecosystem_has_tax():
            return debit, credit
        untaxed = abs(move.amount_untaxed or 0.0)
        if untaxed < 0.00001:
            return debit, credit
        net = debit - credit
        if abs(net) < 0.00001:
            return debit, credit
        if net > 0:
            return untaxed, 0.0
        return 0.0, untaxed

    def _particulars(self, move, group):
        """Particulars = clean ledger name; journal ref only on JV entries."""
        matched = set()
        if self.target_type == 'account' and self.account_id:
            matched = set(self._matched_account_ids())

        if move.move_type == 'entry':
            ref = (move.ref or '').strip()
            if ref:
                return ref, False, False
            if matched:
                for line in move.line_ids.filtered(
                    lambda l: not l.display_type and l.account_id.id in matched
                ):
                    label = (line.name or '').strip()
                    if label and label not in ('/', ''):
                        return label, False, False
            narration = (move.narration or '').strip()
            if narration:
                return narration.split('\n')[0].strip()[:120], False, False
            picked = self._pick_counterpart_particular(move, matched)
            if picked:
                return picked
            return move.journal_id.name or '', False, False

        if move.move_type in ('in_invoice', 'in_refund', 'out_invoice', 'out_refund'):
            picked = self._pick_counterpart_particular(move, matched)
            if picked:
                return picked
            partner = move.partner_id or group.get('partner')
            if partner:
                commercial = partner.commercial_partner_id or partner
                return commercial.display_name, 'partner', commercial.id

        picked = self._pick_counterpart_particular(move, matched)
        if picked:
            return picked

        narration = (move.narration or '').strip()
        if narration:
            return narration.split('\n')[0].strip()[:120], False, False

        if self._is_related_view() and self.master_partner_id:
            master = self._master_partner_record()
            return master.name, 'partner', master.id

        return move.journal_id.name or '', False, False

    def _voucher_report_data(self):
        self.ensure_one()
        domain = self._line_domain()
        AmLine = self.env['account.move.line']
        opening = 0.0
        if self.date_from:
            opening_rows = AmLine.read_group(
                domain + [('date', '<', self.date_from)],
                ['debit', 'credit'],
                [],
            )
            if opening_rows:
                opening = (opening_rows[0]['debit'] or 0.0) - (opening_rows[0]['credit'] or 0.0)

        period_domain = list(domain)
        if self.date_from:
            period_domain.append(('date', '>=', self.date_from))
        if self.date_to:
            period_domain.append(('date', '<=', self.date_to))
        lines = AmLine.search(period_domain, order='date, move_id, id')

        grouped = OrderedDict()
        for line in lines:
            mid = line.move_id.id
            if mid not in grouped:
                grouped[mid] = {
                    'move': line.move_id,
                    'date': line.date,
                    'debit': 0.0,
                    'credit': 0.0,
                    'partner': line.partner_id,
                }
            grouped[mid]['debit'] += line.debit or 0.0
            grouped[mid]['credit'] += line.credit or 0.0
            if line.partner_id:
                grouped[mid]['partner'] = line.partner_id

        rows = []
        period_debit = 0.0
        period_credit = 0.0
        running = opening
        open_dr = opening if opening > 0 else 0.0
        open_cr = -opening if opening < 0 else 0.0
        rows.append({
            'move': False,
            'date': self.date_from,
            'particulars': _('Opening Balance'),
            'part_kind': False,
            'part_id': False,
            'vch_type': '',
            'vch_no': '',
            'debit': open_dr,
            'credit': open_cr,
            'balance': opening,
            'is_opening': True,
        })
        for group in grouped.values():
            debit = group['debit']
            credit = group['credit']
            net = debit - credit
            if abs(net) < 0.00001:
                continue
            if net > 0:
                debit, credit = net, 0.0
            else:
                debit, credit = 0.0, -net
            debit, credit = self._voucher_row_amounts(group['move'], debit, credit)
            period_debit += debit
            period_credit += credit
            running += debit - credit
            part_name, part_kind, part_id = self._particulars(group['move'], group)
            move = group['move']
            rows.append({
                'move': move,
                'date': group['date'],
                'company_id': move.company_id.id,
                'particulars': part_name,
                'part_kind': part_kind,
                'part_id': part_id,
                'vch_type': self._vch_type(move),
                'vch_no': move.name or '',
                'debit': debit,
                'credit': credit,
                'balance': running,
                'is_opening': False,
                'pmt_status': self._move_payment_status_label(move),
                'pmt_eligible': self._move_payment_eligible(move),
            })
        closing = opening + period_debit - period_credit
        close_abs = abs(closing)
        foot_close_dr = close_abs if closing < 0 else 0.0
        foot_close_cr = close_abs if closing > 0 else 0.0
        grand_dr = period_debit + open_dr + foot_close_dr
        grand_cr = period_credit + open_cr + foot_close_cr
        foot_bal_dr = open_dr + foot_close_dr
        foot_bal_cr = open_cr + foot_close_cr
        return {
            'ledger_name': self.account_id.name or self.partner_id.name or '',
            'period': '%s to %s' % (
                self._fmt_date(self.date_from), self._fmt_date(self.date_to),
            ),
            'opening': opening,
            'open_dr': open_dr,
            'open_cr': open_cr,
            'period_debit': period_debit,
            'period_credit': period_credit,
            'closing': closing,
            'foot_close_dr': foot_close_dr,
            'foot_close_cr': foot_close_cr,
            'foot_bal_dr': foot_bal_dr,
            'foot_bal_cr': foot_bal_cr,
            'grand_dr': grand_dr,
            'grand_cr': grand_cr,
            'rows': rows,
        }

    def _apply_branch_fold(self, rows, fold):
        """Group voucher rows by company (branch), with optional monthly/yearly inside."""
        self.ensure_one()
        if not rows:
            return rows
        Company = self.env['res.company']
        by_company = OrderedDict()
        for row in rows:
            cid = row.get('company_id') or 0
            by_company.setdefault(cid, []).append(row)

        result = []
        company_keys = sorted(
            by_company.keys(),
            key=lambda cid: (
                (Company.browse(cid).name or '').lower() if cid else ''
            ),
        )
        for cid in company_keys:
            branch_rows = by_company[cid]
            company = Company.browse(cid) if cid else Company.browse()
            branch_name = company.name if company else _('No Branch')
            branch_key = 'branch-%s' % (cid or 0)
            opening = self._opening_for_company(cid) if cid else 0.0
            open_dr = opening if opening > 0 else 0.0
            open_cr = -opening if opening < 0 else 0.0
            open_row = {
                'move': False,
                'date': self.date_from,
                'particulars': _('Opening Balance'),
                'part_kind': False,
                'part_id': False,
                'vch_type': '',
                'vch_no': '',
                'debit': open_dr,
                'credit': open_cr,
                'balance': opening,
                'is_opening': True,
                'company_id': cid,
            }
            if fold in ('monthly', 'yearly'):
                inner_rows = self._apply_voucher_fold(
                    [open_row] + branch_rows, fold,
                )
                for inner_row in inner_rows:
                    if not inner_row.get('company_id'):
                        inner_row['company_id'] = cid
            else:
                inner_rows = [open_row] + branch_rows

            branch_debit = open_dr + sum(
                r.get('debit') or 0.0 for r in branch_rows
            )
            branch_credit = open_cr + sum(
                r.get('credit') or 0.0 for r in branch_rows
            )
            branch_balance = opening + sum(
                (r.get('debit') or 0.0) - (r.get('credit') or 0.0)
                for r in branch_rows
            )
            result.append({
                'move': False,
                'date': self.date_from,
                'particulars': _('Branch: %s — click to expand') % branch_name,
                'part_kind': False,
                'part_id': False,
                'vch_type': '',
                'vch_no': '',
                'debit': branch_debit,
                'credit': branch_credit,
                'balance': branch_balance,
                'is_opening': False,
                'is_fold': True,
                'is_branch_fold': True,
                'fold_key': branch_key,
                'company_id': cid,
            })
            for detail_row in inner_rows:
                detail_copy = dict(detail_row)
                detail_copy['branch_fold_key'] = branch_key
                detail_copy['is_branch_detail'] = True
                result.append(detail_copy)
        return result

    def _apply_voucher_display(self, rows, fold):
        fold = fold or 'vouchers'
        if not self.show_branch_wise:
            if fold in ('monthly', 'yearly'):
                return self._apply_voucher_fold(rows, fold)
            return rows
        detail = [r for r in rows if not r.get('is_opening')]
        if not detail:
            return rows
        return self._apply_branch_fold(detail, fold)

    def _apply_voucher_fold(self, rows, fold):
        fold = fold or 'vouchers'
        if fold == 'vouchers' or not rows:
            return rows
        opening = None
        detail = []
        for row in rows:
            if row.get('is_opening'):
                opening = row
            else:
                detail.append(row)
        if not detail:
            return rows

        buckets = OrderedDict()
        for row in detail:
            dt = row.get('date')
            if not dt:
                continue
            if hasattr(dt, 'date'):
                dt = dt.date()
            key = (dt.year, dt.month) if fold == 'monthly' else (dt.year,)
            if key not in buckets:
                buckets[key] = {
                    'debit': 0.0,
                    'credit': 0.0,
                    'last_date': dt,
                    'rows': [],
                }
            bucket = buckets[key]
            bucket['debit'] += row.get('debit') or 0.0
            bucket['credit'] += row.get('credit') or 0.0
            bucket['rows'].append(row)
            if dt >= bucket['last_date']:
                bucket['last_date'] = dt

        result = []
        if opening:
            result.append(opening)
        running = (opening.get('balance') or 0.0) if opening else 0.0
        for key in sorted(buckets.keys()):
            bucket = buckets[key]
            running += bucket['debit'] - bucket['credit']
            dt = bucket['last_date']
            if fold == 'monthly':
                last_day = monthrange(dt.year, dt.month)[1]
                show_date = date_type(dt.year, dt.month, last_day)
                label = dt.strftime('%b-%Y')
                fold_key = '%04d-%02d' % (dt.year, dt.month)
                particulars = _('Monthly Total (%s) — click to expand') % label
            else:
                show_date = date_type(dt.year, 12, 31)
                fold_key = '%04d' % dt.year
                particulars = _('Yearly Total (%s) — click to expand') % dt.year
            result.append({
                'move': False,
                'date': show_date,
                'particulars': particulars,
                'part_kind': False,
                'part_id': False,
                'vch_type': '',
                'vch_no': '',
                'debit': bucket['debit'],
                'credit': bucket['credit'],
                'balance': running,
                'is_opening': False,
                'is_fold': True,
                'is_fold_month': fold in ('monthly', 'yearly'),
                'fold_key': fold_key,
            })
            if fold in ('monthly', 'yearly'):
                for detail_row in bucket['rows']:
                    detail_copy = dict(detail_row)
                    detail_copy['is_fold_detail'] = True
                    detail_copy['fold_key'] = fold_key
                    detail_copy['is_opening'] = False
                    result.append(detail_copy)
        return result

    def _master_display_name(self):
        self.ensure_one()
        if self.master_account_id:
            return self.master_account_id.name
        if self.master_partner_id:
            return self.master_partner_id.name
        return ''

    def _build_combo_tags_html(self):
        self.ensure_one()
        tags = []
        for account in self.combo_account_ids:
            tags.append(
                '<span class="cpa_tally_combo_tag" data-id="%s">'
                '<span class="cpa_tally_combo_tag_name">%s</span>'
                '<button type="button" class="cpa_tally_combo_tag_remove" '
                'title="%s">&times;</button></span>' % (
                    account.id,
                    self._esc(account.display_name),
                    self._esc(_('Remove')),
                )
            )
        hint = ''
        if self.combo_account_ids:
            hint = (
                '<span class="cpa_tally_combo_count">%s</span>'
            ) % self._esc(_('%s voucher(s)') % self._combo_voucher_hint_count())
        return (
            '<span class="cpa_tally_combo_inline">'
            '<span class="cpa_tally_combo_label">%s</span>'
            '<span class="cpa_tally_combo_tags">%s</span>'
            '<input type="text" class="cpa_tally_combo_search_input" '
            'placeholder="%s" autocomplete="off" spellcheck="false"/>'
            '<div class="cpa_tally_combo_suggest"></div>'
            '%s'
            '<button type="button" class="cpa_tally_combo_clear">%s</button>'
            '</span>'
        ) % (
            self._esc(_('Add Ledgers:')),
            ''.join(tags),
            self._esc(_('Search ledger...')),
            hint,
            self._esc(_('Clear')),
        )

    def _build_related_ledgers_html(self):
        self.ensure_one()
        items = self._related_ledger_items()
        if not items:
            return ''
        current_kind = self.target_type
        current_id = False
        if current_kind == 'account' and self.account_id:
            current_id = self.account_id.id
        elif current_kind == 'partner' and self.partner_id:
            current_id = self._current_partner_record().id
        chips = []
        for item in items:
            if not self.show_all_ledgers and not self._item_keep_in_few_view(item):
                continue
            active = item['kind'] == current_kind and item['id'] == current_id
            css = 'cpa_tally_related_ledger'
            if active:
                css += ' is-active'
            if item.get('is_master'):
                css += ' is-master'
            if item.get('is_master'):
                amt = ''
            else:
                dr = item.get('debit') or 0.0
                cr = item.get('credit') or 0.0
                parts = []
                if abs(dr) >= 0.5:
                    parts.append('%s Dr' % self._fmt_dash(dr))
                if abs(cr) >= 0.5:
                    parts.append('%s Cr' % self._fmt_dash(cr))
                amt = ' / '.join(parts) if parts else '-'
            chips.append(
                '<button type="button" class="%s" data-kind="%s" data-id="%s">'
                '<span class="cpa_tally_related_name">%s</span>'
                '<span class="cpa_tally_related_amt">%s</span>'
                '</button>' % (
                    css,
                    self._esc(item['kind']),
                    item['id'],
                    self._esc(item.get('name') or ''),
                    self._esc(amt),
                )
            )
        return (
            '<div class="cpa_tally_related_ledgers_head">'
            'Related ledgers and partners in period</div>'
            '<div class="cpa_tally_related_ledgers">%s</div>'
        ) % ''.join(chips)

    def _gl_exact_drill_move_ids(self):
        self.ensure_one()
        if not self.ca_exp_drill_account_ids:
            return []
        domain = [
            ('account_id', 'in', self.ca_exp_drill_account_ids.ids),
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        if self.ca_exp_drill_metric == 'ca_credit':
            domain.append(('credit', '>', 0))
        elif self.ca_exp_drill_metric in ('ca_debit', 'expense_amount'):
            domain.append(('debit', '>', 0))
        return self.env['account.move.line'].search(domain).mapped('move_id').ids

    def _gl_view_chocolate_defs(self):
        """Ledgers from the chocolate wall — same names as row and column headers."""
        self.ensure_one()
        by_key = OrderedDict()
        if self.ca_exp_drill_account_ids:
            move_ids = self._gl_exact_drill_move_ids()
            accounts = self.ca_exp_drill_account_ids
            if move_ids:
                accounts |= self.env['account.move.line'].search([
                    ('move_id', 'in', move_ids),
                    ('company_id', 'in', self._ledger_company_ids()),
                    ('parent_state', '=', 'posted'),
                    ('display_type', '=', False),
                ]).mapped('account_id')
            items = [{
                'kind': 'account',
                'id': account.id,
                'name': account.name,
            } for account in accounts if self._eligible_gl_view_account(account)]
        else:
            items = self._related_ledger_items()
        for item in items:
            if item.get('kind') == 'partner':
                key = 'p-%s' % item['id']
                by_key.setdefault(key, {
                    'key': key,
                    'kind': 'partner',
                    'id': item['id'],
                    'name': item.get('name') or '',
                    'account_ids': set(),
                })
            elif item.get('kind') == 'account':
                account = self.env['account.account'].browse(item['id'])
                if not account.exists():
                    continue
                name = item.get('name') or account.name or ''
                name_key = ' '.join(name.strip().lower().split())
                key = 'a-name:%s' % name_key
                definition = by_key.setdefault(key, {
                    'key': key,
                    'kind': 'account',
                    'id': item['id'],
                    'name': name,
                    'account_ids': set(),
                })
                definition['account_ids'].update(
                    self._account_ids_matched(account)
                )
                if len(name) > len(definition.get('name') or ''):
                    definition['name'] = name
        return list(by_key.values())

    def _gl_view_column_defs(self):
        self.ensure_one()
        cols = [(d['key'], d['name']) for d in self._gl_view_chocolate_defs()]
        cols.append(('net', _('Net')))
        return cols

    def _gl_view_move_ids(self):
        """Vendor-scope vouchers plus Add Ledgers period moves when combo set."""
        self.ensure_one()
        if self.ca_exp_drill_account_ids:
            return self._gl_exact_drill_move_ids()
        move_ids = set(self._strict_scope_move_ids())
        if self.master_partner_id:
            Account = self.env['account.account']
            for acc_id in self._ecosystem_accrual_account_ids():
                move_ids |= set(self._provision_expense_move_ids(
                    self._account_ids_matched(Account.browse(acc_id)),
                ))
        if self.combo_account_ids:
            for account in self.combo_account_ids:
                move_ids |= set(self._combo_focus_period_move_ids(
                    self._account_ids_matched(account),
                ))
        return list(move_ids)

    def _gl_chocolate_row_key_for_line(self, line, defs):
        """Row = chocolate ledger this line belongs to."""
        self.ensure_one()
        acc = line.account_id
        if not acc:
            return None
        for d in defs:
            if d['kind'] == 'account' and acc.id in d['account_ids']:
                return d['key']
        if self.master_partner_id:
            master = self._master_partner_record()
            for d in defs:
                if d['kind'] == 'partner' and d['id'] == master.id:
                    if acc.internal_type in ('payable', 'receivable'):
                        partner = line.partner_id or line.move_id.partner_id
                        if partner and (partner.commercial_partner_id or partner).id == master.id:
                            return d['key']
        return None

    def _gl_chocolate_col_keys_for_line(self, line, defs, move_entries):
        """Column targets = vendor partner and/or other chocolates on same voucher."""
        self.ensure_one()
        row_key = self._gl_chocolate_row_key_for_line(line, defs)
        if not row_key:
            return []
        rnet = (line.debit or 0.0) - (line.credit or 0.0)
        if abs(rnet) < 0.00001:
            return []
        acc = line.account_id
        if self.master_partner_id:
            master = self._master_partner_record()
            partner_key = 'p-%s' % master.id
            if any(d['key'] == partner_key for d in defs):
                if acc.internal_type in ('payable', 'receivable'):
                    partner = line.partner_id or line.move_id.partner_id
                    if partner and (partner.commercial_partner_id or partner).id == master.id:
                        return [(partner_key, 1.0)]
                if acc.internal_type == 'liquidity' and self._move_touches_master_partner(
                    line.move_id,
                ):
                    return [(partner_key, 1.0)]
        others = [
            (k, n) for k, n in move_entries
            if k and k != row_key and abs(n) >= 0.00001
        ]
        if not others:
            return [(row_key, 1.0)]
        total_w = sum(abs(n) for _, n in others)
        if total_w < 0.00001:
            return [(row_key, 1.0)]
        return [(k, abs(n) / total_w) for k, n in others]

    def _gl_move_chocolate_entries(self, move, defs):
        entries = []
        for line in move.line_ids:
            if line.display_type or line.parent_state != 'posted':
                continue
            if line.company_id.id not in self._ledger_company_ids():
                continue
            key = self._gl_chocolate_row_key_for_line(line, defs)
            if not key:
                continue
            net = (line.debit or 0.0) - (line.credit or 0.0)
            if abs(net) < 0.00001:
                continue
            entries.append((key, net, line))
        return entries

    def _gl_ledger_row_key(self, account, company_id=None):
        """Merge by ledger name — one row across companies (unless branch-wise)."""
        name_key = ' '.join((account.name or '').strip().lower().split())
        if self.show_branch_wise:
            return ('branch', company_id or 0, name_key)
        return ('global', name_key)

    def _gl_empty_cells(self, col_keys):
        return {key: 0.0 for key in col_keys}

    def _gl_finalize_slot(self, slot, col_keys):
        cells = slot['cells']
        cells['net'] = sum(cells.get(k) or 0.0 for k in col_keys if k != 'net')
        return slot

    def _gl_period_line_domain(self, move_ids):
        domain = [
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        return domain

    def _gl_opening_line_domain(self, move_ids, company_id=None):
        if not self.date_from:
            return None
        domain = [
            ('move_id', 'in', move_ids),
            ('display_type', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', self._ledger_company_ids()),
            ('date', '<', self.date_from),
        ]
        if company_id:
            domain.append(('company_id', '=', company_id))
        return domain

    def _gl_aggregate_lines_into_slots(self, lines, col_keys, by_key=None, defs=None):
        self.ensure_one()
        by_key = by_key if by_key is not None else {}
        defs = defs or self._gl_view_chocolate_defs()
        if not defs:
            return by_key
        moves_done = set()
        for line in lines:
            move = line.move_id
            if move.id in moves_done:
                continue
            moves_done.add(move.id)
            entries = self._gl_move_chocolate_entries(move, defs)
            if not entries:
                continue
            move_pairs = [(k, n) for k, n, _ln in entries]
            for row_key, rnet, rline in entries:
                slot_key = (
                    (row_key, rline.company_id.id)
                    if self.show_branch_wise
                    else row_key
                )
                dname = next(
                    (d['name'] for d in defs if d['key'] == row_key),
                    rline.account_id.name or '',
                )
                slot = by_key.setdefault(slot_key, {
                    'name': dname,
                    'chocolate_key': row_key,
                    'company_id': rline.company_id.id if self.show_branch_wise else 0,
                    'cells': self._gl_empty_cells(col_keys),
                })
                if len(dname) > len(slot.get('name') or ''):
                    slot['name'] = dname
                col_targets = self._gl_chocolate_col_keys_for_line(
                    rline, defs, move_pairs,
                )
                for col_key, weight in col_targets:
                    if col_key not in col_keys:
                        continue
                    slot['cells'][col_key] += rnet * weight
        return by_key

    def _gl_cells_from_slots(self, slots, col_keys):
        merged = self._gl_empty_cells(col_keys)
        for slot in slots:
            for key in col_keys:
                if key != 'net':
                    merged[key] += slot['cells'].get(key) or 0.0
        merged['net'] = sum(merged.get(k) or 0.0 for k in col_keys if k != 'net')
        return merged

    def _gl_add_cells(self, base, add):
        result = self._gl_empty_cells(list(base.keys()))
        for key in result:
            if key == 'net':
                continue
            result[key] = (base.get(key) or 0.0) + (add.get(key) or 0.0)
        result['net'] = sum(result.get(k) or 0.0 for k in result if k != 'net')
        return result

    def _gl_summary_row(self, cells, label, company_id=0, is_opening=False, is_closing=False):
        return {
            'name': label,
            'cells': dict(cells),
            'company_id': company_id,
            'is_opening': is_opening,
            'is_closing': is_closing,
        }

    def _gl_rows_from_slots(self, slots, col_keys, defs=None):
        defs = defs or self._gl_view_chocolate_defs()
        seen = set()
        rows = []
        for slot in sorted(slots, key=lambda s: (s.get('name') or '').lower()):
            ckey = slot.get('chocolate_key')
            if ckey:
                seen.add(ckey)
            cells = slot['cells']
            if not any(abs(cells.get(k) or 0.0) >= 0.00001 for k in col_keys if k != 'net'):
                continue
            rows.append({
                'name': slot.get('name') or '',
                'cells': cells,
                'company_id': slot.get('company_id') or 0,
            })
        for d in defs:
            if d['key'] in seen:
                continue
            rows.append({
                'name': d['name'],
                'cells': self._gl_empty_cells(col_keys),
                'company_id': 0,
            })
        rows.sort(key=lambda r: (r.get('name') or '').lower())
        return rows

    def _gl_branch_sections(self, slots, col_keys, defs=None):
        defs = defs or self._gl_view_chocolate_defs()
        Company = self.env['res.company']
        by_company = OrderedDict()
        for slot in slots:
            cid = slot.get('company_id') or 0
            by_company.setdefault(cid, []).append(slot)
        sections = []
        for cid in sorted(by_company.keys(), key=lambda c: (
            (Company.browse(c).name or '').lower() if c else ''
        )):
            branch_slots = by_company[cid]
            branch_name = Company.browse(cid).name if cid else _('No Branch')
            branch_key = 'gl-branch-%s' % (cid or 0)
            branch_rows = self._gl_rows_from_slots(branch_slots, col_keys, defs)
            if not branch_rows:
                continue
            branch_cells = self._gl_empty_cells(col_keys)
            for row in branch_rows:
                for key in col_keys:
                    if key != 'net':
                        branch_cells[key] += row['cells'].get(key) or 0.0
            branch_cells['net'] = sum(
                branch_cells.get(k) or 0.0 for k in col_keys if k != 'net'
            )
            sections.append({
                'company_id': cid,
                'branch_key': branch_key,
                'branch_name': branch_name,
                'header_cells': branch_cells,
                'rows': branch_rows,
            })
        return sections

    def _fmt_gl_cell(self, amount):
        try:
            value = float(amount or 0.0)
        except (TypeError, ValueError):
            value = 0.0
        if abs(value) < 0.00001:
            return ''
        if value < 0:
            return '(%s)' % '{:,.0f}'.format(int(round(-value)))
        return '{:,.0f}'.format(int(round(value)))

    def _gl_view_matrix_data(self):
        self.ensure_one()
        cols = self._gl_view_column_defs()
        col_keys = [c[0] for c in cols]
        gl_defs = self._gl_view_chocolate_defs()
        empty_row = self._gl_empty_cells(col_keys)
        move_ids = self._gl_view_move_ids()
        if not move_ids:
            return {
                'columns': cols,
                'rows': [],
                'sections': [],
                'opening_row': None,
                'closing_row': None,
                'totals': dict(empty_row),
                'balanced': True,
                'show_branch_wise': self.show_branch_wise,
            }

        AmLine = self.env['account.move.line']
        period_domain = self._gl_period_line_domain(move_ids)
        all_lines = AmLine.search(period_domain, order='company_id, account_id, date, id')
        bal_debit = sum(line.debit or 0.0 for line in all_lines)
        bal_credit = sum(line.credit or 0.0 for line in all_lines)

        by_key = self._gl_aggregate_lines_into_slots(
            all_lines, col_keys, defs=gl_defs,
        )
        slots = [self._gl_finalize_slot(s, col_keys) for s in by_key.values()]
        sections = []
        rows = []
        opening_row = None
        closing_row = None
        global_open_cells = dict(empty_row)
        global_close_cells = dict(empty_row)

        if self.show_branch_wise:
            open_by_company = {}
            if self.date_from:
                open_domain = self._gl_opening_line_domain(move_ids)
                open_lines = AmLine.search(
                    open_domain, order='company_id, account_id, date, id',
                )
                for line in open_lines:
                    cid = line.company_id.id
                    company_slots = open_by_company.setdefault(cid, {})
                    self._gl_aggregate_lines_into_slots(
                        [line], col_keys, company_slots, defs=gl_defs,
                    )
            sections = self._gl_branch_sections(slots, col_keys, gl_defs)
            for section in sections:
                cid = section['company_id']
                open_slots = [
                    self._gl_finalize_slot(s, col_keys)
                    for s in open_by_company.get(cid, {}).values()
                ]
                open_cells = (
                    self._gl_cells_from_slots(open_slots, col_keys)
                    if open_slots else dict(empty_row)
                )
                period_cells = section['header_cells']
                close_cells = self._gl_add_cells(open_cells, period_cells)
                branch_key = section['branch_key']
                branch_open = self._gl_summary_row(
                    open_cells, _('Opening Balance'), cid, is_opening=True,
                )
                branch_close = self._gl_summary_row(
                    close_cells, _('Total with Opening Balance'), cid, is_closing=True,
                )
                detail_rows = [branch_open]
                for row in section.get('rows') or []:
                    detail_rows.append(row)
                detail_rows.append(branch_close)
                section['rows'] = detail_rows
                section['opening_row'] = branch_open
                section['closing_row'] = branch_close
                global_open_cells = self._gl_add_cells(global_open_cells, open_cells)
                global_close_cells = self._gl_add_cells(
                    global_close_cells, close_cells,
                )
            if self.date_from:
                opening_row = self._gl_summary_row(
                    global_open_cells, _('Opening Balance'), is_opening=True,
                )
                closing_row = self._gl_summary_row(
                    global_close_cells, _('Total with Opening Balance'), is_closing=True,
                )
        else:
            detail_rows = self._gl_rows_from_slots(slots, col_keys, gl_defs)
            period_cells = dict(empty_row)
            for row in detail_rows:
                for key in col_keys:
                    if key != 'net':
                        period_cells[key] += row['cells'].get(key) or 0.0
            if self.date_from:
                open_domain = self._gl_opening_line_domain(move_ids)
                open_by_key = self._gl_aggregate_lines_into_slots(
                    AmLine.search(open_domain), col_keys, defs=gl_defs,
                )
                open_cells = self._gl_cells_from_slots(
                    [
                        self._gl_finalize_slot(s, col_keys)
                        for s in open_by_key.values()
                    ],
                    col_keys,
                )
                close_cells = self._gl_add_cells(open_cells, period_cells)
                opening_row = self._gl_summary_row(
                    open_cells, _('Opening Balance'), is_opening=True,
                )
                closing_row = self._gl_summary_row(
                    close_cells, _('Total with Opening Balance'), is_closing=True,
                )
                rows = [opening_row] + detail_rows
            else:
                rows = detail_rows

        totals = dict(empty_row)
        if self.show_branch_wise:
            for section in sections:
                for key in col_keys:
                    if key != 'net':
                        totals[key] += section['header_cells'].get(key) or 0.0
        else:
            for row in rows:
                if row.get('is_opening') or row.get('is_closing'):
                    continue
                for key in col_keys:
                    if key != 'net':
                        totals[key] += row['cells'].get(key) or 0.0
        totals['net'] = bal_debit - bal_credit

        return {
            'columns': cols,
            'rows': rows,
            'sections': sections,
            'opening_row': opening_row,
            'closing_row': closing_row,
            'totals': totals,
            'balanced': abs(bal_debit - bal_credit) < 0.5,
            'show_branch_wise': self.show_branch_wise,
        }

    def _build_gl_row_html(self, row, cols, extra_css='', extra_attr=''):
        cells = ''.join(
            '<td class="o-tally-amt">%s</td>' % self._esc(
                self._fmt_gl_cell(row['cells'].get(key))
            )
            for key, _label in cols
        )
        css = 'cpa_tally_gl_row'
        if extra_css:
            css += ' ' + extra_css
        if row.get('is_opening'):
            css += ' cpa_tally_gl_opening'
        if row.get('is_closing'):
            css += ' cpa_tally_gl_closing'
        return (
            '<tr class="%s"%s><td class="cpa_tally_gl_name">%s</td>%s</tr>'
        ) % (css, extra_attr, self._esc(row.get('name') or ''), cells)

    def _gl_monthly_view_rows(self):
        self.ensure_one()
        move_ids = self._gl_view_move_ids()
        if not move_ids:
            return []
        lines = self.env['account.move.line'].search(
            self._gl_period_line_domain(move_ids),
            order='date, id',
        )
        by_month = OrderedDict()
        if self.date_from and self.date_to:
            cursor = date_type(self.date_from.year, self.date_from.month, 1)
            while cursor <= self.date_to:
                by_month[(cursor.year, cursor.month)] = {
                    'month': cursor.strftime('%b-%Y'),
                    'date_from': max(self.date_from, cursor),
                    'date_to': min(
                        self.date_to,
                        date_type(
                            cursor.year, cursor.month,
                            monthrange(cursor.year, cursor.month)[1],
                        ),
                    ),
                    'expense_debit': 0.0,
                    'provision_debit': 0.0,
                    'provision_credit': 0.0,
                    'expense_account_ids': set(),
                    'provision_account_ids': set(),
                }
                if cursor.month == 12:
                    cursor = date_type(cursor.year + 1, 1, 1)
                else:
                    cursor = date_type(cursor.year, cursor.month + 1, 1)
        for line in lines:
            key = (line.date.year, line.date.month)
            row = by_month.setdefault(key, {
                'month': line.date.strftime('%b-%Y'),
                'date_from': date_type(line.date.year, line.date.month, 1),
                'date_to': date_type(
                    line.date.year, line.date.month,
                    monthrange(line.date.year, line.date.month)[1],
                ),
                'expense_debit': 0.0,
                'provision_debit': 0.0,
                'provision_credit': 0.0,
                'expense_account_ids': set(),
                'provision_account_ids': set(),
            })
            if self._is_expense_ledger_account(line.account_id):
                row['expense_debit'] += line.debit or 0.0
                row['expense_account_ids'].add(line.account_id.id)
            if self._is_accrual_account(line.account_id):
                row['provision_debit'] += line.debit or 0.0
                row['provision_credit'] += line.credit or 0.0
                row['provision_account_ids'].add(line.account_id.id)
        return list(by_month.values())

    def _build_gl_monthly_view_html(self):
        rows = self._gl_monthly_view_rows()
        body = []
        totals = {
            'expense_debit': 0.0,
            'provision_debit': 0.0,
            'provision_credit': 0.0,
        }
        all_expense_ids = set()
        all_provision_ids = set()

        def amount_link(amount, account_ids, metric, row):
            text = self._fmt_gl_cell(amount) or '-'
            if not account_ids or abs(amount or 0.0) < 0.00001:
                return self._esc(text)
            return (
                '<a href="#" class="cpa_tally_ca_exp_amount_link" '
                'data-account-ids="%s" data-metric="%s" '
                'data-date-from="%s" data-date-to="%s">%s</a>'
            ) % (
                ','.join(str(value) for value in sorted(account_ids)),
                metric,
                fields.Date.to_string(row['date_from']),
                fields.Date.to_string(row['date_to']),
                self._esc(text),
            )

        for sr, row in enumerate(rows, 1):
            for key in totals:
                totals[key] += row[key]
            all_expense_ids.update(row['expense_account_ids'])
            all_provision_ids.update(row['provision_account_ids'])
            body.append(
                '<tr><td class="cpa_tally_gl_month_sr">%s</td>'
                '<td class="cpa_tally_gl_month_name">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td></tr>'
                % (
                    sr,
                    self._esc(row['month']),
                    amount_link(
                        row['expense_debit'], row['expense_account_ids'],
                        'expense_amount', row,
                    ),
                    amount_link(
                        row['provision_debit'], row['provision_account_ids'],
                        'ca_debit', row,
                    ),
                    amount_link(
                        row['provision_credit'], row['provision_account_ids'],
                        'ca_credit', row,
                    ),
                )
            )
        if not body:
            body.append(
                '<tr><td colspan="5" class="o-tally-empty">%s</td></tr>'
                % self._esc(_('No monthly activity.'))
            )
        total_row = {
            'date_from': self.date_from,
            'date_to': self.date_to,
        }
        return (
            '<div class="cpa_tally_gl_monthly">'
            '<div class="cpa_tally_gl_view_head">%s</div>'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_gl_monthly_table">'
            '<thead><tr><th>Sr.</th><th>Month</th><th>Expenses Dr</th>'
            '<th>Provision Dr</th><th>Provision Cr</th></tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot><tr><th colspan="2">Total</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th></tr></tfoot>'
            '</table></div>'
        ) % (
            self._esc(_('Monthly View')),
            ''.join(body),
            amount_link(
                totals['expense_debit'], all_expense_ids,
                'expense_amount', total_row,
            ),
            amount_link(
                totals['provision_debit'], all_provision_ids,
                'ca_debit', total_row,
            ),
            amount_link(
                totals['provision_credit'], all_provision_ids,
                'ca_credit', total_row,
            ),
        )

    def _gl_payable_vch_type_label(self, move):
        label = self._vch_type(move)
        return 'JV' if label == 'Journal' else label

    def _is_gl_payable_ledger_account(self, account):
        if not account:
            return False
        if account.internal_type == 'payable':
            return True
        name = (account.name or '').lower()
        if 'payable' in name:
            return True
        utype = account.user_type_id
        return bool(utype and utype.internal_group == 'liability')

    def _gl_payable_accounts(self):
        self.ensure_one()
        Account = self.env['account.account']
        selected = self.ca_exp_drill_account_ids.sudo()
        if selected:
            payables = selected.filtered(self._is_gl_payable_ledger_account)
            if payables:
                return payables
        move_ids = self._gl_view_move_ids()
        if not move_ids:
            return Account
        counterparts = self.env['account.move.line'].sudo().search(
            self._gl_period_line_domain(move_ids) + [
                '|',
                ('account_id.internal_type', '=', 'payable'),
                ('account_id.name', 'ilike', 'payable'),
            ]
        ).mapped('account_id')
        return counterparts

    def _gl_payable_vch_type_data(self):
        self.ensure_one()
        preferred = (
            'Purchase', 'JV', 'Debit Note', 'Credit Note',
            'Bank', 'Cash', 'Payment', 'Receipt', 'Sales',
        )
        months = OrderedDict()
        if self.date_from and self.date_to:
            cursor = date_type(self.date_from.year, self.date_from.month, 1)
            while cursor <= self.date_to:
                months[(cursor.year, cursor.month)] = {
                    'month': cursor.strftime('%b-%Y'),
                    'date_from': max(self.date_from, cursor),
                    'date_to': min(
                        self.date_to,
                        date_type(
                            cursor.year, cursor.month,
                            monthrange(cursor.year, cursor.month)[1],
                        ),
                    ),
                    'by_type': {},
                }
                if cursor.month == 12:
                    cursor = date_type(cursor.year + 1, 1, 1)
                else:
                    cursor = date_type(cursor.year, cursor.month + 1, 1)
        accounts = self._gl_payable_accounts()
        types_seen = set()
        if accounts:
            company_ids = accounts.mapped('company_id').ids or self._ledger_company_ids()
            domain = [
                ('account_id', 'in', accounts.ids),
                ('company_id', 'in', company_ids),
                ('parent_state', '=', 'posted'),
                ('display_type', '=', False),
            ]
            if self.date_from:
                domain.append(('date', '>=', self.date_from))
            if self.date_to:
                domain.append(('date', '<=', self.date_to))
            for line in self.env['account.move.line'].sudo().search(
                    domain, order='date, id'):
                key = (line.date.year, line.date.month)
                row = months.setdefault(key, {
                    'month': line.date.strftime('%b-%Y'),
                    'date_from': date_type(line.date.year, line.date.month, 1),
                    'date_to': date_type(
                        line.date.year, line.date.month,
                        monthrange(line.date.year, line.date.month)[1],
                    ),
                    'by_type': {},
                })
                vch_type = self._gl_payable_vch_type_label(line.move_id)
                types_seen.add(vch_type)
                slot = row['by_type'].setdefault(vch_type, {
                    'debit': 0.0,
                    'credit': 0.0,
                })
                slot['debit'] += line.debit or 0.0
                slot['credit'] += line.credit or 0.0
        type_names = ['Purchase', 'JV']
        for name in preferred:
            if name not in type_names and name in types_seen:
                type_names.append(name)
        type_names.extend(sorted(types_seen - set(type_names)))
        return {
            'months': list(months.values()),
            'types': type_names,
            'account_ids': accounts.ids,
        }

    def _build_gl_payable_vch_type_html(self):
        data = self._gl_payable_vch_type_data()
        types = data['types']
        account_ids = data['account_ids']
        totals = {
            vch_type: {'debit': 0.0, 'credit': 0.0} for vch_type in types
        }

        def amount_link(amount, metric, row):
            text = self._fmt_gl_cell(amount) or '-'
            if not account_ids or abs(amount or 0.0) < 0.00001:
                return self._esc(text)
            return (
                '<a href="#" class="cpa_tally_ca_exp_amount_link" '
                'data-account-ids="%s" data-metric="%s" '
                'data-date-from="%s" data-date-to="%s">%s</a>'
            ) % (
                ','.join(str(value) for value in sorted(account_ids)),
                metric,
                fields.Date.to_string(row['date_from']),
                fields.Date.to_string(row['date_to']),
                self._esc(text),
            )

        head = ''.join(
            '<th class="o-tally-amt">%s Dr</th><th class="o-tally-amt">%s Cr</th>'
            % (self._esc(vch_type), self._esc(vch_type))
            for vch_type in types
        )
        body = []
        for sr, row in enumerate(data['months'], 1):
            cells = []
            for vch_type in types:
                slot = row['by_type'].get(vch_type) or {'debit': 0.0, 'credit': 0.0}
                totals[vch_type]['debit'] += slot['debit']
                totals[vch_type]['credit'] += slot['credit']
                cells.append(
                    '<td class="o-tally-amt">%s</td><td class="o-tally-amt">%s</td>'
                    % (
                        amount_link(slot['debit'], 'ca_debit', row),
                        amount_link(slot['credit'], 'ca_credit', row),
                    )
                )
            body.append(
                '<tr><td class="cpa_tally_gl_month_sr">%s</td>'
                '<td class="cpa_tally_gl_month_name">%s</td>%s</tr>'
                % (sr, self._esc(row['month']), ''.join(cells))
            )
        if not body:
            body.append(
                '<tr><td colspan="%s" class="o-tally-empty">%s</td></tr>'
                % (2 + (len(types) * 2), self._esc(_('No payable activity.')))
            )
        total_row = {
            'date_from': self.date_from,
            'date_to': self.date_to,
        }
        foot = ''.join(
            '<th class="o-tally-amt">%s</th><th class="o-tally-amt">%s</th>'
            % (
                amount_link(totals[vch_type]['debit'], 'ca_debit', total_row),
                amount_link(totals[vch_type]['credit'], 'ca_credit', total_row),
            )
            for vch_type in types
        )
        return (
            '<div class="cpa_tally_gl_vch_type">'
            '<div class="cpa_tally_gl_view_head">%s</div>'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_gl_monthly_table '
            'cpa_tally_gl_vch_type_table">'
            '<thead><tr><th>Sr.</th><th>Month</th>%s</tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot><tr><th colspan="2">Total</th>%s</tr></tfoot>'
            '</table></div>'
        ) % (
            self._esc(_('Voucher Type View - Payable')),
            head,
            ''.join(body),
            foot,
        )

    def _build_gl_exact_drill_html(self):
        self.ensure_one()
        domain = [
            ('account_id', 'in', self.ca_exp_drill_account_ids.ids),
            ('company_id', 'in', self._ledger_company_ids()),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ]
        if self.date_from:
            domain.append(('date', '>=', self.date_from))
        if self.date_to:
            domain.append(('date', '<=', self.date_to))
        if self.ca_exp_drill_metric == 'ca_credit':
            domain.append(('credit', '>', 0))
        elif self.ca_exp_drill_metric in ('ca_debit', 'expense_amount'):
            domain.append(('debit', '>', 0))
        lines = self.env['account.move.line'].search(
            domain, order='account_id, date, id',
        )
        grouped = OrderedDict()
        for line in lines:
            name = line.account_id.name or ''
            key = ' '.join(name.strip().lower().split())
            row = grouped.setdefault(key, {
                'name': name,
                'account_ids': set(),
                'debit': 0.0,
                'credit': 0.0,
            })
            row['account_ids'].add(line.account_id.id)
            row['debit'] += line.debit or 0.0
            row['credit'] += line.credit or 0.0
        body = []
        total_debit = 0.0
        total_credit = 0.0
        date_from = fields.Date.to_string(self.date_from) if self.date_from else ''
        date_to = fields.Date.to_string(self.date_to) if self.date_to else ''
        metric = self.ca_exp_drill_metric or 'ca_balance'
        for row in sorted(grouped.values(), key=lambda value: value['name'].lower()):
            total_debit += row['debit']
            total_credit += row['credit']
            ids = ','.join(str(value) for value in sorted(row['account_ids']))

            def amount(value, link_metric):
                text = self._fmt_gl_cell(value) or '-'
                if abs(value or 0.0) < 0.00001:
                    return self._esc(text)
                return (
                    '<a href="#" class="cpa_tally_ca_exp_amount_link" '
                    'data-account-ids="%s" data-metric="%s" '
                    'data-date-from="%s" data-date-to="%s">%s</a>'
                ) % (
                    ids, link_metric, date_from, date_to, self._esc(text),
                )

            debit_metric = (
                'expense_amount' if metric == 'expense_amount' else 'ca_debit'
            )
            body.append(
                '<tr><td class="cpa_tally_gl_name">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td></tr>'
                % (
                    self._esc(row['name']),
                    amount(row['debit'], debit_metric),
                    amount(row['credit'], 'ca_credit'),
                    amount(row['debit'] - row['credit'], metric),
                )
            )
        if not body:
            body.append(
                '<tr><td colspan="4" class="o-tally-empty">%s</td></tr>'
                % self._esc(_('No GL lines in exact scope.'))
            )
        return (
            '<div class="cpa_tally_gl_view cpa_tally_gl_exact">'
            '<div class="cpa_tally_gl_view_head">%s</div>'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_gl_matrix">'
            '<thead><tr><th class="cpa_tally_gl_name_col">Name of Ledgers</th>'
            '<th class="o-tally-amt">Debit</th>'
            '<th class="o-tally-amt">Credit</th>'
            '<th class="o-tally-amt">Net</th></tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot><tr class="cpa_tally_gl_grand">'
            '<th class="cpa_tally_gl_name">Total (This period)</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th>'
            '<th class="o-tally-amt">%s</th>'
            '</tr></tfoot></table></div>'
        ) % (
            self._esc(_('GL View — exact selected ledgers')),
            ''.join(body),
            self._esc(self._fmt_gl_cell(total_debit) or '-'),
            self._esc(self._fmt_gl_cell(total_credit) or '-'),
            self._esc(self._fmt_gl_cell(total_debit - total_credit) or '-'),
        )

    def _build_gl_view_html(self):
        self.ensure_one()
        if self.ca_exp_drill_account_ids:
            return (
                '<div class="cpa_tally_gl_layout">%s%s%s</div>'
                % (
                    self._build_gl_exact_drill_html(),
                    self._build_gl_monthly_view_html(),
                    self._build_gl_payable_vch_type_html(),
                )
            )
        data = self._gl_view_matrix_data()
        cols = data['columns']
        head = ''.join(
            '<th class="o-tally-amt">%s</th>' % self._esc(label)
            for _key, label in cols
        )
        body = []
        if data.get('opening_row') and data.get('show_branch_wise'):
            body.append(self._build_gl_row_html(data['opening_row'], cols))
        if data.get('show_branch_wise') and data.get('sections'):
            for section in data['sections']:
                branch_key = section['branch_key']
                header = {
                    'name': _('Branch: %s — click to expand') % section['branch_name'],
                    'cells': section['header_cells'],
                }
                header_cells = ''.join(
                    '<td class="o-tally-amt"><b>%s</b></td>' % self._esc(
                        self._fmt_gl_cell(header['cells'].get(key)) or '-'
                    )
                    for key, _label in cols
                )
                body.append(
                    '<tr class="cpa_tally_gl_row cpa_tally_gl_branch_fold" '
                    'data-fold-branch="%s">'
                    '<td class="cpa_tally_gl_name"><b>%s</b></td>%s</tr>' % (
                        self._esc(branch_key),
                        self._esc(header['name']),
                        header_cells,
                    )
                )
                for row in section.get('rows') or []:
                    body.append(self._build_gl_row_html(
                        row, cols,
                        extra_css='cpa_tally_gl_branch_detail o-tally-branch-collapsed',
                        extra_attr=' data-fold-branch="%s"' % self._esc(branch_key),
                    ))
        else:
            for row in data.get('rows') or []:
                if row.get('is_closing'):
                    continue
                body.append(self._build_gl_row_html(row, cols))
        if not body:
            body.append(
                '<tr><td colspan="%s" class="o-tally-empty">No GL lines in strict scope.</td></tr>'
                % (len(cols) + 1)
            )
        totals = data['totals']
        total_cells = []
        for key, label in cols:
            val = totals.get(key) or 0.0
            css = 'o-tally-amt cpa_tally_gl_total'
            if key == 'net' and (abs(val) < 0.5 or data.get('balanced')):
                css += ' cpa_tally_gl_net_nil'
                text = '-'
            else:
                text = self._fmt_gl_cell(val) or '-'
            total_cells.append('<td class="%s">%s</td>' % (css, self._esc(text)))
        body.append(
            '<tr class="cpa_tally_gl_grand">'
            '<td class="cpa_tally_gl_name o-tally-foot-label">%s</td>%s</tr>' % (
                self._esc(_('Total (This period)')),
                ''.join(total_cells),
            )
        )
        if data.get('closing_row'):
            body.append(self._build_gl_row_html(data['closing_row'], cols))
        branch_hint = ''
        if data.get('show_branch_wise'):
            branch_hint = ' ' + _('(grouped by branch — click branch row to expand)')
        return (
            '<div class="cpa_tally_gl_layout">'
            '<div class="cpa_tally_gl_view">'
            '<div class="cpa_tally_gl_view_head">%s%s</div>'
            '<table class="cpa_tally_ledger_vch_table cpa_tally_gl_matrix">'
            '<thead><tr>'
            '<th class="cpa_tally_gl_name_col">%s</th>%s'
            '</tr></thead><tbody>%s</tbody></table></div>'
            '%s%s</div>'
        ) % (
            self._esc(_('GL View — chocolate ledgers (debit = credit)')),
            self._esc(branch_hint),
            self._esc(_('Name of Ledgers')),
            head,
            ''.join(body),
            self._build_gl_monthly_view_html(),
            self._build_gl_payable_vch_type_html(),
        )

    def _build_fold_toggle_html(self):
        self.ensure_one()
        fold = self.voucher_fold or 'vouchers'
        ca_drill = bool(self.env.context.get('cpabooks_ca_exp_drill'))

        def _btn(mode, label, exit_label=None):
            css = 'cpa_tally_vch_fold_btn'
            active = fold == mode
            if active:
                css += ' is-active'
            show_label = exit_label if active and exit_label else label
            toggle_attr = ''
            if active and exit_label:
                toggle_attr = ' data-toggle-exit="vouchers"'
            return (
                '<button type="button" class="%s" data-fold="%s"%s>%s</button>'
            ) % (css, mode, toggle_attr, self._esc(show_label))

        branch_css = 'cpa_tally_branch_wise_btn'
        if self.show_branch_wise:
            branch_css += ' is-active'
        branch_label = _('Branch Wise ✓') if self.show_branch_wise else _('Show Branch Wise')

        few_css = 'cpa_tally_few_ledgers_btn'
        if not self.show_all_ledgers:
            few_css += ' is-active'
        few_label = (
            _('Show all ledgers')
            if not self.show_all_ledgers
            else _('Show few ledgers')
        )

        period_btn = ''
        if fold in ('monthly', 'yearly'):
            period_btn = (
                '<button type="button" class="cpa_tally_period_fold_toggle" '
                'data-state="collapsed">%s</button>'
            ) % self._esc(_('Expand'))

        journal_items_button = _btn(
            'journal_items', _('Show Journal Items'), _('Exit Journal Items'),
        )
        drill_jv_buttons = ''
        if ca_drill:
            journal_items_button = (
                '<button type="button" '
                'class="cpa_tally_ca_exp_journal_items">%s</button>'
            ) % self._esc(_('Journal Items'))
            drill_jv_buttons = (
                '<button type="button" '
                'class="cpa_tally_ca_pass_monthly_jv">%s</button>'
                '<button type="button" '
                'class="cpa_tally_ca_pass_missing_jv">%s</button>'
            ) % (
                self._esc(_('Pass Monthly JV')),
                self._esc(_('Pass Missing JV')),
            )

        return (
            '<div class="cpa_tally_vch_fold_toggle">'
            '%s%s%s%s%s%s%s'
            '%s'
            '%s%s'
            '<button type="button" class="%s">%s</button>'
            '<button type="button" class="%s">%s</button>'
            '</div>'
        ) % (
            journal_items_button,
            _btn('by_document', _('View by Document'), _('Exit Document View')),
            _btn(
                'by_document_all',
                _('View by Document - All'),
                _('Exit Document All'),
            ),
            _btn('monthly', _('Show Monthly'), _('Exit Monthly')),
            _btn('yearly', _('Show Yearly'), _('Exit Yearly')),
            period_btn,
            drill_jv_buttons,
            _btn('vouchers', _('Show Vouchers')),
            _btn('gl_view', _('GL View'), _('Exit GL View')),
            _btn('tables', _('Tables'), _('Exit Tables')),
            branch_css,
            self._esc(branch_label),
            few_css,
            self._esc(few_label),
        )

    def _build_related_and_fold_html(self):
        self.ensure_one()
        return (
            '<div class="cpa_tally_related_fold_row">'
            '<div class="cpa_tally_related_fold_ledgers">%s</div>'
            '%s'
            '</div>'
        ) % (
            self._build_related_ledgers_html(),
            self._build_fold_toggle_html(),
        )

    def _build_voucher_html(self):
        master_hint = ''
        if self._is_related_view():
            master_hint = (
                '<span class="cpa_tally_master_ref">Related to master: '
                '<b>%s</b></span>'
            ) % self._esc(self._master_display_name())
        combo_html = self._build_combo_tags_html()
        related_html = self._build_related_and_fold_html()
        ledger_name = self.account_id.name or self.partner_id.name or ''
        period = '%s to %s' % (
            self._fmt_date(self.date_from), self._fmt_date(self.date_to),
        )
        table_tools = ''
        if (self.voucher_fold or 'vouchers') in ('tables', 'by_document_all'):
            table_tools = self._build_table_toolbar_html()
        head = (
            '<div class="cpa_tally_ledger_vouchers">'
            '<div class="cpa_tally_ledger_vch_head">'
            '<div class="cpa_tally_ledger_vch_head_left">Ledger Vouchers</div>'
            '<div class="cpa_tally_ledger_vch_head_right">%s</div>'
            '</div>'
            '<div class="cpa_tally_ledger_vch_sub">'
            '<div class="cpa_tally_ledger_vch_sub_row">'
            '<span>Ledger:</span> <b>%s</b>'
            '%s'
            '%s'
            '%s'
            '</div>'
            '%s'
            '</div>'
        ) % (
            self._esc(period),
            self._esc(ledger_name),
            master_hint,
            combo_html,
            table_tools,
            related_html,
        )
        if (self.voucher_fold or 'vouchers') == 'tables':
            return head + self._build_ledger_tables_html() + '</div>'
        if (self.voucher_fold or 'vouchers') == 'by_document_all':
            return head + self._build_document_all_tables_html() + '</div>'
        if (self.voucher_fold or 'vouchers') == 'gl_view':
            return head + self._build_gl_view_html() + '</div>'
        if (self.voucher_fold or 'vouchers') == 'journal_items':
            return head + self._build_journal_items_html() + '</div>'
        if (self.voucher_fold or 'vouchers') == 'by_document':
            return head + self._build_by_document_html() + '</div>'

        data = self._voucher_report_data()
        display_rows = self._apply_voucher_display(
            data['rows'], self.voucher_fold or 'vouchers',
        )
        pmt_toolbar = self._build_voucher_payment_toolbar_html(display_rows)
        body = []
        for row in display_rows:
            move_id = row['move'].id if row.get('move') else ''
            css = 'o-tally-vch'
            extra_attr = ''
            if row.get('is_opening'):
                css += ' o-tally-opening'
            if row.get('is_fold'):
                css += ' o-tally-fold'
            if row.get('is_branch_fold'):
                css += ' o-tally-branch-fold'
            if row.get('is_branch_detail'):
                css += ' o-tally-branch-detail o-tally-branch-collapsed'
            fold_key = row.get('fold_key')
            if fold_key and not row.get('is_branch_fold'):
                if row.get('is_fold') and not row.get('is_fold_detail'):
                    css += ' o-tally-fold-month'
                elif row.get('is_fold_detail'):
                    css += ' o-tally-fold-detail o-tally-fold-collapsed'
                extra_attr += ' data-fold-month="%s"' % self._esc(fold_key)
            branch_key = row.get('branch_fold_key') or (
                row.get('fold_key') if str(row.get('fold_key') or '').startswith('branch-') else ''
            )
            if branch_key:
                extra_attr += ' data-fold-branch="%s"' % self._esc(branch_key)
            pmt_check = ''
            if row.get('pmt_eligible') and move_id:
                inv_date = ''
                move = row.get('move')
                if move:
                    day = move.invoice_date or move.date
                    if day:
                        inv_date = fields.Date.to_string(day)
                pmt_check = (
                    '<input type="checkbox" class="cpa_tally_vch_pmt_check"'
                    ' data-move-id="%s" data-invoice-date="%s"/>'
                    % (move_id, self._esc(inv_date))
                )
            pmt_status = row.get('pmt_status') or ''
            pmt_css = ''
            if pmt_status == _('Paid'):
                pmt_css = ' cpa_tally_pmt_paid'
            elif pmt_status == _('Not Paid'):
                pmt_css = ' cpa_tally_pmt_unpaid'
            body.append(
                '<tr class="%s" data-move-id="%s"%s>'
                '<td class="cpa_tally_vch_pmt_sel">%s</td>'
                '<td class="o-tally-date">%s</td>'
                '<td class="o-tally-part">%s</td>'
                '<td class="o-tally-type">%s</td>'
                '<td class="o-tally-no">%s</td>'
                '<td class="o-tally-pmt%s">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt">%s</td>'
                '<td class="o-tally-amt o-tally-bal">%s</td>'
                '</tr>' % (
                    css,
                    move_id,
                    extra_attr,
                    pmt_check,
                    self._esc(self._fmt_date(row.get('date'))),
                    self._esc(row.get('particulars') or ''),
                    self._esc(row.get('vch_type') or ''),
                    self._esc(row.get('vch_no') or ''),
                    pmt_css,
                    self._esc(pmt_status),
                    self._esc(self._fmt_dash(row.get('debit'))),
                    self._esc(self._fmt_dash(row.get('credit'))),
                    self._esc(self._fmt_bal(row.get('balance'))),
                )
            )
        if len(display_rows) <= 1:
            body.append(
                '<tr><td colspan="9" class="o-tally-empty">No vouchers in this period.</td></tr>'
            )
        return (
            '%s'
            '%s'
            '<table class="cpa_tally_ledger_vch_table">'
            '<thead><tr>'
            '<th class="cpa_tally_vch_pmt_sel_all">'
            '<input type="checkbox" class="cpa_tally_vch_pmt_sel_all_cb"/>'
            '</th>'
            '<th>Date</th><th>Particulars</th><th>Vch Type</th>'
            '<th>Vch No</th><th>Pmt Status</th><th>Debit</th><th>Credit</th><th>Balance</th>'
            '</tr></thead>'
            '<tbody>%s</tbody>'
            '<tfoot>'
            '<tr class="o-tally-foot">'
            '<td></td>'
            '<td></td>'
            '<td colspan="4" class="o-tally-foot-label">Current Total :</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt o-tally-bal">%s</td>'
            '</tr>'
            '<tr class="o-tally-foot">'
            '<td></td>'
            '<td></td>'
            '<td colspan="4" class="o-tally-foot-label">Balance :</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt"></td>'
            '</tr>'
            '<tr class="o-tally-foot o-tally-grand">'
            '<td></td>'
            '<td></td>'
            '<td colspan="4" class="o-tally-foot-label">Grand Total :</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt">%s</td>'
            '<td class="o-tally-amt"></td>'
            '</tr>'
            '</tfoot>'
            '</table>'
            '</div>'
        ) % (
            head,
            pmt_toolbar,
            ''.join(body),
            self._esc(self._fmt_dash(data['period_debit'])),
            self._esc(self._fmt_dash(data['period_credit'])),
            self._esc(self._fmt_bal(data['closing'])),
            self._esc(self._fmt_dash(data['foot_bal_dr'])),
            self._esc(self._fmt_dash(data['foot_bal_cr'])),
            self._esc(self._fmt_dash(data['grand_dr'])),
            self._esc(self._fmt_dash(data['grand_cr'])),
        )

    def action_export_excel(self):
        self.ensure_one()
        if self.view_mode != 'vouchers':
            return True
        data = self._voucher_report_data()
        import base64
        import io
        import re
        try:
            from odoo.tools.misc import xlsxwriter
        except ImportError:
            xlsxwriter = None
        if not xlsxwriter:
            from odoo.exceptions import UserError
            raise UserError(_('Excel export is not available on this server.'))

        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        sheet = book.add_worksheet('Ledger')
        title = book.add_format({'bold': True, 'font_size': 14})
        head = book.add_format({
            'bold': True, 'bg_color': '#1f7a68', 'font_color': '#FFFFFF',
            'border': 1, 'align': 'center',
        })
        text = book.add_format({'border': 1})
        money = book.add_format({'num_format': '#,##0', 'border': 1, 'align': 'right'})
        money_bold = book.add_format({
            'num_format': '#,##0', 'border': 1, 'align': 'right', 'bold': True,
        })
        money_red = book.add_format({
            'num_format': '#,##0', 'border': 1, 'align': 'right',
            'bold': True, 'font_color': '#C00000',
        })
        label = book.add_format({'bold': True, 'align': 'left'})
        grand_label = book.add_format({
            'bold': True, 'align': 'left', 'font_color': '#375623', 'bg_color': '#C6E0B4',
        })
        grand_money = book.add_format({
            'num_format': '#,##0', 'border': 1, 'align': 'right',
            'bold': True, 'font_color': '#375623', 'bg_color': '#C6E0B4',
        })
        opening_row = book.add_format({'bold': True, 'border': 1})

        def write_amt(row, col, amount, fmt=None):
            try:
                value = float(amount or 0.0)
            except (TypeError, ValueError):
                value = 0.0
            cell_fmt = fmt or money
            if abs(value) < 0.00001:
                sheet.write_blank(row, col, None, cell_fmt)
            else:
                sheet.write_number(row, col, value, cell_fmt)

        sheet.write(0, 0, 'Ledger Vouchers', title)
        sheet.write(1, 0, data['period'])
        sheet.write(2, 0, 'Ledger: %s' % data['ledger_name'])

        headers = ['Date', 'Particulars', 'Vch Type', 'Vch No', 'Debit', 'Credit', 'Balance']
        for col, header in enumerate(headers):
            sheet.write(4, col, header, head)

        excel_row = 5
        for row in data['rows']:
            date_fmt = opening_row if row.get('is_opening') else text
            sheet.write(excel_row, 0, self._fmt_date(row.get('date')), date_fmt)
            sheet.write(excel_row, 1, row.get('particulars') or '', date_fmt)
            sheet.write(excel_row, 2, row.get('vch_type') or '', date_fmt)
            sheet.write(excel_row, 3, row.get('vch_no') or '', date_fmt)
            debit_fmt = money_red if row.get('is_opening') and row.get('debit') else (
                money_bold if row.get('is_opening') else money
            )
            credit_fmt = money_red if row.get('is_opening') and row.get('credit') else (
                money_bold if row.get('is_opening') else money
            )
            write_amt(excel_row, 4, row.get('debit'), debit_fmt)
            write_amt(excel_row, 5, row.get('credit'), credit_fmt)
            write_amt(excel_row, 6, self._bal_number(row.get('balance')), money_bold if row.get('is_opening') else money)
            excel_row += 1

        excel_row += 1
        sheet.write(excel_row, 3, 'Current Total', label)
        write_amt(excel_row, 4, data['period_debit'], money_bold)
        write_amt(excel_row, 5, data['period_credit'], money_bold)
        write_amt(excel_row, 6, self._bal_number(data['closing']), money_bold)

        excel_row += 1
        sheet.write(excel_row, 3, 'Balance', label)
        write_amt(excel_row, 4, data['foot_bal_dr'], money_bold)
        write_amt(excel_row, 5, data['foot_bal_cr'], money_red if data['foot_bal_cr'] else money_bold)

        excel_row += 1
        sheet.write(excel_row, 3, 'Grand Total', grand_label)
        write_amt(excel_row, 4, data['grand_dr'], grand_money)
        write_amt(excel_row, 5, data['grand_cr'], grand_money)

        sheet.set_column(0, 0, 14)
        sheet.set_column(1, 1, 36)
        sheet.set_column(2, 3, 16)
        sheet.set_column(4, 6, 16)
        book.close()

        raw = output.getvalue()
        slug = re.sub(r'[^A-Za-z0-9._-]+', '_', data['ledger_name'] or 'ledger')
        filename = 'Ledger_%s.xlsx' % slug[:80]
        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'datas': base64.b64encode(raw),
            'res_model': self._name,
            'res_id': self.id,
            'type': 'binary',
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }
