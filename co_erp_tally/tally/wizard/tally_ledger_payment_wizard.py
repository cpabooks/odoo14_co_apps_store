# -*- coding: utf-8 -*-
import logging
import time
from collections import OrderedDict

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class TallyLedgerPaymentWizard(models.TransientModel):
    _name = 'tally.ledger.payment.wizard'
    _description = 'Register payment for Tally voucher bills'

    report_id = fields.Many2one('tally.ledger.report', required=True, ondelete='cascade')
    line_ids = fields.One2many(
        'tally.ledger.payment.wizard.line',
        'wizard_id',
        string='Bills',
        readonly=True,
    )
    company_id = fields.Many2one('res.company', compute='_compute_company_id', readonly=True)
    currency_id = fields.Many2one('res.currency', compute='_compute_currency_id', readonly=True)
    amount = fields.Monetary(compute='_compute_amount', currency_field='currency_id', readonly=True)
    use_bill_date = fields.Boolean(
        string='Set bill date',
        default=True,
        help='When enabled, each payment is posted on that bill\'s date.',
    )
    payment_date = fields.Date(string='Payment Date', required=True)
    journal_id = fields.Many2one(
        'account.journal',
        string='Payment Journal',
        required=True,
        domain="[('company_id', '=', company_id), ('type', 'in', ('bank', 'cash'))]",
    )

    @api.depends('line_ids.move_id.company_id')
    def _compute_company_id(self):
        for wiz in self:
            companies = wiz.line_ids.mapped('move_id.company_id')
            wiz.company_id = companies[:1]

    @api.depends('company_id')
    def _compute_currency_id(self):
        for wiz in self:
            wiz.currency_id = wiz.company_id.currency_id if wiz.company_id else False

    @api.depends('line_ids.amount_residual', 'currency_id')
    def _compute_amount(self):
        for wiz in self:
            wiz.amount = sum(abs(line.amount_residual or 0.0) for line in wiz.line_ids)

    @api.onchange('use_bill_date')
    def _onchange_use_bill_date(self):
        if self.use_bill_date:
            dates = [d for d in self.line_ids.mapped('invoice_date') if d]
            if dates:
                self.payment_date = min(dates)

    def _payment_moves(self):
        self.ensure_one()
        return self.line_ids.mapped('move_id').filtered(
            lambda m: m.state == 'posted'
            and m.move_type in ('in_invoice', 'in_refund')
        )

    def _open_moves(self, moves=None):
        moves = moves or self._payment_moves()
        return moves.filtered(
            lambda m: not m.currency_id.is_zero(abs(m.amount_residual or 0.0))
        )

    def _payment_context(self, moves):
        moves = moves.exists()
        return {
            'active_model': 'account.move',
            'active_ids': moves.ids,
            'active_id': moves[:1].id,
            'dont_redirect_to_payments': True,
            'mail_create_nolog': True,
            'mail_create_nosubscribe': True,
            'tracking_disable': True,
            'cpabooks_skip_ledger_rebuild': True,
        }

    def _fast_pay_moves(self, moves, payment_date):
        """Post vendor payment directly — skip account.payment.register wizard."""
        self.ensure_one()
        moves = moves.exists().filtered(
            lambda m: m.state == 'posted'
            and m.move_type in ('in_invoice', 'in_refund')
            and not m.currency_id.is_zero(abs(m.amount_residual or 0.0))
        )
        if not moves:
            return self.env['account.payment']

        journal = self.journal_id
        company = moves[0].company_id
        partner = moves[0].partner_id.commercial_partner_id
        amount = sum(abs(m.amount_residual or 0.0) for m in moves)
        payment_method = journal.outbound_payment_method_ids[:1]
        if not payment_method:
            payment_method = self.env['account.payment.method'].search([
                ('payment_type', '=', 'outbound'),
            ], limit=1)
        if not payment_method:
            raise UserError(_('No outbound payment method on journal %s.') % journal.display_name)

        vals = {
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': partner.id,
            'amount': amount,
            'currency_id': moves[0].currency_id.id,
            'journal_id': journal.id,
            'payment_method_id': payment_method.id,
            'date': payment_date,
            'ref': ', '.join(moves.mapped('name')),
            'company_id': company.id,
        }
        if 'is_invoice_date' in self.env['account.payment']._fields:
            vals['is_invoice_date'] = bool(self.use_bill_date)

        payment = self.env['account.payment'].with_context(
            self._payment_context(moves),
        ).create(vals)
        payment.action_post()
        return payment

    def action_register_payment(self):
        self.ensure_one()
        t_total = time.perf_counter()
        moves = self._payment_moves()
        if not moves:
            raise UserError(_('No vendor bills to pay.'))
        companies = moves.mapped('company_id')
        if len(companies) > 1:
            raise UserError(_('Select bills from one company only.'))
        open_moves = self._open_moves(moves)
        if not open_moves:
            raise UserError(_('Selected bills are already paid.'))

        open_ids = set(open_moves.ids)
        payment_count = 0
        t_pay = time.perf_counter()
        if self.use_bill_date:
            by_date = OrderedDict()
            for line in self.line_ids:
                move = line.move_id
                if move.id not in open_ids:
                    continue
                pay_date = line.payment_date or fields.Date.context_today(self)
                by_date.setdefault(pay_date, self.env['account.move'])
                by_date[pay_date] |= move
            for pay_date, date_moves in by_date.items():
                t_batch = time.perf_counter()
                self._fast_pay_moves(date_moves, pay_date)
                payment_count += 1
                _logger.info(
                    'Tally payment wizard %s: date=%s bills=%s %.2fs',
                    self.id, pay_date, len(date_moves), time.perf_counter() - t_batch,
                )
        else:
            if not self.payment_date:
                raise UserError(_('Set a payment date.'))
            self._fast_pay_moves(open_moves, self.payment_date)
            payment_count = 1
        pay_secs = time.perf_counter() - t_pay

        t_refresh = time.perf_counter()
        if self.report_id:
            self.report_id.with_context(cpabooks_skip_ledger_rebuild=True).write(
                self.report_id._html_write_vals(),
            )
        refresh_secs = time.perf_counter() - t_refresh

        _logger.info(
            'Tally payment wizard %s: %s payment(s) for %s bill(s) pay=%.2fs refresh=%.2fs total=%.2fs',
            self.id, payment_count, len(open_moves), pay_secs, refresh_secs,
            time.perf_counter() - t_total,
        )
        return {'type': 'ir.actions.act_window_close'}


