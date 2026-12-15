# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import formatLang, format_date, html_escape, plaintext2html

from .erp_token_card import render_letter_card


class ErpServiceContractLineShare(models.Model):
    _inherit = "erp.service.contract.line"

    def _erp_share_money(self, amount):
        return formatLang(self.env, amount or 0.0, currency_obj=self.currency_id or self.env.company.currency_id)

    erp_share_last_action = fields.Char(
        string="Last Action",
        help="What was last done on this order (typed on Create Order). Shown on the client email / WhatsApp.",
    )

    def _erp_share_tasks(self):
        """Task(s) behind this order (the CPT's task)."""
        self.ensure_one()
        Task = self.env["project.task"]
        contract = self.contract_id
        tasks = Task.browse()
        if contract and "service_contract_id" in Task._fields:
            tasks = Task.search([("service_contract_id", "=", contract.id)])
        # linked_cpt_ids also lists sibling tasks of the project: only a fallback.
        if not tasks and contract and "linked_cpt_ids" in Task._fields:
            tasks = Task.search([("linked_cpt_ids", "in", contract.id)], limit=1)
        return tasks

    def _erp_share_strip_project(self, text):
        """Drop a leading "<project name> - " so the text is only what was written."""
        text = " ".join((text or "").split())
        if not text:
            return ""
        names = set()
        if self.project_id:
            names.add(self.project_id.name or "")
        for task in self._erp_share_tasks():
            if task.project_id:
                names.add(task.project_id.name or "")
        for name in sorted((n for n in names if n), key=len, reverse=True):
            for sep in (" - ", " – ", ": "):
                if text.startswith(name + sep):
                    return text[len(name) + len(sep):].strip()
        # Fallback: project code prefix like "P-00458 Al Ma - ".
        return re.sub(r"^P-\d+\b[^-–]{0,60}\s[-–]\s+", "", text).strip()

    def _erp_share_order_rows(self):
        """Label / value pairs for the client message (empty values left out)."""
        self.ensure_one()
        # Client wording: an order not yet invoiced is "Confirmed", not "Draft".
        client_status = {"draft": _("Confirmed"), "open": _("Invoiced")}
        status = client_status.get(self.invoice_status) or dict(self._fields["invoice_status"].selection).get(self.invoice_status) or ""
        task = self._erp_share_tasks()[:1]
        project = self.project_id or (task.project_id if task else False)
        rows = [
            (_("Order No."), self.name or ""),
            (_("Scope"), self.contract_scope_id.display_name if self.contract_scope_id else (self.contract_scope or "")),
            (_("Project"), project.name if project else ""),
            (_("Task"), " ".join((task.name or "").split()) if task else ""),
            (_("Order Date"), format_date(self.env, self.order_date) if self.order_date else ""),
            (_("Due Date"), format_date(self.env, self.invoice_due_date) if self.invoice_due_date else ""),
            (_("Order Amount"), self._erp_share_money(self.amount) if self.amount else ""),
            (_("Invoice No."), self.invoice_id.name if self.invoice_id and self.invoice_id.name != "/" else ""),
            (_("Invoice Value"), self._erp_share_money(self.invoice_amount) if self.invoice_amount else ""),
            (_("Balance Due"), self._erp_share_money(self.amount_residual) if self.invoice_id and self.amount_residual else ""),
            (_("Order Status"), status),
        ]
        rows = [(label, value) for label, value in rows if value]
        last_action, next_action = self._erp_share_actions()
        rows.append((_("Last Action"), last_action or "—"))
        rows.append((_("Next Action"), next_action or "—"))
        return rows

    def _erp_share_related_targets(self):
        """(model, ids) pairs whose activities / notes count for this order: the order and its task(s)."""
        self.ensure_one()
        targets = [(self._name, [self.id])]
        tasks = self._erp_share_tasks()
        if tasks:
            targets.append(("project.task", tasks.ids))
        return targets

    def _erp_share_actions(self):
        """Last Action: typed text, else last done activity / note. Next Action: next open activity.

        Only the written text is shown (no project name prefix).
        """
        self.ensure_one()
        from odoo.tools import html2plaintext
        from odoo.osv import expression

        targets = self._erp_share_related_targets()
        dom = expression.OR([[("res_model", "=", model), ("res_id", "in", ids)] for model, ids in targets])
        msg_dom = expression.OR([[("model", "=", model), ("res_id", "in", ids)] for model, ids in targets])

        def _short(text, limit=70):
            text = self._erp_share_strip_project(text)
            return text if len(text) <= limit else text[: limit - 1] + "…"

        # The action most recently set (what was written last), not the oldest overdue one.
        nxt = self.env["mail.activity"].sudo().search(dom, order="create_date desc, id desc", limit=1)
        next_txt = ""
        if nxt:
            label = _short(nxt.summary or (nxt.activity_type_id.name if nxt.activity_type_id else ""))
            next_txt = "%s (%s)" % (label, format_date(self.env, nxt.date_deadline)) if nxt.date_deadline else label

        if self.erp_share_last_action:
            return _short(self.erp_share_last_action), next_txt

        Message = self.env["mail.message"].sudo()
        last = Message.search(expression.AND([msg_dom, [("mail_activity_type_id", "!=", False)]]), order="date desc, id desc", limit=1)
        if not last:
            last = Message.search(
                expression.AND([msg_dom, [("message_type", "=", "comment"), ("body", "!=", False), ("body", "!=", "")]]),
                order="date desc, id desc", limit=1,
            )
        last_txt = ""
        if last:
            body = " ".join(html2plaintext(last.body or "").split()) if last.body else ""
            # Drop Odoo's "<Type> done (originally assigned to X) :" prefix; keep the work text.
            body = re.sub(r"^.{0,40}?\bdone\b\s*(\(originally assigned to[^)]*\))?\s*:?\s*", "", body, flags=re.I)
            label = _short(body) or (last.mail_activity_type_id.name if last.mail_activity_type_id else "") or (last.subject or "")
            when = format_date(self.env, last.date.date()) if last.date else ""
            last_txt = "%s (%s)" % (label, when) if when and label else label
        return last_txt, next_txt

    def _erp_share_company(self):
        self.ensure_one()
        company = self.contract_id.company_id if "company_id" in self.contract_id._fields else False
        return company or self.env.company

    @api.model
    def _erp_share_cc_list(self, users=None):
        """CC for every client email: the assigned user(s) + the fixed CC (setting ``cpabooks.share_email_cc``)."""
        fixed = self.env["ir.config_parameter"].sudo().get_param("cpabooks.share_email_cc", "abdus.stm@gmail.com")
        emails = []
        for user in users or []:
            if user and user.email and user.email not in emails:
                emails.append(user.email)
        for mail in (fixed or "").replace(";", ",").split(","):
            mail = mail.strip()
            if mail and mail not in emails:
                emails.append(mail)
        return ", ".join(emails)

    @api.model
    def _erp_share_whatsapp(self):
        """Office WhatsApp shown after the closing line (setting ``cpabooks.share_whatsapp``)."""
        return self.env["ir.config_parameter"].sudo().get_param("cpabooks.share_whatsapp", "0562568128") or ""

    @api.model
    def _erp_share_email_from(self):
        """Sender for every client email (setting ``cpabooks.share_email_from``)."""
        return self.env["ir.config_parameter"].sudo().get_param("cpabooks.share_email_from", "info@cpabooks.org") or ""

    @api.model
    def _erp_share_whatsapp_link(self, number=None):
        """Clickable WhatsApp link: 0562568128 -> https://wa.me/971562568128 (UAE)."""
        digits = "".join(ch for ch in (number or self._erp_share_whatsapp() or "") if ch.isdigit())
        if digits.startswith("00"):
            digits = digits[2:]
        elif digits.startswith("0"):
            digits = "971" + digits[1:]
        return "https://wa.me/%s" % digits if digits else ""

    def _erp_share_email_subject(self):
        """Email subject: the job's subject, then the order number (company is in the signature)."""
        self.ensure_one()
        task = self._erp_share_tasks()[:1]
        text = (task.name or "").strip() if task else ""
        return "%s - %s" % (text, self.name) if text else _("Order %s") % (self.name or "")

    def _erp_share_assigned_users(self):
        """Who is assigned on this order: the task's user."""
        self.ensure_one()
        return self._erp_share_tasks()[:1].user_id

    def _erp_share_message_parts(self, partner=None):
        """One message for email and WhatsApp: same greeting, rows, closing and signature."""
        self.ensure_one()
        partner = partner or self.partner_id
        return {
            "greeting": "%s %s," % (_("Dear"), partner.name if partner else _("Sir/Madam")),
            "intro": _("Please find your order details below."),
            "rows": self._erp_share_order_rows(),
            "closing": _("Kindly contact us for any clarification."),
            "whatsapp": self._erp_share_whatsapp(),
            "sign": [_("Regards,"), self._erp_share_company().name or ""],
        }

    def _erp_share_token_png(self, partner=None):
        """WhatsApp image = the client email, same order and wording."""
        self.ensure_one()
        parts = self._erp_share_message_parts(partner)
        return render_letter_card(
            greeting=parts["greeting"],
            intro=parts["intro"],
            rows=parts["rows"],
            closing=parts["closing"],
            sign_lines=parts["sign"],
            whatsapp=parts.get("whatsapp", ""),
        )

    def action_open_share_with_client(self):
        self.ensure_one()
        wiz = self.env["erp.cont.order.share.wizard"].create({"line_id": self.id})
        return {
            "type": "ir.actions.act_window",
            "name": _("Send Order to Client"),
            "res_model": wiz._name,
            "res_id": wiz.id,
            "view_mode": "form",
            "target": "new",
        }


