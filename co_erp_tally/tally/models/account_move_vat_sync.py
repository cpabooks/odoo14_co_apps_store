from odoo import api, fields, models
from odoo.tools.sql import column_exists, create_column


class AccountMove(models.Model):
    _inherit = 'account.move'

    skip_next_vat_report_sync = fields.Boolean(copy=False)

    def _auto_init(self):
        if not column_exists(self.env.cr, 'account_move', 'skip_next_vat_report_sync'):
            create_column(self.env.cr, 'account_move', 'skip_next_vat_report_sync', 'boolean')
        return super()._auto_init()

    def _is_vat_report_move(self):
        return self.move_type in (
            'out_invoice', 'out_refund', 'out_receipt',
            'in_invoice', 'in_refund', 'in_receipt',
        )

    def _rebuild_vat_reports(self):
        # Rebuilding Books/Review/FTA trees here used ~20k queries and 40s+ on Confirm.
        # Mark stale; trees refresh when a VAT report is opened.
        self.env['vat.report.books.node']._mark_vat_report_trees_dirty()

    def _sync_vat_reports(self):
        relevant_moves = self.filtered(lambda move: move._is_vat_report_move() and move.state == 'posted')
        if not relevant_moves:
            return
        self._rebuild_vat_reports()

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get('skip_vat_report_sync'):
            records._sync_vat_reports()
        return records

    def write(self, vals):
        posted_vat_moves_before = self.filtered(lambda move: move._is_vat_report_move() and move.state == 'posted')
        res = super().write(vals)
        if not self.env.context.get('skip_vat_report_sync'):
            watched_fields = {'state', 'move_type', 'amount_untaxed', 'amount_tax', 'company_id', 'date', 'invoice_line_ids', 'line_ids'}
            if watched_fields.intersection(vals):
                posted_vat_moves_after = self.filtered(lambda move: move._is_vat_report_move() and move.state == 'posted')
                vat_moves_to_sync = posted_vat_moves_before | posted_vat_moves_after
                skip_once_moves = vat_moves_to_sync.filtered('skip_next_vat_report_sync')
                if skip_once_moves:
                    skip_once_moves.with_context(skip_vat_report_sync=True).write({
                        'skip_next_vat_report_sync': False,
                    })
                if vat_moves_to_sync - skip_once_moves:
                    self._rebuild_vat_reports()
        return res

    def unlink(self):
        relevant_moves = self.filtered(lambda move: move._is_vat_report_move() and move.state == 'posted')
        res = super().unlink()
        if relevant_moves and not self.env.context.get('skip_vat_report_sync'):
            self._rebuild_vat_reports()
        return res