class TallyLedgerPaymentWizardLine(models.TransientModel):
    _name = 'tally.ledger.payment.wizard.line'
    _description = 'Tally Ledger Payment Wizard Line'
    _order = 'invoice_date, id'

    wizard_id = fields.Many2one(
        'tally.ledger.payment.wizard',
        required=True,
        ondelete='cascade',
    )
    move_id = fields.Many2one('account.move', string='Bill', required=True, readonly=True)
    name = fields.Char(string='Number', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Vendor', readonly=True)
    invoice_date = fields.Date(string='Bill Date', readonly=True)
    payment_date = fields.Date(
        string='Payment Date',
        compute='_compute_payment_date',
        readonly=True,
    )
    currency_id = fields.Many2one('res.currency', readonly=True)
    amount_total = fields.Monetary(string='Total', currency_field='currency_id', readonly=True)
    amount_residual = fields.Monetary(string='Amount Due', currency_field='currency_id', readonly=True)

    @api.depends('invoice_date', 'wizard_id.use_bill_date', 'wizard_id.payment_date')
    def _compute_payment_date(self):
        for line in self:
            wiz = line.wizard_id
            if wiz.use_bill_date:
                line.payment_date = line.invoice_date or wiz.payment_date
            else:
                line.payment_date = wiz.payment_date

    @api.model
    def create(self, vals):
        move = None
        if vals.get('move_id') and not vals.get('name'):
            move = self.env['account.move'].browse(vals['move_id'])
        if move and move.exists():
            vals.setdefault('name', move.name)
            vals.setdefault('partner_id', move.partner_id.id)
            vals.setdefault('invoice_date', move.invoice_date)
            vals.setdefault('currency_id', move.currency_id.id)
            vals.setdefault('amount_total', move.amount_total)
            vals.setdefault('amount_residual', move.amount_residual)
        return super().create(vals)
