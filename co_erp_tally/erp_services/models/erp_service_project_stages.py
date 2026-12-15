# -*- coding: utf-8 -*-
"""ERP Services task stages — preserve user-created statuses; prevent new duplicates."""

import logging
import re

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ProjectTaskType(models.Model):
    _inherit = "project.task.type"

    @api.model
    def _erp_service_canonical_stage_records(self):
        if hasattr(self, "_cpabooks_canonical_stage_records"):
            return self._cpabooks_canonical_stage_records()
        return self.browse()

    @api.model
    def _erp_stage_norm_name(self, name):
        """Normalize '1. To Do' / 'To Do' / 'todo' for duplicate checks."""
        token = (name or "").strip().lower()
        token = re.sub(r"^\d+[\.\)]\s*", "", token)
        token = re.sub(r"[\s\-_]+", " ", token).strip()
        return token

    @api.model
    def _erp_service_all_project_ids(self):
        if "project_ids" not in self._fields:
            return []
        return self.env["project.project"].sudo().with_context(active_test=False).search([]).ids

    def _erp_service_link_stages_all_projects(self, stages=None):
        """Custom statuses must appear on every task — link stage to all projects."""
        if "project_ids" not in self._fields:
            return
        all_pids = self._erp_service_all_project_ids()
        if not all_pids:
            return
        for stage in (stages or self):
            missing = set(all_pids) - set(stage.project_ids.ids)
            if missing:
                stage.with_context(skip_erp_stage_global_link=True).write({
                    "project_ids": [(4, pid) for pid in missing],
                })

    def _erp_service_find_stage_by_name(self, name):
        """Return an existing stage matching exact or normalized name (first match)."""
        name = (name or "").strip()
        if not name:
            return self.browse()
        key = name.lower()
        norm = self._erp_stage_norm_name(name)
        for stage in self.sudo().with_context(active_test=False).search([]):
            sname = (stage.name or "").strip()
            if sname.lower() == key:
                return stage
            if norm and self._erp_stage_norm_name(sname) == norm:
                return stage
        return self.browse()

    def _load_records_create(self, values):
        """Reuse existing stages so XML install does not clash with init()/DB defaults.

        ``init()`` / ``_erp_service_ensure_default_stages`` may already create
        ``1. To Do``, ``Hold``, etc. before data XML runs; project also ships
        ``In Progress`` / ``Done`` / ``Cancelled``. Bind xmlids to those rows
        instead of creating duplicates (which the create() guard would block).
        """
        if not values:
            return self.browse()
        result = []
        to_create = []
        to_create_idx = []
        for vals in values:
            found = self._erp_service_find_stage_by_name(vals.get("name"))
            if found:
                write_vals = {
                    key: vals[key]
                    for key in ("name", "sequence", "fold")
                    if key in vals and found[key] != vals[key]
                }
                if write_vals:
                    found.with_context(
                        skip_erp_stage_dup_check=True,
                        skip_erp_stage_global_link=True,
                    ).write(write_vals)
                result.append(found)
            else:
                to_create_idx.append(len(result))
                result.append(None)
                to_create.append(vals)
        if to_create:
            created = super()._load_records_create(to_create)
            for pos, rec in zip(to_create_idx, created):
                result[pos] = rec
        return self.browse([rec.id for rec in result])

    @api.model_create_multi
    def create(self, vals_list):
        # UI/API: block duplicate Status names. XML install (`module` in context)
        # reuses the existing row (same order as vals_list so xmlids stay aligned).
        xml_load = bool(self.env.context.get("module"))
        if self.env.context.get("skip_erp_stage_dup_check"):
            stages = super().create(vals_list)
        else:
            existing = self.sudo().with_context(active_test=False).search([])
            existing_exact = {(s.name or "").strip().lower() for s in existing}
            existing_norm = {
                self._erp_stage_norm_name(s.name)
                for s in existing
                if self._erp_stage_norm_name(s.name)
            }
            result = []
            to_create = []
            to_create_idx = []
            for vals in vals_list:
                name = (vals.get("name") or "").strip()
                key = name.lower()
                norm = self._erp_stage_norm_name(name) if name else ""
                is_dup = name and (key in existing_exact or (norm and norm in existing_norm))
                if is_dup and xml_load:
                    found = self._erp_service_find_stage_by_name(name)
                    if found:
                        result.append(found)
                        continue
                if is_dup:
                    raise UserError(
                        _("Status '%s' already exists. Duplicate statuses are not allowed.")
                        % name
                    )
                if name:
                    existing_exact.add(key)
                    if norm:
                        existing_norm.add(norm)
                to_create_idx.append(len(result))
                result.append(None)
                to_create.append(vals)
            if to_create:
                created = super().create(to_create)
                for pos, rec in zip(to_create_idx, created):
                    result[pos] = rec
            stages = self.browse([rec.id for rec in result])
        if not self.env.context.get("skip_erp_stage_global_link"):
            stages._erp_service_link_stages_all_projects(stages)
        return stages


class ProjectProject(models.Model):
    _inherit = "project.project"

    @api.model
    def cpabooks_normalize_task_stages_global(self):
        """Ensure core stages exist; never deactivate custom statuses like Payment Pending."""
        TaskType = self.env["project.task.type"].sudo()
        Task = self.env["project.task"].sudo().with_context(active_test=False)
        if hasattr(TaskType, "_erp_service_ensure_default_stages"):
            TaskType._erp_service_ensure_default_stages()
        core_names = [
            "Undefined",
            "1. To Do",
            "To Do",
            "In Progress",
            "Pending",
            "Done",
            "Hold",
            "Follow Up",
            "Cancelled",
        ]
        for name in core_names:
            if not TaskType.search([("name", "=", name)], limit=1):
                # Skip if normalized duplicate already exists (e.g. "1. To Do" covers "To Do")
                if hasattr(TaskType, "_erp_stage_norm_name"):
                    norm = TaskType._erp_stage_norm_name(name)
                    if TaskType.search([]).filtered(
                        lambda s, n=norm: TaskType._erp_stage_norm_name(s.name) == n
                    )[:1]:
                        continue
                fold = False
                if hasattr(TaskType, "_erp_service_fold_value"):
                    fold_val = TaskType._erp_service_fold_value(name)
                    if fold_val is not None:
                        fold = fold_val
                TaskType.with_context(skip_erp_stage_dup_check=True).create(
                    {"name": name, "sequence": 10, "fold": fold}
                )
        todo = TaskType.search(
            [("name", "in", ["1. To Do", "To Do", "Todo"])],
            order="id",
            limit=1,
        )
        if todo:
            without_stage = Task.search([("stage_id", "=", False)])
            if without_stage:
                without_stage.write({"stage_id": todo.id})
        used_stages = Task.search([("stage_id", "!=", False)]).mapped("stage_id")
        wrongly_archived = used_stages.filtered(lambda stage: not stage.active)
        if wrongly_archived:
            wrongly_archived.write({"active": True})
            _logger.info(
                "CPABooks ERP Services: reactivated %s custom task stage(s) still in use",
                len(wrongly_archived),
            )
        TaskType._erp_service_link_stages_all_projects(
            TaskType.with_context(active_test=False).search([("active", "=", True)])
        )
        _logger.info(
            "CPABooks ERP Services: ensured core task stages (custom statuses preserved)"
        )
        return True

    @api.model
    def erp_service_normalize_task_stages_global(self):
        return self.cpabooks_normalize_task_stages_global()
