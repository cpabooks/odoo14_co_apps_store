# -*- coding: utf-8 -*-
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

STANDARD_STAGE_NAMES = ("To Do", "Pending", "Done", "Hold", "Cancelled")

ERP_STAGE_XMLIDS = {
    "To Do": "co_erp_tally.erp_service_stage_todo",
    "Pending": "co_erp_tally.erp_service_stage_in_progress",
    "Done": "co_erp_tally.erp_service_stage_done",
    "Hold": "co_erp_tally.erp_service_stage_hold",
    "Cancelled": "co_erp_tally.erp_service_stage_cancelled",
}

STAGE_META = {
    "To Do": (10, False),
    "Pending": (20, False),
    "Done": (30, True),
    "Hold": (40, False),
    "Cancelled": (50, True),
}

LEGACY_STAGE_MAP = {
    "undefined": "To Do",
    "no activity": "To Do",
    "main task": "To Do",
    "sub task": "To Do",
    "to do": "To Do",
    "todo": "To Do",
    "to-do": "To Do",
    "in progress": "Pending",
    "pending": "Pending",
    "rts": "Pending",
    "out brand": "Pending",
    "robii to robii": "Pending",
    "under progress": "Pending",
    "this week": "Pending",
    "this year": "Pending",
    "this month": "Hold",
    "new": "To Do",
    "follow up": "Pending",
    "x10": "To Do",
    "x11": "To Do",
    "xxx": "To Do",
    "hold": "Hold",
    "on hold": "Hold",
    "done": "Done",
    "completed": "Done",
    "complete": "Done",
    "task competed": "Done",
    "task completed": "Done",
    "cancelled": "Cancelled",
    "canceled": "Cancelled",
    "cancel": "Cancelled",
    "pending docs": "Pending",
}

STAGE_TO_STATE = {
    "To Do": "todo",
    "Pending": "pending",
    "Done": "done",
    "Hold": "hold",
    "Cancelled": "cancelled",
}


class ProjectProject(models.Model):
    _inherit = "project.project"

    @api.model
    def cpabooks_normalize_task_stages_global(self):
        """Five task statuses only; legacy stages and empty stage_id -> To Do."""
        TaskType = self.env["project.task.type"].sudo()
        Task = self.env["project.task"].sudo().with_context(active_test=False)
        if not TaskType:
            return True

        by_name = {}
        for name in STANDARD_STAGE_NAMES:
            stage = False
            xmlid = ERP_STAGE_XMLIDS.get(name)
            if xmlid:
                stage = self.env.ref(xmlid, raise_if_not_found=False)
                if stage and stage._name != "project.task.type":
                    stage = False
            if not stage:
                stage = TaskType.search([("name", "=", name)], order="id", limit=1)
            if not stage and name == "Pending":
                legacy = TaskType.search([("name", "=", "In Progress")], order="id", limit=1)
                if legacy:
                    legacy.name = "Pending"
                    stage = legacy
            if not stage:
                sequence, fold = STAGE_META[name]
                stage = TaskType.create({"name": name, "sequence": sequence, "fold": fold})
            else:
                sequence, fold = STAGE_META[name]
                write_vals = {"sequence": sequence, "fold": fold, "active": True}
                if name == "Pending" and stage.name != "Pending":
                    write_vals["name"] = "Pending"
                stage.write(write_vals)
            by_name[name] = stage

        canonical_ids = [stage.id for stage in by_name.values()]
        for name, canonical in by_name.items():
            for duplicate in TaskType.search([("name", "=", name), ("id", "!=", canonical.id)]):
                tasks = Task.search([("stage_id", "=", duplicate.id)])
                if tasks:
                    tasks.write({"stage_id": canonical.id})
                duplicate.write({"active": False})

        for stage in TaskType.search([("id", "not in", canonical_ids)]):
            target_name = LEGACY_STAGE_MAP.get((stage.name or "").strip().lower()) or "To Do"
            target = by_name[target_name]
            tasks = Task.search([("stage_id", "=", stage.id)])
            if tasks:
                tasks.write({"stage_id": target.id})
            write_vals = {"active": False}
            if "project_ids" in stage._fields:
                write_vals["project_ids"] = [(5, 0, 0)]
            stage.write(write_vals)

        todo = by_name["To Do"]
        without_stage = Task.search([("stage_id", "=", False)])
        if without_stage:
            without_stage.write({"stage_id": todo.id})

        if "project_ids" in TaskType._fields:
            project_ids = self.sudo().search([]).ids
            for stage in by_name.values():
                stage.write({"project_ids": [(6, 0, project_ids)]})

        if "state" in Task._fields:
            for stage_name, state_key in STAGE_TO_STATE.items():
                stage = by_name[stage_name]
                tasks = Task.search([("stage_id", "=", stage.id)])
                wrong_state = tasks.filtered(lambda task: task.state != state_key)
                if wrong_state:
                    wrong_state.write({"state": state_key})
            legacy_state = Task.search([("state", "=", "in_progress")])
            if legacy_state:
                legacy_state.write({"state": "pending"})

        _logger.info("CPABooks Project: normalized task stages to %s", ", ".join(STANDARD_STAGE_NAMES))
        return True
