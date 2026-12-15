# -*- coding: utf-8 -*-
"""FTA Checklist split into three tabs (Abdus 2026-12-04):

Checklist VTR (VAT Registration), Checklist CTR (Corporate Tax Registration),
Checklist VTF (VAT Filing).

Every checklist line (task registration document line and activity check list
line) has a kind. A new line gets the kind of the tab it was added in; existing
lines get it from the task scope (anything else falls back to VTR).
"""
from odoo import _, api, fields, models

CHECKLIST_KINDS = [
    ("vtr", "VTR"),
    ("ctr", "CTR"),
    ("vtf", "VTF"),
]
_KIND_KEYS = {key for key, _label in CHECKLIST_KINDS}


def checklist_kind_from_scope(scope_name):
    name = (scope_name or "").strip().lower()
    if "ct registration" in name or "corporate tax registration" in name:
        return "ctr"
    if "vat filing" in name or name == "vat 201":
        return "vtf"
    return "vtr"


# Task checklist templates (Abdus 2026-12-04): item, % (each list totals 100%).
_REG_ITEMS = [
    "Declaration and Sample Inv Ready",
    "Application Submitted",
    "Application Follow Up",
    "Application Approved / Rejected",
    "Update User in the Helpdesk",
    "Create Activity for VAT Filing",
    "Attach Certificate In the Doc Log",
    "Attach Certificate In Customer",
    "Attach TL, T Id, Passport, TRN, Customer Doc",
    "Email to client",
]
CHECKLIST_TEMPLATES = {
    "vtr": [("Documents Received / Updated Doc Log", 8.0), ("Users Created / Available", 8.0)]
           + [(name, 8.4) for name in _REG_ITEMS],
    "ctr": [("Documents Received / Updated Doc Log", 10.0), ("Users Created / Available", 10.0)]
           + [(name, 8.0) for name in _REG_ITEMS],
    "vtf": [
        ("First Reminder By 5th", 12.0),
        ("Second Reminder By 10th", 12.0),
        ("Third Reminder By 22nd", 12.67),
        ("Documents Received", 12.67),
        ("Documents Entered Into CPA", 12.67),
        ("VAT Report Shared", 12.67),
        ("VAT Submitted", 12.67),
        ("Payment Done Checked", 12.65),
    ],
}


def task_template_kind(scope_name):
    """Kind of the list a new task gets; False = no list (other scopes)."""
    name = (scope_name or "").strip().lower()
    if name == "vat registration":
        return "vtr"
    if name == "ct registration":
        return "ctr"
    if "vat filing" in name or name == "vat 201":
        return "vtf"
    return False


def _task_scope_name(task):
    return task.contract_scope_id.name if task and task.contract_scope_id else ""


class ErpServiceTaskRegistrationDocumentKind(models.Model):
    _inherit = "erp.service.task.registration.document"

    checklist_kind = fields.Selection(
        CHECKLIST_KINDS, string="Checklist", compute="_compute_checklist_kind",
        store=True, readonly=False, index=True,
    )
    weight_percent = fields.Float(string="%", digits=(16, 2), help="Share of this line in the checklist progress; a list totals 100%.")

    @api.depends("task_id")
    def _compute_checklist_kind(self):
        default = self.env.context.get("default_checklist_kind")
        for line in self:
            if line.checklist_kind:
                continue
            line.checklist_kind = default if default in _KIND_KEYS else checklist_kind_from_scope(_task_scope_name(line.task_id))


class MailActivityCheckListKind(models.Model):
    _inherit = "mail.activity.check.list"

    checklist_kind = fields.Selection(
        CHECKLIST_KINDS, string="Checklist", compute="_compute_checklist_kind",
        store=True, readonly=False, index=True,
    )

    @api.depends("activity_id")
    def _compute_checklist_kind(self):
        default = self.env.context.get("default_checklist_kind")
        Task = self.env["project.task"].sudo()
        for line in self:
            if line.checklist_kind:
                continue
            if default in _KIND_KEYS:
                line.checklist_kind = default
                continue
            activity = line.activity_id.sudo()
            task = Task.browse()
            if activity:
                if "erp_task_id" in activity._fields and activity.erp_task_id:
                    task = activity.erp_task_id
                elif activity.res_model == "project.task" and activity.res_id:
                    task = Task.browse(activity.res_id).exists()
            scope = _task_scope_name(task)
            if not scope and activity and "erp_vat_scope_name" in activity._fields:
                scope = activity.erp_vat_scope_name or ""
            line.checklist_kind = checklist_kind_from_scope(scope)