class ErpContOrderShareWizard(models.TransientModel):
    _name = "erp.cont.order.share.wizard"
    _description = "Send Cont. Order details to client (email / WhatsApp image)"

    line_id = fields.Many2one("erp.service.contract.line", string="Cont. Order", required=True, ondelete="cascade")
    partner_id = fields.Many2one("res.partner", string="Client")
    email_to = fields.Char(string="Email To")
    email_from = fields.Char(string="From")
    email_cc = fields.Char(string="CC", help="Assigned user + fixed CC. Edit before sending if needed.")
    phone = fields.Char(string="WhatsApp No.", readonly=True)
    subject = fields.Char(string="Subject")
    email_note = fields.Text(string="Add a note", help="Optional line added under the greeting.")
    email_body = fields.Html(string="Email Preview", sanitize=False, readonly=True)
    whatsapp_preview = fields.Html(string="WhatsApp Image", sanitize=False, readonly=True)

    @api.model
    def create(self, vals):
        wiz = super().create(vals)
        wiz._fill_drafts()
        return wiz

    def _email_html(self, note=None):
        self.ensure_one()
        line = self.line_id
        parts = line._erp_share_message_parts(self.partner_id or line.partner_id)
        rows = parts["rows"]
        cell ="text-align:left;vertical-align:top;padding:6px 12px;border-bottom:1px solid #8a939b33;"
        table = "".join(
            "<tr><td style='%swidth:140px;color:#8a939b;font-weight:bold;white-space:nowrap;'>%s</td>"
            "<td style='%s'>%s</td></tr>"
            % (cell, html_escape(label), cell, html_escape(value))
            for label, value in rows
        )
        note_html = plaintext2html(note) if note else ""
        return (
            "<div style='font-family:Arial,sans-serif;font-size:14px;text-align:left;max-width:560px;'>"
            "<p style='text-align:left;'>%s</p>%s<p style='text-align:left;'>%s</p>"
            "<table style='border-collapse:collapse;margin:0 0 12px 0;text-align:left;'>%s</table>"
            "<p style='text-align:left;'>%s</p><p style='text-align:left;'>%s %s</p></div>"
            % (
                html_escape(parts["greeting"]), note_html,
                html_escape(parts["intro"]),
                table,
                html_escape(parts["closing"]) + (
                    " <a href='%s' style='color:#16a34a;font-weight:bold;text-decoration:none;'>WhatsApp: %s</a>" % (
                        html_escape(self.env["erp.service.contract.line"]._erp_share_whatsapp_link(parts["whatsapp"])),
                        html_escape(parts["whatsapp"]),
                    ) if parts.get("whatsapp") else ""
                ),
                html_escape(parts["sign"][0]), html_escape(parts["sign"][1]),
            )
        )

    def _fill_drafts(self):
        for wiz in self:
            line = wiz.line_id
            partner = line.partner_id
            wiz.partner_id = partner.id if partner else False
            wiz.email_to = partner.email if partner else False
            wiz.email_cc = line._erp_share_cc_list(line._erp_share_assigned_users())
            wiz.email_from = line._erp_share_email_from()
            wiz.phone = (partner.mobile or partner.phone) if partner else False
            wiz.subject = line._erp_share_email_subject()
            wiz.email_body = wiz._email_html()
            wiz.whatsapp_preview = wiz._whatsapp_preview_html()

    def _token_url(self):
        """Image URL; carries the chosen client so "Dear ..." matches the email."""
        self.ensure_one()
        line = self.line_id
        partner = self.partner_id
        if partner and isinstance(partner.id, int) and partner != line.partner_id:
            return "/co_erp_tally/cont_order_token/%s/%s.png" % (line.id, partner.id)
        return "/co_erp_tally/cont_order_token/%s.png" % line.id

    def _whatsapp_preview_html(self):
        return (
            "<img src='%s?v=%s' alt='Order' "
            "style='max-width:100%%;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.25);'/>"
            % (self._token_url(), int(fields.Datetime.now().timestamp()))
        )

    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        for wiz in self:
            partner = wiz.partner_id
            wiz.email_to = partner.email if partner else False
            wiz.phone = (partner.mobile or partner.phone) if partner else False
            if wiz.line_id:
                wiz.email_body = wiz._email_html(wiz.email_note)
                wiz.whatsapp_preview = wiz._whatsapp_preview_html()

    @api.onchange("email_note")
    def _onchange_email_note(self):
        for wiz in self:
            if wiz.line_id:
                wiz.email_body = wiz._email_html(wiz.email_note)

    def action_share_whatsapp_image(self):
        """Popup with Share (phone -> WhatsApp) / Copy image / Download. Nothing is sent automatically."""
        self.ensure_one()
        line = self.line_id
        return {
            "type": "ir.actions.client",
            "tag": "cpabooks_erp_token_share",
            "params": {
                "url": self._token_url(),
                "filename": "%s.png" % (line.name or "order").replace("/", "-"),
                "title": line.name or _("Order"),
            },
        }

    def action_send_email(self):
        self.ensure_one()
        email_to = (self.email_to or "").strip()
        if not email_to:
            raise UserError(_("Enter the client's email first."))
        line = self.line_id
        email_from = (self.email_from or "").strip() or line._erp_share_email_from() or self.env.user.email_formatted
        if not email_from:
            raise UserError(_("Set an email on your user or company before sending."))
        email_cc = (self.email_cc or "").strip() or line._erp_share_cc_list(line._erp_share_assigned_users())
        mail = self.env["mail.mail"].sudo().create({
            "subject": self.subject or line.name,
            "body_html": self._email_html(self.email_note),
            "email_to": email_to,
            "email_cc": email_cc,
            "email_from": email_from,
            "model": line._name,
            "res_id": line.id,
            "auto_delete": False,
        })
        mail.send(raise_exception=False)
        if mail.state == "exception":
            raise UserError(_("Email could not be sent: %s") % (mail.failure_reason or _("mail server error")))
        if "dt.erp.share" in self.env and hasattr(self.env["dt.erp.share"], "_log_booking"):
            # Booking email sent: the completion popup comes when the job is done (DT to ERP module).
            share = self.env["dt.erp.share"]
            share._log_booking("order", line, email_to, email_cc, share._parts("order", line))
        line.message_post(
            body=_("Order details emailed to %s (CC: %s).") % (html_escape(email_to), html_escape(email_cc or "-")),
            subtype_xmlid="mail.mt_note",
        )
        return {"type": "ir.actions.act_window_close"}
