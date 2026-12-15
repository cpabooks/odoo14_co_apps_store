# -*- coding: utf-8 -*-
import logging

from odoo import http
from odoo.http import request

from .erp_service_planning_actions import ErpServicePlanningActions

_logger = logging.getLogger(__name__)

TO_APPROVE_TASK_STATUSES = ("todo", "in_progress", "done", "hold", "follow_up", "cancelled")
TO_APPROVE_ACTIVITY_STATUSES = ("done", "open", "cancel")


class ErpDoneApprovalController(http.Controller):

    @http.route("/erp_services/dashboard/to_approve/approve", type="json", auth="user")
    def to_approve_mark(self, keys=None, **kwargs):
        return request.env["erp.service.dashboard"].erp_approve_done_keys(keys or [])

    @http.route("/erp_services/dashboard/to_check/check", type="json", auth="user")
    def to_check_mark(self, keys=None, **kwargs):
        return request.env["erp.service.dashboard"].erp_check_done_keys(keys or [])

    @http.route("/erp_services/dashboard/to_check/reset", type="json", auth="user")
    def to_check_reset(self, until_date=False, **kwargs):
        return request.env["erp.service.dashboard"].erp_reset_done_checks(until_date)

    @http.route("/erp_services/dashboard/to_approve/reset", type="json", auth="user")
    def to_approve_reset(self, until_date=False, **kwargs):
        return request.env["erp.service.dashboard"].erp_reset_done_approvals(until_date)

    @http.route("/erp_services/dashboard/to_approve/set_status", type="json", auth="user")
    def to_approve_set_status(self, changes=None, **kwargs):
        """Manual save of the To Approve Status column.

        The dashboard keeps Status changes in the browser and sends them here
        only when the user presses SAVE. Each change is
        ``{"key": "activity:<id>" | "task:<id>", "status": <value>}``.
        """
        planning = ErpServicePlanningActions()
        Dashboard = request.env["erp.service.dashboard"]
        count = 0
        failed = []
        for change in changes or []:
            change = change or {}
            key = str(change.get("key") or "")
            status = str(change.get("status") or "").strip()
            activities, tasks = Dashboard._erp_approval_records([key])
            ok = False
            try:
                with request.env.cr.savepoint():
                    if activities:
                        ok = self._to_approve_activity_status(planning, activities[:1], status)
                    elif tasks:
                        ok = self._to_approve_task_status(planning, tasks[:1], status)
            except Exception:
                _logger.exception("To Approve status change failed for %s -> %s", key, status)
                ok = False
            if ok:
                count += 1
            else:
                failed.append(key)
        if failed:
            return {
                "ok": False,
                "count": count,
                "failed": failed,
                "message": "%s row(s) could not change Status." % len(failed),
            }
        return {"ok": True, "count": count}

    def _to_approve_task_status(self, planning, task, status):
        if status not in TO_APPROVE_TASK_STATUSES:
            return False
        if task.erp_task_status == status:
            return True
        res = planning.planning_task_update(task.id, "erp_task_status", status)
        return bool(res and res.get("ok"))

    def _to_approve_activity_status(self, planning, activity, status):
        if status not in TO_APPROVE_ACTIVITY_STATUSES:
            return False
        if status == "done":
            return True
        if status == "cancel":
            planning._activity_action(activity, "cancel")
            return activity.state == "cancel"
        # Reopen: back to an open state that matches the due date.
        if activity.date_deadline:
            state = activity._compute_state_from_date(activity.date_deadline, activity.user_id.sudo().tz)
        else:
            state = "planned"
        activity.with_context(active_test=False).write({"active": True, "state": state})
        task = planning._get_activity_task(activity)
        if task:
            planning._sync_task_from_activities(task)
            planning._sync_project_from_tasks(task.project_id)
        return activity.state not in ("done", "cancel")
