# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceCptContOrderPreviewLine(models.TransientModel):
    _name = "erp.service.cpt.cont.order.preview.line"
    _description = "CPT Cont Order Preview Line"
    _order = "sequence, invoice_due_date, id"

    wizard_id = fields.Many2one(
        "erp.service.cpt.cont.order.wizard",
        string="Parent",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(string="Sr.", default=1)
    customer_name = fields.Char(string="Customer")
    project_name = fields.Char(string="Project")
    name = fields.Char(string="Cont. Order")
    invoice_due_date = fields.Date(string="Est. Date")
    period_start = fields.Date(string="Period Start")
    period_end = fields.Date(string="Period End")
    amount = fields.Monetary(string="Amount", currency_field="currency_id")
    currency_id = fields.Many2one(related="wizard_id.currency_id", readonly=True)
    frequency_label = fields.Char(string="Frequency")

    @api.onchange("invoice_due_date")
    def _onchange_cpt_preview_invoice_due_date(self):
        contract = self.wizard_id.contract_id
        if contract and contract.invoice_frequency == "one_time" and self.invoice_due_date:
            self.period_start = self.invoice_due_date
            self.period_end = self.invoice_due_date


class ErpServiceCptContOrderWizard(models.TransientModel):
    _name = "erp.service.cpt.cont.order.wizard"
    _description = "Create L2-CPT Cont Orders"

    contract_id = fields.Many2one("erp.service.contract", string="CPT Register", required=True, readonly=True)
    currency_id = fields.Many2one(related="contract_id.currency_id", readonly=True)
    date_from = fields.Date(string="Period start", help="First cont. order period. Defaults to Cont. starting.")
    date_to = fields.Date(string="Period end", help="Last cont. order period. Defaults to Cont. ending.")
    invoice_frequency = fields.Selection(related="contract_id.invoice_frequency", string="Inv. Frequency", readonly=True)
    line_count = fields.Integer(string="Orders to Create", compute="_compute_line_count")
    preview_line_ids = fields.One2many(
        "erp.service.cpt.cont.order.preview.line",
        "wizard_id",
        string="Preview Lines",
    )

    @api.depends("preview_line_ids")
    def _compute_line_count(self):
        for wizard in self:
            wizard.line_count = len(wizard.preview_line_ids)

    def _rebuild_preview_lines(self):
        self.ensure_one()
        contract = self.contract_id
        if not contract or not self.date_from or not self.date_to:
            self.preview_line_ids = [(5, 0, 0)]
            return
        preview_vals = contract._preview_cpt_cont_order_line_vals_list(self.date_from, self.date_to)
        self.preview_line_ids = [(5, 0, 0)] + [(0, 0, vals) for vals in preview_vals]

    @api.onchange("date_from", "date_to", "contract_id")
    def _onchange_create_period(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            self.preview_line_ids = [(5, 0, 0)]
            return
        if self.contract_id:
            self._rebuild_preview_lines()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        contract = self.env["erp.service.contract"].browse(
            self.env.context.get("default_contract_id") or res.get("contract_id")
        ).exists()
        if contract:
            res["contract_id"] = contract.id
            res["date_from"] = contract.contract_start_date or contract.invoice_start_date
            res["date_to"] = contract.contract_expiry_date or contract.contract_due_date
            if "preview_line_ids" in fields_list and not res.get("preview_line_ids"):
                preview_vals = contract._preview_cpt_cont_order_line_vals_list(res.get("date_from"), res.get("date_to"))
                res["preview_line_ids"] = [(0, 0, vals) for vals in preview_vals]
        return res

    def action_create_cont_orders(self):
        self.ensure_one()
        if not self.preview_line_ids:
            raise UserError(_("No cont order lines to create. Check contract amount, dates, and frequency."))
        for preview in self.preview_line_ids:
            if not preview.invoice_due_date:
                raise UserError(_("Set Est. Date on each preview line before creating cont orders."))
            if not preview.amount:
                raise UserError(_("Set Amount on each preview line before creating cont orders."))
        lines = self.contract_id._create_cpt_cont_orders_from_wizard_preview(self.preview_line_ids)
        return self.contract_id._action_reload_cpt_register_after_cont_orders(lines)
