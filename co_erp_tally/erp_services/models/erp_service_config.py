# -*- coding: utf-8 -*-
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html_escape
from odoo.tools.sql import column_exists, create_column, table_exists

from .erp_service_unified_shell_common import _CPABOOKS_SHELL_INVOICE_FREQ

_logger = logging.getLogger(__name__)


def _erp_service_ui_configuration_ensure_tool_columns(cr):
    """Create optional tool columns without requiring a full module upgrade."""
    if not table_exists(cr, "erp_service_ui_configuration"):
        return
    if not column_exists(cr, "erp_service_ui_configuration", "use_project_name_as_customer"):
        create_column(cr, "erp_service_ui_configuration", "use_project_name_as_customer", "bool")
        cr.execute(
            "UPDATE erp_service_ui_configuration SET use_project_name_as_customer = FALSE "
            "WHERE use_project_name_as_customer IS NULL"
        )
    if not column_exists(cr, "erp_service_ui_configuration", "last_project_customer_convert_at"):
        create_column(cr, "erp_service_ui_configuration", "last_project_customer_convert_at", "timestamp")
    if not column_exists(cr, "erp_service_ui_configuration", "last_project_customer_convert_count"):
        create_column(cr, "erp_service_ui_configuration", "last_project_customer_convert_count", "int4")
    if not column_exists(cr, "erp_service_ui_configuration", "checked_by_user_id"):
        create_column(cr, "erp_service_ui_configuration", "checked_by_user_id", "int4")
    if not column_exists(cr, "erp_service_ui_configuration", "approved_by_user_id"):
        create_column(cr, "erp_service_ui_configuration", "approved_by_user_id", "int4")
    if not column_exists(cr, "erp_service_ui_configuration", "process_by_user_id"):
        create_column(cr, "erp_service_ui_configuration", "process_by_user_id", "int4")
    if not column_exists(cr, "erp_service_ui_configuration", "last_approval_reset_at"):
        create_column(cr, "erp_service_ui_configuration", "last_approval_reset_at", "timestamp")
    if not column_exists(cr, "erp_service_ui_configuration", "last_approval_reset_count"):
        create_column(cr, "erp_service_ui_configuration", "last_approval_reset_count", "int4")
    if table_exists(cr, "project_task"):
        if not column_exists(cr, "project_task", "erp_process_by_id"):
            create_column(cr, "project_task", "erp_process_by_id", "int4")
        if not column_exists(cr, "project_task", "erp_checked_by_id"):
            create_column(cr, "project_task", "erp_checked_by_id", "int4")
        if not column_exists(cr, "project_task", "erp_approved_by_id"):
            create_column(cr, "project_task", "erp_approved_by_id", "int4")
        if not column_exists(cr, "project_task", "erp_approval_step"):
            create_column(cr, "project_task", "erp_approval_step", "varchar")


