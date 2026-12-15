# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools import html2plaintext, html_escape


class MailMessage(models.Model):
    _inherit = "mail.message"

    erp_global_message_ref = fields.Char(string="Global Msg ID", copy=False, readonly=True, index=True)
    erp_task_message_ref = fields.Char(string="Task Msg ID", copy=False, readonly=True, index=True)
    erp_task_message_sequence = fields.Integer(string="Task Msg Sequence", copy=False, readonly=True, index=True)
    erp_task_id = fields.Many2one("project.task", string="ERP Service Task", copy=False, readonly=True, index=True)

    @api.model_create_multi
    def create(self, values_list):
        messages = super().create(values_list)
        messages.sudo()._erp_service_assign_message_refs()
        return messages

    @api.model
    def _erp_service_next_global_message_ref(self):
        next_number = self.env["ir.sequence"].sudo().next_by_code("erp.service.mail.message.global") or "0000"
        today = fields.Date.context_today(self)
        return "msgg%02d-%s" % (today.year % 100, str(next_number).zfill(4))

    def _erp_service_assign_message_refs(self):
        Message = self.sudo()
        for message in self.sudo().sorted("id"):
            vals = {}
            if not message.erp_global_message_ref:
                vals["erp_global_message_ref"] = Message._erp_service_next_global_message_ref()
            task = self.env["project.task"].sudo()
            if message.model == "project.task" and message.res_id:
                task = task.browse(message.res_id).exists()
            if task:
                vals["erp_task_id"] = task.id
                if not message.erp_task_message_ref:
                    last_message = Message.search([
                        ("erp_task_id", "=", task.id),
                        ("id", "!=", message.id),
                        ("erp_task_message_sequence", "!=", 0),
                    ], order="erp_task_message_sequence desc", limit=1)
                    sequence = max(last_message.erp_task_message_sequence or 100, 100) + 1
                    vals.update({
                        "erp_task_message_sequence": sequence,
                        "erp_task_message_ref": "Msg-%s" % sequence,
                    })
            if vals:
                message.write(vals)

    @api.model
    def _erp_service_backfill_message_refs(self, limit=5000):
        helper = self.env['cpabooks.migration.helper']
        if helper._cpabooks_migration_done('co_erp_tally.message_refs_backfill_v1'):
            return 0
        domain = ["|", ("erp_global_message_ref", "=", False), "&", ("model", "=", "project.task"), ("erp_task_message_ref", "=", False)]
        messages = self.sudo().search(domain, order="id", limit=limit)
        messages._erp_service_assign_message_refs()
        helper._cpabooks_mark_migration_done('co_erp_tally.message_refs_backfill_v1')
        return len(messages)


