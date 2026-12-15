# -*- coding: utf-8 -*-
"""VAT Filing Email Reminder (Abdus 2026-12-05).

Task form button: up to 3 reminder emails per client and VAT period, sent by hand.
The email opens in a popup (From info@cpabooks.org / To + CC contacts / Subject / Message / Signature). A reminder
counts as sent only after the email went out; every send is noted in the task chatter.
"""
import re
from datetime import date

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape

from .project_task_stagger_type import STAGGER_DUE_MONTHS

REMINDER_LABELS = {1: "1st Reminder", 2: "2nd Reminder", 3: "Final Reminder"}
# VTF checklist lines ticked when the reminder is sent
CHECKLIST_WORDS = {1: "first reminder", 2: "second reminder", 3: "third reminder"}

FROM_EMAIL = "CPA Books VAT & Accounting Team <info@cpabooks.org>"

SIGNATURE_TEXT = """Best regards,

VAT & Accounting Team
CPA Books Information Technology Middle East

Abu Dhabi Office:
Office 7, Floor 8, Mazaya Mall
Mohamed Bin Zayed City, Abu Dhabi, UAE

Dubai Office:
Office 205, Building 662
Deira, Frij Murar, Dubai, UAE

Mobile: +971 56 560 8374 | +971 56 256 8128
Telephone: +971 2 678 6267
Email: info@cpabooks.org
Website: www.cpabooks.org"""

_LABELS = ("Mobile:", "Telephone:", "Email:", "Website:")
_BOLD_LINES = ("VAT & Accounting Team", "CPA Books Information Technology Middle East")


def _link_line(line):
    """Escaped signature line with tel / mailto / web links and bold labels."""
    out = html_escape(line)
    out = re.sub(r"([\w.+-]+@[\w-]+\.[\w.]+)", r'<a href="mailto:\1">\1</a>', out)
    out = re.sub(r"(?<![/\w.])(www\.[\w.-]+\.\w+)", r'<a href="http://\1">\1</a>', out)
    out = re.sub(r"(\+\d[\d ]{7,}\d)",
                 lambda m: '<a href="tel:%s">%s</a>' % (m.group(1).replace(" ", ""), m.group(1)), out)
    for label in _LABELS:
        if line.startswith(label):
            out = "<b>%s</b>%s" % (html_escape(label), out[len(html_escape(label)):])
    if line.strip() in _BOLD_LINES or line.rstrip().endswith("Office:"):
        out = "<b>%s</b>" % out
    return out



def _ordinal(day):
    if 10 <= day % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    return "%s%s" % (day, suffix)


def _period_label(start, end):
    if not start or not end:
        return ""
    if start.year == end.year:
        return "%s to %s %s" % (start.strftime("%B"), end.strftime("%B"), end.year)
    return "%s %s to %s %s" % (start.strftime("%B"), start.year, end.strftime("%B"), end.year)


