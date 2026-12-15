# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceClearContractOrdersWizard(models.TransientModel):
    _name = "erp.service.clear.contract.orders.wizard"
    _description = "Delete CPT Cont. Orders Including Invoices"

    contract_ids = fields.Many2many(
        "erp.service.contract",
        "erp_svc_clear_co_wiz_contract_rel",
        "wizard_id",
        "contract_id",
        string="CPT Cont. Register",
        required=True,
    )
    line_count = fields.Integer(string="Cont. order lines", compute="_compute_summary")
    invoice_count = fields.Integer(string="Invoices", compute="_compute_summary")
    payment_count = fields.Integer(string="Paid invoices", compute="_compute_summary")
    has_payments = fields.Boolean(compute="_compute_summary")
    warning_message = fields.Html(string="Notice", compute="_compute_summary", sanitize=False)

    @api.depends("contract_ids", "contract_ids.billing_line_ids", "contract_ids.billing_line_ids.invoice_id")
    def _compute_summary(self):
        for wizard in self:
            lines = wizard.contract_ids.mapped("billing_line_ids")
            invoices = lines.mapped("invoice_id").filtered(lambda move: move and move.state != "cancel")
            paid_invoices = invoices.filtered(
                lambda move: move.payment_state in ("paid", "partial", "in_payment")
                or (move.amount_total and (move.amount_total - (move.amount_residual or 0.0)) > 0.0)
            )
            wizard.line_count = len(lines)
            wizard.invoice_count = len(invoices)
            wizard.payment_count = len(paid_invoices)
            wizard.has_payments = bool(paid_invoices)
            parts = [
                _("This will delete <b>%s</b> cont. order line(s) from the selected register.") % len(lines),
            ]
            if invoices:
                parts.append(
                    _("Linked invoice(s) (<b>%s</b>) will also be removed.") % len(invoices)
                )
            if paid_invoices:
                parts.append(
                    _(
                        "<b>Payment recorded:</b> %s invoice(s) already have payment. "
                        "Payments and reconciliations will be reversed before deletion."
                    )
                    % len(paid_invoices)
                )
            parts.append(
                _("Income allocations, payment plan rows, and statement lines linked to these cont. orders will be removed.")
            )
            parts.append(
                _("<b>Do you want to proceed and delete cont. orders including invoices?</b>")
            )
            wizard.warning_message = "<br/><br/>".join(parts)

    def action_confirm(self):
        self.ensure_one()
        if not self.contract_ids:
            raise UserError(_("No CPT Cont. Register record selected."))
        self.contract_ids._clear_contract_orders_with_linked_documents()
        return {"type": "ir.actions.client", "tag": "reload"}
