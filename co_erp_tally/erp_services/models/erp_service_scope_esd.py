# -*- coding: utf-8 -*-
"""Scope and ESD payment date on CRM, sales, invoices, tasks, and CPT records."""

from odoo import api, fields, models


class ErpServiceScopeEsdMixin(models.AbstractModel):
    _name = "erp.service.scope.esd.mixin"
    _description = "Billing scope and ESD payment date"

    cpabooks_billing_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        index=True,
        tracking=True,
    )
    esd_payment_date = fields.Date(
        string="ESD Payment Date",
        index=True,
        tracking=True,
        help="Estimated payment date used for monthly billing tables.",
    )
    esd_amount = fields.Float(
        string="ESD Amount",
        tracking=True,
        help="When set, monthly billing tables use this amount instead of quotation, order, invoice, or CRM values.",
    )


class CrmLeadScopeEsd(models.Model):
    _inherit = "crm.lead"

    esd_payment_date = fields.Date(
        string="ESD Payment Date",
        tracking=True,
        help="Estimated payment date (defaults from expected closing / deadline).",
    )
    esd_amount = fields.Float(string="ESD Amount", tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("esd_payment_date"):
                vals["esd_payment_date"] = (
                    vals.get("date_closed")
                    or vals.get("date_deadline")
                    or fields.Date.context_today(self)
                )
        return super().create(vals_list)

    @api.model
    def _is_future_period(self, closing_date, reference_date=None):
        """True when closing date falls in a month after the reference month."""
        closing = fields.Date.to_date(closing_date)
        if not closing:
            return False
        reference_date = fields.Date.to_date(
            reference_date or fields.Date.context_today(self)
        )
        return (closing.year, closing.month) > (reference_date.year, reference_date.month)

    def _esd_from_closing_date(self):
        self.ensure_one()
        return self.date_closed or self.date_deadline

    def _reset_closing_dates(self, closing_date):
        """Bulk reset expected closing; skip ESD when date is in a future month."""
        closing_date = fields.Date.to_date(closing_date)
        today = fields.Date.context_today(self)
        skip_esd = self._is_future_period(closing_date, today)
        write_vals = {"date_deadline": closing_date}
        if not skip_esd:
            write_vals["esd_payment_date"] = closing_date
        ctx = {"crm_skip_esd_from_closing": True} if skip_esd else {}
        self.with_context(**ctx).write(write_vals)
        return True

    def action_open_reset_closing_date_wizard(self):
        return {
            "type": "ir.actions.act_window",
            "name": "Reset Closing Date",
            "res_model": "erp.service.crm.reset.closing.date.wizard",
            "view_mode": "form",
            "target": "new",
            "context": dict(self.env.context),
        }

    def write(self, vals):
        sync_esd = (
            "date_deadline" in vals
            and "esd_payment_date" not in vals
            and not self.env.context.get("crm_skip_esd_from_closing")
        )
        if sync_esd:
            vals = dict(vals)
            vals["esd_payment_date"] = vals["date_deadline"]
        result = super().write(vals)
        if "esd_payment_date" in vals or "esd_amount" in vals or "erp_service_scope_id" in vals:
            self._sync_esd_to_linked_documents()
        return result

    @api.onchange("date_deadline", "date_closed")
    def _onchange_crm_esd_defaults(self):
        closing = self._esd_from_closing_date()
        if closing:
            self.esd_payment_date = closing

    def _sync_esd_to_linked_documents(self):
        Sale = self.env.get("sale.order")
        Task = self.env.get("project.task")
        Contract = self.env.get("erp.service.contract")
        for lead in self:
            update_vals = {}
            if lead.esd_payment_date:
                update_vals["esd_payment_date"] = lead.esd_payment_date
            if lead.esd_amount:
                update_vals["esd_amount"] = lead.esd_amount
            if lead.erp_service_scope_id:
                update_vals["cpabooks_billing_scope_id"] = lead.erp_service_scope_id.id
            if Sale and update_vals and "opportunity_id" in Sale._fields:
                sale_vals = {k: v for k, v in update_vals.items() if k in Sale._fields}
                if sale_vals:
                    Sale.sudo().search([("opportunity_id", "=", lead.id)]).write(sale_vals)
            if Task and (lead.esd_payment_date or lead.esd_amount):
                task_domain = []
                if "crm_id" in Task._fields:
                    task_domain = [("crm_id", "=", lead.id)]
                elif "crm_lead_id" in Task._fields:
                    task_domain = [("crm_lead_id", "=", lead.id)]
                if task_domain:
                    task_vals = {}
                    if lead.esd_payment_date and "esd_payment_date" in Task._fields:
                        task_vals["esd_payment_date"] = lead.esd_payment_date
                    if lead.esd_amount and "esd_amount" in Task._fields:
                        task_vals["esd_amount"] = lead.esd_amount
                    if task_vals:
                        Task.sudo().search(task_domain).write(task_vals)
            if Contract:
                contract_vals = {}
                if lead.esd_payment_date and "esd_payment_date" in Contract._fields:
                    contract_vals["esd_payment_date"] = lead.esd_payment_date
                if lead.esd_amount and "esd_amount" in Contract._fields:
                    contract_vals["esd_amount"] = lead.esd_amount
                if lead.erp_service_scope_id and "contract_scope_id" in Contract._fields:
                    contract_vals["contract_scope_id"] = lead.erp_service_scope_id.id
                contracts = Contract.sudo().search([("crm_lead_id", "=", lead.id)])
                if contract_vals:
                    contracts.write(contract_vals)
                if lead.esd_payment_date or lead.esd_amount:
                    lines = contracts.mapped("billing_line_ids")
                    line_vals = {}
                    if lead.esd_payment_date and "esd_payment_date" in lines._fields:
                        line_vals["esd_payment_date"] = lead.esd_payment_date
                    if lead.esd_amount and "esd_amount" in lines._fields:
                        line_vals["esd_amount"] = lead.esd_amount
                    if line_vals:
                        lines.write(line_vals)
        return True

    @api.model
    def action_sync_existing_esd_to_linked_documents(self):
        leads = self.sudo().search([
            "|",
            ("esd_payment_date", "!=", False),
            ("erp_service_scope_id", "!=", False),
        ])
        leads._sync_esd_to_linked_documents()
        return True


class SaleOrderScopeEsd(models.Model):
    _inherit = "sale.order"

    cpabooks_billing_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        index=True,
    )
    esd_payment_date = fields.Date(string="ESD Payment Date", index=True)
    esd_amount = fields.Float(string="ESD Amount")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            lead = False
            if vals.get("opportunity_id"):
                lead = self.env["crm.lead"].browse(vals["opportunity_id"])
                if lead.exists():
                    vals.setdefault("cpabooks_billing_scope_id", lead.erp_service_scope_id.id or False)
            if not vals.get("esd_payment_date"):
                if lead and lead.esd_payment_date:
                    vals["esd_payment_date"] = lead.esd_payment_date
                elif vals.get("date_order"):
                    order_dt = vals.get("date_order")
                    vals["esd_payment_date"] = fields.Datetime.to_datetime(order_dt).date()
                else:
                    vals["esd_payment_date"] = fields.Date.context_today(self)
        return super().create(vals_list)

    def write(self, vals):
        result = super().write(vals)
        if "opportunity_id" in vals:
            for order in self.filtered("opportunity_id"):
                updates = {}
                if order.opportunity_id.esd_payment_date and not order.esd_payment_date:
                    updates["esd_payment_date"] = order.opportunity_id.esd_payment_date
                if order.opportunity_id.esd_amount and not order.esd_amount:
                    updates["esd_amount"] = order.opportunity_id.esd_amount
                if order.opportunity_id.erp_service_scope_id and not order.cpabooks_billing_scope_id:
                    updates["cpabooks_billing_scope_id"] = order.opportunity_id.erp_service_scope_id.id
                if updates:
                    order.write(updates)
        return result

    @api.onchange("date_order")
    def _onchange_sale_esd_date(self):
        if self.date_order and not self.esd_payment_date:
            self.esd_payment_date = fields.Datetime.context_timestamp(
                self, self.date_order
            ).date()

    @api.onchange("opportunity_id")
    def _onchange_sale_opportunity_esd_scope(self):
        if self.opportunity_id:
            if self.opportunity_id.esd_payment_date and not self.esd_payment_date:
                self.esd_payment_date = self.opportunity_id.esd_payment_date
            if self.opportunity_id.esd_amount and not self.esd_amount:
                self.esd_amount = self.opportunity_id.esd_amount
            if self.opportunity_id.erp_service_scope_id and not self.cpabooks_billing_scope_id:
                self.cpabooks_billing_scope_id = self.opportunity_id.erp_service_scope_id

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        if self.esd_payment_date:
            vals["esd_payment_date"] = self.esd_payment_date
        if self.esd_amount:
            vals["esd_amount"] = self.esd_amount
        if self.cpabooks_billing_scope_id:
            vals["cpabooks_billing_scope_id"] = self.cpabooks_billing_scope_id.id
        return vals


