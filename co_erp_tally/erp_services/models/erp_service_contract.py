# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta
import logging
import re

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import RedirectWarning, UserError, ValidationError
from odoo.tools import html_escape

from . import erp_service_unified_shell_common as _cp_shell_common
from .project_task_stagger_type import (
    TASK_STAGGER_SERV_FREQ_SELECTION,
    TASK_VAT_STAGGER_VALUES,
)

_cpabooks_shell_activity_create_defaults = _cp_shell_common._cpabooks_shell_activity_create_defaults

_logger = logging.getLogger(__name__)

# Per / Cont. Order invoice_frequency (includes Stagger 1–3).
CPT_INVOICE_FREQUENCY_SELECTION = [
    ("monthly", "Monthly"),
    ("quarterly", "Quarterly"),
    ("quarterly_4m", "4 months"),
    ("stagger_1", "Stagger 1"),
    ("stagger_2", "Stagger 2"),
    ("stagger_3", "Stagger 3"),
    ("half_yearly", "Half Yearly"),
    ("yearly", "Yearly"),
    ("one_time", "One Time"),
]
# Retainers stay classic frequencies only (no Stagger mix-up with Per).
CPT_RETAINERS_SELECTION = [
    ("monthly", "Monthly"),
    ("quarterly", "Quarterly"),
    ("quarterly_4m", "4 months"),
    ("half_yearly", "Half Yearly"),
    ("yearly", "Yearly"),
    ("one_time", "One Time"),
]
# Stagger Per bills every 3 months (same as Quarterly).
CPT_STAGGER_FREQUENCIES = frozenset({"stagger_1", "stagger_2", "stagger_3"})


