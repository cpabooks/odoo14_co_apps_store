# -*- coding: utf-8 -*-
"""VAT Returns menu = the VTF filings, month by month (Abdus 2026-12-04).

Same rows as the dashboard VTF tab (VAT Filing tasks, one row per stagger filing
date), but for last month + the next 6 months, grouped by month in a list.
The rows are rebuilt every time the menu is opened.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

VTF_STATUS = [
    ("follow_up", "Follow Up"),
    ("in_progress", "In Progress"),
    ("todo", "To Do"),
    ("hold", "Hold"),
    ("done", "Done"),
    ("cancelled", "Cancelled"),
    ("other", "Other"),
]
VTF_STAGGER = [
    ("stagger_1", "Stagger 1"),
    ("stagger_2", "Stagger 2"),
    ("stagger_3", "Stagger 3"),
]
_STATUS_ORDER = {"follow_up": 0, "in_progress": 1, "todo": 2, "hold": 3, "other": 3, "cancelled": 5, "done": 6}


class ErpServiceVtfLine(models.Model):
    _name = "erp.service.vtf.line"
    _description = "VAT Returns (VTF filing)"
    _order = "filing_date, status_order, task_name, id"
    _rec_name = "task_name"

    task_id = fields.Many2one("project.task", string="Task", ondelete="cascade", index=True)
    task_name = fields.Char(string="Task")
    partner_id = fields.Many2one("res.partner", string="Customer")
    filing_date = fields.Date(string="Date", index=True)
    stagger = fields.Selection(VTF_STAGGER, string="Stagger")
    status = fields.Selection(VTF_STATUS, string="Status")
    status_order = fields.Integer()
    is_done = fields.Boolean(string="Done")
    last_action = fields.Char(string="Last Action")
    next_action = fields.Char(string="Next Action")

    @api.model
    def _erp_vtf_window(self):
        today = fields.Date.context_today(self)
        start = today.replace(day=1) - relativedelta(months=1)
        end = today.replace(day=1) + relativedelta(months=7, days=-1)
        return start, end

    @api.model
    def _erp_vtf_rows(self):
        from .project_task_stagger_type import STAGGER_DUE_MONTHS

        Dashboard = self.env["erp.service.dashboard"]
        start, end = self._erp_vtf_window()
        tasks = self.env["project.task"].sudo().search([
            "|",
            ("contract_scope_id.name", "ilike", "VAT Filing"),
            ("contract_scope_id.name", "ilike", "VAT 201"),
        ], order="date_deadline, id")
        status_keys = dict(VTF_STATUS)
        rows = []
        for task in tasks:
            if not Dashboard._vtf_scope_is_vat_filing(task):
                continue
            stagger = Dashboard._vtf_task_stagger_key(task)
            if not stagger:
                continue
            due = task.date_deadline
            due_months = STAGGER_DUE_MONTHS.get(stagger) or ()
            if not due or due.month not in due_months:
                continue  # wrong date: listed on the VTF tab under "Correct the date"
            done = bool(Dashboard._vtf_task_is_done(task))
            status = "done" if done else (Dashboard._vtf_status_key(task) or "todo")
            if status not in status_keys:
                status = "other"
            repeat = task.erp_stagger_repeat if "erp_stagger_repeat" in task._fields else 4
            for filing_date in Dashboard._vtf_repeat_dates(due, due_months, repeat):
                if filing_date < start or filing_date > end:
                    continue
                rows.append({
                    "task_id": task.id,
                    "task_name": task.display_name or task.name or _("Task"),
                    "partner_id": task.partner_id.id or False,
                    "filing_date": filing_date,
                    "stagger": stagger,
                    "status": status,
                    "status_order": _STATUS_ORDER.get(status, 3),
                    "is_done": done,
                    "last_action": (task.last_action or "") if "last_action" in task._fields else "",
                    "next_action": (task.next_action or "") if "next_action" in task._fields else "",
                })
        return rows

    @api.model
    def action_open_vtf_returns(self):
        """Menu Reports > VAT Returns: rebuild the rows, then open the list grouped by month."""
        lines = self.sudo().search([])
        lines.unlink()
        self.sudo().create(self._erp_vtf_rows())
        action = self.env.ref("co_erp_tally.erp_service_vtf_line_action").read()[0]
        return action

    def action_open_task(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "project.task",
            "res_id": self.task_id.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }
