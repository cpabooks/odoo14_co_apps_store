# -*- coding: utf-8 -*-
import calendar
import re
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.sql import column_exists, create_column, table_exists
from odoo.tools import html_escape

from . import erp_service_unified_shell_common as _cp_shell
from .project_task_stagger_type import TASK_STAGGER_SERV_FREQ_SELECTION


def _erp_service_task_partner_from_project_compute(self):
    for task in self:
        partner = task.env["res.partner"]
        if task.project_id:
            partner = task.project_id._erp_service_customer_partner()
        task.partner_id = partner


class ErpServiceTaskDocument(models.Model):
    _name = "erp.service.task.document"
    _description = "ERP Service Task Document"
    _order = "sequence, id"

    task_id = fields.Many2one("project.task", required=True, ondelete="cascade", index=True)
    doc_kind = fields.Selection(
        [("log", "Doc Log"), ("vat", "VAT Filled"), ("ct", "CT Filed")],
        string="Document Kind",
        default="log",
        required=True,
        index=True,
    )
    sequence = fields.Integer(string="Sequence", default=10)
    doc_sr = fields.Integer(string="Doc Sr", compute="_compute_doc_sr")
    name = fields.Char(string="Doc Name")
    attach_doc = fields.Binary(string="Attach Doc", attachment=True)
    attach_doc_filename = fields.Char(string="Attach Doc Filename")
    screenshot_log = fields.Html(string="Screenshot", sanitize=False)
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "erp_service_task_document_attachment_rel",
        "document_id",
        "attachment_id",
        string="Attach Files",
    )
    note = fields.Char(string="Remarks")

    def _auto_init(self):
        cr = self.env.cr
        if table_exists(cr, self._table) and not column_exists(cr, self._table, "doc_kind"):
            create_column(cr, self._table, "doc_kind", "varchar")
        if column_exists(cr, self._table, "doc_kind"):
            cr.execute(
                "UPDATE erp_service_task_document SET doc_kind = 'log' "
                "WHERE doc_kind IS NULL OR doc_kind = ''"
            )
        return super()._auto_init()

    @api.depends("task_id", "doc_kind", "sequence")
    def _compute_doc_sr(self):
        grouped = {}
        for rec in self:
            key = (rec.task_id.id, rec.doc_kind or "log")
            grouped.setdefault(key, self.browse())
            grouped[key] |= rec
        for (task_id, kind), recs in grouped.items():
            if not task_id:
                for rec in recs:
                    rec.doc_sr = 0
                continue
            lines = self.search([("task_id", "=", task_id), ("doc_kind", "=", kind)]) | recs
            ordered = lines.sorted(lambda line: ((line.sequence or 0), line.id or 0))
            for rec in recs:
                rec.doc_sr = 0
                for index, line in enumerate(ordered, start=1):
                    if line == rec:
                        rec.doc_sr = index
                        break

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        task_id = self.env.context.get("default_task_id")
        if not task_id and self.env.context.get("active_model") == "project.task":
            task_id = self.env.context.get("active_id")
        if task_id and "sequence" in fields_list and not res.get("sequence"):
            count = self.search_count([("task_id", "=", task_id)])
            res["sequence"] = (count + 1) * 10
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("task_id"):
                task_id = self.env.context.get("default_task_id")
                if not task_id and self.env.context.get("active_model") == "project.task":
                    task_id = self.env.context.get("active_id")
                if task_id:
                    vals["task_id"] = task_id
            if vals.get("task_id") and not vals.get("sequence"):
                count = self.search_count([("task_id", "=", vals["task_id"])])
                vals["sequence"] = (count + 1) * 10
        return super().create(vals_list)


class ErpServiceTaskRegistrationDocument(models.Model):
    _name = "erp.service.task.registration.document"
    _description = "ERP Service Task Registration Document"
    _order = "sequence, id"

    task_id = fields.Many2one("project.task", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(string="Sequence", default=1)
    display_sr_no = fields.Integer(string="Sr.", compute="_compute_display_sr_no")
    group_name = fields.Char(string="Group")
    name = fields.Char(string="Checklist Item", required=True)
    is_received = fields.Boolean(string="Done?")
    time_minutes = fields.Integer(string="TiM")
    is_shared_to_team = fields.Boolean(
        string="Doc Shared To Team?",
        default=False,
        help="Legacy compatibility field kept so inherited checklist views can still load.",
    )
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "erp_service_task_registration_document_attachment_rel",
        "document_id",
        "attachment_id",
        string="Attachments",
    )
    attachment_count = fields.Integer(string="Files", compute="_compute_attachment_count")
    note = fields.Char(string="Note")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("task_id"):
                task_id = self.env.context.get("default_task_id")
                if not task_id and self.env.context.get("active_model") == "project.task":
                    task_id = self.env.context.get("active_id")
                if task_id:
                    vals["task_id"] = task_id
        missing_task = [vals for vals in vals_list if not vals.get("task_id")]
        if missing_task:
            raise UserError(
                _("Save the task first, then add registration checklist lines.")
            )
        return super().create(vals_list)

    @api.depends("task_id.registration_document_line_ids.sequence")
    def _compute_display_sr_no(self):
        grouped = {}
        for rec in self:
            if not rec.task_id:
                rec.display_sr_no = 0
                continue
            grouped.setdefault(rec.task_id.id, self.env["erp.service.task.registration.document"])
            grouped[rec.task_id.id] |= rec
        for task_id, records in grouped.items():
            ordered = records.sorted(lambda line: (line.sequence, line.id))
            for index, line in enumerate(ordered, start=1):
                line.display_sr_no = index

    def _compute_attachment_count(self):
        for line in self:
            direct_count = self.env["ir.attachment"].search_count([
                ("res_model", "=", line._name),
                ("res_id", "=", line.id),
            ]) if line.id else 0
            line.attachment_count = len(line.attachment_ids) + direct_count

    def action_open_attachments(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Checklist Attachments"),
            "res_model": "ir.attachment",
            "view_mode": "kanban,tree,form",
            "domain": [
                "|",
                ("id", "in", self.attachment_ids.ids),
                "&",
                ("res_model", "=", self._name),
                ("res_id", "=", self.id),
            ],
            "context": {
                "default_res_model": self._name,
                "default_res_id": self.id,
            },
            "target": "current",
        }


