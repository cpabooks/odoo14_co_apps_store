# -*- coding: utf-8 -*-
import logging

import psycopg2

from odoo import SUPERUSER_ID, api
from odoo.tools.sql import column_exists, table_exists

_logger = logging.getLogger(__name__)

_POST_INIT_MIGRATION_KEY = 'co_erp_tally.post_init_heavy_v1'


def _ensure_columns(cr, table_name, columns):
    if not table_exists(cr, table_name):
        return False
    for column_name, column_type in columns:
        if not column_exists(cr, table_name, column_name):
            try:
                with cr.savepoint(flush=False):
                    cr.execute(
                        'ALTER TABLE "%s" ADD COLUMN "%s" %s'
                        % (table_name, column_name, column_type),
                        log_exceptions=False,
                    )
            except psycopg2.errors.LockNotAvailable:
                return False
    return True


def ensure_account_analytic_line_timesheet_columns(cr):
    """ORM fields from cpabooks_timesheet_dashboard must exist before ERP financial sync."""
    _ensure_columns(cr, 'account_analytic_line', (
        ('supplier_id', 'integer'),
        ('timesheet_customer_id', 'integer'),
        ('timesheet_day_code', 'varchar'),
    ))


def ensure_payment_plan_line_columns(cr):
    """Payment plan line columns referenced by CRM/project/CPT views before ORM init."""
    _ensure_columns(cr, 'erp_document_payment_plan_line', (
        ('esd_allocated_amount', 'double precision'),
        ('esd_paid_amount', 'double precision'),
        ('spt_line_id', 'integer'),
        ('mail_activity_id', 'integer'),
        ('account_payment_id', 'integer'),
        ('income_contract_line_id', 'integer'),
        ('expense_spt_line_id', 'integer'),
        ('receive_bucket', 'varchar'),
        ('plan_due_date', 'date'),
        ('forecast_slot_key', 'varchar'),
        ('forecast_id', 'integer'),
        ('forecast_board_settled', 'boolean DEFAULT false'),
    ))


def ensure_monthly_master_wizard_columns(cr):
    """Transient wizard fields that break form read if missing after partial deploy."""
    _ensure_columns(cr, 'erp_service_monthly_master_wizard', (
        ('lines_unfolded_full', 'boolean'),
        ('view_scope_wise', 'boolean'),
        ('view_customer_wise', 'boolean'),
        ('view_amc_task', 'boolean'),
        ('view_vat_staggers', 'boolean'),
        ('view_ct_filing', 'boolean'),
        ('period_end', 'date'),
        ('focus_scope_key', 'varchar'),
        ('focus_section_id', 'varchar'),
        ('search_text', 'varchar'),
    ))


def ensure_contract_scope_columns(cr):
    """Restored dumps often miss Scope Policy columns used in invoice list name_get."""
    _ensure_columns(cr, 'erp_service_contract_scope', (
        ('sequence', 'integer DEFAULT 10'),
        ('est_hours_freq', 'double precision'),
        ('default_task_period', 'varchar'),
        ('default_invoice_frequency', 'varchar'),
        ('contract_term_unit', 'varchar'),
        ('contract_term_value', 'integer'),
        ('active', 'boolean'),
        ('color', 'integer'),
        ('code', 'varchar'),
        ('name', 'varchar'),
    ))


def ensure_dashboard_print_date_nullable(cr):
    """Old dumps keep print_date NOT NULL while ORM create omits it → menu open crashes."""
    if not table_exists(cr, "erp_service_dashboard"):
        return
    if not column_exists(cr, "erp_service_dashboard", "print_date"):
        return
    try:
        with cr.savepoint(flush=False):
            cr.execute(
                """
                ALTER TABLE erp_service_dashboard
                    ALTER COLUMN print_date DROP NOT NULL
                """,
                log_exceptions=False,
            )
            cr.execute(
                """
                ALTER TABLE erp_service_dashboard
                    ALTER COLUMN print_date SET DEFAULT CURRENT_DATE
                """,
                log_exceptions=False,
            )
            cr.execute(
                """
                UPDATE erp_service_dashboard
                   SET print_date = CURRENT_DATE
                 WHERE print_date IS NULL
                """,
                log_exceptions=False,
            )
    except Exception:
        _logger.exception("erp_service_dashboard.print_date nullable repair skipped")