class AccountMoveScopeEsd(models.Model):
    _inherit = "account.move"

    cpabooks_billing_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        index=True,
    )
    esd_payment_date = fields.Date(string="ESD Payment Date", index=True)
    esd_amount = fields.Float(string="ESD Amount")

    def _default_esd_from_invoice_date(self, vals, move_type=None):
        if vals.get("esd_payment_date"):
            return vals
        inv_date = vals.get("invoice_date")
        move_type = move_type or vals.get("move_type")
        if inv_date and move_type in ("out_invoice", "out_refund", "in_invoice", "in_refund"):
            vals["esd_payment_date"] = inv_date
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("cpabooks_billing_scope_id") and vals.get("service_contract_line_id"):
                line = self.env["erp.service.contract.line"].browse(vals["service_contract_line_id"])
                if line.exists():
                    if line.contract_id.contract_scope_id:
                        vals["cpabooks_billing_scope_id"] = line.contract_id.contract_scope_id.id
                    if line.esd_payment_date:
                        vals["esd_payment_date"] = line.esd_payment_date
                    if line.esd_amount:
                        vals["esd_amount"] = line.esd_amount
            if not vals.get("cpabooks_billing_scope_id") and vals.get("service_contract_id"):
                contract = self.env["erp.service.contract"].browse(vals["service_contract_id"])
                if contract.esd_payment_date:
                    vals["esd_payment_date"] = contract.esd_payment_date
                if contract.esd_amount:
                    vals["esd_amount"] = contract.esd_amount
                if contract.contract_scope_id:
                    vals["cpabooks_billing_scope_id"] = contract.contract_scope_id.id
            vals = self._default_esd_from_invoice_date(vals)
            if not vals.get("esd_payment_date"):
                vals["esd_payment_date"] = vals.get("invoice_date") or fields.Date.context_today(self)
        return super().create(vals_list)

    def write(self, vals):
        if "invoice_date" in vals and "esd_payment_date" not in vals:
            vals = dict(vals)
            for move in self:
                if move.esd_payment_date:
                    continue
                inv_date = vals.get("invoice_date") or move.invoice_date
                if inv_date and move.move_type in ("out_invoice", "out_refund", "in_invoice", "in_refund"):
                    vals["esd_payment_date"] = inv_date
                    break
        return super().write(vals)

    def _scope_from_sale_order_origin(self, invoice_origin):
        if not invoice_origin or "sale.order" not in self.env:
            return self.env["erp.service.contract.scope"]
        order = self.env["sale.order"].search([("name", "=", invoice_origin)], limit=1)
        return order.cpabooks_billing_scope_id if order else self.env["erp.service.contract.scope"]

    def _scope_from_contract_line(self, line):
        if not line:
            return self.env["erp.service.contract.scope"]
        if line.contract_id.contract_scope_id:
            return line.contract_id.contract_scope_id
        return self.env["erp.service.contract.scope"]

    @api.onchange("invoice_origin", "service_contract_line_id", "service_contract_id")
    def _onchange_move_esd_scope(self):
        if self.service_contract_line_id:
            line = self.service_contract_line_id
            if line.esd_payment_date and not self.esd_payment_date:
                self.esd_payment_date = line.esd_payment_date
            if line.esd_amount and not self.esd_amount:
                self.esd_amount = line.esd_amount
            if not self.cpabooks_billing_scope_id:
                self.cpabooks_billing_scope_id = self._scope_from_contract_line(line)
        elif self.service_contract_id:
            if self.service_contract_id.esd_payment_date and not self.esd_payment_date:
                self.esd_payment_date = self.service_contract_id.esd_payment_date
            if self.service_contract_id.esd_amount and not self.esd_amount:
                self.esd_amount = self.service_contract_id.esd_amount
            if self.service_contract_id.contract_scope_id and not self.cpabooks_billing_scope_id:
                self.cpabooks_billing_scope_id = self.service_contract_id.contract_scope_id
        elif self.invoice_origin and not self.cpabooks_billing_scope_id:
            self.cpabooks_billing_scope_id = self._scope_from_sale_order_origin(self.invoice_origin)
        elif self.invoice_date and not self.esd_payment_date:
            self.esd_payment_date = self.invoice_date

    @api.model
    def action_sync_existing_invoice_esd_dates(self):
        # SQL avoids account.move.write(), which assigns sequences and
        # crashes when name is False (Odoo empty Char) via name.upper().
        self.env.cr.execute("""
            UPDATE account_move
               SET esd_payment_date = invoice_date
             WHERE move_type IN ('out_invoice', 'out_refund')
               AND esd_payment_date IS NULL
               AND invoice_date IS NOT NULL
        """)
        self.invalidate_cache(["esd_payment_date"])
        return True