SIDEBAR_DEFAULTS = [
    ("create", "Create", "L1 Create CRM", "co_erp_tally.erp_service_top_create_crm_menu", "L1 Create CRM", 1),
    ("create", "Create", "L2 Create Project", "co_erp_tally.erp_service_top_create_project_menu", "L2 Create Project", 2),
    ("create", "Create", "L3 Create Task", "co_erp_tally.erp_service_top_create_task_menu", "L3 Create Task", 3),
    ("create", "Create", "Task Wizard", "co_erp_tally.erp_service_top_task_wizard_menu", "Task Wizard", 4),
    ("create", "Create", "L4 Create Cont. Regi (AMC)", "co_erp_tally.erp_service_top_create_cpt_register_menu", "L4 Create Cont. Regi (AMC)", 5),
    ("create", "Create", "L5 Create Cont. Order", "co_erp_tally.erp_service_top_create_cont_order_menu", "L5 Create Cont. Order", 6),
    ("create", "Create", "L6 Create Activity", "co_erp_tally.erp_service_top_create_activity_menu", "L6 Create Activity", 7),
    ("create", "Create", "Create Invoice", "co_erp_tally.erp_service_top_create_invoice_menu", "Create Invoice", 8),
    ("dashboard", "Dashboard", "My Dashboard", "co_erp_tally.erp_service_dashboard_menu", "My Dashboard", 5),
    ("dashboard", "Dashboard", "All Activity Dashboard", "co_erp_tally.erp_service_all_activity_dashboard_menu", "All Activity Dashboard", 6),
    ("dashboard", "Dashboard", "Receivable Follow up", "co_erp_tally.erp_service_payment_followup_menu", "Receivable Follow up", 7),
    ("dashboard", "Dashboard", "Payable Follow up", "co_erp_tally.erp_service_expense_payment_schedule_menu", "Payable Follow up", 8),
    ("dashboard", "Dashboard", "Documents Expiry", "co_erp_tally.erp_service_doc_expiry_menu", "Documents Expiry", 10),
    ("dashboard", "Dashboard", "Documents VAT Returns", "co_erp_tally.erp_service_doc_vat_return_menu", "Documents VAT Returns", 11),
    ("activity", "Activity", "My Activity", "co_erp_tally.erp_service_workspace_activity_my_menu", "My Activity", 10),
    ("activity", "Activity", "All Activity", "co_erp_tally.erp_service_workspace_activity_all_menu", "All Activity", 20),
    ("activity", "Activity", "Task Activities", "co_erp_tally.erp_service_activity_menu", "Task Activities", 30),
    ("activity", "Activity", "Done Activity", "co_erp_tally.erp_service_workspace_activity_done_menu", "Done Activity", 40),
    ("activity", "Activity", "Activity Logs", "co_erp_tally.erp_service_activity_log_menu", "Activity Logs", 45),
    ("activity", "Activity", "Generate Bulk Activities", "co_erp_tally.erp_service_bulk_activity_menu", "Generate Bulk Activities", 46),
    ("task", "Task", "Task List", "co_erp_tally.erp_service_tasks_menu", "Task List", 50),
    ("task", "Task", "Task in Progress", "co_erp_tally.erp_service_task_in_progress_menu", "Task in Progress", 51),
    ("task", "Task", "Backlog - Correct Scope", "co_erp_tally.erp_service_backlog_correct_scope_menu", "Backlog - Correct Scope", 52),
    ("project", "Project", "Projects", "co_erp_tally.erp_service_workspace_projects_all_menu", "Projects", 60),
    ("project", "Project", "Project Overview", "co_erp_tally.erp_service_projects_menu", "Project Overview", 70),
    ("project", "Project", "Project Register", "co_erp_tally.erp_service_contracts_menu", "Project Register", 80),
    ("project", "Project", "Active Projects", "co_erp_tally.erp_service_all_contracts_menu", "Active Projects", 90),
    ("project", "Project", "Closed Projects", "co_erp_tally.erp_service_active_contracts_menu", "Closed Projects", 100),
    ("project", "Project", "Inactive Projects", "co_erp_tally.erp_service_inactive_contracts_menu", "Inactive Projects", 110),
    ("crm", "CRM", "Pipeline", "co_erp_tally.erp_service_crm_pipeline_menu", "Pipeline", 112),
    ("crm", "CRM", "Leads", "co_erp_tally.erp_service_crm_leads_menu", "Leads", 113),
    ("crm", "CRM", "All Opportunities", "co_erp_tally.erp_service_crm_opportunities_menu", "All Opportunities", 114),
    ("crm", "CRM", "Sales Teams", "co_erp_tally.erp_service_crm_teams_menu", "Sales Teams", 116),
    ("crm", "CRM", "Activity Types", "co_erp_tally.erp_service_crm_activity_types_menu", "Activity Types", 117),
    ("sales_quotation", "Sales Quotation", "Quotations", "co_erp_tally.erp_service_crm_quotations_menu", "Quotations", 118),
    ("sales_quotation", "Sales Quotation", "Sales Orders", "co_erp_tally.erp_service_quotation_sales_orders_menu", "Sales Orders", 119),
    ("budget", "Budget", "Forecast", "co_erp_tally.erp_service_forecast_menu", "Forecast", 0),
    ("contract", "CPT INCOME", "L1 CPT Cont. Regi (AMC)", "co_erp_tally.erp_service_cpt_register_menu", "L1 CPT Cont. Regi (AMC)", 141),
    ("contract", "CPT INCOME", "L2 CPT Cont. Order", "co_erp_tally.erp_service_cpt_cont_order_menu", "L2 CPT Cont. Order", 142),
    ("contract", "CPT INCOME", "L3 CPT Invoice", "co_erp_tally.erp_service_cpt_invoices_menu", "L3 CPT Invoice", 143),
    ("contract", "CPT INCOME", "L4 CPT Receipt", "co_erp_tally.erp_service_cpt_receipts_menu", "L4 CPT Receipt", 144),
    ("contract", "CPT INCOME", "Generate CPT from Tasks", "co_erp_tally.erp_service_generate_cpt_menu", "Generate CPT from Tasks", 151),
    ("contract", "CPT INCOME", "CPT - Global Billing", "co_erp_tally.erp_service_cpt_global_billing_menu", "CPT - Global Billing", 165),
    ("contract", "CPT INCOME", "CPT - Unpaid", "co_erp_tally.erp_service_contract_register_open_menu", "CPT - Unpaid", 185),
    ("monthly_tables", "Reports - Monthly Tables", "L1 Monthly Master Table", "co_erp_tally.erp_invoicing_monthly_master_menu", "L1 Monthly Master Table", 191),
    ("monthly_tables", "Reports - Monthly Tables", "L2 Monthly Expenses Table", "co_erp_tally.erp_invoicing_monthly_expenses_menu", "L2 Monthly Expenses Table", 192),
    ("monthly_tables", "Reports - Monthly Tables", "L3 Monthly Allocations", "co_erp_tally.erp_invoicing_monthly_allocations_menu", "L3 Monthly Allocations", 193),
    ("monthly_tables", "Reports - Monthly Tables", "L4 Manual Budgeting", "co_erp_tally.erp_invoicing_manual_budget_menu", "L4 Manual Budgeting", 194),
    ("service", "SPT EXPENSES", "L1 SPT Register (Fixed Exp)", "co_erp_tally.erp_service_spt_register_menu", "L1 SPT Register (Fixed Exp)", 191),
    ("service", "SPT EXPENSES", "L2 SPT Cont. Order (SPO)", "co_erp_tally.erp_service_spt_cont_order_menu", "L2 SPT Cont. Order (SPO)", 192),
    ("service", "SPT EXPENSES", "L3 SPT Bills", "co_erp_tally.erp_service_spt_bills_menu", "L3 SPT Bills", 193),
    ("service", "SPT EXPENSES", "L4 SPT Payments", "co_erp_tally.erp_service_spt_payments_menu", "L4 SPT Payments", 194),
    ("service", "SPT EXPENSES", "Generate SPT from Register", "co_erp_tally.erp_service_spt_generate_menu", "Generate SPT from Register", 210),
    ("service", "SPT EXPENSES", "SPT - Global Billing", "co_erp_tally.erp_service_spt_global_billing_menu", "SPT - Global Billing", 220),
    ("service", "SPT EXPENSES", "SPT - Unpaid", "co_erp_tally.erp_service_spt_forecast_menu", "SPT - Unpaid", 230),
    ("customer", "Customer", "Customers", "co_erp_tally.erp_service_customers_menu", "Customers", 111),
    ("reports", "Reports", "Create Schedule Activity", "co_erp_tally.erp_service_create_vat_activity_menu", "Create Schedule Activity", 195),
    ("reports", "Reports", "VAT Returns", "co_erp_tally.erp_service_vat_returns_menu", "VAT Returns", 200),
    ("reports", "Reports", "CT Filing", "co_erp_tally.erp_service_ct_filing_menu", "CT Filing", 205),
    ("reports", "Reports", "Schedule for AMC Billing", "co_erp_tally.erp_service_amc_schedule_menu", "Schedule for AMC Billing", 206),
    ("reports", "Reports", "Activities - Other Scopes", "co_erp_tally.erp_service_other_scopes_activities_menu", "Activities - Other Scopes", 207),
    ("reports", "Reports", "CPT Summary", "co_erp_tally.erp_service_report_summary_menu", "CPT Summary", 210),
    ("reports", "Reports", "Billing Schedule", "co_erp_tally.erp_service_report_billing_menu", "Billing Schedule", 220),
    ("reports", "Reports", "Renewal / Expiry Report", "co_erp_tally.erp_service_report_renewal_menu", "Renewal / Expiry Report", 240),
    ("reports", "Reports", "Activity Summary", "co_erp_tally.erp_service_report_activity_menu", "Activity Summary", 250),
    ("configuration", "Settings", "Scope Policy", "co_erp_tally.erp_service_configuration_scope_menu", "Scope Policy", 885),
    ("configuration", "Settings", "UI Configuration", "co_erp_tally.erp_service_ui_configuration_menu", "UI Configuration", 900),
    ("configuration", "Settings", "Re-arrange Sidebar Menus", "co_erp_tally.erp_service_sidebar_menu_config_menu", "Re-arrange Sidebar Menus", 910),
    ("configuration", "Settings", "SPT Expense Types", "co_erp_tally.erp_service_expense_type_menu", "SPT Expense Types", 920),
    ("configuration", "Settings", "Approval Matrix", "co_erp_tally.erp_service_approval_matrix_menu", "Approval Matrix", 930),
]


