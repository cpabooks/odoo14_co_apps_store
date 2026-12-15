# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceContract(models.Model):
    _inherit = "erp.service.contract"

    crm_amount_line_ids = fields.One2many("erp.service.crm.amount.line", "contract_id", string="CRM Amount")
    forecast_line_ids = fields.One2many("erp.service.forecast.line", "contract_id", string="Estimation")

    def _prepare_amount_line_period(self, target_date=False):
        target_date = fields.Date.to_date(target_date) if target_date else fields.Date.context_today(self)
        period_start = target_date.replace(day=1)
        period_end = period_start + relativedelta(months=1, days=-1)
        return period_start, period_end, target_date

    def action_sync_crm_amount_lines(self):
        for contract in self:
            if not contract.crm_lead_id:
                raise UserError(_("Set the CRM Opportunity before importing CRM Amount lines."))
            lead = contract.crm_lead_id
            target_date = getattr(lead, "esd_payment_date", False) or getattr(lead, "date_deadline", False) or fields.Date.context_today(self)
            period_start, period_end, invoice_due_date = contract._prepare_amount_line_period(target_date)
            vals = {
                "name": lead.name or _("CRM Amount"),
                "sequence": 10,
                "period_start": period_start,
                "period_end": period_end,
                "invoice_due_date": invoice_due_date,
                "esd_payment_date": target_date,
                "invoice_frequency": contract.invoice_frequency or "one_time",
                "amount": getattr(lead, "expected_revenue", 0.0) or 0.0,
                "remarks": _("Imported from CRM opportunity"),
                "source_crm_lead_id": lead.id,
                "auto_from_crm": True,
            }
            existing_line = contract.crm_amount_line_ids.filtered(lambda line: line.auto_from_crm and line.source_crm_lead_id == lead)[:1]
            if existing_line:
                existing_line.write(vals)
            else:
                contract.write({"crm_amount_line_ids": [(0, 0, vals)]})
        return True

    def action_sync_forecast_lines(self):
        for contract in self:
            if not contract.crm_lead_id:
                raise UserError(_("Set the CRM Opportunity before importing Forecast lines."))
            lead = contract.crm_lead_id
            target_date = getattr(lead, "esd_payment_date", False) or getattr(lead, "date_deadline", False) or fields.Date.context_today(self)
            period_start, period_end, invoice_due_date = contract._prepare_amount_line_period(target_date)
            expected_revenue = getattr(lead, "expected_revenue", 0.0) or 0.0
            probability = (getattr(lead, "probability", 0.0) or 0.0) / 100.0
            vals = {
                "name": (lead.name and _("Forecast - %s") % lead.name) or _("Forecast"),
                "sequence": 10,
                "period_start": period_start,
                "period_end": period_end,
                "invoice_due_date": invoice_due_date,
                "esd_payment_date": target_date,
                "invoice_frequency": contract.invoice_frequency or "one_time",
                "amount": expected_revenue * probability,
                "remarks": _("Imported from CRM probability forecast"),
                "source_crm_lead_id": lead.id,
                "auto_from_crm": True,
            }
            existing_line = contract.forecast_line_ids.filtered(lambda line: line.auto_from_crm and line.source_crm_lead_id == lead)[:1]
            if existing_line:
                existing_line.write(vals)
            else:
                contract.write({"forecast_line_ids": [(0, 0, vals)]})
        return True


class ErpServiceContractLine(models.Model):
    _inherit = "erp.service.contract.line"

    crm_value = fields.Monetary(string="CRM Value", compute="_compute_related_bucket_amounts", store=True, currency_field="currency_id")
    forecast_value = fields.Monetary(string="Estimation", compute="_compute_related_bucket_amounts", store=True, currency_field="currency_id")

    def _amount_lines_same_bucket_total(self, amount_lines):
        self.ensure_one()
        due_date = self.esd_payment_date or self.invoice_due_date or self.period_start or self.period_end
        if not due_date:
            return 0.0
        bucket_name = self._get_billing_review_bucket_values(due_date).get("billing_review_bucket")
        total = 0.0
        for amount_line in amount_lines:
            if amount_line._get_review_bucket_name() == bucket_name:
                total += amount_line.amount or 0.0
        return total

    @api.depends(
        "invoice_due_date",
        "period_start",
        "period_end",
        "contract_id",
        "contract_id.crm_amount_line_ids.amount",
        "contract_id.crm_amount_line_ids.invoice_due_date",
        "contract_id.crm_amount_line_ids.period_start",
        "contract_id.crm_amount_line_ids.period_end",
        "contract_id.forecast_line_ids.amount",
        "contract_id.forecast_line_ids.invoice_due_date",
        "contract_id.forecast_line_ids.period_start",
        "contract_id.forecast_line_ids.period_end",
    )
    def _compute_related_bucket_amounts(self):
        for line in self:
            line.crm_value = line._amount_lines_same_bucket_total(line.contract_id.crm_amount_line_ids) if line.contract_id else 0.0
            line.forecast_value = line._amount_lines_same_bucket_total(line.contract_id.forecast_line_ids) if line.contract_id else 0.0


