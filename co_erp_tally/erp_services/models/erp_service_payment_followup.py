# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape

from .erp_service_monthly_table_common import (
    AMOUNT_EPSILON,
    format_master_table_amount,
    iter_esd_payment_plan_buckets,
    monthly_table_form_url,
    payment_plan_amount_on_date,
    payment_plan_primary_date,
    payment_plan_schedule_source,
)


class ErpServicePaymentFollowup(models.Model):
    _name = "erp.service.payment.followup"
    _description = "Receivable Follow up"
    _order = "followup_date asc, partner_id, id"

    INCOME_SOURCE_TYPES = (
        "quotation",
        "invoice",
        "task",
        "crm",
        "cont_order",
        "cpt_register",
    )

    name = fields.Char(string="Task Name", required=True, index=True)
    partner_id = fields.Many2one("res.partner", string="Customer Name", required=True, index=True)
    source_type = fields.Selection(
        [
            ("quotation", "Quotation"),
            ("invoice", "Inv"),
            ("task", "Task"),
            ("crm", "CRM"),
            ("cont_order", "Cont. Order"),
            ("cpt_register", "CPT Cont. Register"),
            ("spt_register", "SPT Register"),
            ("spt_line", "SPT Cont. Order"),
        ],
        string="Source",
        required=True,
        index=True,
    )
    res_model = fields.Char(required=True, index=True)
    res_id = fields.Integer(required=True, index=True)
    followup_date = fields.Date(string="Follow-up Date", required=True, index=True)
    user_id = fields.Many2one("res.users", string="Scheduled By", default=lambda self: self.env.user, index=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(
        "res.currency",
        related="company_id.currency_id",
        string="Currency",
        readonly=True,
    )
    state = fields.Selection([("open", "Open"), ("done", "Done")], default="open", index=True)
    board_column = fields.Selection(
        [
            ("today", "Today"),
            ("tomorrow", "Tomorrow"),
            ("next_week", "This Week"),
            ("next_month", "This Month"),
        ],
        string="Board Column",
        compute="_compute_board_column",
        store=True,
        index=True,
        group_expand="_read_group_board_columns",
    )
    followup_amount = fields.Monetary(
        string="Amount",
        currency_field="currency_id",
        compute="_compute_followup_amount",
    )
    amt_today = fields.Monetary(
        string="Today Amount",
        currency_field="currency_id",
        compute="_compute_bucket_columns",
    )
    amt_tomorrow = fields.Monetary(
        string="Tomorrow Amount",
        currency_field="currency_id",
        compute="_compute_bucket_columns",
    )
    amt_next_week = fields.Monetary(
        string="Next Week Amount",
        currency_field="currency_id",
        compute="_compute_bucket_columns",
    )
    amt_next_month = fields.Monetary(
        string="Next Month Amount",
        currency_field="currency_id",
        compute="_compute_bucket_columns",
    )
    col_today = fields.Html(string="Today", compute="_compute_bucket_columns", sanitize=False)
    col_tomorrow = fields.Html(string="Tomorrow", compute="_compute_bucket_columns", sanitize=False)
    col_next_week = fields.Html(string="Next Week", compute="_compute_bucket_columns", sanitize=False)
    col_next_month = fields.Html(string="Next Month", compute="_compute_bucket_columns", sanitize=False)

    _sql_constraints = [
        (
            "payment_followup_source_unique",
            "unique(res_model, res_id)",
            "A payment follow-up already exists for this source record.",
        ),
    ]

    @api.model
    def _reference_today(self):
        return fields.Date.context_today(self)

    @api.model
    def _bucket_bounds(self, today=None):
        today = today or self._reference_today()
        tomorrow = today + relativedelta(days=1)
        week_end = today + relativedelta(days=7)
        month_start = today + relativedelta(days=20)
        month_end = today + relativedelta(days=29)
        return {
            "today": today,
            "tomorrow": tomorrow,
            "week_end": week_end,
            "month_start": month_start,
            "month_end": month_end,
        }

    @api.model
    def followup_date_from_option(self, option, custom_date=None):
        today = self._reference_today()
        if option == "today":
            return today
        if option == "tomorrow":
            return today + relativedelta(days=1)
        if option == "next_week":
            return today + relativedelta(days=7)
        if option == "this_month":
            return today + relativedelta(days=20)
        if option == "custom":
            if not custom_date:
                raise UserError(_("Select a custom follow-up date."))
            return custom_date
        raise UserError(_("Unknown follow-up schedule option."))

    @api.model
    def _income_board_base_domain(self):
        return [
            ("state", "=", "open"),
            ("source_type", "in", list(self.INCOME_SOURCE_TYPES)),
        ]

    @api.model
    def _board_window_domain(self):
        bounds = self._bucket_bounds()
        return [
            ("followup_date", ">=", bounds["today"]),
            ("followup_date", "<=", bounds["month_end"]),
        ]

    @api.model
    def _read_group_board_columns(self, stages, domain, order):
        return ["today", "tomorrow", "next_week", "next_month"]

    @api.depends("followup_date", "state")
    def _compute_board_column(self):
        bounds = self._bucket_bounds()
        today = bounds["today"]
        for rec in self:
            rec.board_column = rec._bucket_key(rec.followup_date, today, bounds) if rec.state == "open" else False

    @api.depends("followup_date", "res_model", "res_id", "company_id")
    def _compute_followup_amount(self):
        for rec in self:
            rec.followup_amount = rec._amount_for_followup_date()

    @api.depends("followup_date", "res_model", "res_id", "company_id", "state")
    def _compute_bucket_columns(self):
        bounds = self._bucket_bounds()
        today = bounds["today"]
        for rec in self:
            amount = rec._amount_for_followup_date()
            rec.amt_today = amount if rec._bucket_key(rec.followup_date, today, bounds) == "today" else 0.0
            rec.amt_tomorrow = amount if rec._bucket_key(rec.followup_date, today, bounds) == "tomorrow" else 0.0
            rec.amt_next_week = amount if rec._bucket_key(rec.followup_date, today, bounds) == "next_week" else 0.0
            rec.amt_next_month = amount if rec._bucket_key(rec.followup_date, today, bounds) == "next_month" else 0.0
            rec.col_today = rec._format_drill_amount_cell(rec.amt_today)
            rec.col_tomorrow = rec._format_drill_amount_cell(rec.amt_tomorrow)
            rec.col_next_week = rec._format_drill_amount_cell(rec.amt_next_week)
            rec.col_next_month = rec._format_drill_amount_cell(rec.amt_next_month)

    def _bucket_key(self, followup, today, bounds):
        if not followup:
            return False
        followup = fields.Date.to_date(followup)
        if followup == today:
            return "today"
        if followup == bounds["tomorrow"]:
            return "tomorrow"
        if bounds["tomorrow"] < followup <= bounds["week_end"]:
            return "next_week"
        if bounds["month_start"] <= followup <= bounds["month_end"]:
            return "next_month"
        return False

    def _get_source_record(self):
        self.ensure_one()
        if not self.res_model or not self.res_id:
            return self.env["res.partner"].browse()
        try:
            return self.env[self.res_model].browse(self.res_id).exists()
        except KeyError:
            return self.env["res.partner"].browse()

    def _default_fallback_amount(self, source):
        model = source._name
        if model == "crm.lead":
            return float(source.expected_revenue or 0.0)
        if model == "sale.order":
            return float(source.amount_total or 0.0)
        if model == "account.move":
            return float(source.amount_residual or source.amount_total or 0.0)
        if model == "project.task":
            for field_name in ("service_amount", "amount", "amount_monthly_value", "service_monthly_amount"):
                if field_name in source._fields and source[field_name]:
                    return float(source[field_name])
        if model == "erp.service.contract.line":
            return float(source.amount or 0.0)
        if model == "erp.service.contract":
            for field_name in ("contract_amount", "monthly_amount", "invoice_value"):
                if field_name in source._fields and source[field_name]:
                    return float(source[field_name])
        if model == "erp.service.spt":
            return float(source.due_amount or source.total_amount or 0.0)
        if model == "erp.service.spt.line":
            return float(source.due_amount or source.amount or 0.0)
        return 0.0

    def _source_has_payment_plan_lines(self, source):
        lines = getattr(source, "payment_plan_line_ids", None)
        return bool(lines)

    def _amount_for_followup_date(self):
        self.ensure_one()
        source = self._get_source_record()
        if not source or not self.followup_date:
            return 0.0
        followup = fields.Date.to_date(self.followup_date)
        plan_source = payment_plan_schedule_source(source)
        has_plan = bool(getattr(plan_source, "payment_plan_line_ids", None))
        fallback = 0.0 if has_plan else self._default_fallback_amount(source)
        total = 0.0
        for bucket_date, amount in iter_esd_payment_plan_buckets(
            plan_source,
            fallback_amount=fallback,
            fallback_date=None if has_plan else followup,
        ):
            if fields.Date.to_date(bucket_date) == followup:
                total += float(amount or 0.0)
        if has_plan:
            return total
        if abs(total) > AMOUNT_EPSILON:
            return total
        header_date = getattr(plan_source, "esd_payment_date", None)
        if header_date and fields.Date.to_date(header_date) == followup:
            header_amount = getattr(plan_source, "esd_amount", None)
            if header_amount not in (None, False) and abs(float(header_amount)) > AMOUNT_EPSILON:
                return float(header_amount)
        return fallback if abs(fallback) > AMOUNT_EPSILON else 0.0

    def _format_drill_amount_cell(self, amount):
        self.ensure_one()
        formatted = format_master_table_amount(amount)
        if not formatted:
            return ""
        source = self._get_source_record()
        if not source:
            return "<span class='o_pf_amount'>%s</span>" % html_escape(formatted)
        url = monthly_table_form_url(self.env, source)
        return (
            '<a href="%s" class="o_pf_drill">%s</a>'
            % (html_escape(url), html_escape(formatted))
        )

    @api.model
    def _register_from_source(self, record, followup_date):
        record = record.exists()
        if not record:
            raise UserError(_("Source record not found."))
        meta = self._metadata_from_record(record)
        if not meta.get("partner_id"):
            raise UserError(_("Set a customer on this record before scheduling payment follow-up."))
        vals = {
            "name": meta["name"],
            "partner_id": meta["partner_id"],
            "source_type": meta["source_type"],
            "res_model": record._name,
            "res_id": record.id,
            "followup_date": followup_date,
            "user_id": self.env.user.id,
            "company_id": meta.get("company_id") or self.env.company.id,
            "state": "open",
        }
        existing = self.search([
            ("res_model", "=", record._name),
            ("res_id", "=", record.id),
        ], limit=1)
        if existing:
            existing.write(vals)
            followup = existing
        else:
            followup = self.create(vals)
        if "erp_payment_followup_id" in record._fields:
            record.write({"erp_payment_followup_id": followup.id})
        return followup

    @api.model
    def _metadata_from_record(self, record):
        model = record._name
        partner = self.env["res.partner"]
        company = self.env.company
        name = record.display_name or _("Follow-up")
        source_type = False

        if model == "sale.order":
            partner = record.partner_id
            name = record.name or name
            source_type = "quotation"
            company = record.company_id
        elif model == "account.move":
            partner = record.partner_id
            name = record.name or record.ref or name
            source_type = "invoice"
            company = record.company_id
        elif model == "project.task":
            partner = record.partner_id
            name = record.name or name
            source_type = "task"
            company = record.company_id
        elif model == "crm.lead":
            partner = record.partner_id
            name = record.name or name
            source_type = "crm"
            company = record.company_id
        elif model == "erp.service.contract.line":
            partner = record.partner_id
            name = record.name or record.contract_name or name
            source_type = "cont_order"
            company = record.contract_id.company_id if record.contract_id else company
        elif model == "erp.service.contract":
            partner = record.customer_id
            name = record.primary_task_name or record.name or name
            source_type = "cpt_register"
            company = record.company_id
        elif model == "erp.service.spt":
            partner = record.partner_id
            name = record.name or (record.expense_type_id.name if record.expense_type_id else name)
            source_type = "spt_register"
            company = record.company_id
        elif model == "erp.service.spt.line":
            partner = record.partner_id or (record.spt_id.partner_id if record.spt_id else partner)
            name = record.name or name
            source_type = "spt_line"
            company = record.company_id or (record.spt_id.company_id if record.spt_id else company)

        if not source_type:
            raise UserError(_("Payment follow-up is not supported for model %s.") % model)
        return {
            "partner_id": partner.id if partner else False,
            "name": name,
            "source_type": source_type,
            "company_id": company.id if company else False,
        }

    def action_open_source(self):
        self.ensure_one()
        source = self._get_source_record()
        if not source:
            raise UserError(_("Source record not found."))
        action_xmlids = {
            "crm.lead": "crm.crm_lead_action_pipeline",
            "sale.order": "sale.action_quotations",
            "account.move": "account.action_move_out_invoice_type",
            "project.task": "project.action_view_task",
            "erp.service.contract": "co_erp_tally.erp_service_contract_action",
            "erp.service.contract.line": "co_erp_tally.erp_service_contract_line_action",
            "erp.service.spt": "co_erp_tally.erp_service_spt_register_action",
            "erp.service.spt.line": "co_erp_tally.erp_service_spt_cont_order_action",
        }
        if source._name == "account.move" and source.move_type in ("in_invoice", "in_refund"):
            action_xmlid = "account.action_move_in_invoice_type"
        else:
            action_xmlid = action_xmlids.get(source._name)
        if action_xmlid:
            action = self.env.ref(action_xmlid, raise_if_not_found=False)
            if action:
                action_vals = action.read()[0]
                action_vals.update({
                    "res_id": source.id,
                    "view_mode": "form",
                    "views": [(False, "form")],
                    "target": "current",
                })
                return action_vals
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": self.res_model,
            "res_id": self.res_id,
            "view_mode": "form",
            "target": "current",
        }

    def action_mark_done(self):
        self.write({"state": "done"})

    @api.model
    def _dashboard_filter_domain(self, bucket):
        bounds = self._bucket_bounds()
        today = bounds["today"]
        domain = list(self._income_board_base_domain())
        if bucket == "today":
            domain.append(("followup_date", "=", today))
        elif bucket == "tomorrow":
            domain.append(("followup_date", "=", bounds["tomorrow"]))
        elif bucket == "next_week":
            domain.extend([
                ("followup_date", ">", bounds["tomorrow"]),
                ("followup_date", "<=", bounds["week_end"]),
            ])
        elif bucket == "next_month":
            domain.extend([
                ("followup_date", ">=", bounds["month_start"]),
                ("followup_date", "<=", bounds["month_end"]),
            ])
        else:
            raise UserError(_("Unknown follow-up bucket filter."))
        return domain

    @api.model
    def _dashboard_filter_action(self, bucket, title):
        self._sync_from_cpt_income_payment_plans()
        return {
            "type": "ir.actions.act_window",
            "name": title,
            "res_model": "erp.service.payment.followup",
            "view_mode": "tree,kanban",
            "views": [
                (self.env.ref("co_erp_tally.erp_service_payment_followup_tree_view").id, "tree"),
                (self.env.ref("co_erp_tally.erp_service_payment_followup_kanban_view").id, "kanban"),
            ],
            "search_view_id": self.env.ref(
                "co_erp_tally.erp_service_payment_followup_search_view",
            ).id,
            "domain": self._dashboard_filter_domain(bucket),
            "target": "current",
        }

    @api.model
    def action_filter_today(self):
        return self._dashboard_filter_action("today", _("Receivable Follow up — Today"))

    @api.model
    def action_filter_tomorrow(self):
        return self._dashboard_filter_action("tomorrow", _("Receivable Follow up — Tomorrow"))

    @api.model
    def action_filter_next_week(self):
        return self._dashboard_filter_action("next_week", _("Receivable Follow up — This Week"))

    @api.model
    def action_filter_next_month(self):
        return self._dashboard_filter_action("next_month", _("Receivable Follow up — This Month"))

    @api.model
    def action_add_followup_from_l1_current_month(self):
        """Register follow-ups for CRM rows in the L1 master current-month column."""
        today = self._reference_today()
        period_start = (today + relativedelta(months=-1)).replace(day=1)
        CrmWizard = self.env["erp.service.crm.monthly.target.wizard"].new({
            "period_start": period_start,
        })
        months = CrmWizard._month_slots()
        current_index = CrmWizard._month_index(today, months)
        if current_index is False:
            raise UserError(_("Today is outside the L1 Monthly Master period window."))

        Lead = self.env["crm.lead"]
        leads = Lead.search(CrmWizard._crm_lead_search_domain(months))
        created = 0
        for lead in leads:
            dates_in_month = []
            for bucket_date, amount in iter_esd_payment_plan_buckets(
                lead,
                fallback_amount=lead.expected_revenue or 0.0,
                fallback_date=CrmWizard._bucket_date(lead),
            ):
                if abs(amount) <= 0.005:
                    continue
                if CrmWizard._month_index(bucket_date, months) == current_index:
                    dates_in_month.append(fields.Date.to_date(bucket_date))
            if not dates_in_month:
                continue
            self._register_from_source(lead, min(dates_in_month))
            created += 1

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Receivable Follow up"),
                "message": _(
                    "%s follow-up row(s) added/updated from L1 current-month column."
                ) % created,
                "type": "success",
                "sticky": False,
                "next": {
                    "type": "ir.actions.act_window",
                    "name": _("Receivable Follow up"),
                    "res_model": "erp.service.payment.followup",
                    "view_mode": "tree,kanban",
                    "views": [
                        (self.env.ref("co_erp_tally.erp_service_payment_followup_tree_view").id, "tree"),
                        (self.env.ref("co_erp_tally.erp_service_payment_followup_kanban_view").id, "kanban"),
                    ],
                    "domain": self._income_board_base_domain() + self._board_window_domain(),
                    "target": "current",
                },
            },
        }


    @api.model
    def _sync_from_cpt_income_payment_plans(self):
        """Register open follow-ups from CPT income registers/lines with payment-plan dates."""
        synced = 0
        Contract = self.env["erp.service.contract"]
        ContractLine = self.env["erp.service.contract.line"]
        for contract in Contract.search([
            ("active", "=", True),
            ("contract_status", "not in", ["done", "cancelled"]),
        ]):
            if not contract.customer_id:
                continue
            due = float(contract.due_amount or 0.0)
            if due <= AMOUNT_EPSILON and not contract.payment_plan_line_ids:
                continue
            schedule_date = payment_plan_primary_date(
                contract,
                fallback_date=contract.contract_start_date,
                fallback_amount=due or contract.invoice_value or contract.contract_amount,
            )
            if not schedule_date:
                continue
            try:
                self._register_from_source(contract, schedule_date)
                synced += 1
            except UserError:
                continue
        for line in ContractLine.search([("invoice_status", "in", ["draft", "open", "manual"])]):
            if line.invoice_id:
                due = float(line.amount_residual or 0.0)
            else:
                due = float(line.amount or 0.0)
            if due <= AMOUNT_EPSILON:
                continue
            partner = line.partner_id or (line.contract_id.customer_id if line.contract_id else False)
            if not partner:
                continue
            plan_source = payment_plan_schedule_source(line)
            if not plan_source.payment_plan_line_ids and not line.invoice_due_date:
                continue
            schedule_date = payment_plan_primary_date(
                line,
                fallback_date=line.invoice_due_date,
                fallback_amount=due,
            )
            if not schedule_date:
                continue
            try:
                self._register_from_source(line, schedule_date)
                synced += 1
            except UserError:
                continue
        return synced

    @api.model
    def action_open_board(self):
        self._sync_from_cpt_income_payment_plans()
        action = self.env.ref(
            "co_erp_tally.erp_service_payment_followup_action",
            raise_if_not_found=False,
        )
        if not action:
            raise UserError(_("Receivable Follow up action is missing."))
        action_vals = action.read()[0]
        action_vals["domain"] = self._income_board_base_domain() + self._board_window_domain()
        return action_vals


