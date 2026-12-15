# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from dateutil.relativedelta import relativedelta

class ErpServiceCreatePendingOrdersWizard(models.TransientModel):
    _name = "erp.service.create.pending.orders.wizard"
    _description = "Create Pending Orders Wizard"

    is_single_line_mode = fields.Boolean(string="Single Line Mode")
    contract_id = fields.Many2one("erp.service.contract", string="Contract")
    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope")
    start_date = fields.Date(string="Start Date")
    amount = fields.Float(string="Amount")
    repeat_count = fields.Integer(string="Repeat Months", default=1)
    
    partner_id = fields.Many2one("res.partner", string="Customer")
    project_id = fields.Many2one("project.project", string="Project")
    period_start = fields.Date(string="Period Start", required=True)
    date_until = fields.Date(string="Create Orders Until")
    
    line_ids = fields.One2many(
        "erp.service.create.pending.orders.wizard.line",
        "wizard_id",
        string="Pending Lines to Create"
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        is_single_line_mode = self.env.context.get("default_is_single_line_mode", False)
        res["is_single_line_mode"] = is_single_line_mode

        period_start = self.env.context.get("default_period_start")
        if not period_start:
            period_start = (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)
        res["period_start"] = period_start

        period_start_date = fields.Date.to_date(period_start)
        res["date_until"] = period_start_date.replace(month=12, day=31)

        if is_single_line_mode:
            contract_id = self.env.context.get("default_contract_id")
            start_date_str = self.env.context.get("default_start_date")
            amount = self.env.context.get("default_amount")
            repeat_count = self.env.context.get("default_repeat_count", 1)
            context_scope_id = self.env.context.get("default_contract_scope_id")
            context_scope_name = (self.env.context.get("default_scope_name") or "").strip()
            
            res["contract_id"] = contract_id
            if start_date_str:
                res["start_date"] = fields.Date.from_string(start_date_str)
            res["amount"] = amount
            res["repeat_count"] = repeat_count
            res["line_ids"] = []
            
            if contract_id:
                contract = self.env["erp.service.contract"].browse(contract_id).exists()
                if contract:
                    res["partner_id"] = contract.customer_id.id
                    res["project_id"] = contract.source_project_id.id or contract.primary_project_id.id
                    scope_id = context_scope_id or False
                    if not scope_id and context_scope_name:
                        scope = self.env["erp.service.contract.scope"].sudo().search(
                            [("name", "=", context_scope_name)], limit=1
                        )
                        if not scope:
                            # Strip optional numeric prefix (e.g. "1_CT Filing").
                            parts = context_scope_name.split("_", 1)
                            if len(parts) == 2 and parts[0].isdigit() and parts[1].strip():
                                scope = self.env["erp.service.contract.scope"].sudo().search(
                                    [("name", "=", parts[1].strip())], limit=1
                                )
                        if scope:
                            scope_id = scope.id
                    if not scope_id and contract.contract_scope_id:
                        scope_id = contract.contract_scope_id.id
                    res["contract_scope_id"] = scope_id
            elif context_scope_id:
                res["contract_scope_id"] = context_scope_id
        else:
            prefilled = self.env.context.get("prefilled_lines")
            lines_vals = []
            if prefilled:
                for item in prefilled:
                    contract = self.env["erp.service.contract"].browse(item["contract_id"]).exists()
                    if contract:
                        lines_vals.append((0, 0, {
                            "contract_id": contract.id,
                            "contract_scope_id": contract.contract_scope_id.id,
                            "partner_id": contract.customer_id.id,
                            "project_id": contract.source_project_id.id or contract.primary_project_id.id,
                            "date": fields.Date.from_string(item["date"]),
                            "amount": item["amount"],
                            "selected": True,
                        }))
            else:
                months = self._month_slots(period_start, res["date_until"])
                date_start = months[0]["start"]
                date_end = months[-1]["end"]
                contracts = self.env["erp.service.contract"].search([
                    ("contract_start_date", "!=", False),
                    "|",
                    ("contract_expiry_date", "=", False),
                    ("contract_expiry_date", ">=", date_start),
                ])
                existing_lines = self.env["erp.service.contract.line"].search([
                    ("contract_id", "in", contracts.ids),
                    ("invoice_due_date", ">=", date_start),
                    ("invoice_due_date", "<=", date_end),
                ])
                from collections import defaultdict
                lines_by_contract = defaultdict(list)
                for l in existing_lines:
                    lines_by_contract[l.contract_id.id].append(l)

                for contract in contracts:
                    contract_lines_list = lines_by_contract[contract.id]
                    frequency = contract.invoice_frequency
                    if not frequency and contract.billing_line_ids:
                        freqs = contract.billing_line_ids.filtered(lambda l: l.invoice_frequency).mapped('invoice_frequency')
                        if freqs:
                            frequency = freqs[-1]
                    frequency = frequency or "monthly"
                    interval = {
                        "monthly": 1,
                        "quarterly": 3,
                        "quarterly_4m": 4,
                        "half_yearly": 6,
                        "yearly": 12,
                    }.get(frequency, 1)
                    start_date = contract.contract_start_date

                    for month in months:
                        month_start = month["start"]
                        if contract.contract_start_date and month_start < contract.contract_start_date.replace(day=1):
                            continue
                        if contract.contract_expiry_date and month_start > contract.contract_expiry_date.replace(day=1):
                            continue

                        r = relativedelta(month_start, start_date.replace(day=1))
                        diff_months = r.years * 12 + r.months
                        if diff_months % interval != 0:
                            continue

                        has_line = any(month_start <= line.invoice_due_date <= month["end"] for line in contract_lines_list)
                        if not has_line:
                            amt = contract.monthly_amount or contract.invoice_value or contract.contract_amount or 0.0
                            lines_vals.append((0, 0, {
                                "contract_id": contract.id,
                                "contract_scope_id": contract.contract_scope_id.id,
                                "partner_id": contract.customer_id.id,
                                "project_id": contract.source_project_id.id or contract.primary_project_id.id,
                                "date": month_start,
                                "amount": amt,
                                "selected": True,
                            }))
            res["line_ids"] = lines_vals
        return res

    @api.onchange("contract_id")
    def _onchange_contract_id_fill_scope(self):
        """Keep Scope in sync with contract / row when Contract is set."""
        if not self.contract_id:
            return
        if not self.contract_scope_id and self.contract_id.contract_scope_id:
            self.contract_scope_id = self.contract_id.contract_scope_id
        if not self.partner_id and self.contract_id.customer_id:
            self.partner_id = self.contract_id.customer_id
        if not self.project_id:
            self.project_id = self.contract_id.source_project_id or self.contract_id.primary_project_id

    def _month_slots(self, period_start, date_until=None):
        start = fields.Date.to_date(period_start)
        start = start.replace(day=1)
        if date_until:
            until = fields.Date.to_date(date_until)
            r = relativedelta(until, start)
            num_months = (r.years * 12) + r.months + 1
            if num_months <= 0:
                num_months = 1
            num_months = min(num_months, 36)
        else:
            num_months = 12
        return [
            {
                "start": start + relativedelta(months=index),
                "end": start + relativedelta(months=index + 1, days=-1),
            }
            for index in range(num_months)
        ]

    @api.onchange("partner_id", "project_id", "period_start", "date_until")
    def _onchange_filters(self):
        if self.is_single_line_mode:
            return
        period_start = self.period_start or (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)
        months = self._month_slots(period_start, self.date_until)
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        
        domain = [
            ("contract_start_date", "!=", False),
            "|",
            ("contract_expiry_date", "=", False),
            ("contract_expiry_date", ">=", date_start),
        ]
        if self.partner_id:
            domain.append(("customer_id", "=", self.partner_id.id))
        if self.project_id:
            domain.append("|")
            domain.append(("source_project_id", "=", self.project_id.id))
            domain.append(("project_ids", "in", self.project_id.id))
            
        contracts = self.env["erp.service.contract"].search(domain)
        existing_lines = self.env["erp.service.contract.line"].search([
            ("contract_id", "in", contracts.ids),
            ("invoice_due_date", ">=", date_start),
            ("invoice_due_date", "<=", date_end),
        ])
        from collections import defaultdict
        lines_by_contract = defaultdict(list)
        for l in existing_lines:
            lines_by_contract[l.contract_id.id].append(l)

        lines_vals = []
        for contract in contracts:
            contract_lines_list = lines_by_contract[contract.id]
            frequency = contract.invoice_frequency
            if not frequency and contract.billing_line_ids:
                freqs = contract.billing_line_ids.filtered(lambda l: l.invoice_frequency).mapped('invoice_frequency')
                if freqs:
                    frequency = freqs[-1]
            frequency = frequency or "monthly"
            interval = {
                "monthly": 1,
                "quarterly": 3,
                "quarterly_4m": 4,
                "half_yearly": 6,
                "yearly": 12,
            }.get(frequency, 1)
            start_date = contract.contract_start_date

            for month in months:
                month_start = month["start"]
                if contract.contract_start_date and month_start < contract.contract_start_date.replace(day=1):
                    continue
                if contract.contract_expiry_date and month_start > contract.contract_expiry_date.replace(day=1):
                    continue
                
                r = relativedelta(month_start, start_date.replace(day=1))
                diff_months = r.years * 12 + r.months
                if diff_months % interval != 0:
                    continue

                has_line = any(month_start <= line.invoice_due_date <= month["end"] for line in contract_lines_list)
                if not has_line:
                    amt = contract.monthly_amount or contract.invoice_value or contract.contract_amount or 0.0
                    lines_vals.append((0, 0, {
                        "contract_id": contract.id,
                        "contract_scope_id": contract.contract_scope_id.id,
                        "partner_id": contract.customer_id.id,
                        "project_id": contract.source_project_id.id or contract.primary_project_id.id,
                        "date": month_start,
                        "amount": amt,
                        "selected": True,
                    }))
        self.line_ids = [(5, 0, 0)] + lines_vals

    def action_create_pending_orders(self):
        self.ensure_one()
        Line = self.env["erp.service.contract.line"]
        created_count = 0
        
        if self.is_single_line_mode:
            if not self.contract_id or not self.start_date or self.amount <= 0 or self.repeat_count <= 0:
                return {"type": "ir.actions.act_window_close"}
            frequency = self.contract_id.invoice_frequency
            if not frequency and self.contract_id.billing_line_ids:
                freqs = self.contract_id.billing_line_ids.filtered(lambda l: l.invoice_frequency).mapped('invoice_frequency')
                if freqs:
                    frequency = freqs[-1]
            frequency = frequency or "monthly"
            interval = {
                "monthly": 1,
                "quarterly": 3,
                "quarterly_4m": 4,
                "half_yearly": 6,
                "yearly": 12,
            }.get(frequency, 1)

            start_date = self.start_date
            for index in range(self.repeat_count):
                due_date = start_date + relativedelta(months=index * interval)
                period_start = due_date.replace(day=1)
                period_end = period_start + relativedelta(months=interval, days=-1)
                
                vals = {
                    "contract_id": self.contract_id.id,
                    "contract_scope_id": self.contract_scope_id.id,
                    "amount": self.amount,
                    "invoice_due_date": due_date,
                    "period_start": period_start,
                    "period_end": period_end,
                    "invoice_frequency": frequency,
                    "invoice_status": "draft",
                }
                Line.create(vals)
                created_count += 1
        else:
            for line in self.line_ids.filtered(lambda l: l.selected and l.amount > 0):
                frequency = line.contract_id.invoice_frequency or "monthly"
                interval = {
                    "monthly": 1,
                    "quarterly": 3,
                    "quarterly_4m": 4,
                    "half_yearly": 6,
                    "yearly": 12,
                }.get(frequency, 1)
                due_date = line.date
                period_start = due_date.replace(day=1)
                period_end = period_start + relativedelta(months=interval, days=-1)
                
                vals = {
                    "contract_id": line.contract_id.id,
                    "contract_scope_id": line.contract_scope_id.id,
                    "amount": line.amount,
                    "invoice_due_date": due_date,
                    "period_start": period_start,
                    "period_end": period_end,
                    "invoice_frequency": frequency,
                    "invoice_status": "draft",
                }
                Line.create(vals)
                created_count += 1
            
        # Close dialog only — parent L1 Master reloads softly and restores fold/scroll.
        return {"type": "ir.actions.act_window_close"}


class ErpServiceCreatePendingOrdersWizardLine(models.TransientModel):
    _name = "erp.service.create.pending.orders.wizard.line"
    _description = "Create Pending Orders Wizard Line"

    wizard_id = fields.Many2one("erp.service.create.pending.orders.wizard", ondelete="cascade")
    contract_id = fields.Many2one("erp.service.contract", string="Contract", required=True)
    contract_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope")
    partner_id = fields.Many2one("res.partner", string="Customer")
    project_id = fields.Many2one("project.project", string="Project")
    date = fields.Date(string="Due Date", required=True)
    amount = fields.Float(string="Amount", required=True)
    selected = fields.Boolean(string="Create?", default=True)