class ProjectTaskScopeEsd(models.Model):
    _inherit = "project.task"

    esd_payment_date = fields.Date(string="ESD Payment Date", index=True)
    esd_amount = fields.Float(string="ESD Amount")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("esd_payment_date"):
                lead = False
                if vals.get("crm_id"):
                    lead = self.env["crm.lead"].browse(vals["crm_id"])
                elif vals.get("crm_lead_id"):
                    lead = self.env["crm.lead"].browse(vals["crm_lead_id"])
                if lead and lead.exists() and lead.esd_payment_date:
                    vals["esd_payment_date"] = lead.esd_payment_date
                    continue
                vals["esd_payment_date"] = (
                    vals.get("date_deadline")
                    or vals.get("planned_date_begin")
                    or fields.Date.context_today(self)
                )
        return super().create(vals_list)

    @api.onchange("date_deadline")
    def _onchange_task_esd_date(self):
        if self.date_deadline and not self.esd_payment_date:
            self.esd_payment_date = self.date_deadline


class ErpServiceContractScopeEsd(models.Model):
    _inherit = "erp.service.contract"

    esd_payment_date = fields.Date(string="ESD Payment Date", index=True, tracking=True)
    esd_amount = fields.Float(string="ESD Amount", tracking=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("esd_payment_date"):
                lead = self.env["crm.lead"].browse(vals["crm_lead_id"]) if vals.get("crm_lead_id") else False
                vals["esd_payment_date"] = (
                    lead.esd_payment_date
                    if lead and lead.exists() and lead.esd_payment_date
                    else vals.get("next_invoice_due")
                    or vals.get("contract_start_date")
                    or fields.Date.context_today(self)
                )
        return super().create(vals_list)


class ErpServiceContractLineScopeEsd(models.Model):
    _inherit = "erp.service.contract.line"

    esd_payment_date = fields.Date(string="ESD Payment Date", index=True)
    esd_amount = fields.Float(string="ESD Amount")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("esd_payment_date"):
                contract = self.env["erp.service.contract"].browse(vals["contract_id"]) if vals.get("contract_id") else False
                vals["esd_payment_date"] = (
                    vals.get("invoice_due_date")
                    or vals.get("period_start")
                    or (
                        contract.esd_payment_date
                        if contract and contract.exists() and contract.esd_payment_date
                        else False
                    )
                    or fields.Date.context_today(self)
                )
        return super().create(vals_list)

    def write(self, vals):
        if "invoice_due_date" in vals and "esd_payment_date" not in vals:
            vals = dict(vals)
            for line in self:
                if not line.esd_payment_date:
                    vals["esd_payment_date"] = vals.get("invoice_due_date") or fields.Date.context_today(self)
                    break
        return super().write(vals)

    @api.onchange("invoice_due_date")
    def _onchange_line_esd_date(self):
        if self.invoice_due_date and not self.esd_payment_date:
            self.esd_payment_date = self.invoice_due_date

    @api.model
    def action_sync_existing_contract_line_esd_dates(self):
        lines = self.sudo().search([
            ("esd_payment_date", "=", False),
            ("invoice_due_date", "!=", False),
        ])
        for line in lines:
            line.esd_payment_date = line.invoice_due_date
        return True
