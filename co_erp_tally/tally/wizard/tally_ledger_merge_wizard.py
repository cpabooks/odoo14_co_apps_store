# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class TallyLedgerMergeWizard(models.TransientModel):
    _name = 'tally.ledger.merge.wizard'
    _description = 'Merge Tally table ledgers'

    report_id = fields.Many2one('tally.ledger.report', required=True, ondelete='cascade')
    source_names = fields.Char(string='Selected ledgers', readonly=True)
    line_ids = fields.Many2many(
        'account.move.line',
        'tally_ledger_merge_line_rel',
        'wizard_id',
        'line_id',
        string='Journal items',
        readonly=True,
    )
    line_count = fields.Integer(compute='_compute_line_count')
    company_ids = fields.Many2many(
        'res.company',
        compute='_compute_company_ids',
        readonly=True,
    )
    related_account_ids = fields.Many2many(
        'account.account',
        'tally_ledger_merge_related_acc_rel',
        'wizard_id',
        'account_id',
        string='Related ledgers',
        readonly=True,
    )
    show_all_company_ledgers = fields.Boolean(
        string='Show all ledgers',
        default=False,
        help='Tick to choose any active ledger in the Tally company scope, not only related chips.',
    )
    available_account_ids = fields.Many2many(
        'account.account',
        'tally_ledger_merge_avail_rel',
        'wizard_id',
        'account_id',
        string='Available ledgers',
        compute='_compute_available_account_ids',
    )
    change_payment_ledger = fields.Boolean(
        string='Change payment ledger',
        default=True,
        help='Also change the same ledger on linked payment voucher payable lines.',
    )
    super_power = fields.Boolean(
        string='Super power (must accept)',
        default=False,
        help='Bypass payment voucher consistency checks and force the ledger change.',
    )
    target_account_id = fields.Many2one(
        'account.account',
        string='Merge into',
        domain="[('id', 'in', available_account_ids)]",
    )

    @api.depends('report_id')
    def _compute_company_ids(self):
        for wiz in self:
            if wiz.report_id:
                wiz.company_ids = self.env['res.company'].browse(
                    wiz.report_id._ledger_company_ids()
                )
            else:
                wiz.company_ids = self.env['res.company']

    @api.depends('line_ids')
    def _compute_line_count(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)

    def _all_company_account_ids(self):
        self.ensure_one()
        if not self.company_ids:
            return self.env['account.account']
        return self.env['account.account'].search([
            ('company_id', 'in', self.company_ids.ids),
            ('deprecated', '=', False),
        ], order='code, id')

    @api.depends(
        'show_all_company_ledgers',
        'related_account_ids',
        'company_ids',
    )
    def _compute_available_account_ids(self):
        for wiz in self:
            if wiz.show_all_company_ledgers:
                wiz.available_account_ids = wiz._all_company_account_ids()
            else:
                wiz.available_account_ids = wiz.related_account_ids

    def _target_account_domain(self):
        self.ensure_one()
        if self.show_all_company_ledgers:
            if not self.company_ids:
                return [('id', '=', 0)]
            return [
                ('company_id', 'in', self.company_ids.ids),
                ('deprecated', '=', False),
            ]
        ids = self.related_account_ids.ids
        if not ids:
            return [('id', '=', 0)]
        return [('id', 'in', ids)]

    @api.onchange('show_all_company_ledgers')
    def _onchange_show_all_company_ledgers(self):
        if (
            self.target_account_id
            and self.target_account_id.id not in self.available_account_ids.ids
        ):
            self.target_account_id = False
        return {'domain': {'target_account_id': self._target_account_domain()}}

    def _target_by_company(self):
        self.ensure_one()
        target = self.target_account_id
        mapping = {}
        if not target:
            return mapping
        companies = self.line_ids.mapped('company_id')
        mapping[target.company_id.id] = target
        Account = self.env['account.account']
        others = Account.search([
            ('code', '=', target.code),
            ('company_id', 'in', companies.ids),
            ('deprecated', '=', False),
        ])
        for acc in others:
            mapping.setdefault(acc.company_id.id, acc)
        missing = companies.filtered(lambda company: company.id not in mapping)
        if missing:
            named = Account.search([
                ('name', '=', target.name),
                ('company_id', 'in', missing.ids),
                ('deprecated', '=', False),
            ])
            for acc in named:
                mapping.setdefault(acc.company_id.id, acc)
        mapping[target.company_id.id] = target
        return mapping

    def _sql_set_account(self, lines, account):
        if not lines:
            return
        root_id = account.root_id.id if account.root_id else None
        self.env.cr.execute(
            """
            UPDATE account_move_line
               SET account_id = %s,
                   account_root_id = %s,
                   write_uid = %s,
                   write_date = (now() at time zone 'UTC')
             WHERE id IN %s
            """,
            (account.id, root_id, self.env.uid, tuple(lines.ids)),
        )
        lines.invalidate_cache(['account_id', 'account_root_id'])

    def _merge_force_ctx(self):
        self.ensure_one()
        ctx = dict(self.env.context)
        ctx.update({
            'check_move_validity': False,
            'skip_account_move_synchronization': True,
            'tracking_disable': True,
            'mail_notrack': True,
        })
        if self.super_power:
            ctx['cpabooks_aml_merge_super_power'] = True
        return ctx

    def _sync_payment_destination(self, lines, account):
        if account.internal_type not in ('receivable', 'payable'):
            return
        payments = lines.mapped('move_id.payment_id').exists()
        if not payments:
            return
        for payment in payments:
            if payment.destination_account_id.id == account.id:
                continue
            self.env.cr.execute(
                """
                UPDATE account_payment
                   SET destination_account_id = %s,
                       write_uid = %s,
                       write_date = (now() at time zone 'UTC')
                 WHERE id = %s
                """,
                (account.id, self.env.uid, payment.id),
            )
        payments.invalidate_cache(['destination_account_id'])

    def _force_set_account(self, lines, account):
        recs = lines.exists()
        if not recs:
            return recs, self.env['account.move.line']
        ctx = self._merge_force_ctx()
        if self.super_power:
            self._sql_set_account(recs, account)
            leftover = recs.filtered(lambda line: line.account_id.id != account.id)
            if not leftover:
                self._sync_payment_destination(recs, account)
            return recs - leftover, leftover
        try:
            recs.with_context(**ctx).write({'account_id': account.id})
            recs.invalidate_cache(['account_id'])
        except Exception:
            recs.invalidate_cache(['account_id'])
        leftover = recs.filtered(lambda line: line.account_id.id != account.id)
        if leftover:
            self._sql_set_account(leftover, account)
            leftover = leftover.filtered(lambda line: line.account_id.id != account.id)
        return recs - leftover, leftover

    def _merge_line_allowed(self, line):
        if not line or line.display_type:
            return False
        if not line.reconciled:
            return True
        return line.account_id.internal_type == 'payable'

    def _payment_lines_for_merge(self, from_accounts, source_lines):
        """Payable lines on payment vouchers reconciled to selected bill lines."""
        self.ensure_one()
        if not from_accounts:
            return self.env['account.move.line']
        from_ids = set(from_accounts.ids)
        source_ids = set(source_lines.ids)
        payment_lines = self.env['account.move.line']
        seen_line_ids = set(source_ids)

        def _counterpart(line, partial):
            return (
                partial.credit_move_id
                if partial.debit_move_id == line
                else partial.debit_move_id
            )

        for line in source_lines:
            for partial in (line.matched_debit_ids | line.matched_credit_ids):
                counterpart = _counterpart(line, partial)
                if not counterpart or counterpart.id in seen_line_ids:
                    continue
                if counterpart.account_id.id in from_ids:
                    payment_lines |= counterpart
                    seen_line_ids.add(counterpart.id)
        return payment_lines

    def action_merge(self):
        self.ensure_one()
        target = self.target_account_id
        if not target:
            raise UserError(_('Select a ledger to merge into.'))
        if not self.line_ids:
            raise UserError(_('No journal items to merge.'))
        mapping = self._target_by_company()
        skipped = []
        groups = defaultdict(lambda: self.env['account.move.line'])
        accounts = {}
        merge_lines = self.env['account.move.line']
        for line in self.line_ids:
            mapped = mapping.get(line.company_id.id)
            if not mapped:
                skipped.append(_(
                    '%s: no matching ledger %s in %s'
                ) % (
                    line.move_id.name or line.move_id.id,
                    target.display_name,
                    line.company_id.display_name,
                ))
                continue
            if line.account_id.id == mapped.id:
                continue
            if not self._merge_line_allowed(line):
                skipped.append(_('%s: reconciled — skip') % (
                    line.move_id.display_name or line.move_id.id,
                ))
                continue
            groups[mapped.id] |= line
            accounts[mapped.id] = mapped
            merge_lines |= line
        if self.change_payment_ledger and merge_lines:
            from_accounts = merge_lines.mapped('account_id')
            payment_lines = self._payment_lines_for_merge(from_accounts, merge_lines)
            for line in payment_lines:
                mapped = mapping.get(line.company_id.id)
                if not mapped or line.account_id.id == mapped.id:
                    continue
                if not self._merge_line_allowed(line):
                    continue
                groups[mapped.id] |= line
                accounts[mapped.id] = mapped
        changed = 0
        for acc_id, lines in groups.items():
            account = accounts[acc_id]
            try:
                done, leftover = self._force_set_account(lines, account)
                changed += len(done)
                for line in leftover:
                    skipped.append(_('%s: account did not stay on %s') % (
                        line.move_id.display_name or line.id,
                        account.display_name,
                    ))
            except Exception as err:
                moves = lines.mapped('move_id')
                skipped.append('%s: %s' % (
                    ', '.join(moves.mapped('name') or [str(err)]),
                    err,
                ))
        if not changed:
            raise UserError(_(
                'No lines were changed.\n%s'
            ) % ('\n'.join(skipped) or _('Check lock date or reconciliation.')))
        if self.report_id:
            self.report_id.with_context(cpabooks_skip_ledger_rebuild=True).write(
                self.report_id._html_write_vals()
            )
        return {'type': 'ir.actions.act_window_close'}
