# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpServiceContOrderSendInvoiceWizard(models.TransientModel):
    _name = "erp.service.cont.order.send.invoice.wizard"
    _description = "Send Cont. Order Invoice"

    contract_line_id = fields.Many2one(
        "erp.service.contract.line",
        string="Cont. Order",
        required=True,
        ondelete="cascade",
    )
    partner_id = fields.Many2one("res.partner", string="Customer", readonly=True)
    email = fields.Char(string="Client email")
    invoice_id = fields.Many2one("account.move", string="Invoice", readonly=True)
    step = fields.Selection(
        [
            ("email", "Confirm email"),
            ("send", "Send invoice"),
            ("done", "Sent"),
        ],
        default="email",
        required=True,
    )
    step_note = fields.Text(string="Status", readonly=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        line = self.env["erp.service.contract.line"].browse(
            self.env.context.get("default_contract_line_id") or self.env.context.get("active_id")
        ).exists()
        if not line:
            return res
        email, partner = line._cont_order_partner_email()
        res.update({
            "contract_line_id": line.id,
            "partner_id": partner.id if partner else False,
            "email": email or "",
            "invoice_id": line.invoice_id.id if line.invoice_id else False,
            "step": "email",
            "step_note": _(
                "Step 1/3 — Confirm or enter the client email, then click Continue.\n"
                "Next: create invoice → email PDF to client."
            ),
        })
        return res

    def _reopen(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Send invoice"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "context": dict(self.env.context),
        }

    def action_continue(self):
        """Step 1: save email + create/post invoice, then ask to send."""
        self.ensure_one()
        if self.step != "email":
            return self._reopen()
        email = (self.email or "").strip()
        if not email or "@" not in email:
            raise UserError(_("Enter a valid client email, then click Continue."))
        partner = self.partner_id
        if not partner:
            raise UserError(_("No customer on this Cont. Order."))
        if (partner.email or "").strip() != email:
            partner.sudo().write({"email": email})
        line = self.contract_line_id
        if not line.invoice_id:
            line._create_invoices_batch()
        invoice = line.invoice_id
        if not invoice:
            raise UserError(_("Could not create an invoice for this Cont. Order."))
        if invoice.state == "draft" and hasattr(invoice, "action_post"):
            invoice.with_context(
                skip_vat_report_sync=True,
                skip_fta_sync=True,
            ).action_post()
        line._sync_invoice_status_from_invoice()
        self.write({
            "email": email,
            "invoice_id": invoice.id,
            "step": "send",
            "step_note": _(
                "Step 2/3 — Invoice %s is ready.\n"
                "Click Send to email the PDF to %s."
            )
            % (invoice.name or invoice.display_name, email),
        })
        return self._reopen()

    def action_send(self):
        """Step 2: email invoice PDF to client."""
        self.ensure_one()
        if self.step != "send":
            return self.action_continue() if self.step == "email" else self._reopen()
        email = (self.email or "").strip()
        if not email:
            raise UserError(_("Client email is required before Send."))
        partner = self.partner_id
        if partner and (partner.email or "").strip() != email:
            partner.sudo().write({"email": email})
        line = self.contract_line_id
        invoice = self.invoice_id or line.invoice_id
        if not invoice:
            raise UserError(_("Create the invoice first (Continue from email step)."))
        if invoice.state == "draft" and hasattr(invoice, "action_post"):
            invoice.with_context(
                skip_vat_report_sync=True,
                skip_fta_sync=True,
            ).action_post()
        template = self.env.ref("account.email_template_edi_invoice", raise_if_not_found=False)
        if not template:
            raise UserError(_("Invoice email template is missing (account.email_template_edi_invoice)."))
        SendWiz = self.env["account.invoice.send"].with_context(
            active_ids=invoice.ids,
            active_id=invoice.id,
            active_model="account.move",
            mark_invoice_as_sent=True,
            custom_layout="mail.mail_notification_paynow",
        )
        wizard = SendWiz.create({
            "is_email": True,
            "is_print": False,
            "template_id": template.id,
            "invoice_ids": [(6, 0, invoice.ids)],
        })
        if wizard.composer_id:
            wizard.composer_id.write({
                "partner_ids": [(6, 0, partner.ids)] if partner else [(5, 0, 0)],
                "email_from": wizard.composer_id.email_from or self.env.user.email_formatted,
            })
            wizard.onchange_template_id()
            # Force recipient email on composer (partner email just saved).
            if email and "email_to" in wizard.composer_id._fields:
                wizard.composer_id.email_to = email
        wizard.send_and_print_action()
        line._sync_invoice_status_from_invoice()
        self.write({
            "step": "done",
            "step_note": _(
                "Step 3/3 — Done.\n"
                "Invoice %s emailed to %s."
            )
            % (invoice.name or invoice.display_name, email),
        })
        return self._reopen()

    def action_done(self):
        """Close wizard and refresh Cont. Order popup."""
        self.ensure_one()
        line = self.contract_line_id
        if line and hasattr(line, "_action_reopen_cont_order_form"):
            return line._action_reopen_cont_order_form()
        return {"type": "ir.actions.act_window_close"}
