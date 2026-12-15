# -*- coding: utf-8 -*-
import base64
import csv
import json
from io import StringIO
from urllib.parse import urlencode

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.osv import expression
from odoo.tools import html_escape

from .erp_service_monthly_table_common import esd_billing_amount, filter_zero_rows, monthly_table_form_url, row_has_amount


class ErpServiceMonthlyBillingWizard(models.TransientModel):
    _name = "erp.service.monthly.billing.wizard"
    _description = "Monthly Billing Table"

    def _default_period_start(self):
        return (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)

    period_start = fields.Date(string="Period Start", default=_default_period_start, required=True)
    table_type = fields.Selection(
        [
            ("contract", "Contract Orders"),
            ("invoice", "Invoices"),
            ("unpaid_customer_invoice", "Unpaid Customer Invoices"),
            ("unpaid_vendor_invoice", "Unpaid Vendor Bills"),
            ("expense", "Expense"),
            ("task", "Tasks"),
            ("cpt_register", "CPT Cont. Register"),
            ("allocation", "Allocations"),
        ],
        string="Table Type",
        default=lambda self: self.env.context.get("default_table_type") or "contract",
        required=True,
    )
    lines_folded = fields.Boolean(string="Lines Folded", default=True)
    unpaid_only = fields.Boolean(
        string="Unpaid amount only",
        default=lambda self: bool(self.env.context.get("default_unpaid_only")),
        help="When set, the report shows only contract amounts not yet fully paid (income schedules).",
    )
    view_mode = fields.Selection(
        [
            ("all", "All"),
            ("monthly", "Monthly"),
            ("quarterly", "Quarterly"),
            ("quarterly_4m", "Quarterly (4 months)"),
            ("half_yearly", "Half Yearly"),
            ("yearly", "Yearly"),
            ("one_time", "One Time"),
        ],
        string="View",
        default="all",
        required=True,
    )
    report_html = fields.Html(string="Monthly Billing Table", compute="_compute_report_html", sanitize=False)

    def _month_slots(self):
        self.ensure_one()
        start = fields.Date.to_date(self.period_start) if self.period_start else fields.Date.context_today(self)
        start = start.replace(day=1)
        return [
            {
                "start": start + relativedelta(months=index),
                "end": start + relativedelta(months=index + 1, days=-1),
                "label": (start + relativedelta(months=index)).strftime("%b"),
            }
            for index in range(12)
        ]

    def _format_amount(self, amount):
        return "{:,.2f}".format(amount or 0.0)

    def _empty_months(self):
        return [0.0 for _index in range(12)]

    def _empty_details(self):
        return [[] for _index in range(12)]

    def _month_index(self, target_date, months):
        target_date = fields.Date.to_date(target_date) if target_date else False
        if not target_date:
            return False
        for index, month in enumerate(months):
            if month["start"] <= target_date <= month["end"]:
                return index
        return False

    def _monthly_table_period_end(self, months):
        """Last date included when expanding CPT occurrences (master table extends this)."""
        return months[-1]["end"]

    def _task_search_domain(self, months):
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        sub_dom = expression.OR([
            [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
            [("next_billing_date", ">=", date_start), ("next_billing_date", "<=", date_end)],
            [("date_deadline", ">=", date_start), ("date_deadline", "<=", date_end)],
        ])
        return expression.AND([[("exclude_from_monthly_master", "=", False)], sub_dom])

    def _line_domain(self, date_field):
        self.ensure_one()
        months = self._month_slots()
        domain = [
            (date_field, ">=", months[0]["start"]),
            (date_field, "<=", months[-1]["end"]),
        ]
        if self.view_mode != "all":
            domain.append(("invoice_frequency", "=", self.view_mode))
        return domain

    def _line_bucket_date(self, line):
        return line.esd_payment_date or line.invoice_due_date

    def _contract_line_period_domain(self):
        """Lines in period by ESD date, or invoice due date when ESD is empty."""
        self.ensure_one()
        esd_dom = self._line_domain("esd_payment_date")
        due_dom = expression.AND([
            [("esd_payment_date", "=", False)],
            self._line_domain("invoice_due_date"),
        ])
        sub_dom = expression.OR([esd_dom, due_dom])
        return expression.AND([[("exclude_from_monthly_master", "=", False)], sub_dom])

    def _task_name(self, contract):
        task = contract.all_task_ids[:1] if "all_task_ids" in contract._fields else self.env["project.task"]
        return contract.primary_task_name or (task.name if task else "") or contract.name or ""

    def _project_name(self, contract):
        project = contract.primary_project_id if "primary_project_id" in contract._fields else self.env["project.project"]
        return project.display_name if project else ""

    def _row_key(self, contract, scope_name):
        return (
            scope_name or _("No Scope"),
            contract.customer_id.display_name or "",
            self._task_name(contract),
            contract.id,
        )

    def _record_url(self, record):
        return monthly_table_form_url(self.env, record)

    def _allocation_url_for_record(self, record):
        if record._name in ("erp.service.spt.line", "erp.service.contract.line", "account.move"):
            return self._record_url(record)
        return ""

    def _append_source_detail(self, row, month_index, source, record, amount, bucket_date=False):
        row["details"][month_index].append({
            "source": source,
            "name": record.display_name or record.name or source,
            "url": self._record_url(record),
            "allocate_url": self._allocation_url_for_record(record),
            "amount": amount or 0.0,
            "model": record._name,
            "res_id": record.id,
            "line_id": record.id if record._name == "erp.service.contract.line" else False,
            "date": fields.Date.to_string(bucket_date) if bucket_date else False,
        })

    def _collect_contract_rows(self):
        """Contract order lines only (no forecast / estimation)."""
        self.ensure_one()
        months = self._month_slots()
        rows = {}
        billing_lines = self.env["erp.service.contract.line"].search(
            self._contract_line_period_domain(),
            order="contract_scope, partner_id, contract_id, sequence, esd_payment_date, invoice_due_date",
        )
        for line in billing_lines:
            bucket_date = self._line_bucket_date(line)
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            contract = line.contract_id
            scope_name = line.contract_scope or (
                contract.contract_scope_id.name if contract.contract_scope_id else _("No Scope")
            )
            key = self._row_key(contract, scope_name)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": key[2],
                "project": self._project_name(contract),
                "contract_id": contract.id,
                "contract_url": self._record_url(contract),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            line_amount = esd_billing_amount(line, line.amount or 0.0)
            row["months"][month_index] += line_amount
            row["contract_line_ids"].append(line.id)
            self._append_source_detail(row, month_index, _("Cont. Order"), line, line_amount, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _collect_invoice_rows(self):
        """Customer invoices bucketed by ESD payment date and scope."""
        self.ensure_one()
        months = self._month_slots()
        rows = {}
        Move = self.env["account.move"].sudo()
        invoices = Move.search(
            self._invoice_customer_domain_for_period(),
            order="cpabooks_billing_scope_id, partner_id, invoice_date, id",
        )
        for inv in invoices:
            inv = inv.sudo()
            bucket_date = inv.esd_payment_date or inv.invoice_date
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            contract = inv.service_contract_id.sudo() if "service_contract_id" in inv._fields else self.env["erp.service.contract"]
            partner = inv.partner_id.sudo()
            scope_name = self._invoice_scope_name(inv)
            task_name = self._task_name(contract) if contract else (inv.ref or inv.name or "")
            key = (
                scope_name,
                partner.display_name or partner.name or "",
                task_name,
                inv.id,
            )
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": key[2],
                "project": self._project_name(contract) if contract else "",
                "contract_id": contract.id if contract else False,
                "contract_url": self._record_url(contract) if contract else self._record_url(inv),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            sign = -1.0 if inv.move_type == "out_refund" else 1.0
            default_amt = sign * float(inv.amount_total_signed or inv.amount_total or 0.0)
            amt = esd_billing_amount(inv, default_amt)
            row["months"][month_index] += amt
            self._append_source_detail(row, month_index, _("Invoice"), inv, amt, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _invoice_customer_domain_for_period(self):
        months = self._month_slots()
        return [
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("state", "!=", "cancel"),
            ("exclude_from_monthly_master", "=", False),
            "|",
            "&",
            ("esd_payment_date", ">=", months[0]["start"]),
            ("esd_payment_date", "<=", months[-1]["end"]),
            "&",
            ("esd_payment_date", "=", False),
            "&",
            ("invoice_date", ">=", months[0]["start"]),
            ("invoice_date", "<=", months[-1]["end"]),
        ]

    def _invoice_scope_name(self, move):
        """Resolve contract scope (contract_scope_id) for a customer invoice."""
        move = move.sudo()
        if "cpabooks_billing_scope_id" in move._fields and move.cpabooks_billing_scope_id:
            return move.cpabooks_billing_scope_id.name
        line = move.service_contract_line_id if "service_contract_line_id" in move._fields else False
        if line:
            if line.contract_scope:
                return line.contract_scope
            if line.contract_id.contract_scope_id:
                return line.contract_id.contract_scope_id.name
        contract = move.service_contract_id if "service_contract_id" in move._fields else False
        if contract and contract.contract_scope_id:
            return contract.contract_scope_id.name
        if move.invoice_origin:
            order = self.env["sale.order"].sudo().search([("name", "=", move.invoice_origin)], limit=1)
            if order and order.cpabooks_billing_scope_id:
                return order.cpabooks_billing_scope_id.name
        return _("No Scope")

    def _unpaid_invoice_residual(self, move):
        if move.state != "posted":
            return 0.0
        if move.move_type not in ("out_invoice", "out_refund"):
            return 0.0
        if move.payment_state in ("paid", "in_payment", "reversed"):
            return 0.0
        residual = float(move.amount_residual or 0.0)
        if move.move_type == "out_refund":
            return abs(residual) if abs(residual) > 0.005 else 0.0
        return residual if residual > 0.005 else 0.0

    def _collect_unpaid_customer_invoice_rows(self):
        """Posted customer invoices only, with unpaid residual (not cont. orders without invoice)."""
        self.ensure_one()
        months = self._month_slots()
        rows = {}
        Move = self.env["account.move"].sudo()
        domain = self._invoice_customer_domain_for_period() + [
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("amount_residual", "!=", 0),
        ]
        invoices = Move.search(domain, order="cpabooks_billing_scope_id, partner_id, invoice_date, id")
        for inv in invoices:
            if not inv.invoice_line_ids:
                continue
            unpaid = esd_billing_amount(inv, self._unpaid_invoice_residual(inv))
            if not unpaid:
                continue
            bucket_date = inv.esd_payment_date or inv.invoice_date
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            contract = inv.service_contract_id.sudo() if "service_contract_id" in inv._fields else self.env["erp.service.contract"]
            partner = inv.partner_id.sudo()
            scope_name = self._invoice_scope_name(inv)
            invoice_label = inv.name or inv.ref or _("Invoice")
            customer_label = partner.display_name or partner.name or ""
            key = (scope_name, customer_label, invoice_label, inv.id)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": invoice_label,
                "project": self._project_name(contract) if contract else "",
                "contract_id": contract.id if contract else False,
                "contract_url": self._record_url(inv),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            sign = -1.0 if inv.move_type == "out_refund" else 1.0
            amt = sign * unpaid
            row["months"][month_index] += amt
            self._append_source_detail(row, month_index, _("Invoice (unpaid)"), inv, amt, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _vendor_invoice_domain_for_period(self):
        months = self._month_slots()
        return [
            ("move_type", "in", ("in_invoice", "in_refund")),
            ("state", "!=", "cancel"),
            "|",
            "&",
            ("esd_payment_date", ">=", months[0]["start"]),
            ("esd_payment_date", "<=", months[-1]["end"]),
            "&",
            ("esd_payment_date", "=", False),
            "&",
            ("invoice_date", ">=", months[0]["start"]),
            ("invoice_date", "<=", months[-1]["end"]),
        ]

    def _collect_unpaid_vendor_invoice_rows(self):
        """Posted vendor bills with outstanding residual; ESD defaults to invoice date when empty."""
        self.ensure_one()
        months = self._month_slots()
        rows = {}
        Move = self.env["account.move"].sudo()
        domain = self._vendor_invoice_domain_for_period() + [
            ("state", "=", "posted"),
            ("payment_state", "not in", ("paid", "in_payment")),
        ]
        bills = Move.search(domain, order="cpabooks_billing_scope_id, partner_id, invoice_date, id")
        for bill in bills:
            unpaid = esd_billing_amount(bill, self._unpaid_invoice_residual(bill))
            if not unpaid:
                continue
            bucket_date = bill.esd_payment_date or bill.invoice_date
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            partner = bill.partner_id.sudo()
            scope_name = (
                bill.cpabooks_billing_scope_id.sudo().name
                if bill.cpabooks_billing_scope_id
                else _("Vendor Bills")
            )
            task_name = bill.ref or bill.name or ""
            key = (scope_name, partner.display_name or partner.name or "", task_name, bill.id)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": key[2],
                "project": "",
                "contract_id": False,
                "contract_url": self._record_url(bill),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            sign = -1.0 if bill.move_type == "in_refund" else 1.0
            amt = sign * unpaid
            row["months"][month_index] += amt
            self._append_source_detail(row, month_index, _("Vendor Bill (unpaid)"), bill, amt, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _collect_rows(self):
        self.ensure_one()
        if self.table_type == "invoice":
            return self._collect_invoice_rows()
        if self.table_type == "unpaid_customer_invoice":
            return self._collect_unpaid_customer_invoice_rows()
        if self.table_type == "unpaid_vendor_invoice":
            return self._collect_unpaid_vendor_invoice_rows()
        if self.table_type == "task":
            return self._collect_task_rows() + self._collect_auto_activity_rows()
        if self.table_type == "cpt_register":
            return self._collect_cpt_register_rows()
        if self.table_type == "allocation":
            return self._collect_allocation_rows()
        return self._collect_contract_rows()

    def _task_bucket_date(self, task):
        return (
            task.esd_payment_date
            or task.next_billing_date
            or task.date_deadline
            or (task.create_date.date() if task.create_date else False)
        )

    def _task_amount(self, task):
        for field_name in ("service_amount", "amount", "amount_monthly_value", "service_monthly_amount"):
            if field_name in task._fields and task[field_name]:
                return float(task[field_name] or 0.0)
        return 0.0

    def _task_converted_to_cpt(self, task):
        """Task is on CPT register when linked to a profile/CPT record."""
        if task.service_contract_id:
            return True
        if "linked_cpt_ids" in task._fields and task.linked_cpt_ids:
            return True
        return False

    def _cpt_converted_to_l4(self, contract):
        """CPT moved to L4 when billing schedule / cont. orders exist."""
        return bool(contract.billing_line_ids)

    def _cpt_linked_to_tasks(self, contract):
        """CPT created from / linked to project tasks (already past L2)."""
        if contract.task_ids or contract.all_task_ids:
            return True
        Task = self.env["project.task"]
        if "linked_cpt_ids" in Task._fields:
            return bool(
                Task.search([("linked_cpt_ids", "in", contract.id)], limit=1)
            )
        return False

    def _cpt_eligible_for_l3(self, contract):
        """L3: CPT register (standalone or from tasks) until cont. order / billing schedule exists."""
        return not self._cpt_converted_to_l4(contract)

    def _cpt_register_start_date(self, contract):
        if contract.contract_start_date:
            return fields.Date.to_date(contract.contract_start_date)
        tasks = contract.all_task_ids if "all_task_ids" in contract._fields else contract.task_ids
        candidates = []
        for task in tasks:
            for field_name in ("esd_payment_date", "next_billing_date", "date_deadline"):
                if field_name in task._fields and task[field_name]:
                    candidates.append(fields.Date.to_date(task[field_name]))
        if candidates:
            return min(candidates)
        if contract.create_date:
            return fields.Date.to_date(contract.create_date)
        return False

    def _collect_task_rows(self):
        self.ensure_one()
        months = self._month_slots()
        Task = self.env["project.task"]
        tasks = Task.search(self._task_search_domain(months), order="partner_id, project_id, date_deadline, id")
        rows = {}
        for task in tasks:
            if self._task_converted_to_cpt(task):
                continue
            amount = esd_billing_amount(task, self._task_amount(task))
            if not amount:
                continue
            bucket_date = self._task_bucket_date(task)
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            contract = task.service_contract_id if "service_contract_id" in task._fields else self.env["erp.service.contract"]
            scope_name = (
                task.contract_scope_id.name if "contract_scope_id" in task._fields and task.contract_scope_id
                else contract.contract_scope_id.name if contract and contract.contract_scope_id
                else _("No Scope")
            )
            partner = task.partner_id or task.project_id.partner_id
            task_label = task.display_name or task.name or ""
            key = (scope_name, partner.display_name or "", task_label, task.id)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": task_label,
                "project": task.project_id.display_name if task.project_id else "",
                "contract_id": contract.id if contract else False,
                "contract_url": self._record_url(task),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            row["months"][month_index] += amount
            self._append_source_detail(row, month_index, _("Task"), task, amount, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _auto_activity_amount(self, activity):
        amount = float(activity.amount or 0.0)
        if amount:
            return amount
        task = activity.erp_task_id if "erp_task_id" in activity._fields else False
        if not task and "task_id" in activity._fields:
            task = activity.task_id
        if task:
            return self._task_amount(task)
        return 1.0

    def _collect_auto_activity_rows(self):
        """L2 monthly buckets from auto-generated activities with cont.task value."""
        self.ensure_one()
        if self.table_type != "task":
            return []
        months = self._month_slots()
        Activity = self.env["mail.activity"]
        if "erp_auto_generated" not in Activity._fields:
            return []
        activities = Activity.search([
            ("erp_auto_generated", "=", True),
            ("date_deadline", ">=", months[0]["start"]),
            ("date_deadline", "<=", months[-1]["end"]),
            ("active", "in", (True, False)),
        ], order="date_deadline, id")
        rows = {}
        for activity in activities:
            amount = esd_billing_amount(activity, self._auto_activity_amount(activity))
            if not amount:
                continue
            task = activity.erp_task_id if "erp_task_id" in activity._fields else activity.task_id
            if not task:
                continue
            bucket_date = fields.Date.to_date(activity.date_deadline)
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            scope_name = (
                activity.erp_auto_generated_scope_id.name
                if activity.erp_auto_generated_scope_id
                else (task.contract_scope_id.name if task.contract_scope_id else _("No Scope"))
            )
            partner = task.partner_id or (task.project_id.partner_id if task.project_id else False)
            task_label = task.display_name or task.name or ""
            key = (scope_name, partner.display_name if partner else "", task_label, task.id)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": key[2],
                "project": task.project_id.display_name if task.project_id else "",
                "contract_id": task.service_contract_id.id if task.service_contract_id else False,
                "contract_url": self._record_url(task),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            row["months"][month_index] += amount
            label = activity.summary or _("Auto Activity")
            self._append_source_detail(row, month_index, label, activity, amount, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _cpt_frequency_months(self, frequency):
        return {
            "monthly": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 0,
        }.get(frequency or "one_time", 0)

    def _cpt_occurrence_amount(self, contract):
        frequency = contract.invoice_frequency or "monthly"
        frequency_field = {
            "monthly": "monthly_amount",
            "quarterly": "quarterly_amount",
            "quarterly_4m": "invoice_value",
            "half_yearly": "half_yearly_amount",
            "yearly": "yearly_amount",
            "one_time": "invoice_value",
        }.get(frequency, "invoice_value")
        if frequency_field in contract._fields and contract[frequency_field]:
            return float(contract[frequency_field] or 0.0)
        for field_name in ("invoice_value", "monthly_amount", "contract_amount", "yearly_amount"):
            if field_name in contract._fields and contract[field_name]:
                return float(contract[field_name] or 0.0)
        tasks = contract.all_task_ids if "all_task_ids" in contract._fields else contract.task_ids
        if tasks:
            task_amount = sum(tasks.mapped("service_amount")) or sum(tasks.mapped("service_monthly_amount"))
            if task_amount:
                return float(task_amount)
        return 0.0

    def _collect_cpt_register_rows(self):
        self.ensure_one()
        months = self._month_slots()
        Contract = self.env["erp.service.contract"]
        contracts = Contract.search([
            ("exclude_from_monthly_master", "=", False),
            ("contract_status", "not in", ("cancelled", "inactive")),
            ("billing_line_ids", "=", False),
            "|",
            ("contract_expiry_date", "=", False),
            ("contract_expiry_date", ">=", months[0]["start"]),
        ], order="contract_scope_id, customer_id, contract_start_date, id")
        rows = {}
        for contract in contracts:
            if not self._cpt_eligible_for_l3(contract):
                continue
            if self.view_mode != "all" and (contract.invoice_frequency or "monthly") != self.view_mode:
                continue
            amount = esd_billing_amount(contract, self._cpt_occurrence_amount(contract))
            if not amount:
                continue
            start_date = self._cpt_register_start_date(contract)
            if not start_date:
                continue
            period_end = self._monthly_table_period_end(months)
            end_date = fields.Date.to_date(contract.contract_expiry_date) if contract.contract_expiry_date else period_end
            step_months = self._cpt_frequency_months(contract.invoice_frequency)
            occurrence = start_date
            placed = False
            while occurrence <= period_end and occurrence <= end_date:
                month_index = self._month_index(occurrence, months)
                if month_index is not False:
                    scope_name = contract.contract_scope_id.name if contract.contract_scope_id else _("No Scope")
                    cpt_label = contract.primary_task_name or contract.name or ""
                    key = (scope_name, contract.customer_id.display_name or "", cpt_label, contract.id)
                    row = rows.setdefault(key, {
                        "scope": key[0],
                        "customer": key[1],
                        "task": cpt_label,
                        "project": self._project_name(contract),
                        "contract_id": contract.id,
                        "contract_url": self._record_url(contract),
                        "contract_line_ids": [],
                        "forecast_line_ids": [],
                        "months": self._empty_months(),
                        "details": self._empty_details(),
                    })
                    row["months"][month_index] += amount
                    source = _("CPT (from task)") if self._cpt_linked_to_tasks(contract) else _("CPT Cont. Register")
                    self._append_source_detail(
                        row, month_index,
                        "%s — %s" % (source, contract.invoice_frequency or ""),
                        contract, amount, occurrence,
                    )
                    placed = True
                if not step_months:
                    break
                occurrence = occurrence + relativedelta(months=step_months)
            if not placed and start_date <= self._monthly_table_period_end(months):
                month_index = self._month_index(start_date, months)
                if month_index is not False:
                    scope_name = contract.contract_scope_id.name if contract.contract_scope_id else _("No Scope")
                    cpt_label = contract.primary_task_name or contract.name or ""
                    key = (scope_name, contract.customer_id.display_name or "", cpt_label, contract.id)
                    row = rows.setdefault(key, {
                        "scope": key[0],
                        "customer": key[1],
                        "task": cpt_label,
                        "project": self._project_name(contract),
                        "contract_id": contract.id,
                        "contract_url": self._record_url(contract),
                        "contract_line_ids": [],
                        "forecast_line_ids": [],
                        "months": self._empty_months(),
                        "details": self._empty_details(),
                    })
                    row["months"][month_index] += amount
                    source = _("CPT (from task)") if self._cpt_linked_to_tasks(contract) else _("CPT Cont. Register")
                    self._append_source_detail(
                        row, month_index,
                        "%s — %s" % (source, contract.invoice_frequency or ""),
                        contract, amount, start_date,
                    )
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _unpaid_amount_contract_line(self, line):
        """Outstanding amount for a contract billing line (invoice residual, or schedule if not posted)."""
        esd_amt = esd_billing_amount(line, 0.0)
        if esd_amt > 0.005:
            return esd_amt
        if line.invoice_status in ("cancelled", "paid"):
            return 0.0
        inv = line.invoice_id
        if inv:
            if inv.state == "cancel":
                return 0.0
            if inv.payment_state in ("paid", "in_payment"):
                return 0.0
            if inv.state == "posted":
                return float(inv.amount_residual or 0.0)
            return float(line.amount or 0.0)
        return float(line.amount or 0.0)

    def _collect_unpaid_rows(self):
        """Same row structure as billing table, but only contract-order unpaid amounts (no forecast/estimation)."""
        self.ensure_one()
        months = self._month_slots()
        rows = {}
        billing_lines = self.env["erp.service.contract.line"].search(
            self._contract_line_period_domain(),
            order="contract_scope, partner_id, contract_id, sequence, esd_payment_date, invoice_due_date",
        )
        for line in billing_lines:
            unpaid = self._unpaid_amount_contract_line(line)
            if not unpaid:
                continue
            bucket_date = self._line_bucket_date(line)
            month_index = self._month_index(bucket_date, months)
            if month_index is False:
                continue
            contract = line.contract_id
            scope_name = line.contract_scope or (contract.contract_scope_id.name if contract.contract_scope_id else _("No Scope"))
            key = self._row_key(contract, scope_name)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": key[2],
                "project": self._project_name(contract),
                "contract_id": contract.id,
                "contract_url": self._record_url(contract),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            row["months"][month_index] += unpaid
            row["contract_line_ids"].append(line.id)
            self._append_source_detail(row, month_index, _("Cont. Order (unpaid)"), line, unpaid, bucket_date)

        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _expense_line_domain(self):
        self.ensure_one()
        months = self._month_slots()
        return [
            ("service_date", ">=", months[0]["start"]),
            ("service_date", "<=", months[-1]["end"]),
            ("status", "!=", "cancelled"),
        ]

    def _collect_expense_rows(self):
        self.ensure_one()
        months = self._month_slots()
        rows = {}

        lines = self.env["erp.service.spt.line"].search(
            self._expense_line_domain(),
            order="expense_type_id, partner_id, spt_id, service_date, id",
        )
        for line in lines:
            frequency = line.item_id.frequency if line.item_id else "monthly"
            if self.view_mode != "all" and frequency != self.view_mode:
                continue
            month_index = self._month_index(line.service_date, months)
            if month_index is False:
                continue
            scope_name = line.expense_type_id.name if line.expense_type_id else _("No Expense Type")
            key = (
                scope_name,
                line.partner_id.display_name or "",
                line.name or (line.item_id.name if line.item_id else "") or line.spt_id.name or "",
                line.spt_id.id,
            )
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": key[2],
                "project": line.spt_id.name or "",
                "contract_id": False,
                "contract_url": "",
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": self._empty_months(),
                "details": self._empty_details(),
            })
            row["months"][month_index] += line.amount or 0.0
            self._append_source_detail(row, month_index, _("SPT Expense"), line, line.amount, line.service_date)

        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    def _add_summary_row(self, rows, scope, label, month_index, amount, detail_name=False, detail_url=False):
        key = (scope, label)
        row = rows.setdefault(key, {
            "scope": scope,
            "customer": label,
            "task": label,
            "project": "",
            "contract_id": False,
            "contract_url": "",
            "contract_line_ids": [],
            "forecast_line_ids": [],
            "months": self._empty_months(),
            "details": self._empty_details(),
        })
        row["months"][month_index] += amount or 0.0
        if detail_name:
            row["details"][month_index].append({
                "source": detail_name,
                "name": detail_name,
                "url": detail_url or "",
                "amount": amount or 0.0,
            })

    def _income_domain_for_period(self):
        months = self._month_slots()
        return expression.OR([
            [("esd_payment_date", ">=", months[0]["start"]), ("esd_payment_date", "<=", months[-1]["end"])],
            [
                ("esd_payment_date", "=", False),
                ("invoice_due_date", ">=", months[0]["start"]),
                ("invoice_due_date", "<=", months[-1]["end"]),
            ],
        ])

    def _invoice_domain_for_period(self):
        return self._invoice_customer_domain_for_period()

    def _collect_allocation_rows(self):
        self.ensure_one()
        months = self._month_slots()
        rows = {}
        Allocation = self.env["erp.service.income.expense.allocation"].sudo()

        allocations = Allocation.search([
            ("allocation_date", ">=", months[0]["start"]),
            ("allocation_date", "<=", months[-1]["end"]),
        ], order="allocation_date, id")
        for alloc in allocations:
            month_index = self._month_index(alloc.allocation_date, months)
            if month_index is False:
                continue
            self._add_summary_row(rows, _("Allocated"), _("Monthly Income Allocated"), month_index, alloc.amount, alloc.name, self._record_url(alloc))
            self._add_summary_row(rows, _("Allocated"), _("Monthly Expenses Allocated"), month_index, alloc.amount, alloc.name, self._record_url(alloc.expense_line_id))

        expense_lines = self.env["erp.service.spt.line"].sudo().search(self._expense_line_domain())
        for line in expense_lines:
            month_index = self._month_index(line.service_date, months)
            if month_index is False:
                continue
            unallocated = line.unallocated_expense_amount if "unallocated_expense_amount" in line._fields else line.amount
            if unallocated:
                self._add_summary_row(rows, _("Unallocated"), _("Unallocated Expenses"), month_index, unallocated, line.name, self._record_url(line))

        contract_lines = self.env["erp.service.contract.line"].sudo().search(self._income_domain_for_period())
        for line in contract_lines:
            month_index = self._month_index(line.esd_payment_date or line.invoice_due_date, months)
            if month_index is False:
                continue
            unallocated = line.unallocated_income_amount if "unallocated_income_amount" in line._fields else line.amount
            if unallocated:
                self._add_summary_row(rows, _("Unallocated"), _("Unallocated Income - Cont. Orders"), month_index, unallocated, line.name, self._record_url(line))

        invoices = self.env["account.move"].sudo().search(self._invoice_domain_for_period())
        for invoice in invoices:
            month_index = self._month_index(invoice.esd_payment_date or invoice.invoice_date, months)
            if month_index is False:
                continue
            default_unallocated = (
                invoice.unallocated_income_amount
                if "unallocated_income_amount" in invoice._fields
                else invoice.amount_total
            )
            unallocated = esd_billing_amount(invoice, default_unallocated)
            if unallocated:
                self._add_summary_row(rows, _("Unallocated"), _("Unallocated Income - Invoices"), month_index, unallocated, invoice.name, self._record_url(invoice))

        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"]))

    def _allocation_detail_row(self, rows, key, label, month_index, amount, url="", row_type="detail"):
        row = rows.setdefault(key, {
            "label": label,
            "url": url,
            "type": row_type,
            "months": self._empty_months(),
        })
        row["months"][month_index] += amount or 0.0

    def _allocation_group_row(self, groups, key, label, month_index, amount, child_key=False, child_label=False, url=""):
        group = groups.setdefault(key, {
            "label": label,
            "months": self._empty_months(),
            "children": {},
        })
        group["months"][month_index] += amount or 0.0
        if child_key:
            child = group["children"].setdefault(child_key, {
                "label": child_label or label,
                "url": url,
                "months": self._empty_months(),
            })
            child["months"][month_index] += amount or 0.0

    def _allocation_sorted_groups(self, groups):
        result = []
        for group in sorted(groups.values(), key=lambda row: row["label"]):
            group = dict(group)
            group["children"] = sorted(group["children"].values(), key=lambda row: row["label"])
            result.append(group)
        return result

    def _expense_group_label(self, line):
        return (
            line.expense_type_id.name
            or (line.item_id.name if line.item_id else "")
            or line.name
            or _("Expense")
        )

    def _income_group_label(self, record):
        if record._name == "erp.service.contract.line":
            return record.contract_scope or _("Cont. Order Income")
        if record._name == "account.move":
            return (
                record.cpabooks_billing_scope_id.name
                if "cpabooks_billing_scope_id" in record._fields and record.cpabooks_billing_scope_id
                else _("Invoice Income")
            )
        return _("Income")

    def _allocation_child_label(self, record):
        date_value = False
        if record._name == "erp.service.spt.line":
            date_value = record.service_date
            partner = record.partner_id.display_name or ""
            date_label = fields.Date.to_string(date_value) if date_value else ""
            return " - ".join(part for part in (partner, date_label) if part) or _("Expense Detail")
        if record._name == "erp.service.contract.line":
            date_value = record.esd_payment_date or record.invoice_due_date
            partner = record.partner_id.display_name or ""
            date_label = fields.Date.to_string(date_value) if date_value else ""
            return " - ".join(part for part in (partner, date_label) if part) or _("Income Detail")
        if record._name == "account.move":
            date_value = record.esd_payment_date or record.invoice_date
            partner = record.partner_id.display_name or ""
            date_label = fields.Date.to_string(date_value) if date_value else ""
            return " - ".join(part for part in (partner, date_label) if part) or _("Invoice Detail")
        return record.display_name or record.name or ""

    def _collect_allocation_report_data(self):
        self.ensure_one()
        months = self._month_slots()
        Allocation = self.env["erp.service.income.expense.allocation"].sudo()
        expense_groups = {}
        income_groups = {}
        unallocated_expense_groups = {}
        unallocated_income_groups = {}
        expense_allocated = self._empty_months()
        income_allocated = self._empty_months()
        unallocated_expenses = self._empty_months()
        unallocated_income = self._empty_months()

        allocations = Allocation.search([
            ("allocation_date", ">=", months[0]["start"]),
            ("allocation_date", "<=", months[-1]["end"]),
        ], order="allocation_date, id")
        for alloc in allocations:
            month_index = self._month_index(alloc.allocation_date, months)
            if month_index is False:
                continue
            amount = alloc.amount or 0.0
            expense_allocated[month_index] += amount
            income_allocated[month_index] += amount
            expense = alloc.expense_line_id.sudo()
            income = alloc.contract_line_id.sudo() if alloc.income_type == "contract_order" else alloc.invoice_id.sudo()
            expense_label = self._expense_group_label(expense)
            income_label = self._income_group_label(income)
            self._allocation_group_row(
                expense_groups,
                ("expense", expense_label),
                expense_label,
                month_index,
                amount,
                ("expense", expense.id, alloc.id),
                self._allocation_child_label(expense),
                self._record_url(expense),
            )
            self._allocation_group_row(
                income_groups,
                ("income", income_label),
                income_label,
                month_index,
                amount,
                ("income", income._name, income.id, alloc.id),
                self._allocation_child_label(income),
                self._record_url(income),
            )

        expense_lines = self.env["erp.service.spt.line"].sudo().search(self._expense_line_domain())
        for line in expense_lines:
            month_index = self._month_index(line.service_date, months)
            if month_index is False:
                continue
            amount = line.unallocated_expense_amount if "unallocated_expense_amount" in line._fields else line.amount
            if not amount:
                continue
            unallocated_expenses[month_index] += amount
            label = self._expense_group_label(line)
            self._allocation_group_row(
                unallocated_expense_groups,
                ("unallocated_expense", label),
                label,
                month_index,
                amount,
                ("unallocated_expense", line.id),
                self._allocation_child_label(line),
                self._record_url(line),
            )

        billing_lines = self.env["erp.service.contract.line"].sudo().search(
            self._contract_line_period_domain(),
            order="contract_scope, partner_id, invoice_due_date, id",
        )
        for line in billing_lines:
            month_index = self._month_index(self._line_bucket_date(line), months)
            if month_index is False:
                continue
            amount = self._unpaid_amount_contract_line(line)
            if "allocated_expense_amount" in line._fields:
                amount -= line.allocated_expense_amount or 0.0
            if not amount:
                continue
            unallocated_income[month_index] += amount
            label = self._income_group_label(line)
            self._allocation_group_row(
                unallocated_income_groups,
                ("unallocated_income", label),
                label,
                month_index,
                amount,
                ("unallocated_income", line.id),
                self._allocation_child_label(line),
                self._record_url(line),
            )

        expense_total = [expense_allocated[index] + unallocated_expenses[index] for index in range(12)]
        income_total = [income_allocated[index] + unallocated_income[index] for index in range(12)]
        balance = [income_total[index] - expense_total[index] for index in range(12)]
        return {
            "months": months,
            "expense_allocated": expense_allocated,
            "expense_groups": self._allocation_sorted_groups(expense_groups),
            "unallocated_expenses": unallocated_expenses,
            "unallocated_expense_groups": self._allocation_sorted_groups(unallocated_expense_groups),
            "expense_total": expense_total,
            "income_allocated": income_allocated,
            "income_groups": self._allocation_sorted_groups(income_groups),
            "unallocated_income": unallocated_income,
            "unallocated_income_groups": self._allocation_sorted_groups(unallocated_income_groups),
            "income_total": income_total,
            "balance": balance,
        }

    def _party_column_label(self):
        self.ensure_one()
        if self.table_type == "unpaid_vendor_invoice":
            return _("Vendor Name")
        if self.table_type == "task":
            return _("Task Name")
        if self.table_type == "cpt_register":
            return _("CPT / Task Name")
        if self.table_type == "unpaid_customer_invoice":
            return _("Customer / Invoice")
        return _("Customer Name")

    def _party_cell_value(self, row):
        self.ensure_one()
        if self.table_type == "task":
            return row.get("task") or "-"
        if self.table_type == "cpt_register":
            return row.get("task") or row.get("customer") or "-"
        if self.table_type == "unpaid_customer_invoice":
            customer = row.get("customer") or ""
            invoice = row.get("task") or ""
            if customer and invoice:
                return "%s — %s" % (customer, invoice)
            return customer or invoice or "-"
        return row.get("customer") or "-"

    def _report_title(self):
        self.ensure_one()
        if self.unpaid_only:
            return _("Monthly Payment Pending Table")
        if self.table_type == "unpaid_customer_invoice":
            return _("Monthly Unpaid Invoices Table")
        if self.table_type == "unpaid_vendor_invoice":
            return _("Monthly Unpaid Vendor Table")
        if self.table_type == "expense":
            return _("Monthly Expenses Table")
        if self.table_type == "invoice":
            return _("Monthly Invoice Table")
        if self.table_type == "task":
            return _("Monthly Task Table")
        if self.table_type == "cpt_register":
            return _("Monthly CPT Cont. Register")
        if self.table_type == "allocation":
            return _("Monthly Allocations")
        return _("Monthly Contract Table")

    def _report_empty_message(self):
        self.ensure_one()
        if self.table_type == "expense":
            return _("No SPT expense amounts found for this period.")
        if self.table_type == "unpaid_customer_invoice":
            return _("No unpaid posted customer invoices found for this period.")
        if self.table_type == "unpaid_vendor_invoice":
            return _("No unpaid vendor bills found for this period.")
        if self.table_type == "invoice":
            return _("No customer invoices found for this period.")
        if self.table_type == "task":
            return _("No pending task amounts found (tasks not yet on CPT register).")
        if self.table_type == "cpt_register":
            return _("No CPT register amounts found (pending until cont. order is created).")
        if self.table_type == "allocation":
            return _("No income or expense allocation amounts found for this period.")
        if self.unpaid_only:
            return _("No pending contract billing amounts found for this period.")
        return _("No contract order amounts found for this period.")

    def _scope_total_row(self, scope_name, totals, pfx="o_mbt"):
        cells = "".join(
            "<td class='%(pfx)s_amount %(pfx)s_subtotal'>%(amt)s</td>"
            % {"pfx": pfx, "amt": self._format_amount(amount)}
            for amount in totals
        )
        return (
            "<tr class='%(pfx)s_scope_total'>"
            "<td colspan='2'>%(name)s Sub Total</td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_task'></td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_project'></td>"
            "%(cells)s<td class='%(pfx)s_amount'>%(sum)s</td></tr>"
        ) % {
            "pfx": pfx,
            "name": html_escape(scope_name),
            "cells": cells,
            "sum": self._format_amount(sum(totals)),
        }

    def _render_total_cell(self, total, pfx="o_mbt"):
        return "<td class='%s_amount %s_row_total'>%s</td>" % (pfx, pfx, self._format_amount(total))

    def _remove_row_url(self, row):
        contract_line_ids = sorted(set(row.get("contract_line_ids") or []))
        forecast_line_ids = sorted(set(row.get("forecast_line_ids") or []))
        if not contract_line_ids and not forecast_line_ids:
            return ""
        return "/erp_services/monthly_billing/remove?%s" % urlencode({
            "wizard_id": self.id,
            "contract_line_ids": ",".join(str(line_id) for line_id in contract_line_ids),
            "forecast_line_ids": ",".join(str(line_id) for line_id in forecast_line_ids),
        })

    def _render_customer_cell(self, row, pfx="o_mbt"):
        customer_name = html_escape(self._party_cell_value(row))
        contract_url = row.get("contract_url") or ""
        remove_url = self._remove_row_url(row)
        remove_button = ""
        if remove_url:
            remove_button = (
                "<a class='%s_remove_line' href='%s' title='%s' "
                "onclick='return confirm(%s);'>-</a>"
            ) % (
                pfx,
                html_escape(remove_url),
                html_escape(_("Remove this line")),
                html_escape(json.dumps(str(_("Remove this row from the billing table? Invoiced contract orders will be kept.")))),
            )
        if contract_url:
            customer_html = "<a class='%s_customer_link' href='%s'>%s</a>" % (
                pfx,
                html_escape(contract_url),
                customer_name,
            )
        else:
            customer_html = "<span class='%s_customer_text'>%s</span>" % (pfx, customer_name)
        return "<div class='%s_customer_cell'>%s%s</div>" % (pfx, remove_button, customer_html)

    def _table_colgroup(self, pfx="o_mbt"):
        return (
            "<colgroup>"
            "<col class='%(pfx)s_col_sr'/>"
            "<col class='%(pfx)s_col_customer'/>"
            "<col class='%(pfx)s_optional %(pfx)s_col_task'/>"
            "<col class='%(pfx)s_optional %(pfx)s_col_project'/>"
            "%(months)s"
            "<col class='%(pfx)s_col_total'/>"
            "</colgroup>"
        ) % {
            "pfx": pfx,
            "months": "".join("<col class='%s_col_month'/>" % pfx for _index in range(12)),
        }

    def _render_detail_row(self, serial, row, extra_class="", extra_attrs="", pfx="o_mbt"):
        if not row_has_amount(row):
            return ""
        month_cells = "".join(
            self._render_month_cell(amount, row["details"][index], pfx=pfx)
            for index, amount in enumerate(row["months"])
        )
        return (
            "<tr class='%(pfx)s_detail_row %(extra_class)s' %(extra_attrs)s><td class='%(pfx)s_sr'>%(serial)s</td><td>%(customer)s</td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_task'>%(task)s</td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_project'>%(project)s</td>%(months)s%(total)s</tr>"
        ) % {
            "pfx": pfx,
            "extra_class": html_escape(extra_class or ""),
            "extra_attrs": extra_attrs or "",
            "serial": serial,
            "customer": self._render_customer_cell(row, pfx=pfx),
            "task": html_escape(row["task"] or "-"),
            "project": html_escape(row["project"] or "-"),
            "months": month_cells,
            "total": self._render_total_cell(sum(row["months"]), pfx=pfx),
        }

    def _folded_scope_row(self, scope_name, totals, child_rows, scope_key, pfx="o_mbt"):
        toggle_fn = "%s_toggle_scope" % pfx
        cells = "".join(
            "<td class='%s_amount %s_subtotal'>%s</td>"
            % (pfx, pfx, self._format_amount(amount))
            for amount in totals
        )
        return (
            "<tr class='%(pfx)s_scope_total %(pfx)s_folded_scope' onclick=\"%(toggle_fn)s(this, '%(scope_key)s')\">"
            "<td colspan='2'><span class='%(pfx)s_folded_label'>%(name)s Sub Total</span></td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_task'></td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_project'></td>"
            "%(cells)s<td class='%(pfx)s_amount'>%(sum)s</td></tr>%(children)s"
        ) % {
            "pfx": pfx,
            "toggle_fn": toggle_fn,
            "scope_key": html_escape(scope_key),
            "name": html_escape(scope_name),
            "cells": cells,
            "sum": self._format_amount(sum(totals)),
            "children": "".join(child_rows),
        }

    def _render_month_cell(self, amount, details, pfx="o_mbt"):
        if not amount:
            return "<td class='%s_amount'></td>" % pfx
        detail_html = []
        for detail in details:
            allocate_html = ""
            if detail.get("allocate_url"):
                allocate_html = (
                    "<a class='%s_allocate' href='%s'>%s</a>"
                    % (pfx, html_escape(detail["allocate_url"]), html_escape(_("Allocate")))
                )
            detail_html.append(
                "<div class='%s_source'>"
                "<a class='%s_source_name' href='%s'>%s</a>%s<strong>%s</strong>"
                "</div>" % (
                    pfx,
                    pfx,
                    html_escape(detail["url"]),
                    html_escape(detail["source"]),
                    allocate_html,
                    html_escape(self._format_amount(detail["amount"])),
                )
            )
        return (
            "<td class='%s_amount'><details class='%s_drill'><summary>%s</summary>%s</details></td>"
            % (pfx, pfx, self._format_amount(amount), "".join(detail_html))
        )

    def _sum_contract_months(self, rows):
        totals = self._empty_months()
        for row in rows:
            for index, amount in enumerate(row.get("months") or []):
                totals[index] += amount or 0.0
        return totals

    def _contract_month_cells(self, months, details=None, pfx="o_mbc"):
        details = details or self._empty_details()
        return "".join(
            self._render_month_cell(amount, details[index] if index < len(details) else [], pfx=pfx)
            for index, amount in enumerate(months)
        )

    def _contract_total_cells(self, months, pfx="o_mbc"):
        return "".join(
            "<td class='%s_amount'>%s</td>" % (pfx, self._format_amount(amount))
            for amount in months
        )

    def _contract_order_row(self, serial, row, customer_key, pfx="o_mbc"):
        order_name = row.get("task") or _("Contract Order")
        order_url = row.get("contract_url") or "#"
        project_name = row.get("project") or "-"
        return (
            "<tr class='%(pfx)s_order %(pfx)s_customer_child %(pfx)s_customer_child_%(customer_key)s'>"
            "<td class='%(pfx)s_sr'>%(serial)s</td>"
            "<td class='%(pfx)s_name'><a href='%(url)s'>%(order)s</a></td>"
            "<td class='%(pfx)s_project'>%(project)s</td>"
            "%(months)s<td class='%(pfx)s_amount %(pfx)s_row_total'>%(total)s</td></tr>"
        ) % {
            "pfx": pfx,
            "customer_key": html_escape(customer_key),
            "serial": serial,
            "url": html_escape(order_url),
            "order": html_escape(order_name),
            "project": html_escape(project_name),
            "months": self._contract_month_cells(row["months"], row.get("details"), pfx=pfx),
            "total": self._format_amount(sum(row["months"])),
        }

    def _render_contract_scope_report_html(self, rows):
        self.ensure_one()
        months = self._month_slots()
        header_months = "".join(
            "<th class='o_mbc_amount'>%s</th>" % html_escape(month["label"])
            for month in months
        )
        body_rows = []
        grand_totals = self._sum_contract_months(rows)
        grouped = {}
        for row in rows:
            grouped.setdefault(row.get("scope") or _("No Scope"), {}).setdefault(row.get("customer") or "-", []).append(row)

        serial = 1
        scope_index = 0
        for scope_name, customers in sorted(grouped.items(), key=lambda item: item[0]):
            scope_index += 1
            scope_key = "s%s" % scope_index
            scope_rows = [row for customer_rows in customers.values() for row in customer_rows]
            scope_totals = self._sum_contract_months(scope_rows)
            body_rows.append(
                "<tr class='o_mbc_scope' onclick=\"o_mbc_toggle_scope(this, '%(scope_key)s')\">"
                "<td colspan='3'><span class='o_mbc_toggle'>%(scope)s</span></td>"
                "%(months)s<td class='o_mbc_amount o_mbc_row_total'>%(total)s</td></tr>"
                % {
                    "scope_key": html_escape(scope_key),
                    "scope": html_escape(scope_name),
                    "months": self._contract_total_cells(scope_totals, pfx="o_mbc"),
                    "total": self._format_amount(sum(scope_totals)),
                }
            )
            customer_index = 0
            for customer_name, customer_rows in sorted(customers.items(), key=lambda item: item[0]):
                customer_index += 1
                customer_key = "%s_c%s" % (scope_key, customer_index)
                customer_totals = self._sum_contract_months(customer_rows)
                body_rows.append(
                    "<tr class='o_mbc_customer o_mbc_scope_child o_mbc_scope_child_%(scope_key)s' "
                    "onclick=\"o_mbc_toggle_customer(this, '%(customer_key)s')\">"
                    "<td></td><td colspan='2'><span class='o_mbc_toggle'>%(customer)s</span></td>"
                    "%(months)s<td class='o_mbc_amount o_mbc_row_total'>%(total)s</td></tr>"
                    % {
                        "scope_key": html_escape(scope_key),
                        "customer_key": html_escape(customer_key),
                        "customer": html_escape(customer_name),
                        "months": self._contract_total_cells(customer_totals, pfx="o_mbc"),
                        "total": self._format_amount(sum(customer_totals)),
                    }
                )
                for row in customer_rows:
                    body_rows.append(self._contract_order_row(serial, row, customer_key, pfx="o_mbc"))
                    serial += 1

        if not body_rows:
            body_rows.append(
                "<tr><td colspan='16' class='o_mbc_empty'>%s</td></tr>"
                % html_escape(self._report_empty_message())
            )
        body_rows.append(
            "<tr class='o_mbc_grand'><td colspan='3'>Grand Total</td>"
            "%(months)s<td class='o_mbc_amount'>%(total)s</td></tr>"
            % {
                "months": self._contract_total_cells(grand_totals, pfx="o_mbc"),
                "total": self._format_amount(sum(grand_totals)),
            }
        )
        period_label = "%s - %s" % (fields.Date.to_string(months[0]["start"]), fields.Date.to_string(months[-1]["end"]))
        return """
            <style>
                .o_mbc_wrap{background:#f8fafc;border:1px solid #d7dde8;border-radius:6px;padding:10px;}
                .o_mbc_title{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:8px;}
                .o_mbc_title h2{font-size:18px;margin:0;color:#111827;}
                .o_mbc_title span{color:#64748b;font-size:12px;}
                .o_mbc_scroll{overflow-x:hidden;overflow-y:auto;border:1px solid #cbd5e1;border-radius:6px;background:#fff;max-width:100%%;}
                .o_mbc_table{width:100%%;min-width:0;border-collapse:collapse;table-layout:fixed;font-size:11px;}
                .o_mbc_col_sr{width:4%%;}
                .o_mbc_col_name{width:20%%;}
                .o_mbc_col_project{width:14%%;}
                .o_mbc_col_month{width:4.7%%;}
                .o_mbc_col_total{width:6.6%%;}
                .o_mbc_table th{position:sticky;top:0;background:#1f2937;color:#fff;padding:6px 4px;border:1px solid #374151;white-space:normal;line-height:1.15;}
                .o_mbc_table td{padding:5px 4px;border:1px solid #e2e8f0;vertical-align:middle;color:#111827;overflow:hidden;text-overflow:ellipsis;}
                .o_mbc_sr{text-align:center;color:#475569;}
                .o_mbc_name a{display:block;color:#075985;text-decoration:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:700;}
                .o_mbc_name a:hover{text-decoration:underline;}
                .o_mbc_project{white-space:nowrap;color:#334155;}
                .o_mbc_amount{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}
                .o_mbc_row_total{font-weight:800;}
                .o_mbc_scope,.o_mbc_customer{cursor:pointer;}
                .o_mbc_scope td{background:#fef3c7!important;color:#78350f!important;font-weight:900;border-top:2px solid #f59e0b;border-bottom:2px solid #f59e0b;}
                .o_mbc_customer td{background:#e0f2fe!important;color:#075985!important;font-weight:800;}
                .o_mbc_order td{background:#fff!important;}
                .o_mbc_toggle:before{content:"+";display:inline-block;width:14px;margin-right:5px;font-weight:900;}
                .o_mbc_open .o_mbc_toggle:before{content:"-";}
                .o_mbc_scope_child,.o_mbc_customer_child{display:none;}
                .o_mbc_scope_child.o_mbc_visible,.o_mbc_customer_child.o_mbc_visible{display:table-row;}
                .o_mbc_drill summary{cursor:pointer;list-style:none;font-weight:700;}
                .o_mbc_drill summary::-webkit-details-marker{display:none;}
                .o_mbc_drill[open] summary{margin-bottom:3px;color:#075985;}
                .o_mbc_source{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px;align-items:center;text-align:left;text-decoration:none;color:#334155;background:#f8fafc;border:1px solid #e2e8f0;border-radius:4px;margin-top:3px;padding:3px;max-width:100%%;overflow:hidden;}
                .o_mbc_source_name{font-size:10px;line-height:1.1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#334155;text-decoration:none;}
                .o_mbc_allocate{display:inline-block;margin-left:4px;color:#2563eb;font-style:normal;font-weight:900;text-decoration:underline;}
                .o_mbc_source strong{font-size:10px;line-height:1.1;font-weight:700;}
                .o_mbc_grand td{background:#064e3b!important;color:#ecfdf5!important;font-weight:900;border-top:3px solid #10b981;border-bottom:3px solid #10b981;}
                .o_mbc_empty{text-align:center;color:#64748b;padding:18px!important;}
            </style>
            <script type="text/javascript">
                function o_mbc_set_visible(rows, visible) {
                    for (var i = 0; i < rows.length; i++) {
                        if (visible) { rows[i].classList.add('o_mbc_visible'); }
                        else { rows[i].classList.remove('o_mbc_visible'); rows[i].classList.remove('o_mbc_open'); }
                    }
                }
                function o_mbc_toggle_scope(row, scopeKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_mbc_open');
                    var customers = table.querySelectorAll('.o_mbc_scope_child_' + scopeKey);
                    o_mbc_set_visible(customers, isOpen);
                    if (!isOpen) {
                        var orders = table.querySelectorAll('.o_mbc_customer_child');
                        for (var i = 0; i < orders.length; i++) {
                            if (orders[i].className.indexOf(scopeKey + '_c') !== -1) {
                                orders[i].classList.remove('o_mbc_visible');
                            }
                        }
                    }
                }
                function o_mbc_toggle_customer(row, customerKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_mbc_open');
                    var orders = table.querySelectorAll('.o_mbc_customer_child_' + customerKey);
                    o_mbc_set_visible(orders, isOpen);
                }
            </script>
            <div class="o_mbc_wrap">
                <div class="o_mbc_title">
                    <h2>%s</h2>
                    <span>%s | %s</span>
                </div>
                <div class="o_mbc_scroll">
                    <table class="o_mbc_table">
                        <colgroup>
                            <col class="o_mbc_col_sr"/>
                            <col class="o_mbc_col_name"/>
                            <col class="o_mbc_col_project"/>
                            %s
                            <col class="o_mbc_col_total"/>
                        </colgroup>
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>Scope / Customer / Cont. Order</th>
                                <th>Project</th>
                                %s
                                <th class="o_mbc_amount">Total</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
        """ % (
            html_escape(self._report_title()),
            html_escape(period_label),
            html_escape(dict(self._fields["view_mode"].selection).get(self.view_mode, self.view_mode)),
            "".join("<col class='o_mbc_col_month'/>" for _index in range(12)),
            header_months,
            "".join(body_rows),
        )

    @api.depends("period_start", "view_mode", "lines_folded", "table_type", "unpaid_only")
    def _compute_report_html(self):
        for wizard in self:
            wizard.report_html = wizard._render_report_html()

    def _render_report_html(self):
        self.ensure_one()
        if self.unpaid_only and self.table_type == "contract":
            return self._render_unpaid_report_html()
        if self.table_type == "allocation":
            return self._render_allocation_report_html()
        if self.table_type == "contract":
            return self._render_contract_scope_report_html(self._collect_contract_rows())
        rows = self._collect_expense_rows() if self.table_type == "expense" else self._collect_rows()
        return self._render_grid_html(
            rows,
            self._report_title(),
            self._report_empty_message(),
            "o_mbt",
            party_column_label=self._party_column_label(),
        )

    def _render_unpaid_report_html(self):
        self.ensure_one()
        if self.table_type == "expense":
            return ""
        rows = self._collect_unpaid_rows()
        return self._render_grid_html(
            rows,
            _("Monthly Payment Pending Table"),
            _("No pending contract billing amounts found for this period."),
            "o_mbu",
        )

    def _render_grid_html(self, rows, report_title, empty_message, pfx, party_column_label=None):
        self.ensure_one()
        rows = filter_zero_rows(rows)
        months = self._month_slots()
        header_months = "".join(
            "<th class='%s_amount'>%s</th>" % (pfx, html_escape(month["label"]))
            for month in months
        )
        body_rows = []
        grand_totals = self._empty_months()
        scope_totals = self._empty_months()
        scope_child_rows = []
        current_scope = False
        current_scope_key = ""
        scope_index = 0
        serial = 1

        for row in rows:
            if not row_has_amount(row):
                continue
            if current_scope and current_scope != row["scope"]:
                body_rows.append(
                    self._folded_scope_row(current_scope, scope_totals, scope_child_rows, current_scope_key, pfx=pfx)
                )
                scope_totals = self._empty_months()
                scope_child_rows = []
            if current_scope != row["scope"]:
                current_scope = row["scope"]
                scope_index += 1
                current_scope_key = "scope_%s" % scope_index

            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                grand_totals[index] += amount
            detail_row = self._render_detail_row(
                serial,
                row,
                "%s_scope_child %s_scope_child_%s" % (pfx, pfx, current_scope_key),
                "data-scope='%s'" % html_escape(current_scope_key),
                pfx=pfx,
            )
            if detail_row:
                scope_child_rows.append(detail_row)
            serial += 1

        if current_scope:
            body_rows.append(
                self._folded_scope_row(current_scope, scope_totals, scope_child_rows, current_scope_key, pfx=pfx)
            )
        if not body_rows:
            body_rows.append(
                "<tr><td colspan='17' class='%s_empty'>%s</td></tr>" % (pfx, html_escape(empty_message))
            )

        grand_cells = "".join(
            "<td class='%s_amount'>%s</td>" % (pfx, self._format_amount(amount))
            for amount in grand_totals
        )
        body_rows.append(
            "<tr class='%(pfx)s_grand'><td colspan='2'>Grand Total</td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_task'></td>"
            "<td class='%(pfx)s_optional %(pfx)s_col_project'></td>%(cells)s"
            "<td class='%(pfx)s_amount'>%(sum)s</td></tr>"
            % {
                "pfx": pfx,
                "cells": grand_cells,
                "sum": self._format_amount(sum(grand_totals)),
            }
        )
        period_label = "%s - %s" % (fields.Date.to_string(months[0]["start"]), fields.Date.to_string(months[-1]["end"]))
        grid_shell = """
            <style>
                .o_mbt_wrap{background:#f8fafc;border:1px solid #d7dde8;border-radius:8px;padding:14px;}
                .o_mbt_title{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:10px;}
                .o_mbt_title h2{font-size:20px;margin:0;color:#111827;}
                .o_mbt_title span{color:#64748b;font-size:12px;}
                .o_mbt_tools{display:flex;gap:10px;align-items:flex-end;}
                .o_mbt_columns{position:relative;text-align:left;}
                .o_mbt_columns summary{cursor:pointer;list-style:none;color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-weight:800;line-height:1.4;}
                .o_mbt_columns summary::-webkit-details-marker{display:none;}
                .o_mbt_columns_menu{position:absolute;right:0;z-index:10;margin-top:5px;min-width:155px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:7px;box-shadow:0 10px 24px rgba(15,23,42,.18);}
                .o_mbt_columns_menu label{display:block;color:#111827;font-size:12px;line-height:1.9;white-space:nowrap;cursor:pointer;}
                .o_mbt_columns_menu label:before{content:"";display:inline-block;width:12px;height:12px;margin-right:7px;vertical-align:-2px;border:1px solid #94a3b8;border-radius:2px;background:#fff;}
                #o_mbt_col_task_toggle:checked ~ .o_mbt_title label[for="o_mbt_col_task_toggle"]:before,
                #o_mbt_col_project_toggle:checked ~ .o_mbt_title label[for="o_mbt_col_project_toggle"]:before{content:"x";color:#fff;background:#2563eb;border-color:#2563eb;text-align:center;font-size:10px;line-height:12px;font-weight:900;}
                .o_mbt_column_state{position:absolute;opacity:0;pointer-events:none;}
                .o_mbt_scroll{overflow:auto;border:1px solid #cbd5e1;border-radius:6px;background:#fff;}
                .o_mbt_table{width:100%%;border-collapse:collapse;table-layout:fixed;min-width:1320px;font-size:12px;}
                .o_mbt_col_sr{width:48px;}
                .o_mbt_col_customer{width:220px;}
                .o_mbt_col_task,.o_mbt_col_project{width:180px;}
                .o_mbt_col_month{width:86px;}
                .o_mbt_col_total{width:104px;}
                .o_mbt_table th{position:sticky;top:0;background:#1f2937;color:#fff;padding:8px;border:1px solid #374151;white-space:nowrap;}
                .o_mbt_table td{padding:7px;border:1px solid #e2e8f0;vertical-align:middle;color:#111827;}
                .o_mbt_customer_cell{display:flex;align-items:center;gap:7px;min-width:0;}
                .o_mbt_remove_line{display:inline-flex;align-items:center;justify-content:center;flex:0 0 auto;width:16px;height:16px;color:#fff!important;background:#ef4444;border:1px solid #dc2626;border-radius:50%%;font-size:13px;font-weight:900;line-height:1;text-decoration:none;}
                .o_mbt_remove_line:hover{background:#b91c1c;text-decoration:none;}
                .o_mbt_customer_link,.o_mbt_customer_text{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:700;}
                .o_mbt_customer_link{color:#075985;text-decoration:none;}
                .o_mbt_customer_link:hover{text-decoration:underline;}
                .o_mbt_sr{width:48px;text-align:center;color:#475569;}
                .o_mbt_amount{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}
                .o_mbt_drill summary{cursor:pointer;list-style:none;font-weight:700;}
                .o_mbt_drill summary::-webkit-details-marker{display:none;}
                .o_mbt_drill[open] summary{margin-bottom:3px;color:#075985;}
                .o_mbt_source{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px;align-items:center;text-align:left;text-decoration:none;color:#334155;background:#f8fafc;border:1px solid #e2e8f0;border-radius:4px;margin-top:3px;padding:3px 4px;max-width:100%%;overflow:hidden;}
                .o_mbt_source:hover{background:#e0f2fe;color:#075985;text-decoration:none;}
                .o_mbt_source_name{font-size:10px;line-height:1.1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#334155;text-decoration:none;}
                .o_mbt_source_name:hover{color:#075985;text-decoration:underline;}
                .o_mbt_allocate{display:inline-block;margin-left:6px;color:#2563eb;font-style:normal;font-weight:900;text-decoration:underline;}
                .o_mbt_source strong{font-size:10px;line-height:1.1;font-weight:700;}
                .o_mbt_scope td{background:#e0f2fe;color:#075985;font-weight:700;font-size:13px;}
                .o_mbt_optional{display:none;}
                #o_mbt_col_task_toggle:checked ~ .o_mbt_scroll .o_mbt_col_task{display:table-cell;}
                #o_mbt_col_project_toggle:checked ~ .o_mbt_scroll .o_mbt_col_project{display:table-cell;}
                .o_mbt_folded_scope{cursor:pointer;}
                .o_mbt_folded_scope td{background:#fef3c7!important;color:#78350f!important;font-weight:900;border-top:2px solid #f59e0b;border-bottom:2px solid #f59e0b;}
                .o_mbt_folded_label{white-space:nowrap;}
                .o_mbt_folded_label:before{content:"+";display:inline-block;width:16px;margin-right:6px;color:#92400e;}
                .o_mbt_folded_scope.o_mbt_scope_open .o_mbt_folded_label:before{content:"-";}
                .o_mbt_scope_child{display:none;}
                .o_mbt_scope_child.o_mbt_scope_child_open{display:table-row;}
                .o_mbt_scope_child td{background:#fff!important;color:#111827!important;font-weight:400;}
                .o_mbt_scope_total td{background:#fef3c7!important;color:#78350f!important;font-weight:800;border-top:2px solid #f59e0b;border-bottom:2px solid #f59e0b;}
                .o_mbt_grand td{background:#064e3b!important;color:#ecfdf5!important;font-weight:900;border-top:3px solid #10b981;border-bottom:3px solid #10b981;}
                .o_mbt_row_total{font-weight:700;background:#f8fafc;}
                .o_mbt_empty{text-align:center;color:#64748b;padding:18px!important;}
            </style>
            <script type="text/javascript">
                function o_mbt_toggle_scope(row, scopeKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_mbt_scope_open');
                    var rows = table.querySelectorAll('.o_mbt_scope_child_' + scopeKey);
                    for (var i = 0; i < rows.length; i++) {
                        if (isOpen) {
                            rows[i].classList.add('o_mbt_scope_child_open');
                        } else {
                            rows[i].classList.remove('o_mbt_scope_child_open');
                        }
                    }
                }
            </script>
            <div class="o_mbt_wrap">
                <input id="o_mbt_col_task_toggle" class="o_mbt_column_state" type="checkbox"/>
                <input id="o_mbt_col_project_toggle" class="o_mbt_column_state" type="checkbox"/>
                <div class="o_mbt_title">
                    <h2>%s</h2>
                    <div class="o_mbt_tools">
                        <span>%s | %s</span>
                        <details class="o_mbt_columns">
                            <summary>...</summary>
                            <div class="o_mbt_columns_menu">
                                <label for="o_mbt_col_task_toggle">Task</label>
                                <label for="o_mbt_col_project_toggle">Project</label>
                            </div>
                        </details>
                    </div>
                </div>
                <div class="o_mbt_scroll">
                    <table class="o_mbt_table">
                        %s
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>%s</th>
                                <th class="o_mbt_optional o_mbt_col_task">Task</th>
                                <th class="o_mbt_optional o_mbt_col_project">Project</th>
                                %s
                                <th class="o_mbt_amount">Total</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
        """.replace("o_mbt", pfx)
        party_label = party_column_label or _("Customer Name")
        return grid_shell % (
            html_escape(report_title),
            html_escape(period_label),
            html_escape(dict(self._fields["view_mode"].selection).get(self.view_mode, self.view_mode)),
            self._table_colgroup(pfx=pfx),
            html_escape(party_label),
            header_months,
            "".join(body_rows),
        )

    def _allocation_month_cells(self, values, css_class="o_mba_amount", balance=False):
        cells = []
        for value in values:
            if balance:
                if abs(value or 0.0) < 0.00001:
                    text = self._format_amount(0.0)
                    cls = "o_mba_nil"
                elif value > 0:
                    text = self._format_amount(value)
                    cls = "o_mba_extra"
                else:
                    text = "-%s" % self._format_amount(abs(value))
                    cls = "o_mba_deficit"
                cells.append("<td class='%s %s'>%s</td>" % (css_class, cls, html_escape(text)))
            else:
                cells.append("<td class='%s'>%s</td>" % (css_class, self._format_amount(value) if value else ""))
        return "".join(cells)

    def _allocation_row(self, serial, label, values, row_class="", url="", balance=False, group_key="", parent=False):
        label_html = html_escape(label)
        if url:
            label_html = "<a href='%s'>%s</a>" % (html_escape(url), label_html)
        attrs = ""
        final_class = row_class or ""
        if parent and group_key:
            final_class = "%s o_mba_parent" % final_class
            attrs = "onclick=\"o_mba_toggle_group(this, '%s')\"" % html_escape(group_key)
            label_html = "<span class='o_mba_fold_label'>%s</span>" % label_html
        elif group_key:
            final_class = "%s o_mba_child o_mba_child_%s" % (final_class, html_escape(group_key))
        total = sum(values)
        total_text = self._format_amount(total)
        total_class = ""
        if balance:
            if abs(total) < 0.00001:
                total_text = self._format_amount(0.0)
                total_class = "o_mba_nil"
            elif total > 0:
                total_text = self._format_amount(total)
                total_class = "o_mba_extra"
            else:
                total_text = "-%s" % self._format_amount(abs(total))
                total_class = "o_mba_deficit"
        return (
            "<tr class='%(row_class)s' %(attrs)s><td class='o_mba_sr'>%(serial)s</td>"
            "<td class='o_mba_label'>%(label)s</td>%(months)s"
            "<td class='o_mba_amount %(total_class)s'>%(total)s</td></tr>"
        ) % {
            "row_class": html_escape(final_class.strip()),
            "attrs": attrs,
            "serial": html_escape(str(serial or "")),
            "label": label_html,
            "months": self._allocation_month_cells(values, balance=balance),
            "total_class": total_class,
            "total": html_escape(total_text),
        }

    def _render_allocation_report_html(self):
        self.ensure_one()
        data = self._collect_allocation_report_data()
        months = data["months"]
        header_months = "".join("<th class='o_mba_amount'>%s</th>" % html_escape(month["label"]) for month in months)
        rows = [
            self._allocation_row("1", _("Monthly Expenses Allocated"), data["expense_allocated"], "o_mba_section", group_key="expense_alloc", parent=True),
        ]
        for index, group in enumerate(data["expense_groups"], start=1):
            group_key = "expense_alloc_%s" % index
            rows.append(self._allocation_row("", group["label"], group["months"], "o_mba_group o_mba_child o_mba_child_expense_alloc", group_key=group_key, parent=True))
            for item in group["children"]:
                rows.append(self._allocation_row("", item["label"], item["months"], "", item.get("url"), group_key=group_key))
        rows.append(self._allocation_row("", _("Unallocated Expenses"), data["unallocated_expenses"], "o_mba_section o_mba_unallocated", group_key="expense_unalloc", parent=True))
        for index, group in enumerate(data["unallocated_expense_groups"], start=1):
            group_key = "expense_unalloc_%s" % index
            rows.append(self._allocation_row("", group["label"], group["months"], "o_mba_group o_mba_child o_mba_child_expense_unalloc", group_key=group_key, parent=True))
            for item in group["children"]:
                rows.append(self._allocation_row("", item["label"], item["months"], "", item.get("url"), group_key=group_key))
        rows.append(self._allocation_row("", _("Total Expenses"), data["expense_total"], "o_mba_total"))
        rows.append(self._allocation_row("2", _("Monthly Income Allocated"), data["income_allocated"], "o_mba_section", group_key="income_alloc", parent=True))
        for index, group in enumerate(data["income_groups"], start=1):
            group_key = "income_alloc_%s" % index
            rows.append(self._allocation_row("", group["label"], group["months"], "o_mba_group o_mba_child o_mba_child_income_alloc", group_key=group_key, parent=True))
            for item in group["children"]:
                rows.append(self._allocation_row("", item["label"], item["months"], "", item.get("url"), group_key=group_key))
        rows.append(self._allocation_row("", _("Unallocated Income"), data["unallocated_income"], "o_mba_section o_mba_unallocated", group_key="income_unalloc", parent=True))
        for index, group in enumerate(data["unallocated_income_groups"], start=1):
            group_key = "income_unalloc_%s" % index
            rows.append(self._allocation_row("", group["label"], group["months"], "o_mba_group o_mba_child o_mba_child_income_unalloc", group_key=group_key, parent=True))
            for item in group["children"]:
                rows.append(self._allocation_row("", item["label"], item["months"], "", item.get("url"), group_key=group_key))
        rows.append(self._allocation_row("", _("Total Income"), data["income_total"], "o_mba_total"))
        rows.append(self._allocation_row("", _("Nil / Extra / Deficit"), data["balance"], "o_mba_balance", balance=True))
        period_label = "%s - %s" % (fields.Date.to_string(months[0]["start"]), fields.Date.to_string(months[-1]["end"]))
        return """
            <style>
                .o_mba_wrap{background:#f8fafc;border:1px solid #d7dde8;border-radius:8px;padding:14px;}
                .o_mba_title{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:10px;}
                .o_mba_title h2{font-size:20px;margin:0;color:#111827;}
                .o_mba_title span{color:#64748b;font-size:12px;}
                .o_mba_scroll{overflow:auto;border:1px solid #cbd5e1;border-radius:6px;background:#fff;}
                .o_mba_table{width:100%%;border-collapse:collapse;table-layout:fixed;min-width:1120px;font-size:12px;}
                .o_mba_table th{position:sticky;top:0;background:#1f2937;color:#fff;padding:8px;border:1px solid #374151;white-space:nowrap;}
                .o_mba_table td{padding:7px;border:1px solid #e2e8f0;vertical-align:middle;color:#111827;}
                .o_mba_sr{width:48px;text-align:center;color:#475569;}
                .o_mba_label{font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
                .o_mba_label a{color:#075985;text-decoration:none;}
                .o_mba_label a:hover{text-decoration:underline;}
                .o_mba_amount{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}
                .o_mba_parent{cursor:pointer;}
                .o_mba_fold_label:before{content:"+";display:inline-block;width:16px;margin-right:6px;font-weight:900;}
                .o_mba_parent.o_mba_open .o_mba_fold_label:before{content:"-";}
                .o_mba_section td{background:#fef3c7;color:#78350f;font-weight:900;}
                .o_mba_child{display:none;}
                .o_mba_child.o_mba_child_open{display:table-row;}
                .o_mba_child td{background:#fff;color:#111827;}
                .o_mba_child .o_mba_label{padding-left:24px;font-weight:600;}
                .o_mba_unallocated td{background:#e0f2fe;color:#075985;}
                .o_mba_total td{background:#e5e7eb;color:#111827;font-weight:900;}
                .o_mba_balance td{background:#064e3b;color:#ecfdf5;font-weight:900;}
                .o_mba_nil{color:#ecfdf5!important;}
                .o_mba_extra{color:#bbf7d0!important;}
                .o_mba_deficit{color:#fecaca!important;}
            </style>
            <script type="text/javascript">
                function o_mba_toggle_group(row, groupKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_mba_open');
                    var rows = table.querySelectorAll('.o_mba_child_' + groupKey);
                    for (var i = 0; i < rows.length; i++) {
                        if (isOpen) {
                            rows[i].classList.add('o_mba_child_open');
                        } else {
                            rows[i].classList.remove('o_mba_child_open');
                        }
                    }
                }
            </script>
            <div class="o_mba_wrap">
                <div class="o_mba_title">
                    <h2>%s</h2>
                    <span>%s | %s</span>
                </div>
                <div class="o_mba_scroll">
                    <table class="o_mba_table">
                        <colgroup>
                            <col style="width:48px;"/>
                            <col style="width:300px;"/>
                            %s
                            <col style="width:110px;"/>
                        </colgroup>
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>Description</th>
                                %s
                                <th class="o_mba_amount">Total</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
        """ % (
            html_escape(_("Monthly Allocations")),
            html_escape(period_label),
            html_escape(dict(self._fields["view_mode"].selection).get(self.view_mode, self.view_mode)),
            "".join("<col style='width:86px;'/>" for _index in range(12)),
            header_months,
            "".join(rows),
        )

    def action_apply(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self._report_title(),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_reset_period(self):
        self.ensure_one()
        self.write({
            "period_start": self._default_period_start(),
            "view_mode": "all",
            "lines_folded": True,
        })
        return self.action_apply()

    def action_fold_lines(self):
        self.ensure_one()
        self.lines_folded = True
        return self.action_apply()

    def action_unfold_lines(self):
        self.ensure_one()
        self.lines_folded = False
        return self.action_apply()

    def action_open_allocation_entries(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_income_expense_allocation_action").read()[0]
        action.update({
            "name": _("Allocate Income / Expenses"),
            "target": "current",
            "context": {
                "default_allocation_date": self.period_start,
            },
        })
        return action

    def action_create_expense_entry(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Expense"),
            "res_model": "erp.service.spt.line",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_service_date": self.period_start,
                "default_period_start": self.period_start,
                "default_period_end": self.period_start,
                "default_status": "open",
            },
        }

    def action_open_expense_entries(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Expense Entries"),
            "res_model": "erp.service.spt.line",
            "view_mode": "tree,form,pivot,graph",
            "domain": self._expense_line_domain(),
            "target": "current",
            "context": {
                "search_default_group_month": 1,
                "default_service_date": self.period_start,
                "default_period_start": self.period_start,
            },
        }

    def action_create_income_entry(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Income"),
            "res_model": "erp.service.contract.line",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_invoice_due_date": self.period_start,
                "default_esd_payment_date": self.period_start,
                "default_invoice_status": "open",
            },
        }

    def action_open_income_entries(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_contract_line_action").read()[0]
        action.update({
            "name": _("Income Entries"),
            "domain": self._contract_line_period_domain(),
            "target": "current",
            "context": {
                "default_invoice_due_date": self.period_start,
                "default_esd_payment_date": self.period_start,
            },
        })
        return action

    def action_export_table(self):
        self.ensure_one()
        months = self._month_slots()
        if self.unpaid_only and self.table_type == "contract":
            rows = self._collect_unpaid_rows()
        else:
            rows = self._collect_expense_rows() if self.table_type == "expense" else self._collect_rows()
        buffer = StringIO()
        writer = csv.writer(buffer)
        if self.table_type == "task":
            writer.writerow(["Sr.", "Scope", "Task Name", "Project"] + [month["label"] for month in months] + ["Total"])
        else:
            writer.writerow(["Sr.", "Scope", "Customer Name", "Task Name"] + [month["label"] for month in months] + ["Total"])

        current_scope = False
        scope_totals = self._empty_months()
        grand_totals = self._empty_months()
        serial = 1
        for row in rows:
            if current_scope and current_scope != row["scope"]:
                writer.writerow(["", "%s Sub Total" % current_scope, "", ""] + [self._format_amount(amount) for amount in scope_totals] + [self._format_amount(sum(scope_totals))])
                scope_totals = self._empty_months()
            current_scope = row["scope"]
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                grand_totals[index] += amount
            if self.table_type == "task":
                writer.writerow([serial, row["scope"], row["task"], row.get("project") or ""] + [self._format_amount(amount) if amount else "" for amount in row["months"]] + [self._format_amount(sum(row["months"]))])
            else:
                writer.writerow([serial, row["scope"], row["customer"], row["task"]] + [self._format_amount(amount) if amount else "" for amount in row["months"]] + [self._format_amount(sum(row["months"]))])
            for index, details in enumerate(row["details"]):
                for detail in details:
                    writer.writerow(["", "", "", "  %s" % detail["source"]] + [
                        self._format_amount(detail["amount"]) if month_index == index else ""
                        for month_index in range(12)
                    ] + [self._format_amount(detail["amount"])])
            serial += 1
        if current_scope:
            writer.writerow(["", "%s Sub Total" % current_scope, "", ""] + [self._format_amount(amount) for amount in scope_totals] + [self._format_amount(sum(scope_totals))])
        writer.writerow(["", "Grand Total", "", ""] + [self._format_amount(amount) for amount in grand_totals] + [self._format_amount(sum(grand_totals))])

        fname = "monthly_billing_table.csv"
        if self.table_type == "expense":
            fname = "monthly_expenses_table.csv"
        elif self.table_type == "allocation":
            fname = "monthly_allocations_table.csv"
        elif self.table_type == "unpaid_customer_invoice":
            fname = "monthly_unpaid_invoices_table.csv"
        elif self.table_type == "unpaid_vendor_invoice":
            fname = "monthly_unpaid_vendor_table.csv"
        elif self.unpaid_only:
            fname = "monthly_unpaid_amount_table.csv"
        attachment = self.env["ir.attachment"].create({
            "name": fname,
            "type": "binary",
            "datas": base64.b64encode(buffer.getvalue().encode("utf-8")),
            "mimetype": "text/csv",
            "res_model": self._name,
            "res_id": self.id,
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }

    @api.model
    def action_open_monthly_contract_table(self):
        wizard = self.create({"table_type": "contract", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_invoice_table(self):
        wizard = self.create({"table_type": "invoice", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_task_table(self):
        wizard = self.create({"table_type": "task", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_cpt_register_table(self):
        wizard = self.create({"table_type": "cpt_register", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_billing_table(self):
        """Legacy alias → Monthly Contract Table."""
        return self.action_open_monthly_contract_table()

    @api.model
    def action_open_monthly_unpaid_table(self):
        wizard = self.create({"table_type": "unpaid_customer_invoice", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_unpaid_vendor_table(self):
        wizard = self.create({"table_type": "unpaid_vendor_invoice", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_expenses_table(self):
        wizard = self.create({"table_type": "expense", "unpaid_only": False})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_allocations_table(self):
        wizard = self.create({"table_type": "allocation", "unpaid_only": False})
        return wizard.action_apply()