class ErpServiceAmountLineMixin(models.AbstractModel):
    _name = "erp.service.amount.line.mixin"
    _description = "ERP Service Amount Line Mixin"

    @api.model
    def _default_amount_line_date(self):
        return fields.Date.context_today(self)

    contract_id = fields.Many2one("erp.service.contract", required=True, ondelete="cascade")
    customer_group_id = fields.Many2one("res.partner.category", string="Customer Group", compute="_compute_contract_fields", store=True)
    partner_id = fields.Many2one("res.partner", string="Customer", compute="_compute_contract_fields", store=True)
    project_id = fields.Many2one("project.project", string="Project", compute="_compute_contract_fields", store=True)
    contract_name = fields.Char(string="Cont. No.", compute="_compute_contract_fields", store=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    period_label = fields.Char(compute="_compute_period_label", string="Period", store=True)
    period_start = fields.Date(required=True, default=_default_amount_line_date)
    period_end = fields.Date(required=True, default=_default_amount_line_date)
    invoice_due_date = fields.Date(required=True, default=_default_amount_line_date)
    esd_payment_date = fields.Date(string="ESD Payment Date", index=True)
    invoice_frequency = fields.Selection([("monthly", "Monthly"), ("quarterly", "Quarterly"), ("quarterly_4m", "Quarterly (4 months)"), ("half_yearly", "Half Yearly"), ("yearly", "Yearly"), ("one_time", "One Time")], required=True, default="one_time")
    invoice_frequency_label = fields.Char(compute="_compute_invoice_frequency_label", string="Cont. Per")
    amount = fields.Monetary(required=True, currency_field="currency_id")
    amount_per_year = fields.Monetary(compute="_compute_amount_per_year", string="Amount Per Year", currency_field="currency_id")
    currency_id = fields.Many2one(related="contract_id.currency_id", store=True)
    sale_order_id = fields.Many2one("sale.order", string="Order", copy=False)
    sale_order_state = fields.Selection(related="sale_order_id.state", string="Order State", readonly=True)
    remarks = fields.Char()
    source_crm_lead_id = fields.Many2one("crm.lead", string="CRM Opportunity", copy=False)
    auto_from_crm = fields.Boolean(copy=False)

    @api.model
    def _get_amount_line_period_bounds(self, invoice_due_date=False, invoice_frequency=False):
        due_date = fields.Date.to_date(invoice_due_date) if invoice_due_date else fields.Date.context_today(self)
        frequency = invoice_frequency or "one_time"
        period_start = due_date
        period_end = due_date
        if frequency == "monthly":
            period_start = due_date.replace(day=1)
            period_end = period_start + relativedelta(months=1, days=-1)
        elif frequency == "quarterly":
            quarter_start_month = ((due_date.month - 1) // 3) * 3 + 1
            period_start = due_date.replace(month=quarter_start_month, day=1)
            period_end = period_start + relativedelta(months=3, days=-1)
        elif frequency == "quarterly_4m":
            period_start = due_date
            period_end = period_start + relativedelta(months=4, days=-1)
        elif frequency == "half_yearly":
            half_start_month = 1 if due_date.month <= 6 else 7
            period_start = due_date.replace(month=half_start_month, day=1)
            period_end = period_start + relativedelta(months=6, days=-1)
        elif frequency == "yearly":
            period_start = due_date.replace(month=1, day=1)
            period_end = due_date.replace(month=12, day=31)
        return period_start, period_end, due_date

    @api.model
    def _prepare_amount_line_date_defaults(self, vals):
        values = dict(vals or {})
        invoice_due_date = values.get("invoice_due_date") or fields.Date.context_today(self)
        invoice_frequency = values.get("invoice_frequency") or "one_time"
        period_start, period_end, invoice_due_date = self._get_amount_line_period_bounds(invoice_due_date, invoice_frequency)
        values.setdefault("invoice_due_date", invoice_due_date)
        values.setdefault("esd_payment_date", invoice_due_date)
        values.setdefault("period_start", period_start)
        values.setdefault("period_end", period_end)
        return values

    @api.onchange("invoice_due_date", "invoice_frequency")
    def _onchange_amount_line_dates(self):
        for line in self:
            period_start, period_end, invoice_due_date = line._get_amount_line_period_bounds(line.invoice_due_date, line.invoice_frequency)
            line.invoice_due_date = invoice_due_date
            line.period_start = period_start
            line.period_end = period_end

    @api.depends("contract_id")
    def _compute_contract_fields(self):
        for line in self:
            line.customer_group_id = line.contract_id.customer_group_id
            line.partner_id = line.contract_id.customer_id
            line.project_id = line.contract_id.primary_project_id
            line.contract_name = line.contract_id.name

    @api.depends("sequence", "period_start", "period_end", "invoice_frequency")
    def _compute_period_label(self):
        labels = {
            "monthly": _("M%s"),
            "quarterly": _("Q%s"),
            "quarterly_4m": _("Q4M%s"),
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

    @api.depends("invoice_frequency")
    def _compute_invoice_frequency_label(self):
        labels = {
            "monthly": "Monthly",
            "quarterly": "Quarterly",
            "quarterly_4m": "Quarterly (4 months)",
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
            line.amount_per_year = (line.amount or 0.0) * multipliers.get(line.invoice_frequency, 1)

    def _get_review_bucket_name(self):
        self.ensure_one()
        helper = self.env["erp.service.contract.line"]
        values = helper._get_billing_review_bucket_values(self.esd_payment_date or self.invoice_due_date or self.period_start or self.period_end)
        return values.get("billing_review_bucket")

    def _get_sales_partner(self):
        self.ensure_one()
        partner = self.contract_id.customer_id or self.partner_id or self.project_id.partner_id
        return partner.commercial_partner_id or partner

    def _get_sales_product(self):
        product = self.env["product.product"].sudo().search([("sale_ok", "=", True)], limit=1)
        if not product:
            raise UserError(_("Create at least one saleable product before converting to order."))
        return product

    def _prepare_sale_order_line_vals(self, product):
        self.ensure_one()
        return [(0, 0, {
            "product_id": product.id,
            "name": "%s | %s | %s" % (
                self.contract_name or self.contract_id.name or _("CPT"),
                self.name or _("Estimation"),
                fields.Date.to_string(self.invoice_due_date or self.period_start or self.period_end),
            ),
            "product_uom_qty": 1.0,
            "price_unit": self.amount or 0.0,
        })]

    def action_convert_to_order(self):
        self.ensure_one()
        partner = self._get_sales_partner()
        if not partner:
            raise UserError(_("Set a Customer before converting this line to order."))
        if not self.sale_order_id:
            product = self._get_sales_product()
            order = self.env["sale.order"].sudo().create({
                "partner_id": partner.id,
                "origin": "%s | %s" % (self.contract_name or self.contract_id.name or _("CPT"), self.name or _("Estimation")),
                "client_order_ref": "%s-%s-%s" % (self._name.replace(".", "-"), self.id, self.contract_id.id),
                "opportunity_id": self.source_crm_lead_id.id or False,
                "esd_payment_date": self.esd_payment_date or self.invoice_due_date,
                "cpabooks_billing_scope_id": self.contract_id.contract_scope_id.id or False,
                "order_line": self._prepare_sale_order_line_vals(product),
            })
            self.write({"sale_order_id": order.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("Order"),
            "res_model": "sale.order",
            "res_id": self.sale_order_id.id,
            "view_mode": "form",
            "target": "current",
        }


class ErpServiceCrmAmountLine(models.Model):
    _name = "erp.service.crm.amount.line"
    _description = "ERP Service CRM Amount Line"
    _inherit = "erp.service.amount.line.mixin"
    _order = "contract_id, sequence, invoice_due_date"

    forecast_line_id = fields.Many2one("erp.service.forecast.line", string="Estimation", copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._prepare_amount_line_date_defaults(vals) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        vals = self._prepare_amount_line_date_defaults(vals) if any(field in vals for field in ("invoice_due_date", "invoice_frequency", "period_start", "period_end")) else vals
        return super().write(vals)

    def action_create_estimation_line(self):
        self.ensure_one()
        estimation_line = self.forecast_line_id
        vals = {
            "contract_id": self.contract_id.id,
            "sequence": self.sequence,
            "name": self.name or _("Estimation"),
            "period_start": self.period_start,
            "period_end": self.period_end,
            "invoice_due_date": self.invoice_due_date,
            "esd_payment_date": self.esd_payment_date,
            "invoice_frequency": self.invoice_frequency,
            "amount": self.amount,
            "remarks": self.remarks,
            "source_crm_lead_id": self.source_crm_lead_id.id,
            "auto_from_crm": self.auto_from_crm,
            "source_crm_amount_line_id": self.id,
        }
        if estimation_line:
            estimation_line.write(vals)
        else:
            estimation_line = self.env["erp.service.forecast.line"].create(vals)
            self.write({"forecast_line_id": estimation_line.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("Estimation"),
            "res_model": "erp.service.contract",
            "res_id": self.contract_id.id,
            "view_mode": "form",
            "target": "current",
        }


class ErpServiceForecastLine(models.Model):
    _name = "erp.service.forecast.line"
    _description = "ERP Service Estimation Line"
    _inherit = "erp.service.amount.line.mixin"
    _order = "contract_id, sequence, invoice_due_date"

    source_crm_amount_line_id = fields.Many2one("erp.service.crm.amount.line", string="CRM Amount", copy=False)

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._prepare_amount_line_date_defaults(vals) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        vals = self._prepare_amount_line_date_defaults(vals) if any(field in vals for field in ("invoice_due_date", "invoice_frequency", "period_start", "period_end")) else vals
        return super().write(vals)