class ErpVatFilingReminder(models.Model):
    _name = "erp.vat.filing.reminder"
    _description = "VAT Filing Email Reminder"
    _order = "period_start desc, id desc"
    _rec_name = "period_label"

    task_id = fields.Many2one("project.task", string="Task", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", string="Client")
    period_start = fields.Date(string="Period Start", required=True)
    period_end = fields.Date(string="Period End", required=True)
    period_label = fields.Char(string="VAT Period", compute="_compute_period_label", store=True)
    filing_month = fields.Date(string="Filing Month")
    doc_deadline = fields.Date(string="Document Submission Deadline")
    docs_ready = fields.Boolean(string="Documents Ready")
    reminder1_date = fields.Datetime(string="Reminder 1 Sent", readonly=True)
    reminder1_user_id = fields.Many2one("res.users", string="Reminder 1 By", readonly=True)
    reminder2_date = fields.Datetime(string="Reminder 2 Sent", readonly=True)
    reminder2_user_id = fields.Many2one("res.users", string="Reminder 2 By", readonly=True)
    reminder3_date = fields.Datetime(string="Reminder 3 Sent", readonly=True)
    reminder3_user_id = fields.Many2one("res.users", string="Reminder 3 By", readonly=True)
    reminder_count = fields.Integer(string="Sent", compute="_compute_reminder_info", store=True)
    reminder1_text = fields.Char(string="Reminder 1", compute="_compute_reminder_info")
    reminder2_text = fields.Char(string="Reminder 2", compute="_compute_reminder_info")
    reminder3_text = fields.Char(string="Reminder 3", compute="_compute_reminder_info")
    next_reminder = fields.Char(string="Next Reminder", compute="_compute_reminder_info")

    _sql_constraints = [
        ("task_period_unique", "unique(task_id, period_start)",
         "There is already a VAT reminder record for this task and VAT period."),
    ]

    @api.depends("period_start", "period_end")
    def _compute_period_label(self):
        for rec in self:
            rec.period_label = _period_label(rec.period_start, rec.period_end)

    @api.depends("reminder1_date", "reminder2_date", "reminder3_date",
                 "reminder1_user_id", "reminder2_user_id", "reminder3_user_id")
    def _compute_reminder_info(self):
        for rec in self:
            count = 0
            for n in (1, 2, 3):
                when = rec["reminder%s_date" % n]
                user = rec["reminder%s_user_id" % n]
                if when:
                    count = n
                    local = fields.Datetime.context_timestamp(rec, when)
                    text = "Sent - %s" % local.strftime("%d %B %Y")
                    if user:
                        text += " (%s)" % user.name
                else:
                    text = "Pending"
                rec["reminder%s_text" % n] = text
            rec.reminder_count = count
            rec.next_reminder = REMINDER_LABELS.get(count + 1) or _("All 3 sent")

    def _erp_mark_sent(self, number, to=None, cc=None):
        """Called after reminder `number` was sent."""
        for rec in self:
            if number not in (1, 2, 3) or rec["reminder%s_date" % number]:
                continue
            now = fields.Datetime.now()
            rec.write({"reminder%s_date" % number: now, "reminder%s_user_id" % number: self.env.uid})
            task = rec.task_id
            local = fields.Datetime.context_timestamp(rec, now)
            task.message_post(
                body=_(
                    "<b>VAT Filing Email Reminder %(n)s of 3 sent</b> (%(label)s)<br/>"
                    "VAT period: %(period)s<br/>Sent on: %(when)s<br/>Sent by: %(user)s<br/>Client: %(client)s<br/>"
                    "To: %(to)s%(cc)s"
                ) % {
                    "n": number,
                    "label": html_escape(REMINDER_LABELS[number]),
                    "period": html_escape(rec.period_label or ""),
                    "when": html_escape(local.strftime("%d %B %Y %H:%M")),
                    "user": html_escape(self.env.user.name),
                    "client": html_escape(rec.partner_id.display_name or "-"),
                    "to": html_escape(to or "-"),
                    "cc": ("<br/>CC: %s" % html_escape(cc)) if cc else "",
                },
                message_type="comment",
                subtype_xmlid="mail.mt_note",
            )
            lines = task.registration_vtf_line_ids if "registration_vtf_line_ids" in task._fields else False
            if lines:
                word = CHECKLIST_WORDS[number]
                lines.filtered(lambda line: word in (line.name or "").lower() and not line.is_received).write(
                    {"is_received": True})
        return True


class ProjectTaskVatReminder(models.Model):
    _inherit = "project.task"

    erp_vat_reminder_ids = fields.One2many("erp.vat.filing.reminder", "task_id", string="VAT Reminder History")
    erp_is_vat_filing = fields.Boolean(compute="_compute_erp_vat_reminder")
    erp_vat_rem_period = fields.Char(string="VAT Period", compute="_compute_erp_vat_reminder")
    erp_vat_rem_deadline = fields.Date(string="Document Submission Deadline",
                                       compute="_compute_erp_vat_reminder", inverse="_inverse_erp_vat_rem_deadline")
    erp_vat_rem_docs_ready = fields.Boolean(string="Documents Ready",
                                            compute="_compute_erp_vat_reminder", inverse="_inverse_erp_vat_rem_docs_ready")
    erp_vat_rem_r1 = fields.Char(string="Reminder 1", compute="_compute_erp_vat_reminder")
    erp_vat_rem_r2 = fields.Char(string="Reminder 2", compute="_compute_erp_vat_reminder")
    erp_vat_rem_r3 = fields.Char(string="Reminder 3", compute="_compute_erp_vat_reminder")
    erp_vat_rem_next = fields.Char(string="Next Reminder", compute="_compute_erp_vat_reminder")

    # ------------------------------------------------------------------ period
    def _erp_vat_is_filing(self):
        self.ensure_one()
        scope = (self.contract_scope_id.name or "").strip().lower() if "contract_scope_id" in self._fields and self.contract_scope_id else ""
        return "vat filing" in scope or scope == "vat 201"

    def _erp_vat_period(self):
        """(period_start, period_end, filing_month_first_day) of the VAT return being prepared now.

        Stagger tasks: the next stagger filing month from this month on; the period is the 3 months
        before it (Stagger 3, December -> September to November). Other tasks: the due date month."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        this_month = today.replace(day=1)
        freq = self.cpabooks_shell_invoice_frequency if "cpabooks_shell_invoice_frequency" in self._fields else False
        months = STAGGER_DUE_MONTHS.get(freq)
        filing = False
        if months:
            for year in (today.year, today.year + 1):
                for month in sorted(months):
                    candidate = date(year, month, 1)
                    if candidate >= this_month:
                        filing = candidate
                        break
                if filing:
                    break
        if not filing:
            filing = (self.date_deadline or today).replace(day=1)
        return filing - relativedelta(months=3), filing - relativedelta(days=1), filing

    def _erp_vat_current_reminder(self, create=False):
        self.ensure_one()
        start, end, filing = self._erp_vat_period()
        Reminder = self.env["erp.vat.filing.reminder"]
        rec = Reminder.search([("task_id", "=", self.id), ("period_start", "=", start)], limit=1) if self.id else Reminder
        if not rec and create:
            rec = Reminder.create({
                "task_id": self.id,
                "partner_id": self._erp_vat_client().id or False,
                "period_start": start,
                "period_end": end,
                "filing_month": filing,
                "doc_deadline": filing.replace(day=15),
            })
        return rec

    def _erp_vat_client(self):
        self.ensure_one()
        partner = self.env["res.partner"]
        if "erp_customer_partner_id" in self._fields and self.erp_customer_partner_id:
            partner = self.erp_customer_partner_id
        elif self.partner_id:
            partner = self.partner_id
        return partner

    @api.depends("erp_vat_reminder_ids.reminder1_date", "erp_vat_reminder_ids.reminder2_date",
                 "erp_vat_reminder_ids.reminder3_date", "erp_vat_reminder_ids.doc_deadline",
                 "erp_vat_reminder_ids.docs_ready", "contract_scope_id", "date_deadline")
    def _compute_erp_vat_reminder(self):
        for task in self:
            is_vat = bool(task.id) and task._erp_vat_is_filing()
            task.erp_is_vat_filing = is_vat
            if not is_vat:
                task.erp_vat_rem_period = False
                task.erp_vat_rem_deadline = False
                task.erp_vat_rem_docs_ready = False
                task.erp_vat_rem_r1 = task.erp_vat_rem_r2 = task.erp_vat_rem_r3 = False
                task.erp_vat_rem_next = False
                continue
            start, end, filing = task._erp_vat_period()
            rec = task._erp_vat_current_reminder()
            task.erp_vat_rem_period = _period_label(start, end)
            task.erp_vat_rem_deadline = rec.doc_deadline if rec else filing.replace(day=15)
            task.erp_vat_rem_docs_ready = rec.docs_ready if rec else False
            task.erp_vat_rem_r1 = rec.reminder1_text if rec else "Pending"
            task.erp_vat_rem_r2 = rec.reminder2_text if rec else "Pending"
            task.erp_vat_rem_r3 = rec.reminder3_text if rec else "Pending"
            task.erp_vat_rem_next = rec.next_reminder if rec else REMINDER_LABELS[1]

    def _inverse_erp_vat_rem_deadline(self):
        for task in self.filtered(lambda t: t.id and t._erp_vat_is_filing()):
            task._erp_vat_current_reminder(create=True).doc_deadline = task.erp_vat_rem_deadline

    def _inverse_erp_vat_rem_docs_ready(self):
        for task in self.filtered(lambda t: t.id and t._erp_vat_is_filing()):
            task._erp_vat_current_reminder(create=True).docs_ready = task.erp_vat_rem_docs_ready

    # ------------------------------------------------------------------ email
    def _erp_vat_reminder_text(self, number, rec):
        """Plain text of the reminder (paragraphs split by a blank line), without greeting and signature."""
        today = fields.Date.context_today(self)
        filing = rec.filing_month or today.replace(day=1)
        same_month = (filing.year, filing.month) == (today.year, today.month)
        period = rec.period_label or ""
        deadline = rec.doc_deadline or filing.replace(day=15)
        if (deadline.year, deadline.month) == (today.year, today.month):
            by = "%s of this month" % _ordinal(deadline.day)
        else:
            by = deadline.strftime("%d %B %Y")
        due = "this month" if same_month else "in %s" % filing.strftime("%B %Y")
        if number == 1:
            paras = [
                "Hope you are doing very well.",
                "We would like to inform you that your VAT return for the period %s is due for filing %s." % (period, due),
                "Kindly keep all necessary documents and information ready by the %s and confirm by replying to "
                "this email once they are ready." % by,
                "Should you require any assistance, please feel free to contact us.",
            ]
        elif number == 2:
            paras = [
                "Hope you are doing well.",
                "This is a gentle follow-up regarding your VAT filing for the period %s." % period,
                "Kindly ensure that all necessary documents and information are ready by the %s." % by,
                "Please reply to this email confirming whether your documents are ready so that our team can "
                "proceed with the VAT preparation and filing accordingly.",
                "Should you require any assistance, please feel free to contact us.",
                "Thank you for your cooperation.",
            ]
        else:
            paras = [
                "Hope you are doing well.",
                "This is our final reminder regarding your VAT filing for the period %s." % period,
                "As the VAT filing deadline is approaching, we kindly request you to arrange all outstanding "
                "documents and information as soon as possible.",
                "Please reply to this email confirming the readiness of your documents to enable us to complete "
                "the VAT filing on time and avoid potential late-filing penalties.",
                "Your prompt response and cooperation would be highly appreciated.",
                "Should you require any assistance, please feel free to contact us.",
            ]
        return "\n\n".join(["Dear Sir/Madam,"] + paras), [period, by]

    @staticmethod
    def _erp_vat_reminder_html(text, bold_words=None, signature=None):
        """Email HTML (left aligned): the message paragraphs, then the text signature with links."""
        def blocks(value):
            return [blk.strip("\n") for blk in (value or "").replace("\r\n", "\n").split("\n\n") if blk.strip()]

        paras = []
        for block in blocks(text):
            html = "<br/>".join(html_escape(line) for line in block.split("\n"))
            for word in bold_words or []:
                if word:
                    safe = html_escape(word)
                    html = html.replace(safe, "<b>%s</b>" % safe)
            paras.append(html)
        sign = ["<br/>".join(_link_line(line) for line in block.split("\n"))
                for block in blocks(SIGNATURE_TEXT if signature is None else signature)]
        p_style = "margin:0 0 12px 0;text-align:left;"
        return ("<div style=\"font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2937;"
                "line-height:1.5;text-align:left;\">%s%s</div>" % (
                    "".join("<p style=\"%s\">%s</p>" % (p_style, p) for p in paras),
                    "".join("<p style=\"%s\">%s</p>" % (p_style, p) for p in sign)))

    def action_vat_filing_email_reminder(self):
        """Open the next reminder (1st, 2nd, then Final) of the current VAT period in the reminder email popup."""
        self.ensure_one()
        if not self._erp_vat_is_filing():
            raise UserError(_("VAT Filing Email Reminder is only for VAT Filing tasks."))
        rec = self._erp_vat_current_reminder(create=True)
        number = rec.reminder_count + 1
        if number > 3:
            raise UserError(_("All 3 VAT filing reminders for %s are already sent to this client.\n"
                              "The next VAT period starts again with the 1st reminder.") % rec.period_label)
        client = self._erp_vat_client()
        if client and not rec.partner_id:
            rec.partner_id = client
        text, bold = self._erp_vat_reminder_text(number, rec)
        wiz = self.env["erp.vat.reminder.mail"].create({
            "task_id": self.id,
            "reminder_id": rec.id,
            "number": number,
            "partner_ids": [(6, 0, client.ids)],
            "subject": "VAT Filing %s - %s%s" % (
                REMINDER_LABELS[number], rec.period_label, (" - %s" % client.name) if client else ""),
            "message": text,
            "signature": SIGNATURE_TEXT,
            "bold_words": "\n".join(w for w in bold if w),
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("VAT Filing Email Reminder %s of 3 - %s") % (number, REMINDER_LABELS[number]),
            "res_model": wiz._name,
            "res_id": wiz.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_vat_reminder_mail_form").id, "form")],
            "target": "new",
        }


class ErpVatReminderMail(models.TransientModel):
    """Reminder email popup: From (info@cpabooks.org) / To + CC contacts / Subject / Message / Signature."""
    _name = "erp.vat.reminder.mail"
    _description = "VAT Filing Email Reminder - email"

    task_id = fields.Many2one("project.task", required=True, ondelete="cascade")
    reminder_id = fields.Many2one("erp.vat.filing.reminder", required=True, ondelete="cascade")
    number = fields.Integer(required=True)
    email_from = fields.Char(string="From", default=FROM_EMAIL, readonly=True)
    partner_ids = fields.Many2many("res.partner", "erp_vat_rem_mail_to_rel", "wizard_id", "partner_id", string="To")
    cc_partner_ids = fields.Many2many("res.partner", "erp_vat_rem_mail_cc_rel", "wizard_id", "partner_id", string="CC")
    subject = fields.Char(required=True)
    message = fields.Text(string="Message")
    signature = fields.Text(string="Signature")
    bold_words = fields.Text()
    missing_email = fields.Char(compute="_compute_missing_email")

    @api.depends("partner_ids", "partner_ids.email", "cc_partner_ids", "cc_partner_ids.email")
    def _compute_missing_email(self):
        for wiz in self:
            names = (wiz.partner_ids | wiz.cc_partner_ids).filtered(lambda p: not p.email).mapped("display_name")
            wiz.missing_email = (_("No email address on: %s. Open the contact and add the email, "
                                   "or pick another contact.") % ", ".join(names)) if names else False

    def action_send(self):
        self.ensure_one()
        if not self.partner_ids:
            raise UserError(_("Pick the client (or another contact) in To."))
        if self.missing_email:
            raise UserError(self.missing_email)
        html = self.env["project.task"]._erp_vat_reminder_html(
            self.message, (self.bold_words or "").split("\n"), self.signature or "")
        task = self.task_id
        mail = self.env["mail.mail"].sudo().create({
            "subject": self.subject,
            "email_from": FROM_EMAIL,
            "reply_to": FROM_EMAIL,
            "recipient_ids": [(6, 0, self.partner_ids.ids)],
            "email_cc": ", ".join(self.cc_partner_ids.mapped("email_formatted")) or False,
            "body_html": html,
            "model": "project.task",
            "res_id": task.id,
            "auto_delete": False,
        })
        mail.send(raise_exception=True)
        if mail.state == "exception":
            raise UserError(_("The email was not sent: %s") % (mail.failure_reason or _("unknown error")))
        # Chatter: the email itself, then the reminder note (number, period, date, sender, client).
        task.message_post(body=html, subject=self.subject, message_type="comment",
                          subtype_xmlid="mail.mt_note", email_from=FROM_EMAIL)
        self.reminder_id._erp_mark_sent(
            self.number, to=", ".join(self.partner_ids.mapped("email_formatted")),
            cc=", ".join(self.cc_partner_ids.mapped("email_formatted")))
        return {"type": "ir.actions.act_window_close"}
