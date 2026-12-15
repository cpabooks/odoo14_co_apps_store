# -*- coding: utf-8 -*-
from odoo import fields, http
from odoo.http import request
import json


class ErpServicePlanningActions(http.Controller):

    @http.route("/erp_services/dashboard/set_user", type="json", auth="user")
    def dashboard_set_user(self, dashboard_id, user_id=False, scope=False, user_ids=None, **kwargs):
        if user_ids is not None or scope == "all":
            # Change User with one or more users (or All): kept for the next open (Abdus 2026-12-04).
            return request.env["erp.service.dashboard"].erp_dash_set_users(dashboard_id, user_ids, scope)
        dashboard = request.env["erp.service.dashboard"].browse(int(dashboard_id)).exists()
        if not dashboard:
            return {"ok": False}
        if scope == "all" or str(user_id) in ("all", "0", ""):
            dashboard.write({
                "assigned_scope": "all",
                "assigned_user_ids": [(5, 0, 0)],
            })
            return {"ok": True}
        user = request.env["res.users"].sudo().browse(int(user_id)).exists()
        if not user or user.share or not user.active:
            return {"ok": False}
        dashboard.write({"dashboard_user_id": user.id})
        return {"ok": True}

    @http.route("/erp_services/dashboard/<int:dashboard_id>/pending_print", type="http", auth="user")
    def dashboard_pending_print(self, dashboard_id, **kwargs):
        """Print Pending Task: open tasks / activities of the dashboard's selected users (print page)."""
        dashboard = request.env["erp.service.dashboard"].browse(dashboard_id).exists()
        if not dashboard:
            return request.not_found()
        # Popup values: ?date=YYYY-MM-DD&users=1,2 (or all)
        ctx = {}
        if kwargs.get("date"):
            try:
                ctx["erp_print_date"] = fields.Date.to_string(fields.Date.to_date(kwargs["date"]))
            except (TypeError, ValueError):
                pass
        users = (kwargs.get("users") or "").strip()
        if users:
            ctx["erp_print_user_ids"] = [] if users == "all" else [int(u) for u in users.split(",") if u.strip().isdigit()]
        dashboard = dashboard.with_context(**ctx)
        if kwargs.get("design") in ("p1", "p2"):
            pdf = dashboard._erp_print_design_pdf(kwargs["design"])
        else:
            pdf = dashboard._erp_print_as_pdf(dashboard._erp_pending_print_html(), landscape=False)
        return request.make_response(
            pdf,
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Disposition", 'inline; filename="Pending_Tasks.pdf"'),
            ],
        )

    @http.route("/erp_services/dashboard/<int:dashboard_id>/monthly_print", type="http", auth="user")
    def dashboard_monthly_print(self, dashboard_id, **kwargs):
        """Print Monthly Task: month-to-date hours for the dashboard's selected users."""
        dashboard = request.env["erp.service.dashboard"].browse(dashboard_id).exists()
        if not dashboard:
            return request.not_found()
        if kwargs.get("design") in ("m1", "m2"):
            pdf = dashboard._erp_print_design_pdf(kwargs["design"])
        else:
            pdf = dashboard._erp_print_as_pdf(dashboard._erp_monthly_print_html(), landscape=True)
        return request.make_response(
            pdf,
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Disposition", 'inline; filename="Monthly_Task.pdf"'),
            ],
        )

    @http.route("/erp_services/dashboard/vtf_xlsx", type="http", auth="user")
    def dashboard_vtf_xlsx(self, year=None, month=None, **kwargs):
        """VTF tab: one month of VAT filings as an Excel file (Excel button in the month header)."""
        from odoo import fields as odoo_fields
        from odoo.http import content_disposition
        today = odoo_fields.Date.context_today(request.env.user)
        try:
            year = int(year or today.year)
            month = int(month or today.month)
            if not 1 <= month <= 12:
                raise ValueError
        except (TypeError, ValueError):
            return request.not_found()
        filename, data = request.env["erp.service.dashboard"].erp_vtf_xlsx(year, month)
        return request.make_response(data, headers=[
            ("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("Content-Disposition", content_disposition(filename)),
        ])

    @http.route("/erp_services/dashboard/ct_filing/reset", type="json", auth="user")
    def dashboard_ct_filing_reset(self, until_date=False, **kwargs):
        """CT Filing tab: tasks due on / before the date -> due date one year ahead, Status To Do."""
        tasks = request.env["erp.service.dashboard"].erp_ct_filing_reset(until_date)
        for task in tasks:
            self.planning_task_update(task.id, "erp_task_status", "todo")
        tasks._erp_ct_filing_next_year()
        return {"ok": True, "count": len(tasks)}

    @http.route("/erp_services/planning/action/<string:model_key>/<int:record_id>/<string:action_key>", type="http", auth="user")
    def planning_action(self, model_key, record_id, action_key, **kwargs):
        model_map = {
            "activity": "mail.activity",
            "scope": "project.task.scope",
            "task": "project.task",
            "project": "project.project",
        }
        model_name = model_map.get(model_key)
        if not model_name or action_key not in ("done", "delete", "archive", "close", "cancel"):
            return request.make_response("", headers=[("Content-Type", "text/plain")])
        record = request.env[model_name].browse(record_id).exists()
        if record:
            record = record.sudo()
            if model_key == "activity":
                self._activity_action(record, action_key)
            elif model_key == "scope":
                self._scope_action(record, action_key)
            elif model_key == "task":
                self._task_action(record, action_key)
            elif model_key == "project":
                self._project_action(record, action_key)
        return request.make_response("", headers=[("Content-Type", "text/plain")])

    @http.route("/erp_services/planning/task/update", type="json", auth="user")
    def planning_task_update(self, task_id, field_name, value=False, **kwargs):
        task = request.env["project.task"].sudo().browse(int(task_id)).exists()
        if not task:
            return {"ok": False}
        if field_name == "state" and "state" in task._fields:
            label = self._apply_state_choice(task, value or "todo")
            self._sync_project_from_tasks(task.project_id)
            return {"ok": True, "label": label}
        if field_name == "scope_id" and "scope_id" in task._fields:
            task.write({"scope_id": int(value) if value else False})
            return {"ok": True, "label": task.scope_id.display_name or ""}
        if field_name == "name":
            task.write({"name": value or ""})
            return {"ok": True, "label": task.name or ""}
        if field_name == "amount" and "amount" in task._fields:
            task.write({"amount": float(value or 0.0)})
            return {
                "ok": True,
                "amount": task.amount or 0.0,
                "amount_per_year": getattr(task, "amount_per_year", 0.0) or 0.0,
                "amount_due": getattr(task, "amount_due", 0.0) or 0.0,
            }
        if field_name == "amount_paid" and "amount_paid" in task._fields:
            task.write({"amount_paid": float(value or 0.0)})
            return {
                "ok": True,
                "amount_paid": getattr(task, "amount_paid", 0.0) or 0.0,
                "amount_due": getattr(task, "amount_due", 0.0) or 0.0,
            }
        if field_name == "period" and "period" in task._fields:
            task.write({"period": value or False})
            return {
                "ok": True,
                "period": task.period or "",
                "amount_per_year": getattr(task, "amount_per_year", 0.0) or 0.0,
            }
        if field_name in ("last_action", "next_action") and field_name in task._fields:
            task.with_context(mail_notrack=True, tracking_disable=True).write({
                field_name: value or False,
            })
            return {"ok": True, "label": getattr(task, field_name, "") or ""}
        if field_name == "erp_task_status" and "erp_task_status" in task._fields:
            allowed = {
                "todo", "in_progress", "done", "hold", "follow_up",
                "cancelled", "undefined", "other",
            }
            status = (value or "todo").strip()
            if status not in allowed:
                return {"ok": False}
            stage_map = {
                "todo": "To Do",
                "in_progress": "In Progress",
                "done": "Done",
                "hold": "Hold",
                "follow_up": "Follow Up",
                "cancelled": "Cancelled",
                "undefined": "Undefined",
            }
            stage_name = stage_map.get(status)
            ctx = {
                "mail_notrack": True,
                "tracking_disable": True,
                "skip_erp_activity_stage_sync": True,
                "skip_activity_task_status": True,
            }
            if stage_name and hasattr(task, "_erp_apply_service_stage"):
                task.with_context(**ctx)._erp_apply_service_stage(stage_name)
            else:
                task.with_context(**ctx).write({"erp_task_status": status})
            task.invalidate_cache(["erp_task_status", "stage_id"])
            if task.erp_task_status != status:
                task.with_context(**ctx).write({"erp_task_status": status})
            label = dict(task._fields["erp_task_status"].selection).get(task.erp_task_status, status)
            return {
                "ok": True,
                "label": label,
                "status": task.erp_task_status or status,
                "is_done": task.erp_task_status == "done",
            }
        return {"ok": False}

    @http.route("/erp_services/planning/task/bulk_action", type="json", auth="user")
    def planning_task_bulk_action(self, task_ids=None, action_key=False, **kwargs):
        task_ids = [int(task_id) for task_id in (task_ids or []) if task_id]
        tasks = request.env["project.task"].sudo().browse(task_ids).exists()
        if not tasks or action_key not in ("done", "delete", "archive", "close", "cancel"):
            return {"ok": False}
        updated = 0
        for task in tasks:
            if action_key in ("done", "close"):
                if self._mark_task_done(task):
                    updated += 1
            else:
                self._task_action(task, action_key)
                updated += 1
        if action_key in ("done", "close") and not updated:
            return {"ok": False, "count": 0, "message": "Could not mark the selected tasks Done."}
        return {"ok": True, "count": updated}

    @http.route("/erp_services/planning/activity/update", type="json", auth="user")
    def planning_activity_update(self, activity_id, field_name, value=False, **kwargs):
        activity = request.env["mail.activity"].sudo().browse(int(activity_id)).exists()
        if not activity:
            return {"ok": False}
        if field_name == "state":
            label = self._apply_state_choice(activity, value or "todo")
            return {"ok": True, "label": label}
        return {"ok": False}

    @http.route("/erp_services/forecast/plan_reset_due_date", type="json", auth="user")
    def forecast_plan_reset_due_date(self, forecast_id, rows=None, paid_date=False, limit=8, skip_ids=None, section=None, **kwargs):
        forecast = request.env["erp.forecast"].browse(int(forecast_id)).exists()
        if not forecast or not paid_date:
            return {"ok": False, "count": 0, "remaining": 0}
        result = forecast.action_plan_reset_due_date(
            rows or [], paid_date, limit=limit, skip_ids=skip_ids, section=section,
        )
        if isinstance(result, dict):
            return result
        return {"ok": bool(result)}

    @http.route("/erp_services/forecast/plan_reset_backlog_preview", type="json", auth="user")
    def forecast_plan_reset_backlog_preview(self, forecast_id, paid_date=False, rows=None, section=None, **kwargs):
        forecast = request.env["erp.forecast"].browse(int(forecast_id)).exists()
        if not forecast or not paid_date:
            return {"ok": False, "count": 0}
        return forecast.action_plan_reset_backlog_preview(paid_date, rows=rows or None, section=section)

    @http.route("/erp_services/forecast/plan_payment_done", type="json", auth="user")
    def forecast_plan_payment_done(self, forecast_id, rows=None, **kwargs):
        forecast = request.env["erp.forecast"].browse(int(forecast_id)).exists()
        if not forecast:
            return {"ok": False}
        forecast.action_plan_mark_paid(rows or [])
        return {"ok": True}

    @http.route("/erp_services/forecast/plan_delete", type="json", auth="user")
    def forecast_plan_delete(self, forecast_id, rows=None, **kwargs):
        forecast = request.env["erp.forecast"].browse(int(forecast_id)).exists()
        if not forecast:
            return {"ok": False}
        forecast.action_plan_delete_selected(rows or [])
        return {"ok": True}

    @http.route("/erp_services/forecast/plan_update", type="json", auth="user")
    def forecast_plan_update(self, forecast_id, **kwargs):
        forecast = request.env["erp.forecast"].browse(int(forecast_id)).exists()
        if not forecast:
            return {"ok": False}
        forecast.action_forecast_plan_update_board()
        return {"ok": True}

    @http.route("/erp_services/planning/activity/bulk_action", type="json", auth="user")
    def planning_activity_bulk_action(self, activity_ids=None, action_key=False, **kwargs):
        activity_ids = [int(activity_id) for activity_id in (activity_ids or []) if activity_id]
        activities = request.env["mail.activity"].sudo().browse(activity_ids).exists()
        if not activities or action_key not in ("done", "delete", "archive", "close", "cancel"):
            return {"ok": False}
        for activity in activities:
            if action_key == "archive":
                self._activity_action(activity, "cancel")
            else:
                self._activity_action(activity, action_key)
        return {"ok": True, "count": len(activities.ids)}

    @http.route("/erp_services/planning/project/update", type="json", auth="user")
    def planning_project_update(self, project_id, field_name, value=False, **kwargs):
        project = request.env["project.project"].sudo().browse(int(project_id)).exists()
        if not project:
            return {"ok": False}
        if field_name == "state":
            label = self._apply_state_choice(project, value or "in_progress")
            return {"ok": True, "label": label}
        if field_name == "active" and "active" in project._fields:
            active = str(value).lower() in ("1", "true", "yes", "on")
            self._set_project_active(project, active)
            return {"ok": True, "label": "Active" if active else "Inactive"}
        return {"ok": False}

    @http.route("/erp_services/planning/project/bulk_action", type="json", auth="user")
    def planning_project_bulk_action(self, project_ids=None, action_key=False, **kwargs):
        project_ids = [int(project_id) for project_id in (project_ids or []) if project_id]
        projects = request.env["project.project"].sudo().browse(project_ids).exists()
        if not projects or action_key not in ("done", "delete", "archive", "close", "cancel"):
            return {"ok": False}
        for project in projects:
            self._project_action(project, action_key)
        return {"ok": True, "count": len(projects.ids)}

    @http.route("/erp_services/planning/reallocate_scope", type="json", auth="user")
    def planning_reallocate_scope(self, model_key, record_id, scope_id=False, **kwargs):
        record_id = int(record_id or 0)
        scope_id = int(scope_id) if scope_id else False
        if not record_id or model_key not in ("task", "project", "activity"):
            return {"ok": False}
        if model_key == "task":
            tasks = request.env["project.task"].sudo().browse(record_id).exists()
        elif model_key == "project":
            project = request.env["project.project"].sudo().browse(record_id).exists()
            tasks = request.env["project.task"].sudo().search([("project_id", "=", project.id)]) if project else request.env["project.task"]
        else:
            activity = request.env["mail.activity"].sudo().browse(record_id).exists()
            task = False
            if activity:
                if "task_id" in activity._fields and activity.task_id:
                    task = activity.task_id
                elif activity.res_model == "project.task" and activity.res_id:
                    task = request.env["project.task"].sudo().browse(activity.res_id).exists()
            tasks = task if task else request.env["project.task"]
        tasks = tasks.exists()
        if not tasks:
            return {"ok": False}
        if "scope_id" in tasks._fields:
            tasks.write({"scope_id": scope_id or False})
            return {"ok": True, "count": len(tasks.ids)}
        return {"ok": False}

    def _activity_action(self, activity, action_key):
        task = self._get_activity_task(activity)
        if action_key == "delete":
            activity.unlink()
            if task:
                self._sync_task_from_activities(task)
                self._sync_project_from_tasks(task.project_id)
            return
        if action_key in ("done", "close"):
            if hasattr(activity, "activity_done"):
                activity.activity_done()
            elif hasattr(activity, "_action_done"):
                activity._action_done()
            elif "state" in activity._fields:
                activity.write({"state": "done"})
            else:
                activity.write({"active": False})
            if task:
                self._sync_task_from_activities(task)
                self._sync_project_from_tasks(task.project_id)
            return
        if action_key == "cancel":
            if hasattr(activity, "activity_cancel"):
                activity.activity_cancel()
            elif hasattr(activity, "action_cancel"):
                activity.action_cancel()
            elif "state" in activity._fields:
                activity.write({"state": "cancel"})
            else:
                activity.write({"active": False})
            if task:
                self._sync_task_from_activities(task)
                self._sync_project_from_tasks(task.project_id)

    def _task_action(self, task, action_key):
        if action_key == "delete":
            project = task.project_id
            task.unlink()
            self._sync_project_from_tasks(project)
            return
        if action_key == "archive":
            self._set_task_active(task, False)
            return
        if action_key == "cancel":
            self._apply_state_choice(task, "hold")
            return
        if action_key in ("done", "close"):
            self._mark_task_done(task)

    def _mark_task_done(self, task):
        """Move the task onto the folded Done stage.

        Writing only ``state`` leaves ``stage_id`` open, so My Task (which
        lists unfolded stages) shows the same rows again after a refresh.
        Open activities are left as they are; Done is not pulled back to
        In Progress.
        """
        task = task.sudo().exists()
        if not task:
            return False
        project = task.project_id
        if project and "cpabooks_is_internal" in project._fields and project.cpabooks_is_internal:
            return False
        stage = False
        if hasattr(task, "_erp_service_stage_by_name"):
            stage = task._erp_service_stage_by_name("Done")
        if not stage:
            stage = request.env["project.task.type"].sudo().search([("name", "=", "Done")], limit=1)
        if not stage:
            return False
        if not stage.fold:
            stage.sudo().write({"fold": True})
        vals = {"stage_id": stage.id}
        if "state" in task._fields and "done" in dict(task._fields["state"].selection):
            vals["state"] = "done"
        task.with_context(
            skip_erp_activity_stage_sync=True,
            skip_activity_task_status=True,
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
        ).write(vals)
        return bool(task.stage_id.fold)

    def _scope_action(self, scope, action_key):
        if action_key != "delete":
            return
        tasks = request.env["project.task"].sudo().search([("scope_id", "=", scope.id)])
        if tasks:
            tasks.write({"scope_id": False})
        scope.unlink()

    def _project_action(self, project, action_key):
        if action_key == "delete":
            project.unlink()
            return
        if action_key == "archive":
            self._set_project_active(project, False)
            return
        if action_key == "cancel":
            self._apply_state_choice(project, "hold")
            return
        if action_key in ("done", "close"):
            self._apply_state_choice(project, "done")

    def _apply_state_choice(self, record, target_key):
        target_key = (target_key or "").strip().lower().replace("-", "_").replace(" ", "_")
        if target_key not in ("todo", "in_progress", "done", "hold"):
            target_key = "todo"
        label_map = {
            "todo": "Todo",
            "in_progress": "In Progress",
            "done": "Done",
            "hold": "Hold",
        }
        if target_key == "done":
            if record._name == "mail.activity":
                self._activity_action(record, "done")
            elif record._name == "project.project":
                self._set_project_family_state(record, "done")
            else:
                self._set_task_family_state(record, "done")
            return label_map[target_key]
        if target_key == "hold":
            if record._name == "mail.activity":
                self._activity_action(record, "cancel")
            elif record._name == "project.project":
                self._set_project_family_state(record, "hold")
            else:
                self._set_task_family_state(record, "hold")
            return label_map[target_key]
        if "state" in record._fields:
            candidates = {
                "todo": ("todo", "planned", "planning", "open", "new"),
                "in_progress": ("in_progress", "progress", "working", "ongoing", "active", "planned"),
            }
            selections = dict(record._fields["state"].selection)
            for candidate in candidates.get(target_key, (target_key,)):
                if candidate in selections:
                    record.write({"state": candidate})
                    if record._name == "project.project":
                        self._set_project_family_state(record, target_key, include_self=False)
                    elif record._name == "project.task":
                        self._set_task_family_state(record, target_key, include_self=False)
                    elif record._name == "mail.activity" and target_key in ("todo", "in_progress"):
                        task = self._get_activity_task(record)
                        if task:
                            self._set_task_family_state(task, "in_progress")
                    return label_map[target_key]
        if target_key == "in_progress":
            self._write_selection_or_stage(record, "in_progress", ("In Progress", "Progress", "Ongoing", "Open"))
        else:
            self._write_selection_or_stage(record, "todo", ("To Do", "Todo", "New", "Open", "Planned"))
        if record._name == "project.project":
            self._set_project_family_state(record, target_key, include_self=False)
        elif record._name == "project.task":
            self._set_task_family_state(record, target_key, include_self=False)
        elif record._name == "mail.activity" and target_key in ("todo", "in_progress"):
            task = self._get_activity_task(record)
            if task:
                self._set_task_family_state(task, "in_progress")
        return label_map[target_key]

    def _get_activity_task(self, activity):
        if not activity:
            return request.env["project.task"]
        if "task_id" in activity._fields and activity.task_id:
            return activity.task_id.sudo()
        if activity.res_model == "project.task" and activity.res_id:
            return request.env["project.task"].sudo().browse(activity.res_id).exists()
        return request.env["project.task"]

    def _get_task_activities(self, task):
        Activity = request.env["mail.activity"].sudo().with_context(active_test=False)
        domain = []
        if "task_id" in Activity._fields:
            domain = [("task_id", "=", task.id)]
        else:
            domain = [("res_model", "=", "project.task"), ("res_id", "=", task.id)]
        return Activity.search(domain)

    def _set_task_active(self, task, active):
        task = task.sudo().exists()
        if not task:
            return
        if "active" in task._fields:
            task.write({"active": bool(active)})
        activities = self._get_task_activities(task)
        if activities and "active" in activities._fields:
            activities.write({"active": bool(active)})
        if task.project_id:
            self._sync_project_from_tasks(task.project_id)

    def _set_project_active(self, project, active):
        project = project.sudo().exists()
        if not project:
            return
        active = bool(active)
        if "active" in project._fields:
            project.write({"active": active})
        tasks = request.env["project.task"].sudo().with_context(active_test=False).search([("project_id", "=", project.id)])
        if tasks and "active" in tasks._fields:
            tasks.write({"active": active})
        activities = request.env["mail.activity"].sudo().with_context(active_test=False).search([("res_model", "=", "project.task"), ("res_id", "in", tasks.ids)])
        if "task_id" in request.env["mail.activity"]._fields:
            activities |= request.env["mail.activity"].sudo().with_context(active_test=False).search([("task_id", "in", tasks.ids)])
        activities = activities.exists()
        if activities and "active" in activities._fields:
            activities.write({"active": active})

    def _set_task_family_state(self, task, target_key, include_self=True):
        task = task.sudo().exists()
        if not task:
            return
        if include_self:
            self._write_state_value(task, target_key)
        self._set_task_active(task, True)
        activities = self._get_task_activities(task)
        for activity in activities:
            self._write_state_value(activity, target_key)
            if "active" in activity._fields:
                activity.write({"active": True})
        if task.project_id:
            if target_key in ("todo", "in_progress"):
                self._write_state_value(task.project_id, "in_progress")
                self._set_project_active(task.project_id, True)
            else:
                self._sync_project_from_tasks(task.project_id)

    def _set_project_family_state(self, project, target_key, include_self=True):
        project = project.sudo().exists()
        if not project:
            return
        if include_self:
            self._write_state_value(project, target_key)
        self._set_project_active(project, True)
        tasks = request.env["project.task"].sudo().with_context(active_test=False).search([("project_id", "=", project.id)])
        for task in tasks:
            self._write_state_value(task, target_key)
            if "active" in task._fields:
                task.write({"active": True})
            activities = self._get_task_activities(task)
            for activity in activities:
                self._write_state_value(activity, target_key)
                if "active" in activity._fields:
                    activity.write({"active": True})

    def _write_state_value(self, record, target_key):
        target_key = (target_key or "todo").strip().lower().replace("-", "_").replace(" ", "_")
        if record._name == "mail.activity":
            if target_key == "hold":
                self._activity_action(record, "cancel")
                return
            if target_key == "done":
                self._activity_action(record, "done")
                return
        if target_key == "hold":
            self._write_selection_or_stage(record, "cancel", ("Hold", "On Hold", "Cancelled", "Cancel"))
            return
        if target_key == "done":
            self._write_selection_or_stage(record, "done", ("Done", "Closed"))
            return
        if target_key == "in_progress":
            self._write_selection_or_stage(record, "in_progress", ("In Progress", "Progress", "Ongoing", "Open", "Active"))
            return
        self._write_selection_or_stage(record, "todo", ("To Do", "Todo", "New", "Open", "Planned"))

    def _sync_task_from_activities(self, task):
        task = task.sudo().exists()
        if not task:
            return
        # Prefer shared ERP rule: open activities → In Progress; all closed → Done.
        if hasattr(task, "_erp_sync_stage_from_activities"):
            task._erp_sync_stage_from_activities()
            return
        activities = self._get_task_activities(task).filtered(lambda a: getattr(a, "active", True))
        if not activities:
            return
        states = [self._normalize_state_key(getattr(activity, "state", False) or "") for activity in activities]
        states = [state for state in states if state]
        if not states:
            return
        if any(state in ("todo", "in_progress") for state in states):
            self._write_state_value(task, "in_progress")
            self._set_task_active(task, True)
        elif all(state == "done" for state in states):
            self._write_state_value(task, "done")
        elif any(state == "hold" for state in states):
            self._write_state_value(task, "hold")

    def _sync_project_from_tasks(self, project):
        project = project.sudo().exists()
        if not project:
            return
        tasks = request.env["project.task"].sudo().with_context(active_test=False).search([("project_id", "=", project.id)])
        live_tasks = tasks.filtered(lambda t: getattr(t, "active", True))
        if not live_tasks:
            return
        states = [self._normalize_state_key(getattr(task, "state", False) or getattr(task.project_state_id, "name", False) or "") for task in live_tasks]
        states = [state for state in states if state]
        if not states:
            return
        if any(state in ("todo", "in_progress") for state in states):
            self._write_state_value(project, "in_progress")
            self._set_project_active(project, True)
        elif all(state == "done" for state in states):
            self._write_state_value(project, "done")
        elif any(state == "hold" for state in states):
            self._write_state_value(project, "hold")

    def _normalize_state_key(self, value):
        token = (value or "").strip().lower().replace("-", "_").replace(" ", "_")
        if token in ("todo", "to_do", "planned", "planning", "open", "new", "pending", "no_status"):
            return "todo"
        if token in ("in_progress", "progress", "working", "ongoing", "active"):
            return "in_progress"
        if token in ("done", "closed", "close", "complete", "completed"):
            return "done"
        if token in ("hold", "on_hold", "waiting", "blocked", "cancel", "cancelled", "archive", "archived"):
            return "hold"
        return False

    def _write_selection_or_stage(self, record, value, stage_names):
        if "state" in record._fields:
            selections = dict(record._fields["state"].selection)
            if value in selections:
                record.write({"state": value})
                return True
        if "stage_id" in record._fields:
            stage = request.env[record._fields["stage_id"].comodel_name].sudo().search(
                [("name", "in", list(stage_names))],
                limit=1,
            )
            if stage:
                record.write({"stage_id": stage.id})
                return True
        if "project_state_id" in record._fields:
            stage = request.env[record._fields["project_state_id"].comodel_name].sudo().search(
                [("name", "in", list(stage_names))],
                limit=1,
            )
            if stage:
                record.write({"project_state_id": stage.id})
                return True
        return False