class ErpServiceSidebarMenu(models.Model):
    _name = "erp.service.sidebar.menu"
    _description = "ERP Services Sidebar Menu Configuration"
    _order = "sequence, id"

    config_id = fields.Many2one("erp.service.ui.configuration", ondelete="cascade")
    main_menu_key = fields.Selection(
        [
            ("activity", "Activity"),
            ("dashboard", "Dashboard"),
            ("task", "Task"),
            ("project", "Project"),
            ("contract", "CPT INCOME"),
            ("crm", "CRM"),
            ("sales_quotation", "Sales Quotation"),
            ("budget", "Budget"),
            ("monthly_tables", "Reports - Monthly Tables"),
            ("service", "SPT EXPENSES"),
            ("customer", "Customer"),
            ("reports", "Reports"),
            ("configuration", "Configuration"),
            ("create", "Create"),
            ("custom", "Custom"),
        ],
        required=True,
        default="custom",
    )
    main_menu_label = fields.Char()
    submenu_id = fields.Many2one("ir.ui.menu", string="Sub Menu", required=True, ondelete="cascade")
    submenu_label = fields.Char()
    sequence = fields.Integer(default=10)
    is_visible = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    original_submenu_name = fields.Char(related="submenu_id.name", readonly=True)

    @api.constrains("submenu_id", "is_visible", "company_id")
    def _check_visible_submenu_once(self):
        for record in self:
            if not record.is_visible or not record.submenu_id:
                continue
            domain = [
                ("id", "!=", record.id),
                ("is_visible", "=", True),
                ("submenu_id", "=", record.submenu_id.id),
                "|",
                ("company_id", "=", False),
                ("company_id", "=", record.company_id.id if record.company_id else False),
            ]
            if self.search_count(domain):
                raise ValidationError("The same visible sidebar submenu cannot be configured twice.")

    @api.model
    def _get_default_config_id_safe(self):
        cr = self.env.cr
        cr.execute("SELECT id FROM erp_service_ui_configuration ORDER BY id LIMIT 1")
        row = cr.fetchone()
        if row:
            return row[0]
        return self.env["erp.service.ui.configuration"].sudo().create({"name": "ERP Services Settings"}).id

    @api.model
    def _sidebar_default_values(self):
        values = []
        config_id = self._get_default_config_id_safe()
        for key, group_label, _default_submenu, xmlid, submenu_label, sequence in SIDEBAR_DEFAULTS:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if not menu:
                continue
            values.append({
                "config_id": config_id,
                "main_menu_key": key,
                "main_menu_label": group_label,
                "submenu_id": menu.id,
                "submenu_label": submenu_label,
                "sequence": sequence,
                "is_visible": True,
                "company_id": False,
            })
        return values

    @api.model
    def ensure_default_sidebar_menus(self):
        _erp_service_ui_configuration_ensure_tool_columns(self.env.cr)
        existing_menu_ids = set(self.search([]).mapped("submenu_id").ids)
        defaults_by_menu = {}
        for vals in self._sidebar_default_values():
            defaults_by_menu[vals["submenu_id"]] = vals
            if vals["submenu_id"] not in existing_menu_ids:
                self.create(vals)
                existing_menu_ids.add(vals["submenu_id"])
        for record in self.search([("submenu_id", "in", list(defaults_by_menu.keys()))]):
            vals = defaults_by_menu[record.submenu_id.id]
            record.write({
                "main_menu_key": vals["main_menu_key"],
                "main_menu_label": vals["main_menu_label"],
                "submenu_label": vals["submenu_label"],
                "sequence": vals["sequence"],
            })
        forecast_menu = self.env.ref(
            "co_erp_tally.erp_service_forecast_menu",
            raise_if_not_found=False,
        )
        if forecast_menu:
            self.search([("submenu_id", "=", forecast_menu.id)]).write({
                "is_visible": True,
                "submenu_label": "Forecast",
                "main_menu_key": "budget",
                "main_menu_label": "Budget",
            })
            forecast_menu.write({"active": True})
        payment_menu = self.env.ref(
            "co_erp_tally.erp_service_payment_plan_menu",
            raise_if_not_found=False,
        )
        if payment_menu:
            self.search([("submenu_id", "=", payment_menu.id)]).write({
                "is_visible": False,
                "submenu_label": "Payment",
                "main_menu_key": "budget",
                "main_menu_label": "Budget",
                "sequence": 1,
            })
            payment_menu.write({"active": False})
        self.search([
            ("submenu_label", "=", "Budgets"),
            ("main_menu_key", "=", "budget"),
        ]).write({"is_visible": False})
        monthly_xmlids = (
            "co_erp_tally.erp_invoicing_monthly_master_menu",
            "co_erp_tally.erp_invoicing_monthly_expenses_menu",
            "co_erp_tally.erp_invoicing_monthly_allocations_menu",
            "co_erp_tally.erp_invoicing_manual_budget_menu",
        )
        for xmlid in monthly_xmlids:
            monthly_menu = self.env.ref(xmlid, raise_if_not_found=False)
            if not monthly_menu:
                continue
            monthly_menu.write({"active": True})
            self.search([("submenu_id", "=", monthly_menu.id)]).write({
                "is_visible": True,
                "main_menu_key": "monthly_tables",
                "main_menu_label": "Reports - Monthly Tables",
                "company_id": False,
            })
        config_id = self._get_default_config_id_safe()
        self.search([("config_id", "=", False)]).write({"config_id": config_id})
        unify_xmlids = (
            "co_erp_tally.erp_service_spt_generate_menu",
            "co_erp_tally.erp_service_spt_global_billing_menu",
            "co_erp_tally.erp_service_spt_forecast_menu",
            "co_erp_tally.erp_service_contract_register_open_menu",
        )
        for xmlid in unify_xmlids:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if not menu:
                continue
            menu.write({"active": True})
            self.search([("submenu_id", "=", menu.id)]).write({"is_visible": True})
        hide_xmlids = (
            "co_erp_tally.erp_service_cpt_billing_review_menu",
            "co_erp_tally.erp_service_spt_review_menu",
        )
        for xmlid in hide_xmlids:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if not menu:
                continue
            menu.write({"active": False})
            self.search([("submenu_id", "=", menu.id)]).write({"is_visible": False})
        default_menu_ids = [vals["submenu_id"] for vals in self._sidebar_default_values()]
        self.search([("submenu_id", "in", default_menu_ids)]).write({"company_id": False})
        return True

    @api.model
    def action_sync_monthly_table_menus(self):
        """Move monthly table sidebar entries into one group and hide old duplicates."""
        self.ensure_default_sidebar_menus()
        monthly_parent = self.env.ref("co_erp_tally.erp_invoicing_monthly_tables_menu", raise_if_not_found=False)
        allowed_xmlids = [
            "co_erp_tally.erp_invoicing_monthly_expenses_menu",
            "co_erp_tally.erp_invoicing_monthly_allocations_menu",
            "co_erp_tally.erp_invoicing_monthly_master_menu",
            "co_erp_tally.erp_invoicing_manual_budget_menu",
        ]
        retired_monthly_xmlids = [
            "co_erp_tally.erp_invoicing_monthly_crm_menu",
            "co_erp_tally.erp_invoicing_monthly_task_menu",
            "co_erp_tally.erp_invoicing_monthly_cpt_register_menu",
            "co_erp_tally.erp_invoicing_monthly_cont_order_menu",
            "co_erp_tally.erp_invoicing_monthly_sales_quotation_menu",
            "co_erp_tally.erp_invoicing_monthly_payment_pending_menu",
            "co_erp_tally.erp_invoicing_monthly_unpaid_vendor_menu",
        ]
        old_xmlids = [
            "co_erp_tally.erp_invoicing_monthly_quotation_menu",
            "co_erp_tally.erp_service_crm_monthly_target_menu",
            "co_erp_tally.erp_service_quotation_monthly_sheet_menu",
            "co_erp_tally.erp_invoicing_monthly_invoice_menu",
            "co_erp_tally.erp_service_monthly_invoice_table_menu",
            "co_erp_tally.erp_service_monthly_contract_table_menu",
            "co_erp_tally.erp_service_monthly_payment_pending_menu",
            "co_erp_tally.erp_service_monthly_expenses_table_menu",
            "co_erp_tally.erp_service_monthly_allocations_table_menu",
            "co_erp_tally.erp_service_monthly_billing_table_menu",
            "co_erp_tally.erp_service_monthly_unpaid_table_menu",
            "co_erp_tally.erp_service_report_monthly_contract_table_menu",
            "co_erp_tally.erp_service_report_monthly_invoice_full_menu",
            "co_erp_tally.erp_service_report_monthly_invoice_table_menu",
            "co_erp_tally.erp_service_report_monthly_payment_pending_menu",
            "co_erp_tally.erp_service_report_monthly_billing_table_menu",
            "co_erp_tally.erp_service_report_monthly_unpaid_table_menu",
            "co_erp_tally.erp_service_reports_monthly_tables_menu",
            "co_erp_tally.erp_service_report_monthly_crm_menu",
            "co_erp_tally.erp_service_report_monthly_task_menu",
            "co_erp_tally.erp_service_report_monthly_cpt_register_menu",
            "co_erp_tally.erp_service_report_monthly_quotation_menu",
            "co_erp_tally.erp_service_report_monthly_unpaid_vendor_menu",
            "co_erp_tally.erp_service_report_monthly_pending_full_menu",
        ]
        allowed_menus = self.env["ir.ui.menu"]
        for xmlid in allowed_xmlids:
            allowed_menus |= self.env.ref(xmlid, raise_if_not_found=False) or self.env["ir.ui.menu"]
        old_menus = self.env["ir.ui.menu"]
        for xmlid in old_xmlids + retired_monthly_xmlids:
            old_menus |= self.env.ref(xmlid, raise_if_not_found=False) or self.env["ir.ui.menu"]
        if monthly_parent:
            monthly_parent.write({"name": "Reports - Monthly Tables", "active": True, "sequence": 55})
        allowed_menus.write({"active": True})
        old_menus.write({"active": False})
        self.search([("submenu_id", "in", old_menus.ids)]).write({"is_visible": False})
        self.search([("submenu_label", "ilike", "Monthly"), ("submenu_id", "not in", allowed_menus.ids)]).write({"is_visible": False})
        by_menu = {vals["submenu_id"]: vals for vals in self._sidebar_default_values()}
        for menu in allowed_menus:
            vals = by_menu.get(menu.id)
            if not vals:
                continue
            self.search([("submenu_id", "=", menu.id)]).write({
                "main_menu_key": "monthly_tables",
                "main_menu_label": "Reports - Monthly Tables",
                "submenu_label": vals["submenu_label"],
                "sequence": vals["sequence"],
                "is_visible": True,
                "company_id": False,
            })
        return True

    @api.model
    def action_hide_retired_cpt_income_sidebar_menus(self):
        """Hide retired CPT INCOME sidebar entries (Create CPT, CPT Register - Group)."""
        retired_xmlids = [
            "co_erp_tally.erp_service_create_cpt_menu",
            "co_erp_tally.erp_service_cpt_group_register_menu",
        ]
        menus = self.env["ir.ui.menu"]
        for xmlid in retired_xmlids:
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if menu:
                menus |= menu
                menu.write({"active": False})
        if menus:
            self.search([("submenu_id", "in", menus.ids)]).write({"is_visible": False})
        return True

    def action_reset_default_menus(self):
        self.check_access_rights("unlink")
        self.search([]).unlink()
        for vals in self._sidebar_default_values():
            self.create(vals)
        return {
            "type": "ir.actions.client",
            "tag": "reload",
        }

    @api.model
    def get_sidebar_menu_config(self):
        try:
            return self._get_sidebar_menu_config()
        except Exception:
            _logger.exception("ERP Services sidebar config failed")
            return self._get_sidebar_menu_config_fallback()

    @api.model
    def _get_sidebar_menu_config_fallback(self):
        return {
            "groups": [],
            "can_configure": self.env.user.has_group("base.group_system"),
            "configure_xmlid": "",
            "configure_label": "UI Configuration",
            "theme": {
                "dark_mode": True,
                "header_theme": "purple",
                "accent_theme": "purple",
                "table_settings": [],
                "dashboard_type": "mixed",
                "dashboard_header_text": "",
                "show_dashboard_kpis": True,
                "show_dashboard_tables": True,
            },
        }

    @api.model
    def _get_sidebar_menu_config(self):
        self.ensure_default_sidebar_menus()
        records = self.search([("is_visible", "=", True)])
        groups = []
        group_map = {}
        for record in records:
            key = record.main_menu_key or "custom"
            group = group_map.get(key)
            if not group:
                group = {
                    "key": key,
                    "label": record.main_menu_label or dict(record._fields["main_menu_key"].selection).get(key, key.title()),
                    "items": [],
                }
                group_map[key] = group
                groups.append(group)
            group["items"].append({
                "label": record.submenu_label or record.submenu_id.name,
                "xmlid": record.submenu_id.get_external_id().get(record.submenu_id.id, ""),
            })
        configure_menu = self.env.ref("co_erp_tally.erp_service_sidebar_menu_config_menu", raise_if_not_found=False)
        ui_config_menu = self.env.ref("co_erp_tally.erp_service_ui_configuration_menu", raise_if_not_found=False)
        ui_config_external_id = ui_config_menu and ui_config_menu.get_external_id().get(ui_config_menu.id, "") or ""
        theme = self.env["erp.service.ui.configuration"].sudo()._get_ui_theme_dict_safe()
        return {
            "groups": groups,
            "can_configure": self.env.user.has_group("base.group_system"),
            "configure_xmlid": ui_config_external_id or (configure_menu and configure_menu.get_external_id().get(configure_menu.id, "") or ""),
            "configure_label": "UI Configuration",
            "theme": theme,
        }


