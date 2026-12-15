# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceUpdatePaymentWizard(models.TransientModel):
    _name = "erp.service.update.payment.wizard"
    _description = "Update Payment"

    document_side = fields.Selection(
        [("spt", "SPT"), ("cpt", "CPT")],
        required=True,
        default="spt",
    )
    scope_title = fields.Char(compute="_compute_scope_title")
    partner_scope = fields.Selection(
        [("all", "All"), ("partner", "Select partner")],
        string="Partner",
        default="all",
        required=True,
    )
    partner_id = fields.Many2one("res.partner", string="Partner")
    date_from = fields.Date(string="Period From", required=True)
    date_to = fields.Date(string="Period To", required=True)
    summary_note = fields.Text(readonly=True)

    @api.depends("document_side")
    def _compute_scope_title(self):
        for wiz in self:
            wiz.scope_title = _("Pay to") if wiz.document_side == "spt" else _("Receive from")

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        today = fields.Date.context_today(self)
        vals.setdefault("document_side", self.env.context.get("default_document_side") or "spt")
        vals.setdefault("partner_scope", "all")
        vals.setdefault("date_from", today.replace(day=1))
        vals.setdefault("date_to", today.replace(day=1) + relativedelta(months=1, days=-1))
        return vals

    def _invoice_date(self, move):
        return move.invoice_date or move.invoice_date_due or fields.Date.context_today(self)

    def _pick_journal(self, inbound=True):
        journals = self.env["account.journal"].search(
            [("type", "in", ("bank", "cash")), ("company_id", "=", self.env.company.id)],
            order="type, id",
        )
        attr = "inbound_payment_method_ids" if inbound else "outbound_payment_method_ids"
        for journal in journals:
            if journal[attr]:
                return journal
        return journals[:1]

    def _register_move_payment(self, move, pay_date, inbound=True):
        if move.state == "draft" and hasattr(move, "action_post"):
            move.action_post()
        if (move.payment_state or "") in ("paid", "in_payment") or move.amount_residual <= 0.0001:
            return self.env["account.payment"]
        journal = self._pick_journal(inbound=inbound)
        if not journal:
            raise UserError(_("No Bank/Cash journal found to register the payment."))
        methods = journal.inbound_payment_method_ids if inbound else journal.outbound_payment_method_ids
        method = methods[:1]
        if not method:
            raise UserError(_("Journal %s has no payment method for this document.") % journal.display_name)
        residual = float(move.amount_residual or 0.0)
        Reg = self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=move.ids,
            active_id=move.id,
            skip_vat_report_sync=True,
            skip_fta_sync=True,
        )
        vals = {
            "journal_id": journal.id,
            "payment_method_id": method.id,
            "amount": residual,
            "payment_date": pay_date,
            "communication": move.name or "",
        }
        if move.currency_id and "currency_id" in Reg._fields:
            vals["currency_id"] = move.currency_id.id
        reg = Reg.create(vals)
        write_vals = {"amount": residual}
        if "custom_partial_amount" in reg._fields:
            write_vals["custom_partial_amount"] = residual
        if "payment_date" in reg._fields:
            write_vals["payment_date"] = pay_date
        reg.write(write_vals)
        if hasattr(reg, "_create_payments"):
            return reg._create_payments()
        reg.action_create_payments()
        return self.env["account.payment"]

    def _in_period(self, day):
        if not day:
            return False
        if self.date_from and day < self.date_from:
            return False
        if self.date_to and day > self.date_to:
            return False
        return True

    def action_update_payments(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError(_("Period To must be on or after Period From."))
        if self.partner_scope == "partner" and not self.partner_id:
            raise UserError(_("Select a partner, or choose All."))
        paid = 0
        skipped = 0
        if self.document_side == "spt":
            domain = [("status", "not in", ("paid", "cancelled"))]
            if self.partner_scope == "partner":
                domain.append(("partner_id", "=", self.partner_id.id))
            lines = self.env["erp.service.spt.line"].search(domain)
            for line in lines:
                bills = line.bill_id
                if hasattr(line, "_spt_pf_bills"):
                    bills = line._spt_pf_bills()
                bills = bills.filtered(lambda m: m.state != "cancel")
                if not bills:
                    skipped += 1
                    continue
                for bill in bills:
                    inv_date = self._invoice_date(bill)
                    if not self._in_period(inv_date):
                        continue
                    before = bill.amount_residual
                    self._register_move_payment(bill, inv_date, inbound=False)
                    if bill.amount_residual < before - 0.0001 or (bill.payment_state or "") in ("paid", "in_payment"):
                        paid += 1
                    if (bill.payment_state or "") in ("paid", "in_payment") and line.status != "paid":
                        line.write({"status": "paid"})
        else:
            domain = [("invoice_status", "not in", ("paid", "cancelled"))]
            if self.partner_scope == "partner":
                domain.append(("partner_id", "=", self.partner_id.id))
            lines = self.env["erp.service.contract.line"].search(domain)
            for line in lines:
                invoices = line.invoice_id.filtered(lambda m: m.state != "cancel")
                if not invoices:
                    skipped += 1
                    continue
                for inv in invoices:
                    inv_date = self._invoice_date(inv)
                    if not self._in_period(inv_date):
                        continue
                    before = inv.amount_residual
                    self._register_move_payment(inv, inv_date, inbound=True)
                    if inv.amount_residual < before - 0.0001 or (inv.payment_state or "") in ("paid", "in_payment"):
                        paid += 1
            lines._sync_invoice_status_from_invoice()
        label = _("Pay to") if self.document_side == "spt" else _("Receive from")
        who = _("All") if self.partner_scope == "all" else self.partner_id.display_name
        summary = _("%s %s. Registered %s payment(s) using invoice dates. Skipped %s without invoice/bill.") % (
            label, who, paid, skipped,
        )
        self.summary_note = summary
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Update payment"), "message": summary, "type": "success", "sticky": False},
        }


class ErpServiceSptLineUpdatePayment(models.Model):
    _inherit = "erp.service.spt.line"

    def action_open_update_payment_wizard(self):
        wizard = self.env["erp.service.update.payment.wizard"].create({
            "document_side": "spt",
            "partner_scope": "all",
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Update payment"),
            "res_model": "erp.service.update.payment.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
            "context": {"default_document_side": "spt"},
        }


class ErpServiceContractLineUpdatePayment(models.Model):
    _inherit = "erp.service.contract.line"

    def action_open_update_payment_wizard(self):
        wizard = self.env["erp.service.update.payment.wizard"].create({
            "document_side": "cpt",
            "partner_scope": "all",
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Update payment"),
            "res_model": "erp.service.update.payment.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
            "context": {"default_document_side": "cpt"},
        }
