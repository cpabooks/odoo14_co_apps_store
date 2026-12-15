# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ErpServiceGlobalBillingWizard(models.TransientModel):
    _name = "erp.service.global.billing.wizard"
    _description = "CPT Global Billing"

    billing_scope = fields.Selection(
        [
            ("prior_period", "Prior Period"),
            ("current_month", "Current Month"),
            ("next_3_months", "Next 3 Months"),
            ("next_6_months", "Next 6 Months"),
            ("next_12_months", "Next 12 Months"),
            ("full_contract_period", "Full Contract Period"),
        ],
        string="Billing Scope",
        default="current_month",
        required=True,
    )
    contract_scope = fields.Selection(
        [
            ("active_only", "Active Contracts"),
            ("all", "All Contracts"),
        ],
        string="Contracts",
        default="active_only",
        required=True,
    )
    create_contract_orders = fields.Boolean(string="Generate Cont. Order", default=True)
    create_invoices = fields.Boolean(string="Generate Invoice", default=True)
    register_payments = fields.Boolean(string="Generate Payment", default=False)
    post_invoices = fields.Boolean(string="Post Invoices Before Payment", default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    custom_date_from = fields.Date(string="Billing From")
    custom_date_to = fields.Date(string="Billing To")
    summary_note = fields.Text(readonly=True)

    @api.onchange("register_payments")
    def _onchange_register_payments(self):
        if self.register_payments:
            self.create_invoices = True

    @api.model
    def _get_scope_dates(self, billing_scope, custom_date_from=False, custom_date_to=False):
        today = fields.Date.context_today(self)
        current_month_start = today.replace(day=1)
        if custom_date_from or custom_date_to:
            return (
                fields.Date.to_date(custom_date_from) if custom_date_from else False,
                fields.Date.to_date(custom_date_to) if custom_date_to else False,
            )
        if billing_scope == "prior_period":
            return False, current_month_start - relativedelta(days=1)
        if billing_scope == "current_month":
            return current_month_start, current_month_start + relativedelta(months=1, days=-1)
        if billing_scope == "next_3_months":
            return current_month_start, current_month_start + relativedelta(months=3, days=-1)
        if billing_scope == "next_6_months":
            return current_month_start, current_month_start + relativedelta(months=6, days=-1)
        if billing_scope == "next_12_months":
            return current_month_start, current_month_start + relativedelta(months=12, days=-1)
        return False, False

    @api.model
    def _contract_domain(self, wizard):
        domain = [("company_id", "=", wizard.company_id.id)]
        if wizard.contract_scope == "active_only":
            domain.extend([("active", "=", True), ("contract_status", "not in", ("inactive", "cancelled"))])
        return domain

    @api.model
    def _date_in_scope(self, target_date, billing_scope, scope_start, scope_end):
        if billing_scope == "full_contract_period":
            return True
        target_date = fields.Date.to_date(target_date) if target_date else False
        if not target_date:
            return False
        if scope_start and target_date < scope_start:
            return False
        if scope_end and target_date > scope_end:
            return False
        return True

    @api.model
    def _line_in_scope(self, line, billing_scope, scope_start, scope_end):
        due_date = fields.Date.to_date(line.invoice_due_date or line.period_start or line.period_end)
        return self._date_in_scope(due_date, billing_scope, scope_start, scope_end)

    @api.model
    def _ensure_billing_lines(self, contract, billing_scope, scope_start, scope_end):
        Line = self.env["erp.service.contract.line"].with_context(
            skip_billing_review_bucket_sync=True,
            skip_invoice_status_sync=True,
        )
        existing_keys = {
            (
                fields.Date.to_date(line.period_start) if line.period_start else False,
                fields.Date.to_date(line.period_end) if line.period_end else False,
            )
            for line in contract.billing_line_ids
        }
        create_vals = []
        periods = contract._prepare_schedule_periods()
        for sequence, (period_start, period_end) in enumerate(periods, start=1):
            period_key = (fields.Date.to_date(period_start), fields.Date.to_date(period_end))
            if period_key in existing_keys:
                continue
            line_vals = contract._prepare_schedule_line_vals(sequence, period_start, period_end)
            if not self._date_in_scope(line_vals.get("invoice_due_date") or period_start or period_end, billing_scope, scope_start, scope_end):
                continue
            create_vals.append(dict(line_vals, contract_id=contract.id))
        if create_vals:
            Line.create(create_vals)
        return len(create_vals)

    @api.constrains("custom_date_from", "custom_date_to")
    def _check_custom_dates(self):
        for wizard in self:
            if wizard.custom_date_from and wizard.custom_date_to and wizard.custom_date_to < wizard.custom_date_from:
                raise ValidationError(_("Billing To must be on or after Billing From."))

    def action_run_global_billing(self):
        self.ensure_one()
        Contract = self.env["erp.service.contract"].with_context(
            active_test=False,
            skip_erp_service_rollup=True,
            skip_profile_link_sync=True,
            skip_contract_group_sync=True,
        )
        contracts = Contract.search(self._contract_domain(self))
        scope_start, scope_end = self._get_scope_dates(self.billing_scope, self.custom_date_from, self.custom_date_to)
        order_count = 0
        invoice_count = 0
        payment_count = 0
        affected_lines = self.env["erp.service.contract.line"]

        for contract in contracts:
            if self.create_contract_orders:
                order_count += self._ensure_billing_lines(contract, self.billing_scope, scope_start, scope_end)
            target_lines = contract.billing_line_ids.filtered(lambda line: self._line_in_scope(line, self.billing_scope, scope_start, scope_end))
            uninvoiced_lines = target_lines.filtered(lambda line: not line.invoice_id and line.invoice_status in ("draft", "manual"))
            if self.create_invoices:
                created_invoices = uninvoiced_lines._create_invoices_batch()
                invoice_count += len(created_invoices)
            invoice_lines = target_lines.filtered(lambda line: line.invoice_id)
            affected_lines |= target_lines
            if self.register_payments:
                invoices = invoice_lines.mapped("invoice_id").filtered(lambda move: move.state != "cancel" and move.payment_state != "paid")
                if self.post_invoices:
                    draft_invoices = invoices.filtered(lambda move: move.state == "draft")
                    if draft_invoices and hasattr(draft_invoices, "action_post"):
                        draft_invoices.action_post()
                if invoices:
                    payments = invoices.action_auto_register_full_payment()
                    payment_count += len(payments)

        if affected_lines:
            affected_lines._sync_billing_review_bucket()
            affected_lines._sync_invoice_status_from_invoice()
        scope_label = ""
        if scope_start or scope_end:
            scope_label = _(" Scope: %s to %s.") % (
                fields.Date.to_string(scope_start) if scope_start else _("Beginning"),
                fields.Date.to_string(scope_end) if scope_end else _("Open"),
            )
        summary = _("Created %s contract order(s), %s invoice(s), and %s payment(s).") % (order_count, invoice_count, payment_count)
        summary += scope_label
        self.summary_note = summary
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("CPT - Global Billing"),
                "message": summary,
                "sticky": False,
                "type": "success",
            },
        }


