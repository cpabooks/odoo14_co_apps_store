# -*- coding: utf-8 -*-

from odoo import _, fields, models


class ErpServiceContractStatementLine(models.Model):
    _name = "erp.service.contract.statement.line"
    _description = "ERP Service Contractual Statement Line"
    _order = "sequence, contract_id, contract_order_line_id, id"

    group_id = fields.Many2one("erp.service.contract.group", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(string="Sr.", default=10)
    contract_id = fields.Many2one("erp.service.contract", string="Contract", index=True)
    contract_order_line_id = fields.Many2one("erp.service.contract.line", string="Contract Order", index=True)
    invoice_id = fields.Many2one("account.move", string="Invoice", index=True)

    selected = fields.Boolean(string="Select")
    contract_no = fields.Char(string="Cont. No.")
    contract_date = fields.Date(string="Cont. Date")
    contract_amount = fields.Monetary(string="Cont. Amount", currency_field="currency_id")
    customer_name = fields.Char(string="Customer Name")
    scope_name = fields.Char(string="Scope Name")
    contract_order_ref = fields.Char(string="Cont. Ord Ref.")
    contract_order_amount = fields.Monetary(string="Cont. Ord Amount", currency_field="currency_id")
    work_status = fields.Char(string="Work Status")
    invoice_date = fields.Date(string="Inv. Date")
    invoice_ref = fields.Char(string="Inv. Ref.")
    invoice_amount = fields.Monetary(string="Inv. Amount", currency_field="currency_id")
    payment_amount = fields.Monetary(string="Payment Amount", currency_field="currency_id")
    payment_date = fields.Date(string="Pmt Date")
    payment_ref = fields.Char(string="Payment Ref.")
    due_amount = fields.Monetary(string="Due Amount", currency_field="currency_id")
    aging_days = fields.Integer(string="Aging Days")
    remarks = fields.Text(string="Remarks")
    currency_id = fields.Many2one("res.currency", required=True, default=lambda self: self.env.company.currency_id)

    def _open_record_action(self, record, title):
        self.ensure_one()
        if not record:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": title,
            "res_model": record._name,
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_contract(self):
        self.ensure_one()
        return self._open_record_action(self.contract_id, _("Contract"))

    def action_open_contract_order(self):
        self.ensure_one()
        return self._open_record_action(self.contract_order_line_id, _("Contract Order"))

    def action_open_invoice(self):
        self.ensure_one()
        return self._open_record_action(self.invoice_id, _("Invoice"))

    def action_delete_line(self):
        self.unlink()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_create_invoice(self):
        self.ensure_one()
        if self.contract_order_line_id and not self.contract_order_line_id.invoice_id:
            self.contract_order_line_id.action_create_invoice()
            self.group_id.action_reset_contractual_statement_direct()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_register_payment(self):
        self.ensure_one()
        if self.contract_order_line_id and self.contract_order_line_id.invoice_id:
            self.contract_order_line_id.action_register_selected_payments()
            self.group_id.action_reset_contractual_statement_direct()
        return {"type": "ir.actions.client", "tag": "reload"}


class ErpServiceContractStatementResetWizard(models.TransientModel):
    _name = "erp.service.contract.statement.reset.wizard"
    _description = "Reset Contractual Statement Wizard"

    group_id = fields.Many2one("erp.service.contract.group", required=True)
    until_date = fields.Date(string="Include Orders Until Date", required=True, default=lambda self: fields.Date.context_today(self))

    def action_apply_reset(self):
        self.ensure_one()
        self.group_id.action_reset_contractual_statement_direct(until_date=self.until_date)
        return {"type": "ir.actions.act_window_close"}