class ErpServicePaymentFollowupMixin(models.AbstractModel):
    _name = "erp.service.payment.followup.mixin"
    _description = "Payment Follow Up Mixin"

    erp_payment_followup_id = fields.Many2one("erp.service.payment.followup", copy=False, string="Payment Follow Up")
    erp_payment_followup_date = fields.Date(
        related="erp_payment_followup_id.followup_date",
        string="Payment Follow-up",
        store=True,
        readonly=True,
    )

    def action_payment_followup(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Payment Follow Up"),
            "res_model": "erp.service.payment.followup.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_res_model": self._name,
                "default_res_id": self.id,
                "default_schedule_option": "today",
            },
        }


class ErpServicePaymentFollowupWizard(models.TransientModel):
    _name = "erp.service.payment.followup.wizard"
    _description = "Schedule Payment Follow Up"

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    schedule_option = fields.Selection(
        [
            ("today", "Today"),
            ("tomorrow", "Tomorrow"),
            ("next_week", "Next Week"),
            ("this_month", "This Month"),
            ("custom", "Custom Date"),
        ],
        string="When",
        required=True,
        default="today",
    )
    custom_date = fields.Date(string="Custom Date")
    source_label = fields.Char(compute="_compute_labels", readonly=True)
    customer_label = fields.Char(compute="_compute_labels", readonly=True)

    @api.depends("res_model", "res_id")
    def _compute_labels(self):
        Followup = self.env["erp.service.payment.followup"]
        for wizard in self:
            record = wizard.env[wizard.res_model].browse(wizard.res_id).exists() if wizard.res_model else False
            if not record:
                wizard.source_label = False
                wizard.customer_label = False
                continue
            meta = Followup._metadata_from_record(record)
            wizard.source_label = dict(
                self.env["erp.service.payment.followup"]._fields["source_type"].selection
            ).get(meta["source_type"], meta["source_type"])
            partner = self.env["res.partner"].browse(meta["partner_id"]) if meta.get("partner_id") else False
            wizard.customer_label = partner.display_name if partner else _("No customer")

    def action_schedule_today(self):
        return self._schedule("today")

    def action_schedule_tomorrow(self):
        return self._schedule("tomorrow")

    def action_schedule_next_week(self):
        return self._schedule("next_week")

    def action_schedule_this_month(self):
        return self._schedule("this_month")

    def action_schedule_custom(self):
        self.ensure_one()
        if self.schedule_option != "custom":
            self.schedule_option = "custom"
        return self._schedule("custom")

    def action_apply(self):
        self.ensure_one()
        return self._schedule(self.schedule_option)

    def _schedule(self, option):
        self.ensure_one()
        record = self.env[self.res_model].browse(self.res_id).exists()
        if not record:
            raise UserError(_("Source record not found."))
        custom_date = self.custom_date if option == "custom" else None
        followup_date = self.env["erp.service.payment.followup"].followup_date_from_option(option, custom_date)
        self.env["erp.service.payment.followup"]._register_from_source(record, followup_date)
        return {"type": "ir.actions.act_window_close"}


