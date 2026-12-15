# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.tools import html_escape


class MailActivityDoneApproval(models.Model):
    _inherit = "mail.activity"

    erp_dashboard_checked = fields.Boolean(string="Dashboard Checked", default=False, index=True)
    erp_dashboard_checked_on = fields.Datetime(string="Dashboard Checked On")
    erp_dashboard_approved = fields.Boolean(string="Dashboard Approved", default=False, index=True)
    erp_dashboard_approved_on = fields.Datetime(string="Dashboard Approved On")


class ProjectTaskDoneApproval(models.Model):
    _inherit = "project.task"

    erp_dashboard_checked = fields.Boolean(string="Dashboard Checked", default=False, index=True)
    erp_dashboard_checked_on = fields.Datetime(string="Dashboard Checked On")
    erp_dashboard_approved = fields.Boolean(string="Dashboard Approved", default=False, index=True)
    erp_dashboard_approved_on = fields.Datetime(string="Dashboard Approved On")


# Status choices on the To Approve tab. A change is only kept in the browser
# until the user presses SAVE (manual save), see erp_service_dashboard_form.js.
TO_APPROVE_ACTIVITY_STATUS = [
    ("done", "Done"),
    ("open", "Open (reopen)"),
    ("cancel", "Cancelled"),
]
TO_APPROVE_TASK_STATUS = [
    ("todo", "Pending"),
    ("in_progress", "In Progress"),
    ("done", "Done"),
    ("cancelled", "Cancelled"),
]


