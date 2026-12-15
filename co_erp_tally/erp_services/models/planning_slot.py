# -*- coding: utf-8 -*-
"""Optional OEEL planning.slot soft-patch (loaded via ProjectTask._register_hook).

Do not hard-import this module from models/__init__.py — Community DBs have no
planning.slot. Registry hook installs the same API when the model exists.
"""
from odoo.tools.sql import column_exists


def install_planning_slot_soft_constraint(env):
    """Replace project_forecast ValidationError with auto-repair (inactive tasks safe)."""
    if "planning.slot" not in env:
        return
    Slot = env["planning.slot"]
    SlotModel = type(Slot)

    if getattr(SlotModel, "_cpabooks_soft_task_project_constraint", False):
        return

    def _repair_task_project_mismatch(self, slot_ids=None):
        """Align slots with task.project_id (active or inactive)."""
        if "project.task" not in self.env:
            return
        if not (
            column_exists(self.env.cr, "planning_slot", "task_id")
            and column_exists(self.env.cr, "planning_slot", "project_id")
            and column_exists(self.env.cr, "project_task", "project_id")
        ):
            return

        slot_filter = ""
        params = []
        if slot_ids:
            slot_filter = "AND slot.id IN %s"
            params.append(tuple(slot_ids))

        fixed_ids = []
        # Include inactive tasks — OEEL uses project.tasks (active_test) and falsely fails.
        self.env.cr.execute(
            f"""
            UPDATE planning_slot AS slot
               SET project_id = task.project_id
              FROM project_task AS task
             WHERE slot.task_id = task.id
               AND task.project_id IS NOT NULL
               AND (
                   slot.project_id IS NULL
                   OR slot.project_id IS DISTINCT FROM task.project_id
               )
               {slot_filter}
         RETURNING slot.id
            """,
            params,
        )
        fixed_ids.extend(row[0] for row in self.env.cr.fetchall())

        self.env.cr.execute(
            f"""
            UPDATE planning_slot AS slot
               SET task_id = NULL
             WHERE slot.task_id IS NOT NULL
               AND NOT EXISTS (
                   SELECT 1
                     FROM project_task AS task
                    WHERE task.id = slot.task_id
                      AND task.project_id IS NOT NULL
               )
               {slot_filter}
         RETURNING slot.id
            """,
            params,
        )
        fixed_ids.extend(row[0] for row in self.env.cr.fetchall())

        if fixed_ids:
            self.invalidate_cache(fnames=["project_id", "task_id"], ids=list(set(fixed_ids)))

    def _check_task_in_project(self):
        """Never raise — repair mismatch (OEEL project_forecast blocks CPT/task saves)."""
        self._repair_task_project_mismatch(slot_ids=self.ids or None)

    SlotModel._repair_task_project_mismatch = _repair_task_project_mismatch
    SlotModel._check_task_in_project = _check_task_in_project
    SlotModel._cpabooks_soft_task_project_constraint = True