def pre_init_hook(cr):
    ensure_account_analytic_line_timesheet_columns(cr)
    ensure_payment_plan_line_columns(cr)
    ensure_monthly_master_wizard_columns(cr)
    ensure_contract_scope_columns(cr)
    ensure_dashboard_print_date_nullable(cr)
    _ensure_columns(cr, 'erp_service_spt', (
        ('expense_name', 'varchar'),
        ('expense_name_id', 'integer'),
    ))
    _ensure_columns(cr, 'erp_forecast', (
        ('income_table_mode', "varchar DEFAULT 'cpt'"),
    ))
    _ensure_columns(cr, 'project_task', (
        ('next_action', 'text'),
    ))


def post_init_hook(cr, registry):
    ensure_dashboard_print_date_nullable(cr)
    env = api.Environment(cr, SUPERUSER_ID, {})
    from odoo.addons.co_erp_tally.erp_services.models.mail_activity_shortcut_hides import (
        ensure_activity_shortcut_hide_views,
    )
    ensure_activity_shortcut_hide_views(env)
    helper = env['cpabooks.migration.helper']

    def _heavy_post_init():
        cr.execute("""
            SELECT 1 FROM information_schema.tables
            WHERE table_name = 'erp_service_task_linked_cpt_rel'
            LIMIT 1
        """)
        if cr.fetchone():
            cr.execute("""
                INSERT INTO erp_service_task_linked_cpt_rel (task_id, contract_id)
                SELECT pt.id, pt.service_contract_id
                  FROM project_task pt
                 WHERE pt.service_contract_id IS NOT NULL
                   AND NOT EXISTS (
                       SELECT 1 FROM erp_service_task_linked_cpt_rel r
                        WHERE r.task_id = pt.id AND r.contract_id = pt.service_contract_id
                   )
            """)
        env["project.project"].sudo().search([]).action_erp_service_cleanup_duplicate_task_cpts()
        env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
        env["erp.service.ui.configuration"].sudo().ensure_tool_columns()
        env["erp.service.ui.configuration"].sudo().get_default_config()
        env["erp.service.sidebar.menu"].sudo().ensure_default_sidebar_menus()
        cr.execute(
            """
            UPDATE erp_service_sidebar_menu
               SET main_menu_key = 'custom',
                   main_menu_label = COALESCE(NULLIF(TRIM(main_menu_label), ''), 'Custom')
             WHERE main_menu_key = 'cafm'
            """
        )
        env["erp.service.ui.table.setting"].sudo().ensure_default_table_settings()
        env["res.users"].sudo()._erp_services_grant_manager_to_internal_users()
        env["mail.message"].sudo()._erp_service_backfill_message_refs()
        env["erp.service.contract"].sudo().action_roll_forward_auto_renew_contract_dates_global()
        env["project.project"].sudo().erp_service_normalize_task_stages_global()

    try:
        cr.execute(
            "UPDATE erp_forecast_line SET line_visible = true WHERE COALESCE(line_visible, true) = false"
        )
        env['erp.service.expense.type'].sudo().ensure_default_expense_types()
        env['erp.service.spt'].sudo()._migrate_expense_name_dropdown()
        env['erp.service.spt'].sudo().search([])._spt_sync_cpt_period_amounts()
        env['erp.forecast'].sudo()._purge_per_task_forecast_plan_slots()
        env['erp.forecast'].sudo()._apply_current_month_esd_on_forecast_plan_lines()
    except Exception:
        _logger.exception('Forecast payment-plan current-month ESD update skipped')

    if helper._cpabooks_run_once(_POST_INIT_MIGRATION_KEY, _heavy_post_init):
        _logger.info('CPABooks ERP Services: one-time post_init migrations completed')
    else:
        _logger.debug('CPABooks ERP Services: post_init migrations already done, skipped')