class ProjectTaskChecklistKind(models.Model):
    _inherit = "project.task"

    registration_vtr_line_ids = fields.One2many(
        "erp.service.task.registration.document", "task_id", string="Checklist VTR",
        domain=[("checklist_kind", "=", "vtr")])
    registration_ctr_line_ids = fields.One2many(
        "erp.service.task.registration.document", "task_id", string="Checklist CTR",
        domain=[("checklist_kind", "=", "ctr")])
    registration_vtf_line_ids = fields.One2many(
        "erp.service.task.registration.document", "task_id", string="Checklist VTF",
        domain=[("checklist_kind", "=", "vtf")])

    checklist_vtr_progress = fields.Float(string="Progress VTR", compute="_compute_checklist_kind_progress")
    checklist_ctr_progress = fields.Float(string="Progress CTR", compute="_compute_checklist_kind_progress")
    checklist_vtf_progress = fields.Float(string="Progress VTF", compute="_compute_checklist_kind_progress")

    @api.depends("registration_document_line_ids.is_received", "registration_document_line_ids.weight_percent",
                 "registration_document_line_ids.checklist_kind")
    def _compute_checklist_kind_progress(self):
        """Sum of % of the Done lines (count based when a list has no %)."""
        for task in self:
            lines = task.registration_document_line_ids
            for kind, _label in CHECKLIST_KINDS:
                kind_lines = lines.filtered(lambda line, k=kind: line.checklist_kind == k)
                total = sum(kind_lines.mapped("weight_percent"))
                if total:
                    value = 100.0 * sum(kind_lines.filtered("is_received").mapped("weight_percent")) / total
                else:
                    value = (100.0 * len(kind_lines.filtered("is_received")) / len(kind_lines)) if kind_lines else 0.0
                task["checklist_%s_progress" % kind] = value

    def _erp_add_checklist_template(self, kind):
        """Add the missing items of the kind's list (by name) to each task."""
        Line = self.env["erp.service.task.registration.document"].sudo()
        template = CHECKLIST_TEMPLATES.get(kind) or []
        for task in self:
            existing = task.registration_document_line_ids.filtered(lambda line: line.checklist_kind == kind)
            by_name = {}
            for line in existing:
                by_name.setdefault((line.name or "").strip().lower(), line)
            # Standard items first (above any older lines of the tab).
            start = -1000
            vals_list = []
            for index, (name, weight) in enumerate(template, start=1):
                same = by_name.get(name.lower())
                if same:
                    # An older line with the same name becomes the standard item (its % and place).
                    if not same.weight_percent:
                        same.write({"weight_percent": weight, "sequence": start + index * 10})
                    continue
                vals_list.append({
                    "task_id": task.id,
                    "checklist_kind": kind,
                    "sequence": start + index * 10,
                    "name": name,
                    "weight_percent": weight,
                })
            if vals_list:
                Line.create(vals_list)

    def _ensure_registration_document_lines(self):
        """Every task gets the three standard lists (VTR / CTR / VTF, with %) from the start;
        only missing items are added, more lines can be added by hand (Abdus 2026-12-04).
        Replaces the old copied registration list."""
        if self.env.context.get("skip_registration_documents"):
            return
        for kind, _label in CHECKLIST_KINDS:
            self._erp_add_checklist_template(kind)

    def action_load_checklist_template(self):
        """Checklist tab button Reset VTR / CTR / VTF: remove every line of that tab, load the standard list."""
        kind = self.env.context.get("checklist_kind")
        if kind not in _KIND_KEYS:
            return False
        for task in self:
            task.registration_document_line_ids.filtered(lambda line: line.checklist_kind == kind).sudo().unlink()
        self._erp_add_checklist_template(kind)
        return True


class MailActivityChecklistKind(models.Model):
    _inherit = "mail.activity"

    check_list_vtr_ids = fields.One2many(
        "mail.activity.check.list", "activity_id", string="Checklist VTR",
        domain=[("checklist_kind", "=", "vtr")])
    check_list_ctr_ids = fields.One2many(
        "mail.activity.check.list", "activity_id", string="Checklist CTR",
        domain=[("checklist_kind", "=", "ctr")])
    check_list_vtf_ids = fields.One2many(
        "mail.activity.check.list", "activity_id", string="Checklist VTF",
        domain=[("checklist_kind", "=", "vtf")])
