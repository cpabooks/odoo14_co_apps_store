# -*- coding: utf-8 -*-

from odoo import SUPERUSER_ID, api


def _table_exists(cr, table_name):
    cr.execute("SELECT to_regclass(%s)", [table_name])
    result = cr.fetchone()
    return bool(result and result[0])


def _column_exists(cr, table_name, column_name):
    cr.execute(
        """
        SELECT 1 FROM information_schema.columns
         WHERE table_name = %s AND column_name = %s
        """,
        (table_name, column_name),
    )
    return bool(cr.fetchone())


def ensure_vat_detail_company_id(cr, detail_table, node_table, constraint_name, index_name):
    """Create stored company_id on VAT detail tables and backfill from the node."""
    if not _table_exists(cr, detail_table) or not _table_exists(cr, node_table):
        return
    if _column_exists(cr, detail_table, 'company_id'):
        cr.execute(
            """
            UPDATE %s d
               SET company_id = n.company_id
              FROM %s n
             WHERE d.node_id = n.id
               AND d.company_id IS DISTINCT FROM n.company_id
            """
            % (detail_table, node_table)
        )
        return
    cr.execute(
        "ALTER TABLE %s ADD COLUMN IF NOT EXISTS company_id INTEGER" % detail_table
    )
    cr.execute(
        """
        UPDATE %s d
           SET company_id = n.company_id
          FROM %s n
         WHERE d.node_id = n.id
        """
        % (detail_table, node_table)
    )
    cr.execute(
        """
        ALTER TABLE %s
          ADD CONSTRAINT %s
          FOREIGN KEY (company_id) REFERENCES res_company(id) ON DELETE SET NULL
        """
        % (detail_table, constraint_name)
    )
    cr.execute(
        "CREATE INDEX IF NOT EXISTS %s ON %s (company_id)" % (index_name, detail_table)
    )


def ensure_vat_report_detail_company_columns(cr):
    ensure_vat_detail_company_id(
        cr,
        "vat_report_review_detail",
        "vat_report_review_node",
        "vat_report_review_detail_company_id_fkey",
        "vat_report_review_detail_company_id_index",
    )
    ensure_vat_detail_company_id(
        cr,
        "vat_report_books_detail",
        "vat_report_books_node",
        "vat_report_books_detail_company_id_fkey",
        "vat_report_books_detail_company_id_index",
    )


def ensure_tally_ledger_report_columns(cr):
    if not _table_exists(cr, 'tally_ledger_report'):
        return
    for col in (
        'show_all_ledgers',
        'show_branch_wise',
        'ca_vs_exp_mode',
        'no_bill_jv_considered',
    ):
        if not _column_exists(cr, 'tally_ledger_report', col):
            cr.execute(
                'ALTER TABLE tally_ledger_report ADD COLUMN IF NOT EXISTS %s boolean'
                % col
            )


def pre_init_hook(cr):
    cr.execute("""
        ALTER TABLE account_move
        ADD COLUMN IF NOT EXISTS skip_next_vat_report_sync BOOLEAN
    """)
    ensure_vat_report_detail_company_columns(cr)
    ensure_tally_ledger_report_columns(cr)


def post_init_hook(cr, registry):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['res.users'].sudo().cpabooks_grant_vat_access()
    env['res.users'].sudo().cpabooks_restore_journal_company_rules()
    env['vat.report.setting'].sudo().ensure_default_settings()
    ctx = {
        'skip_vat_report_sync': True,
        'skip_fta_sync': True,
    }
    env['vat.report.books.node'].with_context(ctx).sudo()._rebuild_tree()
    env['vat.report.review.node'].with_context(ctx).sudo()._rebuild_tree()
    env['vat.report.fta.node'].with_context(ctx).sudo()._rebuild_tree()