class ProjectTask(models.Model):
    _inherit = "project.task"

    erp_document_line_ids = fields.One2many(
        "erp.service.task.document",
        "task_id",
        string="Documents",
        domain=[("doc_kind", "=", "log")],
    )
    erp_vat_filed_document_ids = fields.One2many(
        "erp.service.task.document",
        "task_id",
        string="VAT Filled Documents",
        domain=[("doc_kind", "=", "vat")],
    )
    erp_ct_filed_document_ids = fields.One2many(
        "erp.service.task.document",
        "task_id",
        string="CT Filed Document",
        domain=[("doc_kind", "=", "ct")],
    )
    erp_scope_is_vat_filing = fields.Boolean(
        string="VAT Filing Scope",
        compute="_compute_erp_scope_is_vat_filing",
    )

    @api.depends("contract_scope_id", "contract_scope_id.name")
    def _compute_erp_scope_is_vat_filing(self):
        for task in self:
            task.erp_scope_is_vat_filing = (task.contract_scope_id.name or "").strip().lower() == "vat filing"
    erp_message_attachment_message_ids = fields.Many2many(
        "mail.message",
        compute="_compute_erp_message_board",
        string="Message Attachments",
    )
    erp_message_board_html = fields.Html(compute="_compute_erp_message_board", sanitize=False, readonly=True)

    def _message_board_url(self, attachment):
        return "/web/content/%s?download=true" % attachment.id

    def _message_body_text(self, message):
        return html2plaintext(message.body or "") or message.subject or ""

    def _message_record_url(self, message):
        return "/web#id=%s&model=mail.message&view_type=form" % message.id

    def _message_ref_html(self, message):
        refs = []
        if message.erp_task_message_ref:
            refs.append(
                "<a class='o_erp_msg_ref o_erp_msg_ref_task' href='%s'>%s</a>"
                % (html_escape(self._message_record_url(message)), html_escape(message.erp_task_message_ref))
            )
        if message.erp_global_message_ref:
            refs.append(
                "<a class='o_erp_msg_ref o_erp_msg_ref_global' href='%s'>%s</a>"
                % (html_escape(self._message_record_url(message)), html_escape(message.erp_global_message_ref))
            )
        return " ".join(refs) or "<span class='o_erp_msg_ref'>-</span>"

    def _compute_erp_message_board(self):
        for task in self:
            messages = task.message_ids.sorted(lambda msg: (msg.date or fields.Datetime.now(), msg.id), reverse=True)
            attachment_messages = messages.filtered(lambda msg: msg.attachment_ids)
            task.erp_message_attachment_message_ids = [(6, 0, attachment_messages.ids)]
            rows = []
            for message in messages:
                body_text = task._message_body_text(message)
                title_text = "%s | %s | %s" % (
                    message.erp_task_message_ref or "-",
                    message.erp_global_message_ref or "-",
                    body_text,
                )
                attachments = "".join(
                    "<a class='o_erp_msg_attachment' href='%s'>%s</a>"
                    % (html_escape(task._message_board_url(attachment)), html_escape(attachment.name or "Attachment"))
                    for attachment in message.attachment_ids
                )
                rows.append(
                    "<article class='o_erp_msg_card' title='%s'>"
                    "<div class='o_erp_msg_line'>"
                    "<span class='o_erp_msg_refs'>%s</span>"
                    "<span class='o_erp_msg_date'>%s</span>"
                    "<span class='o_erp_msg_author'>%s</span>"
                    "<span class='o_erp_msg_type'>%s</span>"
                    "<span class='o_erp_msg_body'>%s</span>"
                    "<span class='o_erp_msg_files'>%s</span>"
                    "</div>"
                    "</article>"
                    % (
                        html_escape(title_text),
                        task._message_ref_html(message),
                        html_escape(fields.Datetime.to_string(message.date) if message.date else ""),
                        html_escape(message.author_id.display_name or message.email_from or "System"),
                        html_escape(dict(message._fields["message_type"].selection).get(message.message_type, message.message_type or "")),
                        html_escape(body_text),
                        attachments,
                    )
                )
            activity_rows = []
            activity_map = task._get_service_activities() if hasattr(task, "_get_service_activities") else {}
            for activity in activity_map.get(task.id, self.env["mail.activity"]):
                act_ref = getattr(activity, "act_id", False) or getattr(activity, "seq", False) or ("ACT-%s" % activity.id)
                activity_rows.append(
                    "<article class='o_erp_msg_card o_erp_msg_activity'>"
                    "<div class='o_erp_msg_line'>"
                    "<span class='o_erp_msg_ref o_erp_msg_ref_task'>%s</span>"
                    "<span class='o_erp_msg_date'>%s</span>"
                    "<span class='o_erp_msg_author'>%s</span>"
                    "<span class='o_erp_msg_type'>Activity</span>"
                    "<span class='o_erp_msg_body'>%s</span>"
                    "</div>"
                    "</article>"
                    % (
                        html_escape(str(act_ref)),
                        html_escape(fields.Date.to_string(activity.date_deadline) if activity.date_deadline else ""),
                        html_escape(activity.user_id.display_name or ""),
                        html_escape(activity.summary or activity.activity_type_id.display_name or activity.display_name or ""),
                    )
                )
            task.erp_message_board_html = """
                <style>
                    .o_erp_msg_board{display:grid;gap:6px;margin:6px 0 12px;}
                    .o_erp_msg_card{border:1px solid #33404b;background:#101820;color:#f8fafc !important;border-radius:4px;padding:7px 9px;}
                    .o_erp_msg_line{display:flex;align-items:center;gap:10px;white-space:nowrap;overflow:hidden;color:#f8fafc !important;}
                    .o_erp_msg_refs{display:flex;align-items:center;gap:6px;flex:0 0 auto;}
                    .o_erp_msg_ref{display:inline-block;text-decoration:none;}
                    .o_erp_msg_ref_task{background:#00a09d;color:#fff !important;padding:2px 8px;border-radius:4px;font-weight:600;}
                    .o_erp_msg_ref_global{color:#e2e8f0 !important;font-size:12px;}
                    .o_erp_msg_date,.o_erp_msg_author,.o_erp_msg_type,.o_erp_msg_body{color:#f8fafc !important;font-size:12px;flex:0 0 auto;}
                    .o_erp_msg_body{overflow:hidden;text-overflow:ellipsis;min-width:100px;flex:1 1 auto;font-size:13px;}
                    body.o_erp_services_light_shell .o_erp_msg_card,
                    body.o_erp_services_light_shell .o_erp_msg_line,
                    body.o_erp_services_light_shell .o_erp_msg_date,
                    body.o_erp_services_light_shell .o_erp_msg_author,
                    body.o_erp_services_light_shell .o_erp_msg_type,
                    body.o_erp_services_light_shell .o_erp_msg_body,
                    body.o_erp_services_light_shell .o_erp_msg_ref_global{background:#fff;color:#0f172a !important;}
                    .o_erp_msg_files{display:flex;gap:6px;flex:0 0 auto;}
                    .o_erp_msg_attachment{border:1px solid #00a09d;color:#00d2ce;padding:2px 7px;border-radius:4px;text-decoration:none;}
                    .o_erp_msg_section{color:#9fb0bf;font-size:12px;text-transform:uppercase;letter-spacing:.04em;margin-top:6px;}
                </style>
                <div class="o_erp_msg_board">%s%s%s</div>
            """ % (
                "".join(rows) or "<div class='o_form_label'>No messages yet.</div>",
                "<div class='o_erp_msg_section'>Activities</div>" if activity_rows else "",
                "".join(activity_rows),
            )
