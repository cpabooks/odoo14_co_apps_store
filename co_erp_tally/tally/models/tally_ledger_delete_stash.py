# -*- coding: utf-8 -*-
import json
import logging
from datetime import date, datetime
from decimal import Decimal

from odoo import fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def _jsonify_sql_value(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(sep=' ')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, memoryview)):
        return None
    if isinstance(value, (int, float, bool, str)):
        return value
    return str(value)


class TallyLedgerDeleteStash(models.Model):
    _name = 'tally.ledger.delete.stash'
    _description = 'Tally ledger last delete (Undo)'

    user_id = fields.Many2one('res.users', index=True)
    account_id = fields.Many2one('account.account', index=True)
    company_id = fields.Many2one('res.company')
    payload = fields.Text()
    summary = fields.Char()


class TallyLedgerReportUndo(models.TransientModel):
    _inherit = 'tally.ledger.report'

    def action_delete_table_moves(self, move_ids):
        ids = []
        for raw in move_ids or []:
            try:
                val = int(raw)
                if val and val not in ids:
                    ids.append(val)
            except (TypeError, ValueError):
                continue
        moves = self.env['account.move'].browse(ids).exists()
        moves = self._tally_filter_table_delete_moves(moves)
        if moves:
            try:
                self._tally_save_delete_stash(moves)
            except Exception:
                _logger.exception('Tally delete stash failed')
        return super().action_delete_table_moves(moves.ids)

    def _tally_snapshot_moves(self, moves):
        cr = self.env.cr
        ids = tuple(moves.ids)
        if not ids:
            return {'moves': [], 'lines': []}
        cr.execute(
            'SELECT * FROM account_move WHERE id IN %s ORDER BY id',
            (ids,),
        )
        move_cols = [col[0] for col in cr.description]
        moves_data = [
            {col: _jsonify_sql_value(val) for col, val in zip(move_cols, row)}
            for row in cr.fetchall()
        ]
        cr.execute(
            'SELECT * FROM account_move_line WHERE move_id IN %s ORDER BY id',
            (ids,),
        )
        line_cols = [col[0] for col in cr.description]
        lines_data = [
            {col: _jsonify_sql_value(val) for col, val in zip(line_cols, row)}
            for row in cr.fetchall()
        ]
        return {'moves': moves_data, 'lines': lines_data}

    def _tally_save_delete_stash(self, moves):
        self.ensure_one()
        payload = self._tally_snapshot_moves(moves)
        summary = '%s voucher(s)' % len(payload['moves'])
        names = [
            (row.get('name') or row.get('ref') or str(row.get('id')))
            for row in payload['moves'][:8]
        ]
        if names:
            summary = '%s: %s' % (summary, ', '.join(names))
        Stash = self.env['tally.ledger.delete.stash'].sudo()
        domain = [
            ('user_id', '=', self.env.uid),
            ('account_id', '=', self.account_id.id or False),
            ('company_id', '=', self.company_id.id or False),
        ]
        existing = Stash.search(domain, limit=1)
        vals = {
            'user_id': self.env.uid,
            'account_id': self.account_id.id or False,
            'company_id': self.company_id.id or False,
            'payload': json.dumps(payload),
            'summary': summary[:500],
        }
        if existing:
            existing.write(vals)
        else:
            Stash.create(vals)

    def _tally_insert_sql_rows(self, table, rows):
        if not rows:
            return 0
        cr = self.env.cr
        cr.execute(
            """
            SELECT column_name FROM information_schema.columns
             WHERE table_name = %s
            """,
            (table,),
        )
        valid = {row[0] for row in cr.fetchall()}
        inserted = 0
        for row in rows:
            rec_id = row.get('id')
            if rec_id:
                cr.execute(
                    'SELECT 1 FROM %s WHERE id = %%s' % table,
                    (rec_id,),
                )
                if cr.fetchone():
                    continue
            cols = [c for c in row if c in valid]
            if not cols:
                continue
            placeholders = ', '.join(['%s'] * len(cols))
            col_sql = ', '.join('"%s"' % c for c in cols)
            cr.execute(
                'INSERT INTO %s (%s) VALUES (%s)' % (table, col_sql, placeholders),
                [row.get(c) for c in cols],
            )
            inserted += 1
        return inserted

    def _tally_bump_id_sequences(self):
        cr = self.env.cr
        for table, seq in (
            ('account_move', 'account_move_id_seq'),
            ('account_move_line', 'account_move_line_id_seq'),
        ):
            cr.execute('SELECT MAX(id) FROM %s' % table)
            max_id = cr.fetchone()[0] or 0
            if max_id:
                cr.execute("SELECT setval(%s, %s, true)", (seq, max_id))

    def action_undo_last_table_delete(self):
        self.ensure_one()
        Stash = self.env['tally.ledger.delete.stash'].sudo()
        stash = Stash.search([
            ('user_id', '=', self.env.uid),
            ('account_id', '=', self.account_id.id or False),
            ('company_id', '=', self.company_id.id or False),
        ], limit=1)
        if not stash or not stash.payload:
            raise UserError(_(
                'No Undo data for this ledger. Undo only works for deletes '
                'done after the Undo button was added (same ledger).'
            ))
        try:
            payload = json.loads(stash.payload)
        except (TypeError, ValueError):
            raise UserError(_('Undo data is not readable.'))
        moves = payload.get('moves') or []
        lines = payload.get('lines') or []
        restored_moves = self._tally_insert_sql_rows('account_move', moves)
        restored_lines = self._tally_insert_sql_rows('account_move_line', lines)
        self._tally_bump_id_sequences()
        stash.unlink()
        self.with_context(cpabooks_skip_ledger_rebuild=True).write(
            self._html_write_vals()
        )
        if not restored_moves and not restored_lines:
            raise UserError(_(
                'Nothing to restore (vouchers already exist). List refreshed.'
            ))
        return {
            'warning': _(
                'Undo restored %s voucher(s) and %s line(s).'
            ) % (restored_moves, restored_lines),
        }
