# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class TallyLedgerChangeVendorWizard(models.TransientModel):
    _name = 'tally.ledger.change.vendor.wizard'
    _description = 'Change vendor on Tally table vouchers'

    report_id = fields.Many2one(
        'tally.ledger.report',
        required=True,
        ondelete='cascade',
    )
    move_ids = fields.Many2many(
        'account.move',
        'tally_ledger_cvn_move_rel',
        'wizard_id',
        'move_id',
        string='Vouchers',
        readonly=True,
    )
    move_count = fields.Integer(compute='_compute_move_count')
    new_partner_id = fields.Many2one(
        'res.partner',
        string='New Vendor',
        domain="['|', ('company_id', '=', False), ('company_id', 'in', company_ids)]",
    )
    company_ids = fields.Many2many(
        'res.company',
        compute='_compute_company_ids',
        readonly=True,
    )

    @api.depends('move_ids', 'report_id')
    def _compute_company_ids(self):
        for wiz in self:
            wiz.company_ids = wiz.move_ids.mapped('company_id')
            if wiz.report_id.company_id:
                wiz.company_ids |= wiz.report_id.company_id
    include_payments = fields.Boolean(
        string='Include linked payment(s)',
        default=True,
        help='When checked, reconciled payment vouchers linked to selected bills are updated too.',
    )
    summary = fields.Text(readonly=True)

    @api.depends('move_ids')
    def _compute_move_count(self):
        for wiz in self:
            wiz.move_count = len(wiz.move_ids)

    @api.model
    def _sql_update_move_vendor(self, move, new_partner):
        move.ensure_one()
        commercial_id = new_partner.commercial_partner_id.id
        uid = self.env.uid
        cr = self.env.cr
        cr.execute(
            """
            UPDATE account_move
               SET partner_id = %s,
                   commercial_partner_id = %s,
                   write_uid = %s,
                   write_date = (now() AT TIME ZONE 'UTC')
             WHERE id = %s
            """,
            [new_partner.id, commercial_id, uid, move.id],
        )
        cr.execute(
            """
            UPDATE account_move_line
               SET partner_id = %s,
                   write_uid = %s,
                   write_date = (now() AT TIME ZONE 'UTC')
             WHERE move_id = %s
               AND display_type IS NULL
            """,
            [new_partner.id, uid, move.id],
        )
        move.invalidate_cache(
            fnames=['partner_id', 'commercial_partner_id'],
            ids=[move.id],
        )
        move.line_ids.invalidate_cache(fnames=['partner_id'])

    @api.model
    def _sql_update_payments_vendor(self, payments, new_partner):
        payments = payments.exists()
        if not payments:
            return
        payment_ids = payments.ids
        move_ids = payments.mapped('move_id').ids
        uid = self.env.uid
        commercial_id = new_partner.commercial_partner_id.id
        cr = self.env.cr
        if move_ids:
            cr.execute(
                """
                UPDATE account_move
                   SET partner_id = %s,
                       commercial_partner_id = %s,
                       write_uid = %s,
                       write_date = (now() AT TIME ZONE 'UTC')
                 WHERE id = ANY(%s)
                """,
                [new_partner.id, commercial_id, uid, move_ids],
            )
            cr.execute(
                """
                UPDATE account_move_line
                   SET partner_id = %s,
                       write_uid = %s,
                       write_date = (now() AT TIME ZONE 'UTC')
                 WHERE move_id = ANY(%s)
                   AND display_type IS NULL
                """,
                [new_partner.id, uid, move_ids],
            )
        cr.execute(
            """
            UPDATE account_payment
               SET partner_id = %s,
                   write_uid = %s,
                   write_date = (now() AT TIME ZONE 'UTC')
             WHERE id = ANY(%s)
            """,
            [new_partner.id, uid, payment_ids],
        )
        payments.invalidate_cache(fnames=['partner_id'], ids=payment_ids)

    def _change_bill_vendor(self, bill, new_partner, include_payments):
        bill.ensure_one()
        if bill.partner_id == new_partner:
            return
        if hasattr(bill, '_pt_change_vendor'):
            bill._pt_change_vendor(new_partner, include_payments=include_payments)
            return
        self._sql_update_move_vendor(bill, new_partner)
        if include_payments and hasattr(bill, '_pt_find_bill_payments'):
            payments = bill._pt_find_bill_payments()
            if payments:
                if hasattr(bill, '_pt_change_payments_vendor_batch'):
                    bill._pt_change_payments_vendor_batch(
                        payments, bill.partner_id, new_partner,
                    )
                else:
                    self._sql_update_payments_vendor(payments, new_partner)

    def _change_payment_move_vendor(self, move, new_partner):
        move.ensure_one()
        payment = move.payment_id
        if not payment or payment.partner_id == new_partner:
            return
        if hasattr(move, '_pt_change_payments_vendor_batch'):
            move._pt_change_payments_vendor_batch(
                payment, payment.partner_id, new_partner,
            )
        else:
            self._sql_update_payments_vendor(payment, new_partner)

    def action_apply(self):
        self.ensure_one()
        if not self.new_partner_id:
            raise UserError(_('Select the new vendor.'))
        bills = self.move_ids.filtered(
            lambda m: m.move_type in ('in_invoice', 'in_refund') and m.state == 'posted'
        )
        payment_moves = self.move_ids.filtered(
            lambda m: m.payment_id and m.payment_id.payment_type == 'outbound'
        )
        if not bills and not payment_moves:
            raise UserError(_('No vendor bill or payment voucher selected.'))

        errors = []
        changed_bills = 0
        touched_pay_move_ids = set()

        for bill in bills:
            try:
                self._change_bill_vendor(
                    bill, self.new_partner_id, self.include_payments,
                )
                changed_bills += 1
                if self.include_payments and hasattr(bill, '_pt_find_bill_payments'):
                    touched_pay_move_ids.update(
                        bill._pt_find_bill_payments().mapped('move_id').ids
                    )
            except Exception as err:
                errors.append('%s: %s' % (bill.name or bill.id, err))

        for move in payment_moves:
            if move.id in touched_pay_move_ids:
                continue
            try:
                self._change_payment_move_vendor(move, self.new_partner_id)
            except Exception as err:
                errors.append('%s: %s' % (move.name or move.id, err))

        if self.report_id:
            self.report_id.with_context(cpabooks_skip_ledger_rebuild=True).write(
                self.report_id._html_write_vals()
            )
        if errors and not changed_bills:
            raise UserError(
                _('Could not change vendor:\n%s') % '\n'.join(errors)
            )
        if errors:
            raise UserError(
                _('Changed %s bill(s). Some failed:\n%s') % (
                    changed_bills, '\n'.join(errors),
                )
            )
        return {'type': 'ir.actions.act_window_close'}
