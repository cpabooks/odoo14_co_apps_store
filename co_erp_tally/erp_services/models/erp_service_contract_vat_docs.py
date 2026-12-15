# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.tools import html_escape


def _vat_attach_table_html(vat):
    """Mirror VAT Attachments tab (received + pending) as HTML table."""
    if not vat:
        return ""
    vat._ensure_default_lines()
    rows = []
    for line in vat.attach_line_ids.sorted(lambda rec: (rec.sequence, rec.id)):
        files = line.attachment_names or ""
        uploaded = _("Yes") if line.uploaded else _("No")
        text = (line.generated_text or "").strip()
        if len(text) > 120:
            text = text[:117] + "..."
        rows.append(
            "<tr>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "<td>%s</td>"
            "</tr>"
            % (
                html_escape(str(line.sequence or "")),
                html_escape(line.name or ""),
                html_escape(files),
                html_escape(uploaded),
                html_escape(text).replace("\n", "<br/>"),
            )
        )
    body = "".join(rows) or (
        "<tr><td colspan='5'>%s</td></tr>" % html_escape(_("No attachment lines yet."))
    )
    return (
        '<div class="o_vat_pending_card">'
        "<h3>%s</h3>"
        '<table class="table table-sm table-bordered o_list_table" style="width:100%%">'
        "<thead><tr>"
        "<th>#</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th>"
        "</tr></thead><tbody>%s</tbody></table></div>"
    ) % (
        html_escape(_("Document Received")),
        html_escape(_("Document Name")),
        html_escape(_("Files")),
        html_escape(_("Uploaded")),
        html_escape(_("Generated Text")),
        body,
    )


class ErpServiceContract(models.Model):
    _inherit = "erp.service.contract"

    vat_document_received_visible = fields.Boolean(
        compute="_compute_vat_document_received",
        string="Show Document Received",
    )
    vat_document_received_html = fields.Html(
        compute="_compute_vat_document_received",
        string="Document Received",
        sanitize=False,
    )
    vat_registration_label = fields.Char(
        compute="_compute_vat_document_received",
        string="VAT / DT Link",
    )

    def _find_linked_vat_registration(self):
        self.ensure_one()
        if "dt.vat.registration" not in self.env:
            return False
        Vat = self.env["dt.vat.registration"]
        task_ids = self.task_ids.ids
        vat = Vat.browse()
        if task_ids:
            vat = Vat.search([("task_id", "in", task_ids)], limit=1, order="id desc")
        if not vat and self.source_project_id:
            vat = Vat.search(
                [("project_id", "=", self.source_project_id.id)],
                limit=1,
                order="id desc",
            )
        if not vat and self.customer_id:
            vat = Vat.search(
                [("partner_id", "=", self.customer_id.id), ("task_id", "!=", False)],
                limit=1,
                order="id desc",
            )
        return vat

    @api.depends("task_ids", "source_project_id", "customer_id")
    def _compute_vat_document_received(self):
        has_model = "dt.vat.registration" in self.env
        for contract in self:
            vat = contract._find_linked_vat_registration() if has_model else False
            contract.vat_document_received_visible = bool(vat)
            contract.vat_document_received_html = _vat_attach_table_html(vat) if vat else False
            if vat:
                label = vat.display_name
                if vat.dt_id:
                    label = "%s → %s" % (vat.display_name, vat.dt_id.display_name)
                contract.vat_registration_label = label
            else:
                contract.vat_registration_label = False

    def action_open_vat_registration_docs(self):
        self.ensure_one()
        vat = self._find_linked_vat_registration()
        if not vat:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("VAT Registration"),
                    "message": _("No VAT Regi linked to this CPT / its tasks yet."),
                    "type": "warning",
                    "sticky": False,
                },
            }
        return {
            "type": "ir.actions.act_window",
            "name": vat.display_name,
            "res_model": "dt.vat.registration",
            "res_id": vat.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_vat_source_dt(self):
        self.ensure_one()
        vat = self._find_linked_vat_registration()
        if not vat or not vat.dt_id:
            return self.action_open_vat_registration_docs()
        return {
            "type": "ir.actions.act_window",
            "name": vat.dt_id.display_name,
            "res_model": "document.transmission",
            "res_id": vat.dt_id.id,
            "view_mode": "form",
            "target": "current",
        }


class ProjectTask(models.Model):
    _inherit = "project.task"

    vat_document_received_visible = fields.Boolean(
        compute="_compute_vat_document_received_task",
        string="Show Document Received",
    )
    vat_document_received_html = fields.Html(
        compute="_compute_vat_document_received_task",
        string="Document Received",
        sanitize=False,
    )
    vat_registration_label = fields.Char(
        compute="_compute_vat_document_received_task",
        string="VAT / DT Link",
    )

    def _find_linked_vat_registration(self):
        self.ensure_one()
        if "dt.vat.registration" not in self.env:
            return False
        Vat = self.env["dt.vat.registration"]
        vat = Vat.browse()
        if self.id:
            vat = Vat.search([("task_id", "=", self.id)], limit=1, order="id desc")
        if not vat and self.project_id:
            vat = Vat.search(
                [("project_id", "=", self.project_id.id)],
                limit=1,
                order="id desc",
            )
        return vat

    @api.depends("project_id")
    def _compute_vat_document_received_task(self):
        has_model = "dt.vat.registration" in self.env
        for task in self:
            # Prefer navbar-related field when present
            vat = False
            if has_model:
                if "vat_registration_id" in task._fields and task.vat_registration_id:
                    vat = task.vat_registration_id
                else:
                    vat = task._find_linked_vat_registration()
            task.vat_document_received_visible = bool(vat)
            task.vat_document_received_html = _vat_attach_table_html(vat) if vat else False
            if vat:
                label = vat.display_name
                if vat.dt_id:
                    label = "%s → %s" % (vat.display_name, vat.dt_id.display_name)
                task.vat_registration_label = label
            else:
                task.vat_registration_label = False

    def action_open_vat_registration_docs(self):
        self.ensure_one()
        if "vat_registration_id" in self._fields and self.vat_registration_id:
            vat = self.vat_registration_id
        else:
            vat = self._find_linked_vat_registration()
        if not vat:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("VAT Registration"),
                    "message": _("No VAT Regi linked to this task yet."),
                    "type": "warning",
                    "sticky": False,
                },
            }
        return {
            "type": "ir.actions.act_window",
            "name": vat.display_name,
            "res_model": "dt.vat.registration",
            "res_id": vat.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_open_vat_source_dt(self):
        self.ensure_one()
        if "vat_registration_id" in self._fields and self.vat_registration_id:
            vat = self.vat_registration_id
        else:
            vat = self._find_linked_vat_registration()
        if not vat or not vat.dt_id:
            return self.action_open_vat_registration_docs()
        return {
            "type": "ir.actions.act_window",
            "name": vat.dt_id.display_name,
            "res_model": "document.transmission",
            "res_id": vat.dt_id.id,
            "view_mode": "form",
            "target": "current",
        }