class ErpServiceContract(models.Model):
    _name = "erp.service.contract"
    _description = "CPT"
    _inherit = ["mail.thread", "mail.activity.mixin", "erp.service.cpt.task.embed.mixin"]
    _order = "contract_start_date asc, id asc"

    def _default_currency_id(self):
        return self.env.company.currency_id.id

    def _default_assigned_user_id(self):
        admin_user = self.env.ref("base.user_admin", raise_if_not_found=False)
        return admin_user.id if admin_user else self.env.user.id

    def _get_default_assigned_user(self):
        admin_user = self.env.ref("base.user_admin", raise_if_not_found=False)
        return admin_user or self.env.user

    @api.model
    def _registration_scope_names(self):
        return ["VAT Registration", "CT Registration"]

    @api.model
    def _scope_disables_auto_renew(self, scope=False):
        scope_name = ((scope.name if scope else False) or "").strip()
        return scope_name in self._registration_scope_names()

    def _get_sample_suffix(self, extra=None):
        suffix = fields.Datetime.now().strftime("%Y%m%d%H%M%S")
        if extra:
            suffix = "%s-%s" % (suffix, extra)
        return suffix

    @api.model
    def _ensure_project_center_sequence(self):
        return True

    @api.model
    def _next_project_center_reference(self, reference_date=False):
        if isinstance(reference_date, str):
            try:
                reference_date = fields.Date.from_string(reference_date)
            except Exception:
                reference_date = False
        if isinstance(reference_date, datetime):
            reference_date = reference_date.date()
        elif isinstance(reference_date, date):
            reference_date = reference_date
        reference_date = reference_date or fields.Date.context_today(self)
        year_suffix = "%02d" % (reference_date.year % 100)
        prefix = "CPT.%s-" % year_suffix
        existing_numbers = []
        for ref in self.with_context(active_test=False).search([("name", "=like", "%s%%" % prefix)]).mapped("name"):
            try:
                existing_numbers.append(int((ref or "").split("-")[-1]))
            except Exception:
                continue
        next_number = max(existing_numbers) + 1 if existing_numbers else 1001
        return "%s%04d" % (prefix, next_number)

    @api.model
    def _prefixed_project_name(self, project_name):
        project_name = (project_name or "").strip()
        if not project_name:
            return ""
        if project_name.startswith("PPC/") or project_name.startswith("CPT/"):
            return project_name[4:]
        return project_name

    @api.model
    def _prepare_project_center_vals_from_project(self, project):
        partner = project.partner_id.commercial_partner_id or project.partner_id
        base_date = project.create_date.date() if project.create_date else (project.date or fields.Date.context_today(self) if "date" in project._fields else fields.Date.context_today(self))
        group_name = self._default_customer_group_from_sources(partner=partner, project=project)
        return {
            "name": self._next_project_center_reference(base_date),
            "customer_id": partner.id or False,
            "customer_group_name": group_name,
            "customer_group_id": self._find_or_create_customer_group(group_name).id if group_name else False,
            "crm_lead_id": project.crm_lead_id.id or False,
            "source_project_id": project.id,
        }

    name = fields.Char(string="Cont. No.", required=True, copy=False, readonly=True, default=lambda self: _("New"), tracking=True)
    customer_id = fields.Many2one("res.partner", string="Customer Name", tracking=True, domain=[("is_company", "=", True)])
    source_project_id = fields.Many2one("project.project", string="Select Existing Project", tracking=True)
    customer_group_id = fields.Many2one("res.partner.category", string="Customer Group", tracking=True)
    customer_group_name = fields.Char(string="Customer Group", tracking=True)
    erp_partners_partner_id = fields.Many2one(
        "res.partner",
        string="Partner's Partner",
        compute="_compute_erp_partners_partner_id",
        inverse="_inverse_erp_partners_partner_id",
        store=True,
        readonly=False,
    )
    client_contact_id = fields.Many2one(
        "res.partner",
        string="Contact Person",
        tracking=True,
        domain="[('id', 'child_of', customer_id), ('type', 'in', ['contact', 'other'])]",
    )
    client_contact_mobile = fields.Char(string="Contact Mobile", tracking=True)
    contract_initiated_date = fields.Date(string="Cont. Initiated", tracking=True)
    contract_start_date = fields.Date(string="Start Date", tracking=True)
    contract_due_date = fields.Date(
        string="Due Date",
        tracking=True,
        help="Follows Cont. ending (typically Cont. starting + 1 year − 1 day). "
             "You may edit Due date later; changing Cont. ending sets Due date again.",
    )
    contract_expiry_date = fields.Date(string="Expiry Date", tracking=True)
    renewal_type = fields.Selection([("auto", "Auto"), ("manual", "Manual")], string="Renewal Type", default="auto", required=True, tracking=True)
    auto_generate_activities = fields.Boolean(
        string="Auto-generate activities",
        default=False,
        tracking=True,
        help="When enabled, renewal reminders and bulk activity generation may create scheduled activities for this contract.",
    )
    renewal_date = fields.Date(string="Renewal Date", tracking=True)
    renewal_display = fields.Char(string="Renewal", compute="_compute_renewal_display")
    days_to_renew = fields.Integer(string="Days to Renew", default=365)

    contract_amount = fields.Monetary(string="Contract Amount", currency_field="currency_id", tracking=True)
    paid_amount = fields.Monetary(string="Total Paid Amount", currency_field="currency_id", tracking=True)
    due_amount = fields.Monetary(string="Total Due Amount", currency_field="currency_id", tracking=True)
    monthly_amount = fields.Monetary(string="Monthly Amount", currency_field="currency_id")
    quarterly_amount = fields.Monetary(string="Quarterly Amount", currency_field="currency_id")
    half_yearly_amount = fields.Monetary(string="Half Yearly Amount", currency_field="currency_id")
    yearly_amount = fields.Monetary(string="Yearly Amount", currency_field="currency_id")
    cont_value = fields.Monetary(string="Cont. Value", compute="_compute_cont_value", currency_field="currency_id")
    invoice_frequency = fields.Selection(
        CPT_INVOICE_FREQUENCY_SELECTION,
        string="Invoice Frequency",
        default="monthly",
        required=True,
        tracking=True,
    )
    service_frequency = fields.Selection(
        CPT_INVOICE_FREQUENCY_SELECTION,
        string="Service Frequency",
        default="monthly",
        tracking=True,
        help="Defaults from Invoice Frequency. Change it here when the service cycle is different.",
    )
    retainers = fields.Selection(
        CPT_RETAINERS_SELECTION,
        string="Retainers",
        tracking=True,
    )
    serv_freq_stagger = fields.Selection(
        selection=TASK_STAGGER_SERV_FREQ_SELECTION,
        string="Serv Freq/ Stagger",
        compute="_compute_serv_freq_stagger",
        inverse="_inverse_serv_freq_stagger",
        store=False,
    )
    invoice_value = fields.Monetary(string="Invoice Value", currency_field="currency_id", tracking=True)
    next_invoice_due = fields.Date(string="Next Invoice Due", compute="_compute_next_invoice_due", store=True, tracking=True)
    invoicing_date = fields.Date(string="Invoice Date", tracking=True)
    invoice_start_date = fields.Date(string="Invoice Start Date", tracking=True, default=lambda self: fields.Date.context_today(self) - relativedelta(years=1))
    contract_order_repeat_count = fields.Integer(string="No. of Repeat", default=0, tracking=True)
    invoicing_day = fields.Selection(
        [(str(day), str(day)) for day in range(1, 32)],
        string="Invoice Day",
        tracking=True,
    )
    currency_id = fields.Many2one("res.currency", default=_default_currency_id, required=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)

    crm_lead_id = fields.Many2one("crm.lead", string="CRM Opportunity", tracking=True)
    project_ids = fields.One2many("project.project", "service_contract_id", string="Projects")
    all_project_ids = fields.Many2many("project.project", string="All Related Projects", compute="_compute_all_project_ids")
    project_link_ids = fields.Many2many("project.project", string="Linked Projects", compute="_compute_project_link_ids", inverse="_inverse_project_link_ids")
    primary_project_id = fields.Many2one("project.project", string="Project Name", compute="_compute_primary_project_id")
    contract_ids = fields.One2many("erp.service.profile.contract", "profile_id", string="Contracts")
    project_status = fields.Selection(
        [("not_started", "Not Started"), ("in_progress", "In Progress"), ("on_hold", "On Hold"), ("completed", "Completed")],
        string="Project Status",
        default="not_started",
        tracking=True,
    )
    project_category_id = fields.Many2one("erp.service.project.category", string="Project Category", tracking=True)
    project_state_id = fields.Many2one("erp.service.project.state", string="Project State", tracking=True)

    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope Name", tracking=True)
    task_ids = fields.One2many("project.task", "service_contract_id", string="Tasks")
    task_link_ids = fields.Many2many("project.task", string="Direct Tasks", compute="_compute_task_link_ids", inverse="_inverse_task_link_ids")
    all_task_ids = fields.Many2many("project.task", string="All Linked Tasks", compute="_compute_all_task_ids")
    shell_link_task_id = fields.Many2one("project.task", string="Link task", store=False)
    l5_contract_name = fields.Char(string="Contract Name", tracking=True)
    linked_task_amount_total = fields.Monetary(
        string="Linked Task Total",
        compute="_compute_linked_task_amount_total",
        currency_field="currency_id",
    )
    primary_task_id = fields.Many2one("project.task", compute="_compute_primary_task_fields", inverse="_inverse_primary_task_id", string="Task Name")
    assigned_user_id = fields.Many2one("res.users", string="Assigned To", tracking=True, default=_default_assigned_user_id)
    tag_ids = fields.Many2many("erp.service.tag", string="Service Tags", tracking=True)
    priority = fields.Selection([("0", "P4"), ("1", "P3"), ("2", "P2"), ("3", "P1")], string="Priority", default="1", tracking=True)
    remarks = fields.Text(string="Remarks")
    last_action = fields.Text(string="Last Action")
    next_action = fields.Text(string="Next Action")
    remarks_preview = fields.Char(string="Remarks", compute="_compute_remarks_preview")
    active = fields.Boolean(default=True)
    # Same Status master as Task (project.task.type) — synced from linked tasks
    stage_id = fields.Many2one(
        "project.task.type",
        string="Status",
        tracking=True,
        index=True,
        default=lambda self: self.env["project.task"]._erp_service_default_stage(),
        help="Same status list as Task. Changing a task status updates this CPT.",
    )
    contract_status = fields.Selection(
        [("draft", "Draft"), ("active", "Active"), ("in_progress", "In Progress"), ("on_going", "On Going"), ("hold", "Hold"), ("done", "Done"), ("inactive", "Inactive"), ("cancelled", "Cancelled")],
        string="Legacy Status",
        default="draft",
        required=True,
        tracking=True,
    )

    @api.model
    def _contract_status_from_stage(self, stage):
        """Map task/CPT stage name → legacy contract_status key."""
        if not stage:
            return "draft"
        token = (stage.name or "").strip().lower()
        # strip leading "1. " style prefixes
        if token and token[0].isdigit():
            parts = token.split(".", 1)
            if len(parts) == 2:
                token = parts[1].strip()
        if token in ("done", "closed", "completed") or token.endswith("done"):
            return "done"
        if "cancel" in token:
            return "cancelled"
        if "hold" in token:
            return "hold"
        if "inactive" in token:
            return "inactive"
        if "progress" in token or token in ("working", "active", "on going", "ongoing"):
            return "in_progress"
        if "follow" in token:
            return "on_going"
        return "draft"

    billing_line_ids = fields.One2many("erp.service.contract.line", "contract_id", string="Billing Schedule")
    invoice_ids = fields.One2many("account.move", "service_contract_id", string="Invoices")
    contract_group_register_id = fields.Many2one("erp.service.contract.group", string="CPT Register - Group", index=True, copy=False)

    contract_count = fields.Integer(compute="_compute_counts")
    project_count = fields.Integer(compute="_compute_counts")
    task_count = fields.Integer(compute="_compute_counts")
    invoice_count = fields.Integer(compute="_compute_counts")
    billing_line_count = fields.Integer(compute="_compute_counts")
    linked_activity_ids = fields.Many2many("mail.activity", compute="_compute_linked_activity_ids", string="Task Activities")
    profile_data_summary_html = fields.Html(compute="_compute_profile_dashboard_html", sanitize=False)
    task_status_summary_html = fields.Html(compute="_compute_profile_dashboard_html", sanitize=False)
    activity_status_summary_html = fields.Html(compute="_compute_profile_dashboard_html", sanitize=False)

    activity_count = fields.Integer(compute="_compute_activity_metrics")
    activity_estimated_hours = fields.Float(string="Estimated Hours", compute="_compute_activity_metrics")
    activity_actual_hours = fields.Float(string="Actual Hours", compute="_compute_activity_metrics")

    primary_task_name = fields.Char(compute="_compute_primary_task_fields", inverse="_inverse_primary_task_name", string="Primary Service")
    primary_task_state = fields.Char(compute="_compute_primary_task_fields", string="Primary Service Status")
    primary_task_frequency = fields.Char(compute="_compute_primary_task_fields", string="Cont. Per")
    expiry_in_days = fields.Integer(compute="_compute_expiry_in_days", store=True)
    is_expiring_soon = fields.Boolean(compute="_compute_expiry_in_days", store=True)
    is_expiring_60 = fields.Boolean(compute="_compute_expiry_in_days", store=True)
    overdue_invoice = fields.Boolean(compute="_compute_overdue_invoice", store=True)
    sample_data_loaded = fields.Boolean(copy=False)
    is_sample_data = fields.Boolean(copy=False)
    cpt_register_sr = fields.Integer(string="Sr.", compute="_compute_cpt_register_sr")
    l2_monthly_amount = fields.Monetary(
        string="L5 Cont. Order",
        compute="_compute_l2_monthly_amount",
        store=True,
        currency_field="currency_id",
    )

    @api.model
    def _normalize_billing_frequency(self, frequency):
        """Map Stagger 1/2/3 to quarterly for Cont. Order / amount / interval math."""
        if frequency in CPT_STAGGER_FREQUENCIES:
            return "quarterly"
        aliases = {
            "half_year": "half_yearly",
            "halfyearly": "half_yearly",
            "4_months": "quarterly_4m",
            "4months": "quarterly_4m",
            "four_months": "quarterly_4m",
        }
        return aliases.get(frequency, frequency) or "yearly"

    @api.depends("billing_line_ids", "billing_line_ids.amount", "billing_line_ids.invoice_frequency")
    def _compute_l2_monthly_amount(self):
        multipliers = {
            "monthly": 12,
            "quarterly": 4,
            "quarterly_4m": 3,
            "half_yearly": 2,
            "yearly": 1,
            "one_time": 1,
        }
        for contract in self:
            monthly_total = 0.0
            for line in contract.billing_line_ids:
                amount = line.amount or 0.0
                freq = self._normalize_billing_frequency(line.invoice_frequency or "monthly")
                yearly = amount * multipliers.get(freq, 12)
                monthly_total += yearly / 12.0
            contract.l2_monthly_amount = monthly_total

    @api.model
    def _default_customer_group_from_sources(self, partner=False, project=False, crm=False):
        partner = (partner.commercial_partner_id or partner) if partner else False
        if not partner and project and project.partner_id:
            partner = project.partner_id.commercial_partner_id or project.partner_id
        if not partner and crm and crm.partner_id:
            partner = crm.partner_id.commercial_partner_id or crm.partner_id
        if not partner:
            return False
        return partner.parent_id.name or partner.name or partner.display_name

    @api.model
    def _find_or_create_customer_group(self, group_name):
        group_name = (group_name or "").strip()
        if not group_name:
            return self.env["res.partner.category"]
        group = self.env["res.partner.category"].search([("name", "=", group_name)], limit=1)
        if not group:
            group = self.env["res.partner.category"].create({"name": group_name})
        return group

    @api.depends(
        "customer_id",
        "customer_id.erp_partners_partner_id",
        "task_ids",
        "task_ids.erp_partners_partner_id",
    )
    def _compute_erp_partners_partner_id(self):
        for contract in self:
            partner = False
            customer = contract.customer_id
            if customer and customer.erp_partners_partner_id:
                partner = customer.erp_partners_partner_id
            else:
                for task in contract.task_ids:
                    if task.erp_partners_partner_id:
                        partner = task.erp_partners_partner_id
                        break
            if not partner and customer:
                partner = customer
            contract.erp_partners_partner_id = partner

    def _inverse_erp_partners_partner_id(self):
        """Write Partners' Partner on the customer (tasks are related/readonly)."""
        for contract in self:
            if not contract.erp_partners_partner_id or not contract.customer_id:
                continue
            customer = contract.customer_id
            if customer.erp_partners_partner_id != contract.erp_partners_partner_id:
                customer.write({
                    "erp_partners_partner_id": contract.erp_partners_partner_id.id,
                })

    @api.depends("project_ids")
    def _compute_project_link_ids(self):
        for contract in self:
            contract.project_link_ids = contract.project_ids

    @api.depends("project_ids", "source_project_id", "all_task_ids.project_id")
    def _compute_all_project_ids(self):
        for contract in self:
            projects = contract.project_ids | contract.all_task_ids.mapped("project_id")
            if contract.source_project_id:
                projects |= contract.source_project_id
            contract.all_project_ids = projects.filtered(lambda rec: rec)

    @api.depends("source_project_id", "project_ids", "all_task_ids.project_id", "name")
    def _compute_primary_project_id(self):
        for contract in self:
            project = contract.source_project_id or contract.project_ids[:1] or contract.all_task_ids.mapped("project_id")[:1]
            contract.primary_project_id = project

    cpabooks_shell_label = fields.Char(string="CPT Label", tracking=True, copy=False, index=True)
    cpabooks_title_name = fields.Char(
        string="CPT Name",
        compute="_compute_cpabooks_title_name",
        inverse="_inverse_cpabooks_title_name",
    )
    cpabooks_display_name = fields.Char(
        string="CPT Label (legacy)",
        compute="_compute_cpabooks_display_name",
        inverse="_inverse_cpabooks_display_name",
        store=False,
    )

    @api.depends(
        "source_project_id",
        "source_project_id.name",
        "primary_project_id",
        "primary_project_id.name",
        "cpabooks_shell_label",
        "name",
    )
    def _cpt_title_without_number(self):
        self.ensure_one()
        title = (self.cpabooks_shell_label or "").strip()
        if not title:
            project = self.source_project_id or self.primary_project_id
            if project:
                title = (project.display_name or project.name or "").strip()
        cpt_no = (self.name or "").strip()
        if cpt_no:
            title = title.replace(" / " + cpt_no, "").replace("/" + cpt_no, "")
            if title.endswith(cpt_no):
                title = title[: -len(cpt_no)].rstrip(" /")
        title = re.sub(r"\s*/\s*CPT\.\S+\s*$", "", title, flags=re.I).strip()
        title = re.sub(r"^CPT\s*NAME\s*:\s*", "", title, flags=re.I).strip()
        return title

    def _compute_cpabooks_title_name(self):
        for rec in self:
            rec.cpabooks_title_name = rec._cpt_title_without_number()

    def _inverse_cpabooks_title_name(self):
        for rec in self:
            raw = (rec.cpabooks_title_name or "").strip()
            raw = re.sub(r"^CPT\s*NAME\s*:\s*", "", raw, flags=re.I).strip()
            cpt_no = (rec.name or "").strip()
            if cpt_no:
                raw = raw.replace(" / " + cpt_no, "").replace("/" + cpt_no, "")
                if raw.endswith(cpt_no):
                    raw = raw[: -len(cpt_no)].rstrip(" /")
            rec.cpabooks_shell_label = raw or False

    @api.depends("cpabooks_shell_label")
    def _compute_cpabooks_display_name(self):
        for rec in self:
            rec.cpabooks_display_name = rec.cpabooks_shell_label

    def _inverse_cpabooks_display_name(self):
        for rec in self:
            rec.cpabooks_shell_label = rec.cpabooks_display_name

    def _cpabooks_shell_label_default(self):
        self.ensure_one()
        return _cp_shell_common._cpabooks_cpt_register_display_label(self, ignore_shell_label=True)

    @api.model
    def _search_cpabooks_shell_label(self, operator, value):
        if operator not in ("ilike", "like", "=", "=like"):
            return []
        value = (value or "").strip()
        if not value:
            return []
        contracts = self.search(
            [
                "|",
                "|",
                "|",
                ("cpabooks_shell_label", operator, value),
                ("name", operator, value),
                ("source_project_id.name", operator, value),
                ("project_ids.name", operator, value),
            ]
        )
        return [("id", "in", contracts.ids)]

    def name_get(self):
        return [
            (rec.id, (rec.cpabooks_shell_label or "").strip() or rec._cpabooks_shell_label_default())
            for rec in self
        ]

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = list(args or [])
        if not name:
            return self.search(args, limit=limit).name_get()
        domain = [
            "|",
            "|",
            "|",
            ("cpabooks_shell_label", operator, name),
            ("name", operator, name),
            ("source_project_id.name", operator, name),
            ("project_ids.name", operator, name),
        ]
        if "project_pid" in self.env["project.project"]._fields:
            domain = ["|"] + domain + [("source_project_id.project_pid", operator, name)]
        return self.search(args + domain, limit=limit).name_get()

    @api.depends("remarks")
    def _compute_remarks_preview(self):
        for contract in self:
            text = (contract.remarks or "").replace("\r", " ").replace("\n", " ").strip()
            contract.remarks_preview = (text[:30] + "...") if len(text) > 30 else text

    @api.depends("contract_start_date", "name")
    def _compute_cpt_register_sr(self):
        if not self:
            return
        ordered = self.sorted(
            lambda rec: (rec.contract_start_date or fields.Date.from_string("1900-01-01"), rec.id)
        )
        serial_by_id = {rec.id: index for index, rec in enumerate(ordered, 1)}
        for contract in self:
            contract.cpt_register_sr = serial_by_id.get(contract.id, 0)

    def _inverse_project_link_ids(self):
        Project = self.env["project.project"]
        for contract in self:
            to_link = contract.project_link_ids
            Project.search([("service_contract_id", "=", contract.id), ("id", "not in", to_link.ids)]).with_context(
                skip_erp_service_rollup=True,
                skip_profile_link_sync=True,
            ).write({"service_contract_id": False, "service_profile_contract_id": False})
            to_link.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({"service_contract_id": contract.id})

    @api.depends("task_ids")
    def _compute_task_link_ids(self):
        for contract in self:
            contract.task_link_ids = contract.task_ids

    def _inverse_task_link_ids(self):
        Task = self.env["project.task"]
        write_ctx = dict(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_task_progress_refresh=True,
            skip_forecast_line_sync=True,
        )
        for contract in self:
            to_link = contract.task_link_ids
            to_unlink = Task.search([
                ("service_contract_id", "=", contract.id),
                ("id", "not in", to_link.ids),
            ])
            if to_unlink:
                to_unlink.with_context(**write_ctx).write({"service_contract_id": False})
            need_link = to_link.filtered(lambda t: t.service_contract_id != contract)
            if need_link:
                need_link.with_context(**write_ctx).write({"service_contract_id": contract.id})

    @api.depends("task_ids", "project_ids.task_ids", "source_project_id.task_ids")
    def _compute_all_task_ids(self):
        for contract in self:
            contract.all_task_ids = contract.task_ids | contract.project_ids.mapped("task_ids") | contract.source_project_id.task_ids

    @api.depends(
        "task_ids",
        "task_ids.service_amount",
        "task_ids.amount",
    )
    def _compute_linked_task_amount_total(self):
        for contract in self:
            contract.linked_task_amount_total = sum(
                (task.service_amount or getattr(task, "amount", 0.0) or 0.0)
                for task in contract.task_ids
            )

    def _shell_apply_link_task(self, task):
        self.ensure_one()
        if not task:
            return
        if task.service_contract_id != self:
            task.with_context(skip_erp_service_rollup=True).write({"service_contract_id": self.id})

    def _shell_detach_tasks_from_contract(self, task_ids):
        """Clear CPT link on tasks (detach only; does not unlink task records)."""
        if not task_ids:
            return
        Task = self.env["project.task"]
        ctx = dict(
            skip_erp_service_rollup=True,
            skip_profile_link_sync=True,
            skip_erp_linked_cpt_from_primary=True,
        )
        for contract in self:
            tasks = Task.browse(list(task_ids))
            for task in tasks:
                vals = {"service_contract_id": False}
                if "service_profile_contract_id" in task._fields:
                    vals["service_profile_contract_id"] = False
                if "linked_cpt_ids" in task._fields and contract in task.linked_cpt_ids:
                    vals["linked_cpt_ids"] = [(3, contract.id)]
                task.with_context(**ctx).write(vals)

    def _shell_reconcile_task_ids_commands(self, commands):
        """Apply task_ids ORM commands; detach removed tasks instead of re-merging stale DB links."""
        self.ensure_one()
        if not commands:
            return commands
        Task = self.env["project.task"]
        explicit_detach = {cmd[1] for cmd in commands if cmd[0] in (2, 3)}
        if any(cmd[0] == 5 for cmd in commands):
            explicit_detach |= set(self.task_ids.ids)

        has_replace = any(cmd[0] == 6 for cmd in commands)
        if has_replace:
            desired = set()
            newly_linked = set()
            for cmd in commands:
                if cmd[0] == 6:
                    desired |= set(cmd[2])
                elif cmd[0] == 4:
                    desired.add(cmd[1])
                    newly_linked.add(cmd[1])
            desired -= explicit_detach
            db_linked = set(Task.search([("service_contract_id", "=", self.id)]).ids)
            # Stale FormViewDialog datapoint after trash often still sends old ids in (6,0,…).
            # Never re-link tasks already detached in DB unless this write explicitly (4, id).
            desired = (desired & db_linked) | newly_linked
            to_detach = (db_linked - desired) | explicit_detach
            self._shell_detach_tasks_from_contract(to_detach)
            reconciled = []
            replace_emitted = False
            for cmd in commands:
                if cmd[0] in (2, 3, 5):
                    continue
                if cmd[0] == 6:
                    if not replace_emitted:
                        reconciled.append((6, 0, list(desired)))
                        replace_emitted = True
                else:
                    reconciled.append(cmd)
            return reconciled

        if explicit_detach:
            self._shell_detach_tasks_from_contract(explicit_detach)
        db_linked = set(Task.search([("service_contract_id", "=", self.id)]).ids)
        reconciled = []
        for cmd in commands:
            if cmd[0] in (2, 3, 5):
                continue
            if cmd[0] == 6:
                merged = (set(cmd[2]) | db_linked) - explicit_detach
                reconciled.append((6, 0, list(merged)))
            else:
                reconciled.append(cmd)
        return reconciled

    def _shell_fill_task_amounts_from_contract(self, task, contract):
        """Fill empty task amounts from CPT only. Never copy Inv. Frequency (manual / independent)."""
        if not task or not contract:
            return
        vals = {}
        if not (task.service_amount or 0.0) and (contract.contract_amount or 0.0):
            vals["service_amount"] = contract.contract_amount or 0.0
        if not (task.service_monthly_amount or 0.0) and (contract.monthly_amount or 0.0):
            vals["service_monthly_amount"] = contract.monthly_amount or 0.0
        if not (task.service_quarterly_amount or 0.0) and (contract.quarterly_amount or 0.0):
            vals["service_quarterly_amount"] = contract.quarterly_amount or 0.0
        if not (task.service_yearly_amount or 0.0) and (contract.yearly_amount or 0.0):
            vals["service_yearly_amount"] = contract.yearly_amount or 0.0
        if not task.contract_scope_id and contract.contract_scope_id:
            vals["contract_scope_id"] = contract.contract_scope_id.id
        if vals:
            task.with_context(
                skip_erp_service_rollup=True,
                skip_registration_documents=True,
                skip_task_progress_refresh=True,
                skip_forecast_line_sync=True,
                skip_task_to_cpt_freq=True,
            ).write(vals)

    def action_load_task_info(self):
        """Sum linked Contract Tasks onto CPT Amount details. Does not change Inv. Frequency."""
        self.ensure_one()
        tasks = (self.task_ids | self.task_link_ids).filtered(lambda t: t)
        if not tasks:
            raise UserError(_("Add at least one contract task before Load task info."))
        monthly = sum(tasks.mapped("service_monthly_amount") or [0.0])
        quarterly = sum(tasks.mapped("service_quarterly_amount") or [0.0])
        yearly = sum(tasks.mapped("service_yearly_amount") or [0.0])
        cont = sum(
            (t.service_amount or getattr(t, "amount", 0.0) or 0.0) for t in tasks
        )
        if abs(cont) < 0.005:
            freq = self.invoice_frequency or "monthly"
            if freq == "monthly":
                cont = monthly
            elif freq in ("quarterly", "quarterly_4m") or (
                freq and str(freq).startswith("stagger")
            ):
                cont = quarterly
            else:
                cont = yearly
        # invoice_value follows CPT Inv. Frequency × Cont. Amount (not task frequencies)
        freq = self.invoice_frequency or "monthly"
        derived = self._financial_amounts_from_contract_amount(cont, freq)
        vals = {
            "contract_amount": cont,
            "monthly_amount": monthly if abs(monthly) >= 0.005 else derived["monthly_amount"],
            "quarterly_amount": quarterly if abs(quarterly) >= 0.005 else derived["quarterly_amount"],
            "yearly_amount": yearly if abs(yearly) >= 0.005 else derived["yearly_amount"],
            "invoice_value": derived["invoice_value"],
        }
        if "half_yearly_amount" in self._fields:
            vals["half_yearly_amount"] = derived.get("half_yearly_amount", 0.0)
        self.with_context(
            skip_erp_service_rollup=True,
            skip_profile_link_sync=True,
            skip_registration_documents=True,
            skip_task_progress_refresh=True,
            skip_forecast_line_sync=True,
            skip_task_to_cpt_freq=True,
        ).write(vals)
        return True

    def action_load_all_project_tasks(self):
        """Link every project task (incl. inactive) onto this CPT Contract Tasks list."""
        self.ensure_one()
        project = self.source_project_id
        if not project:
            raise UserError(_("Set Project name first, then Load all tasks."))
        Task = self.env["project.task"].with_context(active_test=False)
        tasks = Task.search([("project_id", "=", project.id)], order="id asc")
        if not tasks:
            raise UserError(_("No tasks found on project %s.") % (project.display_name or project.name))
        for task in tasks:
            self._shell_apply_link_task(task)
            self._shell_fill_task_amounts_from_contract(task, self)
        self._shell_commit_task_links()
        return True

    def _push_invoice_frequency_to_tasks(self):
        """Disabled: CPT Inv. Frequency and task Inv. Freq stay independent (multi-task)."""
        return

    def _shell_commit_task_links(self):
        """Persist task_ids rows to project.task.service_contract_id after form save.

        Never re-link tasks that are no longer in task_ids (trash detach must stick).
        """
        Task = self.env["project.task"]
        for contract in self.filtered("id"):
            wanted = contract.task_ids
            wanted_ids = set(wanted.ids)
            stray = Task.search([
                ("service_contract_id", "=", contract.id),
                ("id", "not in", list(wanted_ids) or [0]),
            ])
            if stray:
                stray.with_context(skip_erp_service_rollup=True).write({"service_contract_id": False})
            to_link = wanted.filtered(lambda task: task.service_contract_id != contract)
            if to_link:
                to_link.with_context(skip_erp_service_rollup=True).write({"service_contract_id": contract.id})
            for task in to_link:
                contract._shell_fill_task_amounts_from_contract(task, contract)
            # Clear linked_cpt for tasks no longer on this CPT
            if "linked_cpt_ids" in Task._fields and wanted_ids is not None:
                still_linked = Task.search([
                    ("linked_cpt_ids", "in", [contract.id]),
                    ("id", "not in", list(wanted_ids) or [0]),
                ])
                for task in still_linked:
                    task.with_context(
                        skip_erp_service_rollup=True,
                        skip_erp_linked_cpt_from_primary=True,
                    ).write({"linked_cpt_ids": [(3, contract.id)]})

    @api.onchange("shell_link_task_id")
    def _onchange_shell_link_task_id(self):
        for contract in self:
            task = contract.shell_link_task_id
            if not task:
                continue
            if task not in contract.task_ids:
                contract.task_ids = contract.task_ids | task
            contract.shell_link_task_id = False
        return {"value": {"shell_link_task_id": False}}

    @api.depends("task_ids", "project_ids.task_ids", "task_ids.activity_ids", "project_ids.task_ids.activity_ids")
    def _compute_linked_activity_ids(self):
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        has_task_field = "task_id" in Activity._fields
        for contract in self:
            task_ids = contract.all_task_ids.ids
            if not task_ids:
                contract.linked_activity_ids = False
                continue
            if has_task_field:
                domain = [
                    "|",
                    ("task_id", "in", task_ids),
                    "&",
                    ("res_model", "=", "project.task"),
                    ("res_id", "in", task_ids),
                ]
            else:
                domain = [("res_model", "=", "project.task"), ("res_id", "in", task_ids)]
            contract.linked_activity_ids = Activity.search(domain)

    @api.depends(
        "all_task_ids",
        "all_task_ids.name",
        "all_task_ids.parent_id",
        "all_task_ids.stage_id",
        "all_task_ids.service_amount",
        "all_task_ids.service_amount_paid",
        "all_task_ids.service_amount_due",
        "all_task_ids.service_monthly_amount",
        "all_task_ids.service_yearly_amount",
        "all_task_ids.next_service_due",
        "linked_activity_ids",
        "linked_activity_ids.state",
        "linked_activity_ids.summary",
        "linked_activity_ids.date_deadline",
        "linked_activity_ids.user_id",
        "billing_line_ids",
        "invoice_frequency",
        "invoice_value",
        "next_invoice_due",
    )
    def _compute_profile_dashboard_html(self):
        for contract in self:
            contract.profile_data_summary_html = contract._build_profile_data_summary_html()
            contract.task_status_summary_html = contract._build_task_status_summary_html()
            contract.activity_status_summary_html = contract._build_activity_status_summary_html()

    def _format_money(self, amount):
        self.ensure_one()
        currency = self.currency_id or self.env.company.currency_id
        return html_escape(currency.symbol and ("%s %.2f" % (currency.symbol, amount or 0.0)) or ("%.2f" % (amount or 0.0)))

    def _clean_paid_amount(self, paid_amount, amount_total):
        paid_amount = paid_amount or 0.0
        amount_total = amount_total or 0.0
        if paid_amount and amount_total and abs(paid_amount - amount_total) < 0.000001:
            return 0.0
        return paid_amount

    def _task_paid_amount(self, task, amount_total=False):
        amount_total = amount_total if amount_total is not False else (task.service_amount or getattr(task, "amount", 0.0) or 0.0)
        return self._clean_paid_amount(task.service_amount_paid or getattr(task, "amount_paid", 0.0) or 0.0, amount_total)

    def _record_url(self, model, record_id):
        return "/web#id=%s&model=%s&view_type=form" % (record_id, model)

    def _amount_percent(self, value, total):
        total = total or 0.0
        if not total:
            return 0.0
        return max(min((value or 0.0) * 100.0 / total, 100.0), 0.0)

    def _dashboard_bar(self, label, value, total, color="#00a09d"):
        percent = self._amount_percent(value, total)
        return (
            "<div class='o_erp_pc_bar_row'>"
            "<span>%s</span>"
            "<div class='o_erp_pc_bar'><i style='width:%.2f%%;background:%s;'></i></div>"
            "<strong>%s</strong>"
            "</div>"
        ) % (
            html_escape(label or "-"),
            percent,
            html_escape(color),
            self._format_money(value),
        )

    def _get_contract_task_rows(self, contract_line=False):
        tasks = self.all_task_ids
        if contract_line:
            tasks = tasks.filtered(lambda task: task.service_profile_contract_id == contract_line or task.project_id.service_profile_contract_id == contract_line)
        rows = []
        for task in tasks.sorted(lambda rec: (rec.project_id.display_name or "", rec.name or "")):
            amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
            paid = self._task_paid_amount(task, amount)
            due = task.service_amount_due or getattr(task, "amount_due", 0.0) or 0.0
            if not (amount or paid or due):
                continue
            safe_period = task._get_safe_period_value() if hasattr(task, "_get_safe_period_value") else False
            frequency = (
                task.frequency_id.display_name
                if "frequency_id" in task._fields and task.frequency_id
                else dict(task._fields["period"].selection).get(safe_period, safe_period or "-")
                if "period" in task._fields
                else "-"
            )
            linked_contract = task.service_contract_id or task.project_id.service_contract_id or self.env["erp.service.contract"]
            customer = task.partner_id.commercial_partner_id or task.partner_id or task.project_id.partner_id.commercial_partner_id or task.project_id.partner_id
            action_html = "<a href='%s'>Open Task</a>" % self._record_url("project.task", task.id)
            if linked_contract:
                action_html = "<a href='%s'>Open Contract</a> | %s" % (self._record_url("erp.service.contract", linked_contract.id), action_html)
                linked_contract_html = "<a href='%s'>%s</a>" % (self._record_url("erp.service.contract", linked_contract.id), html_escape(linked_contract.display_name or linked_contract.name or "-"))
            else:
                action_html = "Create Contract / Link Existing Contract | %s" % action_html
                linked_contract_html = "<span class='text-warning'>Not Linked</span>"
            rows.append(
                "<tr>"
                "<td><a href='%s'>%s</a></td>"
                "<td>%s</td>"
                "<td>%s</td>"
                "<td>%s</td>"
                "<td>%s</td>"
                "<td class='text-right'>%s</td>"
                "<td class='text-right'>%s</td>"
                "<td class='text-right'>%s</td>"
                "<td>%s</td>"
                "<td>%s</td>"
                "</tr>"
                % (
                    self._record_url("project.task", task.id),
                    html_escape(task.name or "-"),
                    html_escape(task.project_id.display_name or "-"),
                    html_escape(customer.display_name or "-"),
                    html_escape(task.contract_scope_id.display_name or task.service_profile_contract_id.scope_id.display_name or "-"),
                    html_escape(frequency),
                    self._format_money(amount),
                    self._format_money(paid),
                    self._format_money(due),
                    linked_contract_html,
                    action_html,
                )
            )
        return rows

    def _build_profile_data_summary_html(self):
        self.ensure_one()
        total = self.contract_amount or sum(self.all_task_ids.mapped("service_amount")) or 0.0
        paid = self._clean_paid_amount(self.paid_amount or sum(self._task_paid_amount(task) for task in self.all_task_ids), total)
        due = self.due_amount or max(total - paid, 0.0)
        cards = [
            ("Contracts", len(self.contract_ids), "Linked contract buckets"),
            ("Projects", len(self.project_ids), "Associated projects"),
            ("Tasks", len(self.all_task_ids), "All project tasks"),
            ("Activities", len(self.linked_activity_ids), "Task activities"),
        ]
        card_html = "".join(
            "<div class='o_erp_pc_card'><span>%s</span><strong>%s</strong><small>%s</small></div>"
            % (html_escape(title), html_escape(str(value)), html_escape(caption))
            for title, value, caption in cards
        )
        graph_html = (
            self._dashboard_bar("Paid Amount", paid, total, "#00a09d")
            + self._dashboard_bar("Due Amount", due, total, "#d97706")
            + self._dashboard_bar("Open Value", max(total - paid - due, 0.0), total, "#2563eb")
        )
        contract_sections = []
        contract_lines = self.contract_ids or self.env["erp.service.profile.contract"]
        if not contract_lines:
            contract_sections.append("<tr><td colspan='6'>No contracts linked yet.</td></tr>")
        for contract_line in contract_lines:
            task_rows = self._get_contract_task_rows(contract_line)
            if not task_rows:
                continue
            contract_sections.append(
                "<tr class='o_erp_pc_contract_head'>"
                "<td colspan='3'><a href='%s'><strong>%s</strong></a> <span>%s</span></td>"
                "<td class='text-right'><strong>%s</strong></td>"
                "<td class='text-right'><strong>%s</strong></td>"
                "<td class='text-right'><strong>%s</strong></td>"
                "</tr>%s"
                % (
                    self._record_url("erp.service.profile.contract", contract_line.id),
                    html_escape(contract_line.name or "-"),
                    html_escape(contract_line.scope_id.display_name or ""),
                    self._format_money(contract_line.amount_total),
                    self._format_money(contract_line.paid_amount),
                    self._format_money(contract_line.due_amount),
                    "".join(task_rows),
                )
            )
        if not contract_sections:
            contract_sections = ["<tr><td colspan='6'>No task amount lines found.</td></tr>"]
        return (
            "<style>"
            ".o_erp_pc_cards{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 14px;}"
            ".o_erp_pc_card{min-width:150px;padding:13px 16px;background:#17212b;color:#dbe7f0;border:1px solid #314250;border-radius:6px;}"
            ".o_erp_pc_card span{display:block;text-transform:uppercase;font-size:11px;color:#9fb0bf;}"
            ".o_erp_pc_card strong{display:block;font-size:24px;color:#fff;margin:6px 0;}"
            ".o_erp_pc_card small{color:#b7c5d0;}"
            ".o_erp_pc_graphs{max-width:760px;margin:0 0 16px;}"
            ".o_erp_pc_bar_row{display:grid;grid-template-columns:140px 1fr 120px;gap:10px;align-items:center;margin:7px 0;}"
            ".o_erp_pc_bar{height:12px;background:#dfe6ed;border-radius:8px;overflow:hidden;}"
            ".o_erp_pc_bar i{display:block;height:12px;}"
            ".o_erp_pc_contract_head td{background:#eaf2f8;font-weight:600;}"
            "</style>"
            "<div class='o_erp_pc_cards'>%s</div>"
            "<div class='o_erp_pc_graphs'>%s</div>"
            "<h3>Linked Task Contract Amounts</h3>"
            "<div class='table-responsive'><table class='table table-sm table-bordered'>"
            "<thead><tr><th>Task</th><th>Project</th><th>Customer</th><th>Scope</th><th>Billing Frequency</th><th class='text-right'>Cont. Amount</th><th class='text-right'>Paid</th><th class='text-right'>Due</th><th>Linked Contract</th><th>Action</th></tr></thead>"
            "<tbody>%s</tbody></table></div>"
            "</div>"
        ) % (card_html, graph_html, "".join(contract_sections))

    def _build_task_status_summary_html(self):
        self.ensure_one()
        tasks = self.all_task_ids.sorted(lambda task: (task.project_id.display_name or "", task.parent_id.name or "", task.name or ""))
        if not tasks:
            return "<div class='o_form_label'>No tasks linked yet.</div>"
        groups = {}
        for task in tasks:
            groups.setdefault(task.project_id.id or 0, []).append(task)
        sections = []
        for project_id, group_tasks in groups.items():
            project = self.env["project.project"].browse(project_id) if project_id else self.env["project.project"]
            rows = []
            for task in group_tasks:
                status = task.stage_id.name or getattr(task, "state", False) or "No Status"
                priority = "-"
                if "priority" in task._fields:
                    priority = {"0": "Low", "1": "Normal", "2": "High", "3": "Very High"}.get(task.priority, task.priority or "-")
                rows.append(
                    "<tr>"
                    "<td><a href='%s' target='_blank'>%s</a></td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "</tr>" % (
                        self._record_url("project.task", task.id),
                        html_escape(task.name or "-"),
                        html_escape(task.parent_id.name or "-"),
                        html_escape(status),
                        html_escape(task.user_id.name or "-"),
                        html_escape(str(task.next_service_due or "-")),
                        html_escape(priority),
                        html_escape((getattr(task, "remarks", False) or getattr(task, "last_action", False) or "-")),
                    )
                )
            sections.append(
                "<details open='open'><summary>%s (%s task(s))</summary>"
                "<div class='table-responsive'><table class='table table-sm table-hover'>"
                "<thead><tr><th>Task</th><th>Parent Task</th><th>Status</th><th>Assigned User</th><th>Deadline</th><th>Priority</th><th>Remarks</th></tr></thead>"
                "<tbody>%s</tbody></table></div></details>" % (html_escape(project.display_name or "No Project"), len(group_tasks), "".join(rows))
            )
        return "".join(sections)

    def _build_activity_status_summary_html(self):
        self.ensure_one()
        activities = self.linked_activity_ids.sorted(lambda activity: (activity.res_name or "", activity.date_deadline or fields.Date.today(), activity.summary or ""))
        if not activities:
            return "<div class='o_form_label'>No task activities linked yet.</div>"
        groups = {}
        for activity in activities:
            task = activity.task_id if "task_id" in activity._fields and activity.task_id else self.env["project.task"].browse(activity.res_id) if activity.res_model == "project.task" else self.env["project.task"]
            project = task.project_id if task and task.exists() else self.env["project.project"]
            groups.setdefault(project.id or 0, {}).setdefault(task.id or 0, []).append(activity)
        sections = []
        for project_id, task_map in groups.items():
            project = self.env["project.project"].browse(project_id) if project_id else self.env["project.project"]
            task_sections = []
            for task_id, group_activities in task_map.items():
                task = self.env["project.task"].browse(task_id) if task_id else self.env["project.task"]
                rows = []
                task_link = self._record_url("project.task", task.id) if task and task.exists() else False
                for activity in group_activities:
                    status = dict(activity._fields["state"].selection).get(activity.state, activity.state or "No Status")
                    rows.append(
                        "<tr>"
                        "<td>%s</td>"
                        "<td>%s</td>"
                        "<td>%s</td>"
                        "<td>%s</td>"
                        "<td>%s</td>"
                        "</tr>" % (
                            html_escape(activity.summary or "-"),
                            html_escape(status),
                            html_escape(activity.user_id.name or "-"),
                            html_escape(str(activity.date_deadline or "-")),
                            html_escape(getattr(activity, "note", False) or "-"),
                        )
                    )
                task_sections.append(
                    "<details open='open'><summary>%s (%s)</summary>"
                    "<div class='table-responsive'><table class='table table-sm table-hover'>"
                    "<thead><tr><th>Activity</th><th>Status</th><th>User</th><th>Deadline</th><th>Note</th></tr></thead>"
                    "<tbody>%s</tbody></table></div></details>"
                    % (
                        ("<a href='%s' target='_blank'>%s</a>" % (task_link, html_escape(task.name or "-"))) if task_link else html_escape(task.display_name or "No Task"),
                        len(group_activities),
                        "".join(rows),
                    )
                )
            sections.append(
                "<details open='open'><summary><strong>%s</strong></summary>%s</details>"
                % (html_escape(project.display_name or "No Project"), "".join(task_sections))
            )
        return "".join(sections)

    @api.model
    def _map_task_invoice_frequency(self, task):
        if "stagger_type" in task._fields and task.stagger_type:
            freq_map = {
                "monthly": "monthly",
                "quarterly": "quarterly",
                "yearly": "yearly",
                "daily": "monthly",
                "stagger_1": "stagger_1",
                "stagger_2": "stagger_2",
                "stagger_3": "stagger_3",
            }
            mapped = freq_map.get(task.stagger_type)
            if mapped:
                return mapped
        scope = task.contract_scope_id if "contract_scope_id" in task._fields else False
        if scope and scope.default_invoice_frequency:
            return scope.default_invoice_frequency
        raw = ""
        if "period" in task._fields and hasattr(task, "_get_safe_period_value"):
            raw = task._get_safe_period_value()
        elif "frequency_id" in task._fields and task.frequency_id:
            raw = task.frequency_id.display_name or ""
        stagger_from_label = self._stagger_key_from_label(raw)
        if stagger_from_label:
            return stagger_from_label
        token = (raw or "").strip().lower().replace(" ", "_").replace("-", "_")
        mapping = {
            "month": "monthly",
            "monthly": "monthly",
            "quarter": "quarterly",
            "quarterly": "quarterly",
            "half_year": "half_yearly",
            "half_yearly": "half_yearly",
            "halfyearly": "half_yearly",
            "year": "yearly",
            "yearly": "yearly",
            "one_time": "one_time",
            "onetime": "one_time",
            "once": "one_time",
        }
        # Unmapped / empty → monthly (not one_time) so create defaults are not sticky gravity
        return mapping.get(token, "monthly")

    @api.model
    def _stagger_key_from_label(self, label):
        """Parse 'Stagger 1 (Jan)' / 'stagger_2' style labels → stagger_1/2/3."""
        text = (label or "").strip().lower()
        if not text:
            return False
        if "stagger 1" in text or text in ("stagger_1", "s1"):
            return "stagger_1"
        if "stagger 2" in text or text in ("stagger_2", "s2"):
            return "stagger_2"
        if "stagger 3" in text or text in ("stagger_3", "s3"):
            return "stagger_3"
        return False

    @api.model
    def _resolve_stagger_from_task_history(self, task):
        """Best Stagger for a task: Repeat (frequency_id) → stagger_type → VAT activity."""
        if not task:
            return False
        # 1) Repeat / frequency_id (historical VAT stagger on task form)
        if "frequency_id" in task._fields and task.frequency_id:
            key = self._stagger_key_from_label(
                task.frequency_id.display_name or task.frequency_id.name
            )
            if key:
                return key
        # 2) Serv Freq / Stagger field
        if "stagger_type" in task._fields and task.stagger_type in TASK_VAT_STAGGER_VALUES:
            return task.stagger_type
        # 3) Recent VAT Returns / activity stagger
        Activity = self.env["mail.activity"].sudo()
        domain = [
            "|",
            ("task_id", "=", task.id),
            "&", ("res_model", "=", "project.task"), ("res_id", "=", task.id),
        ]
        if "erp_task_id" in Activity._fields:
            domain = ["|", ("erp_task_id", "=", task.id)] + domain
        activities = Activity.search(domain, order="date_deadline desc, write_date desc", limit=40)
        for activity in activities:
            for field_name in ("erp_vat_stagger", "cpabooks_activity_stagger_type"):
                if field_name not in activity._fields:
                    continue
                value = activity[field_name]
                if value in TASK_VAT_STAGGER_VALUES:
                    return value
            # Derive from due-date month (VAT Returns mapping)
            if not activity.date_deadline:
                continue
            is_vat = False
            if "erp_vat_is_filing" in activity._fields and activity.erp_vat_is_filing:
                is_vat = True
            elif "vat" in ((activity.summary or "") + (task.name or "")).lower():
                is_vat = True
            if not is_vat:
                continue
            month = fields.Date.to_date(activity.date_deadline).month
            vat_due_map = {
                1: "stagger_2", 2: "stagger_3", 3: "stagger_1",
                4: "stagger_2", 5: "stagger_3", 6: "stagger_1",
                7: "stagger_2", 8: "stagger_3", 9: "stagger_1",
                10: "stagger_2", 11: "stagger_3", 12: "stagger_1",
            }
            if month in vat_due_map:
                return vat_due_map[month]
        return False

    def _tasks_for_stagger_reset(self):
        """Tasks linked to this CPT (prefer VAT Filing scope)."""
        self.ensure_one()
        tasks = self.env["project.task"]
        if "all_task_ids" in self._fields and self.all_task_ids:
            tasks |= self.all_task_ids
        if self.primary_task_id:
            tasks |= self.primary_task_id
        if "task_ids" in self._fields and self.task_ids:
            tasks |= self.task_ids
        tasks |= self.env["project.task"].search([("service_contract_id", "=", self.id)])
        tasks = tasks.exists()
        vat_tasks = tasks.filtered(
            lambda t: t.contract_scope_id
            and "vat filing" in ((t.contract_scope_id.name or "").strip().lower())
        )
        return vat_tasks or tasks

    def _resolve_stagger_for_quarterly_contract(self):
        """Pick one stagger_1/2/3 for a quarterly CPT from linked task history."""
        self.ensure_one()
        votes = []
        for task in self._tasks_for_stagger_reset():
            key = self._resolve_stagger_from_task_history(task)
            if key:
                votes.append(key)
        if not votes:
            return False
        # Majority; ties keep first seen (VAT Filing order)
        counts = {k: votes.count(k) for k in set(votes)}
        best = max(counts.values())
        for key in votes:
            if counts[key] == best:
                return key
        return votes[0]

    def _reset_quarterly_invoice_frequency_to_stagger(self):
        """Rewrite CPT invoice_frequency quarterly → stagger_1/2/3 from task/VAT history.

        Also aligns task.stagger_type. Returns (updated_contracts, skipped).
        """
        updated = self.env["erp.service.contract"]
        skipped = self.env["erp.service.contract"]
        Task = self.env["project.task"]
        for contract in self:
            if contract.invoice_frequency != "quarterly":
                skipped |= contract
                continue
            stagger = contract._resolve_stagger_for_quarterly_contract()
            if not stagger:
                skipped |= contract
                _logger.info(
                    "CPABooks CPT %s: quarterly left unchanged (no stagger clue)",
                    contract.display_name,
                )
                continue
            contract.with_context(
                skip_budget_income_sync=True,
                skip_erp_service_rollup=True,
                skip_profile_link_sync=True,
                skip_scope_frequency_sync=True,
            ).write({"invoice_frequency": stagger})
            tasks = contract._tasks_for_stagger_reset()
            for task in tasks:
                vals = {}
                if "stagger_type" in task._fields and task.stagger_type != stagger:
                    vals["stagger_type"] = stagger
                # Cont. Amount = period invoice → re-split monthly/quarterly/yearly
                cont = getattr(task, "service_amount", 0.0) or 0.0
                if cont and hasattr(task, "_task_period_amounts_from_invoice_amount"):
                    vals.update(task._task_period_amounts_from_invoice_amount(cont, stagger))
                if vals:
                    task.with_context(
                        skip_budget_income_sync=True,
                        skip_scope_frequency_sync=True,
                        skip_activity_stagger_to_task=True,
                        skip_task_period_amount_sync=True,
                    ).write(vals)
            updated |= contract
            _logger.info(
                "CPABooks CPT %s: quarterly → %s",
                contract.display_name,
                stagger,
            )
        # Refresh budget month placement for affected tasks
        if updated and "mis.budget" in self.env:
            tasks = Task.search([("service_contract_id", "in", updated.ids)])
            Budget = self.env["mis.budget"]
            if tasks and hasattr(Budget, "_erp_sync_income_lines_for_tasks"):
                try:
                    Budget._erp_sync_income_lines_for_tasks(tasks)
                except Exception:
                    _logger.exception(
                        "CPABooks: budget sync after quarterly→stagger reset failed"
                    )
        return updated, skipped

    @api.model
    def cron_reset_quarterly_invoice_frequency_to_stagger(self):
        """Upgrade/cron entry: all active quarterly CPT → stagger when clues exist."""
        contracts = self.search([("invoice_frequency", "=", "quarterly")])
        updated, skipped = contracts._reset_quarterly_invoice_frequency_to_stagger()
        return {
            "updated": len(updated),
            "skipped": len(skipped),
            "updated_ids": updated.ids,
            "skipped_ids": skipped.ids,
        }

    @api.model
    def _retainers_from_invoice_frequency(self, frequency):
        if not frequency:
            return False
        # Per Stagger → Retainers Quarterly (retainers has no stagger options).
        frequency = self._normalize_billing_frequency(frequency)
        if frequency in dict(self._fields["retainers"].selection):
            return frequency
        return False

    @api.model
    def _default_retainers_from_scope(self, scope=False):
        return self._retainers_from_invoice_frequency(self._default_invoice_frequency_from_scope(scope))

    @api.model
    def _default_invoice_frequency_from_scope(self, scope=False):
        scope = scope if scope and getattr(scope, "id", False) else self.env["erp.service.contract.scope"]
        # Prefer full Inv. Frequency on Scope Policy (same list as Task / CPT)
        if scope and scope.default_invoice_frequency:
            return scope.default_invoice_frequency
        if scope and scope.default_task_period:
            return scope._invoice_frequency_from_task_period(scope.default_task_period)
        if scope and hasattr(scope, "_frequency_defaults_from_name"):
            defaults = scope._frequency_defaults_from_name(scope.name)
            if defaults.get("default_invoice_frequency"):
                return defaults["default_invoice_frequency"]
            if defaults.get("default_task_period"):
                return scope._invoice_frequency_from_task_period(defaults["default_task_period"])
        return "monthly"

    @api.model
    def _task_frequency_display(self, task):
        if "frequency_id" in task._fields and task.frequency_id:
            return task.frequency_id.display_name or False
        if "period" in task._fields and hasattr(task, "_get_safe_period_value"):
            safe_period = task._get_safe_period_value()
            return dict(task._fields["period"].selection).get(safe_period, safe_period)
        return False

    @api.model
    def _get_frequency_term_months(self, frequency):
        """Inv. Frequency period in months. Quarterly is 3 — never a calendar year."""
        freq = self._normalize_billing_frequency(frequency)
        return {
            "monthly": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 1,
        }.get(freq or "yearly", 12)

    def _get_contract_term_months(self, frequency, scope=False):
        return self._get_frequency_term_months(frequency)

    @api.model
    def _get_contract_term_delta(self, frequency, scope=False):
        freq = self._normalize_billing_frequency(frequency)
        # Inv. Frequency always drives the term (start → end = months − 1 day).
        # Do not use AMC/scope year when Per is Monthly / Quarterly / 4m / Half / Yearly.
        if freq in ("monthly", "quarterly", "quarterly_4m", "half_yearly", "yearly", "one_time"):
            return relativedelta(months=self._get_frequency_term_months(freq))
        scope = scope if scope and getattr(scope, "id", False) else self.env["erp.service.contract.scope"]
        if scope and getattr(scope, "contract_term_value", 0):
            value = max(int(scope.contract_term_value or 0), 1)
            unit = scope.contract_term_unit or "years"
            if unit == "days":
                return relativedelta(days=value)
            if unit == "months":
                return relativedelta(months=value)
            return relativedelta(years=value)
        return relativedelta(months=self._get_frequency_term_months(freq or "yearly"))

    @api.model
    def _one_year_end(self, start_date):
        """Inclusive 1-year term: day before the next-year anniversary (365 days)."""
        if not start_date:
            return False
        start_date = fields.Date.to_date(start_date)
        return start_date + relativedelta(years=1) + relativedelta(days=-1)

    @api.model
    def _normalize_term_end(self, start_date, end_date):
        """If end is the anniversary (start + 1 year), snap to the day before."""
        if not start_date or not end_date:
            return end_date
        start_date = fields.Date.to_date(start_date)
        end_date = fields.Date.to_date(end_date)
        anniversary = start_date + relativedelta(years=1)
        if end_date == anniversary:
            return anniversary + relativedelta(days=-1)
        return end_date

    @api.model
    def _get_contract_end_date(self, start_date, frequency, scope=False):
        if not start_date:
            return False
        start_date = fields.Date.to_date(start_date)
        return start_date + self._get_contract_term_delta(frequency, scope) + relativedelta(days=-1)

    @api.model
    def _get_contract_renewal_date(self, start_date, frequency, scope=False):
        if not start_date:
            return False
        end_date = self._get_contract_end_date(start_date, frequency, scope)
        return end_date + relativedelta(days=-1) if end_date else False

    @api.model
    def _roll_forward_auto_renew_dates(self, start_date, frequency, scope=False, today=False):
        if not start_date:
            return False, False, False
        start_date = fields.Date.to_date(start_date)
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        end_date = self._get_contract_end_date(start_date, frequency, scope)
        renewal_date = self._get_contract_renewal_date(start_date, frequency, scope)
        if frequency == "one_time":
            return start_date, end_date, renewal_date
        guard = 0
        while end_date and end_date < today and guard < 240:
            start_date = renewal_date
            end_date = self._get_contract_end_date(start_date, frequency, scope)
            renewal_date = self._get_contract_renewal_date(start_date, frequency, scope)
            guard += 1
        return start_date, end_date, renewal_date

    @api.model
    def _apply_contract_date_defaults(self, vals):
        current = self if len(self) == 1 else self.browse()
        start_date = vals.get("contract_start_date") or vals.get("contract_initiated_date")
        scope = self.env["erp.service.contract.scope"].browse(vals["contract_scope_id"]) if vals.get("contract_scope_id") else self.env["erp.service.contract.scope"]
        if vals.get("contract_scope_id"):
            # Never wipe a saved Inv. Frequency (e.g. Yearly → Monthly) just because
            # contract_scope_id is in vals (task/scope sync often writes scope alone).
            if "invoice_frequency" not in vals:
                existing_freq = current.invoice_frequency if current else False
                if not existing_freq:
                    vals["invoice_frequency"] = self._default_invoice_frequency_from_scope(scope)
            if "retainers" not in vals:
                vals["retainers"] = self._retainers_from_invoice_frequency(
                    vals.get("invoice_frequency")
                    or (current.invoice_frequency if current else False)
                    or self._default_invoice_frequency_from_scope(scope)
                )
        frequency = vals.get("invoice_frequency") or (current.invoice_frequency if current else False) or self._default_invoice_frequency_from_scope(scope)
        # Only fill Inv. Frequency when none is saved yet. Re-writing the same value on
        # every save made it look changed and rebuilt the whole Forecast (task Done ~30-40s).
        if "invoice_frequency" not in vals and not (self and all(self.mapped("invoice_frequency"))):
            vals["invoice_frequency"] = frequency
        if "retainers" not in vals:
            retainers = self._retainers_from_invoice_frequency(frequency)
            if retainers:
                vals.setdefault("retainers", retainers)
        renewal_type = vals.get("renewal_type") or "auto"
        if self._scope_disables_auto_renew(scope):
            renewal_type = "manual"
            vals["renewal_type"] = "manual"
        if start_date:
            start_date = fields.Date.to_date(start_date)
            vals.setdefault("contract_initiated_date", start_date)
            vals.setdefault("contract_start_date", start_date)
        if start_date:
            current_start, current_end, current_renewal = self._roll_forward_auto_renew_dates(start_date, frequency, scope) if renewal_type == "auto" else (
                start_date,
                self._get_contract_end_date(start_date, frequency, scope),
                self._get_contract_renewal_date(start_date, frequency, scope),
            )
            vals.setdefault("contract_start_date", current_start)
            if vals.get("contract_start_date") and "contract_expiry_date" not in vals:
                sync_start = fields.Date.to_date(vals["contract_start_date"])
                vals["contract_expiry_date"] = self._get_contract_end_date(sync_start, frequency, scope)
                if vals.get("contract_status") == "done" or frequency == "one_time":
                    vals["renewal_date"] = False
                elif "renewal_date" not in vals:
                    vals["renewal_date"] = self._get_contract_renewal_date(sync_start, frequency, scope)
            else:
                vals.setdefault("contract_expiry_date", current_end)
                if "renewal_date" not in vals:
                    vals["renewal_date"] = current_renewal
        elif renewal_type == "auto" and "renewal_date" not in vals:
            contract_end = fields.Date.to_date(vals.get("contract_expiry_date") or (current.contract_expiry_date if current else False)) if (vals.get("contract_expiry_date") or (current.contract_expiry_date if current else False)) else False
            vals["renewal_date"] = contract_end + relativedelta(days=-1) if contract_end else False
        if vals.get("contract_status") == "done":
            vals["renewal_date"] = False
        effective_start_date = fields.Date.to_date(vals.get("contract_start_date") or start_date) if (vals.get("contract_start_date") or start_date) else False
        if start_date and not vals.get("invoicing_date"):
            vals["invoicing_date"] = effective_start_date
        if start_date and not vals.get("invoicing_day"):
            vals["invoicing_day"] = str(effective_start_date.day)
        if not vals.get("invoice_start_date") and (effective_start_date or not current):
            vals["invoice_start_date"] = effective_start_date or fields.Date.context_today(self)
        current_repeat = current.contract_order_repeat_count if current else 0
        if (
            vals.get("invoice_frequency")
            or vals.get("contract_start_date")
            or vals.get("contract_expiry_date")
            or vals.get("invoice_start_date")
            or (not vals.get("contract_order_repeat_count") and not current_repeat)
        ):
            repeat_start_date = (
                vals.get("invoice_start_date")
                if "invoice_start_date" in vals
                else effective_start_date or (current.contract_start_date if current else False)
            )
            vals["contract_order_repeat_count"] = self._get_repeat_count_from_dates(
                repeat_start_date,
                vals.get("contract_expiry_date") or (current.contract_expiry_date if current else False),
                frequency,
            )
        # Cont. ending drives Due date (end = start + 1y − 1d). Keep an explicit Due write if both sent.
        if "contract_expiry_date" in vals and "contract_due_date" not in vals:
            vals["contract_due_date"] = vals.get("contract_expiry_date") or False
        return vals

    @api.model
    def _get_repeat_count_from_dates(self, start_date, end_date, frequency):
        start_date = fields.Date.to_date(start_date) if start_date else False
        end_date = fields.Date.to_date(end_date) if end_date else False
        frequency = self._normalize_billing_frequency(frequency)
        if not start_date or not end_date:
            return {"monthly": 12, "quarterly": 4, "quarterly_4m": 3, "half_yearly": 2, "yearly": 1, "one_time": 1}.get(frequency or "yearly", 1)
        if end_date < start_date:
            return 1
        if frequency == "one_time":
            return 1
        interval_months = {"monthly": 1, "quarterly": 3, "quarterly_4m": 4, "half_yearly": 6, "yearly": 12}.get(frequency or "yearly", 12)
        cursor = start_date
        count = 0
        while cursor <= end_date:
            count += 1
            cursor = cursor + relativedelta(months=interval_months)
        return max(count, 1)

    @api.model
    def _get_or_create_task_scope_contract_scope(self, task):
        scope = task.contract_scope_id if "contract_scope_id" in task._fields and task.contract_scope_id else False
        if scope:
            return scope
        task_scope = task.scope_id if "scope_id" in task._fields and task.scope_id else False
        scope_name = (task_scope.display_name or "").strip() if task_scope else ""
        if not scope_name:
            return self.env["erp.service.contract.scope"]
        contract_scope = self.env["erp.service.contract.scope"].search([("name", "=", scope_name)], limit=1)
        if not contract_scope:
            contract_scope = self.env["erp.service.contract.scope"].create({"name": scope_name})
        return contract_scope

    @api.model
    def _task_has_contract_values(self, task):
        amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
        return bool(amount)

    @api.model
    def _prepare_contract_vals_from_task(self, task):
        partner = task.partner_id.commercial_partner_id or task.partner_id or task.project_id.partner_id.commercial_partner_id or task.project_id.partner_id
        amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
        paid = task.service_amount_paid or getattr(task, "amount_paid", 0.0) or 0.0
        due = task.service_amount_due or getattr(task, "amount_due", 0.0) or max(amount - paid, 0.0)
        scope = self._get_or_create_task_scope_contract_scope(task)
        base_date = task.date_start or (task.create_date.date() if task.create_date else False) or task.date_deadline or task.next_billing_date or fields.Date.context_today(self)
        task_group = task.customer_group_id if "customer_group_id" in task._fields else self.env["res.partner.category"]
        group_name = (
            (task.customer_group_name if "customer_group_name" in task._fields else False)
            or task_group.name
            or self._default_customer_group_from_sources(
            partner=partner,
            project=task.project_id,
            crm=task.crm_id if "crm_id" in task._fields and task.crm_id else task.project_id.crm_id if task.project_id and "crm_id" in task.project_id._fields and task.project_id.crm_id else False,
            )
        )
        group = task_group or (self._find_or_create_customer_group(group_name) if group_name else self.env["res.partner.category"])
        state_name = task.stage_id.name if task.stage_id else (getattr(task, "state", False) or "")
        state_token = (state_name or "").strip().lower()
        if state_token in ("done", "closed", "completed") or state_token.endswith("done"):
            contract_status = "done"
        elif "hold" in state_token:
            contract_status = "hold"
        elif "progress" in state_token or state_token in ("working", "active", "on going", "on_going"):
            contract_status = "in_progress"
        else:
            contract_status = "draft"
        renewal_type = "manual" if self._scope_disables_auto_renew(scope) else "auto"
        return {
            "customer_id": partner.id if partner else False,
            "customer_group_name": group_name,
            "customer_group_id": group.id if group else False,
            "source_project_id": task.project_id.id if task.project_id else False,
            "crm_lead_id": task.crm_id.id if "crm_id" in task._fields and task.crm_id else (task.project_id.crm_id.id if task.project_id and "crm_id" in task.project_id._fields and task.project_id.crm_id else False),
            "contract_scope_id": scope.id if scope else False,
            "stage_id": task.stage_id.id if task.stage_id else False,
            "contract_start_date": base_date,
            "contract_initiated_date": base_date,
            "contract_expiry_date": self._get_contract_end_date(base_date, self._map_task_invoice_frequency(task), scope),
            "renewal_date": False if contract_status == "done" else self._get_contract_renewal_date(base_date, self._map_task_invoice_frequency(task), scope),
            "renewal_type": renewal_type,
            "contract_amount": amount,
            "paid_amount": paid,
            "due_amount": due,
            "invoice_frequency": self._map_task_invoice_frequency(task),
            "retainers": self._default_retainers_from_scope(scope),
            "invoice_value": amount,
            "next_invoice_due": task.next_billing_date or getattr(task, "next_service_due", False) or task.date_deadline or False,
            "invoicing_date": task.next_billing_date or getattr(task, "next_service_due", False) or base_date,
            "invoice_start_date": base_date,
            "contract_order_repeat_count": self._get_repeat_count_from_dates(
                base_date,
                self._get_contract_end_date(base_date, self._map_task_invoice_frequency(task), scope),
                self._map_task_invoice_frequency(task),
            ),
            "assigned_user_id": task.user_id.id if task.user_id else False,
            "company_id": task.company_id.id if task.company_id else self.env.company.id,
            "active": bool(getattr(task, "active", True)),
            "contract_status": contract_status,
            "remarks": getattr(task, "remarks", False) or getattr(task, "last_action", False) or False,
        }

    @api.model
    def _find_matching_contract_from_task_vals(self, vals):
        domain = [
            ("customer_id", "=", vals.get("customer_id")),
            ("company_id", "=", vals.get("company_id")),
            ("invoice_frequency", "=", vals.get("invoice_frequency")),
            ("contract_scope_id", "=", vals.get("contract_scope_id")),
        ]
        if vals.get("source_project_id"):
            domain.append(("source_project_id", "=", vals["source_project_id"]))
        candidates = self.with_context(active_test=False).search(domain)
        target_amount = vals.get("contract_amount") or 0.0
        for candidate in candidates:
            if abs((candidate.contract_amount or 0.0) - target_amount) <= 0.0001:
                return candidate
        return self.env["erp.service.contract"]

    @api.model
    def _has_contract_overlap(self, contract, vals):
        start_date = fields.Date.to_date(vals.get("contract_start_date")) if vals.get("contract_start_date") else False
        end_date = fields.Date.to_date(vals.get("contract_expiry_date")) if vals.get("contract_expiry_date") else False
        if not start_date or not end_date:
            return False
        contract_start = contract.contract_start_date or contract.contract_initiated_date
        contract_end = contract.contract_expiry_date
        if not contract_start or not contract_end:
            return False
        return contract_start <= end_date and contract_end >= start_date

    @api.model
    def _sync_contracts_from_tasks(self, tasks, match_existing=True):
        """Sync project tasks to CPT records.

        When ``match_existing`` is True (bulk / auto sync), tasks may be linked to an existing
        CPT that matches customer, scope, project, billing frequency, amount, and date window.

        When False (explicit "CPT - Create" from a task, wizard single-task mode, CRM flow),
        only a task that already has ``service_contract_id`` is merged into that CPT; otherwise
        a new CPT is always created so each task stays independent.
        """
        tasks = tasks.with_context(active_test=False).filtered(lambda task: self._task_has_contract_values(task))
        if not tasks:
            raise UserError(_("Select task(s) with contract value to create CPT."))
        created_count = 0
        linked_existing_count = 0
        skipped_count = 0
        touched_contracts = self.env["erp.service.contract"]
        for task in tasks:
            vals = self._prepare_contract_vals_from_task(task)
            contract = task.service_contract_id
            if not contract and match_existing:
                contract = self._find_matching_contract_from_task_vals(vals)
                if not contract and vals.get("customer_id") and vals.get("contract_scope_id"):
                    overlap_domain = [
                        ("customer_id", "=", vals.get("customer_id")),
                        ("contract_scope_id", "=", vals.get("contract_scope_id")),
                        ("company_id", "=", vals.get("company_id")),
                        ("contract_status", "not in", ("cancelled", "inactive")),
                    ]
                    if vals.get("source_project_id"):
                        overlap_domain.append(("source_project_id", "=", vals.get("source_project_id")))
                    overlap_candidates = self.with_context(active_test=False).search(overlap_domain)
                    contract = overlap_candidates.filtered(lambda rec: self._has_contract_overlap(rec, vals))[:1]
            if contract:
                touched_contracts |= contract
                if task.service_contract_id != contract:
                    task.write({"service_contract_id": contract.id})
                    linked_existing_count += 1
                else:
                    skipped_count += 1
                update_vals = {}
                if not contract.source_project_id and task.project_id:
                    update_vals["source_project_id"] = task.project_id.id
                if not contract.customer_id and vals.get("customer_id"):
                    update_vals["customer_id"] = vals["customer_id"]
                if not contract.crm_lead_id and vals.get("crm_lead_id"):
                    update_vals["crm_lead_id"] = vals["crm_lead_id"]
                if vals.get("customer_group_name") and contract.customer_group_name != vals["customer_group_name"]:
                    update_vals["customer_group_name"] = vals["customer_group_name"]
                if vals.get("customer_group_id") and contract.customer_group_id.id != vals["customer_group_id"]:
                    update_vals["customer_group_id"] = vals["customer_group_id"]
                if not contract.contract_scope_id and vals.get("contract_scope_id"):
                    update_vals["contract_scope_id"] = vals["contract_scope_id"]
                if not contract.invoice_frequency and vals.get("invoice_frequency"):
                    update_vals["invoice_frequency"] = vals["invoice_frequency"]
                if not contract.contract_start_date and vals.get("contract_start_date"):
                    update_vals["contract_start_date"] = vals["contract_start_date"]
                if not contract.contract_initiated_date and vals.get("contract_initiated_date"):
                    update_vals["contract_initiated_date"] = vals["contract_initiated_date"]
                if not contract.contract_expiry_date and vals.get("contract_expiry_date"):
                    update_vals["contract_expiry_date"] = vals["contract_expiry_date"]
                if not contract.renewal_date and vals.get("renewal_date"):
                    update_vals["renewal_date"] = vals["renewal_date"]
                if not contract.invoicing_date and vals.get("invoicing_date"):
                    update_vals["invoicing_date"] = vals["invoicing_date"]
                if not contract.invoice_start_date and vals.get("invoice_start_date"):
                    update_vals["invoice_start_date"] = vals["invoice_start_date"]
                if not contract.contract_order_repeat_count and vals.get("contract_order_repeat_count"):
                    update_vals["contract_order_repeat_count"] = vals["contract_order_repeat_count"]
                if update_vals:
                    contract.write(update_vals)
                continue
            vals = self._apply_contract_date_defaults(vals)
            contract = self.create(dict(vals, name=self._next_project_center_reference(vals.get("contract_start_date"))))
            task.write({"service_contract_id": contract.id})
            touched_contracts |= contract
            created_count += 1
        summary = _("Auto-created %s contracts, linked %s tasks to existing contracts, and skipped %s already-covered task(s).") % (created_count, linked_existing_count, skipped_count)
        _logger.info("ERP Services task-to-contract sync completed: created=%s linked_existing=%s skipped=%s", created_count, linked_existing_count, skipped_count)
        for contract in touched_contracts:
            contract.message_post(body=summary)
        return created_count, linked_existing_count, touched_contracts, summary

    @api.model
    def action_sync_contracts_from_tasks_global(self):
        tasks = self.env["project.task"].with_context(active_test=False).search(
            [("service_amount", ">", 0)]
        )
        _created_count, _linked_existing_count, _touched_contracts, summary = self._sync_contracts_from_tasks(tasks)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Task Contract Sync"),
                "message": summary,
                "sticky": False,
                "type": "success",
            },
        }

    @api.model
    def action_roll_forward_auto_renew_contract_dates_global(self):
        contracts = self.with_context(active_test=False).search([("renewal_type", "=", "auto")])
        updated_count = 0
        for contract in contracts:
            missing_date_fields = [
                field for field in ("contract_start_date", "contract_expiry_date", "renewal_date")
                if not contract[field]
            ]
            if not missing_date_fields:
                continue
            original_start = contract.contract_initiated_date or contract.contract_start_date
            if not original_start:
                continue
            vals = contract._apply_contract_date_defaults({
                "contract_initiated_date": original_start,
                "contract_start_date": original_start,
                "invoice_frequency": contract.invoice_frequency,
                "contract_scope_id": contract.contract_scope_id.id,
                "renewal_type": contract.renewal_type or "auto",
            })
            update_vals = {"contract_initiated_date": vals.get("contract_initiated_date")}
            for field in missing_date_fields:
                update_vals[field] = vals.get(field)
            if not contract.invoicing_date and vals.get("invoicing_date"):
                update_vals["invoicing_date"] = vals.get("invoicing_date")
            if not contract.invoice_start_date and vals.get("invoice_start_date"):
                update_vals["invoice_start_date"] = vals.get("invoice_start_date")
            if not contract.invoicing_day and vals.get("invoicing_day"):
                update_vals["invoicing_day"] = vals.get("invoicing_day")
            update_vals = {key: value for key, value in update_vals.items() if value}
            if update_vals:
                contract.with_context(skip_profile_link_sync=True).write(update_vals)
                updated_count += 1
        return updated_count

    @api.model
    def action_open_contract_register_with_sync(self):
        self.action_sync_contracts_from_tasks_global()
        self.action_roll_forward_auto_renew_contract_dates_global()
        action = self.env.ref("co_erp_tally.erp_service_contract_register_action").read()[0]
        return action

    @api.model
    def action_open_contract_register(self):
        return self.env.ref("co_erp_tally.erp_service_contract_register_action").read()[0]

    @api.model
    def action_open_global_billing_wizard(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT - Global Billing"),
            "res_model": "erp.service.global.billing.wizard",
            "view_mode": "form",
            "target": "new",
        }

    @api.depends(
        "task_ids",
        "task_ids.name",
        "task_ids.stage_id",
        "project_ids.task_ids",
        "project_ids.task_ids.name",
        "project_ids.task_ids.stage_id",
        "source_project_id.task_ids",
        "source_project_id.task_ids.name",
        "source_project_id.task_ids.stage_id",
    )
    def _compute_primary_task_fields(self):
        for contract in self:
            task = contract.all_task_ids[:1]
            contract.primary_task_id = task
            contract.primary_task_name = task.name if task else False
            contract.primary_task_state = task.stage_id.name if task and task.stage_id else False
            contract.primary_task_frequency = self._task_frequency_display(task) if task else False

    def _primary_task_for_serv_freq_stagger(self):
        self.ensure_one()
        if self.primary_task_id:
            return self.primary_task_id
        return self.all_task_ids[:1]

    @api.depends(
        "primary_task_id",
        "primary_task_id.stagger_type",
        "all_task_ids",
        "all_task_ids.stagger_type",
    )
    def _compute_serv_freq_stagger(self):
        for contract in self:
            task = contract._primary_task_for_serv_freq_stagger()
            contract.serv_freq_stagger = (
                task.stagger_type
                if task and "stagger_type" in task._fields
                else False
            )

    def _inverse_serv_freq_stagger(self):
        for contract in self:
            task = contract._primary_task_for_serv_freq_stagger()
            if task and "stagger_type" in task._fields:
                task.write({"stagger_type": contract.serv_freq_stagger})

    def _inverse_primary_task_id(self):
        for contract in self:
            task = contract.primary_task_id
            if not task:
                continue
            vals = {"service_contract_id": contract.id}
            if task.project_id:
                project = task.project_id
                if project.service_contract_id != contract:
                    project.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({"service_contract_id": contract.id})
                if contract.customer_id and task.partner_id != contract.customer_id:
                    vals["partner_id"] = contract.customer_id.id
            task.with_context(skip_erp_service_rollup=True).write(vals)

    def _inverse_primary_task_name(self):
        for contract in self:
            task = contract.all_task_ids[:1]
            if task and contract.primary_task_name != task.name:
                task.write({"name": contract.primary_task_name or _("Service Task")})

    @api.depends("contract_expiry_date")
    def _compute_expiry_in_days(self):
        today = fields.Date.context_today(self)
        for contract in self:
            if contract.contract_expiry_date:
                contract.expiry_in_days = (contract.contract_expiry_date - today).days
                contract.is_expiring_soon = contract.expiry_in_days <= 30
                contract.is_expiring_60 = contract.expiry_in_days <= 60
            else:
                contract.expiry_in_days = 0
                contract.is_expiring_soon = False
                contract.is_expiring_60 = False

    @api.depends("next_invoice_due")
    def _compute_overdue_invoice(self):
        today = fields.Date.context_today(self)
        for contract in self:
            contract.overdue_invoice = bool(contract.next_invoice_due and contract.next_invoice_due < today and contract.contract_status not in ("done", "cancelled", "inactive"))

    @api.depends("contract_status", "renewal_date")
    def _compute_renewal_display(self):
        for contract in self:
            if contract.contract_status == "done":
                contract.renewal_display = _("Completed")
            else:
                contract.renewal_display = fields.Date.to_string(contract.renewal_date) if contract.renewal_date else False

    @api.depends("yearly_amount", "contract_amount", "invoice_frequency")
    def _compute_cont_value(self):
        for contract in self:
            contract.cont_value = contract.yearly_amount or contract.contract_amount or 0.0

    @api.model
    def _frequency_month_count(self, frequency):
        frequency = self._normalize_billing_frequency(frequency)
        return {
            "monthly": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 1,
        }.get(frequency or "monthly", 1)

    @api.model
    def _financial_amounts_from_contract_amount(self, amount, frequency):
        """Derive period amounts from per-invoice Cont. Amount for the selected frequency.

        Cont. Amount = invoice for that Per:
          Monthly 1250 → monthly 1250, quarterly 3750, yearly 15000
          Quarterly/Stagger 1250 → monthly 416.67, quarterly 1250, yearly 5000
          Yearly 1250 → monthly 104.17, quarterly 312.50, yearly 1250
        """
        amount = amount or 0.0
        effective_frequency = "yearly" if frequency == "one_time" else (frequency or "yearly")
        # Stagger bills like Quarterly (every 3 months)
        months = self._frequency_month_count(effective_frequency)
        monthly_amount = amount / months if months else amount
        yearly_amount = monthly_amount * 12.0
        return {
            "monthly_amount": monthly_amount,
            "quarterly_amount": monthly_amount * 3.0,
            "half_yearly_amount": monthly_amount * 6.0,
            "yearly_amount": yearly_amount,
            "invoice_value": amount,
        }

    @api.depends("contract_ids", "project_ids", "project_ids.task_ids", "task_ids", "invoice_ids", "billing_line_ids")
    def _compute_counts(self):
        for contract in self:
            contract.contract_count = len(contract.contract_ids)
            contract.project_count = len((contract.project_ids | contract.source_project_id).filtered(lambda rec: rec))
            contract.task_count = len(contract.all_task_ids)
            contract.invoice_count = len(contract.invoice_ids)
            contract.billing_line_count = len(contract.billing_line_ids)

    @api.depends("task_ids", "task_ids.planned_hours", "task_ids.activity_ids", "project_ids.task_ids", "project_ids.task_ids.planned_hours", "project_ids.task_ids.activity_ids")
    def _compute_activity_metrics(self):
        has_effective_hours = "effective_hours" in self.env["project.task"]._fields
        for contract in self:
            contract_activities = self.env["mail.activity"].search_count([("res_model", "=", "erp.service.contract"), ("res_id", "=", contract.id)])
            task_activities = sum(len(task.activity_ids) for task in contract.all_task_ids)
            contract.activity_count = contract_activities + task_activities
            contract.activity_estimated_hours = sum(contract.all_task_ids.mapped("planned_hours"))
            contract.activity_actual_hours = sum(contract.all_task_ids.mapped("effective_hours")) if has_effective_hours else 0.0

    @api.depends("billing_line_ids.invoice_due_date", "billing_line_ids.invoice_status", "contract_start_date")
    def _compute_next_invoice_due(self):
        for contract in self:
            lines = contract.billing_line_ids.filtered(lambda line: line.invoice_status not in ("paid", "cancelled"))
            contract.next_invoice_due = min(lines.mapped("invoice_due_date")) if lines else contract.contract_start_date

    @api.onchange("customer_id")
    def _onchange_customer_id(self):
        if self.customer_id:
            self.client_contact_id = False
            if self.crm_lead_id and not self.crm_lead_id.partner_id:
                self.crm_lead_id.partner_id = self.customer_id
            if not self.customer_group_id:
                group_name = self._default_customer_group_from_sources(partner=self.customer_id)
                self.customer_group_id = self._find_or_create_customer_group(group_name)
            if not self.customer_group_name:
                self.customer_group_name = self._default_customer_group_from_sources(partner=self.customer_id)

    @api.onchange("source_project_id")
    def _onchange_source_project_id(self):
        if not self.source_project_id:
            return {"domain": {"primary_task_id": []}}
        project = self.source_project_id
        if self.primary_task_id and self.primary_task_id.project_id != project:
            self.primary_task_id = False
        if project.partner_id:
            self.customer_id = project.partner_id.commercial_partner_id or project.partner_id
            if not self.customer_group_id:
                group_name = self._default_customer_group_from_sources(partner=self.customer_id, project=project)
                self.customer_group_id = self._find_or_create_customer_group(group_name)
            if not self.customer_group_name:
                self.customer_group_name = self._default_customer_group_from_sources(partner=self.customer_id, project=project)
        self.project_link_ids = [(6, 0, (self.project_link_ids | project).ids)]
        if project.crm_lead_id:
            self.crm_lead_id = project.crm_lead_id
        if project.service_profile_contract_id:
            self.contract_ids |= project.service_profile_contract_id
        return {"domain": {"primary_task_id": [("project_id", "=", project.id)]}}

    @api.onchange("client_contact_id")
    def _onchange_client_contact_id(self):
        self.client_contact_mobile = self.client_contact_id.mobile or self.client_contact_id.phone

    @api.onchange("customer_group_id")
    def _onchange_customer_group_id(self):
        if self.customer_group_id:
            self.customer_group_name = self.customer_group_id.name

    @api.onchange("crm_lead_id")
    def _onchange_crm_lead_id(self):
        if self.crm_lead_id and self.crm_lead_id.partner_id:
            self.customer_id = self.crm_lead_id.partner_id.commercial_partner_id
            if not self.customer_group_id:
                group_name = self._default_customer_group_from_sources(partner=self.customer_id, crm=self.crm_lead_id)
                self.customer_group_id = self._find_or_create_customer_group(group_name)
            if not self.customer_group_name:
                self.customer_group_name = self._default_customer_group_from_sources(partner=self.customer_id, crm=self.crm_lead_id)
        if self.crm_lead_id:
            projects = self.env["project.project"].search([("crm_lead_id", "=", self.crm_lead_id.id)])
            if projects:
                self.project_link_ids = [(6, 0, (self.project_link_ids | projects).ids)]
                self.source_project_id = projects[:1]
                self.contract_ids |= projects.mapped("service_profile_contract_id")

    @api.onchange("contract_amount")
    def _onchange_contract_amount(self):
        self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))

    @api.onchange("yearly_amount")
    def _onchange_contract_yearly_amount(self):
        if not self.yearly_amount:
            return
        if self.invoice_frequency in ("yearly", "one_time"):
            self.contract_amount = self.yearly_amount
        self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))

    @api.onchange("monthly_amount")
    def _onchange_contract_monthly_amount(self):
        if not self.monthly_amount:
            return
        if self.invoice_frequency == "monthly":
            self.contract_amount = self.monthly_amount
        self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))

    @api.onchange("quarterly_amount")
    def _onchange_contract_quarterly_amount(self):
        if not self.quarterly_amount:
            return
        if self.invoice_frequency == "quarterly" or self.invoice_frequency in CPT_STAGGER_FREQUENCIES:
            self.contract_amount = self.quarterly_amount
        elif self.invoice_frequency == "quarterly_4m":
            self.contract_amount = (self.quarterly_amount or 0.0) / 3.0 * 4.0
        self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))

    @api.onchange("retainers")
    def _onchange_retainers(self):
        if self.retainers:
            self.invoice_frequency = self.retainers
            self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))

    @api.onchange("contract_scope_id")
    def _onchange_contract_scope_id(self):
        # Inv. Frequency is user-owned — never force from scope (VAT Filing → one_time gravity).
        if self.contract_scope_id:
            if not self.invoice_frequency:
                self.invoice_frequency = self._default_invoice_frequency_from_scope(self.contract_scope_id)
            if not self.retainers:
                self.retainers = self._retainers_from_invoice_frequency(self.invoice_frequency)
            if self._scope_disables_auto_renew(self.contract_scope_id):
                self.renewal_type = "manual"
        self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))

    @api.onchange("invoice_frequency")
    def _onchange_invoice_frequency(self):
        origin_invoice = self._origin.invoice_frequency if self._origin else False
        if not self.service_frequency or (origin_invoice and self.service_frequency == origin_invoice):
            self.service_frequency = self.invoice_frequency
        self.update(self._financial_amounts_from_contract_amount(self.contract_amount, self.invoice_frequency))
        self.retainers = self._retainers_from_invoice_frequency(self.invoice_frequency)
        if self._scope_disables_auto_renew(self.contract_scope_id):
            self.renewal_type = "manual"
        if self.contract_start_date:
            original_start = self.contract_initiated_date or self.contract_start_date
            current_start, current_end, current_renewal = self._roll_forward_auto_renew_dates(original_start, self.invoice_frequency) if self.renewal_type == "auto" else (
                self.contract_start_date,
                self._get_contract_end_date(self.contract_start_date, self.invoice_frequency),
                self._get_contract_renewal_date(self.contract_start_date, self.invoice_frequency),
            )
            if not self.contract_initiated_date:
                self.contract_initiated_date = original_start
            self.contract_expiry_date = current_end
            if current_end:
                self.contract_due_date = current_end
            if self.contract_status == "done":
                self.renewal_date = False
            elif self.renewal_type == "auto":
                self.renewal_date = current_renewal
            self.invoicing_date = self.invoicing_date or self.contract_start_date
            self.invoicing_day = self.invoicing_day or str(fields.Date.to_date(self.contract_start_date).day)
            self.invoice_start_date = self.invoice_start_date or fields.Date.to_date(self.contract_start_date)
            self.contract_order_repeat_count = self._get_repeat_count_from_dates(
                self.contract_start_date,
                self.contract_expiry_date,
                self.invoice_frequency,
            )

    @api.onchange("contract_start_date")
    def _onchange_contract_start_date(self):
        """Cont. starting drives ending (Inv. Frequency term − 1d) and renewal."""
        for contract in self:
            if not contract.contract_start_date:
                continue
            if contract._scope_disables_auto_renew(contract.contract_scope_id):
                contract.renewal_type = "manual"
            start = fields.Date.to_date(contract.contract_start_date)
            end = contract._get_contract_end_date(
                start,
                contract.invoice_frequency,
                contract.contract_scope_id,
            )
            contract.contract_expiry_date = end
            if contract.contract_status == "done" or contract.invoice_frequency == "one_time":
                contract.renewal_date = False
            else:
                contract.renewal_date = contract._get_contract_renewal_date(
                    start,
                    contract.invoice_frequency,
                    contract.contract_scope_id,
                )
            contract.invoicing_date = start
            contract.invoicing_day = str(start.day)
            contract.invoice_start_date = start
            # Due date = Cont. ending (start + Inv. Frequency term − 1 day).
            if end:
                contract.contract_due_date = end
                contract.contract_order_repeat_count = contract._get_repeat_count_from_dates(
                    start,
                    end,
                    contract.invoice_frequency,
                )

    @api.onchange("contract_expiry_date", "renewal_type", "days_to_renew")
    def _onchange_renewal_fields(self):
        if self._scope_disables_auto_renew(self.contract_scope_id):
            self.renewal_type = "manual"
        if self.contract_start_date and not self.contract_expiry_date:
            self.contract_expiry_date = self._get_contract_end_date(
                self.contract_start_date,
                self.invoice_frequency,
                self.contract_scope_id,
            )
        if self.contract_expiry_date:
            self.contract_due_date = self.contract_expiry_date
        if self.contract_start_date and self.contract_expiry_date:
            if self.contract_status == "done":
                self.renewal_date = False
            elif self.renewal_type == "auto" and not self.renewal_date:
                self.renewal_date = self._get_contract_renewal_date(
                    self.contract_start_date,
                    self.invoice_frequency,
                    self.contract_scope_id,
                )
            if not self.contract_order_repeat_count:
                self.contract_order_repeat_count = self._get_repeat_count_from_dates(
                    self.contract_start_date,
                    self.contract_expiry_date,
                    self.invoice_frequency,
                )

    @api.onchange("contract_initiated_date")
    def _onchange_contract_initiated_date(self):
        if self.contract_initiated_date:
            if self._scope_disables_auto_renew(self.contract_scope_id):
                self.renewal_type = "manual"
            current_start, current_end, current_renewal = self._roll_forward_auto_renew_dates(self.contract_initiated_date, self.invoice_frequency) if self.renewal_type == "auto" else (
                self.contract_initiated_date,
                self._get_contract_end_date(self.contract_initiated_date, self.invoice_frequency),
                self._get_contract_renewal_date(self.contract_initiated_date, self.invoice_frequency),
            )
            if not self.contract_start_date:
                self.contract_start_date = current_start
            if not self.contract_expiry_date:
                self.contract_expiry_date = current_end
            if self.contract_status == "done":
                self.renewal_date = False
            elif self.renewal_type == "auto":
                self.renewal_date = current_renewal
            self.invoicing_date = self.invoicing_date or self.contract_start_date
            if self.contract_start_date:
                self.invoicing_day = self.invoicing_day or str(fields.Date.to_date(self.contract_start_date).day)

    @api.onchange("invoice_start_date", "contract_expiry_date", "invoice_frequency")
    def _onchange_repeat_count_fields(self):
        if (self.invoice_start_date or self.contract_expiry_date) and not self.contract_order_repeat_count:
            self.contract_order_repeat_count = self._get_repeat_count_from_dates(
                self.invoice_start_date or self.contract_start_date,
                self.contract_expiry_date,
                self.invoice_frequency,
            )

    def _contract_date_preset_vals(self, preset):
        """Write vals for Contract dates quick-reset: today, current year (CY), last (LY), next.

        Starting → ending follows Inv. Frequency (quarterly = 3 months, not 1 year).
        CY stays Jan–Dec only when frequency is yearly.
        """
        self.ensure_one()
        today = fields.Date.context_today(self)
        freq = self.invoice_frequency
        delta = self._get_contract_term_delta(freq, self.contract_scope_id)
        if preset == "today":
            start = today
        elif preset in ("cy", "ly"):
            # LY = the same as This year, one year back (1 Jan last year -> by Inv. Frequency)
            year = today.year if preset == "cy" else today.year - 1
            start = date(year, 1, 1)
            if self._normalize_billing_frequency(freq) == "yearly":
                end = date(year, 12, 31)
            else:
                end = self._get_contract_end_date(start, freq, self.contract_scope_id)
            renewal = False
            if freq != "one_time" and self.contract_status != "done" and end:
                renewal = end + relativedelta(days=-1)
            vals = {
                "contract_start_date": start,
                "contract_expiry_date": end,
                "contract_due_date": end,
                "renewal_date": renewal,
                "invoice_start_date": start,
                "invoicing_date": start,
                "invoicing_day": str(start.day),
            }
            if start and end and freq:
                vals["contract_order_repeat_count"] = self._get_repeat_count_from_dates(
                    start, end, freq,
                )
            return vals
        elif preset == "next":
            start = today + delta
        else:
            raise UserError(_("Unknown contract date preset."))
        end = self._get_contract_end_date(start, freq, self.contract_scope_id)
        renewal = False
        if freq != "one_time" and self.contract_status != "done" and end:
            renewal = end + relativedelta(days=-1)
        vals = {
            "contract_due_date": end,
            "contract_start_date": start,
            "contract_expiry_date": end,
            "renewal_date": renewal,
            "invoice_start_date": start,
            "invoicing_date": start,
            "invoicing_day": str(start.day),
        }
        if start and end and freq:
            vals["contract_order_repeat_count"] = self._get_repeat_count_from_dates(
                start, end, freq,
            )
        return vals

    def _contract_date_after_last_order_vals(self):
        """Next period: Cont. starting = day after last cont. order period end; initiated unchanged."""
        self.ensure_one()
        lines = self.billing_line_ids.filtered(lambda line: line.invoice_status != "cancelled")
        if not lines:
            raise UserError(
                _("Create at least one cont. order on the Cont. Order tab before using Next.")
            )
        last_line = lines.sorted(
            lambda line: (
                line.period_end or line.invoice_due_date or fields.Date.from_string("1900-01-01"),
                line.sequence or 0,
                line.id,
            )
        )[-1]
        anchor = last_line.period_end or last_line.invoice_due_date
        if not anchor:
            raise UserError(_("The last cont. order has no period end date."))
        start = fields.Date.to_date(anchor) + timedelta(days=1)
        end = self._get_contract_end_date(
            start,
            self.invoice_frequency,
            self.contract_scope_id,
        )
        renewal = False
        if self.invoice_frequency != "one_time" and self.contract_status != "done":
            renewal = self._get_contract_renewal_date(
                start,
                self.invoice_frequency,
                self.contract_scope_id,
            )
        vals = {
            "contract_due_date": end,
            "contract_start_date": start,
            "contract_expiry_date": end,
            "renewal_date": renewal,
            "invoice_start_date": start,
            "invoicing_date": start,
            "invoicing_day": str(start.day),
        }
        if start and end and self.invoice_frequency:
            vals["contract_order_repeat_count"] = self._get_repeat_count_from_dates(
                start, end, self.invoice_frequency,
            )
        return vals

    def _action_reset_contract_dates(self, preset):
        ctx = dict(skip_erp_service_rollup=True, skip_profile_link_sync=True)
        for contract in self:
            contract.with_context(**ctx).write(contract._contract_date_preset_vals(preset))
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_reset_contract_dates_today(self):
        return self._action_reset_contract_dates("today")

    def action_reset_contract_dates_cy(self):
        return self._action_reset_contract_dates("cy")

    def action_reset_contract_dates_ly(self):
        return self._action_reset_contract_dates("ly")

    def action_reset_contract_dates_next(self):
        return self._action_reset_contract_dates("next")

    @api.model
    def _sync_contract_period_amounts_write_vals(self, vals):
        """Keep monthly / quarterly / yearly aligned on save — contract_amount + Per drive amounts."""
        if self.env.context.get("skip_contract_period_amount_sync"):
            return {}
        if "contract_amount" in vals or "invoice_frequency" in vals:
            return {}
        return {}

    def _prepare_manual_financial_vals(self, vals):
        manual_vals = dict(vals)
        current = self if len(self) == 1 else self.browse()
        current_amount = current.contract_amount if current else 0.0
        current_paid_amount = current.paid_amount if current else 0.0
        current_frequency = current.invoice_frequency if current else "monthly"
        frequency = manual_vals.get("invoice_frequency") or current_frequency
        amount = manual_vals.get("contract_amount")
        explicit_period_edit = any(
            field in manual_vals for field in ("monthly_amount", "quarterly_amount", "yearly_amount")
        ) and "contract_amount" not in vals
        should_recalculate = any(field in manual_vals for field in ("contract_amount", "invoice_frequency"))
        if amount is None and should_recalculate:
            amount = current_amount
        if should_recalculate and not explicit_period_edit:
            amounts = self._financial_amounts_from_contract_amount(amount, frequency)
            for field in ("monthly_amount", "quarterly_amount", "half_yearly_amount", "yearly_amount"):
                if field not in vals:
                    manual_vals[field] = amounts[field]
            if "invoice_value" not in vals:
                manual_vals["invoice_value"] = amounts["invoice_value"]
        elif explicit_period_edit:
            frequency = manual_vals.get("invoice_frequency") or current_frequency
            amount = current_amount
            if manual_vals.get("monthly_amount") is not None and frequency == "monthly":
                amount = manual_vals["monthly_amount"]
            elif manual_vals.get("quarterly_amount") is not None and (
                frequency == "quarterly" or frequency in CPT_STAGGER_FREQUENCIES
            ):
                amount = manual_vals["quarterly_amount"]
            elif manual_vals.get("quarterly_amount") is not None and frequency == "quarterly_4m":
                amount = (manual_vals["quarterly_amount"] or 0.0) / 3.0 * 4.0
            elif manual_vals.get("yearly_amount") is not None and frequency in ("yearly", "one_time"):
                amount = manual_vals["yearly_amount"]
            amounts = self._financial_amounts_from_contract_amount(amount, frequency)
            for field in ("monthly_amount", "quarterly_amount", "half_yearly_amount", "yearly_amount"):
                manual_vals[field] = amounts[field]
            manual_vals["contract_amount"] = amount
            if "invoice_value" not in vals:
                manual_vals["invoice_value"] = amounts["invoice_value"]
        paid_amount = manual_vals.get("paid_amount", current_paid_amount) or 0.0
        if any(field in vals for field in ("contract_amount", "paid_amount", "yearly_amount", "monthly_amount", "quarterly_amount")) and "due_amount" not in vals:
            contract_total = manual_vals.get("contract_amount", current_amount) or 0.0
            manual_vals["due_amount"] = max(contract_total - paid_amount, 0.0)
        return manual_vals

    @api.constrains("contract_start_date", "contract_expiry_date")
    def _check_dates(self):
        for contract in self:
            if contract.contract_start_date and contract.contract_expiry_date and contract.contract_expiry_date < contract.contract_start_date:
                raise ValidationError(_("Contract expiry date must be after the start date."))

    @api.model
    def create(self, vals):
        if not vals.get("service_frequency"):
            vals["service_frequency"] = vals.get("invoice_frequency") or "monthly"
        if vals.get("name", _("New")) == _("New"):
            vals["name"] = self._next_project_center_reference(vals.get("contract_start_date"))
        if vals.get("source_project_id") and not vals.get("customer_id"):
            project = self.env["project.project"].browse(vals["source_project_id"])
            vals["customer_id"] = (project.partner_id.commercial_partner_id or project.partner_id).id
        if vals.get("crm_lead_id") and not vals.get("customer_id"):
            lead = self.env["crm.lead"].browse(vals["crm_lead_id"])
            if lead.partner_id:
                vals["customer_id"] = (lead.partner_id.commercial_partner_id or lead.partner_id).id
        if not vals.get("customer_group_name"):
            partner = self.env["res.partner"].browse(vals["customer_id"]) if vals.get("customer_id") else self.env["res.partner"]
            project = self.env["project.project"].browse(vals["source_project_id"]) if vals.get("source_project_id") else self.env["project.project"]
            crm = self.env["crm.lead"].browse(vals["crm_lead_id"]) if vals.get("crm_lead_id") else self.env["crm.lead"]
            vals["customer_group_name"] = self._default_customer_group_from_sources(
                partner=partner if partner else False,
                project=project if project else False,
                crm=crm if crm else False,
            )
        if not vals.get("customer_group_id") and vals.get("customer_group_name"):
            vals["customer_group_id"] = self._find_or_create_customer_group(vals["customer_group_name"]).id
        if any(field in vals for field in ("contract_amount", "invoice_frequency", "invoice_value", "paid_amount", "monthly_amount", "quarterly_amount", "yearly_amount")):
            period_sync = self._sync_contract_period_amounts_write_vals(vals)
            if period_sync:
                vals.update(period_sync)
            vals = self._prepare_manual_financial_vals(vals)
        vals = self._apply_contract_date_defaults(vals)
        if not vals.get("cpabooks_shell_label"):
            draft = self.new(vals)
            vals["cpabooks_shell_label"] = draft._cpabooks_shell_label_default()
        contract = super().create(vals)
        contract._shell_commit_task_links()
        contract._sync_linked_task_deadline_from_contract_end()
        contract._sync_related_links()
        contract._sync_contract_financials()
        if not contract.env.context.get("skip_contract_group_sync"):
            contract._sync_group_register_link()
        return contract

    def _sync_linked_task_deadline_from_contract_end(self):
        """Keep linked task Due Date aligned with Cont. ending / contract Due date."""
        if self.env.context.get("skip_task_deadline_from_contract"):
            return
        for contract in self:
            due = contract.contract_due_date or contract.contract_expiry_date
            if not due:
                continue
            tasks = contract.task_ids.filtered(lambda t: t.date_deadline != due)
            if tasks:
                tasks.with_context(skip_task_deadline_from_contract=True).write({"date_deadline": due})

    def init(self):
        self._ensure_project_center_sequence()
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'project_project'
              AND column_name IN ('service_contract_id', 'service_profile_contract_id')
        """)
        project_columns = {row[0] for row in self._cr.fetchall()}
        if "service_contract_id" not in project_columns or "service_profile_contract_id" not in project_columns:
            return
        self._cr.execute("""
            UPDATE project_project
               SET name = substring(name from 5)
             WHERE name LIKE 'PPC/%'
        """)
        auto_centers = self.with_context(active_test=False).search([("name", "like", "PPC/%")])
        if auto_centers:
            auto_center_ids = tuple(auto_centers.ids)
            self._cr.execute("""
                UPDATE project_project
                   SET service_contract_id = NULL,
                       service_profile_contract_id = NULL
                 WHERE service_contract_id IN %s
            """, [auto_center_ids])
            self._cr.execute("""
                UPDATE project_task
                   SET service_contract_id = NULL,
                       service_profile_contract_id = NULL
                 WHERE service_contract_id IN %s
            """, [auto_center_ids])
            self.env["erp.service.profile.contract"].with_context(active_test=False).search([
                ("profile_id", "in", auto_centers.ids),
            ]).unlink()
            auto_centers.unlink()
        return
        existing_centers = self.with_context(active_test=False).search([])
        for center in existing_centers:
            vals = {}
            if not center.name or not center.name.startswith("PPC/"):
                vals["name"] = self._next_project_center_reference()
            if not center.source_project_id and center.project_ids:
                vals["source_project_id"] = center.project_ids[:1].id
            if vals:
                center.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write(vals)
        for project in projects.filtered(lambda rec: not rec.service_contract_id):
            center = self.create(self._prepare_project_center_vals_from_project(project))
            project.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
                "service_contract_id": center.id,
            })
        projects._sync_service_financials()
        self.with_context(active_test=False).search([])._sync_contract_financials()

    def read(self, fields=None, load="_classic_read"):
        rows = super(ErpServiceContract, self).read(fields=fields, load=load)
        if fields and "service_frequency" not in fields:
            return rows
        need_invoice = bool(fields) and "invoice_frequency" not in fields
        freq_by_id = {}
        if need_invoice:
            missing_ids = [row["id"] for row in rows if not row.get("service_frequency")]
            if missing_ids:
                freq_by_id = {
                    rec.id: rec.invoice_frequency
                    for rec in self.browse(missing_ids)
                }
        for row in rows:
            if row.get("service_frequency"):
                continue
            freq = freq_by_id.get(row["id"]) if need_invoice else row.get("invoice_frequency")
            if freq:
                row["service_frequency"] = freq
        return rows

    def write(self, vals):
        if (
            "invoice_frequency" in vals
            and "service_frequency" not in vals
            and len(self) == 1
            and (not self.service_frequency or self.service_frequency == self.invoice_frequency)
        ):
            vals = dict(vals)
            vals["service_frequency"] = vals.get("invoice_frequency") or "monthly"
        previous_groups = self.mapped("contract_group_register_id")
        link_task_id = vals.pop("shell_link_task_id", None) if "shell_link_task_id" in vals else None
        if "task_ids" in vals and len(self) == 1:
            vals = dict(vals)
            vals["task_ids"] = self._shell_reconcile_task_ids_commands(vals["task_ids"])
        if vals.get("customer_group_id") and not vals.get("customer_group_name"):
            vals["customer_group_name"] = self.env["res.partner.category"].browse(vals["customer_group_id"]).name
        if vals.get("customer_group_name") and not vals.get("customer_group_id"):
            vals["customer_group_id"] = self._find_or_create_customer_group(vals["customer_group_name"]).id
        # CPT Status (stage) → legacy contract_status + push to linked tasks
        if vals.get("stage_id") and "contract_status" not in vals:
            stage = self.env["project.task.type"].browse(vals["stage_id"])
            vals["contract_status"] = self._contract_status_from_stage(stage)
        if any(field in vals for field in ("contract_amount", "invoice_frequency", "invoice_value", "paid_amount", "monthly_amount", "quarterly_amount", "yearly_amount")):
            period_sync = self._sync_contract_period_amounts_write_vals(vals)
            if period_sync:
                vals.update(period_sync)
            if not self.env.context.get("skip_manual_financial_prepare"):
                vals = self._prepare_manual_financial_vals(vals)
        vals = self._apply_contract_date_defaults(vals)
        result = super().write(vals)
        # CPT Status → linked tasks (same stage list as Task)
        if vals.get("stage_id") and not self.env.context.get("skip_cpt_task_stage_sync"):
            for contract in self:
                tasks = (contract.task_ids | contract.task_link_ids | contract.primary_task_id).filtered(
                    lambda t: t and t.stage_id.id != contract.stage_id.id
                )
                if tasks:
                    tasks.with_context(
                        skip_task_cpt_stage_sync=True,
                        skip_erp_activity_stage_sync=True,
                        skip_activity_task_status=True,
                        skip_erp_service_rollup=True,
                    ).write({"stage_id": contract.stage_id.id})
        if "contract_expiry_date" in vals or "contract_due_date" in vals:
            self._sync_linked_task_deadline_from_contract_end()
        light_keys = {
            "cpabooks_shell_label",
            "cpabooks_title_name",
            "cpabooks_display_name",
            "name",
            "note",
            "remarks",
            "last_action",
            "next_action",
            "service_frequency",
            "active",
        }
        vals_keys = set(vals)
        light_write = bool(vals_keys) and vals_keys.issubset(light_keys)
        if (
            not light_write
            and not self.env.context.get("skip_profile_link_sync")
            and not self.env.context.get("skip_erp_service_rollup")
            and vals_keys & {
                "customer_id",
                "customer_group_id",
                "crm_lead_id",
                "project_ids",
                "source_project_id",
            }
        ):
            self._sync_related_links()
        if (
            not light_write
            and not self.env.context.get("skip_erp_service_rollup")
            and vals_keys & {
                "contract_amount",
                "paid_amount",
                "due_amount",
                "invoice_frequency",
                "task_ids",
                "monthly_amount",
                "quarterly_amount",
                "yearly_amount",
            }
        ):
            self._sync_contract_financials()
        if (
            not light_write
            and not self.env.context.get("skip_contract_group_sync")
            and vals_keys & {"customer_group_id", "customer_id", "contract_group_register_id"}
        ):
            self._sync_group_register_link(previous_groups=previous_groups)
        if link_task_id:
            task = self.env["project.task"].browse(link_task_id)
            for contract in self:
                contract._shell_apply_link_task(task)
        if "task_ids" in vals or link_task_id:
            self._shell_commit_task_links()
        if "invoice_frequency" in vals and not self.env.context.get("skip_cpt_freq_to_tasks"):
            self._push_invoice_frequency_to_tasks()
        # Keep Budget Income Cont. Amount / months / Inv. Frequency section in sync
        if (
            any(
                field in vals
                for field in (
                    "contract_amount",
                    "invoice_frequency",
                    "invoice_value",
                    "monthly_amount",
                    "quarterly_amount",
                    "yearly_amount",
                    "half_yearly_amount",
                )
            )
            and not self.env.context.get("skip_budget_income_sync")
            and "mis.budget" in self.env
        ):
            tasks = self.mapped("primary_task_id") | self.mapped("task_ids")
            if tasks:
                # CPT form is source of Inv. Frequency / amounts — do not push task → CPT.
                self.env["mis.budget"].with_context(
                    skip_cpt_amount_push=True,
                )._erp_sync_income_lines_for_tasks(tasks)
        # Forecast Inv. Frequency / months follow CPT (not task period)
        if (
            any(
                field in vals
                for field in (
                    "contract_amount",
                    "invoice_frequency",
                    "monthly_amount",
                    "quarterly_amount",
                    "yearly_amount",
                    "half_yearly_amount",
                    "contract_start_date",
                    "contract_expiry_date",
                )
            )
            and not self.env.context.get("skip_forecast_line_sync")
            and "erp.forecast.line" in self.env
        ):
            self._sync_forecast_lines_from_cpt()
        return result

    def _sync_forecast_lines_from_cpt(self):
        """Push CPT Inv. Frequency onto Forecast; 1 line uses CPT total, multi keeps per-task amounts."""
        Line = self.env["erp.forecast.line"]
        Forecast = self.env["erp.forecast"]
        for contract in self:
            lines = Line.search([
                ("contract_id", "=", contract.id),
                ("display_type", "=", False),
            ])
            if not lines:
                continue
            freq = contract.invoice_frequency or "monthly"
            cpt_amount = Forecast._invoice_amount_from_row(
                {
                    "invoice_frequency": freq,
                    "monthly_amount": contract.monthly_amount or 0.0,
                    "quarterly_amount": contract.quarterly_amount or 0.0,
                    "half_yearly_amount": contract.half_yearly_amount or 0.0,
                    "yearly_amount": contract.yearly_amount or 0.0,
                    "contract_amount": contract.contract_amount or 0.0,
                },
                freq,
            )
            multi = len(lines) > 1
            for line in lines:
                if multi and line.task_id:
                    task = line.task_id
                    amount = Forecast._invoice_amount_from_row(
                        {
                            "invoice_frequency": freq,
                            "monthly_amount": task.service_monthly_amount or 0.0,
                            "quarterly_amount": task.service_quarterly_amount or 0.0,
                            "half_yearly_amount": 0.0,
                            "yearly_amount": task.service_yearly_amount or 0.0,
                            "contract_amount": task.service_amount or 0.0,
                        },
                        freq,
                    )
                else:
                    amount = cpt_amount
                forecast = line.forecast_id
                month_vals = Forecast._month_vals_from_frequency(
                    amount or 0.0,
                    freq,
                    start=contract.contract_start_date,
                    end=contract.contract_expiry_date,
                    period_from=forecast.period_from if forecast else False,
                    period_to=forecast.period_to if forecast else False,
                )
                line.with_context(skip_forecast_visibility=True).write(dict(
                    month_vals,
                    invoice_frequency=freq,
                    contract_amount=amount or 0.0,
                    line_visible=True,
                ))
            forecasts = lines.mapped("forecast_id")
            for forecast in forecasts:
                if forecast.frequency_view_mode == "frequency":
                    for side in set(lines.filtered(lambda l: l.forecast_id == forecast).mapped("line_side")):
                        forecast._reorganize_by_frequency(side=side)
                forecast._sync_line_visibility()

    def unlink(self):
        """Delete the CPT register only. Tasks stay; they are unlinked from this CPT."""
        previous_groups = self.mapped("contract_group_register_id")
        ids = list(self.ids)
        cr = self.env.cr
        cr.execute(
            "UPDATE project_task SET service_contract_id = NULL, "
            "cpabooks_shell_nav_contract_id = NULL "
            "WHERE service_contract_id = ANY(%s)",
            [ids],
        )
        cr.execute(
            "DELETE FROM erp_service_task_linked_cpt_rel WHERE contract_id = ANY(%s)",
            [ids],
        )
        cr.execute(
            "UPDATE project_project SET service_contract_id = NULL "
            "WHERE service_contract_id = ANY(%s)",
            [ids],
        )
        cr.execute(
            "DELETE FROM erp_service_contract_erp_service_cpt_delete_wizard_rel "
            "WHERE erp_service_contract_id = ANY(%s)",
            [ids],
        )
        self.env["project.task"].invalidate_cache()
        self.env["project.project"].invalidate_cache()
        result = super().unlink()
        previous_groups._cleanup_empty_groups()
        return result

    def _cpt_delete_wizard_action(self):
        wizard = self.env["erp.service.cpt.delete.wizard"].create({
            "contract_ids": [(6, 0, self.ids)],
        })
        view = self.env.ref(
            "co_erp_tally.view_erp_service_cpt_delete_wizard_form",
            raise_if_not_found=False,
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Delete CPT"),
            "res_model": "erp.service.cpt.delete.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "views": [(view.id if view else False, "form")],
            "target": "new",
            "context": {
                "active_ids": self.ids,
                "active_id": self[:1].id,
                "active_model": "erp.service.contract",
            },
        }

    def action_open_cpt_delete_wizard(self):
        self.ensure_one()
        return self._cpt_delete_wizard_action()

    def _sync_related_links(self):
        Project = self.env["project.project"]
        for profile in self:
            if profile.customer_group_id and profile.customer_id and profile.customer_id not in profile.customer_group_id.partner_ids:
                profile.customer_group_id.partner_ids = [(4, profile.customer_id.id)]
            projects = profile.project_ids
            if profile.crm_lead_id:
                projects |= Project.search([("crm_lead_id", "=", profile.crm_lead_id.id)])
            if projects:
                project_vals = {"service_contract_id": profile.id}
                if profile.customer_id:
                    project_vals["partner_id"] = profile.customer_id.id
                projects.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write(project_vals)
            if not profile.customer_id and projects.filtered("partner_id"):
                partner = (projects.filtered("partner_id")[:1].partner_id.commercial_partner_id or projects.filtered("partner_id")[:1].partner_id)
                if partner:
                    profile.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write({"customer_id": partner.id})

    def _sync_contract_financials(self):
        """Roll paid/due from tasks that point to this CPT only (not every task on linked projects)."""
        for contract in self:
            linked_tasks = contract.task_ids
            paid_sum = sum(contract._task_paid_amount(task) for task in linked_tasks)
            due_sum = sum(linked_tasks.mapped("service_amount_due")) if linked_tasks else 0.0
            contract_amt = contract.contract_amount or 0.0
            if linked_tasks:
                due_eff = due_sum or max(contract_amt - paid_sum, 0.0)
            else:
                due_eff = max(contract_amt - (paid_sum or contract.paid_amount or 0.0), 0.0)
                paid_sum = contract.paid_amount if paid_sum == 0.0 else paid_sum
            # Skip no-op writes (huge cost on every task save)
            if (
                abs((contract.paid_amount or 0.0) - (paid_sum or 0.0)) < 0.005
                and abs((contract.due_amount or 0.0) - (due_eff or 0.0)) < 0.005
            ):
                continue
            vals = {
                "paid_amount": paid_sum,
                "due_amount": due_eff,
            }
            contract.with_context(skip_erp_service_rollup=True).write(vals)

    def _sync_group_register_link(self, previous_groups=False):
        Group = self.env["erp.service.contract.group"].sudo()
        touched_groups = (previous_groups or Group.browse()) | self.mapped("contract_group_register_id")
        for contract in self:
            target_group = Group._find_or_create_from_contract(contract) if contract.customer_group_id else Group.browse()
            touched_groups |= target_group
            if contract.contract_group_register_id != target_group:
                contract.with_context(
                    skip_contract_group_sync=True,
                    skip_erp_service_rollup=True,
                    skip_profile_link_sync=True,
                ).write({"contract_group_register_id": target_group.id if target_group else False})
        touched_groups._cleanup_empty_groups()
        return True

    def _get_interval_months(self):
        self.ensure_one()
        frequency = self._normalize_billing_frequency(self.invoice_frequency)
        return {"monthly": 1, "quarterly": 3, "quarterly_4m": 4, "half_yearly": 6, "yearly": 12, "one_time": 0}[frequency]

    def _get_default_installment_count(self):
        self.ensure_one()
        if self.contract_order_repeat_count:
            return max(int(self.contract_order_repeat_count), 1)
        frequency = self._normalize_billing_frequency(self.invoice_frequency)
        return {"monthly": 12, "quarterly": 4, "quarterly_4m": 3, "half_yearly": 2, "yearly": 1, "one_time": 1}[frequency]

    def _prepare_schedule_periods(self, date_from=None, date_to=None):
        self.ensure_one()
        # Cont. Order periods follow Cont. starting (Due date = Cont. ending, not schedule start).
        schedule_start = date_from or self.contract_start_date or self.invoice_start_date
        if not schedule_start:
            raise UserError(_("Set Cont. starting before generating Cont. Orders."))

        start_date = fields.Date.to_date(schedule_start)
        interval_months = self._get_interval_months()
        periods = []
        end_boundary = fields.Date.to_date(date_to) if date_to else (
            fields.Date.to_date(self.contract_expiry_date) if self.contract_expiry_date else False
        )
        if self.invoice_frequency == "one_time":
            period_end = end_boundary or start_date
            return [(start_date, period_end)]
        cursor = start_date
        if end_boundary:
            while cursor <= end_boundary:
                next_cursor = cursor + relativedelta(months=interval_months)
                periods.append((cursor, min(next_cursor - timedelta(days=1), end_boundary)))
                cursor = next_cursor
        else:
            repeat_count = self._get_default_installment_count()
            for _index in range(repeat_count):
                next_cursor = cursor + relativedelta(months=interval_months)
                periods.append((cursor, next_cursor - timedelta(days=1)))
                cursor = next_cursor
        return periods

    def _prepare_schedule_line_vals(self, sequence, period_start, period_end):
        """Cont. Order installment dates follow each period; contract Due date is Cont. ending."""
        self.ensure_one()
        invoice_date = period_start
        invoice_day = int(self.invoicing_day or 0)
        if invoice_day:
            period_start_date = fields.Date.to_date(period_start)
            month_start = period_start_date.replace(day=1)
            month_end = month_start + relativedelta(months=1, days=-1)
            invoice_date = month_start.replace(day=min(invoice_day, month_end.day))
        line_period_start = invoice_date
        order_name = self.env["erp.service.contract.line"]._next_contract_order_number({
            "invoice_due_date": invoice_date,
            "period_start": line_period_start,
        })
        line_name = self.env["erp.service.contract.line"]._cpabooks_prepare_line_display_name(
            {
                "invoice_due_date": invoice_date,
                "period_start": line_period_start,
                "contract_id": self.id,
            },
            contract=self,
        )
        return {
            "sequence": sequence,
            "name": line_name,
            "period_start": line_period_start,
            "period_end": period_end,
            "invoice_due_date": invoice_date,
            "order_date": invoice_date,
            "invoice_frequency": self.invoice_frequency,
            "amount": self.invoice_value or 0.0,
        }

    def _cpt_cont_order_list_context(self, from_wizard=False):
        ctx = dict(
            self.env.context,
            create=False,
            cpabooks_cpt_cont_order_list=True,
        )
        if not from_wizard:
            ctx.update({
                "search_default_group_est_year": 1,
                "search_default_group_est_month": 2,
            })
        return ctx

    @api.model
    def _cpt_prepare_act_window(self, xmlid, views=None, **updates):
        """Build a minimal act_window dict (Odoo 14 web client requires views[])."""
        action = self.env.ref(xmlid)
        if views is None:
            views = [
                (line.view_id.id, line.view_mode)
                for line in action.view_ids.sorted("sequence")
                if line.view_id
            ]
            if not views:
                primary_mode = (action.view_mode or "form").split(",")[0].strip() or "form"
                view_id = action.view_id.id if action.view_id else False
                views = [(view_id, primary_mode)]
        base_ctx = action.context or {}
        if isinstance(base_ctx, str):
            base_ctx = {}
        result = {
            "type": "ir.actions.act_window",
            "name": action.name,
            "res_model": action.res_model,
            "view_mode": action.view_mode or ",".join(mode for _vid, mode in views),
            "views": views,
            "view_id": views[0][0] if views else False,
            "target": updates.get("target") or action.target or "current",
            "limit": action.limit or 80,
            "context": dict(base_ctx),
        }
        if action.search_view_id:
            result["search_view_id"] = action.search_view_id.id
        result.update({k: v for k, v in updates.items() if k != "context"})
        if updates.get("context"):
            result["context"] = dict(result["context"], **updates["context"])
        return result

    def _preview_cpt_cont_order_line_vals_list(self, date_from=None, date_to=None):
        self.ensure_one()
        if not (self.contract_amount or self.invoice_value):
            return []
        schedule_start = date_from or self.contract_start_date or self.invoice_start_date
        if not schedule_start:
            return []
        try:
            periods = self._prepare_schedule_periods(date_from=date_from, date_to=date_to)
        except UserError:
            return []
        if not periods:
            return []
        frequency_label = dict(self._fields["invoice_frequency"].selection).get(
            self.invoice_frequency, self.invoice_frequency
        )
        customer_name = self.customer_id.display_name if self.customer_id else ""
        if not customer_name and self.source_project_id and self.source_project_id.partner_id:
            customer_name = self.source_project_id.partner_id.display_name
        project_name = self.source_project_id.display_name if self.source_project_id else ""
        rows = []
        for index, (start, end) in enumerate(periods, start=1):
            line_vals = self._prepare_schedule_line_vals(index, start, end)
            rows.append({
                "sequence": line_vals["sequence"],
                "customer_name": customer_name,
                "project_name": project_name,
                "name": line_vals["name"],
                "invoice_due_date": line_vals["invoice_due_date"],
                "period_start": line_vals["period_start"],
                "period_end": line_vals["period_end"],
                "amount": line_vals["amount"],
                "frequency_label": frequency_label,
            })
        return rows

    def _create_cpt_cont_orders_from_wizard_preview(self, preview_lines):
        """Create cont order lines from wizard preview (user may edit date and amount)."""
        self.ensure_one()
        preview_lines = preview_lines.sorted(
            lambda line: (line.sequence or 0, line.invoice_due_date or fields.Date.today(), line.id)
        )
        invoiced = self.billing_line_ids.filtered(lambda line: line.invoice_id)
        if invoiced:
            raise UserError(_("Cont order lines with invoices cannot be replaced. Open existing orders instead."))
        uninvoiced = self.billing_line_ids.filtered(lambda line: not line.invoice_id)
        if uninvoiced:
            uninvoiced.unlink()
        Line = self.env["erp.service.contract.line"]
        created = Line
        for index, preview in enumerate(preview_lines, start=1):
            invoice_date = preview.invoice_due_date
            period_start = preview.period_start or invoice_date
            period_end = preview.period_end or period_start
            if self.invoice_frequency == "one_time":
                period_start = period_end = invoice_date
            line_vals = {
                "contract_id": self.id,
                "sequence": preview.sequence or index,
                "name": preview.name or Line._next_contract_order_number({
                    "invoice_due_date": invoice_date,
                    "period_start": period_start,
                }),
                "period_start": period_start,
                "period_end": period_end,
                "invoice_due_date": invoice_date,
                "order_date": invoice_date,
                "invoice_frequency": self.invoice_frequency,
                "amount": preview.amount,
            }
            created |= Line.create(line_vals)
        if not created:
            raise UserError(_("Could not create cont order lines from preview."))
        return created

    def _action_open_cpt_cont_order_list(self, lines=None, from_wizard=False):
        """Open CPT cont order tree list for this register."""
        self.ensure_one()
        if lines is None:
            lines = self.billing_line_ids.filtered(lambda line: line.invoice_status != "cancelled")
        if not lines:
            raise UserError(_("No CPT cont order lines found for this register."))
        tree_view = self.env.ref("co_erp_tally.erp_service_cpt_cont_order_register_tree_view")
        form_view = self.env.ref("co_erp_tally.erp_service_cpt_cont_order_form_view")
        return self._cpt_prepare_act_window(
            "co_erp_tally.erp_service_cpt_cont_order_action",
            views=[(tree_view.id, "tree"), (form_view.id, "form")],
            name=_("L2 CPT Cont. Order — %s") % (self.cpabooks_shell_label or self.display_name),
            domain=[("id", "in", lines.ids)],
            context=self._cpt_cont_order_list_context(from_wizard=from_wizard),
        )

    def _action_reload_cpt_register_after_cont_orders(self, lines=None):
        """Return to CPT register form after wizard creates cont orders (closes modal reliably)."""
        self.ensure_one()
        shell_view = self.env.ref(
            "co_erp_tally.erp_service_contract_form_view_cpabooks_shell",
            raise_if_not_found=False,
        )
        views = [(shell_view.id, "form")] if shell_view else [(False, "form")]
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "erp.service.contract",
            "res_id": self.id,
            "view_mode": "form",
            "views": views,
            "target": "current",
            "context": self.env.context,
        }

    def action_generate_schedule(self):
        for contract in self:
            if contract.billing_line_ids:
                raise UserError(_("Billing schedule already exists. Use Regenerate Schedule to rebuild it."))
            periods = contract._prepare_schedule_periods()
            contract.write({"billing_line_ids": [(0, 0, contract._prepare_schedule_line_vals(index, start, end)) for index, (start, end) in enumerate(periods, start=1)]})
        if len(self) == 1:
            return self._action_reload_cpt_register_after_cont_orders()
        return True

    def action_create_contract_orders(self):
        for contract in self:
            if contract.billing_line_ids:
                last_line = contract.billing_line_ids.sorted(lambda line: (line.period_end or line.invoice_due_date, line.sequence or 0, line.id))[-1]
                next_start = fields.Date.to_date(last_line.period_end or last_line.invoice_due_date) + timedelta(days=1)
                interval_months = contract._get_interval_months()
                if contract.invoice_frequency == "one_time" or not interval_months:
                    raise UserError(_("One time contracts cannot generate another contract order period."))
                repeat_count = contract._get_default_installment_count()
                cursor = next_start
                periods = []
                for _index in range(repeat_count):
                    next_cursor = cursor + relativedelta(months=interval_months)
                    periods.append((cursor, next_cursor - timedelta(days=1)))
                    cursor = next_cursor
                start_sequence = max(contract.billing_line_ids.mapped("sequence") or [0]) + 1
            else:
                periods = contract._prepare_schedule_periods()
                start_sequence = 1
            contract.write({
                "billing_line_ids": [(0, 0, contract._prepare_schedule_line_vals(index, start, end)) for index, (start, end) in enumerate(periods, start=start_sequence)],
                "invoicing_date": contract.invoicing_date or contract.contract_start_date or fields.Date.context_today(self),
                "invoice_start_date": periods[-1][1] + timedelta(days=1) if periods else contract.invoice_start_date,
            })
        if len(self) == 1:
            return self._action_reload_cpt_register_after_cont_orders()
        return True

    def _clear_contract_orders_with_linked_documents(self):
        for contract in self:
            lines = contract.billing_line_ids
            if lines:
                lines._unlink_linked_cont_order_documents()
                lines.unlink()
        return True

    def action_clear_contract_orders(self):
        if not self:
            return True
        lines = self.mapped("billing_line_ids")
        if not lines:
            if len(self) == 1:
                return self._action_reload_cpt_register_after_cont_orders()
            return {"type": "ir.actions.client", "tag": "reload"}
        if lines.filtered(lambda line: line.invoice_id):
            wizard = self.env["erp.service.clear.contract.orders.wizard"].create({
                "contract_ids": [(6, 0, self.ids)],
            })
            return {
                "type": "ir.actions.act_window",
                "name": _("Delete Cont. Orders"),
                "res_model": "erp.service.clear.contract.orders.wizard",
                "res_id": wizard.id,
                "view_mode": "form",
                "target": "new",
            }
        self._clear_contract_orders_with_linked_documents()
        if len(self) == 1:
            return self._action_reload_cpt_register_after_cont_orders()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_revise_contract_order_amount(self):
        self.ensure_one()
        if not self.billing_line_ids:
            raise UserError(_("Create cont. orders first, then revise the amount."))
        wizard = self.env["erp.service.revise.contract.orders.wizard"].with_context(
            active_model="erp.service.contract",
            active_id=self.id,
        ).create({"contract_id": self.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise Order Amount"),
            "res_model": "erp.service.revise.contract.orders.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
            "context": {"active_model": "erp.service.contract", "active_id": self.id},
        }

    def action_sync_contracts_from_tasks(self):
        return self.env["erp.service.contract"].action_sync_contracts_from_tasks_global()

    def action_regenerate_schedule(self):
        for contract in self:
            if any(contract.billing_line_ids.mapped("invoice_id")):
                raise UserError(_("Some billing lines already have invoices. Regeneration is blocked to protect billing history."))
            contract.billing_line_ids.unlink()
            contract.action_generate_schedule()
        if len(self) == 1:
            return self._action_reload_cpt_register_after_cont_orders()
        return True

    def action_create_invoice(self):
        for contract in self:
            lines = contract.billing_line_ids.filtered(lambda line: line.invoice_status in ("draft", "manual") and not line.invoice_id)
            if not lines:
                raise UserError(_("There are no uninvoiced billing lines available for this contract."))
            lines[0].action_create_invoice()
        if len(self) == 1:
            return self._action_reload_cpt_register_after_cont_orders()
        return True

    def action_create_payment(self):
        for contract in self:
            invoices = contract.invoice_ids.filtered(lambda invoice: invoice.state != "cancel" and invoice.payment_state != "paid")
            if not invoices:
                raise UserError(_("There are no unpaid invoices available for this contract."))
            invoices.action_auto_register_full_payment()
        if len(self) == 1:
            return self._action_reload_cpt_register_after_cont_orders()
        return True

    def action_open_projects(self):
        self.ensure_one()
        action = self.env.ref("project.open_view_project_all").read()[0]
        action["view_mode"] = "tree,form,kanban"
        if self.source_project_id:
            action["domain"] = ["|", ("service_contract_id", "=", self.id), ("id", "=", self.source_project_id.id)]
        else:
            action["domain"] = [("service_contract_id", "=", self.id)]
        action["context"] = {"default_service_contract_id": self.id, "default_partner_id": self.customer_id.id}
        action["name"] = _("Projects for %s") % self.name
        return action

    def action_open_tasks(self):
        self.ensure_one()
        action = self.env.ref("project.action_view_task").read()[0]
        tree_view = self.env.ref("project.view_task_tree2", raise_if_not_found=False)
        form_view = self.env.ref("project.view_task_form2", raise_if_not_found=False)
        if self.source_project_id:
            action["domain"] = ["|", "|", ("service_contract_id", "=", self.id), ("project_id.service_contract_id", "=", self.id), ("project_id", "=", self.source_project_id.id)]
        else:
            action["domain"] = ["|", ("service_contract_id", "=", self.id), ("project_id.service_contract_id", "=", self.id)]
        action["view_mode"] = "tree,form"
        action["views"] = [(view.id, mode) for view, mode in ((tree_view, "tree"), (form_view, "form")) if view]
        action["context"] = {
            "default_service_contract_id": self.id,
            "default_partner_id": self.customer_id.id,
            "search_default_group_by_project": 0,
            "group_by": ["contract_scope_id"],
        }
        action["name"] = _("Tasks for %s") % self.name
        return action

    def action_create_task_from_cpt(self):
        """Create a project task linked to this CPT (and project) from the CPT form."""
        self.ensure_one()
        Project = self.env["project.project"]
        project = self.source_project_id or self.primary_project_id
        if not project:
            partner = self.customer_id
            if not partner:
                raise UserError(_("Set a customer on the CPT before creating a task."))
            vals = {
                "name": "%s | %s" % (partner.display_name, self.name),
                "partner_id": partner.id,
                "user_id": self.env.user.id,
            }
            if self.crm_lead_id:
                vals["crm_lead_id"] = self.crm_lead_id.id
            project = Project.create(vals)
            self.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write({"source_project_id": project.id})
        Task = self.env["project.task"]
        task_vals = {
            "name": _("%s - Task") % (self.display_name,),
            "project_id": project.id,
            "partner_id": (project.partner_id or self.customer_id).id if (project.partner_id or self.customer_id) else False,
            "contract_scope_id": self.contract_scope_id.id if self.contract_scope_id else False,
            "service_contract_id": self.id,
        }
        if "crm_id" in Task._fields and project.crm_lead_id:
            task_vals["crm_id"] = project.crm_lead_id.id
        task = Task.create(task_vals)
        if "linked_cpt_ids" in task._fields and self.id not in task.linked_cpt_ids.ids:
            task.write({"linked_cpt_ids": [(4, self.id)]})
        return {
            "type": "ir.actions.act_window",
            "name": _("Task"),
            "res_model": "project.task",
            "res_id": task.id,
            "view_mode": "form",
            "views": [(self.env.ref("project.view_task_form2").id, "form")],
            "target": "current",
        }

    def action_open_contracts(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_profile_contract_action").read()[0]
        action["domain"] = [("profile_id", "=", self.id)]
        action["context"] = {"default_profile_id": self.id, "default_customer_id": self.customer_id.id}
        action["name"] = _("Contracts for %s") % self.name
        return action

    def action_open_billing_lines(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_contract_line_action").read()[0]
        action["domain"] = [("contract_id", "=", self.id)]
        action["context"] = {"default_contract_id": self.id}
        return action

    def action_open_invoices(self):
        self.ensure_one()
        action = self.env.ref("account.action_move_out_invoice_type").read()[0]
        action["domain"] = [("service_contract_id", "=", self.id)]
        action["context"] = {"default_move_type": "out_invoice", "default_partner_id": self.customer_id.id, "default_service_contract_id": self.id}
        return action

    def action_cpabooks_cpt_convert_to(self, target_type):
        """Convert current CPT register into next document with prefilled data."""
        self.ensure_one()
        dispatch = {
            "cpt_register": self._cpt_convert_open_register,
            "cpt_cont_order": self._cpt_convert_open_cont_order,
            "cpt_invoice": self._cpt_convert_create_invoice,
            "cpt_payment": self._cpt_convert_register_payment,
        }
        if target_type not in dispatch:
            raise UserError(_("Unknown convert target: %s") % target_type)
        return dispatch[target_type]()

    def _cpt_convert_default_context(self):
        self.ensure_one()
        return {
            "default_customer_id": self.customer_id.id if self.customer_id else False,
            "default_customer_group_id": self.customer_group_id.id if self.customer_group_id else False,
            "default_source_project_id": self.source_project_id.id if self.source_project_id else False,
            "default_primary_task_id": self.primary_task_id.id if self.primary_task_id else False,
            "default_crm_lead_id": self.crm_lead_id.id if self.crm_lead_id else False,
            "default_contract_scope_id": self.contract_scope_id.id if self.contract_scope_id else False,
            "default_contract_amount": self.contract_amount,
            "default_invoice_value": self.invoice_value,
            "default_invoice_frequency": self.invoice_frequency,
            "default_contract_initiated_date": self.contract_initiated_date,
            "default_contract_start_date": self.contract_start_date,
            "default_contract_expiry_date": self.contract_expiry_date,
            "default_renewal_date": self.renewal_date,
            "default_assigned_user_id": self.assigned_user_id.id if self.assigned_user_id else False,
            "default_contract_status": "draft",
            "default_remarks": self.remarks,
        }

    def _cpt_convert_open_register(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_contract_register_action").read()[0]
        action.update({"view_mode": "form", "views": [(False, "form")], "target": "current"})
        action["context"] = dict(self.env.context, **self._cpt_convert_default_context())
        return action

    def _cpt_convert_open_cont_order(self):
        self.ensure_one()
        return self.action_open_cpt_cont_order_wizard()

    def _ensure_cpt_cont_order_lines_for_register(self):
        self.ensure_one()
        amount = self.invoice_value or self.contract_amount or 0.0
        if not amount:
            raise UserError(_("Set contract amount before creating cont orders."))
        schedule_start = self.contract_start_date or self.invoice_start_date
        if not schedule_start:
            raise UserError(_("Set contract start date before creating cont orders."))
        if not self.billing_line_ids:
            self.action_generate_schedule()
        lines = self.billing_line_ids.filtered(lambda line: line.invoice_status != "cancelled")
        if not lines:
            raise UserError(
                _("Could not generate CPT cont order lines. Check contract dates and frequency, then try again.")
            )
        return lines

    def _cpt_convert_create_invoice(self):
        self.ensure_one()
        self._ensure_cpt_cont_order_lines_for_register()
        pending = self.billing_line_ids.filtered(
            lambda line: line.invoice_status in ("draft", "manual") and not line.invoice_id
        ).sorted("invoice_due_date")
        if not pending:
            raise UserError(_("No uninvoiced cont order lines available for this contract."))
        pending[0].action_create_invoice()
        action = pending[0].action_view_invoice()
        if not action:
            raise UserError(_("Could not open the created invoice."))
        return action

    def _cpt_convert_register_payment(self):
        self.ensure_one()
        self.action_create_payment()
        return self.action_open_invoices()

    def action_open_crm(self):
        self.ensure_one()
        if not self.crm_lead_id:
            raise UserError(_("No CRM opportunity is linked to this contract."))
        return {
            "type": "ir.actions.act_window",
            "name": _("CRM Opportunity"),
            "res_model": "crm.lead",
            "view_mode": "form",
            "res_id": self.crm_lead_id.id,
            "target": "current",
        }

    def action_open_activities(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Activities for %s") % self.name,
            "res_model": "mail.activity",
            "view_mode": "tree,form,pivot,graph",
            "domain": [("res_model", "=", "project.task"), ("res_id", "in", self.all_task_ids.ids)],
            "context": {
                "default_res_model": "project.task",
                "default_res_model_id": self.env["ir.model"]._get_id("project.task"),
            },
        }

    def action_create_activity(self):
        self.ensure_one()
        task = self.all_task_ids[:1]
        if not task and self.source_project_id:
            task = self.source_project_id.task_ids[:1]
        if not task:
            raise UserError(_("Create or link a task before creating an activity from CPT."))
        ctx = _cpabooks_shell_activity_create_defaults(self)
        ctx["cpabooks_activity_summary_pending"] = True
        ctx["default_summary"] = False
        return {
            "type": "ir.actions.act_window",
            "name": _("Schedule Activity"),
            "res_model": "mail.activity",
            "view_mode": "form",
            "target": "new",
            "context": ctx,
        }

    def action_refine_contracts(self):
        ProfileContract = self.env["erp.service.profile.contract"].sudo()
        for contract in self:
            linked_tasks = contract.all_task_ids.sorted(lambda task: (task.project_id.id or 0, task.id))
            if not linked_tasks and contract.source_project_id:
                linked_tasks = contract.source_project_id.task_ids.sorted(lambda task: task.id)
            if not linked_tasks:
                if not contract.contract_ids:
                    ProfileContract.create({
                        "profile_id": contract.id,
                        "name": contract.contract_scope_id.name or contract.name,
                        "customer_id": contract.customer_id.id or False,
                        "crm_lead_id": contract.crm_lead_id.id or False,
                        "scope_id": contract.contract_scope_id.id or False,
                        "amount_total": contract.contract_amount,
                        "yearly_amount": contract.yearly_amount or contract.contract_amount,
                    })
                continue
            seen_scope_ids = set()
            for task in linked_tasks:
                scope = task.contract_scope_id or contract.contract_scope_id
                scope_key = scope.id or task.id
                if scope_key in seen_scope_ids:
                    continue
                seen_scope_ids.add(scope_key)
                vals = {
                    "profile_id": contract.id,
                    "name": (scope.name if scope else False) or task.name or contract.name,
                    "customer_id": (task.partner_id.commercial_partner_id or task.partner_id or contract.customer_id).id or False,
                    "crm_lead_id": contract.crm_lead_id.id or False,
                    "scope_id": scope.id if scope else False,
                    "amount_total": task.service_amount or getattr(task, "amount", 0.0) or contract.contract_amount,
                    "yearly_amount": task.service_yearly_amount or getattr(task, "amount_per_year", 0.0) or contract.yearly_amount or contract.contract_amount,
                }
                existing = contract.contract_ids.filtered(lambda rec: rec.scope_id == scope)[:1]
                if existing:
                    existing.write(vals)
                else:
                    ProfileContract.create(vals)
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_create_project(self):
        self.ensure_one()
        if not self.contract_ids:
            return {
                "type": "ir.actions.act_window",
                "name": _("Allocate Project Under Contract"),
                "res_model": "erp.service.project.allocation.wizard",
                "view_mode": "form",
                "target": "new",
                "context": {
                    "default_profile_id": self.id,
                },
            }
        contract_line = self.contract_ids[:1]
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Project"),
            "res_model": "project.project",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_service_contract_id": self.id,
                "default_service_profile_contract_id": contract_line.id,
                "default_partner_id": self.customer_id.id,
                "default_name": self.name,
            },
        }

    def action_create_task(self):
        self.ensure_one()
        from . import erp_service_unified_shell_common as _cp_shell_common
        contract_line = self.contract_ids[:1]
        default_scope = contract_line.scope_id or self.contract_scope_id
        ctx = _cp_shell_common._cpabooks_shell_task_create_defaults(self)
        ctx.update({
            "default_service_profile_contract_id": contract_line.id if contract_line else False,
            "default_name": default_scope.display_name if default_scope else (self.primary_task_name or self.name),
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Task"),
            "res_model": "project.task",
            "view_mode": "form",
            "target": "current",
            "context": ctx,
        }

    def action_shell_link_task(self):
        self.ensure_one()
        task = self.shell_link_task_id
        if not task:
            raise UserError(_("Select a task to link."))
        if not self.id:
            if task not in self.task_ids:
                self.task_ids = self.task_ids | task
        else:
            self._shell_apply_link_task(task)
            self._sync_contract_financials()
        self.shell_link_task_id = False
        return True

    def action_open_cpt_cont_order_wizard(self):
        self.ensure_one()
        amount = self.invoice_value or self.contract_amount or 0.0
        if not amount:
            raise UserError(_("Set contract amount before creating cont orders."))
        preview_vals = self._preview_cpt_cont_order_line_vals_list()
        if not preview_vals:
            raise UserError(
                _("Could not build cont order preview. Set contract dates and frequency on the register, then try again.")
            )
        form_view = self.env.ref("co_erp_tally.erp_service_cpt_cont_order_wizard_view_form")
        return self._cpt_prepare_act_window(
            "co_erp_tally.erp_service_cpt_cont_order_wizard_action",
            views=[(form_view.id, "form")],
            target="new",
            context=dict(
                self.env.context,
                default_contract_id=self.id,
                default_preview_line_ids=[(0, 0, vals) for vals in preview_vals],
            ),
        )

    def action_create_profile_contract(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Contract"),
            "res_model": "erp.service.profile.contract",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_profile_id": self.id,
                "default_customer_id": self.customer_id.id,
                "default_crm_lead_id": self.crm_lead_id.id,
            },
        }

    def action_open_task_import_wizard(self):
        self.ensure_one()
        if not self.source_project_id:
            raise UserError(_("Select an existing project first."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Attach Existing Tasks"),
            "res_model": "erp.service.task.import.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_contract_id": self.id,
                "default_project_id": self.source_project_id.id,
            },
        }

    def action_add_activity(self):
        self.ensure_one()
        ctx = _cpabooks_shell_activity_create_defaults(self)
        task = self.all_task_ids[:1]
        project = self.primary_project_id or self.source_project_id or (task.project_id if task else False)
        summary_parts = [self.name]
        if project:
            summary_parts.append(project.display_name)
        if task:
            summary_parts.append(task.name)
        summary_text = " | ".join(part for part in summary_parts if part)
        note_lines = [summary_text]
        if self.remarks:
            note_lines.append(self.remarks)
        ctx.setdefault("default_summary", _("%s follow-up") % summary_text)
        ctx.setdefault("default_note", "\n".join(note_lines))
        ctx.setdefault("default_is_sample_data", False)
        if not ctx.get("default_user_id"):
            ctx["default_user_id"] = self.assigned_user_id.id or self._get_default_assigned_user().id
        return {
            "type": "ir.actions.act_window",
            "name": _("Add Activity"),
            "res_model": "mail.activity",
            "view_mode": "form",
            "target": "new",
            "context": ctx,
        }

    def action_load_sample_data(self):
        self = self.sudo()
        today = fields.Date.context_today(self)
        scope = self.env.ref("co_erp_tally.erp_service_scope_erp_impl", raise_if_not_found=False) or self.env["erp.service.contract.scope"].search([], limit=1)
        category = self.env.ref("co_erp_tally.erp_service_project_category_implementation", raise_if_not_found=False) or self.env["erp.service.project.category"].search([], limit=1)
        state = self.env.ref("co_erp_tally.erp_service_project_state_running", raise_if_not_found=False) or self.env["erp.service.project.state"].search([], limit=1)
        tag_implementation = self.env.ref("co_erp_tally.erp_service_tag_implementation", raise_if_not_found=False)
        tag_renewal = self.env.ref("co_erp_tally.erp_service_tag_renewal", raise_if_not_found=False)
        activity_type = self.env.ref("mail.mail_activity_data_todo")
        default_user = self._get_default_assigned_user()
        for contract in self:
            sample_suffix = self._get_sample_suffix(contract.id or contract.name or "profile")
            customer = contract.customer_id or self.env["res.partner"].search([("is_company", "=", True)], limit=1)
            if not customer:
                customer = self.env["res.partner"].create({
                    "name": "ERP Sample Customer %s" % sample_suffix,
                    "is_company": True,
                    "customer_rank": 1,
                })
            contact = contract.client_contact_id
            if not contact:
                contact = self.env["res.partner"].create({
                    "name": "Operations Contact %s" % sample_suffix,
                    "parent_id": customer.id,
                    "type": "contact",
                    "mobile": "+971500000001",
                    "email": "ops.%s@example.com" % sample_suffix,
                })
            lead = contract.crm_lead_id or self.env["crm.lead"].create({
                "name": "ERP Services Opportunity %s" % sample_suffix,
                "partner_id": customer.id,
                "user_id": contract.assigned_user_id.id or default_user.id,
            })
            contract.write({
                "customer_id": customer.id,
                "client_contact_id": contact.id,
                "client_contact_mobile": contact.mobile or contact.phone,
                "contract_start_date": contract.contract_start_date or today,
                "contract_expiry_date": contract.contract_expiry_date or (today + relativedelta(years=1, days=-1)),
                "renewal_type": "auto",
                "days_to_renew": 30,
                "renewal_date": today + relativedelta(months=11),
                "contract_amount": 120000.0,
                "monthly_amount": 10000.0,
                "quarterly_amount": 30000.0,
                "half_yearly_amount": 60000.0,
                "yearly_amount": 120000.0,
                "invoice_frequency": "monthly",
                "invoice_value": 10000.0,
                "crm_lead_id": lead.id,
                "project_status": "in_progress",
                "project_category_id": category.id if category else False,
                "project_state_id": state.id if state else False,
                "contract_scope_id": scope.id if scope else False,
                "assigned_user_id": contract.assigned_user_id.id or default_user.id,
                "tag_ids": [(6, 0, [tag.id for tag in [tag_implementation, tag_renewal] if tag])],
                "priority": "2",
                "remarks": "Sample data loaded for ERP implementation operations, billing follow-up, and task monitoring.",
                "contract_status": "active",
                "sample_data_loaded": True,
            })
            if not contract.project_ids:
                project = self.env["project.project"].create({
                    "name": "%s Implementation %s" % (customer.name, sample_suffix),
                    "partner_id": customer.id,
                    "user_id": contract.assigned_user_id.id or default_user.id,
                    "service_contract_id": contract.id,
                    "crm_lead_id": lead.id,
                    "is_sample_data": True,
                })
            else:
                project = contract.project_ids[:1]
            if not contract.task_ids and not contract.project_ids.mapped("task_ids"):
                parent_task = self.env["project.task"].create({
                    "name": "Yearly AMC Tax Services",
                    "planned_hours": 8.0,
                    "service_amount": 24000.0,
                    "date_deadline": today + relativedelta(days=30),
                    "project_id": project.id,
                    "partner_id": customer.id,
                    "service_contract_id": contract.id,
                    "contract_scope_id": scope.id if scope else False,
                    "user_id": contract.assigned_user_id.id or default_user.id,
                    "is_sample_data": True,
                })
                for vals in [
                    {"name": "CT Filing", "planned_hours": 10.0, "service_amount": 12000.0, "date_deadline": today + relativedelta(days=7)},
                    {"name": "VAT Filing", "planned_hours": 8.0, "service_amount": 12000.0, "date_deadline": today + relativedelta(days=14)},
                    {"name": "Monthly Accounting Review", "planned_hours": 12.0, "service_amount": 18000.0, "date_deadline": today + relativedelta(days=21)},
                ]:
                    vals.update({
                        "parent_id": parent_task.id,
                        "project_id": project.id,
                        "partner_id": customer.id,
                        "service_contract_id": contract.id,
                        "contract_scope_id": scope.id if scope else False,
                        "user_id": contract.assigned_user_id.id or default_user.id,
                        "is_sample_data": True,
                    })
                    self.env["project.task"].create(vals)
            task_activities = self.env["mail.activity"].sudo()
            for task in contract.all_task_ids.filtered("is_sample_data"):
                has_task_activity = task_activities.search_count([
                    ("res_model", "=", "project.task"),
                    ("res_id", "=", task.id),
                    ("is_sample_data", "=", True),
                ])
                if has_task_activity:
                    continue
                activity_vals = {
                    "activity_type_id": activity_type.id,
                    "summary": "%s follow-up" % task.name,
                    "note": "Sample activity for %s" % task.name,
                    "date_deadline": task.date_deadline or (today + relativedelta(days=5)),
                    "user_id": task.user_id.id or contract.assigned_user_id.id or default_user.id,
                    "res_model_id": self.env["ir.model"]._get_id("project.task"),
                    "res_id": task.id,
                    "is_sample_data": True,
                }
                if "task_id" in task_activities._fields:
                    activity_vals["task_id"] = task.id
                task_activities.create(activity_vals)
            if not contract.activity_ids:
                self.env["mail.activity"].create({
                    "activity_type_id": activity_type.id,
                    "summary": "Kickoff meeting",
                    "note": "Review implementation scope, milestones, and billing schedule.",
                    "date_deadline": today + relativedelta(days=3),
                    "user_id": contract.assigned_user_id.id or default_user.id,
                    "res_model_id": self.env["ir.model"]._get_id("erp.service.contract"),
                    "res_id": contract.id,
                    "is_sample_data": True,
                })
            if not contract.billing_line_ids:
                contract.action_generate_schedule()
                contract.billing_line_ids.write({"is_sample_data": True})
            contract.is_sample_data = contract.is_sample_data or False
        return True

    def _clear_sample_related_data(self):
        self = self.sudo()
        PlanningSlot = self.env["planning.slot"].sudo() if "planning.slot" in self.env else False
        PlanningSlotTemplate = self.env["planning.slot.template"].sudo() if "planning.slot.template" in self.env else False
        Activity = self.env["mail.activity"].sudo().with_context(active_test=False)
        SaleOrder = self.env["sale.order"].sudo() if "sale.order" in self.env else False
        for contract in self:
            linked_projects = contract.project_ids.sudo()
            linked_tasks = contract.all_task_ids.sudo()
            sample_projects = linked_projects.filtered("is_sample_data")
            sample_tasks = linked_tasks.filtered("is_sample_data")
            task_ids = linked_tasks.ids
            project_ids = linked_projects.ids
            contract_activity_ids = Activity.search([
                ("res_model", "=", "erp.service.contract"),
                ("res_id", "=", contract.id),
                ("is_sample_data", "=", True),
            ])
            task_activity_ids = Activity.search([
                ("res_model", "=", "project.task"),
                ("res_id", "in", task_ids or [0]),
                ("is_sample_data", "=", True),
            ])
            if "task_id" in Activity._fields and task_ids:
                task_activity_ids |= Activity.search([
                    ("task_id", "in", task_ids),
                    ("is_sample_data", "=", True),
                ])
            if PlanningSlot and (task_ids or project_ids):
                planning_domain = []
                if task_ids:
                    planning_domain = [("task_id", "in", task_ids)]
                if project_ids:
                    planning_domain = ["|"] + planning_domain + [("project_id", "in", project_ids)] if planning_domain else [("project_id", "in", project_ids)]
                PlanningSlot.search(planning_domain).unlink()
            if PlanningSlotTemplate and (task_ids or project_ids):
                template_domain = []
                if task_ids:
                    template_domain = [("task_id", "in", task_ids)]
                if project_ids and "project_id" in PlanningSlotTemplate._fields:
                    template_domain = ["|"] + template_domain + [("project_id", "in", project_ids)] if template_domain else [("project_id", "in", project_ids)]
                if template_domain:
                    PlanningSlotTemplate.search(template_domain).unlink()
            invoices = contract.invoice_ids.sudo()
            if invoices:
                draft_invoices = invoices.filtered(lambda invoice: invoice.state == "draft")
                posted_invoices = invoices - draft_invoices
                if posted_invoices:
                    posted_invoices.button_draft()
                    draft_invoices |= posted_invoices
                draft_invoices.unlink()
            if SaleOrder:
                SaleOrder.search([
                    ("origin", "=", contract.name),
                    ("state", "in", ("draft", "sent")),
                ]).unlink()
            (contract_activity_ids | task_activity_ids).unlink()
            contract.billing_line_ids.sudo().unlink()
            non_sample_tasks = linked_tasks - sample_tasks
            non_sample_projects = linked_projects - sample_projects
            if non_sample_tasks:
                non_sample_tasks.with_context(skip_erp_service_rollup=True).write({
                    "service_contract_id": False,
                    "service_profile_contract_id": False,
                })
            if non_sample_projects:
                non_sample_projects.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
                    "service_contract_id": False,
                    "service_profile_contract_id": False,
                })
            try:
                sample_tasks.unlink()
            except UserError:
                sample_tasks.write({"active": False})
            try:
                sample_projects.unlink()
            except UserError:
                sample_projects.write({"active": False})
            contract.with_context(skip_profile_link_sync=True).write({
                "sample_data_loaded": False,
                "remarks": False,
                "tag_ids": [(5, 0, 0)],
                "contract_status": "draft",
            })

    def action_clear_sample_data(self):
        self._clear_sample_related_data()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_load_sample_data_global(self):
        self = self.sudo()
        base_date = fields.Date.context_today(self)
        default_user = self._get_default_assigned_user()
        for index in range(1, 4):
            sample_suffix = self._get_sample_suffix(index)
            customer = self.env["res.partner"].create({
                "name": "ERP Sample Customer %s" % sample_suffix,
                "is_company": True,
                "customer_rank": 1,
            })
            contact = self.env["res.partner"].create({
                "name": "ERP Contact %s" % sample_suffix,
                "parent_id": customer.id,
                "type": "contact",
                "mobile": "+9715000000%s" % index,
            })
            contract = self.create({
                "customer_id": customer.id,
                "client_contact_id": contact.id,
                "client_contact_mobile": contact.mobile,
                "contract_start_date": base_date + relativedelta(days=index - 1),
                "contract_expiry_date": base_date + relativedelta(years=1, days=index * 5),
                "invoice_frequency": "monthly",
                "contract_amount": 120000.0 + (index * 12000.0),
                "monthly_amount": 10000.0 + (index * 1000.0),
                "quarterly_amount": 30000.0 + (index * 3000.0),
                "half_yearly_amount": 60000.0 + (index * 6000.0),
                "yearly_amount": 120000.0 + (index * 12000.0),
                "invoice_value": 10000.0 + (index * 1000.0),
                "assigned_user_id": default_user.id,
                "contract_status": "active",
                "is_sample_data": True,
            })
            contract.action_load_sample_data()
            contract.is_sample_data = True
            if "sale.order" in self.env:
                product = self.env["product.product"].search([("sale_ok", "=", True)], limit=1)
                if product:
                    self.env["sale.order"].create({
                        "partner_id": customer.id,
                        "origin": contract.name,
                        "client_order_ref": "ERP SAMPLE %s" % contract.name,
                        "order_line": [(0, 0, {
                            "product_id": product.id,
                            "name": "ERP Services %s" % index,
                            "product_uom_qty": 1.0,
                            "price_unit": contract.invoice_value,
                        })],
                    })
            if contract.billing_line_ids:
                contract.billing_line_ids[0].action_create_invoice()
                contract.billing_line_ids[0].invoice_id.write({"is_sample_data": True})
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_clear_sample_data_global(self):
        self = self.sudo()
        sample_contracts = self.search([("is_sample_data", "=", True)])
        for contract in sample_contracts:
            contract._clear_sample_related_data()
            contract.unlink()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_change_scope(self):
        contracts = self.exists()
        if not contracts:
            active_ids = self.env.context.get("active_ids") or []
            contracts = self.browse(active_ids).exists()
        if not contracts:
            raise UserError(_("Select one or more CPT Cont. Register rows first."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Change Scope"),
            "res_model": "erp.service.change.scope.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_contract_ids": [(6, 0, contracts.ids)],
            },
        }

    def action_change_status(self):
        contracts = self.exists()
        if not contracts:
            active_ids = self.env.context.get("active_ids") or []
            contracts = self.browse(active_ids).exists()
        if not contracts:
            raise UserError(_("Select one or more CPT Cont. Register rows first."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Change Status"),
            "res_model": "erp.service.change.status.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_contract_ids": [(6, 0, contracts.ids)],
            },
        }

    def action_clean_cpt_register_global(self):
        contracts = self.with_context(active_test=False).search([])
        if not contracts:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Clean CPT Register"),
                    "message": _("No CPT records found."),
                    "sticky": False,
                    "type": "warning",
                },
            }
        projects = contracts.mapped("project_ids") | contracts.mapped("source_project_id")
        tasks = contracts.mapped("all_task_ids")
        invoices = contracts.mapped("invoice_ids")
        billing_lines = contracts.mapped("billing_line_ids")
        if invoices:
            invoices.write({"service_contract_id": False})
        if tasks:
            tasks.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({"service_contract_id": False})
        if projects:
            projects.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({"service_contract_id": False})
        if billing_lines:
            billing_lines.unlink()
        contracts.unlink()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Clean CPT Register"),
                "message": _("CPT records deleted. Linked projects and tasks were kept."),
                "sticky": False,
                "type": "success",
            },
        }

    def action_clean_task_contract_fields_global(self):
        self = self.sudo()
        Task = self.env["project.task"].with_context(active_test=False)
        task_count = Task.search_count([])
        if not task_count:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Clean Task Fields"),
                    "message": _("No tasks found."),
                    "sticky": False,
                    "type": "warning",
                },
            }
        clearable_columns = {
            "service_contract_id": "NULL",
            "service_profile_contract_id": "NULL",
            "contract_scope_id": "NULL",
            "service_monthly_amount": "NULL",
            "service_yearly_amount": "NULL",
            "service_activity_count": "NULL",
            "next_service_due": "NULL",
            "next_billing_date": "NULL",
            "contract_repeat_count": "NULL",
            "actual_service_hours": "NULL",
            "activity_close_until_date": "NULL",
            "contract_order_ref": "NULL",
            "is_sample_data": "FALSE",
        }
        self._cr.execute(
            """
            SELECT column_name
              FROM information_schema.columns
             WHERE table_name = 'project_task'
               AND column_name = ANY(%s)
            """,
            [list(clearable_columns.keys())],
        )
        existing_columns = {row[0] for row in self._cr.fetchall()}
        assignments = [
            "%s = %s" % (column_name, clearable_columns[column_name])
            for column_name in clearable_columns
            if column_name in existing_columns
        ]
        if assignments:
            self._cr.execute("UPDATE project_task SET %s" % ", ".join(assignments))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Clean Task Fields"),
                "message": _(
                    "Task-side contract fields were cleaned for %s tasks. Cont. Amount, task Per, and task dates were kept."
                ) % task_count,
                "sticky": False,
                "type": "success",
            },
        }

    @api.model
    def _cron_contract_renewal_reminder(self):
        today = fields.Date.context_today(self)
        Activity = self.env["mail.activity"].sudo()
        contracts = self.search([
            ("auto_generate_activities", "=", True),
            ("renewal_type", "=", "auto"),
            ("renewal_date", "!=", False),
            ("renewal_date", "<=", today + timedelta(days=7)),
            ("contract_status", "not in", ("done", "cancelled", "inactive")),
        ])
        activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        for contract in contracts:
            deadline = contract.renewal_date or today
            summary = _("Contract renewal")
            existing = Activity.search([
                ("res_model", "=", contract._name),
                ("res_id", "=", contract.id),
                ("summary", "=", summary),
                ("date_deadline", "=", deadline),
                ("active", "in", (True, False)),
            ], limit=1)
            if existing:
                continue
            vals = {
                "res_model": contract._name,
                "res_id": contract.id,
                "summary": summary,
                "note": _("Renewal reminder for %s") % contract.name,
                "date_deadline": deadline,
                "user_id": contract.assigned_user_id.id or self.env.user.id,
                "erp_auto_generated": True,
            }
            if activity_type:
                vals["activity_type_id"] = activity_type.id
            if hasattr(Activity, "_erp_prepare_activity_vals"):
                vals = Activity._erp_prepare_activity_vals(vals)
            Activity.with_context(skip_recurring_activity_generation=True).create(vals)


class ErpServiceProfileContract(models.Model):
    _name = "erp.service.profile.contract"
    _description = "Profile Contract"
    _inherit = ["mail.thread", "mail.activity.mixin", "erp.service.cpt.task.embed.mixin"]
    _order = "id desc"

    def _default_currency_id(self):
        return self.env.company.currency_id.id

    @api.model
    def _next_contract_reference(self):
        existing_numbers = []
        for ref in self.with_context(active_test=False).search([("name", "like", "CONT.%")]).mapped("name"):
            suffix = (ref or "").split(".")[-1]
            if suffix.isdigit():
                existing_numbers.append(int(suffix))
        next_number = max(existing_numbers) + 1 if existing_numbers else 1001
        return "CONT.%s" % next_number

    profile_id = fields.Many2one("erp.service.contract", string="Profile", required=True, ondelete="cascade", tracking=True)
    name = fields.Char(string="Contract Name", required=True, tracking=True, default=lambda self: self._next_contract_reference())
    customer_id = fields.Many2one("res.partner", string="Customer", tracking=True)
    crm_lead_id = fields.Many2one("crm.lead", string="CRM Opportunity", tracking=True)
    scope_id = fields.Many2one("erp.service.contract.scope", string="Scope Name", tracking=True)
    project_ids = fields.One2many("project.project", "service_profile_contract_id", string="Projects")
    project_link_ids = fields.Many2many("project.project", string="Existing Projects", compute="_compute_project_link_ids", inverse="_inverse_project_link_ids")
    task_ids = fields.One2many("project.task", "service_profile_contract_id", string="Tasks")
    all_task_ids = fields.Many2many("project.task", compute="_compute_all_task_ids", string="All Tasks")
    currency_id = fields.Many2one("res.currency", default=_default_currency_id, required=True)
    company_id = fields.Many2one("res.company", related="profile_id.company_id", store=True, readonly=True)
    amount_total = fields.Monetary(string="Cont. Amount", currency_field="currency_id", tracking=True)
    yearly_amount = fields.Monetary(string="Amount per Year", currency_field="currency_id", tracking=True)
    paid_amount = fields.Monetary(string="Paid Amount", currency_field="currency_id", tracking=True)
    due_amount = fields.Monetary(string="Due Amount", currency_field="currency_id", tracking=True)
    project_count = fields.Integer(compute="_compute_counts")
    task_count = fields.Integer(compute="_compute_counts")
    active = fields.Boolean(default=True)

    def init(self):
        # Clean up legacy orphan rows before Odoo applies the FK constraint.
        self._cr.execute("""
            DELETE FROM erp_service_profile_contract
            WHERE profile_id IS NOT NULL
              AND profile_id NOT IN (SELECT id FROM erp_service_contract)
        """)

    @api.depends("project_ids.task_ids", "task_ids")
    def _compute_all_task_ids(self):
        for contract in self:
            contract.all_task_ids = contract.task_ids | contract.project_ids.mapped("task_ids")

    @api.depends("project_ids")
    def _compute_project_link_ids(self):
        for contract in self:
            contract.project_link_ids = contract.project_ids

    def _inverse_project_link_ids(self):
        Project = self.env["project.project"]
        for contract in self:
            to_link = contract.project_link_ids
            Project.search([
                ("service_profile_contract_id", "=", contract.id),
                ("id", "not in", to_link.ids),
            ]).with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
                "service_profile_contract_id": False,
            })
            if to_link:
                to_link.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
                    "service_profile_contract_id": contract.id,
                    "service_contract_id": contract.profile_id.id,
                })
        self._sync_financials()

    @api.depends("project_ids", "task_ids", "project_ids.task_ids")
    def _compute_counts(self):
        for contract in self:
            contract.project_count = len(contract.project_ids)
            contract.task_count = len(contract.all_task_ids)

    @api.onchange("scope_id")
    def _onchange_scope_id(self):
        if self.scope_id and not self.name:
            self.name = self.scope_id.name

    @api.onchange("profile_id")
    def _onchange_profile_id(self):
        if self.profile_id:
            self.customer_id = self.profile_id.customer_id
            self.crm_lead_id = self.profile_id.crm_lead_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == _("New"):
                vals["name"] = self._next_contract_reference()
            if vals.get("profile_id"):
                profile = self.env["erp.service.contract"].browse(vals["profile_id"])
                vals.setdefault("customer_id", profile.customer_id.id)
                vals.setdefault("crm_lead_id", profile.crm_lead_id.id)
        contracts = super().create(vals_list)
        contracts._sync_financials()
        contracts.mapped("profile_id")._sync_related_links()
        return contracts

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("skip_erp_service_rollup"):
            self._sync_financials()
        self.mapped("profile_id")._sync_related_links()
        return result

    def _clean_paid_amount(self, paid_amount, amount_total):
        paid_amount = paid_amount or 0.0
        amount_total = amount_total or 0.0
        if paid_amount and amount_total and abs(paid_amount - amount_total) < 0.000001:
            return 0.0
        return paid_amount

    def _task_paid_amount(self, task, amount_total=False):
        amount_total = amount_total if amount_total is not False else (task.service_amount or getattr(task, "amount", 0.0) or 0.0)
        return self._clean_paid_amount(task.service_amount_paid or getattr(task, "amount_paid", 0.0) or 0.0, amount_total)

    def _sync_financials(self):
        for contract in self:
            projects = contract.project_ids
            project_tasks = projects.mapped("task_ids")
            direct_tasks = contract.task_ids - project_tasks
            all_tasks = project_tasks | direct_tasks
            vals = {
                "customer_id": contract.customer_id.id or contract.profile_id.customer_id.id,
                "crm_lead_id": contract.crm_lead_id.id or contract.profile_id.crm_lead_id.id,
                "amount_total": sum(projects.mapped("service_amount")) + sum(direct_tasks.mapped("service_amount")),
                "yearly_amount": sum(projects.mapped("service_yearly_amount")) + sum(direct_tasks.mapped("service_yearly_amount")),
                "paid_amount": sum(contract._task_paid_amount(task) for task in all_tasks),
                "due_amount": sum(projects.mapped("service_amount_due")) + sum(direct_tasks.mapped("service_amount_due")),
            }
            if not vals["yearly_amount"]:
                vals["yearly_amount"] = vals["amount_total"]
            contract.with_context(skip_erp_service_rollup=True).write(vals)
            linked_projects = projects.filtered(lambda project: project.service_contract_id != contract.profile_id)
            if linked_projects:
                linked_projects.with_context(skip_erp_service_rollup=True).write({"service_contract_id": contract.profile_id.id})
            # Only sync CPT onto tasks explicitly tied to this profile line (M2O on task).
            # Do not push CPT to every task on linked projects — that confused multi-task projects.
            explicit_tasks = contract.task_ids
            linked_tasks = explicit_tasks.filtered(lambda task: task.service_contract_id != contract.profile_id)
            if linked_tasks:
                linked_tasks.with_context(skip_erp_service_rollup=True).write({"service_contract_id": contract.profile_id.id})

    def action_open_projects(self):
        self.ensure_one()
        action = self.env.ref("project.open_view_project_all").read()[0]
        action["view_mode"] = "tree,form,kanban"
        action["domain"] = [("service_profile_contract_id", "=", self.id)]
        action["context"] = {
            "default_service_contract_id": self.profile_id.id,
            "default_service_profile_contract_id": self.id,
            "default_partner_id": self.customer_id.id,
        }
        action["name"] = _("Projects for %s") % self.name
        return action

    def action_open_tasks(self):
        self.ensure_one()
        action = self.env.ref("project.action_view_task").read()[0]
        action["domain"] = ["|", ("service_profile_contract_id", "=", self.id), ("project_id.service_profile_contract_id", "=", self.id)]
        action["view_mode"] = "tree,form,kanban,pivot,graph,calendar,activity"
        action["context"] = {
            "default_service_contract_id": self.profile_id.id,
            "default_service_profile_contract_id": self.id,
            "default_partner_id": self.customer_id.id,
            "search_default_group_by_project": 0,
            "group_by": ["contract_scope_id"],
        }
        action["name"] = _("Tasks for %s") % self.name
        return action


class ErpServiceContractLine(models.Model):
    _name = "erp.service.contract.line"
    _inherit = ["mail.thread", "mail.activity.mixin", "erp.service.cpt.task.embed.mixin"]
    _description = "Service Contract Billing Schedule"
    _order = "contract_id, sequence, invoice_due_date"

    contract_id = fields.Many2one("erp.service.contract", required=True, ondelete="cascade", tracking=True)
    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope")
    customer_group_id = fields.Many2one("res.partner.category", string="Customer Group", compute="_compute_contract_fields", store=True)
    partner_id = fields.Many2one("res.partner", string="Customer", compute="_compute_contract_fields", store=True)
    project_id = fields.Many2one("project.project", string="Project", compute="_compute_contract_fields", store=True)
    contract_name = fields.Char(string="Contract No.", compute="_compute_contract_fields", store=True)
    contract_scope = fields.Char(string="Scope", compute="_compute_contract_fields", store=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    period_label = fields.Char(compute="_compute_period_label", string="Period", store=True)
    period_year = fields.Char(compute="_compute_period_year", string="Year", store=True)
    period_year_order = fields.Integer(compute="_compute_period_year", string="Year Order", store=True, index=True)
    invoice_frequency_label = fields.Char(compute="_compute_invoice_frequency_label", string="Cont. Per")
    period_start = fields.Date(required=True)
    period_end = fields.Date(required=True)
    invoice_due_date = fields.Date(string="Order Due date", required=True)
    order_date = fields.Date(
        string="Order date",
        tracking=True,
        help="Defaults from AMC (CPT Register) Due date when the Cont. Order is created.",
    )
    next_invoice_date = fields.Date(string="Next Invoice Date", compute="_compute_next_invoice_date")
    invoice_frequency = fields.Selection(
        CPT_INVOICE_FREQUENCY_SELECTION,
        required=True,
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    amount_per_year = fields.Monetary(compute="_compute_amount_per_year", string="Amount Per Year", currency_field="currency_id")
    currency_id = fields.Many2one(related="contract_id.currency_id", store=True)
    invoice_status = fields.Selection([("draft", "Draft"), ("open", "Open"), ("paid", "Paid"), ("cancelled", "Cancelled"), ("manual", "Manual")], default="draft", string="Invoice Status")
    invoice_id = fields.Many2one("account.move", string="Invoice", copy=False)
    invoice_display_name = fields.Char(compute="_compute_invoice_display_name", string="Invoice No.")
    invoice_state = fields.Selection(related="invoice_id.state", string="Invoice State", store=True, readonly=True)
    payment_state = fields.Selection(related="invoice_id.payment_state", string="Payment Status", store=True, readonly=True)
    amount_residual = fields.Monetary(related="invoice_id.amount_residual", string="Residual", currency_field="currency_id", store=True, readonly=True)
    invoice_amount = fields.Monetary(string="Invoice Amount", compute="_compute_invoice_amounts", store=True, currency_field="currency_id")
    payment_amount = fields.Monetary(string="Payment Amount", compute="_compute_invoice_amounts", store=True, currency_field="currency_id")
    billing_review_bucket = fields.Char(string="Billing Bucket", index=True, copy=False)
    billing_review_bucket_order = fields.Integer(string="Billing Bucket Order", index=True, copy=False)
    remarks = fields.Char()
    is_sample_data = fields.Boolean(copy=False)

    def name_get(self):
        return [(line.id, _cp_shell_common._cpabooks_cpt_order_display_label(line)) for line in self]

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = list(args or [])
        if not name:
            return self.search(args, limit=limit).name_get()
        domain = [
            "|",
            "|",
            ("name", operator, name),
            ("contract_id.name", operator, name),
            ("contract_id.source_project_id.name", operator, name),
        ]
        return self.search(args + domain, limit=limit).name_get()

    @api.model
    def _next_contract_order_number(self, vals=None):
        vals = vals or {}
        sequence_date = vals.get("invoice_due_date") or vals.get("period_start") or fields.Date.context_today(self)
        if isinstance(sequence_date, str):
            sequence_date = fields.Date.from_string(sequence_date)
        date_value = fields.Date.to_date(sequence_date)
        sequence_obj = self.env["ir.sequence"].search(
            [("sequence_for", "=", "cpt_contract_order"), ("company_id", "in", [self.env.company.id, False])],
            order="company_id desc, id desc",
            limit=1,
        )
        static_parts = []
        if sequence_obj and sequence_obj.prefix:
            for part in (sequence_obj.prefix or "").split("/"):
                if not part or "%(" in part:
                    break
                static_parts.append(part)
        if not static_parts:
            static_parts = ["QT", "CPT"]
        prefix = "%s/%s/%02d/" % ("/".join(static_parts), str(date_value.year)[-2:], date_value.month)
        lines = self.with_context(active_test=False).search([("name", "=like", "%s%%" % prefix)])
        numbers = []
        for line in lines:
            try:
                numbers.append(int((line.name or "").split("/")[-1]))
            except Exception:
                continue
        next_no = max(numbers) + 1 if numbers else 1
        return "%s%04d" % (prefix, next_no)

    def _cpabooks_prepare_line_display_name(self, vals=None, contract=False):
        vals = vals or {}
        return self._next_contract_order_number(vals)

    @api.model
    def _cpabooks_resolve_invoice_frequency(self, vals=None, line=None):
        vals = vals or {}
        freq = vals.get("invoice_frequency")
        if freq is None and line:
            freq = line.invoice_frequency
        if freq is None:
            freq = self.env.context.get("default_invoice_frequency")
        return freq

    @api.model
    def _cpabooks_one_time_period_date(self, vals=None, line=None):
        vals = vals or {}
        return (
            vals.get("invoice_due_date")
            or (line and line.invoice_due_date)
            or vals.get("period_start")
            or (line and line.period_start)
            or fields.Date.context_today(self)
        )

    @api.model
    def _cpabooks_sync_one_time_period_in_vals(self, vals, line=None):
        """Sync Cont. Order period from due date. Start defaults to due; user may edit later."""
        due = vals.get("invoice_due_date")
        if due is None and line:
            due = line.invoice_due_date
        if due and "period_start" not in vals:
            vals["period_start"] = due
        if self._cpabooks_resolve_invoice_frequency(vals, line=line) != "one_time":
            return vals
        single_date = self._cpabooks_one_time_period_date(vals, line=line)
        vals["period_start"] = single_date
        vals["period_end"] = single_date
        return vals

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        self._cpabooks_sync_one_time_period_in_vals(res)
        return res

    @api.onchange("invoice_due_date", "invoice_frequency", "period_start")
    def _onchange_cpabooks_one_time_period_dates(self):
        for line in self:
            # Default Cont. Order start = due date; user may change start later.
            if line.invoice_due_date and (
                not line.period_start
                or line.invoice_frequency == "one_time"
                or (
                    line._origin
                    and line._origin.id
                    and line.invoice_due_date != line._origin.invoice_due_date
                    and line.period_start == line._origin.invoice_due_date
                )
            ):
                line.period_start = line.invoice_due_date
            if line.invoice_frequency != "one_time":
                continue
            single_date = line.invoice_due_date or line.period_start or fields.Date.context_today(self)
            line.period_start = single_date
            line.period_end = single_date

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") in (_("Draft"), _("New"), "/"):
                vals["name"] = self._cpabooks_prepare_line_display_name(vals)
            self._cpabooks_sync_one_time_period_in_vals(vals)
            if not vals.get("order_date"):
                vals["order_date"] = vals.get("invoice_due_date") or vals.get("period_start")
        lines = super().create(vals_list)
        lines._sync_billing_review_bucket()
        lines._sync_invoice_status_from_invoice()
        return lines

    @api.onchange("contract_id")
    def _onchange_contract_id_order_date(self):
        for line in self:
            if line.contract_id and not line.order_date:
                line.order_date = line.invoice_due_date or line.period_start

    def write(self, vals):
        vals = dict(vals)
        if len(self) == 1:
            self._cpabooks_sync_one_time_period_in_vals(vals, line=self)
        if any(field in vals for field in ("invoice_due_date", "period_start", "invoice_frequency")) and "name" not in vals:
            for line in self:
                line_vals = dict(vals)
                self._cpabooks_sync_one_time_period_in_vals(line_vals, line=line)
                line_vals["name"] = line._cpabooks_prepare_line_display_name({
                    "invoice_due_date": line_vals.get("invoice_due_date") or line.invoice_due_date,
                    "period_start": line_vals.get("period_start") or line.period_start,
                    "contract_id": line.contract_id.id,
                }, contract=line.contract_id)
                super(ErpServiceContractLine, line).write(line_vals)
            if any(field in vals for field in ("invoice_due_date", "invoice_status", "invoice_id")):
                self._sync_billing_review_bucket()
                self._sync_invoice_status_from_invoice()
            return True
        result = super().write(vals)
        if "invoice_due_date" in vals and not self.env.context.get("skip_billing_review_bucket_sync"):
            self._sync_billing_review_bucket()
        if any(field in vals for field in ("invoice_id", "invoice_status")) and not self.env.context.get("skip_invoice_status_sync"):
            self._sync_invoice_status_from_invoice()
        return result

    @api.depends("sequence", "period_start", "period_end", "invoice_frequency")
    def _compute_period_label(self):
        labels = {
            "monthly": _("M%s"),
            "quarterly": _("Q%s"),
            "quarterly_4m": _("4M%s"),
            "stagger_1": _("S1-%s"),
            "stagger_2": _("S2-%s"),
            "stagger_3": _("S3-%s"),
            "half_yearly": _("H%s"),
            "yearly": _("Y%s"),
            "one_time": _("O%s"),
        }
        for line in self:
            prefix = labels.get(line.invoice_frequency, _("P%s")) % (line.sequence or 1)
            if line.period_start and line.period_end:
                line.period_label = "%s (%s to %s)" % (
                    prefix,
                    fields.Date.to_string(line.period_start),
                    fields.Date.to_string(line.period_end),
                )
            else:
                line.period_label = prefix

    @api.depends("period_start", "period_end", "invoice_due_date")
    def _compute_period_year(self):
        for line in self:
            period_date = line.period_start or line.invoice_due_date or line.period_end
            year = fields.Date.to_date(period_date).year if period_date else 0
            line.period_year = str(year) if year else ""
            line.period_year_order = year or 0

    @api.depends("invoice_frequency")
    def _compute_invoice_frequency_label(self):
        labels = {
            "monthly": "Monthly",
            "quarterly": "Quarterly",
            "quarterly_4m": "4 months",
            "stagger_1": "Stagger 1",
            "stagger_2": "Stagger 2",
            "stagger_3": "Stagger 3",
            "half_yearly": "Half Yearly",
            "yearly": "Yearly",
            "one_time": "One Time",
        }
        for line in self:
            line.invoice_frequency_label = labels.get(line.invoice_frequency, line.invoice_frequency or "")

    @api.depends("amount", "invoice_frequency")
    def _compute_amount_per_year(self):
        multipliers = {
            "monthly": 12,
            "quarterly": 4,
            "quarterly_4m": 3,
            "half_yearly": 2,
            "yearly": 1,
            "one_time": 1,
        }
        for line in self:
            freq = self.env["erp.service.contract"]._normalize_billing_frequency(line.invoice_frequency)
            line.amount_per_year = (line.amount or 0.0) * multipliers.get(freq, 1)

    @api.depends("invoice_id")
    def _compute_invoice_display_name(self):
        for line in self:
            invoice = line.invoice_id
            name = ""
            if invoice:
                name = invoice.name or ""
                if not name and "payment_reference" in invoice._fields:
                    name = invoice.payment_reference or ""
                if not name and "invoice_payment_ref" in invoice._fields:
                    name = invoice.invoice_payment_ref or ""
            if name.startswith("CPA/"):
                name = "INV/" + name.split("/", 1)[1]
            line.invoice_display_name = name

    @api.depends("contract_id.billing_line_ids.invoice_due_date", "sequence", "invoice_due_date")
    def _compute_next_invoice_date(self):
        for line in self:
            sibling_lines = line.contract_id.billing_line_ids.sorted(lambda rec: (rec.invoice_due_date or fields.Date.context_today(rec), rec.sequence or 0, rec.id))
            next_line = sibling_lines.filtered(lambda rec: rec.id != line.id and (rec.invoice_due_date or fields.Date.context_today(rec)) > (line.invoice_due_date or fields.Date.context_today(line)))[:1]
            if next_line:
                line.next_invoice_date = next_line.invoice_due_date
                continue
            invoice_due_date = fields.Date.to_date(line.invoice_due_date) if line.invoice_due_date else False
            freq = self.env["erp.service.contract"]._normalize_billing_frequency(line.invoice_frequency or "")
            months = {"monthly": 1, "quarterly": 3, "quarterly_4m": 4, "half_yearly": 6, "yearly": 12, "one_time": 0}.get(freq)
            line.next_invoice_date = invoice_due_date + relativedelta(months=months) if invoice_due_date and months else False

    @api.depends("invoice_id", "invoice_id.amount_total", "invoice_id.amount_residual", "invoice_id.payment_state", "invoice_id.state")
    def _compute_invoice_amounts(self):
        for line in self:
            invoice = line.invoice_id
            if not invoice or invoice.state == "cancel":
                line.invoice_amount = 0.0
                line.payment_amount = 0.0
                continue
            invoice_total = invoice.amount_total or 0.0
            residual = invoice.amount_residual or 0.0
            line.invoice_amount = invoice_total
            line.payment_amount = max(invoice_total - residual, 0.0)

    @api.model
    def _get_billing_review_bucket_values(self, invoice_due_date, today=False):
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        due_date = fields.Date.to_date(invoice_due_date) if invoice_due_date else False
        if not due_date:
            return {"billing_review_bucket": _("Billing Without Invoice Date"), "billing_review_bucket_order": 999999}
        current_month_start = today.replace(day=1)
        if due_date < current_month_start:
            prior_month = current_month_start - relativedelta(months=1)
            return {
                "billing_review_bucket": _("Billing %s and Prior %s") % (prior_month.strftime("%B"), prior_month.strftime("%Y")),
                "billing_review_bucket_order": 0,
            }
        month_delta = (due_date.year - current_month_start.year) * 12 + (due_date.month - current_month_start.month)
        if month_delta <= 11:
            bucket_month = current_month_start + relativedelta(months=month_delta)
            return {
                "billing_review_bucket": _("Billing %s") % bucket_month.strftime("%B %Y"),
                "billing_review_bucket_order": month_delta + 1,
            }
        return {
            "billing_review_bucket": _("Billing %s") % due_date.year,
            "billing_review_bucket_order": 1000 + due_date.year,
        }

    def _date_with_due_day(self, year, month, day):
        """Clamp day into the month (e.g. 31 → 28/29/30)."""
        month_start = date(year, month, 1)
        month_end = month_start + relativedelta(months=1, days=-1)
        return month_start.replace(day=min(int(day), month_end.day))

    def _cont_order_interval_months(self):
        self.ensure_one()
        if self.contract_id and hasattr(self.contract_id, "_get_interval_months"):
            try:
                months = self.contract_id._get_interval_months()
                if months:
                    return months
            except Exception:
                pass
        return {
            "monthly": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "stagger_1": 1,
            "stagger_2": 1,
            "stagger_3": 1,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 0,
        }.get(self.invoice_frequency or "monthly", 1)

    def action_reset_due_date_forward(self):
        """Apply this Order Due date's day to this order and all later Cont. Orders.

        Example: change 01/11/2026 → 16/11/2026, then Reset due date →
        16/11, 16/12, 16/01, … by invoice frequency.
        """
        self.ensure_one()
        if not self.invoice_due_date:
            raise UserError(_("Set Order Due date first, then click Reset due date."))
        if not self.contract_id:
            raise UserError(_("Cont. Order must belong to a CPT Cont. Register."))
        anchor = fields.Date.to_date(self.invoice_due_date)
        day = anchor.day
        interval = self._cont_order_interval_months() or 1
        siblings = self.contract_id.billing_line_ids.sorted(
            key=lambda rec: (
                rec.sequence or 0,
                rec.invoice_due_date or date.min,
                rec.id,
            )
        )
        start_idx = next((idx for idx, rec in enumerate(siblings) if rec.id == self.id), None)
        if start_idx is None:
            return True
        cursor = anchor
        for line in siblings[start_idx:]:
            new_due = self._date_with_due_day(cursor.year, cursor.month, day)
            vals = {
                "invoice_due_date": new_due,
                "order_date": new_due,
            }
            # Keep period start aligned when it still matched the old due date.
            if (
                not line.period_start
                or line.period_start == line.invoice_due_date
                or line.invoice_frequency == "one_time"
            ):
                vals["period_start"] = new_due
            if line.invoice_frequency == "one_time":
                vals["period_end"] = new_due
            line.with_context(
                skip_billing_review_bucket_sync=False,
                mail_notrack=True,
                tracking_disable=True,
            ).write(vals)
            open_plans = line.payment_plan_line_ids.filtered(
                lambda plan: (plan.esd_paid_amount or 0.0) + 0.004 < (plan.esd_amount or 0.0)
                or not (plan.esd_amount or 0.0)
            )
            if open_plans:
                open_plans.with_context(mail_notrack=True, tracking_disable=True).write(
                    {"esd_payment_date": new_due}
                )
            if interval:
                cursor = cursor + relativedelta(months=interval)
            else:
                break
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Due dates updated"),
                "message": _("This order and later Cont. Orders now use day %s each period.") % day,
                "type": "success",
                "sticky": False,
            },
        }

    def _mark_payment_plan_lines_paid(self):
        """Hide plan rows from Payment Plan (is_open_plan) once Cont. Order is paid."""
        for line in self:
            open_plans = line.payment_plan_line_ids.filtered(
                lambda plan: (plan.esd_paid_amount or 0.0) + 0.004 < (plan.esd_amount or 0.0)
                or not (plan.esd_amount or 0.0)
            )
            for plan in open_plans:
                amount = plan.esd_amount or line.amount or 0.0
                plan.with_context(mail_notrack=True, tracking_disable=True).write(
                    {"esd_paid_amount": amount}
                )

    def _action_reopen_cont_order_form(self):
        """Refresh Cont. Order popup only — avoid full webclient reload (slow)."""
        self.ensure_one()
        view = self.env.ref(
            "co_erp_tally.erp_service_contract_line_form_view_cpabooks_shell",
            raise_if_not_found=False,
        ) or self.env.ref(
            "co_erp_tally.erp_service_cpt_cont_order_form_view",
            raise_if_not_found=False,
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("CONTRACT ORDER FORM"),
            "res_model": "erp.service.contract.line",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(view.id, "form")] if view else [(False, "form")],
            "target": "new",
            "context": dict(self.env.context),
        }

    def action_mark_paid(self):
        """Create invoice + payment voucher (paid date = Order Due date), hide plan rows."""
        self.ensure_one()
        if not self.invoice_due_date:
            raise UserError(_("Set Order Due date first, then click Paid."))
        pay_date = fields.Date.to_date(self.invoice_due_date)
        if not self.invoice_id:
            self._create_invoices_batch()
        invoice = self.invoice_id
        if not invoice:
            raise UserError(_("Could not create an invoice for this Cont. Order."))
        if invoice.payment_state not in ("paid", "in_payment"):
            invoice.with_context(
                cpabooks_payment_date=pay_date,
                skip_vat_report_sync=True,
                skip_fta_sync=True,
            ).action_auto_register_full_payment()
        self._mark_payment_plan_lines_paid()
        self._sync_invoice_status_from_invoice()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Paid"),
                "message": _(
                    "Invoice and payment voucher created. Payment date: %s. "
                    "Paid lines are removed from Payment Plan."
                )
                % fields.Date.to_string(pay_date),
                "type": "success",
                "sticky": False,
                "next": self._action_reopen_cont_order_form(),
            },
        }

    def _backlog_invoice_and_pay(self, pay_date):
        """Invoice and pay this order as of pay_date. Leave Order Due date and name."""
        self.ensure_one()
        pay_on = fields.Date.to_date(pay_date)
        if not pay_on:
            raise UserError(_("Choose a date."))
        if not self.invoice_id:
            self.with_context(cpabooks_backlog_date=pay_on)._create_invoices_batch()
        invoice = self.invoice_id
        if not invoice:
            raise UserError(_("Could not create an invoice for %s.") % (self.display_name,))
        if invoice.payment_state not in ("paid", "in_payment"):
            invoice.with_context(
                cpabooks_payment_date=pay_on,
                skip_vat_report_sync=True,
                skip_fta_sync=True,
            ).action_auto_register_full_payment()
        self._mark_payment_plan_lines_paid()
        self._sync_invoice_status_from_invoice()
        return True

    def _cont_order_partner_email(self):
        """Customer email for Send invoice (commercial partner fallback)."""
        self.ensure_one()
        partner = self.invoice_id.partner_id if self.invoice_id else self._get_invoice_partner(write_back=False)
        if not partner:
            return False, self.env["res.partner"]
        email = (partner.email or "").strip()
        if not email and partner.commercial_partner_id:
            email = (partner.commercial_partner_id.email or "").strip()
            if email:
                partner = partner.commercial_partner_id
        return email or False, partner

    def action_send_invoice(self):
        """Open step wizard: confirm email → create invoice → send PDF (no hard stop)."""
        self.ensure_one()
        email, partner = self._cont_order_partner_email()
        if not partner:
            partner = self._get_invoice_partner(write_back=False)
        if not partner:
            raise UserError(_("Set a Customer on this Cont. Order first."))
        wizard = self.env["erp.service.cont.order.send.invoice.wizard"].create({
            "contract_line_id": self.id,
            "partner_id": partner.id,
            "email": email or "",
            "invoice_id": self.invoice_id.id if self.invoice_id else False,
            "step": "email",
            "step_note": _(
                "Step 1/3 — Confirm or enter the client email, then click Continue.\n"
                "Next: create invoice → email PDF to client."
            ),
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Send invoice"),
            "res_model": "erp.service.cont.order.send.invoice.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
            "context": {"default_contract_line_id": self.id},
        }

    def _sync_billing_review_bucket(self):
        today = fields.Date.context_today(self)
        for line in self:
            values = line._get_billing_review_bucket_values(line.invoice_due_date, today=today)
            super(ErpServiceContractLine, line.with_context(skip_billing_review_bucket_sync=True)).write(values)

    def _sync_invoice_status_from_invoice(self):
        for line in self:
            status = "draft"
            if line.invoice_id:
                if line.invoice_id.state == "cancel":
                    status = "cancelled"
                elif line.invoice_id.payment_state in ("paid", "in_payment"):
                    status = "paid"
                elif line.invoice_id.state == "posted":
                    status = "open"
                else:
                    status = "draft"
            super(ErpServiceContractLine, line.with_context(skip_invoice_status_sync=True)).write({"invoice_status": status})

    @api.depends("contract_id", "contract_scope_id")
    def _compute_contract_fields(self):
        for line in self:
            line.customer_group_id = line.contract_id.customer_group_id
            line.partner_id = line.contract_id.customer_id
            line.project_id = line.contract_id.primary_project_id
            line.contract_name = line.contract_id.name
            if line.contract_scope_id:
                line.contract_scope = line.contract_scope_id.name
            else:
                line.contract_scope = line.contract_id.contract_scope_id.name if line.contract_id.contract_scope_id else False

    def _get_income_account(self):
        self.ensure_one()
        account = self.env["account.account"].search([
            ("company_id", "=", self.contract_id.company_id.id),
            ("internal_group", "=", "income"),
            ("deprecated", "=", False),
        ], limit=1)
        if not account:
            raise UserError(_("Create at least one active income account before invoicing service contracts."))
        return account

    def action_create_invoice(self):
        self._create_invoices_batch()
        return self.contract_id.action_open_invoices()

    def action_create_selected_invoices(self):
        lines = self.filtered(lambda line: not line.invoice_id)
        if not lines:
            raise UserError(_("Select at least one Cont. Order line without an invoice."))
        lines._create_invoices_batch()
        lines._sync_invoice_status_from_invoice()
        return {"type": "ir.actions.client", "tag": "reload"}

    def _get_invoice_partner(self, write_back=True):
        self.ensure_one()
        candidates = self.env["res.partner"]
        if self.contract_id.customer_id:
            candidates |= self.contract_id.customer_id
        if self.partner_id:
            candidates |= self.partner_id
        if self.project_id and self.project_id.partner_id:
            candidates |= self.project_id.partner_id.commercial_partner_id or self.project_id.partner_id
        if self.contract_id.source_project_id and self.contract_id.source_project_id.partner_id:
            candidates |= self.contract_id.source_project_id.partner_id.commercial_partner_id or self.contract_id.source_project_id.partner_id
        if self.contract_id.crm_lead_id and self.contract_id.crm_lead_id.partner_id:
            candidates |= self.contract_id.crm_lead_id.partner_id.commercial_partner_id or self.contract_id.crm_lead_id.partner_id
        partner = candidates.filtered(lambda rec: rec)[:1]
        if partner and write_back and not self.contract_id.customer_id:
            self.contract_id.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write({"customer_id": partner.commercial_partner_id.id or partner.id})
        return partner.commercial_partner_id or partner

    def _prepare_invoice_vals(self, income_account=False, partner=False):
        self.ensure_one()
        income_account = income_account or self._get_income_account()
        partner = partner or self._get_invoice_partner()
        if not partner:
            raise UserError(_("Set a Customer on contract %s before creating invoices.") % (self.contract_id.name or self.name))
        invoice_vals = {
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "invoice_date": (
                self.env.context.get("cpabooks_backlog_date")
                or self.invoice_due_date
                or fields.Date.context_today(self)
            ),
            "invoice_origin": self.contract_id.name,
            "service_contract_id": self.contract_id.id,
            "service_contract_line_id": self.id,
            "cpabooks_billing_scope_id": self.contract_id.contract_scope_id.id if self.contract_id.contract_scope_id else False,
            "esd_payment_date": (
                self.env.context.get("cpabooks_backlog_date")
                or self.esd_payment_date
                or self.invoice_due_date
            ),
            "invoice_line_ids": [(0, 0, {
                "name": self.name,
                "quantity": 1.0,
                "price_unit": self.amount,
                "account_id": income_account.id,
            })],
        }
        move_fields = self.env["account.move"]._fields
        if "partner_bank_id" in self.env["account.move"]._fields:
            invoice_vals["partner_bank_id"] = False
        if "invoice_date_due" in move_fields:
            invoice_vals["invoice_date_due"] = invoice_vals["invoice_date"]
        if "invoice_payment_ref" in move_fields:
            invoice_vals["invoice_payment_ref"] = self.name
        elif "payment_reference" in move_fields:
            invoice_vals["payment_reference"] = self.name
        return invoice_vals

    def _create_invoices_batch(self):
        created_invoices = self.env["account.move"]
        lines_to_invoice = self.filtered(lambda line: not line.invoice_id)
        account_cache = {}
        partner_cache = {}
        invoice_vals_list = []
        invoice_lines = []
        for line in lines_to_invoice:
            contract = line.contract_id
            partner = partner_cache.get(contract.id)
            if partner is None:
                partner = line._get_invoice_partner(write_back=False)
                partner_cache[contract.id] = partner
            if not partner:
                continue
            account = account_cache.get(contract.id)
            if account is None:
                account = line._get_income_account()
                account_cache[contract.id] = account
            invoice_vals_list.append(line._prepare_invoice_vals(income_account=account, partner=partner))
            invoice_lines.append(line)
        if invoice_vals_list:
            move_env = self.env["account.move"].with_context(
                skip_vat_report_sync=True,
                skip_fta_sync=True,
            )
            created_invoices = move_env.create(invoice_vals_list)
            draft_invoices = created_invoices.filtered(lambda invoice: invoice.state == "draft")
            if draft_invoices and hasattr(draft_invoices, "action_post"):
                for invoice in draft_invoices:
                    invoice.with_context(
                        skip_vat_report_sync=True,
                        skip_fta_sync=True,
                    ).action_post()
            for line, invoice in zip(invoice_lines, created_invoices):
                line.write({"invoice_id": invoice.id, "invoice_status": "draft"})
        return created_invoices

    def action_view_invoice(self):
        self.ensure_one()
        if not self.invoice_id:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": _("Invoice"),
            "res_model": "account.move",
            "res_id": self.invoice_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_cpt_form(self):
        self.ensure_one()
        if not self.contract_id:
            raise UserError(_("No CPT is linked to this billing line."))
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT"),
            "res_model": "erp.service.contract",
            "res_id": self.contract_id.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_contract_form_view").id, "form")],
            "target": "current",
        }

    def action_register_payment(self):
        self.ensure_one()
        if not self.invoice_id:
            raise UserError(_("Create an invoice before registering payment."))
        if self.invoice_id.state == "draft" and hasattr(self.invoice_id, "action_post"):
            self.invoice_id.action_post()
        action = self.invoice_id.action_register_payment()
        ctx = dict(action.get("context") or {})
        ctx.update({
            "active_model": "account.move",
            "active_ids": [self.invoice_id.id],
            "active_id": self.invoice_id.id,
            "default_communication": self.invoice_display_name or self.invoice_id.name,
        })
        action["context"] = ctx
        return action

    @api.model
    def action_create_direct_cont_order(self):
        """Open a blank L4 cont order form without the CPT preview wizard."""
        wizard = self.env["erp.service.create.from.wizard"].create({"target_type": "cpt_cont_order"})
        action = wizard.action_create_blank()
        action["name"] = _("Create Direct Cont. Order")
        return action

    @api.model
    def action_toggle_cpt_cont_order_cm_view(self, cm_active=False):
        """Toggle L2-CPT Cont. Order between current-month focus and 3-month clubbed view."""
        tree_view = self.env.ref("co_erp_tally.erp_service_cpt_cont_order_register_tree_view")
        form_view = self.env.ref("co_erp_tally.erp_service_cpt_cont_order_form_view")
        if cm_active:
            # Closing CM → restore last / this / next month clubbed list
            context = {
                "create": False,
                "cpabooks_cpt_cont_order_list": True,
                "search_default_group_est_year": 1,
                "search_default_group_est_month": 2,
            }
            name = _("L2-CPT Cont. Order (Sales Order)")
        else:
            # Opening CM → only this month, group by month then scope
            context = {
                "create": False,
                "cpabooks_cpt_cont_order_list": True,
                "cpabooks_cpt_cm_view": True,
                "search_default_est_this_month": 1,
                "search_default_group_est_month": 1,
                "search_default_group_scope": 2,
            }
            name = _("L2-CPT Cont. Order — Current Month")
        result = self.env["erp.service.contract"]._cpt_prepare_act_window(
            "co_erp_tally.erp_service_cpt_cont_order_action",
            views=[(tree_view.id, "tree"), (form_view.id, "form")],
            name=name,
            context=context,
        )
        # Replace (do not merge) so leftover search_default_* from the menu action
        # cannot keep Last/Next month active in CM mode.
        result["context"] = context
        return result

    def action_cpabooks_cpt_line_convert_to(self, target_type):
        """Convert current CPT cont order line into linked documents."""
        self.ensure_one()
        dispatch = {
            "cpt_register": self._cpt_line_convert_open_register,
            "cpt_cont_order": self._cpt_line_convert_open_cont_order,
            "cpt_invoice": self._cpt_line_convert_invoice,
            "cpt_payment": self._cpt_line_convert_payment,
        }
        if target_type not in dispatch:
            raise UserError(_("Unknown convert target: %s") % target_type)
        return dispatch[target_type]()

    def _cpt_line_convert_open_register(self):
        self.ensure_one()
        if not self.contract_id:
            raise UserError(_("No CPT register is linked to this cont order line."))
        return self.action_open_cpt_form()

    def _cpt_line_convert_open_cont_order(self):
        self.ensure_one()
        form_view = self.env.ref("co_erp_tally.erp_service_cpt_cont_order_form_view")
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "erp.service.contract.line",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(form_view.id, "form")],
            "target": "current",
        }

    def _cpt_line_convert_invoice(self):
        self.ensure_one()
        if not self.invoice_id:
            self._create_invoices_batch()
        action = self.action_view_invoice()
        if not action:
            raise UserError(_("Could not open the invoice for this cont order line."))
        return action

    def _cpt_line_convert_payment(self):
        self.ensure_one()
        return self.action_register_payment()

    def action_register_selected_payments(self):
        invoices = self.mapped("invoice_id").filtered(lambda invoice: invoice and invoice.payment_state != "paid")
        if not invoices:
            raise UserError(_("Select at least one invoiced Cont. Order line that is not fully paid."))
        invoices.action_auto_register_full_payment()
        self._sync_invoice_status_from_invoice()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_create_selected_invoices_and_payments(self):
        lines = self
        uninvoiced_lines = lines.filtered(lambda line: not line.invoice_id)
        if uninvoiced_lines:
            uninvoiced_lines._create_invoices_batch()
        invoices = lines.mapped("invoice_id").filtered(lambda invoice: invoice and invoice.payment_state != "paid")
        if not invoices:
            raise UserError(_("No invoice is available on the selected Cont. Order lines."))
        invoices.action_auto_register_full_payment()
        lines._sync_invoice_status_from_invoice()
        return {"type": "ir.actions.client", "tag": "reload"}

    def _unlink_linked_cont_order_documents(self):
        """Delete allocations, payment plan rows, statement lines, and invoices linked to CPT cont orders."""
        self = self.sudo()
        Allocation = self.env["erp.service.income.expense.allocation"]
        PlanLine = self.env["erp.document.payment.plan.line"]
        StatementLine = self.env["erp.service.contract.statement.line"]
        Move = self.env["account.move"]
        for line in self:
            Allocation.search([("contract_line_id", "=", line.id)]).unlink()
            PlanLine.search([("service_contract_line_id", "=", line.id)]).unlink()
            StatementLine.search([("contract_order_line_id", "=", line.id)]).unlink()
            invoices = line.invoice_id | Move.search([("service_contract_line_id", "=", line.id)])
            if line.invoice_id:
                line.write({"invoice_id": False})
            if invoices:
                invoices._cpabooks_force_unlink_cont_order_moves()

    @api.model
    def action_open_billing_review(self):
        lines = self.with_context(active_test=False).search([])
        if lines:
            lines._sync_billing_review_bucket()
            lines._sync_invoice_status_from_invoice()
        action = self.env.ref("co_erp_tally.erp_service_billing_review_action").read()[0]
        action["name"] = _("CPT - Invoice Review")
        action["context"] = {
            "search_default_group_period_year": 1,
            "search_default_group_due_month": 1,
        }
        return action


class AccountMove(models.Model):
    _inherit = "account.move"

    service_contract_id = fields.Many2one("erp.service.contract", string="Service Contract", index=True, copy=False)
    service_contract_line_id = fields.Many2one("erp.service.contract.line", string="Billing Line", index=True, copy=False)
    service_contract_group_id = fields.Many2one("erp.service.contract.group", string="CPT Register Group", index=True, copy=False)
    service_spt_id = fields.Many2one("erp.service.spt", string="SPT Register", index=True, copy=False)
    service_spt_line_id = fields.Many2one("erp.service.spt.line", string="SPT Cont. Order", index=True, copy=False)
    is_sample_data = fields.Boolean(copy=False)

    def _cpabooks_force_unlink_cont_order_moves(self):
        """Reverse payments/reconciliations when needed, then delete cont-order invoices/bills."""
        moves = self.sudo().exists()
        if not moves:
            return True
        if hasattr(moves, "_remove_move_lines_and_cancel"):
            moves._remove_move_lines_and_cancel()
            moves = moves.filtered(lambda move: move.exists())
        else:
            for move in moves:
                if hasattr(move, "_unreconcile_moves"):
                    move._unreconcile_moves()
                if move.state == "posted":
                    move.button_draft()
                elif move.state == "cancel" and hasattr(move, "button_draft"):
                    move.with_context(force_delete=True).button_draft()
            moves = moves.filtered(lambda move: move.exists() and move.state in ("draft", "cancel"))
            cancellable = moves.filtered(lambda move: move.state == "cancel")
            if cancellable:
                cancellable.with_context(force_delete=True).button_draft()
        remaining = moves.filtered(lambda move: move.exists() and move.state == "draft")
        if remaining:
            if hasattr(remaining, "_delete_linked_attachments"):
                remaining._delete_linked_attachments()
            remaining.with_context(force_delete=True).unlink()
        return True

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves.mapped("service_contract_line_id")._sync_invoice_status_from_invoice()
        return moves

    def write(self, vals):
        linked_lines = self.mapped("service_contract_line_id")
        result = super().write(vals)
        (linked_lines | self.mapped("service_contract_line_id"))._sync_invoice_status_from_invoice()
        return result

    def action_auto_register_full_payment(self):
        payments = self.env["account.payment"]
        pay_date = self.env.context.get("cpabooks_payment_date")
        for move in self:
            if "partner_bank_id" in move._fields and move.partner_bank_id and not move.partner_bank_id.active:
                move.with_context(
                    skip_vat_report_sync=True,
                    skip_fta_sync=True,
                ).write({"partner_bank_id": False})
            if move.state == "draft" and hasattr(move, "action_post"):
                move.with_context(
                    skip_vat_report_sync=True,
                    skip_fta_sync=True,
                ).action_post()
            if move.payment_state == "paid":
                continue
            reg_vals = {}
            if pay_date:
                reg_vals["payment_date"] = pay_date
            register = self.env["account.payment.register"].with_context(
                active_model="account.move",
                active_ids=move.ids,
                active_id=move.id,
                skip_vat_report_sync=True,
                skip_fta_sync=True,
            ).create(reg_vals)
            if pay_date and "payment_date" in register._fields and register.payment_date != pay_date:
                register.write({"payment_date": pay_date})
            payments |= register._create_payments()
        self.mapped("service_contract_line_id")._sync_invoice_status_from_invoice()
        return payments
