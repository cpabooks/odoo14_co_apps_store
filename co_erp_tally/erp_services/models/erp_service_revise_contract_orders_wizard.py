# -*- coding: utf-8 -*-
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang


class ErpServiceReviseContractOrdersWizard(models.TransientModel):
    _name = "erp.service.revise.contract.orders.wizard"
    _description = "Revise Cont. Order Amount"

    contract_id = fields.Many2one(
        "erp.service.contract",
        string="CPT Cont. Register",
        required=True,
        ondelete="cascade",
    )
    currency_id = fields.Many2one(
        related="contract_id.currency_id",
        readonly=True,
    )
    amount = fields.Monetary(
        string="Revised Amount",
        currency_field="currency_id",
        required=True,
    )
    date_from = fields.Date(
        string="Revise From",
        required=True,
        help="First order date to change. Defaults to the first day of this month.",
    )
    date_to = fields.Date(
        string="Revise To",
        required=True,
        help="Last order date to change. Defaults to the last created order date.",
    )
    skip_invoiced = fields.Boolean(
        string="Skip invoiced orders",
        default=True,
    )
    line_count = fields.Integer(string="Orders to update", compute="_compute_preview")
    preview_html = fields.Html(string="Preview", compute="_compute_preview", sanitize=False)

    def _line_order_date(self, line):
        return (
            line.invoice_due_date
            or getattr(line, "esd_payment_date", False)
            or line.period_end
        )

    def _all_order_lines(self):
        self.ensure_one()
        if not self.contract_id:
            return self.env["erp.service.contract.line"]
        return self.contract_id.billing_line_ids

    def _target_lines(self):
        self.ensure_one()
        lines = self._all_order_lines()
        date_from = self.date_from
        date_to = self.date_to
        matched = self.env["erp.service.contract.line"]
        for line in lines:
            order_date = self._line_order_date(line)
            if not order_date:
                continue
            if date_from and order_date < date_from:
                continue
            if date_to and order_date > date_to:
                continue
            invoice = line.invoice_id if "invoice_id" in line._fields else False
            if self.skip_invoiced and invoice and invoice.state != "cancel":
                continue
            matched |= line
        return matched.sorted(lambda rec: (self._line_order_date(rec) or date.max, rec.id))

    @api.depends("contract_id", "amount", "date_from", "date_to", "skip_invoiced")
    def _compute_preview(self):
        for wizard in self:
            lines = wizard._target_lines() if wizard.contract_id else wizard.env["erp.service.contract.line"]
            wizard.line_count = len(lines)
            currency = wizard.currency_id or wizard.env.company.currency_id
            amount_s = formatLang(wizard.env, wizard.amount or 0.0, currency_obj=currency)
            if not lines:
                wizard.preview_html = _(
                    "No uninvoiced cont. orders in this date range."
                    if wizard.skip_invoiced
                    else "No cont. orders in this date range."
                )
                continue
            wizard.preview_html = _(
                "Apply <b>%s</b> to <b>%s</b> cont. order(s) from %s to %s. "
                "Invoiced orders stay unchanged."
            ) % (
                amount_s,
                len(lines),
                wizard.date_from or "—",
                wizard.date_to or "—",
            )

    @api.model
    def default_get(self, fields_list):
        defaults = super().default_get(fields_list)
        contract = self.env["erp.service.contract"]
        active_id = self.env.context.get("active_id")
        if self.env.context.get("active_model") == "erp.service.contract" and active_id:
            contract = contract.browse(active_id).exists()
        if not contract and defaults.get("contract_id"):
            contract = self.env["erp.service.contract"].browse(defaults["contract_id"]).exists()
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        defaults.setdefault("date_from", month_start)
        defaults.setdefault("skip_invoiced", True)
        if contract:
            defaults.setdefault("contract_id", contract.id)
            defaults.setdefault("amount", contract.contract_amount or 0.0)
            end_dates = []
            for line in contract.billing_line_ids:
                order_date = (
                    line.invoice_due_date
                    or getattr(line, "esd_payment_date", False)
                    or line.period_end
                )
                if order_date:
                    end_dates.append(order_date)
            defaults.setdefault("date_to", max(end_dates) if end_dates else month_start)
        return defaults

    def _sync_plan_amount(self, record, amount):
        if not record or "payment_plan_line_ids" not in record._fields:
            return
        lines = record.payment_plan_line_ids
        if not lines:
            return
        lines.write({"esd_amount": amount})

    def action_apply(self):
        self.ensure_one()
        amount = float(self.amount or 0.0)
        if amount <= 0:
            raise UserError(_("Enter the revised amount."))
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise UserError(_("Revise From cannot be after Revise To."))
        lines = self._target_lines()
        if not lines:
            raise UserError(_("No matching cont. orders to update."))
        lines.write({"amount": amount})
        for line in lines:
            self._sync_plan_amount(line, amount)
        contract = self.contract_id
        if "contract_amount" in contract._fields:
            contract.contract_amount = amount
        self._sync_plan_amount(contract, amount)
        return contract._action_reload_cpt_register_after_cont_orders()