class ErpServiceUiConfiguration(models.Model):
    _name = "erp.service.ui.configuration"
    _description = "ERP Services UI Configuration"

    name = fields.Char(default="ERP Services Settings", required=True)
    sidebar_menu_ids = fields.One2many("erp.service.sidebar.menu", "config_id", string="Sidebar Menus")
    table_setting_ids = fields.One2many("erp.service.ui.table.setting", "config_id", string="Table Settings")
    dark_mode = fields.Boolean(default=True)
    header_theme = fields.Selection(
        [
            ("default", "Default"),
            ("purple", "Purple"),
            ("blue", "Blue"),
            ("green", "Green"),
            ("orange", "Orange"),
            ("red", "Red"),
            ("dark", "Dark"),
        ],
        default="purple",
        required=True,
    )
    accent_theme = fields.Selection(
        [
            ("default", "Default"),
            ("purple", "Purple"),
            ("blue", "Blue"),
            ("green", "Green"),
            ("orange", "Orange"),
            ("red", "Red"),
            ("dark", "Dark"),
        ],
        default="purple",
        required=True,
    )
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)
    dashboard_type = fields.Selection(
        [
            ("normal", "Normal Dashboard"),
            ("kpi", "KPI Cards"),
            ("chart", "Chart"),
            ("mixed", "Mixed"),
        ],
        default="mixed",
        required=True,
    )
    dashboard_header_text = fields.Char(default="ERP Services Dashboard")
    show_dashboard_kpis = fields.Boolean(default=True)
    show_dashboard_tables = fields.Boolean(default=True)
    use_project_name_as_customer = fields.Boolean(
        string="Use Project Name as Customer",
        default=False,
        help="When enabled, projects without a customer get a customer contact created from the project name. "
        "Run Convert below once to update existing projects, then new saves apply automatically.",
    )
    last_project_customer_convert_at = fields.Datetime(string="Last Convert Run", readonly=True)
    last_project_customer_convert_count = fields.Integer(string="Last Convert Count", readonly=True)
    process_by_user_id = fields.Many2one("res.users", string="Process by")
    checked_by_user_id = fields.Many2one("res.users", string="Checked by")
    approved_by_user_id = fields.Many2one("res.users", string="Approved by")
    approval_matrix_chart_html = fields.Html(compute="_compute_approval_matrix_chart", sanitize=False)
    last_approval_reset_at = fields.Datetime(string="Last reset", readonly=True)
    last_approval_reset_count = fields.Integer(string="Tasks reset", readonly=True)

    @api.model
    def project_name_as_customer_enabled(self):
        self.ensure_tool_columns()
        return bool(self.sudo().get_default_config().use_project_name_as_customer)

    def action_convert_project_as_customer_name(self):
        """One-shot: fill blank project customers from project names; enable ongoing auto-fill."""
        self.ensure_one()
        Project = self.env["project.project"].sudo()
        stats = Project.with_context(active_test=False).action_convert_blank_customers_from_project_names()
        self.write({
            "use_project_name_as_customer": True,
            "last_project_customer_convert_at": fields.Datetime.now(),
            "last_project_customer_convert_count": stats.get("updated", 0),
        })
        created = stats.get("partners_created", 0)
        updated = stats.get("updated", 0)
        tasks = stats.get("tasks_updated", 0)
        message = _(
            "Updated %(projects)s project(s), %(tasks)s task(s). Created %(partners)s new customer(s). "
            "Auto-fill is now enabled for future projects."
        ) % {"projects": updated, "tasks": tasks, "partners": created}
        return {
            "type": "ir.actions.act_window",
            "name": _("Convert Project as Customer Name"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "view_id": self.env.ref("co_erp_tally.erp_service_ui_configuration_view_form").id,
            "target": "current",
            "context": {
                "erp_service_convert_done_message": message,
            },
        }

    @api.model
    def ensure_tool_columns(self):
        _erp_service_ui_configuration_ensure_tool_columns(self.env.cr)
        try:
            self.env["erp.service.contract.scope"].search([("name", "ilike", "CT Filing")]).write({
                "default_invoice_frequency": "yearly",
                "default_task_period": "year",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            })
        except Exception:
            pass
        return True

    def _auto_init(self):
        result = super()._auto_init()
        _erp_service_ui_configuration_ensure_tool_columns(self._cr)
        return result

    @api.model
    def _get_ui_theme_dict_safe(self):
        """Read theme fields without requiring optional columns added in later upgrades."""
        _erp_service_ui_configuration_ensure_tool_columns(self.env.cr)
        fallback = {
            "dark_mode": True,
            "header_theme": "purple",
            "accent_theme": "purple",
            "table_settings": [],
            "dashboard_type": "mixed",
            "dashboard_header_text": "",
            "show_dashboard_kpis": True,
            "show_dashboard_tables": True,
        }
        cr = self.env.cr
        cr.execute(
            """
            SELECT id, dark_mode, header_theme, accent_theme, dashboard_type,
                   dashboard_header_text, show_dashboard_kpis, show_dashboard_tables
              FROM erp_service_ui_configuration
             ORDER BY id
             LIMIT 1
            """
        )
        row = cr.dictfetchone()
        if not row:
            return fallback
        config = self.browse(row["id"])
        table_settings = []
        TableSetting = self.env["erp.service.ui.table.setting"].sudo()
        for setting in TableSetting.search([("config_id", "=", config.id), ("is_visible", "=", True)]):
            table_settings.append({
                "table_name": setting.table_name,
                "model_name": setting.model_name.model if setting.model_name else "",
                "view_type": setting.view_type,
                "header_text": setting.header_text or "",
                "header_theme": setting.header_theme,
                "text_wrap": setting.text_wrap,
                "show_action_column": setting.show_action_column,
                "default_limit": setting.default_limit,
                "default_sort": setting.default_sort,
            })
        return {
            "dark_mode": bool(row.get("dark_mode")),
            "header_theme": row.get("header_theme") or "purple",
            "accent_theme": row.get("accent_theme") or "purple",
            "table_settings": table_settings,
            "dashboard_type": row.get("dashboard_type") or "mixed",
            "dashboard_header_text": row.get("dashboard_header_text") or "",
            "show_dashboard_kpis": bool(row.get("show_dashboard_kpis")),
            "show_dashboard_tables": bool(row.get("show_dashboard_tables")),
        }

    def _compute_approval_matrix_chart(self):
        for config in self:
            steps = (
                ("1", "Process by", "First worker", config.process_by_user_id),
                ("2", "Checked by", "After processing", config.checked_by_user_id),
                ("3", "Approved by", "After checking", config.approved_by_user_id),
            )
            cells = []
            for index, (number, label, hint, user) in enumerate(steps):
                name = html_escape(user.name) if user else "Not set"
                cells.append(
                    """
                    <div style="flex:1;min-width:140px;border:1px solid #20485b;border-radius:8px;overflow:hidden;background:#fff;">
                        <div style="background:#20485b;color:#ffffff;padding:8px 10px;font-weight:700;">%s. %s</div>
                        <div style="padding:12px 10px 4px;font-size:16px;font-weight:700;color:#0f172a;">%s</div>
                        <div style="padding:0 10px 12px;color:#64748b;font-size:12px;">%s</div>
                    </div>
                    """ % (number, html_escape(label), name, html_escape(hint))
                )
                if index < len(steps) - 1:
                    cells.append(
                        '<div style="align-self:center;font-size:22px;font-weight:700;color:#20485b;">→</div>'
                    )
            config.approval_matrix_chart_html = (
                '<div style="display:flex;align-items:stretch;gap:8px;flex-wrap:wrap;margin:8px 0 4px;">%s</div>'
                % "".join(cells)
            )

    def open_approval_matrix(self):
        config = self.sudo().get_default_config()
        view = self.env.ref(
            "co_erp_tally.erp_service_approval_matrix_view_form",
            raise_if_not_found=False,
        )
        action = {
            "type": "ir.actions.act_window",
            "name": _("Approval Matrix"),
            "res_model": self._name,
            "view_mode": "form",
            "res_id": config.id,
            "target": "current",
        }
        if view:
            action["view_id"] = view.id
            action["views"] = [(view.id, "form")]
        return action

    def action_reset_all_tasks_process_by(self):
        """Put Process by on every task and start each task with that worker."""
        self.ensure_one()
        self.ensure_tool_columns()
        process = self.process_by_user_id
        if not process:
            raise UserError(_("Set Process by, then click Reset all tasks."))
        checked_id = self.checked_by_user_id.id or None
        approved_id = self.approved_by_user_id.id or None
        self.env.cr.execute(
            """
            UPDATE project_task
               SET erp_process_by_id = %s,
                   erp_checked_by_id = COALESCE(%s, erp_checked_by_id),
                   erp_approved_by_id = COALESCE(%s, erp_approved_by_id),
                   user_id = %s,
                   erp_approval_step = 'process'
            """,
            (process.id, checked_id, approved_id, process.id),
        )
        count = self.env.cr.rowcount
        self.env["project.task"].invalidate_cache(
            ["erp_process_by_id", "erp_checked_by_id", "erp_approved_by_id", "user_id", "erp_approval_step"]
        )
        self.write({
            "last_approval_reset_at": fields.Datetime.now(),
            "last_approval_reset_count": count,
        })
        return self.open_approval_matrix()

    @api.model
    def get_default_config(self):
        self.ensure_tool_columns()
        config = self.search([], limit=1)
        if not config:
            config = self.create({"name": "ERP Services Settings"})
        return config

    @api.model
    def open_ui_configuration(self):
        config = self.sudo().get_default_config()
        self.env["erp.service.sidebar.menu"].sudo().ensure_default_sidebar_menus()
        self.env["erp.service.ui.table.setting"].sudo().ensure_default_table_settings()
        return {
            "type": "ir.actions.act_window",
            "name": "Settings",
            "res_model": "erp.service.ui.configuration",
            "view_mode": "form",
            "view_id": self.env.ref("co_erp_tally.erp_service_ui_configuration_view_form").id,
            "res_id": config.id,
            "target": "current",
        }


class ErpServiceUiTableSetting(models.Model):
    _name = "erp.service.ui.table.setting"
    _description = "ERP Services UI Table Setting"
    _order = "sequence, id"

    config_id = fields.Many2one("erp.service.ui.configuration", ondelete="cascade")
    sequence = fields.Integer(default=10)
    table_name = fields.Char(required=True)
    model_name = fields.Many2one("ir.model", string="Model Name", required=True, ondelete="cascade")
    view_type = fields.Selection(
        [
            ("tree", "List / Tree"),
            ("kanban", "Kanban"),
            ("pivot", "Pivot"),
            ("graph", "Graph"),
            ("dashboard", "Dashboard"),
        ],
        default="tree",
        required=True,
    )
    header_text = fields.Char()
    header_theme = fields.Selection(
        [
            ("default", "Default"),
            ("purple", "Purple"),
            ("blue", "Blue"),
            ("green", "Green"),
            ("orange", "Orange"),
            ("red", "Red"),
            ("dark", "Dark"),
        ],
        default="default",
        required=True,
    )
    text_wrap = fields.Selection([("wrap", "Wrap"), ("nowrap", "No Wrap")], default="wrap", required=True)
    show_action_column = fields.Boolean(default=True)
    default_limit = fields.Integer(default=80)
    default_sort = fields.Selection(
        [
            ("date", "Date"),
            ("name", "Name"),
            ("sequence", "Sequence"),
            ("status", "Status"),
        ],
        default="date",
        required=True,
    )
    is_visible = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company)

    @api.model
    def ensure_default_table_settings(self):
        config = self.env["erp.service.ui.configuration"].sudo().get_default_config()
        defaults = [
            ("Project Register", "project.model_project_project", "tree", "Project Register", "purple", "wrap", 80, "name", 10),
            ("Task List", "project.model_project_task", "tree", "Task List", "blue", "wrap", 80, "date", 20),
            ("CPT Cont. Register", "co_erp_tally.model_erp_service_contract", "tree", "CPT Cont. Register", "green", "nowrap", 80, "date", 30),
            ("Billing Schedule", "co_erp_tally.model_erp_service_contract_line", "tree", "Billing Schedule", "orange", "nowrap", 80, "date", 40),
            ("SPT Register", "co_erp_tally.model_erp_service_spt", "tree", "SPT Register", "green", "nowrap", 80, "date", 45),
            ("SPT Service Review", "co_erp_tally.model_erp_service_spt_line", "tree", "SPT Service Review", "orange", "nowrap", 80, "date", 46),
            ("Activity List", "mail.model_mail_activity", "tree", "Activity List", "purple", "wrap", 80, "date", 50),
        ]
        if not self.search_count([]):
            for table_name, model_xmlid, view_type, header_text, header_theme, text_wrap, default_limit, default_sort, sequence in defaults:
                model = self.env.ref(model_xmlid, raise_if_not_found=False)
                if not model:
                    continue
                self.create({
                    "config_id": config.id,
                    "table_name": table_name,
                    "model_name": model.id,
                    "view_type": view_type,
                    "header_text": header_text,
                    "header_theme": header_theme,
                    "text_wrap": text_wrap,
                    "default_limit": default_limit,
                    "default_sort": default_sort,
                    "sequence": sequence,
                    "is_visible": True,
                    "company_id": False,
                })
        self.search([("config_id", "=", False)]).write({"config_id": config.id})
        return True


