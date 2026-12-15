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
    payment_plan_schedule_source,
)


class ErpServiceExpensePaymentSchedule(models.Model):
    _name = "erp.service.expense.payment.schedule"
    _description = "Payable Follow up"
    _order = "schedule_date asc, partner_id, id"

    EXPENSE_SOURCE_TYPES = ("spt_line", "spt_register")

    name = fields.Char(string="Expense / Service", required=True, index=True)
    partner_id = fields.Many2one("res.partner", string="Vendor / Payee", index=True)
    expense_type_id = fields.Many2one("erp.service.expense.type", string="Expense Type", index=True)
    spt_id = fields.Many2one("erp.service.spt", string="SPT Register", index=True)
    source_type = fields.Selection(
        [
            ("spt_line", "SPT Service Line"),
            ("spt_register", "SPT Register"),
        ],
        string="Source",
        required=True,
        default="spt_line",
        index=True,
    )
    res_model = fields.Char(required=True, default="erp.service.spt.line", index=True)
    res_id = fields.Integer(required=True, index=True)
    schedule_date = fields.Date(string="Due Date", required=True, index=True)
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
    schedule_amount = fields.Monetary(
        string="Due Amount",
        currency_field="currency_id",
        compute="_compute_schedule_amount",
    )
    amt_today = fields.Monetary(string="Today Amount", currency_field="currency_id", compute="_compute_bucket_columns")
    amt_tomorrow = fields.Monetary(string="Tomorrow Amount", currency_field="currency_id", compute="_compute_bucket_columns")
    amt_next_week = fields.Monetary(string="Next Week Amount", currency_field="currency_id", compute="_compute_bucket_columns")
    amt_next_month = fields.Monetary(string="Next Month Amount", currency_field="currency_id", compute="_compute_bucket_columns")
    col_today = fields.Html(string="Today", compute="_compute_bucket_columns", sanitize=False)
    col_tomorrow = fields.Html(string="Tomorrow", compute="_compute_bucket_columns", sanitize=False)
    col_next_week = fields.Html(string="Next Week", compute="_compute_bucket_columns", sanitize=False)
    col_next_month = fields.Html(string="Next Month", compute="_compute_bucket_columns", sanitize=False)

    _sql_constraints = [
        (
            "expense_payment_schedule_source_unique",
            "unique(res_model, res_id)",
            "An expense payment schedule row already exists for this SPT service line.",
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
    def _expense_board_base_domain(self):
        return [
            ("state", "=", "open"),
            ("source_type", "in", list(self.EXPENSE_SOURCE_TYPES)),
        ]

    @api.model
    def _board_window_domain(self):
        bounds = self._bucket_bounds()
        return [
            ("schedule_date", ">=", bounds["today"]),
            ("schedule_date", "<=", bounds["month_end"]),
        ]

    @api.model
    def _read_group_board_columns(self, stages, domain, order):
        return ["today", "tomorrow", "next_week", "next_month"]

    def _bucket_key(self, schedule_date, today, bounds):
        if not schedule_date:
            return False
        schedule_date = fields.Date.to_date(schedule_date)
        if schedule_date == today:
            return "today"
        if schedule_date == bounds["tomorrow"]:
            return "tomorrow"
        if bounds["tomorrow"] < schedule_date <= bounds["week_end"]:
            return "next_week"
        if bounds["month_start"] <= schedule_date <= bounds["month_end"]:
            return "next_month"
        return False

    @api.depends("schedule_date", "state")
    def _compute_board_column(self):
        bounds = self._bucket_bounds()
        today = bounds["today"]
        for rec in self:
            rec.board_column = (
                rec._bucket_key(rec.schedule_date, today, bounds) if rec.state == "open" else False
            )

    @api.depends("res_model", "res_id", "schedule_date")
    def _compute_schedule_amount(self):
        for rec in self:
            rec.schedule_amount = rec._amount_for_schedule_date()

    @api.depends("schedule_date", "res_model", "res_id", "company_id", "state")
    def _compute_bucket_columns(self):
        bounds = self._bucket_bounds()
        today = bounds["today"]
        for rec in self:
            amount = rec._amount_for_schedule_date()
            bucket = rec._bucket_key(rec.schedule_date, today, bounds) if rec.state == "open" else False
            rec.amt_today = amount if bucket == "today" else 0.0
            rec.amt_tomorrow = amount if bucket == "tomorrow" else 0.0
            rec.amt_next_week = amount if bucket == "next_week" else 0.0
            rec.amt_next_month = amount if bucket == "next_month" else 0.0
            rec.col_today = rec._format_drill_amount_cell(rec.amt_today)
            rec.col_tomorrow = rec._format_drill_amount_cell(rec.amt_tomorrow)
            rec.col_next_week = rec._format_drill_amount_cell(rec.amt_next_week)
            rec.col_next_month = rec._format_drill_amount_cell(rec.amt_next_month)

    def _get_source_record(self):
        self.ensure_one()
        if not self.res_model or not self.res_id:
            return self.env["erp.service.spt.line"].browse()
        try:
            return self.env[self.res_model].browse(self.res_id).exists()
        except KeyError:
            return self.env["erp.service.spt.line"].browse()

    def _default_fallback_amount(self, source):
        if source._name == "erp.service.spt.line":
            return float(source.due_amount or source.amount or 0.0)
        if source._name == "erp.service.spt":
            return float(source.due_amount or source.total_amount or 0.0)
        return 0.0

    @api.model
    def _schedule_date_for_board(self, record, fallback_date=None, fallback_amount=0.0):
        """Pick the earliest payment-plan ESD in the board window, like receivable board."""
        if not record:
            return False
        bounds = self._bucket_bounds()
        plan_source = payment_plan_schedule_source(record)
        in_window = []
        all_dates = []
        for bucket_date, amount in iter_esd_payment_plan_buckets(
            plan_source,
            fallback_amount=fallback_amount,
            fallback_date=fallback_date,
        ):
            if abs(float(amount or 0.0)) <= AMOUNT_EPSILON:
                continue
            payment_date = fields.Date.to_date(bucket_date)
            all_dates.append(payment_date)
            if bounds["today"] <= payment_date <= bounds["month_end"]:
                in_window.append(payment_date)
        if in_window:
            return min(in_window)
        if all_dates:
            future_dates = [payment_date for payment_date in all_dates if payment_date >= bounds["today"]]
            if future_dates:
                return min(future_dates)
        if fallback_date:
            return fields.Date.to_date(fallback_date)
        return False

    @api.model
    def _amount_for_schedule_date_from_source(self, source, schedule_date, fallback_amount=0.0, fallback_date=None):
        if not source or not schedule_date:
            return 0.0
        schedule = fields.Date.to_date(schedule_date)
        plan_source = payment_plan_schedule_source(source)
        has_plan = bool(getattr(plan_source, "payment_plan_line_ids", None))
        fallback = 0.0 if has_plan else float(fallback_amount or 0.0)
        if not has_plan and not fallback:
            if source._name == "erp.service.spt.line":
                fallback = float(source.due_amount or source.amount or 0.0)
            elif source._name == "erp.service.spt":
                fallback = float(source.due_amount or source.total_amount or 0.0)
        total = 0.0
        for bucket_date, amount in iter_esd_payment_plan_buckets(
            plan_source,
            fallback_amount=fallback,
            fallback_date=None if has_plan else schedule,
        ):
            if fields.Date.to_date(bucket_date) == schedule:
                total += float(amount or 0.0)
        if has_plan:
            return total
        if abs(total) > AMOUNT_EPSILON:
            return total
        header_date = getattr(plan_source, "esd_payment_date", None)
        if header_date and fields.Date.to_date(header_date) == schedule:
            header_amount = getattr(plan_source, "esd_amount", None)
            if header_amount not in (None, False) and abs(float(header_amount)) > AMOUNT_EPSILON:
                return float(header_amount)
        return fallback if abs(fallback) > AMOUNT_EPSILON else 0.0

    def _amount_for_schedule_date(self):
        self.ensure_one()
        source = self._get_source_record()
        if not source or not self.schedule_date:
            return 0.0
        fallback_date = source.service_date if source._name == "erp.service.spt.line" else source.start_date
        fallback_amount = self._default_fallback_amount(source)
        return self._amount_for_schedule_date_from_source(
            source,
            self.schedule_date,
            fallback_amount=fallback_amount,
            fallback_date=fallback_date,
        )

    def _format_drill_amount_cell(self, amount):
        self.ensure_one()
        formatted = format_master_table_amount(amount)
        if not formatted:
            return ""
        source = self._get_source_record()
        if not source:
            return "<span class='o_pf_amount'>%s</span>" % html_escape(formatted)
        url = monthly_table_form_url(self.env, source)
        return '<a href="%s" class="o_pf_drill">%s</a>' % (html_escape(url), html_escape(formatted))

    @api.model
    def _metadata_from_spt_line(self, line):
        line = line.exists()
        if not line or line._name != "erp.service.spt.line":
            raise UserError(_("SPT service line not found."))
        partner = line.partner_id or line.spt_id.partner_id
        schedule_date = self._schedule_date_for_board(
            line,
            fallback_date=line.service_date,
            fallback_amount=line.due_amount or 0.0,
        )
        return {
            "name": line.name or (line.spt_id.name if line.spt_id else _("Expense")),
            "partner_id": partner.id if partner else False,
            "expense_type_id": line.expense_type_id.id if line.expense_type_id else False,
            "spt_id": line.spt_id.id if line.spt_id else False,
            "schedule_date": schedule_date,
            "company_id": line.company_id.id if line.company_id else self.env.company.id,
        }

    @api.model
    def _metadata_from_spt(self, spt):
        spt = spt.exists()
        if not spt or spt._name != "erp.service.spt":
            raise UserError(_("SPT register not found."))
        schedule_date = self._schedule_date_for_board(
            spt,
            fallback_date=spt.start_date,
            fallback_amount=spt.due_amount or 0.0,
        )
        return {
            "name": spt.name or (spt.expense_type_id.name if spt.expense_type_id else _("Expense")),
            "partner_id": spt.partner_id.id if spt.partner_id else False,
            "expense_type_id": spt.expense_type_id.id if spt.expense_type_id else False,
            "spt_id": spt.id,
            "schedule_date": schedule_date,
            "company_id": spt.company_id.id if spt.company_id else self.env.company.id,
        }

    @api.model
    def _register_from_spt_line(self, line):
        meta = self._metadata_from_spt_line(line)
        if not meta.get("schedule_date"):
            return self.env["erp.service.expense.payment.schedule"]
        due = self._amount_for_schedule_date_from_source(
            line,
            meta["schedule_date"],
            fallback_amount=line.due_amount or 0.0,
            fallback_date=line.service_date,
        )
        if due <= AMOUNT_EPSILON or line.status in ("paid", "cancelled"):
            existing = self.search([
                ("res_model", "=", "erp.service.spt.line"),
                ("res_id", "=", line.id),
            ], limit=1)
            if existing:
                existing.unlink()
            return self.env["erp.service.expense.payment.schedule"]
        vals = {
            "name": meta["name"],
            "partner_id": meta["partner_id"],
            "expense_type_id": meta["expense_type_id"],
            "spt_id": meta["spt_id"],
            "source_type": "spt_line",
            "res_model": "erp.service.spt.line",
            "res_id": line.id,
            "schedule_date": meta["schedule_date"],
            "user_id": self.env.user.id,
            "company_id": meta["company_id"],
            "state": "open",
        }
        existing = self.search([
            ("res_model", "=", "erp.service.spt.line"),
            ("res_id", "=", line.id),
        ], limit=1)
        if existing:
            existing.write(vals)
            return existing
        return self.create(vals)

    @api.model
    def _register_from_spt(self, spt):
        meta = self._metadata_from_spt(spt)
        if not meta.get("schedule_date"):
            return self.env["erp.service.expense.payment.schedule"]
        due = self._amount_for_schedule_date_from_source(
            spt,
            meta["schedule_date"],
            fallback_amount=spt.due_amount or 0.0,
            fallback_date=spt.start_date,
        )
        if due <= AMOUNT_EPSILON or spt.status in ("done", "cancelled"):
            existing = self.search([
                ("res_model", "=", "erp.service.spt"),
                ("res_id", "=", spt.id),
            ], limit=1)
            if existing:
                existing.unlink()
            return self.env["erp.service.expense.payment.schedule"]
        vals = {
            "name": meta["name"],
            "partner_id": meta["partner_id"],
            "expense_type_id": meta["expense_type_id"],
            "spt_id": meta["spt_id"],
            "source_type": "spt_register",
            "res_model": "erp.service.spt",
            "res_id": spt.id,
            "schedule_date": meta["schedule_date"],
            "user_id": self.env.user.id,
            "company_id": meta["company_id"],
            "state": "open",
        }
        existing = self.search([
            ("res_model", "=", "erp.service.spt"),
            ("res_id", "=", spt.id),
        ], limit=1)
        if existing:
            existing.write(vals)
            return existing
        return self.create(vals)

    @api.model
    def _sync_from_spt_payment_plans(self):
        """Register open payable rows from SPT payment-plan ESD dates (receivable-style)."""
        return self._sync_from_spt_lines()

    @api.model
    def _sync_from_spt_lines(self):
        """Pull open due amounts from SPT service lines and registers."""
        lines = self.env["erp.service.spt.line"].search([
            ("status", "in", ["draft", "open", "manual"]),
        ])
        synced = 0
        for line in lines:
            plan_source = payment_plan_schedule_source(line)
            has_plan = bool(plan_source.payment_plan_line_ids)
            due = float(line.due_amount or 0.0)
            if has_plan or (line.service_date and due > AMOUNT_EPSILON):
                self._register_from_spt_line(line)
                synced += 1
        registers = self.env["erp.service.spt"].search([
            ("status", "not in", ["done", "cancelled"]),
            ("due_amount", ">", AMOUNT_EPSILON),
        ])
        for spt in registers:
            open_lines = spt.service_line_ids.filtered(
                lambda line: line.status not in ("paid", "cancelled")
                and float(line.due_amount or 0.0) > AMOUNT_EPSILON
            )
            register_schedule = self.search([
                ("res_model", "=", "erp.service.spt"),
                ("res_id", "=", spt.id),
            ], limit=1)
            if open_lines:
                if register_schedule:
                    register_schedule.unlink()
                continue
            if spt.payment_plan_line_ids or spt.start_date:
                self._register_from_spt(spt)
                synced += 1
        stale = self.search([
            ("res_model", "in", ["erp.service.spt.line", "erp.service.spt"]),
            ("state", "=", "open"),
        ]).filtered(lambda rec: not rec._get_source_record() or rec._amount_for_schedule_date() <= AMOUNT_EPSILON)
        if stale:
            stale.unlink()
        return synced

    @api.model
    def action_register_spt(self):
        """Open SPT Register create form from Expense Payment Schedule."""
        form_view = self.env.ref(
            "co_erp_tally.erp_service_spt_view_form_register_extend",
            raise_if_not_found=False,
        )
        views = [(form_view.id, "form")] if form_view else [(False, "form")]
        return {
            "type": "ir.actions.act_window",
            "name": _("Register SPT"),
            "res_model": "erp.service.spt",
            "view_mode": "form",
            "views": views,
            "target": "current",
            "context": {
                "default_status": "draft",
                "default_start_date": fields.Date.context_today(self),
                "cpabooks_return_expense_payment_schedule": True,
            },
        }

    @api.model
    def action_sync_from_spt_lines(self):
        self._sync_from_spt_lines()
        action = self.env.ref(
            "co_erp_tally.erp_service_expense_payment_schedule_action",
            raise_if_not_found=False,
        )
        if action:
            action_vals = action.read()[0]
            action_vals["domain"] = self._expense_board_base_domain() + self._board_window_domain()
            return action_vals
        return {"type": "ir.actions.act_window_close"}

    def action_open_source(self):
        self.ensure_one()
        source = self._get_source_record()
        if not source:
            raise UserError(_("Source record not found."))
        if source._name == "erp.service.spt":
            action = self.env.ref(
                "co_erp_tally.erp_service_spt_register_action",
                raise_if_not_found=False,
            )
            if action:
                action_vals = action.read()[0]
                action_vals.update({
                    "res_id": source.id,
                    "view_mode": "form",
                    "views": [(False, "form")],
                    "target": "current",
                })
                return action_vals
        action = self.env.ref(
            "co_erp_tally.erp_service_spt_cont_order_action",
            raise_if_not_found=False,
        )
        if action:
            action_vals = action.read()[0]
            action_vals.update({
                "res_id": source.id,
                "view_mode": "form",
                "views": [(False, "form")],
                "target": "current",
                "domain": [("id", "=", source.id)],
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

    def action_mark_paid_on_source(self):
        for rec in self:
            source = rec._get_source_record()
            if source and hasattr(source, "action_mark_paid"):
                source.action_mark_paid()
            rec.state = "done"

    @api.model
    def _dashboard_filter_domain(self, bucket):
        bounds = self._bucket_bounds()
        today = bounds["today"]
        domain = list(self._expense_board_base_domain())
        if bucket == "today":
            domain.append(("schedule_date", "=", today))
        elif bucket == "tomorrow":
            domain.append(("schedule_date", "=", bounds["tomorrow"]))
        elif bucket == "next_week":
            domain.extend([
                ("schedule_date", ">", bounds["tomorrow"]),
                ("schedule_date", "<=", bounds["week_end"]),
            ])
        elif bucket == "next_month":
            domain.extend([
                ("schedule_date", ">=", bounds["month_start"]),
                ("schedule_date", "<=", bounds["month_end"]),
            ])
        else:
            raise UserError(_("Unknown schedule bucket filter."))
        return domain

    @api.model
    def _dashboard_filter_action(self, bucket, title):
        self._sync_from_spt_payment_plans()
        return {
            "type": "ir.actions.act_window",
            "name": title,
            "res_model": self._name,
            "view_mode": "tree,kanban",
            "views": [
                (self.env.ref("co_erp_tally.erp_service_expense_payment_schedule_tree_view").id, "tree"),
                (self.env.ref("co_erp_tally.erp_service_expense_payment_schedule_kanban_view").id, "kanban"),
            ],
            "search_view_id": self.env.ref(
                "co_erp_tally.erp_service_expense_payment_schedule_search_view",
            ).id,
            "domain": self._dashboard_filter_domain(bucket),
            "target": "current",
        }

    @api.model
    def action_filter_today(self):
        return self._dashboard_filter_action("today", _("Payable Follow up — Today"))

    @api.model
    def action_filter_tomorrow(self):
        return self._dashboard_filter_action("tomorrow", _("Payable Follow up — Tomorrow"))

    @api.model
    def action_filter_next_week(self):
        return self._dashboard_filter_action("next_week", _("Payable Follow up — This Week"))

    @api.model
    def action_filter_next_month(self):
        return self._dashboard_filter_action("next_month", _("Payable Follow up — This Month"))

    @api.model
    def action_open_board(self):
        self._sync_from_spt_payment_plans()
        action = self.env.ref(
            "co_erp_tally.erp_service_expense_payment_schedule_action",
            raise_if_not_found=False,
        )
        if not action:
            raise UserError(_("Payable Follow up action is missing."))
        action_vals = action.read()[0]
        action_vals["domain"] = self._expense_board_base_domain() + self._board_window_domain()
        return action_vals
