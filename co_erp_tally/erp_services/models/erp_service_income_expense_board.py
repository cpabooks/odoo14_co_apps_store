# -*- coding: utf-8 -*-
from odoo import _, api, models
from odoo.exceptions import UserError


def _erp_since_last_month_move_context():
    return {
        "search_default_since_last_month": 1,
        "search_default_group_invoice_year": 1,
        "search_default_group_invoice_month": 2,
    }


def _erp_since_last_month_payment_context():
    return {
        "search_default_since_last_month": 1,
        "search_default_group_date_year": 1,
        "search_default_group_date_month": 2,
    }


class ErpServiceContractIncomeBoard(models.Model):
    _inherit = "erp.service.contract"

    @api.model
    def _erp_merge_action_context(self, action, extra):
        ctx = action.get("context") or {}
        if isinstance(ctx, str):
            ctx = {}
        action["context"] = dict(ctx, **extra)
        return action

    @api.model
    def _erp_attach_custom_list_views(self, action, tree_xmlid, search_xmlid, form_xmlid=None):
        tree_view = self.env.ref(tree_xmlid, raise_if_not_found=False)
        form_view = self.env.ref(form_xmlid, raise_if_not_found=False) if form_xmlid else False
        search_view = self.env.ref(search_xmlid, raise_if_not_found=False)
        if tree_view:
            action["views"] = [
                (tree_view.id, "tree"),
                (form_view.id if form_view else False, "form"),
            ]
            action["view_id"] = tree_view.id
        if search_view:
            action["search_view_id"] = [search_view.id, search_view.name]
        return action

    @api.model
    def action_open_cpt_invoices_menu(self):
        action = self.env.ref("account.action_move_out_invoice_type").sudo().read()[0]
        action["name"] = _("L3 CPT Invoice")
        action["domain"] = [
            ("move_type", "=", "out_invoice"),
            ("service_contract_id", "!=", False),
        ]
        self._erp_merge_action_context(action, _erp_since_last_month_move_context())
        return self._erp_attach_custom_list_views(
            action,
            "co_erp_tally.erp_service_cpt_invoice_tree_view",
            "co_erp_tally.erp_service_move_list_search_view",
            "account.view_move_form",
        )

    @api.model
    def action_open_cpt_receipts_menu(self):
        Move = self.env["account.move"].sudo()
        Payment = self.env["account.payment"].sudo()
        invoices = Move.search([
            ("move_type", "=", "out_invoice"),
            ("service_contract_id", "!=", False),
        ])
        payments = Payment.browse()
        if invoices and "reconciled_invoice_ids" in Payment._fields:
            payments = Payment.search([
                ("payment_type", "=", "inbound"),
                ("reconciled_invoice_ids", "in", invoices.ids),
            ])
        action = self.env.ref("account.action_account_payments").sudo().read()[0]
        action["name"] = _("L4 CPT Receipt")
        action["domain"] = [("id", "in", payments.ids)] if payments else [
            ("payment_type", "=", "inbound"),
            ("id", "=", 0),
        ]
        self._erp_merge_action_context(action, _erp_since_last_month_payment_context())
        return self._erp_attach_custom_list_views(
            action,
            "co_erp_tally.erp_service_cpt_receipt_tree_view",
            "co_erp_tally.erp_service_payment_list_search_view",
            "account.view_account_payment_form",
        )


class ErpServiceSptExpenseBoard(models.Model):
    _inherit = "erp.service.spt"

    @api.model
    def action_open_spt_bills_menu(self):
        action = self.env.ref("account.action_move_in_invoice_type").sudo().read()[0]
        action["name"] = _("L3 SPT Bills")
        action["domain"] = [
            ("move_type", "=", "in_invoice"),
            ("service_spt_id", "!=", False),
        ]
        self.env["erp.service.contract"]._erp_merge_action_context(action, _erp_since_last_month_move_context())
        return self.env["erp.service.contract"]._erp_attach_custom_list_views(
            action,
            "co_erp_tally.erp_service_spt_bill_tree_view",
            "co_erp_tally.erp_service_move_list_search_view",
            "account.view_move_form",
        )

    @api.model
    def action_open_spt_payments_menu(self):
        Move = self.env["account.move"].sudo()
        Payment = self.env["account.payment"].sudo()
        bills = Move.search([
            ("move_type", "=", "in_invoice"),
            ("service_spt_id", "!=", False),
        ])
        payments = Payment.browse()
        if bills and "reconciled_bill_ids" in Payment._fields:
            payments = Payment.search([
                ("payment_type", "=", "outbound"),
                ("reconciled_bill_ids", "in", bills.ids),
            ])
        elif bills and "reconciled_invoice_ids" in Payment._fields:
            payments = Payment.search([
                ("payment_type", "=", "outbound"),
                ("reconciled_invoice_ids", "in", bills.ids),
            ])
        action = self.env.ref("account.action_account_payments_payable").sudo().read()[0]
        action["name"] = _("L4 SPT Payments")
        action["domain"] = [("id", "in", payments.ids)] if payments else [
            ("payment_type", "=", "outbound"),
            ("id", "=", 0),
        ]
        self.env["erp.service.contract"]._erp_merge_action_context(action, _erp_since_last_month_payment_context())
        return self.env["erp.service.contract"]._erp_attach_custom_list_views(
            action,
            "co_erp_tally.erp_service_spt_payment_tree_view",
            "co_erp_tally.erp_service_payment_list_search_view",
            "account.view_account_payment_form",
        )

    def action_open_bills(self):
        self.ensure_one()
        action = self.env.ref("account.action_move_in_invoice_type").read()[0]
        action["name"] = _("SPT Bills")
        action["domain"] = [
            ("move_type", "=", "in_invoice"),
            ("service_spt_id", "=", self.id),
        ]
        action["context"] = {
            "default_move_type": "in_invoice",
            "default_partner_id": self.partner_id.id if self.partner_id else False,
            "default_service_spt_id": self.id,
            "default_invoice_origin": self.name,
        }
        return action

    def action_create_bill(self):
        self.ensure_one()
        pending = self.service_line_ids.filtered(
            lambda line: line.status != "cancelled" and not line.bill_id
        ).sorted("service_date")
        if pending:
            return pending[0].action_create_bill()
        line = self.service_line_ids.filtered(lambda line: line.status != "cancelled")[:1]
        if line and line.bill_id:
            return line.action_view_bill()
        if not self.partner_id:
            raise UserError(_("Set vendor / payee on the SPT register before creating a bill."))
        if not self.service_line_ids:
            self._generate_spt_cont_order_lines()
            pending = self.service_line_ids.filtered(
                lambda rec: rec.status != "cancelled" and not rec.bill_id
            ).sorted("service_date")
            if pending:
                return pending[0].action_create_bill()
        raise UserError(_("Generate SPT cont order lines before creating a bill."))

    def action_create_payment(self):
        self.ensure_one()
        bills = self.env["account.move"].search([
            ("service_spt_id", "=", self.id),
            ("move_type", "=", "in_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "!=", "paid"),
        ], order="invoice_date asc, id asc", limit=1)
        if not bills:
            raise UserError(_("Create and post an SPT bill before registering payment."))
        bill = bills[0]
        if hasattr(bill, "action_register_payment"):
            return bill.action_register_payment()
        action = self.env.ref("account.action_account_payments_payable").read()[0]
        action["views"] = [(False, "form")]
        action["view_mode"] = "form"
        action["context"] = {
            "default_payment_type": "outbound",
            "default_partner_id": bill.partner_id.id,
            "default_amount": bill.amount_residual,
        }
        return action