class ErpServiceContractScope(models.Model):
    _name = "erp.service.contract.scope"
    _description = "Scope Policy"
    _order = "sequence, name, id"

    sequence = fields.Integer(default=10)
    sr_no = fields.Integer(string="Sr.", compute="_compute_sr_no")
    name = fields.Char(required=True, string="Scope Name")
    code = fields.Char()
    est_hours_freq = fields.Float(
        string="Est Hrs (Freq)",
        digits=(16, 1),
        help="Estimated hours for one invoice frequency cycle "
             "(monthly 10 = 10 hours each month; quarterly 10 = 10 hours each quarter).",
    )
    default_task_period = fields.Selection(
        [("month", "Monthly"), ("quarter", "Quarterly"), ("year", "Yearly"), ("once", "One Time")],
        string="Legacy Task Period",
        default="year",
        required=True,
    )
    # Same options as Task / CPT Inv. Frequency (Monthly, Quarterly, Stagger 1–3, …)
    default_invoice_frequency = fields.Selection(
        selection=_CPABOOKS_SHELL_INVOICE_FREQ,
        string="Inv. Frequency",
        default="yearly",
        required=True,
    )
    contract_term_unit = fields.Selection(
        [("days", "Days"), ("months", "Months"), ("years", "Years")],
        string="Term Unit",
        default="years",
        required=True,
    )
    contract_term_value = fields.Integer(string="Term Value", default=1, required=True)
    active = fields.Boolean(default=True)
    color = fields.Integer()

    def _auto_init(self):
        from odoo.addons.co_erp_tally.erp_services.hooks import ensure_contract_scope_columns
        ensure_contract_scope_columns(self._cr)
        return super()._auto_init()

    @api.model
    def _register_hook(self):
        from odoo.addons.co_erp_tally.erp_services.hooks import ensure_contract_scope_columns
        ensure_contract_scope_columns(self.env.cr)
        return super()._register_hook()

    @api.depends("sequence", "name")
    def _compute_sr_no(self):
        ordered = self.search([], order="sequence, name, id")
        ranks = {rec.id: idx for idx, rec in enumerate(ordered, start=1)}
        for rec in self:
            rec.sr_no = ranks.get(rec.id, 0)

    def _apply_est_hours_to_tasks(self):
        """Fill empty task Estimated Hours from this policy (hours per frequency)."""
        Task = self.env["project.task"]
        if "planned_hours" not in Task._fields:
            return
        write_ctx = {
            "skip_erp_service_rollup": True,
            "skip_registration_documents": True,
            "skip_task_progress_refresh": True,
            "skip_scope_frequency_sync": True,
        }
        for scope in self:
            hours = scope.est_hours_freq or 0.0
            if not hours:
                continue
            tasks = Task.search([
                ("contract_scope_id", "=", scope.id),
                ("planned_hours", "<=", 0),
            ])
            if tasks:
                tasks.with_context(**write_ctx).write({"planned_hours": hours})

    def _apply_invoice_frequency_to_tasks(self):
        """Scope defaults no longer mass-overwrite task/CPT Inv. Frequency.

        CPT Inv. Frequency is edited on the CPT form only. Scope master remains
        a default for *new* records via create helpers, not a live gravity rule.
        """
        return

    @api.model
    def _invoice_frequency_from_task_period(self, period):
        return {
            "month": "monthly",
            "quarter": "quarterly",
            "year": "yearly",
            "once": "one_time",
        }.get(period or "year", "yearly")

    @api.model
    def _task_period_from_invoice_frequency(self, frequency):
        """Coarse period for legacy fields / activity math."""
        if frequency in ("monthly",):
            return "month"
        if frequency in ("quarterly", "quarterly_4m", "stagger_1", "stagger_2", "stagger_3"):
            return "quarter"
        if frequency in ("half_yearly", "yearly"):
            return "year"
        if frequency == "one_time":
            return "once"
        return "year"

    @api.onchange("default_task_period")
    def _onchange_default_task_period(self):
        for scope in self:
            if scope.default_task_period and not scope.default_invoice_frequency:
                scope.default_invoice_frequency = scope._invoice_frequency_from_task_period(
                    scope.default_task_period
                )

    @api.onchange("default_invoice_frequency")
    def _onchange_default_invoice_frequency(self):
        for scope in self:
            if scope.default_invoice_frequency:
                scope.default_task_period = scope._task_period_from_invoice_frequency(
                    scope.default_invoice_frequency
                )

    @api.model
    def _default_retainers_from_name(self, name):
        defaults = self._frequency_defaults_from_name(name)
        frequency = defaults.get("default_invoice_frequency") or "monthly"
        if frequency in ("monthly", "quarterly", "quarterly_4m", "half_yearly", "yearly", "one_time"):
            return frequency
        return "monthly"

    @api.model
    def _frequency_defaults_from_name(self, name):
        scope_name = (name or "").strip().lower()
        if not scope_name:
            return {}
        if "registration" in scope_name:
            return {
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "days",
                "contract_term_value": 7,
            }
        if "vat" in scope_name and "filing" in scope_name:
            return {
                "default_task_period": "quarter",
                "default_invoice_frequency": "quarterly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
        if "bookkeeping" in scope_name or "book keeping" in scope_name:
            return {
                "default_task_period": "month",
                "default_invoice_frequency": "monthly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
        if "erp" in scope_name and "amc" in scope_name:
            return {
                "default_task_period": "year",
                "default_invoice_frequency": "yearly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
        if "ct" in scope_name and "filing" in scope_name:
            return {
                "default_task_period": "year",
                "default_invoice_frequency": "yearly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
        if "audit" in scope_name:
            return {
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "months",
                "contract_term_value": 1,
            }
        if "cfo" in scope_name:
            return {
                "default_task_period": "month",
                "default_invoice_frequency": "monthly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
        if "implementation" in scope_name:
            return {
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "months",
                "contract_term_value": 1,
            }
        if "various" in scope_name:
            return {
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
        return {
            "default_task_period": "month",
            "default_invoice_frequency": "monthly",
            "contract_term_unit": "years",
            "contract_term_value": 1,
        }

    def _ensure_default_scope_setup(self):
        defaults = [
            {
                "name": "VAT Registration",
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "days",
                "contract_term_value": 10,
            },
            {
                "name": "CT Registration",
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "days",
                "contract_term_value": 7,
            },
            {
                "name": "Bookkeeping",
                "default_task_period": "month",
                "default_invoice_frequency": "monthly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            },
            {
                "name": "VAT Filing",
                "default_task_period": "quarter",
                "default_invoice_frequency": "quarterly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            },
            {
                "name": "CT Filing",
                "default_task_period": "year",
                "default_invoice_frequency": "yearly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            },
            {
                "name": "ERP AMC",
                "default_task_period": "year",
                "default_invoice_frequency": "yearly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            },
            {
                "name": "CFO Services",
                "default_task_period": "month",
                "default_invoice_frequency": "monthly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            },
            {
                "name": "Audit Support",
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "months",
                "contract_term_value": 1,
            },
            {
                "name": "ERP Implementation",
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "months",
                "contract_term_value": 1,
            },
            {
                "name": "Various Works",
                "default_task_period": "once",
                "default_invoice_frequency": "one_time",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            },
        ]
        for vals in defaults:
            scope = self.search([("name", "=", vals["name"])], limit=1)
            if scope:
                missing = {}
                generic_defaults = {
                    "default_task_period": "year",
                    "default_invoice_frequency": "yearly",
                    "contract_term_unit": "years",
                    "contract_term_value": 1,
                }
                for field_name, value in vals.items():
                    current = scope[field_name]
                    if field_name == "contract_term_value":
                        if not current:
                            missing[field_name] = value
                        elif current == generic_defaults[field_name] and value != generic_defaults[field_name]:
                            missing[field_name] = value
                    elif not current:
                        missing[field_name] = value
                    elif current == generic_defaults.get(field_name) and value != generic_defaults.get(field_name):
                        missing[field_name] = value
                if missing:
                    scope.write(missing)
            else:
                self.create(vals)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            defaults = self._frequency_defaults_from_name(vals.get("name"))
            for field_name, value in defaults.items():
                if field_name not in vals:
                    vals[field_name] = value
        records = super().create(vals_list)
        records._apply_est_hours_to_tasks()
        return records

    def write(self, vals):
        if vals.get("default_task_period") and "default_invoice_frequency" not in vals:
            vals = dict(vals)
            vals["default_invoice_frequency"] = self._invoice_frequency_from_task_period(
                vals["default_task_period"]
            )
        if vals.get("name") and not any(field in vals for field in ("default_task_period", "default_invoice_frequency", "contract_term_unit", "contract_term_value")):
            defaults = self._frequency_defaults_from_name(vals["name"])
            generic_defaults = {
                "default_task_period": "year",
                "default_invoice_frequency": "yearly",
                "contract_term_unit": "years",
                "contract_term_value": 1,
            }
            for scope in self:
                update_vals = dict(vals)
                for field_name, value in defaults.items():
                    if not scope[field_name] or scope[field_name] == generic_defaults.get(field_name):
                        update_vals[field_name] = value
                super(ErpServiceContractScope, scope).write(update_vals)
            if "est_hours_freq" in vals:
                self._apply_est_hours_to_tasks()
            if any(k in vals for k in ("default_task_period", "default_invoice_frequency")):
                self._apply_invoice_frequency_to_tasks()
            return True
        res = super().write(vals)
        if "est_hours_freq" in vals:
            self._apply_est_hours_to_tasks()
        if any(k in vals for k in ("default_task_period", "default_invoice_frequency")):
            self._apply_invoice_frequency_to_tasks()
        return res


class ErpServiceProjectCategory(models.Model):
    _name = "erp.service.project.category"
    _description = "ERP Service Project Category"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)


class ErpServiceProjectState(models.Model):
    _name = "erp.service.project.state"
    _description = "ERP Service Project State"
    _order = "sequence, name"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)


class ErpServiceTag(models.Model):
    _name = "erp.service.tag"
    _description = "ERP Service Tag"
    _order = "name"

    name = fields.Char(required=True)
    color = fields.Integer()
    active = fields.Boolean(default=True)


class ErpServiceLocation(models.Model):
    _name = "erp.service.location"
    _description = "ERP Service Location"
    _order = "name"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
