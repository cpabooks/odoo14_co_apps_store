# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceSptContOrderPreviewLine(models.TransientModel):
    _name = "erp.service.spt.cont.order.preview.line"
    _description = "SPT Cont Order Preview Line"
    _order = "sequence, service_date, id"

    wizard_id = fields.Many2one(
        "erp.service.spt.cont.order.wizard",
        string="Parent",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(string="Sr.")
    expense_type_name = fields.Char(string="Expense Type")
    partner_name = fields.Char(string="Vendor / Payee")
    name = fields.Char(string="Service")
    item_id = fields.Many2one("erp.service.spt.item", string="Expense Item")
    service_date = fields.Date(string="Start Date")
    esd_payment_date = fields.Date(string="Due Date")
    period_start = fields.Date(string="Start Date")
    period_end = fields.Date(string="End Date")
    amount = fields.Monetary(string="Amount", currency_field="currency_id")
    currency_id = fields.Many2one(related="wizard_id.currency_id", readonly=True)
    frequency_label = fields.Char(string="Frequency")

    @api.onchange("service_date")
    def _onchange_spt_preview_service_date(self):
        spt = self.wizard_id.spt_id
        item = self.item_id or (spt.item_ids.filtered("active")[:1] if spt else self.env["erp.service.spt.item"])
        if not self.service_date:
            return
        self.period_start = self.service_date
        if not self.esd_payment_date:
            self.esd_payment_date = self.service_date
        frequency = (item.frequency if item else False) or (spt._spt_invoice_frequency() if spt else "monthly")
        cap = (spt.end_date if spt else False) or (self.wizard_id.date_to if self.wizard_id else False)
        if spt:
            self.period_end = spt._spt_period_end_for_start(self.service_date, frequency, cap=cap)
        else:
            self.period_end = self.service_date


class ErpServiceSptContOrderWizard(models.TransientModel):
    _name = "erp.service.spt.cont.order.wizard"
    _description = "Create L2-SPT Cont Orders"

    spt_id = fields.Many2one("erp.service.spt", string="SPT Register", required=True, readonly=True)
    currency_id = fields.Many2one(related="spt_id.currency_id", readonly=True)
    date_from = fields.Date(
        string="Start From",
        help="First new order date. Defaults to the day after the last created order.",
    )
    date_to = fields.Date(
        string="To",
        help="Create orders through this date. Defaults to the register end date.",
    )
    line_count = fields.Integer(string="Orders to Create", compute="_compute_line_count")
    preview_line_ids = fields.One2many(
        "erp.service.spt.cont.order.preview.line",
        "wizard_id",
        string="Preview Lines",
    )

    @api.depends("preview_line_ids")
    def _compute_line_count(self):
        for wizard in self:
            wizard.line_count = len(wizard.preview_line_ids)

    def _rebuild_preview_lines(self):
        self.ensure_one()
        spt = self.spt_id
        if not spt or not self.date_from or not self.date_to:
            self.preview_line_ids = [(5, 0, 0)]
            return
        preview_vals = spt._preview_spt_cont_order_line_vals_list(self.date_from, self.date_to)
        self.preview_line_ids = [(5, 0, 0)] + [(0, 0, vals) for vals in preview_vals]

    @api.onchange("date_from", "date_to", "spt_id")
    def _onchange_create_period(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            self.preview_line_ids = [(5, 0, 0)]
            return
        if self.spt_id:
            self._rebuild_preview_lines()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        spt = self.env["erp.service.spt"].browse(
            self.env.context.get("default_spt_id") or res.get("spt_id")
        ).exists()
        if spt:
            date_from, date_to = spt._spt_wizard_date_range()
            res["spt_id"] = spt.id
            res["date_from"] = date_from
            res["date_to"] = date_to
            if "preview_line_ids" in fields_list and not res.get("preview_line_ids"):
                preview_vals = spt._preview_spt_cont_order_line_vals_list(date_from, date_to)
                res["preview_line_ids"] = [(0, 0, vals) for vals in preview_vals]
        return res

    def action_create_cont_orders(self):
        self.ensure_one()
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise UserError(_("Start From cannot be after To."))
        if not self.preview_line_ids:
            return self.spt_id._action_open_spt_cont_order_list()
        for preview in self.preview_line_ids:
            if not preview.service_date:
                raise UserError(_("Set Start Date on each preview line before creating cont orders."))
            if not preview.amount:
                raise UserError(_("Set Amount on each preview line before creating cont orders."))
        lines = self.spt_id._create_spt_cont_orders_from_wizard_preview(self.preview_line_ids)
        return self.spt_id._action_open_spt_cont_order_list(lines)