class ErpServiceDashboardToApprove(models.TransientModel):
    _inherit = "erp.service.dashboard"

    to_check_html = fields.Html(compute="_compute_to_check_html", sanitize=False)
    to_approve_html = fields.Html(compute="_compute_to_approve_html", sanitize=False)

    def _compute_to_check_html(self):
        for dashboard in self:
            dashboard.to_check_html = dashboard._build_to_approve_html(stage="check")

    def _compute_to_approve_html(self):
        for dashboard in self:
            dashboard.to_approve_html = dashboard._build_to_approve_html(stage="approve")

    def _matrix_user(self, stage):
        """Approval Matrix (Settings): Checked by for To Check, Approved by for To Approve."""
        config = self.env["erp.service.ui.configuration"].sudo().get_default_config()
        if not config:
            return self.env["res.users"]
        return config.checked_by_user_id if stage == "check" else config.approved_by_user_id

    def _to_approve_rows(self, stage="approve"):
        """Done activities and tasks.

        stage "check":   done, not checked yet (To Check tab, first step after Done).
        stage "approve": done and checked, not approved yet (To Approve tab).
        Selected user = the matrix Checked by / Approved by -> every row of that step,
        otherwise only that user's rows (or all with Change User = all).
        """
        self.ensure_one()
        rows = []
        Activity = self.env["mail.activity"].sudo()
        Task = self.env["project.task"].sudo()
        if "erp_dashboard_approved" not in Activity._fields:
            return rows
        show_all = self.assigned_scope == "all"
        user_ids = [] if show_all else self._selected_user_ids()
        matrix_user = self._matrix_user(stage)
        if matrix_user and matrix_user.id in (user_ids or []):
            show_all = True
        checked = stage != "check"
        activity_domain = [
            ("state", "=", "done"),
            ("erp_dashboard_checked", "=", checked),
            ("erp_dashboard_approved", "=", False),
        ]
        if not show_all:
            # To Approve shows only the selected Change User's rows.
            activity_domain.append(("user_id", "in", user_ids or [0]))
        activities = Activity.with_context(active_test=False).search(activity_domain)
        for activity in activities:
            name = activity.summary or activity.display_name or "-"
            user = activity.user_id.display_name if activity.user_id else "-"
            project = self._get_activity_project_name(activity)
            aging = self._aging_days(activity.date_deadline)
            rows.append({
                "key": "activity:%s" % activity.id,
                "kind": "Activity",
                "status": "done",
                "name": name,
                "user": user or "-",
                "project": project or "-",
                "date": fields.Date.to_string(activity.date_deadline) if activity.date_deadline else "-",
                "aging": aging,
                "done_on": self._erp_ta_done_date(
                    activity, activity.erp_done_on if "erp_done_on" in activity._fields else False),
                "url": self._record_url("mail.activity", activity.id),
            })
        if "erp_dashboard_approved" in Task._fields and "erp_task_status" in Task._fields:
            task_domain = [
                ("erp_task_status", "=", "done"),
                ("erp_dashboard_checked", "=", checked),
                ("erp_dashboard_approved", "=", False),
            ]
            if not show_all:
                role_fields = [
                    name for name in ("user_id", "user_ids", "erp_process_by_id", "erp_checked_by_id", "erp_approved_by_id")
                    if name in Task._fields
                ]
                task_domain += ["|"] * (len(role_fields) - 1) + [(name, "in", user_ids or [0]) for name in role_fields]
            tasks = Task.search(task_domain)
            for task in tasks:
                users = task.user_id.display_name if task.user_id else ""
                if not users and "user_ids" in task._fields and task.user_ids:
                    users = ", ".join(task.user_ids.mapped("display_name"))
                rows.append({
                    "kind": "Task",
                    "key": "task:%s" % task.id,
                    "status": task.erp_task_status or "done",
                    "name": task.name or task.display_name or "-",
                    "user": users or "-",
                    "project": task.project_id.display_name if task.project_id else "-",
                    "date": fields.Date.to_string(task.date_deadline) if task.date_deadline else "-",
                    "aging": self._task_aging_days(task),
                    "done_on": self._erp_ta_done_date(task, task.date_end if "date_end" in task._fields else False),
                    "url": self._record_url("project.task", task.id),
                })
        # Newest done date first, so the date groups read today -> older (Abdus 2026-12-14)
        rows.sort(key=lambda row: (row["kind"], row["name"] or ""))
        rows.sort(key=lambda row: -(row.get("done_on") or fields.Date.to_date("1970-01-01")).toordinal())
        return rows

    def _erp_ta_local_date(self, value):
        if not value:
            return False
        return fields.Datetime.context_timestamp(self, fields.Datetime.to_datetime(value)).date()

    def _erp_ta_done_date(self, record, done_value):
        """Done date, never later than the record's last save (old rows got the due date as Done On)."""
        done = self._erp_ta_local_date(done_value)
        saved = self._erp_ta_local_date(record.write_date)
        if not done or (saved and done > saved):
            return saved
        return done

    def _erp_ta_own_mode(self, stage):
        """True = the selected user only sees their own rows (not the matrix checker/approver, not All Users)."""
        if self.assigned_scope == "all":
            return False
        matrix_user = self._matrix_user(stage)
        return not (matrix_user and matrix_user.id in self._selected_user_ids())

    def _erp_ta_can_act(self, stage):
        """Checked / Approved buttons: matrix user, or an admin looking at someone else's rows."""
        if not self._erp_ta_own_mode(stage):
            return True
        user = self.env.user
        if user == self._matrix_user(stage):
            return True
        return user.has_group("base.group_system") and user.id not in self._selected_user_ids()

    @api.model
    def _to_approve_status_select(self, row):
        choices = TO_APPROVE_TASK_STATUS if row["kind"] == "Task" else TO_APPROVE_ACTIVITY_STATUS
        saved = row.get("status") or "done"
        options = "".join(
            "<option value='%s'%s>%s</option>" % (
                html_escape(value),
                " selected='selected'" if value == saved else "",
                html_escape(label),
            )
            for value, label in choices
        )
        return (
            "<select class='o_erp_to_approve_status' data-key='%s' data-saved='%s' disabled='disabled'"
            " title='Click EDIT, change Status, then SAVE'>%s</select>" % (
                html_escape(row["key"]),
                html_escape(saved),
                options,
            )
        )

    def _build_to_approve_html(self, stage="approve"):
        self.ensure_one()
        is_check = stage == "check"
        matrix_user = self._matrix_user(stage)
        body = []
        rows = self._to_approve_rows(stage)
        counts = {}
        for row in rows:
            counts[row.get("done_on")] = counts.get(row.get("done_on"), 0) + 1
        today = fields.Date.context_today(self)
        last_day = "unset"
        for index, row in enumerate(rows, start=1):
            day = row.get("done_on")
            if day != last_day:
                last_day = day
                if not day:
                    label = "Done date not set"
                else:
                    label = day.strftime("%d %b %Y (%a)")
                    if day == today:
                        label = "Today &#183; " + label
                    elif (today - day).days == 1:
                        label = "Yesterday &#183; " + label
                body.append(
                    "<tr class='o_erp_ta_group'><td colspan='9'>Done %s &nbsp;&#8226;&nbsp; %s item%s</td></tr>" % (
                        label, counts[day], "" if counts[day] == 1 else "s"))
            body.append(
                "<tr class='o_erp_to_approve_row'>"
                "<td class='o_erp_col_pick'><input type='checkbox' class='o_erp_to_approve_pick' value='%s'/></td>"
                "<td class='o_erp_col_sr'>%s</td>"
                "<td class='o_erp_col_date' style='width:120px;min-width:120px;text-align:center;'>%s</td>"
                "<td class='o_erp_col_activity' style='white-space:nowrap;'>%s: <a href='%s'>%s</a></td>"
                "<td class='o_erp_col_status'>%s</td>"
                "<td style='white-space:nowrap;'>%s</td>"
                "<td style='white-space:nowrap;'>%s</td>"
                "<td class='o_erp_col_age'>%s</td>"
                "<td class='o_erp_actions_cell'><a href='%s'>Open</a></td>"
                "</tr>" % (
                    html_escape(row["key"]),
                    index,
                    html_escape(row["date"]),
                    html_escape(row["kind"]),
                    html_escape(row["url"]),
                    html_escape(row["name"]),
                    self._to_approve_status_select(row),
                    html_escape(row["user"]),
                    html_escape(row["project"]),
                    row["aging"],
                    html_escape(row["url"]),
                )
            )
        if is_check:
            empty = "<tr><td colspan='9'>No done tasks or activities waiting for check.</td></tr>"
            title = "To Check"
            button = "Checked"
            reset = "Reset Check"
            reset_tip = "Reset checks on or before this date (they come back here)"
            flow = "Done tasks and activities come here first. Checked sends them to To Approve."
        else:
            empty = "<tr><td colspan='9'>No checked tasks or activities waiting for approval.</td></tr>"
            title = "To Approve"
            button = "Approved"
            reset = "Reset Approval"
            reset_tip = "Reset approvals on or before this date"
            flow = "Checked tasks and activities wait here for approval."
        own = self._erp_ta_own_mode(stage)
        can_act = self._erp_ta_can_act(stage)
        summary = ""
        if own:
            n_check = len(rows) if is_check else len(self._to_approve_rows("check"))
            n_approve = len(rows) if not is_check else len(self._to_approve_rows("approve"))
            names = ", ".join(self._selected_users().mapped("name")) or "-"
            summary = (
                "<div class='o_erp_ta_summary'><b>%s</b> &nbsp;done work waiting: "
                "<span class='o_erp_ta_chip%s'>To Check %s</span>"
                "<span class='o_erp_ta_chip%s'>To Approve %s</span></div>" % (
                    html_escape(names), " is-on" if is_check else "", n_check,
                    "" if is_check else " is-on", n_approve))
        who = "%s (Approval Matrix): %s" % (
            "Checked by" if is_check else "Approved by",
            matrix_user.name if matrix_user else "not set",
        )
        return """
            <div class="o_erp_to_approve_box%s" data-mode="%s">
                <style>
                    .o_erp_to_approve_box .o_erp_to_approve_tools { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin:0 0 10px 0; }
                    .o_erp_to_approve_box .o_erp_to_approve_selected,
                    .o_erp_to_approve_box .o_erp_to_approve_reset { border:0; color:#fff; font-weight:700; padding:6px 12px; border-radius:4px; }
                    .o_erp_to_approve_box .o_erp_to_approve_selected { background:#15803d; }
                    .o_erp_to_approve_box .o_erp_to_approve_reset { background:#b45309; }
                    .o_erp_to_approve_box .o_erp_to_approve_until { background:#fff; color:#0f172a; border:1px solid #94a3b8; padding:4px 6px; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table { width:100%%; border-collapse:collapse; table-layout:auto; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table th,
                    .o_erp_to_approve_box table.o_erp_to_approve_table td { white-space:nowrap; padding:6px 8px; text-align:left; vertical-align:middle; border:1px solid #334155; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table thead th { background:#1e293b; color:#f8fafc; font-weight:700; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table td { color:#0f172a; background:#ffffff; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table tr.o_erp_to_approve_changed td { background:#fef9c3; }
                    .o_erp_to_approve_box select.o_erp_to_approve_status { min-width:130px; padding:2px 4px; border:1px solid #94a3b8; border-radius:4px; background:#ffffff; color:#0f172a; }
                    .o_erp_to_approve_box select.o_erp_to_approve_status:disabled { background:#f1f5f9; color:#334155; opacity:1; cursor:not-allowed; }
                    .o_erp_to_approve_box .o_erp_to_approve_hint { color:#475569; font-size:12px; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table .o_erp_col_pick,
                    .o_erp_to_approve_box table.o_erp_to_approve_table .o_erp_col_sr,
                    .o_erp_to_approve_box table.o_erp_to_approve_table .o_erp_col_age { text-align:center; width:1%%; }
                    .o_erp_to_approve_box table.o_erp_to_approve_table tr.o_erp_ta_group td { background:#e2f3e8; color:#14532d; font-weight:700; }
                    .o_erp_to_approve_box .o_erp_ta_summary { margin:0 0 10px 0; color:#0f172a; }
                    .o_erp_to_approve_box .o_erp_ta_chip { display:inline-block; margin-left:6px; padding:3px 10px; border-radius:12px; background:#e2e8f0; color:#334155; font-weight:700; }
                    .o_erp_to_approve_box .o_erp_ta_chip.is-on { background:#15803d; color:#fff; }
                    .o_erp_to_approve_box.is-own .o_erp_to_approve_tools,
                    .o_erp_to_approve_box.is-own .o_erp_col_pick { display:none !important; }
                </style>
                <div class="o_form_label" style="font-size:18px; margin:0 0 2px 0;">%s</div>
                <div class="o_erp_to_approve_hint" style="margin:0 0 8px 0;">%s %s.</div>
                %s
                <div class="o_erp_to_approve_tools">
                    <button type="button" class="o_erp_to_approve_selected">%s</button>
                    <!-- Reset Check / Reset Approval removed from the screen (Abdus 2026-12-12) -->
                    <button type="button" class="o_erp_to_approve_reset" style="display:none !important;">%s</button>
                    <input type="date" class="o_erp_to_approve_until" title="%s"/>
                    <span class="o_erp_to_approve_hint">Status: click EDIT, change Status, then press SAVE. DISCARD undoes it.</span>
                </div>
                <div style="overflow-x:auto;">
                    <table class="o_erp_to_approve_table">
                        <thead>
                            <tr>
                                <th class="o_erp_col_pick"><input type="checkbox" class="o_erp_to_approve_pick_all"/></th>
                                <th>Sr.</th>
                                <th class="o_erp_col_date" style="width:120px;min-width:120px;text-align:center;">Due Date</th>
                                <th>Task/Activity</th>
                                <th>Status</th>
                                <th>User</th>
                                <th>Project</th>
                                <th>Aging Days</th>
                                <th>Actions</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
        """ % (
            "" if can_act else " is-own",
            "check" if is_check else "approve",
            html_escape(title),
            html_escape(flow),
            html_escape(who),
            summary,
            html_escape(button),
            html_escape(reset),
            html_escape(reset_tip),
            "".join(body) or empty,
        )

    @api.model
    def _erp_approval_records(self, keys):
        activity_ids = []
        task_ids = []
        for key in keys or []:
            text = str(key or "")
            kind, _sep, raw_id = text.partition(":")
            try:
                record_id = int(raw_id)
            except (TypeError, ValueError):
                continue
            if kind == "activity" and record_id:
                activity_ids.append(record_id)
            elif kind == "task" and record_id:
                task_ids.append(record_id)
        activities = self.env["mail.activity"].sudo().browse(activity_ids).exists()
        tasks = self.env["project.task"].sudo().browse(task_ids).exists()
        return activities, tasks

    @api.model
    def erp_approve_done_keys(self, keys):
        activities, tasks = self._erp_approval_records(keys)
        activities = activities.filtered(
            lambda rec: rec.state == "done" and rec.erp_dashboard_checked and not rec.erp_dashboard_approved)
        if "erp_task_status" in self.env["project.task"]._fields:
            tasks = tasks.filtered(
                lambda rec: rec.erp_task_status == "done" and rec.erp_dashboard_checked and not rec.erp_dashboard_approved)
        else:
            tasks = tasks.browse()
        if not activities and not tasks:
            return {"ok": False, "message": "Select done rows that are still waiting for approval."}
        now = fields.Datetime.now()
        vals = {"erp_dashboard_approved": True, "erp_dashboard_approved_on": now}
        if activities:
            activities.write(vals)
        if tasks:
            tasks.write(vals)
        return {"ok": True, "count": len(activities) + len(tasks)}

    @api.model
    def erp_check_done_keys(self, keys):
        """To Check -> Checked: the rows move on to To Approve."""
        activities, tasks = self._erp_approval_records(keys)
        activities = activities.filtered(lambda rec: rec.state == "done" and not rec.erp_dashboard_checked)
        if "erp_task_status" in self.env["project.task"]._fields:
            tasks = tasks.filtered(lambda rec: rec.erp_task_status == "done" and not rec.erp_dashboard_checked)
        else:
            tasks = tasks.browse()
        if not activities and not tasks:
            return {"ok": False, "message": "Select done rows that are still waiting for check."}
        vals = {"erp_dashboard_checked": True, "erp_dashboard_checked_on": fields.Datetime.now()}
        if activities:
            activities.write(vals)
        if tasks:
            tasks.write(vals)
        return {"ok": True, "count": len(activities) + len(tasks)}

    @api.model
    def erp_reset_done_checks(self, until_date):
        """Checks on or before the date (not approved yet) go back to To Check."""
        until = fields.Date.to_date(until_date)
        if not until:
            return {"ok": False, "message": "Set the date first. Checks on or before that date go back to To Check."}
        count = 0
        for model_name in ("mail.activity", "project.task"):
            Model = self.env[model_name].sudo()
            if "erp_dashboard_checked" not in Model._fields:
                continue
            records = Model.with_context(active_test=False).search([
                ("erp_dashboard_checked", "=", True),
                ("erp_dashboard_approved", "=", False),
            ])
            matched = records.filtered(lambda rec, limit=until: (
                not rec.erp_dashboard_checked_on
                or fields.Datetime.context_timestamp(rec, rec.erp_dashboard_checked_on).date() <= limit
            ))
            if matched:
                matched.write({"erp_dashboard_checked": False, "erp_dashboard_checked_on": False})
                count += len(matched)
        return {"ok": True, "count": count, "message": "%s row(s) are back on To Check." % count}

    @api.model
    def erp_reset_done_approvals(self, until_date):
        until = fields.Date.to_date(until_date)
        if not until:
            return {"ok": False, "message": "Set the date first. Approvals on or before that date go back to Done."}
        count = 0
        for model_name in ("mail.activity", "project.task"):
            Model = self.env[model_name].sudo()
            if "erp_dashboard_approved" not in Model._fields:
                continue
            records = Model.with_context(active_test=False).search([
                ("erp_dashboard_approved", "=", True),
            ])
            matched = records.filtered(lambda rec, limit=until: (
                not rec.erp_dashboard_approved_on
                or fields.Datetime.context_timestamp(rec, rec.erp_dashboard_approved_on).date() <= limit
            ))
            if matched:
                matched.write({
                    "erp_dashboard_approved": False,
                    "erp_dashboard_approved_on": False,
                })
                count += len(matched)
        return {
            "ok": True,
            "count": count,
            "message": "%s row(s) are back on To Approve as Done." % count,
        }