class SaleOrderPaymentFollowup(models.Model):
    _name = "sale.order"
    _inherit = ["sale.order", "erp.service.payment.followup.mixin"]


class AccountMovePaymentFollowup(models.Model):
    _name = "account.move"
    _inherit = ["account.move", "erp.service.payment.followup.mixin"]


class ProjectTaskPaymentFollowup(models.Model):
    _name = "project.task"
    _inherit = ["project.task", "erp.service.payment.followup.mixin"]


class CrmLeadPaymentFollowup(models.Model):
    _name = "crm.lead"
    _inherit = ["crm.lead", "erp.service.payment.followup.mixin"]


class ErpServiceContractLinePaymentFollowup(models.Model):
    _name = "erp.service.contract.line"
    _inherit = ["erp.service.contract.line", "erp.service.payment.followup.mixin"]


class ErpServiceContractPaymentFollowup(models.Model):
    _name = "erp.service.contract"
    _inherit = ["erp.service.contract", "erp.service.payment.followup.mixin"]


class ErpServiceSptPaymentFollowup(models.Model):
    _name = "erp.service.spt"
    _inherit = ["erp.service.spt", "erp.service.payment.followup.mixin"]


class ErpServiceSptLinePaymentFollowup(models.Model):
    _name = "erp.service.spt.line"
    _inherit = ["erp.service.spt.line", "erp.service.payment.followup.mixin"]