class ErpServiceSptGlobalBillingWizard(models.TransientModel):
    _name = "erp.service.spt.global.billing.wizard"
    _description = "SPT Global Billing"

    billing_scope = fields.Selection(
        [
            ("prior_period", "Prior Period"),
            ("current_month", "Current Month"),
            ("next_3_months", "Next 3 Months"),
            ("next_6_months", "Next 6 Months"),
            ("next_12_months", "Next 12 Months"),
            ("full_register_period", "Full Register Period"),
        ],
        string="Billing Scope",
        default="current_month",
        required=True,
    )
    register_scope = fields.Selection(
        [
            ("active_only", "Active Registers"),
            ("all", "All Registers"),
        ],
        string="Registers",
        default="active_only",
        required=True,
    )
    create_orders = fields.Boolean(string="Generate SPT Orders", default=True)
    create_bills = fields.Boolean(string="Generate Bills", default=True)
    register_payments = fields.Boolean(string="Generate Payment", default=False)
    post_bills = fields.Boolean(string="Post Bills Before Payment", default=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    custom_date_from = fields.Date(string="Billing From")
    custom_date_to = fields.Date(string="Billing To")
    summary_note = fields.Text(readonly=True)

    @api.onchange("register_payments")
    def _onchange_register_payments(self):
        if self.register_payments:
            self.create_bills = True

    def action_run_global_billing(self):
        self.ensure_one()
        CptWizard = self.env["erp.service.global.billing.wizard"]
        scope_start, scope_end = CptWizard._get_scope_dates(
            self.billing_scope if self.billing_scope != "full_register_period" else "full_contract_period",
            self.custom_date_from,
            self.custom_date_to,
        )
        domain = [("company_id", "=", self.company_id.id)]
        if self.register_scope == "active_only":
            domain.append(("status", "in", ("draft", "active", "on_hold")))
        registers = self.env["erp.service.spt"].search(domain)
        order_count = 0
        bill_count = 0
        payment_count = 0
        Line = self.env["erp.service.spt.line"]
        for register in registers:
            if self.create_orders:
                created = register._generate_spt_cont_order_lines(scope_start, scope_end) if scope_start and scope_end else register._generate_spt_cont_order_lines()
                order_count += len(created)
            lines = Line.search([("spt_id", "=", register.id), ("register_active", "=", True)])
            if scope_start or scope_end:
                def _in_scope(line):
                    due = line.esd_payment_date or line.period_start or line.service_date
                    return CptWizard._date_in_scope(
                        due,
                        "full_contract_period" if self.billing_scope == "full_register_period" else self.billing_scope,
                        scope_start,
                        scope_end,
                    )
                lines = lines.filtered(_in_scope)
            if self.create_bills:
                for line in lines.filtered(lambda rec: not rec.bill_id):
                    if hasattr(line, "_create_spt_bill"):
                        bill = line._create_spt_bill()
                        if bill and not line.bill_id:
                            line.bill_id = bill.id
                        bill_count += 1
            if self.register_payments:
                bills = lines.mapped("bill_id").filtered(lambda move: move and move.state != "cancel" and move.payment_state != "paid")
                if self.post_bills:
                    drafts = bills.filtered(lambda move: move.state == "draft")
                    if drafts and hasattr(drafts, "action_post"):
                        drafts.action_post()
                for bill in bills:
                    if hasattr(bill, "action_auto_register_full_payment"):
                        pays = bill.action_auto_register_full_payment()
                        payment_count += len(pays or [])
        scope_label = ""
        if scope_start or scope_end:
            scope_label = _(" Scope: %s to %s.") % (
                fields.Date.to_string(scope_start) if scope_start else _("Beginning"),
                fields.Date.to_string(scope_end) if scope_end else _("Open"),
            )
        summary = _("Created %s SPT order(s), %s bill(s), and %s payment(s).") % (order_count, bill_count, payment_count)
        summary += scope_label
        self.summary_note = summary
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("SPT - Global Billing"),
                "message": summary,
                "sticky": False,
                "type": "success",
            },
        }