class ProjectProject(models.Model):
    _inherit = "project.project"

    partner_id = fields.Many2one("res.partner", string="Customer", required=False, domain=[], auto_join=True, tracking=True)
    service_contract_id = fields.Many2one("erp.service.contract", string="Profile", index=True)
    service_contract_number = fields.Char(string="CPT Number", compute="_compute_service_contract_number")
    service_profile_contract_id = fields.Many2one("erp.service.profile.contract", string="Contract", index=True)
    crm_lead_id = fields.Many2one("crm.lead", string="CRM Opportunity")
    service_location_id = fields.Many2one("erp.service.location", string="Location")
    project_state_id = fields.Many2one("erp.service.project.state", string="Project State")
    erp_service_project_category_id = fields.Many2one(
        "erp.service.project.category",
        string="Project Category",
        related="service_contract_id.project_category_id",
        store=True,
        readonly=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id", readonly=True)
    service_amount = fields.Monetary(string="Cont. Amount", currency_field="currency_id")
    service_amount_paid = fields.Monetary(string="Paid Amount", currency_field="currency_id")
    service_amount_due = fields.Monetary(string="Due Amount", currency_field="currency_id")
    service_monthly_amount = fields.Monetary(string="Monthly Amount", currency_field="currency_id")
    service_quarterly_amount = fields.Monetary(string="Quarterly Amount", currency_field="currency_id")
    service_yearly_amount = fields.Monetary(string="Yearly Amount", currency_field="currency_id")
    customer_group_id = fields.Many2one(
        "res.partner.category",
        string="Customer Group Name",
        related="service_contract_id.customer_group_id",
        store=True,
        readonly=True,
    )
    is_sample_data = fields.Boolean(copy=False)
    activity_close_until_date = fields.Date(string="Close Activities Until")
    erp_project_cpt_count = fields.Integer(string="CPTs", compute="_compute_erp_project_cpt_count")
    cpabooks_shell_cont_order_count = fields.Integer(compute="_compute_cpabooks_shell_cont_order_count")
    cpabooks_shell_activity_count = fields.Integer(string="Activities", compute="_compute_cpabooks_shell_activity_count")
    cpabooks_shell_stat_project_count = fields.Integer(string="Projects", compute="_compute_cpabooks_shell_stat_project_count")
    cpabooks_shell_crm_count = fields.Integer(string="CRM", compute="_compute_cpabooks_shell_crm_count")
    cpabooks_shell_lvl_nav_l1 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l2 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l3 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l4 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l5 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_lvl_nav_l6 = fields.Char(compute="_compute_cpabooks_shell_lvl_nav_captions", readonly=True)
    cpabooks_shell_main_task_id = fields.Many2one(
        "project.task",
        compute="_compute_cpabooks_shell_main_task",
        inverse="_inverse_cpabooks_shell_main_task",
        store=True,
        string="Main task",
    )
    cpabooks_shell_nav_contract_id = fields.Many2one(
        "erp.service.contract",
        compute="_compute_cpabooks_shell_nav_contract_project",
        inverse="_inverse_cpabooks_shell_nav_contract_project",
        store=True,
        string="Shell CPT (resolved)",
    )
    cpabooks_shell_scope_id = fields.Many2one(
        related="cpabooks_shell_nav_contract_id.contract_scope_id",
        readonly=True,
        string="Primary scope",
    )
    cpabooks_shell_contract_initiated = fields.Date(related="cpabooks_shell_nav_contract_id.contract_initiated_date", readonly=True)
    cpabooks_shell_contract_start = fields.Date(related="cpabooks_shell_nav_contract_id.contract_start_date", readonly=True)
    cpabooks_shell_contract_expiry = fields.Date(related="cpabooks_shell_nav_contract_id.contract_expiry_date", readonly=True)
    cpabooks_shell_contract_renewal = fields.Date(related="cpabooks_shell_nav_contract_id.renewal_date", readonly=True)
    cpabooks_shell_invoice_frequency = fields.Selection(
        selection=_cp_shell._CPABOOKS_SHELL_INVOICE_FREQ,
        string="Invoice frequency",
        store=True,
        readonly=False,
    )
    cpabooks_shell_status = fields.Selection(
        [("active", "Active"), ("inactive", "Inactive")],
        string="Project IA",
        default="active",
        compute="_compute_cpabooks_shell_status",
        inverse="_inverse_cpabooks_shell_status",
    )
    erp_project_type = fields.Selection(
        [("income", "Income"), ("expense", "Expenses"), ("other", "Others")],
        string="Project Type",
        default="income",
        required=True,
        index=True,
    )
    erp_is_expense_project = fields.Boolean(compute="_compute_erp_is_expense_project")
    erp_customer_partner_id = fields.Many2one(
        related="partner_id",
        string="Customer Partner",
        readonly=False,
    )
    erp_vendor_partner_id = fields.Many2one(
        related="partner_id",
        string="Vendor Partner",
        readonly=False,
    )
    cpabooks_shell_project_initiated = fields.Date(
        string="Project initiated",
        compute="_compute_cpabooks_shell_project_dates",
    )
    cpabooks_shell_project_start = fields.Date(
        string="Project Starting",
        compute="_compute_cpabooks_shell_project_dates",
    )
    cpabooks_shell_amount_sum = fields.Monetary(
        string="Cont. Sum",
        compute="_compute_cpabooks_shell_project_rollup",
        currency_field="currency_id",
    )
    cpabooks_shell_invoice_sum = fields.Monetary(
        string="Invoice Sum",
        compute="_compute_cpabooks_shell_project_rollup",
        currency_field="currency_id",
    )
    cpabooks_shell_paid_sum = fields.Monetary(
        string="Total Paid",
        compute="_compute_cpabooks_shell_project_rollup",
        currency_field="currency_id",
    )
    cpabooks_shell_balance = fields.Monetary(
        string="Due balance",
        compute="_compute_cpabooks_shell_project_rollup",
        currency_field="currency_id",
    )
    # Project task list must include Done / Hold / Cancelled (fold filter is for kanban / dashboard).
    task_ids = fields.One2many("project.task", "project_id", string="Tasks", domain=[])
    task_count = fields.Integer(compute="_compute_task_count", string="Task Count")

    def _compute_task_count(self):
        task_data = self.env["project.task"].read_group(
            [("project_id", "in", self.ids)],
            ["project_id"],
            ["project_id"],
        )
        result = {data["project_id"][0]: data["project_id_count"] for data in task_data}
        for project in self:
            project.task_count = result.get(project.id, 0)

    def _cpabooks_project_initiated_date(self):
        self.ensure_one()
        if "project_initiation_date" in self._fields and self.project_initiation_date:
            return self.project_initiation_date
        if self.create_date:
            return fields.Date.to_date(self.create_date)
        return fields.Date.context_today(self)

    def _cpabooks_project_start_date(self):
        self.ensure_one()
        if "project_start_date" in self._fields and self.project_start_date:
            return self.project_start_date
        return self._cpabooks_project_initiated_date()

    def _cpabooks_shell_cpt_contracts(self):
        self.ensure_one()
        Contract = self.env["erp.service.contract"]
        from_tasks = self.task_ids.mapped("service_contract_id") | self.task_ids.mapped("linked_cpt_ids")
        from_source = Contract.search([("source_project_id", "=", self.id)])
        contracts = from_tasks | from_source
        if not contracts and self.service_contract_id:
            contracts = self.service_contract_id
        if not contracts and self.crm_lead_id:
            contracts = Contract.search([("crm_lead_id", "=", self.crm_lead_id.id)])
        return contracts.sorted(lambda r: (r.name or "", r.id))

    def _cpabooks_invoices_for_project_rollup(self):
        self.ensure_one()
        contracts = self._cpabooks_shell_cpt_contracts()
        return self.env["account.move"].search([
            ("move_type", "=", "out_invoice"),
            ("state", "!=", "cancel"),
            "|",
            ("project_id", "=", self.id),
            ("service_contract_id", "in", contracts.ids),
        ])

    @api.depends("create_date", "project_initiation_date", "project_start_date")
    def _compute_cpabooks_shell_project_dates(self):
        for project in self:
            project.cpabooks_shell_project_initiated = project._cpabooks_project_initiated_date()
            project.cpabooks_shell_project_start = project._cpabooks_project_start_date()

    @api.depends(
        "service_contract_id",
        "service_contract_id.contract_amount",
        "task_ids",
        "task_ids.service_amount",
        "task_ids.amount",
        "task_ids.service_contract_id",
        "task_ids.service_contract_id.contract_amount",
        "task_ids.linked_cpt_ids",
        "task_ids.linked_cpt_ids.contract_amount",
    )
    def _compute_cpabooks_shell_project_rollup(self):
        for project in self:
            # Cont. Sum = all project tasks Cont. Amount (e.g. 250 + 300)
            tasks = project.task_ids
            project.cpabooks_shell_amount_sum = sum(
                (t.service_amount or getattr(t, "amount", 0.0) or 0.0) for t in tasks
            )
            invoices = project._cpabooks_invoices_for_project_rollup()
            posted = invoices.filtered(lambda move: move.state == "posted")
            invoice_sum = sum(invoices.mapped("amount_total"))
            paid_sum = sum((move.amount_total or 0.0) - (move.amount_residual or 0.0) for move in posted)
            project.cpabooks_shell_invoice_sum = invoice_sum
            project.cpabooks_shell_paid_sum = paid_sum
            project.cpabooks_shell_balance = max(invoice_sum - paid_sum, 0.0)

    @api.depends("task_ids", "task_ids.service_contract_id", "task_ids.linked_cpt_ids", "service_contract_id")
    def _compute_erp_project_cpt_count(self):
        for project in self:
            project.erp_project_cpt_count = len(project._cpabooks_shell_cpt_contracts())

    @api.depends(
        "task_ids",
        "task_ids.service_contract_id",
        "task_ids.linked_cpt_ids",
        "service_contract_id",
        "service_contract_id.billing_line_ids",
    )
    def _compute_cpabooks_shell_cont_order_count(self):
        Line = self.env["erp.service.contract.line"]
        for project in self:
            contracts = project._cpabooks_shell_cpt_contracts()
            project.cpabooks_shell_cont_order_count = Line.search_count(
                [("contract_id", "in", contracts.ids)]
            ) if contracts else 0

    @api.depends("active")
    def _compute_cpabooks_shell_status(self):
        for project in self:
            project.cpabooks_shell_status = "active" if project.active else "inactive"

    def _inverse_cpabooks_shell_status(self):
        for project in self:
            project.active = project.cpabooks_shell_status == "active"

    @api.depends("erp_project_type")
    def _compute_erp_is_expense_project(self):
        for project in self:
            project.erp_is_expense_project = project.erp_project_type == "expense"

    def action_open_erp_project_cpts(self):
        self.ensure_one()
        Contract = self.env["erp.service.contract"]
        from_tasks = self.task_ids.mapped("service_contract_id") | self.task_ids.mapped("linked_cpt_ids")
        from_source = Contract.search([("source_project_id", "=", self.id)])
        cpts = (from_tasks | from_source).sorted(lambda r: (r.name or "", r.id))
        action = self.env.ref("co_erp_tally.erp_service_contract_register_action").read()[0]
        action["domain"] = [("id", "in", cpts.ids)] if cpts.ids else [("id", "=", 0)]
        action["name"] = _("CPTs")
        return action

    @api.depends(
        "service_contract_id",
        "task_ids",
        "task_ids.service_contract_id",
        "task_ids.linked_cpt_ids",
        "crm_lead_id",
        "crm_id",
        "cpabooks_shell_nav_contract_id",
    )
    def _compute_cpabooks_shell_nav_contract_project(self):
        for project in self:
            contracts = project._cpabooks_shell_cpt_contracts()
            current = project.cpabooks_shell_nav_contract_id
            if current and current in contracts:
                project.cpabooks_shell_nav_contract_id = current
                continue
            c = project.service_contract_id or contracts[:1]
            project.cpabooks_shell_nav_contract_id = c

    def _inverse_cpabooks_shell_nav_contract_project(self):
        for project in self:
            contract = project.cpabooks_shell_nav_contract_id
            if not contract:
                continue
            if not project.service_contract_id:
                project.service_contract_id = contract.id
            updates = {}
            if not contract.source_project_id:
                updates["source_project_id"] = project.id
            partner = project.partner_id
            if partner and not contract.customer_id:
                updates["customer_id"] = partner.commercial_partner_id.id or partner.id
            if updates:
                contract.with_context(
                    skip_profile_link_sync=True,
                    skip_erp_service_rollup=True,
                ).write(updates)

    @api.depends("task_ids", "task_ids.all_activity_ids")
    def _compute_cpabooks_shell_activity_count(self):
        for project in self:
            project.cpabooks_shell_activity_count = len(project.task_ids.mapped("all_activity_ids"))

    @api.depends(
        "cpabooks_shell_nav_contract_id",
        "cpabooks_shell_nav_contract_id.project_ids",
        "cpabooks_shell_nav_contract_id.source_project_id",
    )
    def _compute_cpabooks_shell_stat_project_count(self):
        for project in self:
            c = project.cpabooks_shell_nav_contract_id
            if c:
                project.cpabooks_shell_stat_project_count = len(
                    (c.project_ids | c.source_project_id).filtered(lambda p: p)
                )
            else:
                project.cpabooks_shell_stat_project_count = 1

    @api.depends("crm_lead_id", "crm_id")
    def _compute_cpabooks_shell_crm_count(self):
        Lead = self.env["crm.lead"]
        for project in self:
            leads = Lead.browse()
            if project.crm_lead_id:
                leads |= project.crm_lead_id
            if "crm_id" in project._fields and project.crm_id:
                leads |= project.crm_id
            if "project_id" in Lead._fields:
                leads |= Lead.search([("project_id", "=", project.id)])
            project.cpabooks_shell_crm_count = len(leads)

    @api.depends("task_ids", "cpabooks_shell_main_task_id", "task_ids.project_id")
    def _compute_cpabooks_shell_main_task(self):
        for project in self:
            current = project.cpabooks_shell_main_task_id
            if current and (current in project.task_ids or current.project_id == project):
                project.cpabooks_shell_main_task_id = current
            else:
                project.cpabooks_shell_main_task_id = project.task_ids[:1]

    def _inverse_cpabooks_shell_main_task(self):
        for project in self:
            task = project.cpabooks_shell_main_task_id
            if not task:
                continue
            vals = {}
            if task.project_id != project:
                vals["project_id"] = project.id
            if not task.partner_id and project.partner_id:
                vals["partner_id"] = project.partner_id.id
            if vals:
                task.with_context(skip_cpabooks_shell_link_sync=True).write(vals)
            if project.crm_lead_id and "crm_id" in task._fields and not task.crm_id:
                task.crm_id = project.crm_lead_id.id

    def _cpabooks_sync_shell_main_links(self):
        """Align project L2 CPT + L3 main task after CPT Create All (and upgrades)."""
        ctx = dict(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_linked_cpt_from_primary=True,
            skip_profile_link_sync=True,
            skip_cpabooks_shell_link_sync=True,
        )
        for project in self:
            tasks = project.task_ids
            if not tasks:
                continue
            contract = (
                project.service_contract_id
                or project.cpabooks_shell_nav_contract_id
                or project._cpabooks_shell_cpt_contracts()[:1]
            )
            main_task = project.cpabooks_shell_main_task_id
            if not main_task or main_task not in tasks:
                if contract:
                    linked = tasks.filtered(lambda t, c=contract: t.service_contract_id == c)
                    main_task = linked[:1] or tasks[:1]
                else:
                    main_task = tasks[:1]
            if not main_task:
                continue
            if not contract:
                contract = main_task.service_contract_id or main_task.linked_cpt_ids[:1]
            project_vals = {}
            if project.cpabooks_shell_main_task_id != main_task:
                project_vals["cpabooks_shell_main_task_id"] = main_task.id
            if contract and project.service_contract_id != contract:
                project_vals["service_contract_id"] = contract.id
            if contract and project.cpabooks_shell_nav_contract_id != contract:
                project_vals["cpabooks_shell_nav_contract_id"] = contract.id
            profile = False
            if "service_profile_contract_id" in project._fields:
                profile = project.service_profile_contract_id
            if project_vals:
                project.with_context(**ctx).write(project_vals)
            task_vals = {}
            if main_task.project_id != project:
                task_vals["project_id"] = project.id
            if not main_task.partner_id and project.partner_id:
                task_vals["partner_id"] = project.partner_id.id
            if contract and main_task.service_contract_id != contract:
                task_vals["service_contract_id"] = contract.id
            if (
                profile
                and "service_profile_contract_id" in main_task._fields
                and not main_task.service_profile_contract_id
            ):
                task_vals["service_profile_contract_id"] = profile.id
            if project.crm_lead_id and "crm_id" in main_task._fields and not main_task.crm_id:
                task_vals["crm_id"] = project.crm_lead_id.id
            if task_vals:
                main_task.with_context(**ctx).write(task_vals)
            if contract:
                cvals = {}
                if not contract.source_project_id:
                    cvals["source_project_id"] = project.id
                partner = project.partner_id
                if partner and not contract.customer_id:
                    cvals["customer_id"] = partner.commercial_partner_id.id or partner.id
                if cvals:
                    contract.with_context(**ctx).write(cvals)
        return True

    @api.depends(
        "cpabooks_shell_crm_count",
        "erp_project_cpt_count",
        "cpabooks_shell_cont_order_count",
        "task_count",
        "cpabooks_shell_activity_count",
    )
    def _compute_cpabooks_shell_lvl_nav_captions(self):
        for project in self:
            _cp_shell._cpabooks_shell_assign_lvl_nav(
                project,
                crm=project.cpabooks_shell_crm_count,
                register=project.erp_project_cpt_count,
                cont_order=project.cpabooks_shell_cont_order_count,
                project=1,
                task=project.task_count,
                activity=project.cpabooks_shell_activity_count,
            )

    def action_cpabooks_shell_open_l1_crm(self):
        return self.action_cpabooks_shell_stat_crm()

    def action_cpabooks_shell_open_cont_orders(self):
        self.ensure_one()
        contracts = self._cpabooks_shell_cpt_contracts()
        Line = self.env["erp.service.contract.line"]
        lines = Line.search([("contract_id", "in", contracts.ids)]) if contracts else Line.browse()
        return _cp_shell._cpabooks_shell_form_or_list_action(
            lines,
            "co_erp_tally.erp_service_contract_line_action",
            _("Cont. Order"),
        )

    def action_cpabooks_shell_open_l1_group(self):
        self.ensure_one()
        group = self.customer_group_id
        if not group:
            return _cp_shell._cpabooks_shell_form_or_list_action(
                self.env["res.partner.category"],
                "co_erp_tally.erp_service_customer_group_action",
                _("CPT Group"),
            )
        return group.action_cpabooks_shell_open_l1_group()

    def action_cpabooks_shell_open_l2_register(self):
        self.ensure_one()
        c = self.cpabooks_shell_nav_contract_id
        if not c:
            return _cp_shell._cpabooks_shell_form_or_list_action(
                self.env["erp.service.contract"],
                "co_erp_tally.erp_service_contract_register_action",
                _("CPT Register"),
            )
        return c.action_cpabooks_shell_open_l2_register()

    def action_cpabooks_shell_open_l3_project(self):
        return _cp_shell._cpabooks_shell_form_or_list_action(self, "project.open_view_project_all", _("Project"))

    def action_cpabooks_shell_open_l4_task(self):
        self.ensure_one()
        action = _cp_shell._cpabooks_shell_form_or_list_action(self.task_ids, "project.action_view_task", _("Task"))
        ctx = dict(self.env.context)
        ctx["search_default_my_tasks"] = 0
        action["context"] = ctx
        return action

    def action_cpabooks_shell_open_l5_activity(self):
        self.ensure_one()
        tasks = self.task_ids
        action = _cp_shell._cpabooks_shell_safe_action(
            self.env,
            "co_erp_tally.mail_activity_all_action",
            raise_if_not_found=False,
        )
        action = action.read()[0] if action else {
            "type": "ir.actions.act_window",
            "name": _("Activities"),
            "res_model": "mail.activity",
            "view_mode": "tree,form,pivot,graph",
        }
        action["domain"] = _cp_shell._cpabooks_shell_activity_action_domain_tasks(tasks.ids) if tasks else [("id", "=", 0)]
        return action

    def action_cpabooks_shell_stat_cpts(self):
        return self.action_open_erp_project_cpts()

    def action_cpabooks_shell_stat_tasks(self):
        self.ensure_one()
        action = _cp_shell._cpabooks_shell_form_or_list_action(self.task_ids, "project.action_view_task", _("Tasks"))
        ctx = dict(self.env.context)
        ctx["search_default_my_tasks"] = 0
        action["context"] = ctx
        return action

    def action_cpabooks_shell_stat_activities(self):
        return self.action_cpabooks_shell_open_l5_activity()

    def action_cpabooks_shell_stat_crm(self):
        self.ensure_one()
        Lead = self.env["crm.lead"]
        leads = Lead.browse()
        if self.crm_lead_id:
            leads |= self.crm_lead_id
        if "crm_id" in self._fields and self.crm_id:
            leads |= self.crm_id
        if "project_id" in Lead._fields:
            leads |= Lead.search([("project_id", "=", self.id)])
        return _cp_shell._cpabooks_shell_form_or_list_action(
            leads,
            "crm.crm_lead_action_pipeline",
            _("CRM"),
        )

    def action_cpabooks_shell_create_activity(self):
        self.ensure_one()
        task = self.task_ids[:1]
        if not task:
            raise UserError(_("Create a task on this project first."))
        return task.action_cpabooks_shell_create_activity()

    def action_cpabooks_shell_create_task(self):
        self.ensure_one()
        return _cp_shell._cpabooks_shell_open_task_create_form(self.env, self)

    def action_cpabooks_shell_create_project(self):
        self.ensure_one()
        return self.action_cpabooks_shell_open_l3_project()

    def action_cpabooks_shell_create_register(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("Set a customer on the project first."))
        ctx = _cp_shell._cpabooks_shell_hierarchy_defaults(self)
        action = _cp_shell._cpabooks_shell_safe_action(self.env, "co_erp_tally.erp_service_contract_register_action").read()[0]
        return _cp_shell._cpabooks_shell_merge_action_context(action, ctx, target="current", view_mode="form")

    def action_cpabooks_shell_create_group(self):
        self.ensure_one()
        if self.customer_group_id:
            return self.customer_group_id.action_cpabooks_shell_open_l1_group()
        action = _cp_shell._cpabooks_shell_safe_action(self.env, "co_erp_tally.erp_service_customer_group_action").read()[0]
        action.update({"view_mode": "form", "views": [(False, "form")], "target": "current"})
        return action

    def action_cpabooks_convert_to(self, target_type):
        """Open create wizard prefilled from this project (L1–L6 hierarchy)."""
        self.ensure_one()
        valid = {
            "crm",
            "project",
            "task",
            "cpt_register",
            "cpt_cont_order",
            "cpt_invoice",
            "cpt_payment",
            "invoice",
            "activity",
        }
        if target_type not in valid:
            raise UserError(_("Unknown convert target: %s") % target_type)
        if target_type == "project":
            raise UserError(_("Already on a project record."))
        if target_type == "task":
            return self.action_cpabooks_shell_create_task()
        if target_type in ("cpt_invoice", "cpt_payment", "invoice"):
            contract = self.service_contract_id
            if not contract:
                raise UserError(_("Create a CPT register on this project before opening invoices or receipts."))
            cpt_target = "cpt_invoice" if target_type in ("cpt_invoice", "invoice") else "cpt_payment"
            return contract.action_cpabooks_cpt_convert_to(cpt_target)
        if target_type == "cpt_cont_order" and self.service_contract_id:
            return self.service_contract_id.action_cpabooks_cpt_convert_to("cpt_cont_order")
        return _cp_shell._cpabooks_shell_open_create_wizard(self, target_type)

    def action_regenerate_all_task_tid(self):
        """Re-assign global TID-YY-00-NNN by create date + per-project Sr."""
        updated = self.env["project.task"]._erp_bulk_migrate_tasks_to_monthly_tid()
        self.env["project.task"]._erp_renumber_project_sr_tid(self.ids)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Task IDs (TID)"),
                "message": _("Global TID (TID-YY-00-NNN) updated for %s task(s).") % updated,
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    def _erp_service_pick_cpt_owner_task(self, tasks, contract):
        """Prefer the task that holds this CPT as primary Many2one; else lowest id."""
        primary = tasks.filtered(lambda t, c=contract: t.service_contract_id == c).sorted("id")
        return primary[:1] or tasks.sorted("id")[:1]

    def action_erp_service_cleanup_duplicate_task_cpts(self):
        """Leave one task per (project, CPT); clear stray links on other tasks in the same project."""
        ctx = dict(
            skip_erp_service_rollup=True,
            skip_profile_link_sync=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
        )
        for project in self:
            contracts = project.task_ids.mapped("service_contract_id") | project.task_ids.mapped("linked_cpt_ids")
            for contract in contracts:
                candidates = project.task_ids.filtered(
                    lambda t, c=contract: t.service_contract_id == c or c in t.linked_cpt_ids,
                )
                if len(candidates) <= 1:
                    continue
                keeper = project._erp_service_pick_cpt_owner_task(candidates, contract)
                keeper_task = keeper[:1]
                for task in candidates - keeper_task:
                    w = {"linked_cpt_ids": [(3, contract.id)]}
                    if task.service_contract_id == contract:
                        w["service_contract_id"] = False
                        w["service_profile_contract_id"] = False
                    task.with_context(**ctx).write(w)
        return True

    @api.model
    def _get_or_create_service_location(self, location_name):
        if not location_name:
            return self.env["erp.service.location"]
        location = self.env["erp.service.location"].search([("name", "=", location_name)], limit=1)
        if not location:
            location = self.env["erp.service.location"].create({"name": location_name})
        return location

    def _erp_service_customer_partner(self):
        """Customer shown on tasks: project partner, else CRM opportunity partner."""
        self.ensure_one()
        if self.partner_id:
            return self.partner_id.commercial_partner_id or self.partner_id
        lead = self.crm_lead_id or (self.crm_id if "crm_id" in self._fields else self.env["crm.lead"])
        if lead and lead.partner_id:
            return lead.partner_id.commercial_partner_id or lead.partner_id
        return self.env["res.partner"]

    @api.onchange("crm_lead_id", "crm_id")
    def _onchange_crm_lead_sync_project_partner(self):
        for project in self:
            if project.partner_id:
                continue
            lead = project.crm_lead_id or (project.crm_id if "crm_id" in project._fields else False)
            if lead and lead.partner_id:
                project.partner_id = lead.partner_id.commercial_partner_id or lead.partner_id

    @api.onchange("partner_id")
    def _onchange_partner_id_service_location(self):
        for project in self:
            if project.service_location_id or not project.partner_id:
                continue
            partner = project.partner_id.commercial_partner_id or project.partner_id
            location_name = partner.state_id.name or partner.city
            if location_name:
                project.service_location_id = project._get_or_create_service_location(location_name)

    def _get_project_rollup_amounts(self):
        self.ensure_one()
        tasks = self.task_ids
        task_amount = sum(tasks.mapped("service_amount")) or sum((getattr(task, "amount", 0.0) or 0.0) for task in tasks)
        task_yearly = sum(tasks.mapped("service_yearly_amount")) or sum((getattr(task, "amount_per_year", 0.0) or 0.0) for task in tasks)
        return {
            "service_amount": task_amount or self.service_amount or getattr(self, "contract_amount", 0.0),
            "service_yearly_amount": task_yearly or task_amount or self.service_yearly_amount or getattr(self, "amount_per_year", 0.0),
            "service_amount_paid": sum(tasks.mapped("service_amount_paid")) or 0.0,
            "service_amount_due": sum(tasks.mapped("service_amount_due")) or 0.0,
            "service_monthly_amount": sum(tasks.mapped("service_monthly_amount")) or (
                (getattr(self, "amount_per_year", 0.0) or task_yearly or task_amount) / 12.0 if (getattr(self, "amount_per_year", 0.0) or task_yearly or task_amount) else 0.0
            ),
        }

    @api.model
    def _erp_service_project_name_as_customer_enabled(self):
        UiConfig = self.env.get("erp.service.ui.configuration")
        if not UiConfig:
            return False
        return UiConfig.project_name_as_customer_enabled()

    @api.model
    def _erp_service_partner_from_project_name(self, project_name, company=None):
        name = (project_name or "").strip()
        if not name:
            return self.env["res.partner"]
        company = company or self.env.company
        Partner = self.env["res.partner"].sudo()
        domain = [
            ("name", "=", name),
            "|",
            ("company_id", "=", False),
            ("company_id", "=", company.id),
        ]
        partner = Partner.search(domain, order="id", limit=1)
        if partner:
            return partner
        partner_vals = {
            "name": name,
            "is_company": True,
            "company_type": "company",
            "company_id": company.id,
        }
        if "customer_rank" in Partner._fields:
            partner_vals["customer_rank"] = 1
        elif "customer" in Partner._fields:
            partner_vals["customer"] = True
        return Partner.with_context(default_type="contact").create(partner_vals)

    def _erp_service_apply_project_name_as_customer(self):
        """Set project customer (and blank task customers) from project name."""
        Task = self.env["project.task"].sudo()
        stats = {"updated": 0, "partners_created": 0, "tasks_updated": 0}
        Partner = self.env["res.partner"].sudo()
        for project in self.with_context(active_test=False):
            if project.partner_id or not (project.name or "").strip():
                continue
            name = (project.name or "").strip()
            company = project.company_id or self.env.company
            domain = [
                ("name", "=", name),
                "|",
                ("company_id", "=", False),
                ("company_id", "=", company.id),
            ]
            existing = Partner.search(domain, order="id", limit=1)
            partner = existing or project._erp_service_partner_from_project_name(name, company)
            if not partner:
                continue
            if not existing:
                stats["partners_created"] += 1
            project.with_context(
                skip_erp_service_rollup=True,
                skip_profile_link_sync=True,
                skip_erp_service_project_customer_fill=True,
            ).write({"partner_id": partner.id})
            stats["updated"] += 1
            task_updates = Task.search([
                ("project_id", "=", project.id),
                ("partner_id", "=", False),
            ])
            if task_updates:
                task_updates.with_context(skip_erp_service_project_customer_fill=True).write({
                    "partner_id": partner.id,
                })
                stats["tasks_updated"] += len(task_updates)
        return stats

    @api.model
    def action_convert_blank_customers_from_project_names(self):
        projects = self.with_context(active_test=False).search([
            ("partner_id", "=", False),
            ("name", "!=", False),
        ])
        return projects._erp_service_apply_project_name_as_customer()

    def _erp_service_maybe_fill_customer_from_project_name(self):
        if self.env.context.get("skip_erp_service_project_customer_fill"):
            return
        if not self._erp_service_project_name_as_customer_enabled():
            return
        to_fill = self.with_context(active_test=False).filtered(
            lambda rec: not rec.partner_id and (rec.name or "").strip()
        )
        if to_fill:
            to_fill._erp_service_apply_project_name_as_customer()

    def _sync_service_financials(self):
        for project in self:
            rollup_amounts = project._get_project_rollup_amounts()
            vals = {
                "service_contract_id": project.service_contract_id.id or project.service_profile_contract_id.profile_id.id or False,
                "service_profile_contract_id": project.service_profile_contract_id.id or project.task_ids[:1].service_profile_contract_id.id or False,
            }
            vals.update(rollup_amounts)
            dirty = False
            for key, new_val in vals.items():
                if key not in project._fields:
                    continue
                old_val = project[key]
                if hasattr(old_val, "id"):
                    old_val = old_val.id if old_val else False
                if isinstance(new_val, float) or isinstance(old_val, float):
                    if abs((old_val or 0.0) - (new_val or 0.0)) > 0.005:
                        dirty = True
                        break
                elif old_val != new_val:
                    dirty = True
                    break
            if dirty:
                project.with_context(skip_erp_service_rollup=True).write(vals)
        self.mapped("service_profile_contract_id")._sync_financials()
        self.mapped("service_contract_id")._sync_contract_financials()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "crm_id" in vals and "crm_lead_id" not in vals:
                vals["crm_lead_id"] = vals["crm_id"]
            elif "crm_lead_id" in vals and "crm_id" not in vals:
                vals["crm_id"] = vals["crm_lead_id"]
            partner_id = vals.get("partner_id")
            if partner_id and not vals.get("service_location_id"):
                partner = self.env["res.partner"].browse(partner_id)
                location_name = partner.state_id.name or partner.city
                if location_name:
                    vals["service_location_id"] = self._get_or_create_service_location(location_name).id
            if vals.get("service_profile_contract_id") and not vals.get("service_contract_id"):
                service_profile_contract = self.env["erp.service.profile.contract"].browse(vals["service_profile_contract_id"])
                vals["service_contract_id"] = service_profile_contract.profile_id.id
            if vals.get("crm_lead_id") and not vals.get("service_contract_id"):
                profile = self.env["erp.service.contract"].search([("crm_lead_id", "=", vals["crm_lead_id"])], limit=1)
                if profile:
                    vals["service_contract_id"] = profile.id
            if vals.get("service_contract_id") and not vals.get("partner_id"):
                contract = self.env["erp.service.contract"].browse(vals["service_contract_id"])
                if contract.customer_id:
                    vals["partner_id"] = contract.customer_id.id
            if not vals.get("partner_id"):
                lead_id = vals.get("crm_lead_id") or vals.get("crm_id")
                if lead_id:
                    lead = self.env["crm.lead"].browse(lead_id)
                    if lead.partner_id:
                        vals["partner_id"] = (lead.partner_id.commercial_partner_id or lead.partner_id).id
        projects = super().create(vals_list)
        projects._erp_service_maybe_fill_customer_from_project_name()
        projects._sync_service_financials()
        return projects

    def write(self, vals):
        vals = dict(vals)
        if "crm_id" in vals and "crm_lead_id" not in vals:
            vals["crm_lead_id"] = vals["crm_id"]
        elif "crm_lead_id" in vals and "crm_id" not in vals:
            vals["crm_id"] = vals["crm_lead_id"]
        if vals.get("service_profile_contract_id") and not vals.get("service_contract_id"):
            service_profile_contract = self.env["erp.service.profile.contract"].browse(vals["service_profile_contract_id"])
            vals["service_contract_id"] = service_profile_contract.profile_id.id
        if not vals.get("partner_id") and (vals.get("crm_lead_id") or vals.get("crm_id")):
            lead = self.env["crm.lead"].browse(vals.get("crm_lead_id") or vals.get("crm_id"))
            if lead.partner_id:
                vals["partner_id"] = (lead.partner_id.commercial_partner_id or lead.partner_id).id
        if vals.get("partner_id") and not vals.get("service_location_id"):
            partner = self.env["res.partner"].browse(vals["partner_id"])
            location_name = partner.state_id.name or partner.city
            if location_name:
                vals["service_location_id"] = self._get_or_create_service_location(location_name).id
        contracts = self.mapped("service_contract_id")
        service_profile_contracts = self.mapped("service_profile_contract_id")
        if vals.get("partner_id") and not self.env.context.get("skip_profile_link_sync"):
            # Customer changed on the project: give the CPT and its contract lines (CONT.xxxx) the new
            # customer BEFORE saving. Otherwise a nested project write during the save re-syncs from the
            # CPT and the old customer comes back ("customer resumes back").
            new_partner = self.env["res.partner"].browse(vals["partner_id"])
            new_partner = new_partner.commercial_partner_id or new_partner
            for project in self:
                cpt = project.service_contract_id
                if cpt and cpt.customer_id != new_partner:
                    cpt.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write(
                        {"customer_id": new_partner.id})
                lines = project.service_profile_contract_id
                if cpt:
                    lines |= self.env["erp.service.profile.contract"].search([("profile_id", "=", cpt.id)])
                lines = lines.filtered(lambda line: line.customer_id != new_partner)
                if lines:
                    lines.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write(
                        {"customer_id": new_partner.id})
        result = super().write(vals)
        if (
            vals.get("erp_project_type") in ("expense", "other")
            and not self.env.context.get("skip_forecast_project_type_cascade")
        ):
            tasks = self.env["project.task"].with_context(active_test=False).search([
                ("project_id", "in", self.ids),
            ])
            to_set = tasks.filtered(lambda task: task.erp_task_type != vals["erp_project_type"])
            if to_set:
                to_set.with_context(
                    skip_erp_service_rollup=True,
                    skip_forecast_project_cascade=True,
                    mail_notrack=True,
                    tracking_disable=True,
                ).write({"erp_task_type": vals["erp_project_type"]})
            if vals.get("erp_project_type") == "other":
                self.env["erp.forecast"]._unlink_forecast_lines_for_tasks(tasks)
        if (
            "active" in vals
            and not vals.get("active")
            and not self.env.context.get("skip_forecast_project_cascade")
        ):
            tasks = self.env["project.task"].with_context(active_test=False).search([
                ("project_id", "in", self.ids),
            ])
            live_tasks = tasks.filtered("active")
            if live_tasks:
                live_tasks.with_context(
                    skip_forecast_line_sync=True,
                    skip_erp_service_rollup=True,
                    skip_forecast_project_cascade=True,
                    mail_notrack=True,
                    tracking_disable=True,
                ).write({"active": False})
            if tasks:
                self.env["erp.forecast"]._unlink_forecast_lines_for_tasks(tasks)
        if not self.env.context.get("skip_erp_service_project_customer_fill"):
            if self._erp_service_project_name_as_customer_enabled() and not vals.get("partner_id"):
                if not vals or "name" in vals:
                    self._erp_service_maybe_fill_customer_from_project_name()
        if "partner_id" in vals:
            for project in self.filtered(lambda rec: rec.service_contract_id and vals.get("partner_id")):
                contract = project.service_contract_id
                partner = project.partner_id.commercial_partner_id or project.partner_id
                if partner and contract.customer_id != partner:
                    contract.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write({"customer_id": partner.id})
            # Push project customer onto tasks (Customer + Partner's Partner when it matched old customer)
            if vals.get("partner_id") and not self.env.context.get("skip_project_partner_task_sync"):
                Task = self.env["project.task"].with_context(
                    active_test=False,
                    skip_erp_service_rollup=True,
                    mail_notrack=True,
                    tracking_disable=True,
                )
                for project in self:
                    partner = project.partner_id.commercial_partner_id or project.partner_id
                    if not partner:
                        continue
                    tasks = Task.search([("project_id", "=", project.id)])
                    for task in tasks:
                        tw = {}
                        if task.partner_id != partner:
                            tw["partner_id"] = partner.id
                        if "erp_partners_partner_id" in task._fields:
                            pp = task.erp_partners_partner_id
                            # Update PP when empty or still equal to previous/current customer
                            if not pp or pp == task.partner_id or pp == partner:
                                if pp != partner:
                                    tw["erp_partners_partner_id"] = partner.id
                        if tw:
                            task.write(tw)
        elif "service_contract_id" in vals:
            for project in self.filtered(lambda rec: rec.service_contract_id and not rec.partner_id and rec.service_contract_id.customer_id):
                project.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({"partner_id": project.service_contract_id.customer_id.id})
        if not self.env.context.get("skip_erp_service_rollup"):
            self._sync_service_financials()
            (contracts | self.mapped("service_contract_id"))._sync_contract_financials()
            (service_profile_contracts | self.mapped("service_profile_contract_id"))._sync_financials()
        return result

    def action_view_tasks(self):
        action = super().action_view_tasks()
        tree_view = self.env.ref("project.view_task_tree2", raise_if_not_found=False)
        form_view = self.env.ref("project.view_task_form2", raise_if_not_found=False)
        action["view_mode"] = "tree,form"
        action["views"] = [(view.id, mode) for view, mode in ((tree_view, "tree"), (form_view, "form")) if view]
        ctx = dict(self.env.context)
        if action.get("context"):
            try:
                import ast
                ctx.update(ast.literal_eval(action["context"]) if isinstance(action["context"], str) else action["context"])
            except Exception:
                pass
        ctx.update({
            "search_default_group_by_project": 0,
            "search_default_my_tasks": 0,
            "group_by": ["contract_scope_id"],
        })
        action["context"] = ctx
        action["domain"] = [("project_id", "=", self.id)]
        return action

    def action_close_activities_until_date(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Close Activities",
            "res_model": "erp.service.activity.close.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_project_id": self.id,
                "default_close_until_date": fields.Date.context_today(self),
            },
        }

    def action_open_task_wizard(self):
        """List / menu — blank wizard, or from selected tasks when called with active_ids."""
        return self.env["project.task"].action_open_task_wizard_from_list(
            self.env.context.get("active_ids") if self.env.context.get("active_model") == "project.task" else []
        )

    def action_cpt_create_task_step(self):
        self.ensure_one()
        Scope = self.env["erp.service.contract.scope"].sudo()
        Scope._ensure_default_scope_setup()
        lead = self.crm_lead_id
        if lead:
            task = lead._ensure_task_for_cpt(self)
        else:
            Task = self.env["project.task"].with_context(active_test=False)
            task = Task.search([("project_id", "=", self.id)], order="id desc", limit=1)
            scope = self.crm_lead_id.erp_service_scope_id or Task._get_default_scope()
            if task:
                updates = {}
                if not task.partner_id and self.partner_id:
                    updates["partner_id"] = self.partner_id.id
                if scope and not task.contract_scope_id:
                    updates["contract_scope_id"] = scope.id
                if not task.name:
                    updates["name"] = self.name
                if updates:
                    task.write(updates)
            else:
                task = Task.create({
                    "name": self.name,
                    "project_id": self.id,
                    "partner_id": self.partner_id.id or False,
                    "contract_scope_id": scope.id if scope else False,
                    "service_amount": self.service_amount or 0.0,
                    "next_billing_date": fields.Date.context_today(self),
                })
        return {
            "type": "ir.actions.act_window",
            "name": _("Task"),
            "res_model": "project.task",
            "res_id": task.id,
            "view_mode": "form",
            "views": [(self.env.ref("project.view_task_form2").id, "form")],
            "target": "current",
        }

    def action_erp_service_archive(self):
        self.write({"active": False})
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_erp_service_delete(self):
        self.unlink()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_erp_service_close(self):
        closed_state = self.env["erp.service.project.state"].search([("name", "in", ["Closed", "Done"])], limit=1)
        vals = {"project_state_id": closed_state.id} if closed_state else {"active": False}
        self.write(vals)
        return {"type": "ir.actions.client", "tag": "reload"}

    def _mark_service_activities_done(self, activities):
        for activity in activities.exists():
            if hasattr(activity, "activity_done"):
                activity.activity_done()
            elif hasattr(activity, "_action_done"):
                activity._action_done()
            else:
                activity.write({"active": False})

    def init(self):
        from odoo.addons.co_erp_tally.erp_services.hooks import ensure_account_analytic_line_timesheet_columns
        ensure_account_analytic_line_timesheet_columns(self._cr)
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'project_project'
              AND column_name IN ('service_contract_id', 'service_profile_contract_id', 'activity_close_until_date')
        """)
        project_columns = {row[0] for row in self._cr.fetchall()}
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'project_task'
              AND column_name IN (
                  'service_contract_id',
                  'service_profile_contract_id',
                  'activity_close_until_date',
                  'esd_payment_date'
              )
        """)
        task_columns = {row[0] for row in self._cr.fetchall()}
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'erp_service_contract'
              AND column_name = 'esd_payment_date'
        """)
        contract_esd_column = bool(self._cr.fetchone())
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'erp_service_contract_line'
              AND column_name = 'esd_payment_date'
        """)
        contract_line_esd_column = bool(self._cr.fetchone())
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'mail_activity'
              AND column_name IN (
                  'is_sample_data',
                  'erp_vat_scope_name',
                  'erp_vat_is_filing',
                  'erp_vat_stagger',
                  'erp_vat_bucket_group',
                  'erp_vat_bucket_label'
              )
        """)
        activity_columns = {row[0] for row in self._cr.fetchall()}
        if (
            "service_contract_id" not in project_columns
            or "service_profile_contract_id" not in project_columns
            or "activity_close_until_date" not in project_columns
            or "service_contract_id" not in task_columns
            or "service_profile_contract_id" not in task_columns
            or "activity_close_until_date" not in task_columns
            or "esd_payment_date" not in task_columns
            or not contract_esd_column
            or not contract_line_esd_column
            or "is_sample_data" not in activity_columns
            or "erp_vat_scope_name" not in activity_columns
            or "erp_vat_is_filing" not in activity_columns
            or "erp_vat_stagger" not in activity_columns
            or "erp_vat_bucket_group" not in activity_columns
            or "erp_vat_bucket_label" not in activity_columns
        ):
            return
        # Financial sync removed from init(): it scanned all projects on every upgrade.


class ProjectTask(models.Model):
    _inherit = "project.task"

    # Odoo default filters stages by project_id — ERP statuses are global for all tasks.
    stage_id = fields.Many2one(domain=[])
    state = fields.Selection(
        selection_add=[("in_progress", "In Progress")],
        default="todo",
    )
    period = fields.Selection(
        selection_add=[("half_year", "Half Yearly")],
    )
    next_action = fields.Text(string="Next Action")
    erp_stagger_repeat = fields.Integer(string="Repeat stagger", default=4)

    def _register_hook(self):
        super()._register_hook()
        cr = self.env.cr
        if table_exists(cr, "project_task"):
            if not column_exists(cr, "project_task", "erp_process_by_id"):
                create_column(cr, "project_task", "erp_process_by_id", "int4")
            if not column_exists(cr, "project_task", "erp_checked_by_id"):
                create_column(cr, "project_task", "erp_checked_by_id", "int4")
            if not column_exists(cr, "project_task", "erp_approved_by_id"):
                create_column(cr, "project_task", "erp_approved_by_id", "int4")
            if not column_exists(cr, "project_task", "erp_approval_step"):
                create_column(cr, "project_task", "erp_approval_step", "varchar")
            if not column_exists(cr, "project_task", "erp_stagger_repeat"):
                create_column(cr, "project_task", "erp_stagger_repeat", "int4")
                cr.execute("UPDATE project_task SET erp_stagger_repeat = 4 WHERE erp_stagger_repeat IS NULL")
        try:
            from . import planning_slot as _ps

            _ps.install_planning_slot_soft_constraint(self.env)
        except Exception:
            # Community / no planning.slot — ignore
            pass

    def _erp_repair_planning_slots_for_tasks(self):
        """Fix planning.slot project mismatch before/after task writes (CPT link save)."""
        if not self.ids or "planning.slot" not in self.env:
            return
        PlanningSlot = self.env["planning.slot"].sudo()
        # Incomplete / stub planning (no OEEL fields) — never block module install/upgrade.
        if "task_id" not in PlanningSlot._fields:
            return
        try:
            from . import planning_slot as _ps

            _ps.install_planning_slot_soft_constraint(self.env)
        except Exception:
            return
        if not hasattr(PlanningSlot, "_repair_task_project_mismatch"):
            return
        slot_ids = PlanningSlot.search([("task_id", "in", self.ids)]).ids
        if slot_ids:
            PlanningSlot._repair_task_project_mismatch(slot_ids=slot_ids)

    @api.model
    def default_get(self, fields_list):
        """When a task is created from a parent record, inherit project/customer/CPT defaults."""
        res = super().default_get(fields_list)
        ctx = self.env.context
        mapping = [
            ("project_id", "default_project_id"),
            ("partner_id", "default_partner_id"),
            ("customer_group_id", "default_customer_group_id"),
            ("service_contract_id", "default_service_contract_id"),
            ("contract_scope_id", "default_contract_scope_id"),
            ("service_amount", "default_service_amount"),
            ("user_id", "default_user_id"),
        ]
        if "crm_id" in self._fields:
            mapping.append(("crm_id", "default_crm_id"))
        for field, ctx_key in mapping:
            if field in fields_list and not res.get(field) and ctx.get(ctx_key):
                res[field] = ctx[ctx_key]
        if not res.get("project_id"):
            if ctx.get("default_project_id"):
                res["project_id"] = ctx["default_project_id"]
            elif ctx.get("active_model") == "project.project" and ctx.get("active_id"):
                res["project_id"] = ctx["active_id"]
        project = self.env["project.project"].browse(res.get("project_id")).exists()
        config = self.env["erp.service.ui.configuration"].sudo().get_default_config()
        if "erp_process_by_id" in fields_list and not res.get("erp_process_by_id") and config.process_by_user_id:
            res["erp_process_by_id"] = config.process_by_user_id.id
        if "erp_checked_by_id" in fields_list and not res.get("erp_checked_by_id") and config.checked_by_user_id:
            res["erp_checked_by_id"] = config.checked_by_user_id.id
        if "erp_approved_by_id" in fields_list and not res.get("erp_approved_by_id") and config.approved_by_user_id:
            res["erp_approved_by_id"] = config.approved_by_user_id.id
        if "erp_approval_step" in fields_list and not res.get("erp_approval_step"):
            res["erp_approval_step"] = "process"
        if project:
            for field, value in _cp_shell._cpabooks_shell_task_vals_from_project(project).items():
                if value in (False, None, ""):
                    continue
                if field in self._fields and not res.get(field):
                    res[field] = value
            if "erp_task_type" in fields_list and not res.get("erp_task_type"):
                res["erp_task_type"] = project.erp_project_type or "income"
        if not res.get("name"):
            if ctx.get("default_name"):
                res["name"] = ctx["default_name"]
            elif project:
                res["name"] = project.display_name or project.name
        contract = self.env["erp.service.contract"].browse(
            res.get("service_contract_id") or ctx.get("default_service_contract_id")
        ).exists()
        if contract:
            # Inv. Frequency is NOT copied from CPT — tasks keep their own (Load task info / manual).
            if "service_amount" in fields_list and not res.get("service_amount"):
                res["service_amount"] = contract.contract_amount or 0.0
            if "service_monthly_amount" in fields_list and not res.get("service_monthly_amount"):
                res["service_monthly_amount"] = contract.monthly_amount or 0.0
            if "service_quarterly_amount" in fields_list and not res.get("service_quarterly_amount"):
                res["service_quarterly_amount"] = contract.quarterly_amount or 0.0
            if "service_yearly_amount" in fields_list and not res.get("service_yearly_amount"):
                res["service_yearly_amount"] = contract.yearly_amount or 0.0
            if "contract_scope_id" in fields_list and not res.get("contract_scope_id") and contract.contract_scope_id:
                res["contract_scope_id"] = contract.contract_scope_id.id
        return res

    @api.model
    def name_create(self, name):
        if self.env.context.get("cpabooks_shell_task_picker"):
            project_id = self.env.context.get("default_project_id")
            if not project_id:
                raise UserError(_("Set a project on this CPT register before creating a task."))
            vals = {"name": name, "project_id": project_id}
            if self.env.context.get("default_service_contract_id"):
                vals["service_contract_id"] = self.env.context["default_service_contract_id"]
            if self.env.context.get("default_contract_scope_id"):
                vals["contract_scope_id"] = self.env.context["default_contract_scope_id"]
            contract = self.env["erp.service.contract"].browse(
                vals.get("service_contract_id")
            ).exists()
            if contract:
                vals.setdefault("service_amount", contract.contract_amount or 0.0)
                vals.setdefault("service_monthly_amount", contract.monthly_amount or 0.0)
                vals.setdefault("service_quarterly_amount", contract.quarterly_amount or 0.0)
                vals.setdefault("service_yearly_amount", contract.yearly_amount or 0.0)
                if not vals.get("contract_scope_id") and contract.contract_scope_id:
                    vals["contract_scope_id"] = contract.contract_scope_id.id
            task = self.with_context(skip_registration_documents=True).create(vals)
            return task.name_get()[0]
        return super().name_create(name)

    def name_get(self):
        if self.env.context.get("cpabooks_shell_task_picker"):
            result = []
            stagger_field = self.fields_get(["stagger_type"]).get("stagger_type", {})
            stagger_labels = dict(stagger_field.get("selection") or [])
            for task in self:
                amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
                scope = task.contract_scope_id.display_name if task.contract_scope_id else ""
                stagger = stagger_labels.get(task.stagger_type, "") if task.stagger_type else ""
                parts = [p for p in (scope, stagger, "%.2f" % amount if amount else "") if p]
                label = task.name or _("Task")
                if parts:
                    label = "%s — %s" % (label, " | ".join(parts))
                result.append((task.id, label))
            return result
        return super().name_get()

    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = list(args or [])
        if self.env.context.get("mail_activity_limit_task_by_project"):
            project_id = self.env.context.get("activity_filter_project_id") or self.env.context.get("default_project_id")
            if isinstance(project_id, (list, tuple)):
                project_id = project_id[0] if project_id else False
            try:
                project_id = int(project_id)
            except (TypeError, ValueError):
                project_id = 0
            if project_id:
                args = [("project_id", "=", project_id)] + [
                    item for item in args
                    if not (isinstance(item, (list, tuple)) and item and item[0] == "project_id")
                ]
            else:
                args = [("id", "=", 0)]
        return super().name_search(name, args, operator, limit)

    @api.onchange("project_id")
    def _onchange_erp_task_type_from_project(self):
        for task in self:
            project = task.project_id
            if project and getattr(project, "erp_project_type", False) in ("expense", "other"):
                task.erp_task_type = project.erp_project_type

    partner_id = fields.Many2one(
        "res.partner",
        string="Customer Partner",
        compute="_compute_partner_id",
        store=True,
        readonly=True,
        required=False,
        domain=[],
        index=True,
    )
    customer_group_id = fields.Many2one("res.partner.category", string="Customer Group Name")
    customer_group_name = fields.Char(string="Customer Group Name")
    service_contract_id = fields.Many2one("erp.service.contract", string="Profile", index=True)
    linked_cpt_ids = fields.Many2many(
        "erp.service.contract",
        "erp_service_task_linked_cpt_rel",
        "task_id",
        "contract_id",
        string="All CPTs",
        copy=False,
        help="All CPT numbers linked to this task (multiple CPT creates supported).",
    )
    service_profile_contract_id = fields.Many2one("erp.service.profile.contract", string="Contract", index=True)
    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope name")
    # Resolved CPT scope (Web Studio / legacy views use this name; keep on core task extend so it always exists).
    cpabooks_shell_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        compute="_compute_cpabooks_shell_scope_id",
        string="Scope name (CPT)",
    )
    currency_id = fields.Many2one(related="company_id.currency_id", readonly=True)
    service_amount = fields.Monetary(string="Cont. Amount", currency_field="currency_id")
    cpabooks_score_cont_amount = fields.Monetary(
        string="Cont. Amount",
        currency_field="currency_id",
        compute="_compute_cpabooks_score_cont_amount",
        help="Display-only copy for Task Score. The form must not repeat service_amount.",
    )
    service_amount_paid = fields.Monetary(string="Paid Amount", currency_field="currency_id", default=0.0)
    service_amount_due = fields.Monetary(
        string="Balance",
        currency_field="currency_id",
        compute="_compute_service_amount_due",
        store=True,
    )
    service_monthly_amount = fields.Monetary(string="Monthly Amount", currency_field="currency_id")
    service_quarterly_amount = fields.Monetary(string="Quarterly Amount", currency_field="currency_id")
    service_yearly_amount = fields.Monetary(string="Yearly Amount", currency_field="currency_id")
    cpt_zero_select = fields.Boolean(string="Select", default=False, store=False)
    service_activity_count = fields.Integer(string="Linked Activities", compute="_compute_service_activity_count")
    all_activity_ids = fields.Many2many("mail.activity", compute="_compute_all_activity_ids", string="Activities")
    next_service_due = fields.Date(string="Task Due", compute="_compute_next_service_due", store=True)
    next_billing_date = fields.Date(string="Next Billing Date", default=lambda self: self._default_next_billing_date())
    contract_repeat_count = fields.Integer(
        string="Repeat",
        default=1,
        help="How many times Cont. Amount is placed in Budget CY, starting from Due Date. "
             "Use 1–12. Defaults: CT Filing = 1, VAT Filing = 4.",
    )
    actual_service_hours = fields.Float(string="Actual Hours", compute="_compute_actual_service_hours")
    is_sample_data = fields.Boolean(copy=False)
    activity_close_until_date = fields.Date(string="Close Activities Until")
    auto_generate_activities = fields.Boolean(
        string="Auto-generate activities",
        default=False,
        help="When enabled, bulk activity generation may create scheduled activities for this task.",
    )
    erp_task_status = fields.Selection(
        [
            ("todo", "To Do"),
            ("in_progress", "In Progress"),
            ("done", "Done"),
            ("hold", "Hold"),
            ("follow_up", "Follow Up"),
            ("cancelled", "Cancelled"),
            ("undefined", "Undefined"),
            ("other", "Other"),
        ],
        string="Status",
        compute="_compute_erp_task_status",
        inverse="_inverse_erp_task_status",
        store=True,
        index=True,
    )
    cpabooks_task_ia = fields.Selection(
        [("active", "Active"), ("inactive", "Inactive")],
        string="Task IA",
        compute="_compute_cpabooks_task_ia",
        inverse="_inverse_cpabooks_task_ia",
    )
    erp_cpt_list_sr = fields.Integer(
        string="Sr.",
        compute="_compute_erp_cpt_list_sr",
    )
    cpabooks_cpt_inv_frequency = fields.Selection(
        related="service_contract_id.invoice_frequency",
        string="Inv. Freq.",
        readonly=True,
    )

    @api.depends("active")
    def _compute_cpabooks_task_ia(self):
        for task in self:
            task.cpabooks_task_ia = "active" if task.active else "inactive"

    def _inverse_cpabooks_task_ia(self):
        for task in self:
            want_active = task.cpabooks_task_ia != "inactive"
            if bool(task.active) != want_active:
                task.active = want_active

    @api.depends("service_contract_id", "service_contract_id.task_ids")
    def _compute_erp_cpt_list_sr(self):
        def _sr_sort_key(task):
            tid = task.id
            if isinstance(tid, int):
                return (0, tid)
            origin = getattr(tid, "origin", None)
            if isinstance(origin, int):
                return (1, origin)
            return (2, id(task))

        by_contract = {}
        for task in self:
            contract = task.service_contract_id
            if not contract:
                task.erp_cpt_list_sr = 0
                continue
            # NewId contracts are not hashable like ints — group stably
            cid = contract.id if isinstance(contract.id, int) else id(contract)
            if cid not in by_contract:
                siblings = contract.task_ids.sorted(key=_sr_sort_key)
                by_contract[cid] = {t.id: index for index, t in enumerate(siblings, 1)}
            task.erp_cpt_list_sr = by_contract[cid].get(task.id, 0)

    @api.depends("stage_id", "stage_id.name")
    def _compute_erp_task_status(self):
        for task in self:
            name = (task.stage_id.name or "").strip().lower()
            if name in ("to do", "todo"):
                task.erp_task_status = "todo"
            elif name in ("in progress", "progress", "ongoing", "pending"):
                task.erp_task_status = "in_progress"
            elif name in ("done", "completed", "complete"):
                task.erp_task_status = "done"
            elif name in ("hold", "on hold"):
                task.erp_task_status = "hold"
            elif name in ("follow up", "follow-up", "followup"):
                task.erp_task_status = "follow_up"
            elif name in ("cancelled", "canceled", "cancel"):
                task.erp_task_status = "cancelled"
            elif name in ("undefined",):
                task.erp_task_status = "undefined"
            else:
                task.erp_task_status = "other"

    def _inverse_erp_task_status(self):
        """Form Status dropdown → real project.task.type (avoid blank Many2one)."""
        status_to_stage = {
            "todo": "To Do",
            "in_progress": "In Progress",
            "done": "Done",
            "hold": "Hold",
            "follow_up": "Follow Up",
            "cancelled": "Cancelled",
            "undefined": "Undefined",
        }
        for task in self:
            stage_name = status_to_stage.get(task.erp_task_status)
            if not stage_name:
                continue
            if hasattr(task, "_erp_apply_service_stage"):
                task._erp_apply_service_stage(stage_name)
            else:
                stage = task._erp_service_stage_by_name(stage_name) if hasattr(
                    task, "_erp_service_stage_by_name"
                ) else False
                if not stage:
                    stage = self.env["project.task.type"].search(
                        [("name", "=", stage_name)], order="sequence,id", limit=1
                    )
                if stage and task.stage_id != stage:
                    task.with_context(
                        skip_erp_activity_stage_sync=True,
                        skip_activity_task_status=True,
                    ).write({"stage_id": stage.id})

    @api.depends(
        "project_id",
        "project_id.partner_id",
        "project_id.crm_lead_id",
        "project_id.crm_lead_id.partner_id",
        "project_id.crm_id",
        "project_id.crm_id.partner_id",
        "erp_task_type",
        "erp_vendor_partner_id",
    )
    def _compute_partner_id(self):
        """Income/Others tasks mirror the project customer. Expenses use Vendor Partner."""
        expense_tasks = self.filtered(lambda task: task.erp_task_type == "expense")
        other_tasks = self - expense_tasks
        for task in expense_tasks:
            task.partner_id = task.erp_vendor_partner_id
        if other_tasks:
            _erp_service_task_partner_from_project_compute(other_tasks)

    @api.onchange("project_id")
    def _onchange_project_id_task_defaults(self):
        for task in self:
            if not task.project_id:
                continue
            project = task.project_id
            defaults = _cp_shell._cpabooks_shell_task_vals_from_project(project)
            if defaults.get("name"):
                task.name = defaults["name"]
            if defaults.get("service_amount"):
                task.service_amount = defaults["service_amount"]
            if defaults.get("contract_scope_id"):
                task.contract_scope_id = defaults["contract_scope_id"]
            if defaults.get("service_contract_id"):
                task.service_contract_id = defaults["service_contract_id"]
            if defaults.get("user_id") and not task.user_id:
                task.user_id = defaults["user_id"]
            partner = project._erp_service_customer_partner()
            if partner:
                task.partner_id = partner
                if not task.customer_group_id and not task.customer_group_name:
                    group_name = task._task_customer_group_name_from_partner(partner)
                    if group_name:
                        task.customer_group_id = task._find_or_create_customer_group(group_name)
                        task.customer_group_name = task.customer_group_id.name
    contract_order_ref = fields.Char(string="Cont. Order Ref", copy=False, readonly=True)
    contract_order_id = fields.Many2one("sale.order", string="Cont. Order", compute="_compute_contract_order_data", readonly=True)
    contract_order_state = fields.Selection(related="contract_order_id.state", string="Order Status", readonly=True)
    contract_order_line_ids = fields.One2many("sale.order.line", compute="_compute_contract_order_data", string="Cont. Order Lines", readonly=True)
    registration_document_line_ids = fields.One2many("erp.service.task.registration.document", "task_id", string="Checklist")
    is_registration_scope = fields.Boolean(compute="_compute_registration_scope", string="Registration Scope")
    is_vat_registration_scope = fields.Boolean(compute="_compute_registration_scope", string="VAT Registration Scope")
    is_ct_registration_scope = fields.Boolean(compute="_compute_registration_scope", string="CT Registration Scope")
    checklist_page_name = fields.Char(compute="_compute_registration_scope", string="Checklist Page Name")
    registration_progress = fields.Float(compute="_compute_registration_progress", string="Registration Progress")
    registration_score = fields.Integer(compute="_compute_registration_progress", string="Checklist Score")
    registration_excel_completed = fields.Boolean(string="Excel File Completed?")
    registration_fta_drafted = fields.Boolean(string="Uploaded to FTA Drafted?")
    registration_fta_submitted = fields.Boolean(string="Submitted FTA Application?")
    registration_shared_to_client = fields.Boolean(string="Shared Document to Client?")
    registration_followup_created = fields.Boolean(string="Created Follow up Task 7 Days Later?")
    registration_invoice_shared = fields.Boolean(string="Invoice Created and Shared Bank Details to Client?")

    # Do not copy TID/CPT when duplicating a task; new row gets a fresh sequence from project_extend.
    task_seq = fields.Char(string="TID", copy=False)
    task_list_name = fields.Char(string="Task Name", related="name", readonly=True)
    erp_process_by_id = fields.Many2one("res.users", string="Process by", copy=False)
    erp_checked_by_id = fields.Many2one("res.users", string="Check by", copy=False)
    erp_approved_by_id = fields.Many2one("res.users", string="Approve by", copy=False)
    erp_approval_step = fields.Selection(
        [
            ("process", "Process by"),
            ("check", "Checked by"),
            ("approve", "Approved by"),
        ],
        string="Approval step",
        default="process",
        copy=False,
    )

    def _erp_approval_user(self, role):
        self.ensure_one()
        config = self.env["erp.service.ui.configuration"].sudo().get_default_config()
        if role == "check":
            return self.erp_checked_by_id or config.checked_by_user_id
        if role == "approve":
            return self.erp_approved_by_id or config.approved_by_user_id
        return self.erp_process_by_id or config.process_by_user_id

    def action_erp_send_for_check(self):
        for task in self:
            checker = task._erp_approval_user("check")
            if not checker:
                raise UserError(_("Set Checked by on Settings → Approval Matrix first."))
            task.sudo().write({
                "erp_checked_by_id": checker.id,
                "user_id": checker.id,
                "erp_approval_step": "check",
            })
        return True

    def action_erp_send_for_approval(self):
        for task in self:
            approver = task._erp_approval_user("approve")
            if not approver:
                raise UserError(_("Set Approved by on Settings → Approval Matrix first."))
            task.sudo().write({
                "erp_approved_by_id": approver.id,
                "user_id": approver.id,
                "erp_approval_step": "approve",
            })
        return True

    def action_erp_send_to_processor(self):
        for task in self:
            processor = task._erp_approval_user("process")
            if not processor:
                raise UserError(_("Set Process by on Settings → Approval Matrix first."))
            task.sudo().write({
                "erp_process_by_id": processor.id,
                "user_id": processor.id,
                "erp_approval_step": "process",
            })
        return True

    erp_task_with_label = fields.Char(
        string="Task with",
        compute="_compute_erp_task_with_label",
    )

    @api.depends(
        "erp_approval_step",
        "erp_process_by_id",
        "erp_checked_by_id",
        "erp_approved_by_id",
        "user_id",
    )
    def _compute_erp_task_with_label(self):
        words = {"process": "processor", "check": "checker", "approve": "approver"}
        roles = {"process": "process", "check": "check", "approve": "approve"}
        for task in self:
            step = task.erp_approval_step or "process"
            holder = task._erp_approval_user(roles.get(step, "process"))
            name = holder.name if holder else "not set"
            task.erp_task_with_label = "With %s: %s" % (words.get(step, "processor"), name)

    project_list_name = fields.Char(string="Project", related="project_id.name", readonly=True)
    erp_partners_partner_group_label = fields.Char(
        string="Partner's Partner",
        compute="_compute_erp_partners_partner_group_label",
        store=True,
        index=True,
    )
    erp_tid_month_group = fields.Char(
        string="TID Month",
        compute="_compute_erp_tid_month_group",
        store=True,
        index=True,
        help="YYYY-MM bucket from task create date (monthly TID assignment month).",
    )
    # List column: first 10 characters; full name still on Partner's Partner form field
    erp_partners_partner_list_name = fields.Char(
        string="Partner's Partner",
        compute="_compute_erp_partners_partner_list_name",
    )
    # Serial within the project (1, 2, 3…) — not the global database id.
    task_list_serial = fields.Integer(
        string="Sr.",
        copy=False,
        index=True,
        help="Serial number within this project (not global).",
    )

    @api.depends(
        "erp_partners_partner_id",
        "erp_partners_partner_id.name",
        "erp_partners_partner_id.display_name",
        "partner_id",
        "partner_id.name",
        "partner_id.display_name",
    )
    def _compute_erp_partners_partner_group_label(self):
        for task in self:
            full = ""
            partner = task.erp_partners_partner_id or task.partner_id
            if partner:
                full = (partner.display_name or partner.name or "").strip()
            words = [w for w in full.split() if w][:2]
            task.erp_partners_partner_group_label = " ".join(words) if words else False

    @api.depends("create_date")
    def _compute_erp_tid_month_group(self):
        for task in self:
            if task.create_date:
                dt = fields.Datetime.context_timestamp(task, task.create_date)
                task.erp_tid_month_group = dt.strftime("%Y-%m")
            else:
                task.erp_tid_month_group = False

    @api.depends(
        "erp_partners_partner_id",
        "erp_partners_partner_id.name",
        "erp_partners_partner_id.display_name",
        "partner_id",
        "partner_id.name",
        "partner_id.display_name",
    )
    def _compute_erp_partners_partner_list_name(self):
        for task in self:
            full = ""
            partner = task.erp_partners_partner_id or task.partner_id
            if partner:
                full = (partner.display_name or partner.name or "").strip()
            words = [w for w in full.split() if w][:2]
            short = " ".join(words) if words else ""
            if len(short) > 10:
                task.erp_partners_partner_list_name = short[:10] + "…"
            else:
                task.erp_partners_partner_list_name = short or False

    @api.model
    def _erp_service_allowed_stage_names(self):
        """Standard ERP service status labels (reference / filters). Any stage may be used on tasks."""
        return [
            "Undefined",
            "To Do",
            "In Progress",
            "Done",
            "Hold",
            "Follow Up",
            "Cancelled",
        ]

    @api.model
    def _registration_document_table_exists(self):
        cache_key = "_cpa_erp_reg_doc_table_exists"
        cached = getattr(self.env, cache_key, None)
        if cached is not None:
            return cached
        self._cr.execute("""
            SELECT 1
              FROM information_schema.tables
             WHERE table_name = 'erp_service_task_registration_document'
        """)
        exists = bool(self._cr.fetchone())
        setattr(self.env, cache_key, exists)
        return exists

    def _tasks_needing_registration_docs(self):
        """VAT/CT Registration scopes only — never bookkeeping / CT Filing / etc."""
        names = set(self._registration_scope_names())
        return self.filtered(
            lambda t: ((t.contract_scope_id.name or "").strip() in names)
        )

    @api.model
    def _registration_scope_names(self):
        return ["VAT Registration", "CT Registration"]

    @api.model
    def _default_registration_document_names(self, scope_name=False):
        groups = [
            ("Actions", [
                "Final Submission",
                "Follow Up",
            ]),
            ("Documents / Actions", [
                "License copy",
                "MOA",
                "Account Creation",
                "FTA Portal update",
                "Submittal share to client",
                "Complete - Certificate Share",
                "Share Bank Details",
                "Emirates ID",
                "Passport",
                "Email",
                "Mobile No.",
            ]),
        ]
        items = []
        for group_name, names in groups:
            for name in names:
                items.append({"group_name": group_name, "name": name, "time_minutes": 0})
        return items

    @api.model
    def _erp_service_default_stage(self):
        stage_model = self.env["project.task.type"]
        stage_model._erp_service_ensure_default_stages()
        # Prefer "1. To Do" (user naming); fall back to "To Do"
        stage = stage_model.search(
            [("name", "in", ["1. To Do", "1.To Do", "To Do", "Todo"])],
            order="sequence,id",
            limit=1,
        )
        if stage:
            # Prefer numbered "1. To Do" when both exist
            numbered = stage_model.search([("name", "=ilike", "1. To Do")], limit=1)
            return numbered or stage
        return stage_model.search([], order="sequence,id", limit=1)

    @api.model
    def _get_default_scope(self):
        self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
        scope = self.env["erp.service.contract.scope"]
        project_id = self.env.context.get("default_project_id")
        if project_id:
            project = self.env["project.project"].browse(project_id)
            scope = project.crm_lead_id.erp_service_scope_id if project and project.crm_lead_id and project.crm_lead_id.erp_service_scope_id else self.env["erp.service.contract.scope"]
        if not scope and self.env.context.get("default_contract_scope_id"):
            scope = self.env["erp.service.contract.scope"].browse(self.env.context["default_contract_scope_id"])
        if not scope:
            scope = self.env["erp.service.contract.scope"].search([], order="name, id", limit=1)
        return scope

    @api.model
    def _default_next_billing_date(self):
        return fields.Date.context_today(self)

    @api.depends("service_contract_id.name")
    def _compute_service_contract_number(self):
        for task in self:
            task.service_contract_number = task.service_contract_id.name or _("Not Generated")

    @api.depends(
        "service_contract_id",
        "service_contract_id.contract_scope_id",
        "linked_cpt_ids",
        "linked_cpt_ids.contract_scope_id",
        "project_id",
        "project_id.service_contract_id",
        "project_id.service_contract_id.contract_scope_id",
        "project_id.task_ids",
        "project_id.task_ids.service_contract_id",
        "project_id.task_ids.service_contract_id.contract_scope_id",
        "project_id.task_ids.linked_cpt_ids",
        "project_id.task_ids.linked_cpt_ids.contract_scope_id",
        "parent_id",
        "parent_id.service_contract_id",
        "parent_id.service_contract_id.contract_scope_id",
        "parent_id.linked_cpt_ids",
        "parent_id.linked_cpt_ids.contract_scope_id",
    )
    def _compute_cpabooks_shell_scope_id(self):
        """Match shell CPT resolution so legacy/Studio views stay valid."""
        for task in self:
            c = task.service_contract_id or task.linked_cpt_ids[:1]
            if not c and task.parent_id:
                c = task.parent_id.service_contract_id or task.parent_id.linked_cpt_ids[:1]
            if not c and task.project_id:
                proj = task.project_id
                c = proj.service_contract_id
                if not c:
                    from_tasks = proj.task_ids.mapped("service_contract_id") | proj.task_ids.mapped("linked_cpt_ids")
                    c = from_tasks[:1]
            task.cpabooks_shell_scope_id = c.contract_scope_id if c else False

    @api.model
    def _task_customer_group_name_from_partner(self, partner=False):
        partner = (partner.commercial_partner_id or partner) if partner else False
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

    @api.model
    def _prepare_task_customer_group_vals(self, vals):
        vals = dict(vals)
        group = self.env["res.partner.category"]
        if vals.get("customer_group_id"):
            group = self.env["res.partner.category"].browse(vals["customer_group_id"])
            vals.setdefault("customer_group_name", group.name)
        elif vals.get("customer_group_name"):
            group = self._find_or_create_customer_group(vals["customer_group_name"])
            vals["customer_group_id"] = group.id
        elif vals.get("partner_id"):
            group_name = self._task_customer_group_name_from_partner(self.env["res.partner"].browse(vals["partner_id"]))
            if group_name:
                group = self._find_or_create_customer_group(group_name)
                vals["customer_group_id"] = group.id
                vals["customer_group_name"] = group.name
        elif vals.get("project_id"):
            project = self.env["project.project"].browse(vals["project_id"])
            partner = project._erp_service_customer_partner()
            if partner:
                group_name = self._task_customer_group_name_from_partner(partner)
                if group_name:
                    group = self._find_or_create_customer_group(group_name)
                    vals["customer_group_id"] = group.id
                    vals["customer_group_name"] = group.name
        return vals

    @api.onchange("partner_id")
    def _onchange_partner_customer_group(self):
        for task in self:
            if task.customer_group_id or task.customer_group_name or not task.partner_id:
                continue
            group_name = task._task_customer_group_name_from_partner(task.partner_id)
            if group_name:
                task.customer_group_id = task._find_or_create_customer_group(group_name)
                task.customer_group_name = task.customer_group_id.name

    @api.onchange("customer_group_id")
    def _onchange_customer_group_id(self):
        for task in self:
            if task.customer_group_id:
                task.customer_group_name = task.customer_group_id.name

    @api.model
    def _normalize_period_token(self, period):
        token = (period or "").strip().lower().replace(" ", "_").replace("-", "_")
        mapping = {
            "month": "month",
            "monthly": "month",
            "quarter": "quarter",
            "quarterly": "quarter",
            "year": "year",
            "yearly": "year",
            "once": "once",
            "one_time": "once",
            "onetime": "once",
            "half_year": "half_year",
            "half_yearly": "half_year",
            "halfyearly": "half_year",
            "blank": False,
        }
        return mapping.get(token, False)

    @api.model
    def _erp_task_period_for_shell_frequency(self, freq):
        """Map shell invoice frequency to a valid project.task.period selection key."""
        freq_to_period = {
            "monthly": "month",
            "quarterly": "quarter",
            "quarterly_4m": "quarter",
            "half_yearly": "half_year",
            "yearly": "year",
            "one_time": "once",
            "stagger_1": "quarter",
            "stagger_2": "quarter",
            "stagger_3": "quarter",
        }
        period = freq_to_period.get(freq)
        if not period or "period" not in self._fields:
            return False
        valid = {key for key, _label in self._fields["period"].selection}
        return period if period in valid else False

    def _get_safe_period_value(self):
        self.ensure_one()
        if "period" not in self._fields:
            return "year"
        cache_value = self._cache.get("period")
        normalized = self._normalize_period_token(cache_value)
        if normalized:
            return normalized
        if self.id:
            self._cr.execute("SELECT period FROM project_task WHERE id = %s", [self.id])
            row = self._cr.fetchone()
            normalized = self._normalize_period_token(row[0] if row else False)
            if normalized:
                return normalized
        return "year"

    def _get_period_repeat_count(self, period=False):
        period = self._normalize_period_token(period) or "year"
        return {
            "month": 12,
            "quarter": 4,
            "half_year": 2,
            "year": 1,
            "once": 1,
        }.get(period or "year", 1)

    def _get_repeat_count_from_scope(self, scope=False):
        """CT Filing → 1, VAT Filing → 4; else from scope Inv. Frequency period."""
        scope = scope or (self.contract_scope_id if len(self) == 1 else False)
        name = ((scope.name if scope else "") or "").strip().lower()
        if "vat" in name and "filing" in name:
            return 4
        if "ct" in name and "filing" in name:
            return 1
        if scope and scope.default_task_period:
            return self._get_period_repeat_count(scope.default_task_period)
        return 1

    @api.constrains("contract_repeat_count")
    def _check_contract_repeat_count(self):
        for task in self:
            n = int(task.contract_repeat_count or 0)
            if n and (n < 1 or n > 12):
                raise ValidationError(_("Repeat must be a number from 1 to 12."))

    def _get_period_contract_amount(self):
        self.ensure_one()
        return self.service_amount or getattr(self, "amount", 0.0) or 0.0

    def _get_billing_frequency_key(self):
        self.ensure_one()
        shell_freq = getattr(self, "cpabooks_shell_invoice_frequency", False)
        if shell_freq:
            return {
                "monthly": "month",
                "quarterly": "quarter",
                "half_yearly": "half_year",
                "yearly": "year",
                "one_time": "once",
            }.get(shell_freq, self._get_safe_period_value())
        return self._get_safe_period_value()

    def _yearly_amount_from_period_amount(self, amount, frequency_key=None):
        self.ensure_one()
        amount = amount or 0.0
        key = frequency_key or self._get_billing_frequency_key()
        return {
            "month": amount * 12.0,
            "quarter": amount * 4.0,
            "half_year": amount * 2.0,
            "year": amount,
            "once": amount,
        }.get(key, amount)

    def _get_task_invoice_frequency(self):
        """CPT Inv. Frequency for this task (shell → linked CPT → period)."""
        self.ensure_one()
        shell = getattr(self, "cpabooks_shell_invoice_frequency", False)
        if shell:
            return shell
        contract = getattr(self, "service_contract_id", False) or False
        if not contract and hasattr(self, "_cpabooks_shell_task_resolve_nav_contract"):
            try:
                contract = self._cpabooks_shell_task_resolve_nav_contract()
            except Exception:
                contract = False
        if contract and contract.invoice_frequency:
            return contract.invoice_frequency
        return {
            "month": "monthly",
            "quarter": "quarterly",
            "year": "yearly",
            "once": "one_time",
        }.get(self._get_safe_period_value(), "monthly")

    def _get_invoice_value_from_amounts(self):
        """Per-invoice amount = Cont. Amount when set; else legacy period splits."""
        self.ensure_one()
        # Cont. Amount is the editable invoice amount (any Inv. Frequency).
        cont = getattr(self, "service_amount", 0.0) or 0.0
        if cont:
            return cont
        freq = self._get_task_invoice_frequency()
        monthly = getattr(self, "service_monthly_amount", 0.0) or 0.0
        quarterly = getattr(self, "service_quarterly_amount", 0.0) or 0.0
        yearly = getattr(self, "service_yearly_amount", 0.0) or 0.0
        if freq == "monthly":
            return monthly or (yearly / 12.0 if yearly else 0.0)
        if freq in ("quarterly", "stagger_1", "stagger_2", "stagger_3"):
            return quarterly or (yearly / 4.0 if yearly else 0.0)
        if freq == "quarterly_4m":
            return (monthly * 4.0) if monthly else (yearly / 3.0 if yearly else 0.0)
        if freq == "half_yearly":
            return (monthly * 6.0) if monthly else (yearly / 2.0 if yearly else 0.0)
        # yearly / one_time
        return yearly or (monthly * 12.0 if monthly else 0.0)

    @api.depends(
        "amount",
        "service_amount",
        "period",
        "service_monthly_amount",
        "service_quarterly_amount",
        "service_yearly_amount",
        "cpabooks_shell_invoice_frequency",
        "service_contract_id",
        "service_contract_id.invoice_frequency",
    )
    def _compute_contract_amount_values(self):
        Contract = self.env["erp.service.contract"] if "erp.service.contract" in self.env else False
        for rec in self:
            cont = getattr(rec, "service_amount", 0.0) or 0.0
            freq = rec._get_task_invoice_frequency()
            # Cont. Amount drives Invoice Value + period display values.
            if cont and Contract:
                derived = Contract._financial_amounts_from_contract_amount(cont, freq)
                rec.invoice_value = cont
                rec.amount_monthly_value = derived.get("monthly_amount") or 0.0
                rec.amount_quarterly_value = derived.get("quarterly_amount") or 0.0
                rec.amount_per_year = derived.get("yearly_amount") or 0.0
                continue
            monthly = getattr(rec, "service_monthly_amount", 0.0) or 0.0
            quarterly = getattr(rec, "service_quarterly_amount", 0.0) or 0.0
            yearly = getattr(rec, "service_yearly_amount", 0.0) or 0.0
            if not monthly and yearly:
                monthly = yearly / 12.0
            if not quarterly and yearly:
                quarterly = yearly / 4.0
            if not yearly and monthly:
                yearly = monthly * 12.0
            rec.amount_monthly_value = monthly
            rec.amount_quarterly_value = quarterly
            rec.amount_per_year = yearly
            rec.invoice_value = rec._get_invoice_value_from_amounts()

    @api.depends(
        "amount",
        "service_amount",
        "period",
        "amount_paid",
        "service_monthly_amount",
        "service_quarterly_amount",
        "service_yearly_amount",
        "cpabooks_shell_invoice_frequency",
    )
    def _compute_due_amount(self):
        for rec in self:
            invoice_value = rec.invoice_value or rec._get_invoice_value_from_amounts()
            rec.amount_due = max(invoice_value - (rec.amount_paid or 0.0), 0.0)

    @api.onchange("contract_scope_id")
    def _onchange_contract_scope_id(self):
        """Scope may set period/repeat; Inv. Frequency only filled when empty (never overwritten)."""
        for task in self:
            if not task.contract_scope_id:
                continue
            scope = task.contract_scope_id
            if not task.cpabooks_shell_invoice_frequency and scope.default_invoice_frequency:
                task.cpabooks_shell_invoice_frequency = scope.default_invoice_frequency
            if "period" in task._fields:
                task.period = scope.default_task_period
            if "contract_repeat_count" in task._fields:
                task.contract_repeat_count = task._get_repeat_count_from_scope(scope)
            if "planned_hours" in task._fields and scope.est_hours_freq:
                task.planned_hours = scope.est_hours_freq

    def _sync_invoice_frequency_from_scope(self):
        """Sync task period from scope only. Never overwrite Inv. Frequency or CPT scope.

        Task Scope (`contract_scope_id`) and CPT Scope are independently editable
        (CPT tree / task form / CPT header).
        """
        tasks = self.filtered("contract_scope_id")
        if not tasks:
            return

        period_groups = {}
        for task in tasks:
            scope = task.contract_scope_id
            period = scope.default_task_period
            if "period" in task._fields and period and task.period != period:
                period_groups.setdefault(period, self.env["project.task"])
                period_groups[period] |= task

        write_ctx = {
            "skip_erp_service_rollup": True,
            "skip_registration_documents": True,
            "skip_task_progress_refresh": True,
            "skip_scope_frequency_sync": True,
            "skip_ct_checklist_seed": True,
        }
        for period, group in period_groups.items():
            group.with_context(**write_ctx).write({"period": period})

    @api.onchange("service_amount")
    def _onchange_service_amount_sync_amount(self):
        """Cont. Amount is source → legacy amount + period splits; no leftover 4200."""
        for task in self:
            cont = task.service_amount or 0.0
            task.amount = cont
            freq = task._get_task_invoice_frequency() if hasattr(task, "_get_task_invoice_frequency") else "monthly"
            derived = task._task_period_amounts_from_invoice_amount(cont, freq)
            task.service_monthly_amount = derived.get("service_monthly_amount") or 0.0
            task.service_quarterly_amount = derived.get("service_quarterly_amount") or 0.0
            task.service_yearly_amount = derived.get("service_yearly_amount") or 0.0

    @api.onchange("amount")
    def _onchange_amount_sync_service_amount(self):
        """Legacy amount → Cont. Amount only when Cont empty; never overwrite Cont."""
        for task in self:
            if task.env.context.get("skip_amount_to_cont_sync"):
                continue
            if task.service_amount and abs((task.service_amount or 0.0) - (task.amount or 0.0)) > 0.000001:
                # Prefer Cont. Amount when they diverge
                task.amount = task.service_amount or 0.0
                continue
            if task.amount and not task.service_amount:
                task.service_amount = task.amount

    @api.onchange("period")
    def _onchange_contract_repeat_count(self):
        for task in self:
            if task.contract_scope_id:
                task.contract_repeat_count = task._get_repeat_count_from_scope(task.contract_scope_id)
            else:
                task.contract_repeat_count = task._get_period_repeat_count(task.period)

    @api.onchange("contract_repeat_count")
    def _onchange_clamp_contract_repeat_count(self):
        for task in self:
            n = int(task.contract_repeat_count or 0)
            if n < 1:
                task.contract_repeat_count = task._get_repeat_count_from_scope()
            elif n > 12:
                task.contract_repeat_count = 12

    def _compute_contract_order_data(self):
        for task in self:
            order = task._find_contract_order()
            task.contract_order_id = order
            task.contract_order_line_ids = order.order_line if order else False

    @api.depends("contract_scope_id")
    def _compute_registration_scope(self):
        reg_names = set(self._registration_scope_names())
        for task in self:
            scope_name = (task.contract_scope_id.name or "").strip() if task.contract_scope_id else ""
            task.is_vat_registration_scope = scope_name == "VAT Registration"
            task.is_ct_registration_scope = scope_name == "CT Registration"
            # Only real registration scopes — was always True (forced checklist on every save).
            task.is_registration_scope = scope_name in reg_names
            task.checklist_page_name = (
                "Doc Status" if task.is_registration_scope else False
            )

    @api.depends(
        "registration_document_line_ids.is_received",
        "registration_document_line_ids.time_minutes",
        "registration_document_line_ids",
    )
    def _compute_registration_progress(self):
        for task in self:
            lines = task.registration_document_line_ids
            total_minutes = sum(max(line.time_minutes or 0, 0) for line in lines)
            if total_minutes:
                completed_minutes = sum(max(line.time_minutes or 0, 0) for line in lines if line.is_received)
                total = total_minutes
                completed = completed_minutes
            else:
                completed = sum(1 for line in lines if line.is_received)
                total = len(lines)
            task.registration_score = completed
            task.registration_progress = (100.0 * completed / total) if total else 0.0

    def action_view_task_activities(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Activities"),
            "res_model": "mail.activity",
            "view_mode": "tree,form,calendar,pivot,graph",
            "domain": [("res_model", "=", "project.task"), ("res_id", "=", self.id)],
            "context": {
                "default_res_model": "project.task",
                "default_res_model_id": self.env["ir.model"]._get_id("project.task"),
                "default_res_id": self.id,
                "default_task_id": self.id,
                "default_project_id": self.project_id.id,
            },
        }

    def _get_contract_order_interval_months(self):
        self.ensure_one()
        period = self._get_safe_period_value()
        return {
            "month": 1,
            "quarter": 3,
            "year": 12,
            "once": 0,
        }.get(period or "year", 12)

    def _get_contract_order_line_count(self):
        self.ensure_one()
        return max(int(self.contract_repeat_count or self._get_period_repeat_count(self._get_safe_period_value())), 1)

    def _get_contract_order_product(self):
        try:
            Product = self.env["product.product"].sudo()
        except KeyError:
            raise UserError(_("Sales is not installed. Install Sales before creating contract orders."))
        product = Product.search([("sale_ok", "=", True)], limit=1)
        if not product:
            raise UserError(_("Create at least one saleable product before creating a contract order."))
        return product

    def _find_contract_order(self):
        self.ensure_one()
        try:
            SaleOrder = self.env["sale.order"].sudo()
        except KeyError:
            return False
        return SaleOrder.search([("client_order_ref", "=", "ERP-TASK-%s" % self.id)], limit=1)

    def _ensure_registration_document_lines(self):
        if self.env.context.get("skip_registration_documents"):
            return
        if not self._registration_document_table_exists():
            return
        tasks = self._tasks_needing_registration_docs()
        if not tasks:
            return
        RegistrationLine = self.env["erp.service.task.registration.document"].sudo()
        shared_template_items = False
        if len(tasks) > 1:
            template_task = self.search([
                ("registration_document_line_ids", "!=", False),
                ("contract_scope_id.name", "in", self._registration_scope_names()),
            ], order="write_date desc, id desc", limit=1)
            if template_task:
                shared_template_items = [
                    {
                        "sequence": line.sequence,
                        "group_name": line.group_name,
                        "name": line.name,
                        "time_minutes": line.time_minutes or 0,
                    }
                    for line in template_task.registration_document_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
                    if line.name
                ]
            if not shared_template_items:
                shared_template_items = self._default_registration_document_names()
        for task in tasks:
            default_names = shared_template_items or task._registration_template_items()
            existing_names = set(task.registration_document_line_ids.mapped("name"))
            vals_list = []
            for index, item in enumerate(default_names, start=1):
                if item["name"] not in existing_names:
                    vals_list.append({
                        "task_id": task.id,
                        "sequence": item.get("sequence") or (index * 10),
                        "group_name": item.get("group_name"),
                        "name": item["name"],
                        "time_minutes": item.get("time_minutes", 0),
                    })
            if vals_list:
                RegistrationLine.create(vals_list)

    def _apply_registration_document_line_commands(self, commands):
        self.ensure_one()
        if not commands:
            return
        RegistrationLine = self.env["erp.service.task.registration.document"].sudo()
        if isinstance(commands, dict):
            commands = [(0, 0, commands)]
        for command in commands:
            if isinstance(command, dict):
                vals = dict(command)
                vals["task_id"] = self.id
                RegistrationLine.create(vals)
                continue
            if not isinstance(command, (list, tuple)) or not command:
                continue
            operation = command[0]
            line_id = command[1] if len(command) > 1 else False
            values = command[2] if len(command) > 2 else False
            if operation == 0:
                vals = dict(values or {})
                vals["task_id"] = self.id
                RegistrationLine.create(vals)
            elif operation == 1 and line_id:
                RegistrationLine.browse(line_id).write(values or {})
            elif operation in (2, 3) and line_id:
                RegistrationLine.browse(line_id).unlink()
            elif operation == 4 and line_id:
                RegistrationLine.browse(line_id).write({"task_id": self.id})
            elif operation == 5:
                self.registration_document_line_ids.unlink()
            elif operation == 6:
                RegistrationLine.browse(values or []).write({"task_id": self.id})

    def _registration_template_items(self):
        self.ensure_one()
        template_id = False
        if self._registration_document_table_exists():
            self.env.cr.execute(
                """
                SELECT task_id
                  FROM erp_service_task_registration_document
                 WHERE task_id IS NOT NULL
                   AND task_id IS DISTINCT FROM %s
                 ORDER BY id DESC
                 LIMIT 1
                """,
                [self.id or 0],
            )
            row = self.env.cr.fetchone()
            template_id = row[0] if row else False
        template_task = self.browse(template_id) if template_id else self.browse()
        if template_task:
            return [
                {
                    "sequence": line.sequence,
                    "group_name": line.group_name,
                    "name": line.name,
                    "time_minutes": line.time_minutes or 0,
                }
                for line in template_task.registration_document_line_ids.sorted(lambda rec: (rec.sequence, rec.id))
                if line.name
            ]
        return self._default_registration_document_names(self.contract_scope_id.name if self.contract_scope_id else False)

    @api.model
    def action_backfill_registration_checklists(self):
        helper = self.env['cpabooks.migration.helper']
        if helper._cpabooks_migration_done('co_erp_tally.registration_checklists_v1'):
            return True
        tasks = self.search([])
        tasks._ensure_registration_document_lines()
        helper._cpabooks_mark_migration_done('co_erp_tally.registration_checklists_v1')
        return True

    def _prepare_contract_order_line_vals(self, product):
        self.ensure_one()
        interval_months = self._get_contract_order_interval_months()
        line_count = self._get_contract_order_line_count()
        start_date = fields.Date.from_string(self.next_billing_date or fields.Date.context_today(self))
        amount = self.service_amount or getattr(self, "amount", 0.0) or 0.0
        unit_amount = self.service_yearly_amount if self._get_safe_period_value() == "year" else amount
        lines = []
        for index in range(line_count):
            line_start = start_date if interval_months == 0 else start_date + relativedelta(months=(interval_months * index))
            line_end = line_start if interval_months == 0 else (line_start + relativedelta(months=interval_months) - timedelta(days=1))
            lines.append((0, 0, {
                "product_id": product.id,
                "name": "%s | %s | %s to %s" % (
                    self.task_seq or ("TID-%s" % self.id),
                    self.name or _("Service Task"),
                    line_start.strftime("%d/%m/%Y"),
                    line_end.strftime("%d/%m/%Y"),
                ),
                "product_uom_qty": 1.0,
                "price_unit": unit_amount,
            }))
        return lines

    def action_create_contract_order(self):
        self.ensure_one()
        try:
            SaleOrder = self.env["sale.order"].sudo()
        except KeyError:
            raise UserError(_("Sales is not installed. Install Sales before creating a contract order."))
        partner = self.partner_id or self.project_id.partner_id
        if not partner:
            raise UserError(_("Set a customer on the task or its project before creating a contract order."))
        order = self._find_contract_order()
        if not order:
            product = self._get_contract_order_product()
            order = SaleOrder.create({
                "partner_id": partner.id,
                "origin": "%s | %s" % (self.task_seq or ("TID-%s" % self.id), self.name or _("Service Task")),
                "client_order_ref": "ERP-TASK-%s" % self.id,
                "order_line": self._prepare_contract_order_line_vals(product),
            })
        self.contract_order_ref = order.name
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_open_contract_order(self):
        self.ensure_one()
        order = self._find_contract_order()
        if not order:
            raise UserError(_("No contract order exists for this task yet."))
        self.contract_order_ref = order.name
        return {
            "type": "ir.actions.act_window",
            "name": _("Contract Order"),
            "res_model": "sale.order",
            "res_id": order.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_service_contract(self):
        self.ensure_one()
        if not self.service_contract_id:
            raise UserError(_("CPT is not generated for this task yet."))
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT"),
            "res_model": "erp.service.contract",
            "res_id": self.service_contract_id.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_contract_form_view").id, "form")],
            "target": "current",
        }

    def action_open_forecast_income_line(self):
        """Open L4 CPT Cont. Regi for this task (Forecast no longer opens Income Line)."""
        self.ensure_one()
        cpt = self.service_contract_id
        if not cpt and "linked_cpt_ids" in self._fields and self.linked_cpt_ids:
            cpt = self.linked_cpt_ids[:1]
        if not cpt and self.project_id and "service_contract_id" in self.project_id._fields:
            cpt = self.project_id.service_contract_id
        if not cpt:
            raise UserError(_(
                "No L4 CPT Cont. Regi linked to this task.\n"
                "Use CPT - Create / set Primary CPT first."
            ))
        return {
            "type": "ir.actions.act_window",
            "name": _("L4 CPT Cont. Regi"),
            "res_model": "erp.service.contract",
            "res_id": cpt.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_contract_form_view").id, "form")],
            "target": "new",
        }

    def action_unlink_from_cpt_register(self):
        """Detach from CPT register without deleting the task record."""
        for task in self:
            contract = task.service_contract_id
            if not contract:
                continue
            vals = {"service_contract_id": False}
            task.with_context(skip_erp_service_rollup=True).write(vals)
            if "linked_cpt_ids" in task._fields and contract in task.linked_cpt_ids:
                task.linked_cpt_ids = [(3, contract.id)]
        return True

    erp_auto_activity_summary_html = fields.Html(
        string="Auto Activity Forecast",
        compute="_compute_erp_auto_activity_summary_html",
        sanitize=False,
    )

    def _compute_erp_auto_activity_summary_html(self):
        Activity = self.env["mail.activity"]
        today = fields.Date.context_today(self)
        horizon = today + relativedelta(months=12)
        activity_map = self._get_service_activities()
        for task in self:
            activities = activity_map.get(task.id, Activity.browse())
            activities = activities.filtered(
                lambda a: getattr(a, "erp_auto_generated", False)
                and a.date_deadline
                and today <= fields.Date.to_date(a.date_deadline) <= horizon
                and (a.amount or 0.0) > 0.0
            ).sorted(key=lambda a: (a.date_deadline, a.id))
            if not activities:
                task.erp_auto_activity_summary_html = "<p class='text-muted'>%s</p>" % html_escape(
                    _("No auto-generated activities with value in the next 12 months.")
                )
                continue
            month_slots = []
            start = today.replace(day=1)
            for index in range(12):
                month_start = start + relativedelta(months=index)
                month_end = month_start + relativedelta(months=1, days=-1)
                month_slots.append({"start": month_start, "end": month_end, "label": month_start.strftime("%b %Y")})
            buckets = {slot["label"]: 0.0 for slot in month_slots}
            detail_rows = []
            for activity in activities:
                due = fields.Date.to_date(activity.date_deadline)
                amount = float(activity.amount or 0.0)
                scope_label = (
                    activity.erp_auto_generated_scope_id.name
                    if activity.erp_auto_generated_scope_id
                    else (activity.summary or _("Activity"))
                )
                detail_rows.append((due, scope_label, amount, activity.summary or ""))
                for slot in month_slots:
                    if slot["start"] <= due <= slot["end"]:
                        buckets[slot["label"]] += amount
                        break
            header = "".join(
                "<th>%s</th>" % html_escape(label) for label in buckets.keys()
            )
            amounts = "".join(
                "<td class='text-right'>%s</td>" % html_escape("{:,.2f}".format(buckets[label]))
                for label in buckets.keys()
            )
            details = "".join(
                "<tr><td>%s</td><td>%s</td><td>%s</td><td class='text-right'>%s</td></tr>" % (
                    html_escape(fields.Date.to_string(due)),
                    html_escape(scope),
                    html_escape(summary),
                    html_escape("{:,.2f}".format(amt)),
                )
                for due, scope, amt, summary in detail_rows
            )
            task.erp_auto_activity_summary_html = (
                "<div class='o_cpabooks_auto_activity_summary'>"
                "<h5>%s</h5>"
                "<table class='table table-sm table-bordered'><thead><tr>%s</tr></thead>"
                "<tbody><tr>%s</tr></tbody></table>"
                "<h6>%s</h6>"
                "<table class='table table-sm'><thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead>"
                "<tbody>%s</tbody></table></div>"
            ) % (
                html_escape(_("Monthly buckets (next 12 months)")),
                header,
                amounts,
                html_escape(_("Auto-generated activities")),
                html_escape(_("Due")),
                html_escape(_("Scope")),
                html_escape(_("Summary")),
                html_escape(_("Amount")),
                details,
            )

    def action_open_bulk_activity_wizard(self):
        """Legacy task button — opens the global bulk activity wizard."""
        action = self.env.ref("co_erp_tally.erp_service_bulk_activity_wizard_action").read()[0]
        if len(self) == 1 and self.contract_scope_id:
            action.setdefault("context", {})
            ctx = dict(action.get("context") or {})
            ctx.update({
                "default_generation_mode": "task",
                "default_task_id": self.id,
                "default_scope_mode": "single",
                "default_contract_scope_id": self.contract_scope_id.id,
            })
            action["context"] = ctx
        return action

    def action_regenerate_task_tid(self):
        """Re-assign Sr. within this task's project (1..n)."""
        projects = self.mapped("project_id")
        if not projects:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("TID"),
                    "message": _("Set a Project on the task first."),
                    "type": "warning",
                    "sticky": False,
                },
            }
        self.env["project.task"]._erp_renumber_project_sr_tid(projects.ids)
        return {"type": "ir.actions.client", "tag": "reload"}

    @api.model
    def action_regenerate_all_monthly_task_tid(self):
        """Task list: reset all task_seq to global TID-YY-00-NNN by create date."""
        updated = self._erp_bulk_migrate_tasks_to_monthly_tid()
        project_ids = self.with_context(active_test=False).search([]).mapped("project_id").ids
        self._erp_renumber_project_sr_tid(project_ids)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Task IDs (TID)"),
                "message": _("Global TID (TID-YY-00-NNN) reset for %s task(s).") % updated,
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    @api.model
    def get_task_list_tid_month_domain(self):
        """Current month plus previous two months (by task create date / TID month)."""
        today = fields.Date.context_today(self)
        start = today.replace(day=1) - relativedelta(months=2)
        end = today.replace(day=1) + relativedelta(months=1) - relativedelta(days=1)
        return [
            ("create_date", ">=", fields.Datetime.to_string(datetime.combine(start, time.min))),
            ("create_date", "<=", fields.Datetime.to_string(datetime.combine(end, time.max))),
        ]

    @api.model
    def read_group(self, domain, fields, groupby, offset=0, limit=None, orderby=False, lazy=True):
        result = super().read_group(
            domain, fields, groupby, offset=offset, limit=limit, orderby=orderby, lazy=lazy
        )
        if groupby and groupby[0].split(":")[0] == "erp_tid_month_group":
            result.sort(key=lambda row: row.get("erp_tid_month_group") or "", reverse=True)
        return result

    @api.model
    def _erp_fill_empty_partners_partner_from_customer(self):
        """Default Partners' Partner on customers; tasks sync via related field."""
        Partner = self.env["res.partner"]
        if "erp_partners_partner_id" not in Partner._fields:
            return 0
        self.env.cr.execute(
            """
            UPDATE res_partner
               SET erp_partners_partner_id = id
             WHERE erp_partners_partner_id IS NULL
            """
        )
        return self.env.cr.rowcount

    @api.model
    def _erp_is_monthly_tid(self, task_seq):
        """True when task_seq is global TID-YY-00-NNN."""
        ts = (task_seq or "").strip()
        return bool(re.match(r"^TID-\d{2}-00-\d{4,}$", ts, re.I))

    @api.model
    def _erp_normalize_task_seq_monthly(self, task_seq):
        """Normalize CPABooks / legacy TID values to YY/XXXXX when possible."""
        if not task_seq:
            return task_seq
        seq = str(task_seq).strip()
        if seq.startswith("CRN"):
            return seq
        if self._erp_is_monthly_tid(seq):
            return seq
        # TID-YY/XXXXX or YY/N (pad to 5)
        match = re.match(r"^(?:TID[/\-]?)?(\d{2})/(\d+)$", seq, re.I)
        if match:
            yy, num = match.group(1), match.group(2)
            return "%s/%s" % (yy, str(int(num)).zfill(5))
        # Legacy monthly TID-YY/MM/NNN → keep for bulk migrate (not a valid yearly form)
        if re.match(r"^TID-\d{2}/\d{2}/\d{3,}$", seq, re.I):
            return seq
        if re.match(r"^TID-\d+$", seq):
            return seq
        return seq

    def _erp_assign_monthly_tid(self):
        self.ensure_one()
        if getattr(self, "_is_crn_task_record", None) and self._is_crn_task_record():
            return
        ts = (self.task_seq or "").strip()
        if ts and self._erp_is_monthly_tid(ts):
            return
        sequence_date = fields.Date.to_date(self.create_date) if self.create_date else fields.Date.context_today(self)
        next_num = self._erp_next_yearly_tid_number(sequence_date)
        normalized = self._erp_format_monthly_tid(sequence_date, next_num)
        if normalized and normalized != ts:
            self.with_context(
                skip_erp_service_rollup=True,
                skip_erp_tid_dedupe=True,
                skip_erp_project_sr_tid=True,
            ).write({"task_seq": normalized})

    @api.model
    def _erp_next_yearly_tid_number(self, sequence_date):
        self.env.cr.execute(
            """
            SELECT COALESCE(MAX(CAST(split_part(task_seq, '-', 4) AS INTEGER)), 0)
              FROM project_task
             WHERE task_seq ~ %s
               AND COALESCE(task_seq, '') NOT ILIKE 'CRN%%'
            """,
            [r"^TID-[0-9]{2}-00-[0-9]+$"],
        )
        return (self.env.cr.fetchone()[0] or 0) + 1

    @api.model
    def _erp_format_monthly_tid(self, sequence_date, number):
        dt = fields.Date.to_date(sequence_date) if sequence_date else fields.Date.context_today(self)
        year = dt.year % 100 if dt else 0
        return "TID-%02d-00-%04d" % (year, int(number))

    @api.model
    def _erp_bulk_migrate_tasks_to_monthly_tid(self, project_ids=None):
        """Assign TID-YY-00-NNN in create_date order. One global number; year comes from the task."""
        where = "COALESCE(task_seq, '') NOT ILIKE 'CRN%%'"
        params = []
        if project_ids:
            where += " AND project_id = ANY(%s)"
            params.append(list(project_ids))
        self._cr.execute(
            """
            WITH ranked AS (
                SELECT id,
                       ROW_NUMBER() OVER (
                           ORDER BY create_date NULLS LAST, id
                       ) AS rn,
                       COALESCE(to_char(create_date, 'YY'), '00') AS yy
                  FROM project_task
                 WHERE """
            + where
            + """
            )
            UPDATE project_task AS t
               SET task_seq = 'TID-' || ranked.yy || '-00-' || lpad(ranked.rn::text, 4, '0')
              FROM ranked
             WHERE t.id = ranked.id
            """,
            params,
        )
        return self._cr.rowcount

    def _erp_task_tid_must_regenerate(self):
        self.ensure_one()
        ts = (self.task_seq or "").strip()
        if not ts:
            return True
        if not self._erp_is_monthly_tid(ts):
            return True
        domain = [("task_seq", "=", ts), ("id", "!=", self.id)]
        return self.with_context(active_test=False).search_count(domain) > 0

    @api.model
    def _erp_renumber_project_sr_tid(self, project_ids):
        """Set Sr. = 1..n per project (ordered by task id). TID stays yearly/global."""
        project_ids = [pid for pid in (project_ids or []) if pid]
        if not project_ids:
            return
        Task = self.with_context(
            active_test=False,
            skip_erp_tid_dedupe=True,
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_project_sr_tid=True,
        )
        for project_id in project_ids:
            siblings = Task.search([("project_id", "=", project_id)], order="id asc")
            for index, task in enumerate(siblings, 1):
                if task.task_list_serial != index:
                    task.write({"task_list_serial": index})

    def _erp_task_short_label_for_name(self):
        """Short customer label from CRM / project name (e.g. Square)."""
        self.ensure_one()
        lead = False
        if "crm_id" in self._fields and self.crm_id:
            lead = self.crm_id
        elif self.project_id and getattr(self.project_id, "crm_lead_id", False):
            lead = self.project_id.crm_lead_id
        if lead:
            return lead._cpabooks_cpt_customer_label()
        pname = (self.project_id.name or "").strip() if self.project_id else ""
        if pname.upper().startswith("P-") and " " in pname:
            return pname.split(None, 1)[1].strip()
        partner = self.partner_id.commercial_partner_id or self.partner_id
        if partner and (partner.name or "").strip():
            words = [w for w in (partner.name or "").split() if w]
            return " ".join(words[:2]).title() if words else ""
        return ""

    @api.model
    def _cpabooks_partner_short_label(self, partner):
        if not partner:
            return ""
        raw = (partner.display_name or partner.name or "").strip()
        if not raw:
            return ""
        skip = {
            "llc", "ltd", "l.l.c", "l.l.c.", "inc", "co.", "corp", "fzc",
            "fz-llc", "pvt", "private",
        }
        words = [w for w in raw.split() if w]
        filtered = [w for w in words if w.lower().rstrip(".,") not in skip]
        use = (filtered or words)[:2]
        return " ".join(use).title() if use else ""

    @api.model
    def _cpabooks_format_p_prefix_from_project(self, project):
        """Legacy P-00495 → P-5495 using project create year (5=2025, 6=2026)."""
        if not project:
            return ""
        pname = (project.name or "").strip()
        digits = ""
        match = re.match(r"^P-(\d+)", pname, re.I)
        if match:
            digits = match.group(1)
        else:
            lead = getattr(project, "crm_lead_id", False)
            if not lead and "crm_id" in project._fields:
                lead = project.crm_id
            if lead and hasattr(lead, "_cpabooks_cpt_name_prefix"):
                crm_prefix = lead._cpabooks_cpt_name_prefix()
                match = re.match(r"^P-(\d+)", (crm_prefix or "").strip(), re.I)
                if match:
                    digits = match.group(1)
        if not digits:
            return ""
        create_date = project.create_date or fields.Datetime.now()
        year_digit = str(fields.Date.to_date(create_date).year)[-1]
        num = int(digits)
        seq = num % 1000
        return "P-%s%03d" % (year_digit, seq)

    @api.model
    def _cpabooks_partner_pp_task_label(self, partner):
        """Partner's Partner suffix in task name: first 2 words, max 10 characters."""
        short = self._cpabooks_partner_short_label(partner)
        if not short:
            return ""
        if len(short) > 10:
            return short[:10].rstrip()
        return short

    def _cpabooks_task_name_parenthetical(self, customer_label, partners_partner=False, customer=False):
        """(Feni Bd) or (Feni Bd/BD General) when Partner's Partner differs."""
        label = (customer_label or "").strip()
        if not label:
            return ""
        cust = (customer.commercial_partner_id or customer) if customer else False
        pp = (partners_partner.commercial_partner_id or partners_partner) if partners_partner else False
        pp_label = self._cpabooks_partner_pp_task_label(pp) if pp else ""
        if pp and cust and pp.id != cust.id and pp_label:
            norm_cust = label.lower().replace(" ", "")
            norm_pp = pp_label.lower().replace(" ", "")
            if norm_pp and norm_pp != norm_cust:
                return "(%s/%s)" % (label, pp_label)
        return "(%s)" % label

    def _erp_build_corrected_project_name(self):
        """P-5495 Diamond Rider."""
        self.ensure_one()
        project = self.project_id
        if not project:
            return ""
        prefix = self._cpabooks_format_p_prefix_from_project(project)
        short = self._erp_task_short_label_for_name()
        if prefix and short:
            return "%s %s" % (prefix, short)
        return prefix or short or (project.name or "").strip()

    def _erp_build_corrected_task_name(self):
        """P-5495 CT Filing (Diamond Rider / Almas Fixing)."""
        self.ensure_one()
        prefix = self._cpabooks_format_p_prefix_from_project(self.project_id)
        scope_name = (self.contract_scope_id.name or "").strip() if self.contract_scope_id else ""
        short = self._erp_task_short_label_for_name()
        pp = self.erp_partners_partner_id if "erp_partners_partner_id" in self._fields else False
        customer = self.partner_id
        parenthetical = self._cpabooks_task_name_parenthetical(short, partners_partner=pp, customer=customer)
        parts = [p for p in (prefix, scope_name) if p]
        name = " ".join(parts)
        if parenthetical:
            name = "%s %s" % (name, parenthetical) if name else parenthetical
        return name.strip()

    def action_cpabooks_header_start(self):
        self.ensure_one()
        start = getattr(self, "action_timer_start", None)
        if callable(start):
            return start()
        raise UserError(_("Start is not available on this task."))

    def action_cpabooks_header_create_sale_order(self):
        self.ensure_one()
        for name in ("action_create_sale_order", "action_view_so", "action_sale_order"):
            method = getattr(self, name, None)
            if callable(method):
                return method()
        raise UserError(_("Create Sales Order is not available on this task."))

    def action_correct_task_name(self):
        """Refine selected task + project names: P-5495 CT Filing (Customer / PP)."""
        if not self:
            raise UserError(_("Select one or more tasks to correct the name."))
        updated_tasks = 0
        updated_projects = 0
        write_ctx = dict(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
        )
        projects_done = set()
        for task in self:
            new_name = (task._erp_build_corrected_task_name() or "").strip()
            if not new_name:
                continue
            if (task.name or "").strip() != new_name:
                task.with_context(**write_ctx).write({"name": new_name})
                updated_tasks += 1
            project = task.project_id
            if project and project.id not in projects_done:
                new_pname = (task._erp_build_corrected_project_name() or "").strip()
                if new_pname and (project.name or "").strip() != new_pname:
                    project.with_context(**write_ctx).write({"name": new_pname})
                    updated_projects += 1
                projects_done.add(project.id)
            contract = task.service_contract_id
            if contract and "cpabooks_shell_label" in contract._fields:
                if (contract.cpabooks_shell_label or "").strip() != new_name:
                    contract.with_context(**write_ctx).write({"cpabooks_shell_label": new_name})
        self.env["project.task"]._erp_renumber_project_sr_tid(self.mapped("project_id").ids)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Correct Task Name"),
                "message": _("%s task(s) and %s project(s) updated.") % (updated_tasks, updated_projects),
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    def action_generate_contract_invoice(self):
        self.ensure_one()
        order = self._find_contract_order()
        if not order:
            self.action_create_contract_order()
            order = self._find_contract_order()
        if order.state in ("draft", "sent") and hasattr(order, "action_confirm"):
            order.action_confirm()
        invoices = order._create_invoices() if hasattr(order, "_create_invoices") else self.env["account.move"]
        if not invoices:
            raise UserError(_("No invoice could be generated from this contract order."))
        action = self.env.ref("account.action_move_out_invoice_type").read()[0]
        if len(invoices) == 1:
            action.update({
                "res_id": invoices.id,
                "view_mode": "form",
                "views": [(False, "form")],
            })
        else:
            action["domain"] = [("id", "in", invoices.ids)]
        return action

    def _ensure_cpt_profile_contract(self, contract):
        self.ensure_one()
        profile_contract = contract.contract_ids[:1]
        if profile_contract:
            return profile_contract
        customer = contract.customer_id or self.partner_id or self.project_id.partner_id
        if customer and not contract.customer_id:
            contract.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write({"customer_id": customer.id})
        scope = self.contract_scope_id or self._get_default_scope()
        return self.env["erp.service.profile.contract"].create({
            "profile_id": contract.id,
            "customer_id": customer.id if customer else False,
            "crm_lead_id": self.crm_id.id if "crm_id" in self._fields and self.crm_id else self.project_id.crm_lead_id.id if self.project_id.crm_lead_id else False,
            "scope_id": scope.id if scope else False,
            "amount_total": self.service_amount or getattr(self, "amount", 0.0) or 0.0,
            "yearly_amount": self.service_yearly_amount or self.service_amount or getattr(self, "amount_per_year", 0.0) or 0.0,
        })

    @api.model
    def action_open_task_wizard_from_list(self, task_ids=None):
        """Open Task Wizard — blank, or pre-filled when task_ids given."""
        ids = [i for i in (task_ids or []) if i]
        if ids:
            return self.env["crm.lead"].with_context(
                active_model="project.task",
                active_ids=ids,
            ).action_open_task_wizard()
        return self.env["crm.lead"].action_open_task_wizard()

    def action_open_task_wizard(self):
        """Open wizard for this task (modify mode)."""
        self.ensure_one()
        return self.env["crm.lead"].with_context(
            active_model="project.task",
            active_ids=self.ids,
        ).action_open_task_wizard()

    def action_cpt_create_contract_step(self):
        self.ensure_one()
        self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
        Contract = self.env["erp.service.contract"]
        _created_count, _linked_existing_count, _touched_contracts, _summary = Contract._sync_contracts_from_tasks(
            self,
            match_existing=False,
        )
        self.invalidate_cache(["service_contract_id", "service_profile_contract_id"], self.ids)
        lead = self.crm_id if "crm_id" in self._fields and self.crm_id else self.project_id.crm_lead_id
        contract = self.service_contract_id
        if not contract:
            raise UserError(_("CPT could not be created from this task."))
        if not contract.source_project_id and self.project_id:
            contract.write({"source_project_id": self.project_id.id})
        profile_contract = lead._ensure_profile_contract_line(contract) if lead else self._ensure_cpt_profile_contract(contract)
        if self.project_id:
            self.project_id.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
                "service_contract_id": contract.id,
                "service_profile_contract_id": profile_contract.id,
            })
            # Only this task may carry the CPT created from this action; strip accidental copies on siblings.
            siblings = self.project_id.task_ids - self
            wrongly_linked = siblings.filtered(lambda t: t.service_contract_id == contract)
            if wrongly_linked:
                wrongly_linked.with_context(
                    skip_erp_service_rollup=True,
                    skip_profile_link_sync=True,
                    skip_registration_documents=True,
                ).write({
                    "service_contract_id": False,
                    "service_profile_contract_id": False,
                    "linked_cpt_ids": [(3, contract.id)],
                })
        self.with_context(skip_erp_service_rollup=True).write({
            "service_contract_id": contract.id,
            "service_profile_contract_id": profile_contract.id,
            "linked_cpt_ids": [(4, contract.id)],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT"),
            "res_model": "erp.service.contract",
            "res_id": contract.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_contract_form_view").id, "form")],
            "target": "current",
        }

    def action_approve_task(self):
        if "approved_by" in self._fields:
            self.write({"approved_by": self.env.user.id})
        return {"type": "ir.actions.client", "tag": "reload"}

    def _erp_service_ensure_unique_tid(self):
        """Per-project Sr. + yearly TID (YY/XXXXX) from create date when missing."""
        if self.env.context.get("skip_erp_project_sr_tid"):
            return
        projects = self.mapped("project_id").ids
        if projects:
            self._erp_renumber_project_sr_tid(projects)
        for task in self:
            ts = (task.task_seq or "").strip()
            if ts:
                normalized = task._erp_normalize_task_seq_monthly(ts)
                if normalized != ts and task._erp_is_monthly_tid(normalized):
                    task.with_context(
                        skip_erp_service_rollup=True,
                        skip_erp_tid_dedupe=True,
                        skip_erp_project_sr_tid=True,
                    ).write({"task_seq": normalized})
                    ts = normalized
            if task._erp_is_monthly_tid(ts):
                continue
            if ts.startswith("CRN"):
                continue
            if getattr(task, "_is_crn_task_record", None) and task._is_crn_task_record():
                continue
            task._erp_assign_monthly_tid()

    def _erp_service_profile_line_for_contract(self, contract):
        self.ensure_one()
        lead = self.crm_id if "crm_id" in self._fields and self.crm_id else self.project_id.crm_lead_id if self.project_id else False
        if lead:
            return lead._ensure_profile_contract_line(contract)
        return contract.contract_ids[:1]

    def _get_service_activities(self):
        """Return {task_id: mail.activity recordset} for tasks in ``self``.

        One batched search per request (cached on env) so form load does not
        repeat identical activity queries for financials + activity counts.
        """
        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        empty = Activity.browse()
        if not self:
            return {}
        cache_key = "_cpa_task_service_activities_cache"
        cache = getattr(self.env, cache_key, None)
        if cache is None:
            cache = {}
            setattr(self.env, cache_key, cache)
        missing = self.filtered(lambda t: t.id not in cache)
        if missing:
            has_task_field = "task_id" in Activity._fields
            task_ids = missing.ids
            if has_task_field:
                domain = [
                    "|",
                    ("task_id", "in", task_ids),
                    "&",
                    ("res_model", "=", "project.task"),
                    ("res_id", "in", task_ids),
                ]
            else:
                domain = [
                    ("res_model", "=", "project.task"),
                    ("res_id", "in", task_ids),
                ]
            for tid in task_ids:
                cache[tid] = empty
            for activity in Activity.search(domain):
                tid = (
                    activity.task_id.id
                    if has_task_field and activity.task_id
                    else activity.res_id
                )
                if tid in cache:
                    cache[tid] |= activity
        return {task.id: cache.get(task.id, empty) for task in self}

    def _get_task_rollup_amount(self, activities):
        self.ensure_one()
        task_amount = getattr(self, "amount", 0.0) or self.service_amount or 0.0
        activity_amount = sum(getattr(activity, "amount", 0.0) or 0.0 for activity in activities)
        if task_amount:
            return task_amount
        return activity_amount

    def _get_task_rollup_yearly_amount(self, activities, amount_total):
        self.ensure_one()
        activity_yearly = sum(getattr(activity, "amount_per_year", 0.0) or 0.0 for activity in activities)
        if activity_yearly:
            return activity_yearly
        if getattr(self, "amount_per_year", 0.0):
            return self.amount_per_year
        return self._yearly_amount_from_period_amount(amount_total)

    def _clean_paid_amount(self, paid_amount, amount_total):
        paid_amount = paid_amount or 0.0
        amount_total = amount_total or 0.0
        if paid_amount and amount_total and abs(paid_amount - amount_total) < 0.000001:
            return 0.0
        return paid_amount

    def _get_task_rollup_paid_amount(self, activities):
        self.ensure_one()
        activity_paid = sum(getattr(activity, "amount_paid", 0.0) or 0.0 for activity in activities)
        if activity_paid:
            return activity_paid
        amount_total = getattr(self, "amount", 0.0) or self.service_amount or 0.0
        return self._clean_paid_amount(getattr(self, "amount_paid", 0.0), amount_total)

    def _get_task_rollup_due_amount(self, activities, amount_total):
        self.ensure_one()
        activity_due = sum(
            (getattr(activity, "amount_due", 0.0) or 0.0)
            or max((getattr(activity, "amount", 0.0) or 0.0) - (getattr(activity, "amount_paid", 0.0) or 0.0), 0.0)
            for activity in activities
        )
        if activity_due:
            return activity_due
        if self._get_safe_period_value() == "once":
            return max(amount_total - self._get_task_rollup_paid_amount(activities), 0.0)
        return getattr(self, "amount_due", 0.0) or amount_total

    def _erp_missing_cont_amount_source(self, activity_amount=0.0):
        """Best stored value when Cont. Amount (service_amount) is empty.

        Task legacy ``amount`` only — never copy CPT contract value onto siblings.
        """
        self.ensure_one()
        src = float(getattr(self, "amount", 0.0) or 0.0)
        if src:
            return src
        return float(activity_amount or 0.0)

    def _erp_fill_missing_cont_amount_vals(self, activity_amount=0.0):
        """Copy legacy amount / CPT invoice into Cont. Amount; write() derives period splits."""
        self.ensure_one()
        if self.service_amount:
            return {}
        src = self._erp_missing_cont_amount_source(activity_amount=activity_amount)
        if not src:
            return {}
        vals = {"service_amount": src}
        if not getattr(self, "amount", 0.0):
            vals["amount"] = src
        return vals

    def _sync_service_financials(self):
        """Fill missing Cont/scope/name only; cascade project/CPT once when needed."""
        projects = self.mapped("project_id")
        contracts = self.mapped("service_contract_id") | projects.mapped("service_contract_id")
        service_profile_contracts = self.mapped("service_profile_contract_id") | projects.mapped("service_profile_contract_id")
        activity_map = self._get_service_activities()
        touched = False
        for task in self:
            activities = activity_map.get(task.id, self.env["mail.activity"])
            amount_total = task._get_task_rollup_amount(activities)
            vals = {}
            if not task.service_amount and not self.env.context.get("skip_fill_missing_cont"):
                vals.update(task._erp_fill_missing_cont_amount_vals(activity_amount=amount_total))
            if not task.contract_scope_id:
                default_scope = task.project_id.crm_lead_id.erp_service_scope_id if task.project_id and task.project_id.crm_lead_id and task.project_id.crm_lead_id.erp_service_scope_id else self._get_default_scope()
                if default_scope:
                    vals["contract_scope_id"] = default_scope.id
            if not task.name:
                vals["name"] = task.project_id.name or (task.contract_scope_id.name if task.contract_scope_id else _("Service Task"))
            if vals:
                touched = True
                task.with_context(
                    skip_erp_service_rollup=True,
                    skip_registration_documents=True,
                    skip_budget_income_sync=True,
                ).write(vals)
        # Only cascade when we filled something, or caller explicitly needs refresh
        if touched or self.env.context.get("force_erp_financial_cascade"):
            projects._sync_service_financials()
            service_profile_contracts._sync_financials()
            contracts._sync_contract_financials()

    def _compute_next_service_due(self):
        for task in self:
            due_dates = [task.date_deadline] if task.date_deadline else []
            if "activity_ids" in task._fields:
                due_dates += task.activity_ids.filtered(lambda activity: activity.date_deadline and getattr(activity, "state", False) not in ("done", "cancel")).mapped("date_deadline")
            task.next_service_due = min(due_dates) if due_dates else False

    def _compute_actual_service_hours(self):
        has_effective_hours = "effective_hours" in self._fields
        for task in self:
            if has_effective_hours:
                task.actual_service_hours = task.effective_hours
            elif hasattr(task, "activity_actual_hours"):
                task.actual_service_hours = task.activity_actual_hours
            else:
                task.actual_service_hours = 0.0

    def _compute_all_activity_ids(self):
        activity_map = self._get_service_activities()
        empty = self.env["mail.activity"]
        for task in self:
            task.all_activity_ids = activity_map.get(task.id, empty)

    def _compute_service_activity_count(self):
        activity_map = self._get_service_activities()
        for task in self:
            activities = activity_map.get(task.id, self.env["mail.activity"])
            task.service_activity_count = len(activities)

    @api.depends("service_amount")
    def _compute_cpabooks_score_cont_amount(self):
        for task in self:
            task.cpabooks_score_cont_amount = task.service_amount or 0.0

    @api.depends("service_amount", "amount", "service_amount_paid")
    def _compute_service_amount_due(self):
        for task in self:
            cont = task.service_amount or getattr(task, "amount", 0.0) or 0.0
            paid = task.service_amount_paid or 0.0
            task.service_amount_due = max(cont - paid, 0.0)

    def _compute_service_financials(self):
        """Legacy hook — activity count only (paid/balance are manual / computed)."""
        self._compute_service_activity_count()

    @api.model
    def _task_period_amounts_from_invoice_amount(self, amount, frequency=None):
        """Derive monthly/quarterly/yearly from per-invoice amount (CPT rules).

        Inv. Frequency Monthly + invoice 100 → monthly=100, quarterly=300, yearly=1200.
        """
        amount = amount or 0.0
        freq = frequency or "yearly"
        if "erp.service.contract" in self.env:
            derived = self.env["erp.service.contract"]._financial_amounts_from_contract_amount(
                amount, freq
            )
            return {
                "service_yearly_amount": derived.get("yearly_amount") or 0.0,
                "service_amount": derived.get("invoice_value") or amount,
                "service_monthly_amount": derived.get("monthly_amount") or 0.0,
                "service_quarterly_amount": derived.get("quarterly_amount") or 0.0,
            }
        # Fallback without CPT model
        months = {
            "monthly": 1,
            "quarterly": 3,
            "stagger_1": 3,
            "stagger_2": 3,
            "stagger_3": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 12,
        }.get(freq or "yearly", 12)
        monthly = amount / months if months else amount
        return {
            "service_yearly_amount": monthly * 12.0,
            "service_amount": amount,
            "service_monthly_amount": monthly,
            "service_quarterly_amount": monthly * 3.0,
        }

    @api.model
    def _task_period_amounts_from_yearly(self, yearly):
        """Legacy helper: yearly total → period split (Inv. Frequency = Yearly)."""
        return self._task_period_amounts_from_invoice_amount(yearly or 0.0, "yearly")

    def _posted_cont_amount_from_write_vals(self, vals):
        """User-typed Cont. Amount. Never the yearly 12× total.

        Form save often posts amount=1000 (typed) and service_amount=12000
        (yearly force_save / stale). Monthly 1000 × 12 = Yearly 12000 → Cont is 1000.

        Yearly / One Time: Cont. Amount correctly equals Yearly (e.g. 250) — keep it.
        Quarterly / Stagger: Cont. Amount equals Quarterly — do not demote to monthly.
        """
        self.ensure_one()
        freq = False
        if "cpabooks_shell_invoice_frequency" in vals and vals.get("cpabooks_shell_invoice_frequency"):
            freq = vals["cpabooks_shell_invoice_frequency"]
        if not freq:
            freq = self._get_task_invoice_frequency() or "monthly"

        def _num(value):
            try:
                return float(value or 0.0)
            except (TypeError, ValueError):
                return 0.0

        raw_cont = vals["service_amount"] if "service_amount" in vals else None
        raw_amount = vals["amount"] if "amount" in vals else None
        yearly = _num(vals["service_yearly_amount"] if "service_yearly_amount" in vals else self.service_yearly_amount)
        monthly = _num(vals["service_monthly_amount"] if "service_monthly_amount" in vals else self.service_monthly_amount)
        quarterly = _num(
            vals["service_quarterly_amount"]
            if "service_quarterly_amount" in vals
            else self.service_quarterly_amount
        )
        posted = _num(raw_cont if raw_cont is not None else raw_amount)
        if raw_cont is None and raw_amount is None:
            return None, freq

        # Cont. Amount is the per-invoice amount for the selected frequency.
        if freq in ("yearly", "one_time"):
            return posted, freq
        if freq in ("quarterly", "quarterly_4m", "stagger_1", "stagger_2", "stagger_3"):
            # If Cont was overwritten with Yearly total, restore Quarterly invoice amount.
            if yearly and abs(posted - yearly) < 0.05:
                amount_f = _num(raw_amount)
                if quarterly and abs(quarterly * 4.0 - yearly) < 0.05:
                    posted = quarterly
                elif amount_f and abs(amount_f * 4.0 - yearly) < 0.05:
                    posted = amount_f
                elif monthly and abs(monthly * 12.0 - yearly) < 0.05:
                    posted = monthly * 3.0
            return posted, freq

        amount_f = _num(raw_amount)
        # Monthly / half_yearly: Cont must not be overwritten by a stale Yearly total
        # force_save (e.g. Cont=12000 + amount=1000 while yearly=12000 → Cont stays 1000).
        # Do NOT demote when Cont equals Yearly after Yearly→Monthly (Cont 200 stays 200).
        if "cpabooks_shell_invoice_frequency" in vals:
            return posted, freq
        if yearly and abs(posted - yearly) < 0.05:
            if (
                amount_f
                and abs(amount_f - posted) > 0.05
                and abs(amount_f * 12.0 - yearly) < 0.05
            ):
                posted = amount_f
        return posted, freq

    def _sync_task_period_amounts_write_vals(self, vals):
        """Cont. Amount is the only driver. Frequency only splits Monthly/Quarterly/Yearly.

        force_save on readonly yearly/monthly must never copy Yearly back into Cont.
        Example: Cont 1000 + Monthly → monthly 1000, quarterly 3000, yearly 12000;
        Cont stays 1000.
        """
        if self.env.context.get("skip_task_period_amount_sync"):
            return {}
        freq = False
        if "cpabooks_shell_invoice_frequency" in vals and vals.get("cpabooks_shell_invoice_frequency"):
            freq = vals["cpabooks_shell_invoice_frequency"]
        elif len(self) == 1:
            freq = self._get_task_invoice_frequency()
        freq = freq or "yearly"

        if "service_amount" in vals and vals.get("service_amount") is not None:
            return self._task_period_amounts_from_invoice_amount(vals.get("service_amount") or 0.0, freq)

        if "cpabooks_shell_invoice_frequency" in vals and len(self) == 1:
            invoice_amount = self.service_amount or 0.0
            if not invoice_amount:
                invoice_amount = self._get_invoice_value_from_amounts()
            if invoice_amount:
                return self._task_period_amounts_from_invoice_amount(invoice_amount, freq)

        # Ignore force_save of derived period fields — keep existing Cont. Amount.
        if any(
            key in vals
            for key in ("service_yearly_amount", "service_monthly_amount", "service_quarterly_amount")
        ) and len(self) == 1 and (self.service_amount or 0.0):
            return self._task_period_amounts_from_invoice_amount(self.service_amount, freq)
        return {}

    @api.onchange("service_amount")
    def _onchange_task_cont_amount_period_amounts(self):
        """Cont. Amount → Invoice Value + Monthly / Quarterly / Yearly / 4m splits."""
        for task in self:
            freq = task._get_task_invoice_frequency()
            task.update(task._task_period_amounts_from_invoice_amount(task.service_amount or 0.0, freq))
            task.amount = task.service_amount or 0.0

    @api.onchange("service_yearly_amount")
    def _onchange_task_yearly_period_amounts(self):
        """Yearly is display-only. Never copy it into Cont. Amount."""
        return

    @api.onchange("service_monthly_amount")
    def _onchange_task_monthly_period_amounts(self):
        """Monthly is display-only. Cont. Amount is the driver."""
        return

    @api.onchange("service_quarterly_amount")
    def _onchange_task_quarterly_period_amounts(self):
        """Quarterly is display-only. Cont. Amount is the driver."""
        return

    @api.onchange("cpabooks_shell_invoice_frequency")
    def _onchange_task_shell_invoice_frequency_amounts(self):
        """Frequency change keeps Cont. Amount; only re-split Monthly/Quarterly/Yearly.

        Do not replace Cont with the old monthly/quarterly derived slice (e.g. Yearly 200
        → Monthly must stay 200, not 200/12). AMC may use Monthly the same way.
        """
        for task in self:
            freq = task.cpabooks_shell_invoice_frequency or task._get_task_invoice_frequency()
            period = task._erp_task_period_for_shell_frequency(freq)
            if period:
                task.period = period
                if "contract_repeat_count" in task._fields:
                    task.contract_repeat_count = task._get_period_repeat_count(period)
            if freq in ("stagger_1", "stagger_2", "stagger_3") and "stagger_type" in task._fields:
                task.stagger_type = freq
            invoice_amount = task.service_amount or 0.0
            if not invoice_amount:
                invoice_amount = task.amount or 0.0
            if not invoice_amount:
                invoice_amount = task._get_invoice_value_from_amounts()
            if invoice_amount:
                task.service_amount = invoice_amount
                task.update(task._task_period_amounts_from_invoice_amount(invoice_amount, freq))
                task.amount = invoice_amount
            if task.date_start and hasattr(task, "_apply_schedule_term_on_record"):
                task._apply_schedule_term_on_record(task.date_start, frequency=freq)

    @api.model_create_multi
    def create(self, vals_list):
        registration_line_commands = []
        for vals in vals_list:
            if not vals.get("project_id"):
                if self.env.context.get("default_project_id"):
                    vals["project_id"] = self.env.context["default_project_id"]
                elif (
                    self.env.context.get("active_model") == "project.project"
                    and self.env.context.get("active_id")
                ):
                    vals["project_id"] = self.env.context["active_id"]
            registration_line_commands.append(vals.pop("registration_document_line_ids", False))
            project = self.env["project.project"].browse(vals["project_id"]) if vals.get("project_id") else self.env["project.project"]
            scope = self.env["erp.service.contract.scope"].browse(vals["contract_scope_id"]) if vals.get("contract_scope_id") else self.env["erp.service.contract.scope"]
            if not scope and project and project.crm_lead_id and project.crm_lead_id.erp_service_scope_id:
                scope = project.crm_lead_id.erp_service_scope_id
                vals.setdefault("contract_scope_id", scope.id)
            elif not scope:
                scope = self._get_default_scope()
                if scope:
                    vals.setdefault("contract_scope_id", scope.id)
            if scope and scope.default_task_period and not vals.get("period"):
                vals.setdefault("period", scope.default_task_period)
            # Inv. Frequency comes from the scope when the task has none (Abdus 2026-11-27).
            if scope and not vals.get("cpabooks_shell_invoice_frequency") and scope.default_invoice_frequency:
                vals["cpabooks_shell_invoice_frequency"] = scope.default_invoice_frequency
            if scope and not vals.get("planned_hours") and "planned_hours" in self._fields and scope.est_hours_freq:
                vals["planned_hours"] = scope.est_hours_freq
            if "contract_repeat_count" not in vals or vals.get("contract_repeat_count") in (False, None, 0):
                if scope:
                    vals["contract_repeat_count"] = self._get_repeat_count_from_scope(scope)
                else:
                    vals["contract_repeat_count"] = self._get_period_repeat_count(vals.get("period"))
            if not vals.get("name"):
                vals["name"] = (
                    (project.display_name or project.name)
                    if project
                    else (scope.name if scope else _("Service Task"))
                )
            approval = self.env["erp.service.ui.configuration"].sudo().get_default_config()
            if not vals.get("erp_process_by_id") and approval.process_by_user_id:
                vals["erp_process_by_id"] = approval.process_by_user_id.id
            if not vals.get("erp_checked_by_id") and approval.checked_by_user_id:
                vals["erp_checked_by_id"] = approval.checked_by_user_id.id
            if not vals.get("erp_approved_by_id") and approval.approved_by_user_id:
                vals["erp_approved_by_id"] = approval.approved_by_user_id.id
            if not vals.get("erp_approval_step"):
                vals["erp_approval_step"] = "process"
            if not vals.get("user_id") and approval.process_by_user_id:
                vals["user_id"] = approval.process_by_user_id.id
            vals.setdefault("next_billing_date", self._default_next_billing_date())
            vals.setdefault("stage_id", self._erp_service_default_stage().id)
            if vals.get("project_id"):
                project = self.env["project.project"].browse(vals["project_id"])
                for field, value in _cp_shell._cpabooks_shell_task_vals_from_project(project).items():
                    if field == "name" and vals.get("name"):
                        continue
                    vals.setdefault(field, value)
                if project.service_contract_id:
                    vals.setdefault("customer_group_id", project.service_contract_id.customer_group_id.id)
                    vals.setdefault("customer_group_name", project.service_contract_id.customer_group_name)
            elif vals.get("service_profile_contract_id") and not vals.get("service_contract_id"):
                service_profile_contract = self.env["erp.service.profile.contract"].browse(vals["service_profile_contract_id"])
                vals["service_contract_id"] = service_profile_contract.profile_id.id
            prepared_vals = self._prepare_task_customer_group_vals(vals)
            vals.clear()
            vals.update(prepared_vals)
        tasks = super().create(vals_list)
        for task, commands in zip(tasks, registration_line_commands):
            task._apply_registration_document_line_commands(commands)
        if not self.env.context.get("skip_registration_documents"):
            tasks._ensure_registration_document_lines()
        tasks._erp_service_ensure_unique_tid()
        link_ctx = dict(skip_erp_service_rollup=True, skip_registration_documents=True, skip_erp_linked_cpt_from_primary=True)
        for task in tasks.filtered("service_contract_id"):
            task.with_context(**link_ctx).write({"linked_cpt_ids": [(4, task.service_contract_id.id)]})
        for task in tasks:
            sync_vals = task._sync_task_period_amounts_write_vals({
                "service_amount": task.service_amount,
            })
            if sync_vals:
                task.with_context(skip_task_period_amount_sync=True).write(sync_vals)
        tasks._sync_service_financials()
        tasks.with_context(skip_scope_frequency_sync=True)._sync_invoice_frequency_from_scope()
        return tasks

    def copy(self, default=None):
        default = dict(default or {})
        default.setdefault("registration_document_line_ids", False)
        default.setdefault("task_seq", False)
        default.setdefault("service_contract_id", False)
        default.setdefault("service_profile_contract_id", False)
        default.setdefault("contract_order_ref", False)
        if self.contract_scope_id:
            default.setdefault("contract_scope_id", self.contract_scope_id.id)
        return super().copy(default)

    def write(self, vals):
        projects = self.mapped("project_id")
        vals = dict(vals)
        old_project_ids = self.mapped("project_id").ids if "project_id" in vals else []
        if "service_amount_paid" in vals and "amount_paid" in self._fields and "amount_paid" not in vals:
            vals["amount_paid"] = vals["service_amount_paid"] or 0.0
        # Planning repair only when project can change (every-save slot scan dropped the websocket).
        if "project_id" in vals:
            self._erp_repair_planning_slots_for_tasks()
        if "cpabooks_shell_invoice_frequency" in vals and vals.get("cpabooks_shell_invoice_frequency"):
            period = self._erp_task_period_for_shell_frequency(vals["cpabooks_shell_invoice_frequency"])
            if period and "period" not in vals:
                vals["period"] = period
            if period and "contract_repeat_count" not in vals:
                vals["contract_repeat_count"] = self._get_period_repeat_count(period)
        if len(self) == 1 and (
            "service_amount" in vals or "amount" in vals
            or "service_yearly_amount" in vals or "service_monthly_amount" in vals
        ) and not self.env.context.get("skip_task_period_amount_sync"):
            posted, freq = self._posted_cont_amount_from_write_vals(vals)
            if posted is not None:
                derived = self._task_period_amounts_from_invoice_amount(posted, freq)
                derived["service_amount"] = posted
                derived["amount"] = posted
                vals.update(derived)
                # Keep ESD aligned with Cont when no payment-plan lines (stale CRM ESD).
                if (
                    "esd_amount" in self._fields
                    and "esd_amount" not in vals
                    and not self.env.context.get("skip_esd_cont_sync")
                ):
                    has_plan = False
                    if "payment_plan_line_ids" in self._fields and self.payment_plan_line_ids:
                        has_plan = True
                    if not has_plan:
                        vals["esd_amount"] = posted
        else:
            if "service_amount" in vals:
                vals["amount"] = vals.get("service_amount") or 0.0
            elif "amount" in vals and "service_amount" not in vals:
                vals["service_amount"] = vals["amount"]
            period_sync = self._sync_task_period_amounts_write_vals(vals)
            if period_sync:
                vals.update(period_sync)
        if "period" in vals and "contract_repeat_count" not in vals:
            if len(self) == 1 and self.contract_scope_id:
                vals["contract_repeat_count"] = self._get_repeat_count_from_scope(self.contract_scope_id)
            else:
                vals["contract_repeat_count"] = self._get_period_repeat_count(vals.get("period"))
        if "contract_scope_id" in vals and "contract_repeat_count" not in vals and vals.get("contract_scope_id"):
            scope = self.env["erp.service.contract.scope"].browse(vals["contract_scope_id"])
            vals["contract_repeat_count"] = self._get_repeat_count_from_scope(scope)
        if vals.get("stage_id"):
            stage = self.env["project.task.type"].browse(vals["stage_id"])
            if not stage.exists():
                vals.pop("stage_id", None)
        if vals.get("service_profile_contract_id") and not vals.get("service_contract_id"):
            service_profile_contract = self.env["erp.service.profile.contract"].browse(vals["service_profile_contract_id"])
            vals["service_contract_id"] = service_profile_contract.profile_id.id
        if vals.get("project_id"):
            project = self.env["project.project"].browse(vals["project_id"])
            if project.service_contract_id:
                vals.setdefault("customer_group_id", project.service_contract_id.customer_group_id.id)
                vals.setdefault("customer_group_name", project.service_contract_id.customer_group_name)
        if "name" in vals and not vals.get("name"):
            project = self.env["project.project"].browse(vals["project_id"]) if vals.get("project_id") else self.mapped("project_id")[:1]
            scope = self.env["erp.service.contract.scope"].browse(vals["contract_scope_id"]) if vals.get("contract_scope_id") else self.mapped("contract_scope_id")[:1]
            vals["name"] = project.name or (scope.name if scope else _("Service Task"))
        # Auto-fill Scope only when project changes and tasks still have no scope.
        # Never overwrite an existing Scope when the user only renames the task.
        if (
            not vals.get("contract_scope_id")
            and "project_id" in vals
            and all(not task.contract_scope_id for task in self)
        ):
            project = self.env["project.project"].browse(vals["project_id"]) if vals.get("project_id") else self.mapped("project_id")[:1]
            scope = project.crm_lead_id.erp_service_scope_id if project and project.crm_lead_id and project.crm_lead_id.erp_service_scope_id else self._get_default_scope()
            if scope:
                vals["contract_scope_id"] = scope.id
        vals = self._prepare_task_customer_group_vals(vals)
        contracts = self.mapped("service_contract_id") | projects.mapped("service_contract_id")
        service_profile_contracts = self.mapped("service_profile_contract_id") | projects.mapped("service_profile_contract_id")
        old_contract_by_task = {t.id: t.service_contract_id for t in self} if "service_contract_id" in vals else {}
        # Snapshot money/freq before write — form save often re-sends unchanged values
        _snap_keys = (
            "service_amount", "amount",
            "service_monthly_amount", "service_quarterly_amount", "service_yearly_amount",
            "period", "cpabooks_shell_invoice_frequency", "contract_repeat_count",
            "partner_id", "name", "date_deadline",
            "stage_id", "project_id", "service_contract_id",
            "service_profile_contract_id", "contract_scope_id", "active",
        )
        pre_snap = {}
        for task in self:
            pre_snap[task.id] = {
                k: task[k] for k in _snap_keys if k in vals and k in task._fields
            }
        if vals.get("stage_id"):
            result = super(
                ProjectTask,
                self.with_context(
                    skip_erp_activity_stage_sync=True,
                    skip_activity_task_status=True,
                ),
            ).write(vals)
        else:
            result = super().write(vals)
        if (
            vals.get("cpabooks_shell_invoice_frequency")
            and "date_start" not in vals
            and not self.env.context.get("skip_schedule_term_sync")
            and hasattr(self, "_schedule_term_end")
        ):
            Contract = self.env["erp.service.contract"]
            for task in self:
                start = fields.Date.to_date(task.date_start) if task.date_start else False
                if not start:
                    continue
                end = Contract._get_contract_end_date(start, task.cpabooks_shell_invoice_frequency)
                if not end:
                    continue
                extra = {
                    "date_deadline": end,
                    "erp_schedule_end_date": end,
                }
                super(ProjectTask, task.with_context(skip_schedule_term_sync=True)).write(extra)
                if hasattr(task, "_sync_cpt_schedule_dates"):
                    task._sync_cpt_schedule_dates(
                        start, end, frequency=task.cpabooks_shell_invoice_frequency
                    )
                else:
                    shell_contract = getattr(task, "_cpabooks_shell_task_shell_contract", None)
                    contract = shell_contract() if callable(shell_contract) else False
                    if contract:
                        contract.with_context(
                            skip_erp_service_rollup=True,
                            skip_profile_link_sync=True,
                            skip_cpt_freq_to_tasks=True,
                        ).write({
                            "contract_start_date": start,
                            "contract_expiry_date": end,
                            "contract_due_date": end,
                            "invoice_frequency": task.cpabooks_shell_invoice_frequency,
                        })
        # Task Status → linked CPT Status (same project.task.type)
        if (
            vals.get("stage_id")
            and not self.env.context.get("skip_task_cpt_stage_sync")
            and "erp.service.contract" in self.env
        ):
            Contract = self.env["erp.service.contract"]
            for task in self:
                contracts = (task.service_contract_id | task.linked_cpt_ids).filtered(lambda c: c)
                if not contracts:
                    continue
                to_sync = contracts.filtered(lambda c: c.stage_id.id != task.stage_id.id)
                if to_sync:
                    to_sync.with_context(
                        skip_cpt_task_stage_sync=True,
                        skip_erp_service_rollup=True,
                    ).write({"stage_id": task.stage_id.id})
                    # Keep legacy contract_status in sync for filters/reports
                    status_key = Contract._contract_status_from_stage(task.stage_id)
                    if status_key:
                        to_sync.with_context(
                            skip_cpt_task_stage_sync=True,
                            skip_erp_service_rollup=True,
                        ).write({"contract_status": status_key})
        if old_contract_by_task and not self.env.context.get("skip_erp_linked_cpt_from_primary"):
            link_ctx = dict(
                skip_erp_service_rollup=True,
                skip_registration_documents=True,
                skip_erp_linked_cpt_from_primary=True,
            )
            for task in self:
                old_c = old_contract_by_task.get(task.id)
                new_c = task.service_contract_id
                cmds = []
                if old_c and old_c != new_c:
                    cmds.append((3, old_c.id))
                if new_c and (not old_c or old_c != new_c):
                    cmds.append((4, new_c.id))
                if cmds:
                    task.with_context(**link_ctx).write({"linked_cpt_ids": cmds})
        if vals.get("task_seq"):
            self._erp_service_ensure_unique_tid()
        if vals.get("service_contract_id") and not vals.get("service_profile_contract_id"):
            contract = self.env["erp.service.contract"].browse(vals["service_contract_id"])
            for task in self:
                line = task._erp_service_profile_line_for_contract(contract)
                if line:
                    task.with_context(skip_erp_service_rollup=True, skip_registration_documents=True).write({
                        "service_profile_contract_id": line.id,
                    })
        if any(field in vals for field in ("customer_group_id", "customer_group_name", "partner_id")):
            for task in self.filtered("service_contract_id"):
                group = task.customer_group_id
                group_name = task.customer_group_name or group.name or task._task_customer_group_name_from_partner(task.partner_id)
                update_vals = {}
                if group and task.service_contract_id.customer_group_id != group:
                    update_vals["customer_group_id"] = group.id
                if group_name and task.service_contract_id.customer_group_name != group_name:
                    update_vals["customer_group_name"] = group_name
                if update_vals:
                    task.service_contract_id.with_context(skip_profile_link_sync=True, skip_erp_service_rollup=True).write(update_vals)
        # Registration checklist seed — only when scope/project changes (not every Save).
        if (
            not self.env.context.get("skip_registration_documents")
            and ("contract_scope_id" in vals or "project_id" in vals)
        ):
            self._ensure_registration_document_lines()
        # Financial rollup once (method already cascades project + CPT). Skip for
        # cosmetic edits (name/user/priority) so save stays fast.
        _ROLLUP_KEYS = (
            "service_amount", "amount",
            "service_monthly_amount", "service_quarterly_amount", "service_yearly_amount",
            "service_contract_id", "service_profile_contract_id", "project_id",
            "partner_id", "contract_scope_id",
            "cpabooks_shell_invoice_frequency", "period",
            "stage_id", "active",
        )
        need_rollup = (
            not self.env.context.get("skip_erp_service_rollup")
            and any(k in vals for k in _ROLLUP_KEYS)
        )
        if need_rollup:
            # Skip cascade when money/freq keys were written but values did not change
            money_changed = False
            for task in self:
                snap = pre_snap.get(task.id) or {}
                for k, old in snap.items():
                    if k not in (
                        "service_amount", "amount",
                        "service_monthly_amount", "service_quarterly_amount",
                        "service_yearly_amount", "period",
                        "cpabooks_shell_invoice_frequency",
                    ):
                        continue
                    new = task[k]
                    if hasattr(old, "id") or hasattr(new, "id"):
                        oid = old.id if old else False
                        nid = new.id if new else False
                        if oid != nid:
                            money_changed = True
                            break
                    elif isinstance(old, float) or isinstance(new, float):
                        if abs((old or 0.0) - (new or 0.0)) > 0.005:
                            money_changed = True
                            break
                    elif old != new:
                        money_changed = True
                        break
                if money_changed:
                    break
            # Rollup only when those FKs/stage actually changed (form re-sends stage_id every Save).
            link_changed = False
            for task in self:
                snap = pre_snap.get(task.id) or {}
                for k in (
                    "service_contract_id", "service_profile_contract_id", "project_id",
                    "partner_id", "contract_scope_id", "stage_id", "active",
                ):
                    if k not in vals or k not in snap:
                        continue
                    old, new = snap[k], task[k]
                    if hasattr(old, "id") or hasattr(new, "id"):
                        if (old.id if old else False) != (new.id if new else False):
                            link_changed = True
                            break
                    elif old != new:
                        link_changed = True
                        break
                if link_changed:
                    break
            if money_changed or link_changed:
                self.with_context(force_erp_financial_cascade=True)._sync_service_financials()
        # Scope must never overwrite Invoice Frequency. Push task → CPT only.
        if (
            "cpabooks_shell_invoice_frequency" in vals or "service_amount" in vals
        ) and hasattr(self, "_inverse_cpabooks_shell_invoice_frequency"):
            # Only when frequency/amount actually changed
            freq_amt_changed = False
            for task in self:
                snap = pre_snap.get(task.id) or {}
                for k in ("cpabooks_shell_invoice_frequency", "service_amount"):
                    if k not in snap:
                        continue
                    old, new = snap[k], task[k]
                    if isinstance(old, float) or isinstance(new, float):
                        if abs((old or 0.0) - (new or 0.0)) > 0.005:
                            freq_amt_changed = True
                            break
                    elif old != new:
                        freq_amt_changed = True
                        break
                if freq_amt_changed:
                    break
            if freq_amt_changed:
                self.with_context(skip_forecast_line_sync=True)._inverse_cpabooks_shell_invoice_frequency()
        if not self.env.context.get("skip_erp_tid_dedupe") and (
            vals.get("task_seq") or "project_id" in vals
        ):
            renumber_ids = list(set(old_project_ids + self.mapped("project_id").ids))
            if renumber_ids:
                self._erp_renumber_project_sr_tid(renumber_ids)
            else:
                dup_tasks = self.filtered(
                    lambda t: (t.task_seq or "").strip()
                    and self.with_context(active_test=False).search_count([
                        ("task_seq", "=", t.task_seq),
                        ("project_id", "=", False),
                    ]) > 1
                )
                if dup_tasks:
                    dup_tasks.with_context(skip_erp_tid_dedupe=True)._erp_service_ensure_unique_tid()
        # Budget Income lines: only when money / frequency / partner / name / due change
        budget_sync_keys = (
            "service_monthly_amount",
            "service_quarterly_amount",
            "service_yearly_amount",
            "service_amount",
            "amount",
            "period",
            "cpabooks_shell_invoice_frequency",
            "date_deadline",
            "contract_repeat_count",
            "partner_id",
            "name",
        )
        if (
            any(key in vals for key in budget_sync_keys)
            and not self.env.context.get("skip_budget_income_sync")
            and "mis.budget" in self.env
        ):
            budget_changed = False
            for task in self:
                snap = pre_snap.get(task.id) or {}
                for k, old in snap.items():
                    if k not in budget_sync_keys:
                        continue
                    new = task[k]
                    if hasattr(old, "id") or hasattr(new, "id"):
                        if (old.id if old else False) != (new.id if new else False):
                            budget_changed = True
                            break
                    elif isinstance(old, float) or isinstance(new, float):
                        if abs((old or 0.0) - (new or 0.0)) > 0.005:
                            budget_changed = True
                            break
                    elif old != new:
                        budget_changed = True
                        break
                if budget_changed:
                    break
            if budget_changed:
                cosmetic_only = (
                    set(k for k in vals if k in budget_sync_keys) <= {"name"}
                )
                sync_ctx = {
                    "mail_notrack": True,
                    "tracking_disable": True,
                }
                if cosmetic_only:
                    sync_ctx["skip_cpt_amount_push"] = True
                self.env["mis.budget"].with_context(**sync_ctx)._erp_sync_income_lines_for_tasks(self)
        if "project_id" in vals:
            self._erp_repair_planning_slots_for_tasks()
        if vals.get("contract_scope_id") and not vals.get("cpabooks_shell_invoice_frequency"):
            self._erp_fill_frequency_from_scope()
        return result

    def _erp_fill_frequency_from_scope(self):
        """Empty Inv. Frequency -> the scope's default (only empty ones; a set frequency is kept)."""
        by_freq = {}
        for task in self.filtered(lambda t: t.contract_scope_id and not t.cpabooks_shell_invoice_frequency):
            freq = task.contract_scope_id.default_invoice_frequency
            if freq:
                by_freq.setdefault(freq, self.browse())
                by_freq[freq] |= task
        for freq, tasks in by_freq.items():
            tasks.write({"cpabooks_shell_invoice_frequency": freq})

    def unlink(self):
        projects = self.mapped("project_id")
        project_ids = projects.ids
        contracts = self.mapped("service_contract_id") | projects.mapped("service_contract_id")
        service_profile_contracts = self.mapped("service_profile_contract_id") | projects.mapped("service_profile_contract_id")
        result = super().unlink()
        if project_ids and not self.env.context.get("skip_erp_project_sr_tid"):
            self.env["project.task"]._erp_renumber_project_sr_tid(project_ids)
        projects._sync_service_financials()
        service_profile_contracts._sync_financials()
        contracts._sync_contract_financials()
        return result

    def action_close_activities_until_date(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Close Activities",
            "res_model": "erp.service.activity.close.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_task_id": self.id,
                "default_close_until_date": fields.Date.context_today(self),
            },
        }

    def init(self):
        # Migrate Sr/TID: global id → per-project 1..n (legacy related="id")
        self._cr.execute("""
            SELECT 1 FROM information_schema.columns
             WHERE table_name = 'project_task' AND column_name = 'task_list_serial'
        """)
        if self._cr.fetchone():
            self._cr.execute("""
                SELECT 1 FROM project_task
                 WHERE project_id IS NOT NULL
                   AND task_list_serial IS NOT NULL
                   AND task_list_serial = id
                 LIMIT 1
            """)
            if self._cr.fetchone():
                self._cr.execute("""
                    WITH ranked AS (
                        SELECT id,
                               ROW_NUMBER() OVER (PARTITION BY project_id ORDER BY id) AS rn
                          FROM project_task
                         WHERE project_id IS NOT NULL
                    )
                    UPDATE project_task AS t
                       SET task_list_serial = ranked.rn
                      FROM ranked
                     WHERE t.id = ranked.id
                """)
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'project_project'
              AND column_name IN (
                  'service_contract_id',
                  'service_profile_contract_id',
                  'activity_close_until_date',
                  'service_location_id',
                  'project_state_id',
                  'erp_service_project_category_id'
              )
        """)
        project_columns = {row[0] for row in self._cr.fetchall()}
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'project_task'
              AND column_name IN ('service_contract_id', 'service_profile_contract_id', 'activity_close_until_date', 'period')
        """)
        task_columns = {row[0] for row in self._cr.fetchall()}
        self._cr.execute("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'mail_activity'
              AND column_name IN ('is_sample_data')
        """)
        activity_columns = {row[0] for row in self._cr.fetchall()}
        if (
            "service_contract_id" not in project_columns
            or "service_profile_contract_id" not in project_columns
            or "activity_close_until_date" not in project_columns
            or "service_location_id" not in project_columns
            or "project_state_id" not in project_columns
            or "erp_service_project_category_id" not in project_columns
            or
            "service_contract_id" not in task_columns
            or "service_profile_contract_id" not in task_columns
            or "activity_close_until_date" not in task_columns
            or "is_sample_data" not in activity_columns
            or "erp_vat_scope_name" not in activity_columns
            or "erp_vat_is_filing" not in activity_columns
            or "erp_vat_stagger" not in activity_columns
            or "erp_vat_bucket_group" not in activity_columns
            or "erp_vat_bucket_label" not in activity_columns
        ):
            return
        if "period" in task_columns:
            self._cr.execute(
                """
                UPDATE project_task
                   SET period = 'year'
                 WHERE period IN ('blank', '', ' ')
                """
            )
        # Task financial sync removed from init(): it scanned all tasks on every upgrade.

    def action_change_status(self):
        tasks = self
        if not tasks and self.env.context.get("active_model") == "project.task":
            tasks = self.browse(self.env.context.get("active_ids") or [])
        if not tasks:
            raise UserError(_("Select at least one task."))
        done_stage = False
        if hasattr(tasks, "_erp_service_stage_by_name"):
            done_stage = tasks._erp_service_stage_by_name("Done")
        if not done_stage:
            done_stage = self.env["project.task.type"].search([("name", "=", "Done")], limit=1)
        wizard = self.env["project.task.change.stage.wizard"].create({
            "task_ids": [(6, 0, tasks.ids)],
            "status": "Done",
            "stage_id": done_stage.id if done_stage else False,
        })
        return {
            "name": _("Change Status"),
            "type": "ir.actions.act_window",
            "res_model": "project.task.change.stage.wizard",
            "view_mode": "form",
            "res_id": wizard.id,
            "target": "new",
            "context": {
                "active_model": "project.task",
                "active_ids": tasks.ids,
            },
        }

    def action_change_scope(self):
        tasks = self
        if not tasks and self.env.context.get("active_model") == "project.task":
            tasks = self.browse(self.env.context.get("active_ids") or [])
        if not tasks:
            raise UserError(_("Select at least one task."))
        wizard = self.env["project.task.change.scope.wizard"].create({
            "task_ids": [(6, 0, tasks.ids)],
        })
        return {
            "name": _("Change Scope"),
            "type": "ir.actions.act_window",
            "res_model": "project.task.change.scope.wizard",
            "view_mode": "form",
            "res_id": wizard.id,
            "target": "new",
            "context": {
                "active_model": "project.task",
                "active_ids": tasks.ids,
            },
        }

    def action_reset_frequency(self):
        """Open Reset Frequency popup (Change to + Confirm)."""
        tasks = self
        if not tasks and self.env.context.get("active_model") == "project.task":
            tasks = self.browse(self.env.context.get("active_ids") or [])
        if not tasks:
            raise UserError(_("Select at least one task."))
        default_freq = self.env.context.get("default_reset_frequency") or "yearly"
        wizard = self.env["project.task.reset.frequency.wizard"].create({
            "task_ids": [(6, 0, tasks.ids)],
            "frequency": default_freq,
        })
        return {
            "name": _("Reset Frequency"),
            "type": "ir.actions.act_window",
            "res_model": "project.task.reset.frequency.wizard",
            "view_mode": "form",
            "res_id": wizard.id,
            "target": "new",
            "context": {
                "active_model": "project.task",
                "active_ids": tasks.ids,
                "default_reset_frequency": default_freq,
            },
        }

    def _erp_apply_reset_frequency(self, frequency):
        """Apply invoice frequency to tasks (used by Reset Frequency wizard)."""
        if not self:
            raise UserError(_("Select at least one task."))
        if not frequency:
            raise UserError(_("Select a frequency (Change to)."))
        freq_field = self._fields.get("cpabooks_shell_invoice_frequency")
        freq_label = dict(freq_field.selection).get(frequency, frequency) if freq_field else frequency
        stagger_keys = {"stagger_1", "stagger_2", "stagger_3", "daily", "monthly", "quarterly", "yearly"}
        updated = 0
        for task in self:
            period = task._erp_task_period_for_shell_frequency(frequency) or "year"
            invoice_amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
            if not invoice_amount and hasattr(task, "_get_invoice_value_from_amounts"):
                invoice_amount = task._get_invoice_value_from_amounts()
            vals = {
                "cpabooks_shell_invoice_frequency": frequency,
                "period": period,
            }
            if "contract_repeat_count" in task._fields:
                vals["contract_repeat_count"] = task._get_period_repeat_count(period)
            if "stagger_type" in task._fields:
                vals["stagger_type"] = frequency if frequency in stagger_keys else False
            if invoice_amount:
                vals.update(task._task_period_amounts_from_invoice_amount(invoice_amount, frequency))
                vals["amount"] = invoice_amount
            task.write(vals)
            updated += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Reset Frequency"),
                "message": _("%s task(s) set to %s.") % (updated, freq_label),
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    @api.model
    def _erp_due_reset_last_month_start(self, today=None):
        """First day of previous calendar month (still valid; before this = expired)."""
        today = fields.Date.to_date(today or fields.Date.context_today(self))
        if today.month == 1:
            return today.replace(year=today.year - 1, month=12, day=1)
        return today.replace(month=today.month - 1, day=1)

    def _erp_due_reset_scope_delta(self):
        """AMC / VAT / CT: step by Inv. Frequency (quarterly = 3 months, not year)."""
        self.ensure_one()
        name = ""
        if "contract_scope_id" in self._fields and self.contract_scope_id:
            name = (self.contract_scope_id.name or "").strip()
        if not name and "service_contract_id" in self._fields and self.service_contract_id:
            scope = self.service_contract_id.contract_scope_id
            name = (scope.name or "").strip() if scope else ""
        parts = name.split("_", 1)
        if len(parts) == 2 and parts[0].isdigit():
            name = parts[1].strip() or name
        key = name.lower()
        is_vat = key == "vat filing"
        is_ct = key == "ct filing"
        is_amc = key in ("erp amc", "amc") or key.endswith(" amc")
        if not (is_vat or is_ct or is_amc):
            return False
        freq = False
        if "cpabooks_shell_invoice_frequency" in self._fields:
            freq = self.cpabooks_shell_invoice_frequency
        if not freq and hasattr(self, "_get_task_invoice_frequency"):
            freq = self._get_task_invoice_frequency()
        if freq:
            return self.env["erp.service.contract"]._get_contract_term_delta(freq)
        if is_vat:
            return relativedelta(months=3)
        return relativedelta(years=1)

    def _erp_due_reset_extended_date(self, due_date, delta, valid_from):
        """Extend due_date by delta until it falls on/after valid_from (running period)."""
        due = fields.Date.to_date(due_date)
        valid_from = fields.Date.to_date(valid_from)
        if not due or not delta or not valid_from:
            return False
        new_due = due
        # Cap iterations for safety (e.g. very old VAT dates with +3 months).
        for _unused in range(120):
            if new_due >= valid_from:
                return new_due if new_due != due else False
            new_due = new_due + delta
        return new_due if new_due != due else False

    def _erp_due_reset_term_start(self, end_date, delta):
        """Start so that start→end is an inclusive term of `delta` (end = start + delta − 1 day)."""
        end = fields.Date.to_date(end_date)
        if not end or not delta:
            return False
        return end - delta + relativedelta(days=1)

    def _erp_due_reset_apply_schedule(self, start, end):
        """Write task Start/End/Due and sync linked CPT term dates."""
        self.ensure_one()
        start = fields.Date.to_date(start)
        end = fields.Date.to_date(end)
        if not start or not end:
            return False
        vals = {
            "date_start": start,
            "date_deadline": end,
            "erp_schedule_end_date": end,
        }
        if "cpabooks_shell_contract_start" in self._fields:
            vals["cpabooks_shell_contract_start"] = start
        if "cpabooks_shell_contract_expiry" in self._fields:
            vals["cpabooks_shell_contract_expiry"] = end
        self.with_context(skip_schedule_term_sync=True).write(vals)
        if hasattr(self, "_sync_cpt_schedule_dates"):
            self._sync_cpt_schedule_dates(
                start,
                end,
                frequency=getattr(self, "cpabooks_shell_invoice_frequency", False),
            )
            return True
        shell_contract = getattr(self, "_cpabooks_shell_task_shell_contract", None)
        contract = shell_contract() if callable(shell_contract) else False
        if contract:
            contract.with_context(
                skip_erp_service_rollup=True,
                skip_profile_link_sync=True,
            ).write({
                "contract_start_date": start,
                "contract_expiry_date": end,
                "contract_due_date": end,
            })
        return True

    def action_reset_due_date(self):
        """Bulk Reset Due Date for AMC / VAT Filing / CT Filing.

        - VAT Staggers (1/2/3): map into live window (current month … November):
          S1→Apr/Jul/Oct/Jan, S2→May/Aug/Nov/Feb, S3→Sep/Dec/Mar/Jun.
          Keep original day-of-month on Start and Due/End.
        - Other AMC/VAT/CT: expired due pushed by Inv. Frequency until running period;
          always realign Start→End from final Due.
        """
        tasks = self
        if not tasks and self.env.context.get("active_model") == "project.task":
            tasks = self.browse(self.env.context.get("active_ids") or [])
        if not tasks:
            raise UserError(_("Select at least one task."))
        valid_from = self._erp_due_reset_last_month_start()
        updated = 0
        skipped = 0
        for task in tasks:
            # Prefer stagger calendar when Inv. Frequency is Stagger 1/2/3.
            stagger_key = False
            if hasattr(task, "_erp_task_resolve_stagger_key"):
                stagger_key = task._erp_task_resolve_stagger_key()
            if stagger_key:
                schedule = task._erp_stagger_reset_dates()
                if not schedule:
                    skipped += 1
                    continue
                start, final_due = schedule
                cur_start = fields.Date.to_date(task.date_start) if task.date_start else False
                cur_due = fields.Date.to_date(task.date_deadline) if task.date_deadline else False
                if cur_start == start and cur_due == final_due:
                    skipped += 1
                    continue
                task._erp_due_reset_apply_schedule(start, final_due)
                updated += 1
                continue

            delta = task._erp_due_reset_scope_delta()
            if not delta or not task.date_deadline:
                skipped += 1
                continue
            due = fields.Date.to_date(task.date_deadline)
            final_due = due
            if due < valid_from:
                extended = task._erp_due_reset_extended_date(due, delta, valid_from)
                if extended:
                    final_due = extended
            start = task._erp_due_reset_term_start(final_due, delta)
            if not start:
                skipped += 1
                continue
            cur_start = fields.Date.to_date(task.date_start) if task.date_start else False
            cur_end = False
            if "cpabooks_shell_contract_expiry" in task._fields and task.cpabooks_shell_contract_expiry:
                cur_end = fields.Date.to_date(task.cpabooks_shell_contract_expiry)
            if cur_start == start and cur_end == final_due and due == final_due:
                skipped += 1
                continue
            task._erp_due_reset_apply_schedule(start, final_due)
            updated += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Reset Due Date"),
                "message": _(
                    "%(updated)s updated (stagger live window or due/Start/End realign), "
                    "%(skipped)s skipped. Non-stagger running period from %(from)s."
                ) % {
                    "updated": updated,
                    "skipped": skipped,
                    "from": fields.Date.to_string(valid_from),
                },
                "type": "success" if updated else "warning",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    def action_see_archived(self):
        """Open archived tasks for this project (select + Action → Unarchive still available)."""
        ctx = dict(self.env.context or {})
        project_id = ctx.get("default_project_id") or ctx.get("project_id")
        if not project_id and self:
            projects = self.mapped("project_id")
            if len(projects) == 1:
                project_id = projects.id
        domain = [("active", "=", False)]
        if project_id:
            domain.append(("project_id", "=", int(project_id)))
        action_ctx = dict(ctx)
        action_ctx.update({
            "active_test": False,
            "search_default_inactive": 1,
            "default_project_id": project_id or False,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Archived Tasks"),
            "res_model": "project.task",
            "view_mode": "tree,form",
            "views": [(False, "tree"), (False, "form")],
            "domain": domain,
            "context": action_ctx,
            "target": "current",
        }


class MailActivity(models.Model):
    _name = "mail.activity"
    _inherit = ["mail.activity", "mail.thread"]

    def _setup_complete(self):
        super(MailActivity, self)._setup_complete()
        for name in (
            "summary",
            "user_id",
            "date_deadline",
            "activity_type_id",
            "state",
            "erp_task_id",
            "erp_project_id",
            "erp_customer_id",
        ):
            field = self._fields.get(name)
            if field is not None:
                field.tracking = True

    invoice_value = fields.Float(string="Invoice Value", compute="_compute_cpabooks_activity_invoice_value")
    act_id = fields.Char(string="ACT ID", compute="_compute_act_id", store=True)
    erp_task_id = fields.Many2one(
        "project.task",
        string="Task",
        compute="_compute_erp_service_links",
        inverse="_inverse_erp_task_id",
        store=True,
        readonly=False,
        tracking=True,
    )
    erp_project_id = fields.Many2one(
        "project.project",
        string="Project",
        compute="_compute_erp_service_links",
        inverse="_inverse_erp_project_id",
        store=True,
        readonly=False,
        tracking=True,
    )
    erp_customer_id = fields.Many2one(
        "res.partner",
        string="Customer",
        compute="_compute_erp_service_links",
        inverse="_inverse_erp_customer_id",
        store=True,
        readonly=False,
        tracking=True,
    )
    erp_customer_group_id = fields.Many2one("res.partner.category", string="Customer Group", compute="_compute_erp_service_links", store=True)
    erp_contract_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        compute="_compute_erp_service_links",
        inverse="_inverse_erp_contract_scope_id",
        store=True,
        readonly=False,
    )
    cpabooks_cont_task_currency_id = fields.Many2one(
        related="erp_task_id.currency_id",
        readonly=True,
    )
    cpabooks_cont_task_service_amount = fields.Monetary(
        compute="_compute_cpabooks_cont_task_service_amount",
        currency_field="cpabooks_cont_task_currency_id",
        readonly=True,
    )
    cpabooks_cont_task_invoice_value = fields.Float(related="erp_task_id.invoice_value", readonly=True)
    cpabooks_cont_task_amount_paid = fields.Float(related="erp_task_id.amount_paid", readonly=True)
    cpabooks_cont_task_amount_due = fields.Float(related="erp_task_id.amount_due", readonly=True)
    cpabooks_cont_task_stage_id = fields.Many2one(related="erp_task_id.stage_id", readonly=True)
    cpabooks_cont_task_scope_id = fields.Many2one(related="erp_task_id.contract_scope_id", readonly=True)
    cpabooks_cont_task_l2_cpt_id = fields.Many2one(related="erp_task_id.cpabooks_shell_nav_contract_id", readonly=True)
    cpabooks_cont_task_crm_id = fields.Many2one(related="erp_task_id.crm_id", readonly=True)
    cpabooks_activity_stagger_type = fields.Selection(
        selection=TASK_STAGGER_SERV_FREQ_SELECTION,
        string="Stagger",
        store=True,
    )
    recurring_activity = fields.Boolean(string="Repeat")
    summary = fields.Char(size=50)
    repeat_period = fields.Selection([
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
        ("quarterly", "Quarterly"),
        ("yearly", "Yearly"),
    ], string="Frequency", default="quarterly")
    repeat_number = fields.Integer(string="Number of Repeats", default=12)
    erp_repeat_generated = fields.Boolean(copy=False)
    erp_auto_generated = fields.Boolean(string="Auto Generated", default=False, copy=False, index=True)
    erp_auto_generated_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Auto Generated Scope",
        copy=False,
        index=True,
    )
    is_sample_data = fields.Boolean(copy=False)
    registration_task_id = fields.Many2one("project.task", compute="_compute_registration_task", string="Registration Task")
    registration_document_line_ids = fields.One2many(
        related="registration_task_id.registration_document_line_ids",
        string="Registration Checklist",
        readonly=False,
    )

    @api.depends("amount")
    def _compute_cpabooks_activity_invoice_value(self):
        for activity in self:
            activity.invoice_value = activity.amount or 0.0

    @api.depends("erp_task_id", "erp_task_id.service_amount")
    def _compute_cpabooks_cont_task_service_amount(self):
        for activity in self:
            activity.cpabooks_cont_task_service_amount = activity.erp_task_id.service_amount or 0.0

    def _cpabooks_activity_resolve_task_for_stagger(self):
        self.ensure_one()
        task = self._erp_activity_resolve_task(self)
        if not task and self.erp_task_id:
            task = self.erp_task_id
        return task

    def _cpabooks_sync_activity_stagger_to_task(self):
        if self.env.context.get("skip_activity_stagger_to_task"):
            return
        for activity in self:
            task = activity._cpabooks_activity_resolve_task_for_stagger()
            if not task or "stagger_type" not in task._fields:
                continue
            stagger = activity.cpabooks_activity_stagger_type or False
            if task.stagger_type != stagger:
                task.with_context(skip_activity_stagger_to_task=True).write({"stagger_type": stagger})

    def _cpabooks_sync_activity_stagger_from_task(self):
        if self.env.context.get("skip_activity_stagger_from_task"):
            return
        for activity in self:
            if activity.cpabooks_activity_stagger_type:
                continue
            task = activity._cpabooks_activity_resolve_task_for_stagger()
            if task and task.stagger_type:
                activity.with_context(skip_activity_stagger_from_task=True).write({
                    "cpabooks_activity_stagger_type": task.stagger_type,
                })

    @api.depends("seq")
    def _compute_act_id(self):
        for activity in self:
            seq = getattr(activity, "seq", False)
            seq = str(seq or "").strip()
            activity.act_id = seq if seq.upper().startswith("ACT") else "ACT-%s" % (seq or activity.id or "")

    def _erp_activity_resolve_task(self, activity):
        Task = self.env["project.task"]
        if "erp_task_id" in activity._fields and activity.erp_task_id:
            return activity.erp_task_id
        if "task_id" in activity._fields and activity.task_id:
            return activity.task_id
        if activity.res_model == "project.task" and activity.res_id:
            return Task.browse(activity.res_id).exists()[:1]
        if activity.res_model == "erp.service.contract" and activity.res_id:
            contract = self.env["erp.service.contract"].browse(activity.res_id).exists()
            if contract:
                return (contract.primary_task_id or contract.all_task_ids[:1]).exists()
        if activity.res_model == "erp.service.contract.line" and activity.res_id:
            line = self.env["erp.service.contract.line"].browse(activity.res_id).exists()
            if line and line.contract_id:
                contract = line.contract_id
                return (contract.primary_task_id or contract.all_task_ids[:1]).exists()
        return Task

    def _erp_activity_resolve_customer(self, activity, task):
        if "partner_id" in activity._fields and activity.partner_id:
            partner = activity.partner_id.commercial_partner_id or activity.partner_id
            return partner
        if task and task.partner_id:
            return task.partner_id.commercial_partner_id or task.partner_id
        if task and task.project_id and task.project_id.partner_id:
            return task.project_id.partner_id.commercial_partner_id or task.project_id.partner_id
        if "project_id" in activity._fields and activity.project_id and activity.project_id.partner_id:
            return activity.project_id.partner_id.commercial_partner_id or activity.project_id.partner_id
        if activity.res_model == "erp.service.contract" and activity.res_id:
            contract = self.env["erp.service.contract"].browse(activity.res_id).exists()
            if contract and contract.customer_id:
                return contract.customer_id.commercial_partner_id or contract.customer_id
        if activity.res_model == "erp.service.contract.line" and activity.res_id:
            line = self.env["erp.service.contract.line"].browse(activity.res_id).exists()
            if line:
                partner = line.partner_id or (line.contract_id.customer_id if line.contract_id else False)
                if partner:
                    return partner.commercial_partner_id or partner
        contract = self._cpabooks_activity_resolve_context_contract()
        if contract and contract.customer_id:
            return contract.customer_id.commercial_partner_id or contract.customer_id
        return self.env["res.partner"]

    @api.depends(
        "res_model",
        "res_id",
        "task_id",
        "task_id.contract_scope_id",
        "task_id.customer_group_id",
        "task_id.partner_id",
        "partner_id",
        "project_id",
        "erp_task_id",
        "erp_project_id",
    )
    def _compute_erp_service_links(self):
        for activity in self:
            task = activity._erp_activity_resolve_task(activity)
            project = task.project_id if task else activity.project_id if "project_id" in activity._fields else False
            if not project and "project_id" in activity._fields and activity.project_id:
                project = activity.project_id
            contract = False
            if activity.res_model == "erp.service.contract" and activity.res_id:
                contract = self.env["erp.service.contract"].browse(activity.res_id).exists()
            elif activity.res_model == "erp.service.contract.line" and activity.res_id:
                line = self.env["erp.service.contract.line"].browse(activity.res_id).exists()
                contract = line.contract_id if line else False
            if not contract:
                contract = activity._cpabooks_activity_resolve_context_contract()
            if not project and contract:
                project = contract.source_project_id or contract.primary_project_id
            customer = activity._erp_activity_resolve_customer(activity, task)
            if not customer and contract and contract.customer_id:
                customer = contract.customer_id.commercial_partner_id or contract.customer_id
            scope = False
            if task and task.contract_scope_id:
                scope = task.contract_scope_id
            elif contract and contract.contract_scope_id:
                scope = contract.contract_scope_id
            group = False
            if task and task.customer_group_id:
                group = task.customer_group_id
            elif contract and contract.customer_group_id:
                group = contract.customer_group_id
            activity.erp_task_id = task.id if task else False
            activity.erp_project_id = project.id if project else False
            activity.erp_customer_id = customer.id if customer else False
            activity.erp_customer_group_id = group.id if group else False
            activity.erp_contract_scope_id = scope.id if scope else False

    def _inverse_erp_customer_id(self):
        for activity in self:
            if "partner_id" not in activity._fields:
                continue
            activity.partner_id = activity.erp_customer_id

    def _inverse_erp_project_id(self):
        for activity in self:
            if "project_id" not in activity._fields:
                continue
            activity.project_id = activity.erp_project_id
            if activity.erp_project_id and activity.erp_project_id.partner_id and not activity.partner_id:
                activity.partner_id = (
                    activity.erp_project_id.partner_id.commercial_partner_id
                    or activity.erp_project_id.partner_id
                )

    def _inverse_erp_task_id(self):
        for activity in self:
            if "task_id" not in activity._fields:
                continue
            if activity.task_id != activity.erp_task_id:
                activity.with_context(skip_activity_task_status=True).task_id = activity.erp_task_id
            if not activity.erp_task_id:
                continue
            if activity.erp_task_id.project_id:
                activity.project_id = activity.erp_task_id.project_id
            elif activity.erp_project_id and not activity.erp_task_id.project_id:
                activity.erp_task_id.sudo().write({"project_id": activity.erp_project_id.id})
            if activity.erp_task_id.partner_id and not activity.partner_id:
                activity.partner_id = (
                    activity.erp_task_id.partner_id.commercial_partner_id
                    or activity.erp_task_id.partner_id
                )
            elif (
                activity.erp_task_id.project_id
                and activity.erp_task_id.project_id.partner_id
                and not activity.partner_id
            ):
                activity.partner_id = (
                    activity.erp_task_id.project_id.partner_id.commercial_partner_id
                    or activity.erp_task_id.project_id.partner_id
                )

    def _inverse_erp_contract_scope_id(self):
        Task = self.env["project.task"].sudo()
        for activity in self:
            task = activity._erp_activity_resolve_task(activity)
            if not task or "contract_scope_id" not in task._fields:
                continue
            scope_id = activity.erp_contract_scope_id.id if activity.erp_contract_scope_id else False
            if task.contract_scope_id.id != scope_id:
                Task.browse(task.id).write({"contract_scope_id": scope_id})

    @api.model
    def _erp_strip_unknown_activity_fields(self, vals):
        """Drop UI-only keys (e.g. removed due_date_shortcut) before create/write."""
        if not vals:
            return vals
        Activity = self.env["mail.activity"]
        return {
            key: value
            for key, value in vals.items()
            if key in Activity._fields and not Activity._fields[key].automatic
        }

    def _erp_prepare_activity_vals(self, vals):
        vals = self._erp_strip_unknown_activity_fields(dict(vals))
        if vals.get("erp_customer_id") and "partner_id" not in vals:
            vals["partner_id"] = vals["erp_customer_id"]
        if vals.get("erp_task_id"):
            if "task_id" not in vals:
                vals["task_id"] = vals["erp_task_id"]
            task = self.env["project.task"].browse(vals["erp_task_id"])
            if task.exists():
                if task.project_id and "project_id" not in vals:
                    vals["project_id"] = task.project_id.id
                elif vals.get("erp_project_id") and not task.project_id:
                    vals.setdefault("project_id", vals["erp_project_id"])
                if task.partner_id and "partner_id" not in vals:
                    vals["partner_id"] = task.partner_id.id
                elif task.project_id.partner_id and "partner_id" not in vals:
                    vals["partner_id"] = task.project_id.partner_id.id
        elif vals.get("erp_project_id") and "project_id" not in vals:
            vals["project_id"] = vals["erp_project_id"]
        if vals.get("project_id") and vals.get("task_id") and "project_id" in self.env["project.task"]._fields:
            task = self.env["project.task"].browse(vals["task_id"])
            if task.exists() and not task.project_id:
                task.sudo().write({"project_id": vals["project_id"]})
        return vals

    def _erp_sync_task_project_from_activity(self):
        """Push project/customer/group from activity onto linked task when task fields are empty."""
        self._cpabooks_shell_sync_linked_task_from_activity()

    def _cpabooks_shell_sync_linked_task_from_activity(self):
        Task = self.env["project.task"].sudo()
        for activity in self:
            task = activity._erp_activity_resolve_task(activity)
            if not task:
                continue
            updates = {}
            project = False
            if "project_id" in activity._fields and activity.project_id:
                project = activity.project_id
            elif activity.erp_project_id:
                project = activity.erp_project_id
            if project and not task.project_id:
                updates["project_id"] = project.id
            partner = activity._erp_activity_resolve_customer(activity, task)
            if partner and not task.partner_id:
                updates["partner_id"] = partner.id
            group = activity.erp_customer_group_id
            if not group and task.customer_group_id:
                group = task.customer_group_id
            if group and not task.customer_group_id:
                updates["customer_group_id"] = group.id
            if updates:
                Task.browse(task.id).write(updates)

    def _erp_repair_planning_slots_for_activities(self):
        if "planning.slot" not in self.env:
            return
        PlanningSlot = self.env["planning.slot"]
        if "task_id" not in PlanningSlot._fields:
            return
        if not hasattr(PlanningSlot, "_repair_task_project_mismatch"):
            return
        task_ids = set()
        for activity in self:
            if "task_id" in activity._fields and activity.task_id:
                task_ids.add(activity.task_id.id)
            if activity.erp_task_id:
                task_ids.add(activity.erp_task_id.id)
        if not task_ids:
            return
        slot_ids = PlanningSlot.sudo().search([("task_id", "in", list(task_ids))]).ids
        if slot_ids:
            PlanningSlot._repair_task_project_mismatch(slot_ids=slot_ids)

    def _get_project_mail_activity(self):
        """Keep project aligned with task when possible; never block saves on mismatch."""
        if hasattr(super(MailActivity, self), "_get_linked_task"):
            self._get_linked_task()
        for rec in self:
            if "task_id" not in rec._fields or not rec.task_id or not rec.task_id.project_id:
                continue
            target_project = rec.task_id.project_id
            if rec.project_id != target_project:
                super(MailActivity, rec.with_context(skip_activity_project_sync=True)).write({
                    "project_id": target_project.id,
                })

    def _compute_registration_task(self):
        has_task_field = "task_id" in self._fields
        Task = self.env["project.task"]
        for activity in self:
            task = Task
            if has_task_field and activity.task_id:
                task = activity.task_id
            elif activity.res_model == "project.task" and activity.res_id:
                task = Task.browse(activity.res_id)
            activity.registration_task_id = task.exists()[:1]

    def _registration_checklist_task(self):
        self.ensure_one()
        task = self.registration_task_id
        if not task:
            raise UserError(
                _("Link this activity to a project task before editing the registration checklist.")
            )
        return task

    def _write_registration_checklist(self, commands):
        task = self._registration_checklist_task()
        task.write({"registration_document_line_ids": commands})

    @api.onchange("project_id")
    def _action_update_task(self):
        """Do not clear task when project changes (schedule activity default)."""
        if self.project_id and self.project_id.partner_id and not self.partner_id:
            self.partner_id = self.project_id.partner_id.commercial_partner_id or self.project_id.partner_id

    @api.onchange("task_id")
    def get_customer(self):
        """Fill customer from task/project when available; never force-clear manual entry."""
        if self.task_id and not self.task_id.project_id:
            project = self.erp_project_id if self.erp_project_id else (
                self.project_id if "project_id" in self._fields and self.project_id else False
            )
            if project:
                self.task_id.project_id = project
                if "project_id" in self._fields:
                    self.project_id = project
                self.erp_project_id = project
        if self.task_id and self.task_id.partner_id:
            self.partner_id = self.task_id.partner_id.commercial_partner_id or self.task_id.partner_id
        elif (
            self.task_id
            and self.task_id.project_id
            and self.task_id.project_id.partner_id
            and not self.partner_id
        ):
            self.partner_id = (
                self.task_id.project_id.partner_id.commercial_partner_id
                or self.task_id.project_id.partner_id
            )
        if hasattr(self, "_sync_schedule_dates"):
            self._sync_schedule_dates()

    @api.onchange("erp_customer_id")
    def _onchange_erp_customer_id(self):
        if self.erp_customer_id and "partner_id" in self._fields:
            self.partner_id = self.erp_customer_id

    @api.onchange("erp_task_id")
    def _onchange_erp_task_id(self):
        if not self.erp_task_id:
            return
        if "task_id" in self._fields:
            self.task_id = self.erp_task_id
        if self.erp_task_id.project_id:
            self.erp_project_id = self.erp_task_id.project_id
            if "project_id" in self._fields:
                self.project_id = self.erp_task_id.project_id
        elif self.erp_project_id:
            self.erp_task_id.project_id = self.erp_project_id
            if "project_id" in self._fields:
                self.project_id = self.erp_project_id
        if self.erp_task_id.partner_id and not self.partner_id:
            self.partner_id = self.erp_task_id.partner_id.commercial_partner_id or self.erp_task_id.partner_id
        elif self.erp_task_id.project_id.partner_id and not self.partner_id:
            self.partner_id = (
                self.erp_task_id.project_id.partner_id.commercial_partner_id
                or self.erp_task_id.project_id.partner_id
            )

    @api.onchange("erp_project_id")
    def _onchange_erp_project_id(self):
        if "project_id" in self._fields:
            self.project_id = self.erp_project_id
        if self.erp_task_id and (
            not self.erp_project_id or self.erp_task_id.project_id != self.erp_project_id
        ):
            self.erp_task_id = False
            if "task_id" in self._fields:
                self.task_id = False
        if self.erp_project_id and self.erp_project_id.partner_id and not self.partner_id:
            self.partner_id = (
                self.erp_project_id.partner_id.commercial_partner_id
                or self.erp_project_id.partner_id
            )
        if self.erp_project_id:
            task_domain = [("project_id", "=", self.erp_project_id.id)]
        else:
            task_domain = [("id", "=", 0)]
        return {"domain": {"erp_task_id": task_domain}}

    def _erp_activity_task(self):
        self.ensure_one()
        if self.erp_task_id:
            return self.erp_task_id
        if "task_id" in self._fields and self.task_id:
            return self.task_id
        return self.env["project.task"]

    def _erp_activity_role_user(self, role):
        self.ensure_one()
        task = self._erp_activity_task()
        if task:
            return task._erp_approval_user(role)
        config = self.env["erp.service.ui.configuration"].sudo().get_default_config()
        if role == "check":
            return config.checked_by_user_id
        if role == "approve":
            return config.approved_by_user_id
        return config.process_by_user_id

    def _erp_assign_activity_role(self, role):
        messages = {
            "process": _("Set Process by on the task or on Settings → Approval Matrix first."),
            "check": _("Set Checked by on the task or on Settings → Approval Matrix first."),
            "approve": _("Set Approved by on the task or on Settings → Approval Matrix first."),
        }
        assigned_user = self.env["res.users"]
        for activity in self:
            user = activity._erp_activity_role_user(role)
            if not user:
                raise UserError(messages[role])
            activity.sudo().write({"user_id": user.id})
            assigned_user = user
        return self._erp_open_assignee_dashboard(assigned_user)

    def _erp_open_assignee_dashboard(self, user):
        """After send-to processor/checker/approver, open that user's My Activity Dashboard."""
        if not user:
            return True
        Dash = self.env["erp.service.dashboard"]
        dash = Dash.create({
            "assigned_scope": "selected",
            "dashboard_user_id": user.id,
            "assigned_user_ids": [(6, 0, [user.id])],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("My Activity Dashboard"),
            "res_model": "erp.service.dashboard",
            "view_mode": "form",
            "view_id": self.env.ref("co_erp_tally.erp_service_dashboard_view_form").id,
            "res_id": dash.id,
            "target": "current",
        }

    def _erp_open_done_activity_page(self):
        """After Mark as Done, open the Done Activity form for this record."""
        activity = self[:1]
        action = self.env.ref(
            "co_erp_tally.done_mail_activity_all_action"
        ).read()[0]
        form_view = self.env.ref(
            "co_erp_tally.done_mail_activity_view_form",
            raise_if_not_found=False,
        )
        views = [(form_view.id, "form")] if form_view else [(False, "form")]
        action.update({
            "res_id": activity.id,
            "view_mode": "form",
            "views": views,
            "target": "current",
            "context": dict(self.env.context, active_test=False),
        })
        return action

    def action_erp_assign_processor(self):
        return self._erp_assign_activity_role("process")

    def action_erp_assign_checker(self):
        return self._erp_assign_activity_role("check")

    def action_erp_assign_approver(self):
        return self._erp_assign_activity_role("approve")

    def write(self, vals):
        if "registration_document_line_ids" in vals:
            commands = vals.pop("registration_document_line_ids")
            for activity in self:
                activity._write_registration_checklist(commands)
        vals = self._erp_prepare_activity_vals(vals)
        result = super().write(vals)
        self._erp_sync_task_project_from_activity()
        self._erp_repair_planning_slots_for_activities()
        self._erp_stamp_vat_filing_selected()
        return result

    def _get_service_tasks(self):
        tasks = self.env["project.task"]
        has_task_field = "task_id" in self._fields
        for activity in self:
            if has_task_field and activity.task_id:
                tasks |= activity.task_id
            elif activity.res_model == "project.task" and activity.res_id:
                tasks |= self.env["project.task"].browse(activity.res_id)
        return tasks.exists()

    @api.constrains("summary")
    def _check_summary_length(self):
        for activity in self:
            if activity.summary and len(activity.summary) > 50:
                raise UserError(_("Activity summary cannot exceed 50 characters."))

    @api.model
    def _cpabooks_activity_resolve_context_contract(self):
        """Resolve CPT register from create/schedule context."""
        Contract = self.env["erp.service.contract"]
        ctx = self.env.context
        contract_id = ctx.get("default_service_contract_id")
        if contract_id:
            contract = Contract.browse(contract_id).exists()
            if contract:
                return contract
        if ctx.get("default_res_model") == "erp.service.contract" and ctx.get("default_res_id"):
            contract = Contract.browse(ctx["default_res_id"]).exists()
            if contract:
                return contract
        res_model_id = ctx.get("default_res_model_id")
        if res_model_id and ctx.get("default_res_id"):
            model = self.env["ir.model"].browse(res_model_id).exists()
            if model and model.model == "erp.service.contract":
                contract = Contract.browse(ctx["default_res_id"]).exists()
                if contract:
                    return contract
        if ctx.get("active_model") == "erp.service.contract" and ctx.get("active_id"):
            contract = Contract.browse(ctx["active_id"]).exists()
            if contract:
                return contract
        if ctx.get("cpabooks_shell_source_model") == "erp.service.contract" and ctx.get("cpabooks_shell_source_id"):
            contract = Contract.browse(ctx["cpabooks_shell_source_id"]).exists()
            if contract:
                return contract
        if ctx.get("active_model") == "erp.service.contract.line" and ctx.get("active_id"):
            line = self.env["erp.service.contract.line"].browse(ctx["active_id"]).exists()
            if line and line.contract_id:
                return line.contract_id
        if ctx.get("cpabooks_shell_source_model") == "erp.service.contract.line" and ctx.get("cpabooks_shell_source_id"):
            line = self.env["erp.service.contract.line"].browse(ctx["cpabooks_shell_source_id"]).exists()
            if line and line.contract_id:
                return line.contract_id
        return Contract

    @api.model
    def _cpabooks_activity_resolve_context_task(self):
        Task = self.env["project.task"]
        task_id = self.env.context.get("default_erp_task_id") or self.env.context.get("default_task_id")
        if task_id:
            task = Task.browse(task_id)
            if task.exists():
                return task
        if self.env.context.get("default_res_model") == "project.task" and self.env.context.get("default_res_id"):
            task = Task.browse(self.env.context["default_res_id"])
            if task.exists():
                return task
        contract = self._cpabooks_activity_resolve_context_contract()
        if contract:
            task = contract.primary_task_id or contract.all_task_ids[:1]
            if task:
                return task
            if contract.source_project_id:
                task = contract.source_project_id.task_ids[:1]
                if task:
                    return task
        return Task

    @api.model
    def _cpabooks_activity_vals_from_task(self, task, vals=None):
        vals = dict(vals or {})
        if not task or not task.exists():
            return vals
        partner = task.partner_id
        if not partner and "erp_customer_partner_id" in task._fields:
            partner = task.erp_customer_partner_id
        if not partner and task.project_id:
            partner = task.project_id.partner_id
        contract = _cp_shell._cpabooks_shell_resolve_task_contract(task)
        # Always set ERP shell links (even if chatter linked activity to CPT contract).
        if task.project_id:
            vals["erp_project_id"] = task.project_id.id
            if "project_id" in self._fields:
                vals["project_id"] = task.project_id.id
        vals["erp_task_id"] = task.id
        if "task_id" in self._fields:
            vals["task_id"] = task.id
        if partner:
            vals["erp_customer_id"] = partner.id
            if "partner_id" in self._fields:
                vals["partner_id"] = partner.id
        elif contract and contract.customer_id:
            partner = contract.customer_id.commercial_partner_id or contract.customer_id
            vals["erp_customer_id"] = partner.id
            if "partner_id" in self._fields:
                vals["partner_id"] = partner.id
        scope = task.contract_scope_id if "contract_scope_id" in task._fields else False
        if not scope and contract:
            scope = contract.contract_scope_id
        if scope:
            vals["erp_contract_scope_id"] = scope.id
        group = task.customer_group_id if "customer_group_id" in task._fields else False
        if not group and contract:
            group = contract.customer_group_id
        if group:
            vals["erp_customer_group_id"] = group.id
        # Only attach document to task when no document link was provided yet.
        if not vals.get("res_model") and not vals.get("res_model_id"):
            vals["res_model"] = "project.task"
            vals["res_id"] = task.id
            model_id = self.env["ir.model"]._get_id("project.task")
            if model_id:
                vals["res_model_id"] = model_id
        contract_amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
        if contract_amount and not vals.get("amount"):
            vals["amount"] = contract_amount
        if "stagger_type" in task._fields and task.stagger_type and not vals.get("cpabooks_activity_stagger_type"):
            vals["cpabooks_activity_stagger_type"] = task.stagger_type
        if "company_id" in self._fields and task.company_id and not vals.get("company_id"):
            vals["company_id"] = task.company_id.id
        if "user_id" in self._fields and task.user_id and not vals.get("user_id"):
            vals["user_id"] = task.user_id.id
        return vals

    @api.model
    def _cpabooks_activity_vals_from_context(self, vals=None):
        """Fill activity defaults from action context when no task is pre-linked."""
        vals = dict(vals or {})
        ctx = self.env.context
        task = self._cpabooks_activity_resolve_context_task()
        if task:
            return self._cpabooks_activity_vals_from_task(task, vals)

        contract = self._cpabooks_activity_resolve_context_contract()
        if contract:
            project = contract.source_project_id or contract.primary_project_id
            if project:
                vals["erp_project_id"] = project.id
                if "project_id" in self._fields:
                    vals["project_id"] = project.id
            if contract.customer_id:
                partner = contract.customer_id.commercial_partner_id or contract.customer_id
                vals["erp_customer_id"] = partner.id
                if "partner_id" in self._fields:
                    vals["partner_id"] = partner.id
            if contract.customer_group_id:
                vals["erp_customer_group_id"] = contract.customer_group_id.id
            if contract.contract_scope_id:
                vals["erp_contract_scope_id"] = contract.contract_scope_id.id
            return vals
        project_id = ctx.get("default_erp_project_id") or ctx.get("default_project_id")
        if project_id:
            vals["erp_project_id"] = project_id
            if "project_id" in self._fields:
                vals["project_id"] = project_id
        partner_id = ctx.get("default_erp_customer_id") or ctx.get("default_partner_id") or ctx.get("default_customer_id")
        if partner_id:
            vals["erp_customer_id"] = partner_id
            if "partner_id" in self._fields:
                vals["partner_id"] = partner_id
        scope_id = ctx.get("default_erp_contract_scope_id") or ctx.get("default_contract_scope_id")
        if scope_id:
            vals["erp_contract_scope_id"] = scope_id
        group_id = ctx.get("default_erp_customer_group_id") or ctx.get("default_customer_group_id")
        if group_id:
            vals["erp_customer_group_id"] = group_id
        task_id = ctx.get("default_erp_task_id") or ctx.get("default_task_id")
        if task_id:
            vals["erp_task_id"] = task_id
            if "task_id" in self._fields:
                vals["task_id"] = task_id
            if not vals.get("res_model") and not vals.get("res_model_id"):
                vals["res_model"] = "project.task"
                vals["res_id"] = task_id
        return vals

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if "repeat_period" in fields_list and not values.get("repeat_period"):
            values["repeat_period"] = "quarterly"
        task = self._cpabooks_activity_resolve_context_task()
        if task:
            values = self._cpabooks_activity_vals_from_task(task, values)
            if "summary" in fields_list or not fields_list:
                if not values.get("summary"):
                    summary = _cp_shell._cpabooks_shell_activity_summary_from_task(task)
                    if summary:
                        values["summary"] = summary
        else:
            values = self._cpabooks_activity_vals_from_context(values)
            if self.env.context.get("cpabooks_activity_summary_pending") or self.env.context.get("default_summary") is False:
                if "summary" in fields_list or not fields_list:
                    values["summary"] = False
        return values

    def action_feedback_schedule_next(self, feedback=False):
        ctx = {}
        for activity in self:
            task = activity._erp_activity_resolve_task(activity)
            if not task:
                continue
            ctx.update({
                "default_task_id": task.id,
                "default_erp_task_id": task.id,
                "default_res_model": "project.task",
                "default_res_id": task.id,
            })
            if task.project_id:
                ctx["default_project_id"] = task.project_id.id
                ctx["default_erp_project_id"] = task.project_id.id
            partner = task.partner_id or (task.project_id.partner_id if task.project_id else False)
            if partner:
                ctx["default_partner_id"] = partner.id
        return super(MailActivity, self.with_context(**ctx)).action_feedback_schedule_next(feedback=feedback)

    @api.onchange("recurring_activity")
    def _onchange_recurring_activity(self):
        super_onchange = getattr(super(MailActivity, self), "_onchange_recurring_activity", False)
        if super_onchange:
            super_onchange()
        for activity in self:
            if activity.recurring_activity:
                activity.repeat_period = activity.repeat_period or "quarterly"
                if activity.repeat_period == "monthly":
                    activity.repeat_period = "quarterly"

    @api.model_create_multi
    def create(self, vals_list):
        repeat_defaults = {
            "daily": 7,
            "weekly": 4,
            "monthly": 12,
            "quarterly": 4,
            "yearly": 1,
        }
        registration_commands_by_index = []
        for vals in vals_list:
            vals = self._erp_prepare_activity_vals(vals)
            if not vals.get("task_id") and not vals.get("erp_task_id"):
                task = self._cpabooks_activity_resolve_context_task()
                if task:
                    vals = self._cpabooks_activity_vals_from_task(task, vals)
            registration_commands_by_index.append(vals.pop("registration_document_line_ids", False))
            if vals.get("summary") and len(vals["summary"]) > 50:
                raise UserError(_("Activity summary cannot exceed 50 characters."))
            if not vals.get("repeat_period"):
                vals["repeat_period"] = "quarterly"
            if vals.get("recurring_activity") and not vals.get("repeat_number"):
                vals["repeat_number"] = repeat_defaults.get(vals.get("repeat_period") or "quarterly", 4)
        requested_summary_by_index = [vals.get("summary") for vals in vals_list]
        activities = super().create(vals_list)
        for activity, commands in zip(activities, registration_commands_by_index):
            if commands:
                activity._write_registration_checklist(commands)
        for activity, requested_summary in zip(activities, requested_summary_by_index):
            if requested_summary and activity.summary != requested_summary:
                activity.with_context(skip_activity_summary_restore=True).write({"summary": requested_summary})
        if not self.env.context.get("skip_recurring_activity_generation"):
            activities.filtered(lambda activity: activity.recurring_activity and activity.repeat_number).write({
                "erp_repeat_generated": True,
            })
        Contract = self.env["erp.service.contract"]
        has_task_field = "task_id" in activities._fields
        for activity in activities:
            if activity.res_model == "erp.service.contract" and activity.res_id:
                contract = Contract.browse(activity.res_id)
                if contract.exists():
                    task = activity.task_id if has_task_field and activity.task_id else contract.all_task_ids[:1]
                    project = task.project_id if task else contract.primary_project_id
                    message_bits = [activity.summary or _("Activity created")]
                    if project:
                        message_bits.append(_("Project: %s") % project.display_name)
                    if task:
                        message_bits.append(_("Task: %s") % task.name)
                    contract.message_post(body="<br/>".join(message_bits))
        activities._erp_sync_task_project_from_activity()
        activities._erp_stamp_vat_filing_selected()
        activities._cpabooks_sync_activity_stagger_from_task()
        activities._get_service_tasks()._sync_service_financials()
        activities._erp_repair_planning_slots_for_activities()
        return activities

    @api.onchange("repeat_period")
    def _onchange_repeat_period(self):
        super_onchange = getattr(super(MailActivity, self), "_onchange_repeat_period", False)
        if super_onchange:
            super_onchange()
        default_counts = {
            "daily": 7,
            "weekly": 4,
            "monthly": 12,
            "quarterly": 4,
            "yearly": 1,
        }
        for activity in self:
            if activity.recurring_activity and activity.repeat_period and not activity.repeat_number:
                activity.repeat_number = default_counts.get(activity.repeat_period, 12)

    def _get_recurring_deadline(self, occurrence_index):
        self.ensure_one()
        base_deadline = self.date_deadline or fields.Date.context_today(self)
        if self.repeat_period == "daily":
            return base_deadline + relativedelta(days=occurrence_index)
        if self.repeat_period == "weekly":
            return base_deadline + relativedelta(weeks=occurrence_index)
        month_delta = {
            "monthly": occurrence_index,
            "quarterly": occurrence_index * 3,
            "yearly": occurrence_index * 12,
        }.get(self.repeat_period or "monthly", occurrence_index)
        next_date = base_deadline + relativedelta(months=month_delta)
        target_day = int(self.repeat_day_of_month or next_date.day)
        last_day = calendar.monthrange(next_date.year, next_date.month)[1]
        return next_date.replace(day=min(target_day, last_day))

    def _generate_recurring_activities(self):
        self.ensure_one()
        repeat_count = max(self.repeat_number or 0, 0)
        if not repeat_count:
            return self.env["mail.activity"]

        generated_activities = self.env["mail.activity"]
        for occurrence_index in range(1, repeat_count + 1):
            recurring_deadline = self._get_recurring_deadline(occurrence_index)
            start_date = self.start_date
            end_date = self.end_date or self.date_deadline
            if start_date and end_date:
                start_date = recurring_deadline - relativedelta(days=(end_date - start_date).days)
            vals = self.copy_data({
                "summary": self.summary,
                "date_deadline": recurring_deadline,
                "start_date": start_date or recurring_deadline,
                "end_date": recurring_deadline,
                "state": "planned",
                "activity_done_feedback": False,
                "compilation_date": False,
                "time_taken_compilation": 0,
                "total_spent_time": 0,
            })[0]
            vals.pop("timesheet_ids", None)
            # A copy never repeats again (only the first activity makes the series).
            vals["erp_repeat_generated"] = True
            vals = self._erp_strip_unknown_activity_fields(vals)
            generated_activities |= self.with_context(skip_recurring_activity_generation=True).create(vals)
        return generated_activities

    def action_close_dialog(self):
        result = super().action_close_dialog()
        self.ensure_one()
        if not self.recurring_activity or not self.repeat_number:
            return result
        repeat_count = max(self.repeat_number or 0, 0)
        if not repeat_count:
            return result
        if not self.erp_repeat_generated:
            generated_activities = self._generate_recurring_activities()
            repeat_count = len(generated_activities)
            self.with_context(skip_recurring_activity_generation=True).write({
                "erp_repeat_generated": True,
            })
            if not repeat_count:
                return result
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Activities Created"),
                "message": _("Successfully created %s activity reports.") % repeat_count,
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def write(self, vals):
        if vals.get("summary") and len(vals["summary"]) > 50:
            raise UserError(_("Activity summary cannot exceed 50 characters."))
        tasks = self._get_service_tasks()
        result = super().write(vals)
        if (
            not self.env.context.get("skip_recurring_activity_generation")
            and {"recurring_activity", "repeat_number", "repeat_period", "repeat_day_of_month"} & set(vals)
        ):
            # Repeat switched on (or the count set) by Edit: make the series once, like on create.
            for activity in self.filtered(
                lambda act: act.recurring_activity and act.repeat_number > 0
                and not act.erp_repeat_generated and act.active and act.state != "done"
            ):
                activity._generate_recurring_activities()
                activity.with_context(skip_recurring_activity_generation=True).write({"erp_repeat_generated": True})
        if "cpabooks_activity_stagger_type" in vals:
            self._cpabooks_sync_activity_stagger_to_task()
        if any(field in vals for field in ("task_id", "erp_task_id", "res_model", "res_id")):
            self._cpabooks_sync_activity_stagger_from_task()
        (tasks | self._get_service_tasks())._sync_service_financials()
        return result

    def unlink(self):
        tasks = self._get_service_tasks()
        result = super().unlink()
        tasks._sync_service_financials()
        return result


class ProjectTaskType(models.Model):
    _inherit = "project.task.type"

    @api.model
    def _erp_service_status_key(self, name):
        status_name = (name or "").strip().lower()
        # "1. To Do" → "to do"
        if status_name and status_name[0].isdigit():
            parts = status_name.split(".", 1)
            if len(parts) == 2:
                status_name = parts[1].strip()
        if status_name in ("to do", "todo") or status_name.startswith("to do"):
            return "todo"
        if "progress" in status_name or status_name in ("ongoing", "inprogress"):
            return "in_progress"
        if "done" in status_name or "complete" in status_name:
            return "done"
        if "hold" in status_name:
            return "hold"
        if "follow" in status_name:
            return "follow_up"
        return False

    @api.model
    def _erp_service_is_primary_status(self, name):
        return bool(self._erp_service_status_key(name))

    @api.model
    def _erp_service_fold_value(self, name):
        status_key = self._erp_service_status_key(name)
        if status_key in ("done", "hold"):
            return True
        if status_key in ("todo", "in_progress"):
            return False
        return None

    @api.model
    def _erp_service_ensure_default_stages(self):
        defaults = [
            ("1. To Do", 10),
            ("In Progress", 20),
            ("Done", 30),
            ("Hold", 40),
            ("Follow Up", 45),
        ]
        existing = self.search([])
        existing_keys = {
            self._erp_service_status_key(stage.name): stage
            for stage in existing
            if self._erp_service_status_key(stage.name)
        }
        for name, sequence in defaults:
            key = self._erp_service_status_key(name)
            if key in existing_keys:
                continue
            self.with_context(skip_erp_stage_dup_check=True).create({
                "name": name,
                "sequence": sequence,
                "fold": self._erp_service_fold_value(name),
            })

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            fold_value = self._erp_service_fold_value(vals.get("name"))
            if fold_value is not None:
                vals["fold"] = fold_value
        stages = super().create(vals_list)
        return stages

    def write(self, vals):
        if "name" in vals and "fold" not in vals:
            fold_value = self._erp_service_fold_value(vals.get("name"))
            if fold_value is not None:
                vals["fold"] = fold_value
        return super().write(vals)

    def init(self):
        self.env.cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'res_users'")
        columns = {row[0] for row in self.env.cr.fetchall()}
        needed = {name for name, field in self.env['res.users']._fields.items() if field.store and field.column_type}
        if not needed <= columns:
            return  # fresh install: co_erp_tally post_init_hook runs init() again
        self._erp_service_ensure_default_stages()
        for stage in self.search([]):
            fold_value = self._erp_service_fold_value(stage.name)
            if fold_value is not None and stage.fold != fold_value:
                stage.write({"fold": fold_value})
