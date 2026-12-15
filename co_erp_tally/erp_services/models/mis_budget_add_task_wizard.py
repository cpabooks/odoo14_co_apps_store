# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MisBudgetAddTaskWizard(models.TransientModel):
    _name = "mis.budget.add.task.wizard"
    _description = "Add missing Task to Budget Income"

    mis_budget_id = fields.Many2one(
        "mis.budget",
        string="Budget",
        required=True,
        readonly=True,
    )
    keyword = fields.Char(
        string="Search",
        help="Filter tasks by number or name (e.g. P-00475).",
    )
    task_ids = fields.Many2many(
        "project.task",
        "mis_budget_add_task_wizard_rel",
        "wizard_id",
        "task_id",
        string="Tasks to add",
        help="Search and select tasks that are not yet on this budget Income.",
    )
    info = fields.Char(string="Hint", compute="_compute_info")

    @api.depends("mis_budget_id")
    def _compute_info(self):
        for wiz in self:
            existing = wiz._existing_task_ids()
            wiz.info = _(
                "Already on budget: %(count)s task(s). Select missing tasks below."
            ) % {"count": len(existing)}

    def _existing_task_ids(self):
        self.ensure_one()
        if not self.mis_budget_id:
            return []
        if "income_budget_line_ids" not in self.mis_budget_id._fields:
            return []
        return self.mis_budget_id.income_budget_line_ids.filtered(
            lambda l: not l.display_type and l.task_id
        ).mapped("task_id").ids

    def _task_domain(self):
        self.ensure_one()
        existing = self._existing_task_ids() or [0]
        domain = [("id", "not in", existing)]
        company = self.env.company
        if company and "company_id" in self.env["project.task"]._fields:
            domain.append(("company_id", "in", [False, company.id]))
        kw = (self.keyword or "").strip()
        if kw:
            domain = [
                "&",
                "|",
                ("name", "ilike", kw),
                ("display_name", "ilike", kw),
            ] + domain
        return domain

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        active_id = self.env.context.get("active_id") or self.env.context.get(
            "default_mis_budget_id"
        )
        if active_id and not res.get("mis_budget_id"):
            res["mis_budget_id"] = active_id
        return res

    @api.onchange("keyword", "mis_budget_id")
    def _onchange_keyword(self):
        """Exclude tasks already on budget; optional keyword filter."""
        return {"domain": {"task_ids": self._task_domain()}}

    def action_add_tasks(self):
        self.ensure_one()
        if not self.task_ids:
            raise UserError(_("Select at least one task to add."))
        mis = self.mis_budget_id
        if not mis:
            raise UserError(_("Budget is required."))

        if "income_budget_line_ids" not in mis._fields:
            raise UserError(_("Budget Income lines are not available until Tally is installed."))
        created = 0
        skipped = 0
        for task in self.task_ids:
            already = mis.income_budget_line_ids.filtered(
                lambda l, t=task: not l.display_type and l.task_id == t
            )
            if already:
                skipped += 1
                continue
            mis._erp_create_income_line_from_task(task)
            created += 1

        if hasattr(mis, "_reorganize_income_lines_by_inv_frequency"):
            mis._reorganize_income_lines_by_inv_frequency()

        return {
            "type": "ir.actions.act_window",
            "name": _("Budgets"),
            "res_model": "mis.budget",
            "res_id": mis.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(
                self.env.context,
                form_view_initial_mode="edit",
                cpa_budget_open_page="budget_income",
                cpa_budget_feed_notice=_(
                    "Add Task: %(created)s added, %(skipped)s already on budget."
                )
                % {"created": created, "skipped": skipped},
            ),
        }
