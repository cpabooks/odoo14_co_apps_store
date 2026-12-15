# -*- coding: utf-8 -*-
"""One state pipeline for every My Activity Dashboard tab.

To Do -> In Progress -> Hold -> Done / Cancelled

Each tab maps its own model's state/stage to this pipeline (nothing is
written on the records). Done and Cancelled rows are hidden from the tabs.
"""
import re

from dateutil.relativedelta import relativedelta

from odoo import _, fields, models
from odoo.tools import html2plaintext, html_escape

PIPELINE = (
    ("todo", "Pending", "#475569"),
    ("in_progress", "In Progress", "#1d4ed8"),
    ("hold", "Hold", "#b45309"),
    ("done", "Done", "#15803d"),
    ("cancelled", "Cancelled", "#b91c1c"),
)
PIPELINE_LABELS = {key: label for key, label, _color in PIPELINE}
PIPELINE_COLORS = {key: color for key, _label, color in PIPELINE}
PIPELINE_OPEN = ("todo", "in_progress", "hold")
PIPELINE_CLOSED = ("done", "cancelled")

# Order matters: first match wins.
_TEXT_RULES = (
    ("cancelled", ("cancel", "reject")),
    ("hold", ("hold", "back to client", "client_update", "client update")),
    ("done", ("done", "publish", "utc", "posted", "closed", "complete")),
    ("in_progress", ("progress", "running", "follow", "qa", "test", "approval", "format", "assign", "converted")),
    ("todo", ("to do", "todo", "new", "undefined", "pending review", "planning", "open", "draft", "other")),
)

_STATE_MAP = {
    "todo": "todo",
    "draft": "todo",
    "open": "todo",
    "undefined": "todo",
    "other": "todo",
    "pending": "todo",
    "planned": "todo",
    "overdue": "todo",
    "today": "todo",
    "in_progress": "in_progress",
    "follow_up": "in_progress",
    "converted": "in_progress",
    "qa": "in_progress",
    "hold": "hold",
    "done": "done",
    "closed": "done",
    "published": "done",
    "cancel": "cancelled",
    "cancelled": "cancelled",
    "rejected": "cancelled",
}


def _pipeline_from_text(text):
    value = (text or "").strip().lower()
    if not value:
        return False
    for key, words in _TEXT_RULES:
        if any(word in value for word in words):
            return key
    return False



# My Pipeline / My Activity rows: cells dropped from the table (see _build_activity_status_html).
_PIPE_DROP_CELLS = re.compile(
    r"""<td class=['"](?:o_erp_col_last_action|o_erp_col_project|o_erp_actions_cell)['"][^>]*>.*?</td>\s*""",
    re.S,
)

# My Pipeline / My Activity rows: Task cell moved right after the TODO cell (Nasir 2026-12-14).
_PIPE_TASK_AFTER_TODO = re.compile(
    r"""(<td class=['"]o_erp_col_activity['"][^>]*>.*?</td>\s*)(.*?)(<td class=['"]o_erp_col_task['"][^>]*>.*?</td>\s*)""",
    re.S,
)

class ErpServiceDashboardPipeline(models.TransientModel):
    _inherit = "erp.service.dashboard"

    my_activity_html = fields.Html(sanitize=False, readonly=True)
    my_registration_html = fields.Html(sanitize=False, readonly=True)

    _STATUS_BUCKETS = (("pending", "Pending"), ("in_progress", "In Progress"))

    def _due_bucket_labels(self):
        # My DT / My Activity / My Task: grouped by status, not by due date.
        if self.env.context.get("erp_status_buckets"):
            return self._STATUS_BUCKETS
        return super()._due_bucket_labels()

    def _render_due_bucket_table(self, title, count_label, header_html, grouped_rows, colspan):
        html = super()._render_due_bucket_table(title, count_label, header_html, grouped_rows, colspan)
        if self.env.context.get("erp_status_buckets"):
            # Pending starts open, In Progress collapsed.
            html = (html or "").replace("<details>", '<details open="open">', 1)
        return html

    @staticmethod
    def _erp_activity_pipe(activity):
        return "in_progress" if getattr(activity, "erp_progress", False) == "in_progress" else "todo"

    def _build_my_activity_html(self):
        """My Activity tab: the My Pipeline table with activity rows only."""
        return self.with_context(erp_pipeline_only="activity")._build_activity_status_html()

    def _build_my_registration_html(self):
        """My Registrations tab: the My Task table, only VAT / CT Registration tasks (no activities)."""
        html = self.with_context(erp_registration_tasks=True)._build_my_task_html() or ""
        return html.replace('margin-bottom:0;">My Task</div>', 'margin-bottom:0;">My Registrations</div>', 1)

    @staticmethod
    def _erp_is_registration_record(rec):
        if not rec:
            return False
        if "is_registration_scope" in rec._fields:
            return bool(rec.is_registration_scope)
        scope = rec.contract_scope_id if "contract_scope_id" in rec._fields else False
        return bool(scope) and (scope.name or "").strip() in ("VAT Registration", "CT Registration")

    def _refresh_project_dashboard_html(self):
        result = super()._refresh_project_dashboard_html()
        for dashboard in self:
            dashboard.my_activity_html = dashboard._build_my_activity_html()
            dashboard.my_registration_html = dashboard._build_my_registration_html()
        return result

    def _refresh_live_activity_sections(self):
        result = super()._refresh_live_activity_sections()
        for dashboard in self:
            dashboard.with_context(erp_skip_dashboard_live_refresh=True).write({
                "my_activity_html": dashboard._build_my_activity_html(),
                "my_registration_html": dashboard._build_my_registration_html(),
                "attachment_dashboard_html": dashboard._build_my_dt_html(),
                # Projects tab rebuilt on open too (row checkboxes + Done, closed projects leave the list).
                "live_projects_html": dashboard._build_live_projects_html(),
            })
        return result

    # ------------------------------------------------------------------
    # Mapping helpers
    # ------------------------------------------------------------------
    def _erp_pipeline_task(self, task):
        stage = task.stage_id.name if task.stage_id else ""
        key = _pipeline_from_text(stage)
        if not key:
            for field_name in ("erp_task_status", "state"):
                if field_name in task._fields and task[field_name]:
                    key = _STATE_MAP.get(task[field_name])
                    if key:
                        break
        if not key and task.stage_id and task.stage_id.fold:
            key = "done"
        return key or "todo"

    def _erp_pipeline_ticket(self, ticket):
        key = _pipeline_from_text(ticket.stage_id.name if ticket.stage_id else "")
        if not key and "ticket_state" in ticket._fields and ticket.ticket_state:
            key = _STATE_MAP.get(ticket.ticket_state)
        if not key and ticket.stage_id and ticket.stage_id.fold:
            key = "done"
        return key or "todo"

    def _erp_pipeline_dt(self, rec):
        step = rec.cpabooks_step if "cpabooks_step" in rec._fields else False
        if step in ("done", "cancelled"):
            return step
        if step in ("in_progress", "hold"):
            return "in_progress"
        if step == "todo":
            return "todo"
        return _STATE_MAP.get(rec.state or "open", "todo")

    def _erp_pipeline_project(self, project):
        if not project.active:
            return "done"
        state = project.project_state_id.name if project.project_state_id else ""
        key = _pipeline_from_text(state)
        if key:
            return key
        # No project state set: follow its open tasks.
        task_keys = {self._erp_pipeline_task(task) for task in project.sudo().task_ids if task.active}
        if "in_progress" in task_keys:
            return "in_progress"
        if "todo" in task_keys:
            return "todo"
        if "hold" in task_keys:
            return "hold"
        return "todo"

    def _erp_pipeline_badge(self, key, detail=""):
        key = "in_progress" if key == "hold" else key
        return (
            "<span class='o_erp_pipe_badge' title='%s' style='display:inline-block;background:%s;color:#fff !important;"
            "padding:1px 8px;border-radius:10px;font-size:11px;font-weight:700;white-space:nowrap;'>%s</span>"
        ) % (
            html_escape(detail or PIPELINE_LABELS.get(key, "")),
            PIPELINE_COLORS.get(key, "#475569"),
            html_escape(PIPELINE_LABELS.get(key, key or "-")),
        )

    def _erp_pipeline_strip(self, keys):
        shown = ("todo", "in_progress")
        counts = {key: 0 for key in shown}
        for key in keys:
            key = "in_progress" if key == "hold" else key
            if key in counts:
                counts[key] += 1
        chips = []
        for key in shown:
            chips.append(
                "<span style='display:inline-flex;align-items:center;gap:6px;border:1px solid %s;border-radius:14px;"
                "padding:2px 10px;font-size:12px;font-weight:700;color:%s;background:#fff;'>%s"
                "<span class='o_erp_pipe_count' data-pipe-key='%s' style='background:%s;color:#fff;border-radius:9px;padding:0 7px;'>%s</span></span>"
                % (PIPELINE_COLORS[key], PIPELINE_COLORS[key], html_escape(PIPELINE_LABELS[key]),
                   key, PIPELINE_COLORS[key], counts[key])
            )
        arrow = "<span style='color:#64748b;font-weight:700;'>&#8594;</span>"
        return (
            "<div class='o_erp_pipeline_strip' style='display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 10px;'>"
            "<strong style='font-size:12px;margin-right:4px;'>Pipeline:</strong>%s"
            "<span style='font-size:11px;color:#64748b;margin-left:6px;'>(Done / Cancelled hidden)</span></div>"
        ) % arrow.join(chips)

    def _erp_insert_strip(self, html, keys):
        marker = re.search(r"<strong>Assigned To:</strong>.*?</div>", html or "", re.S)
        strip = self._erp_pipeline_strip(keys)
        if not marker:
            return strip + (html or "")
        return html[:marker.end()] + strip + html[marker.end():]

    # ------------------------------------------------------------------
    # My Activities
    # ------------------------------------------------------------------
    def _get_activity_today_tomorrow_status_data(self):
        if self.env.context.get("erp_pipeline_shell"):
            return [{"key": key, "label": label, "activities": []} for key, label in self._due_bucket_labels()]
        data = super()._get_activity_today_tomorrow_status_data()
        if not self.env.context.get("erp_my_activities_only"):
            return data
        # My Pipeline: open activities only (DT-Log activities are shown as DT rows; tickets added later).
        # Tasks are not in My Pipeline any more (Abdus 2026-12-13): they stay on the My Task tab.
        # Activities of VAT filing (VTF) tasks do show in My Pipeline; only the VTF tasks stay out (Abdus 2026-12-13).
        for day in data:
            day["activities"] = [
                item for item in day["activities"]
                if item.get("activity") and item["activity"].res_model != "document.transmission"
            ]
        return data

    def _erp_is_vtf_task(self, task):
        """VAT filing tasks with a stagger run on the VTF tab, so My Pipeline leaves them out."""
        return bool(task) and self._vtf_scope_is_vat_filing(task) and bool(self._vtf_task_stagger_key(task))

    # ------------------------------------------------------------------
    # Open activities (not done / cancelled) and the task / project they belong to
    # ------------------------------------------------------------------
    def _erp_open_activities(self):
        return self._get_dashboard_activities().filtered(
            lambda act: getattr(act, "active", True) and (getattr(act, "state", False) or "") not in ("done", "cancel")
        )

    def _erp_activity_task(self, activity):
        Task = self.env["project.task"].sudo()
        if "erp_task_id" in activity._fields and activity.erp_task_id:
            return activity.erp_task_id
        if activity.res_model == "project.task" and activity.res_id:
            return Task.browse(activity.res_id).exists()
        if "task_id" in activity._fields and activity.task_id:
            return activity.task_id
        linked = self._get_activity_linked_record(activity)
        if linked and "task_id" in linked._fields and linked.task_id:
            return linked.task_id
        return Task.browse()

    def _erp_activity_project(self, activity):
        Project = self.env["project.project"].sudo()
        if "project_id" in activity._fields and activity.project_id:
            return activity.project_id
        if activity.res_model == "project.project" and activity.res_id:
            return Project.browse(activity.res_id).exists()
        task = self._erp_activity_task(activity)
        if task and task.project_id:
            return task.project_id
        linked = self._get_activity_linked_record(activity)
        if linked and "project_id" in linked._fields and linked.project_id:
            return linked.project_id
        return Project.browse()

    def _erp_open_my_tasks(self):
        """My Task: open tasks the user works / checks / approves, plus the task of every open activity."""
        tasks = self._role_tasks_for_dashboard()
        for activity in self._erp_open_activities():
            tasks |= self._erp_activity_task(activity)
        tasks = tasks.exists().filtered(lambda task: task.active and self._erp_pipeline_task(task) in PIPELINE_OPEN)
        if self.env.context.get("erp_registration_tasks"):
            tasks = tasks.filtered(lambda task: self._erp_is_registration_record(task))
        return tasks

    def _build_activity_status_html(self):
        """My Pipeline: activities, DT-Logs and tickets in ONE Overdue/Today/... table."""
        self.ensure_one()
        only_activity = self.env.context.get("erp_pipeline_only") == "activity"
        only_registration = only_activity and self.env.context.get("erp_pipeline_registration")
        base = self.with_context(erp_my_activities_only=True)
        # The parent builder is only used for its wrapper (buttons, styles, script);
        # give it empty data so it does not build rows we throw away.
        shell = self.with_context(erp_my_activities_only=True, erp_pipeline_shell=True)
        html = super(ErpServiceDashboardPipeline, shell)._build_activity_status_html() or ""
        today = fields.Date.context_today(self)
        bucket_labels = self._STATUS_BUCKETS if only_activity else self._due_bucket_labels()
        buckets = {key: [] for key, _label in bucket_labels}
        keys = []

        # My Pipeline shows every open item (no Display Board due-date window): a copy of My Activity / My Task / DT.
        window_from, window_to = False, False

        def _add(due, kind, rec_id, pipe, row):
            due_date = fields.Date.to_date(due) if due else False
            # Open tasks (kind 3) always show, like My Task; the due window is only for the other rows.
            if kind != 3 and due_date and window_from and due_date < window_from:
                return
            if kind != 3 and due_date and window_to and due_date > window_to:
                return
            # data-pipe lets the browser recount the pipeline chips after Done / Delete.
            row = row.replace("<tr ", "<tr data-pipe=\"%s\" " % (pipe or ""), 1)
            bucket = ("in_progress" if pipe in ("in_progress", "hold") else "pending") if only_activity else self._due_bucket_key(due_date)
            buckets[bucket].append((due_date or today, kind, rec_id, row))
            keys.append(pipe)

        Task = self.env["project.task"].sudo()

        def _task_cell(task):
            if not task:
                return "-"
            # Show only the task text; the TID stays in the hover title.
            ref = (task.task_seq if "task_seq" in task._fields and task.task_seq else "") or ""
            label = (task.name or task.display_name or "-").strip()
            if ref and label.startswith(ref):
                label = label[len(ref):].lstrip(" -:") or label
            full = ("%s - %s" % (ref, task.name)) if ref else label
            return "<a href='%s' title='%s'>%s</a>" % (
                self._record_url("project.task", task.id), html_escape(full), html_escape(label))

        def _project_client_cell(project, client):
            project_name = project.display_name if project else ""
            client_name = client.display_name if client else ""
            parts = [project_name] if project_name else []
            if client_name and client_name.lower() not in project_name.lower():
                parts.append(client_name)
            return html_escape(" / ".join(parts) or "-")

        def _activity_task(activity, linked):
            if "erp_task_id" in activity._fields and activity.erp_task_id:
                return activity.erp_task_id
            if activity.res_model == "project.task" and activity.res_id:
                return Task.browse(activity.res_id).exists()
            if "task_id" in activity._fields and activity.task_id:
                return activity.task_id
            if linked and "task_id" in linked._fields and linked.task_id:
                return linked.task_id
            return Task.browse()

        def _short(text, size=90):
            text = re.sub(r"\s+", " ", html2plaintext(text or "") if "<" in (text or "") else (text or "")).strip()
            return text if len(text) <= size else text[:size - 1] + "\u2026"

        # Bulk caches (filled by _prefetch_actions) so "All Users" stays fast.
        last_comment = {}      # (model, res_id) -> text
        open_activities = {}   # (model, res_id) -> [(activity_id, text), ...] in due order

        def _prefetch_actions(ids_by_model):
            cr = self.env.cr
            for model, ids in ids_by_model.items():
                ids = [i for i in ids if i]
                if not ids:
                    continue
                cr.execute("""
                    SELECT DISTINCT ON (res_id) res_id, body
                      FROM mail_message
                     WHERE model = %s AND res_id = ANY(%s) AND message_type = 'comment'
                       AND body IS NOT NULL AND body NOT IN ('', '<p><br></p>')
                  ORDER BY res_id, date DESC, id DESC
                """, (model, list(ids)))
                for res_id, body in cr.fetchall():
                    last_comment[(model, res_id)] = _short(body)
                cr.execute("""
                    SELECT a.res_id, a.id, a.summary, a.note, t.name
                      FROM mail_activity a
                 LEFT JOIN mail_activity_type t ON t.id = a.activity_type_id
                     WHERE a.res_model = %s AND a.res_id = ANY(%s)
                  ORDER BY a.res_id, a.date_deadline, a.id
                """, (model, list(ids)))
                for res_id, act_id, summary, note, type_name in cr.fetchall():
                    text = summary or (note and html2plaintext(note)) or type_name or ""
                    open_activities.setdefault((model, res_id), []).append((act_id, _short(text)))

        def _chatter_last(model, res_id):
            return last_comment.get((model, res_id), "") if model and res_id else ""

        def _next_activity(model, res_id, skip_id=False):
            for act_id, text in open_activities.get((model, res_id), []):
                if act_id != skip_id and text:
                    return text
            return ""

        def _record_actions(rec, skip_activity=False):
            """(last, next) for a DT / task / ticket record."""
            if not rec:
                return "", ""
            last = nxt = ""
            if rec._name == "document.transmission":
                last = rec.dt_last_action if "dt_last_action" in rec._fields else ""
                nxt = rec.dt_next_action if "dt_next_action" in rec._fields else ""
            elif rec._name == "project.task":
                last = rec.last_action if "last_action" in rec._fields else ""
                nxt = rec.next_action if "next_action" in rec._fields else ""
            elif rec._name == "helpdesk.ticket":
                last = rec.last_action if "last_action" in rec._fields else ""
                nxt = rec.next_action if "next_action" in rec._fields else ""
                dt = dt_by_ticket.get(rec.id)
                if dt and not last:
                    last = _record_actions(dt)[0]
            last = _short(last) or _chatter_last(rec._name, rec.id)
            # Next Action comes only from the row's own type (Nasir 2026-12-14): no fallback.
            nxt = _short(nxt)
            return last, nxt

        def _action_cells(last, nxt):
            return (
                "<td class='o_erp_col_last_action' title='%s'>%s</td><td class='o_erp_col_next_action' title='%s'>%s</td>"
                % (html_escape(last or ""), html_escape(last or "-"), html_escape(nxt or ""), html_escape(nxt or "-"))
            )

        def _duty_text(text):
            """Duty column: drop a leading reference like "DT/26/0142 - " so only the text shows."""
            text = (text or "").strip()
            cleaned = re.sub(r"^(?:DT|HT/[A-Z]+)/\d+/\d+(?:/\d+)?\s*[-:]\s*", "", text)
            return cleaned or text or "-"

        def _type_tag(label, color):
            return ("<span style='display:inline-block;background:%s;color:#fff !important;border-radius:3px;"
                    "padding:0 5px;font-size:10px;font-weight:700;margin-right:4px;'>%s</span>") % (color, label)

        # Link DT-Logs <-> tickets: a DT converted to a ticket is shown only as that ticket.
        tickets = self._get_dashboard_tickets() if ("helpdesk.ticket" in self.env and not only_activity) else False
        dt_by_ticket = {}
        if "document.transmission" in self.env:
            DT = self.env["document.transmission"].with_context(active_test=False).sudo()
            all_ticket_ids = self.env["helpdesk.ticket"].sudo().with_context(active_test=False).search([]).ids if "helpdesk.ticket" in self.env else []
            if "dt_ticket_ref" in DT._fields and all_ticket_ids:
                for dt in DT.search([("dt_ticket_ref", "in", all_ticket_ids)]):
                    dt_by_ticket.setdefault(dt.dt_ticket_ref, dt)
            if tickets:
                prefixes = {}
                for ticket in tickets:
                    found = re.match(r"\s*(DT/\d+/\d+)", ticket.name or "")
                    if found and ticket.id not in dt_by_ticket:
                        prefixes[found.group(1)] = ticket.id
                if prefixes:
                    for dt in DT.search([("name", "in", list(prefixes))]):
                        dt_by_ticket.setdefault(prefixes[dt.name], dt)
        # Ticket "DT No." field (cpabooks_helpdesk_extend) is the main link.
        if "helpdesk.ticket" in self.env and "dt_id" in self.env["helpdesk.ticket"]._fields:
            for linked_ticket in self.env["helpdesk.ticket"].sudo().with_context(active_test=False).search([("dt_id", "!=", False)]):
                dt_by_ticket[linked_ticket.id] = linked_ticket.dt_id
        converted_dt_ids = {dt.id for dt in dt_by_ticket.values()}
        if "document.transmission" in self.env and "helpdesk.ticket" in self.env:
            Ticket = self.env["helpdesk.ticket"].sudo().with_context(active_test=False)
            DT = self.env["document.transmission"].with_context(active_test=False).sudo()
            if "dt_ticket_ref" in DT._fields:
                linked = DT.search([("dt_ticket_ref", "!=", 0), ("dt_ticket_ref", "!=", False)])
                existing = set(Ticket.browse(list(set(linked.mapped("dt_ticket_ref")))).exists().ids)
                converted_dt_ids |= {dt.id for dt in linked if dt.dt_ticket_ref in existing}
            dt_names = [ticket_name for ticket_name in Ticket.search([("name", "=like", "DT/%")]).mapped("name")]
            dt_prefixes = {m.group(1) for m in (re.match(r"\s*(DT/\d+/\d+)", n or "") for n in dt_names) if m}
            if dt_prefixes:
                converted_dt_ids |= set(DT.search([("name", "in", list(dt_prefixes))]).ids)
            # DT whose subject quotes an existing ticket number (e.g. "HT/CPA/2026/5625 test")
            if "sequence_no" in Ticket._fields:
                for dt in DT.search([("subject", "=like", "%HT/%")]):
                    seqs = re.findall(r"HT/[A-Z]+/\d+/\d+", dt.subject or "")
                    if seqs and Ticket.search_count([("sequence_no", "in", seqs)]):
                        converted_dt_ids.add(dt.id)

        # Collect every record that needs Last/New Action, then prefetch in bulk.
        activity_days = base._get_activity_today_tomorrow_status_data()
        dt_rows = self.env["document.transmission"] if "document.transmission" in self.env else self.env["res.partner"].browse()
        if "document.transmission" in self.env and not only_activity:
            dt_rows = self._get_dashboard_dt_logs().filtered(
                lambda rec: self._erp_pipeline_dt(rec) in PIPELINE_OPEN and rec.id not in converted_dt_ids
            )
        ids_by_model = {"document.transmission": set(dt_rows.ids), "helpdesk.ticket": set(), "project.task": set()}
        for dt in dt_by_ticket.values():
            ids_by_model["document.transmission"].add(dt.id)
        if tickets:
            ids_by_model["helpdesk.ticket"].update(tickets.ids)
        for day in activity_days:
            for item in day["activities"]:
                act = item["activity"]
                if not act:
                    if item.get("task"):
                        ids_by_model["project.task"].add(item["task"].id)
                    continue
                if act.res_model and act.res_id:
                    ids_by_model.setdefault(act.res_model, set()).add(act.res_id)
                if "erp_task_id" in act._fields and act.erp_task_id:
                    ids_by_model["project.task"].add(act.erp_task_id.id)
        _prefetch_actions(ids_by_model)

        # 1) Activities (DT-Log activities are covered by the DT rows below)
        for day in activity_days:
            for item in day["activities"]:
                activity = item["activity"]
                if not activity:
                    if only_activity:
                        continue
                    # Open task without an open activity of this user.
                    task = item["task"]
                    pipe = self._erp_pipeline_task(task)
                    url = self._record_url("project.task", task.id)
                    ref = (task.task_seq if "task_seq" in task._fields and task.task_seq else "") or "T-%s" % task.id
                    row = """
                    <tr class="o_erp_dashboard_duty_row" data-task-row-id="%s">
                        <td class="o_erp_col_sr">__SR__</td>
                        <td class="o_erp_col_pick"><input type="checkbox" class="o_erp_activity_pick o_erp_task_row_pick" value="" data-task-id="%s"/></td>
                        <td class="o_erp_col_ref">%s<a href="%s">%s</a></td>
                        <td class="o_erp_col_activity"><a href="%s" title="%s">%s</a></td>
                        %s
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_task">%s</td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">%s</td>
                        <td class="o_erp_actions_cell"><a href="%s">Open</a></td>
                    </tr>""" % (
                        task.id,
                        task.id,
                        _type_tag("TASK", "#1d4ed8"),
                        url,
                        html_escape(ref),
                        url,
                        html_escape(task.name or ""), html_escape(task.name or "-"),
                        _action_cells(*_record_actions(task)),
                        self._erp_pipeline_badge(pipe, task.stage_id.name if task.stage_id else ""),
                        _task_cell(task),
                        _project_client_cell(task.project_id, task.partner_id),
                        html_escape(self._format_dashboard_short_date(task.date_deadline) if task.date_deadline else "-"),
                        html_escape(str(self._task_aging_days(task) or 0)),
                        url,
                    )
                    _add(task.date_deadline, 3, task.id, pipe, row)
                    continue
                linked = self._get_activity_linked_record(activity)
                act_task = _activity_task(activity, linked)
                if only_registration and not (
                        self._erp_is_registration_record(act_task) or self._erp_is_registration_record(linked)):
                    continue
                act_project = (
                    (act_task.project_id if act_task else False)
                    or ("project_id" in activity._fields and activity.project_id)
                    or (linked and "project_id" in linked._fields and linked.project_id)
                    or False
                )
                act_client = (
                    (linked and "partner_id" in linked._fields and linked.partner_id)
                    or (act_task and act_task.partner_id)
                    or (act_project and act_project.partner_id)
                    or False
                )
                row = """
                    <tr class="o_erp_dashboard_activity_row" data-activity-id="%s">
                        <td class="o_erp_col_sr">__SR__</td>
                        <td class="o_erp_col_pick"><input type="checkbox" class="o_erp_activity_pick" value="%s"/></td>
                        <td class="o_erp_col_ref">%s%s</td>
                        <td class="o_erp_col_activity">%s</td>
                        %s
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_task">%s</td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">%s</td>
                        <td class="o_erp_actions_cell">%s</td>
                    </tr>""" % (
                    activity.id,
                    activity.id,
                    _type_tag("ACT", "#0f766e"),
                    html_escape(str(item["reference"] or "")),
                    self._maybe_link_activity(activity),
                    _action_cells(
                        _record_actions(linked if linked and linked._name in ("document.transmission", "project.task", "helpdesk.ticket") else act_task, activity.id)[0],
                        _short(activity.erp_next_action if "erp_next_action" in activity._fields else "")),
                    self._erp_pipeline_badge(self._erp_activity_pipe(activity), item["status"]),
                    _task_cell(act_task),
                    _project_client_cell(act_project, act_client) if (act_project or act_client) else html_escape(item["project_name"]),
                    html_escape(self._format_dashboard_short_date(activity.date_deadline)),
                    html_escape(str(getattr(activity, "aging_days", 0) or 0)),
                    self._render_activity_action_buttons(activity),
                )
                _add(activity.date_deadline, 0, activity.id, self._erp_activity_pipe(activity), row)

        # 2) DT-Logs (not yet converted to a ticket)
        if "document.transmission" in self.env:
            dts = dt_rows
            dt_labels = dict(dts._fields["state"].selection) if "state" in dts._fields else {}
            for rec in dts:
                pipe = self._erp_pipeline_dt(rec)
                due = rec.date or rec.create_date
                url = self._record_url("document.transmission", rec.id)
                row = """
                    <tr class="o_erp_dashboard_duty_row" data-dt-id="%s">
                        <td class="o_erp_col_sr">__SR__</td>
                        <td class="o_erp_col_pick"><input type="checkbox" class="o_erp_activity_pick o_erp_duty_pick" value="" data-duty-model="dt" data-duty-id="%s"/></td>
                        <td class="o_erp_col_ref">%s<a href="%s">%s</a></td>
                        <td class="o_erp_col_activity"><a href="%s" title="%s">%s</a></td>
                        %s
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_task">%s</td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">%s</td>
                        <td class="o_erp_actions_cell"><a href="%s">Open</a></td>
                    </tr>""" % (
                    rec.id,
                    rec.id,
                    _type_tag("DT", "#7c3aed"),
                    url,
                    html_escape(rec.name or "-"),
                    url,
                    html_escape(rec.subject or ""), html_escape(_duty_text(rec.subject)),
                    _action_cells(*_record_actions(rec)),
                    self._erp_pipeline_badge(pipe, dt_labels.get(rec.state, rec.state or "")),
                    _task_cell(rec.task_id if "task_id" in rec._fields else False),
                    _project_client_cell(rec.project_id, rec.partner_id),
                    html_escape(self._format_dashboard_short_date(due) if due else "-"),
                    self._aging_days(due),
                    url,
                )
                _add(due, 1, rec.id, pipe, row)

        # 3) Tickets
        if tickets is not False:
            has_seq = "sequence_no" in tickets._fields
            has_due = "due_date" in tickets._fields
            for ticket in tickets:
                pipe = self._erp_pipeline_ticket(ticket)
                dt = dt_by_ticket.get(ticket.id)
                due = (
                    (ticket.due_date if has_due else False)
                    or ticket.sla_deadline
                    or (dt and "dt_next_action_date" in dt._fields and dt.dt_next_action_date)
                    or (dt and dt.date)
                    or ("ticket_date" in ticket._fields and ticket.ticket_date)
                    or ticket.create_date
                )
                url = self._record_url("helpdesk.ticket", ticket.id)
                row = """
                    <tr class="o_erp_dashboard_duty_row" data-ticket-id="%s">
                        <td class="o_erp_col_sr">__SR__</td>
                        <td class="o_erp_col_pick"><input type="checkbox" class="o_erp_activity_pick o_erp_duty_pick" value="" data-duty-model="ticket" data-duty-id="%s"/></td>
                        <td class="o_erp_col_ref">%s<a href="%s">%s</a></td>
                        <td class="o_erp_col_activity"><a href="%s" title="%s">%s</a></td>
                        %s
                        <td class="o_erp_col_status">%s</td>
                        <td class="o_erp_col_task">%s</td>
                        <td class="o_erp_col_project">%s</td>
                        <td class="o_erp_col_due">%s</td>
                        <td class="o_erp_col_age">%s</td>
                        <td class="o_erp_actions_cell"><a href="%s">Open</a></td>
                    </tr>""" % (
                    ticket.id,
                    ticket.id,
                    _type_tag("TKT", "#b45309"),
                    url,
                    html_escape((ticket.sequence_no if has_seq else False) or "#%s" % ticket.id),
                    url,
                    html_escape(ticket.name or ""), html_escape(_duty_text(ticket.name)),
                    _action_cells(*_record_actions(ticket)),
                    self._erp_pipeline_badge(pipe, ticket.stage_id.name if ticket.stage_id else ""),
                    _task_cell(ticket.task_id if "task_id" in ticket._fields else False),
                    _project_client_cell(
                        ticket.project_id if "project_id" in ticket._fields else False,
                        ticket.partner_id,
                    ),
                    html_escape(self._format_dashboard_short_date(due) if due else "-"),
                    self._aging_days(due),
                    url,
                )
                _add(due, 2, ticket.id, pipe, row)

        sections = []
        for key, label in bucket_labels:
            items = sorted(buckets[key], key=lambda it: (it[0], it[1], it[2]))
            rows = "".join(row.replace("__SR__", str(index), 1) for index, (_d, _k, _i, row) in enumerate(items, start=1))
            # Last Action, Project / Client and Action columns removed (Abdus 2026-12-03); Duty / Task wider.
            rows = _PIPE_DROP_CELLS.sub("", rows)
            # Columns: TODO, Task, Next Action, Status (Nasir 2026-12-14).
            rows = _PIPE_TASK_AFTER_TODO.sub(lambda m: m.group(1) + m.group(3) + m.group(2), rows)
            sections.append("""
                <tr><td colspan="9" style="padding:0;">
                    <details%s>
                        <summary class="o_erp_due_bucket_summary" style="list-style:none;cursor:pointer;background:#20485b !important;color:#ffffff !important;padding:8px 10px;">
                            <span style="color:#ffffff !important;font-weight:700;">%s</span><span style="color:#ffffff !important;"> - <span class="o_erp_bucket_count">%s</span> item(s)</span>
                        </summary>
                        <table class="table table-sm table-bordered mb-0 o_erp_pipeline_inner" style="width:100%%;table-layout:fixed;margin:0;">
                            <colgroup>
                                <col style="width:3%%;"/><col style="width:3%%;"/><col style="width:11%%;"/><col style="width:25%%;"/>
                                <col style="width:25%%;"/><col style="width:13%%;"/><col style="width:8%%;"/><col style="width:7%%;"/>
                                <col style="width:5%%;"/>
                            </colgroup>
                            <thead><tr>
                                <th>Sr.</th><th><input type="checkbox" class="o_erp_activity_pick_all"/></th>
                                <th>Type / Ref No.</th><th>TODO</th><th>Task</th><th>Next Action</th><th>Status</th>
                                <th>Due Date</th><th>Age</th>
                            </tr></thead>
                            <tbody>%s</tbody>
                        </table>
                    </details>
                </td></tr>
            """ % (
                ' open="open"' if key in ("overdue", "today", "pending") else "",
                html_escape(label),
                len(items),
                rows or "<tr><td colspan='9'>Nothing here.</td></tr>",
            ))

        marker = html.find("o_erp_dashboard_activity_table o_erp_unwrapped_activity")
        script = html.find("<script>", marker) if marker >= 0 else -1
        if marker >= 0:
            body_start = html.index("<tbody>", marker) + len("<tbody>")
            body_end = html.rindex("</tbody>", body_start, script if script >= 0 else len(html))
            html = html[:body_start] + "".join(sections) + html[body_end:]
        html = html.replace('margin-bottom:0;">My Activities</div>',
                            'margin-bottom:0;">%s</div>' % (
                                "My Registrations" if only_registration else ("My Activity" if only_activity else "My Pipeline")), 1)
        # Fit every column inside the window; long text is cut with "..." (full text on hover),
        # and the Wrap button lets Duty / actions / task / project wrap onto more lines.
        fit_css = """
            <style>
                .o_erp_pipeline_inner { width:100% !important; table-layout:fixed !important; }
                .o_erp_pipeline_inner th, .o_erp_pipeline_inner td { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:11.5px; padding:3px 5px !important; }
                .o_erp_pipeline_inner th { white-space:normal; }
                .o_erp_pipeline_inner td.o_erp_actions_cell { overflow:visible; }
                .o_erp_activity_status_box.o_erp_wrapped_mode .o_erp_pipeline_inner .o_erp_col_activity,
                .o_erp_activity_status_box.o_erp_wrapped_mode .o_erp_pipeline_inner .o_erp_col_last_action,
                .o_erp_activity_status_box.o_erp_wrapped_mode .o_erp_pipeline_inner .o_erp_col_next_action,
                .o_erp_activity_status_box.o_erp_wrapped_mode .o_erp_pipeline_inner .o_erp_col_task,
                .o_erp_activity_status_box.o_erp_wrapped_mode .o_erp_pipeline_inner .o_erp_col_project { white-space:normal !important; overflow-wrap:anywhere; word-break:break-word; }
            </style>
        """
        html = html.replace("<table class=\"table table-sm table-bordered o_main_table o_erp_dashboard_activity_table", fit_css + "<table class=\"table table-sm table-bordered o_main_table o_erp_dashboard_activity_table", 1)
        html = self._erp_insert_strip(html, keys)
        if window_from or window_to:
            note = (
                "<div class='o_erp_pipeline_window' style='font-size:11px;color:#64748b;margin:-4px 0 8px;'>"
                "Showing due dates from <b>%s</b> to <b>%s</b> (%s days back, same days ahead, like Display Board)</div>"
            ) % (
                html_escape(window_from.strftime("%d %b %Y") if window_from else "start"),
                html_escape(window_to.strftime("%d %b %Y") if window_to else "end"),
                (today - window_from).days if window_from else "-",
            )
            html = html.replace("<div class='o_erp_pipeline_strip'", note + "<div class='o_erp_pipeline_strip'", 1)
        return html

    def _erp_pipeline_window(self):
        """Same cut-off as the Display Board: items due on/before
        cpabooks_display_board.hide_until are hidden. The future side is mirrored:
        as many days ahead as the window goes back. Empty setting = no window."""
        value = self.env["ir.config_parameter"].sudo().get_param("cpabooks_display_board.hide_until", "2026-09-30")
        try:
            hide_until = fields.Date.to_date(value.strip()) if value and value.strip() else False
        except (ValueError, TypeError):
            hide_until = False
        if not hide_until:
            return False, False
        today = fields.Date.context_today(self)
        window_from = hide_until + relativedelta(days=1)
        back_days = max((today - window_from).days, 0)
        return window_from, today + relativedelta(days=back_days)

    # ------------------------------------------------------------------
    # My Task
    # ------------------------------------------------------------------
    _MY_TASK_STATUS_GROUPS = (
        ("pending", "Pending"),
        ("in_progress", "In Progress"),
    )

    def _erp_my_task_group(self, task):
        status = task.erp_task_status if "erp_task_status" in task._fields else False
        if status in ("in_progress", "follow_up", "hold"):
            return "in_progress"
        if status in ("todo", "undefined", "other"):
            return "pending"
        key = self._erp_pipeline_task(task)
        return "in_progress" if key in ("in_progress", "hold") else "pending"

    def _get_my_task_status_data(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        if self.env.context.get("erp_my_task_by_status"):
            # My Task tab: grouped by status (Pending first), not by due date.
            grouped = {key: [] for key, _label in self._MY_TASK_STATUS_GROUPS}
            for task in self._erp_open_my_tasks():
                grouped[self._erp_my_task_group(task)].append(task)
            return [
                {
                    "key": key,
                    "label": label,
                    "tasks": sorted(grouped[key], key=lambda task: (task.date_deadline or today, task.id or 0)),
                }
                for key, label in self._MY_TASK_STATUS_GROUPS
            ]
        tasks = self._get_dashboard_tasks().filtered(
            lambda task: self._erp_pipeline_task(task) in PIPELINE_OPEN
        )
        grouped = {key: [] for key, _label in self._due_bucket_labels()}
        for task in tasks:
            grouped[self._due_bucket_key(task.date_deadline)].append(task)
        return [
            {
                "key": key,
                "label": label,
                "tasks": sorted(grouped[key], key=lambda task: (task.date_deadline or today, task.id or 0)),
            }
            for key, label in self._due_bucket_labels()
        ]

    def _build_my_task_html(self):
        html = super(ErpServiceDashboardPipeline, self.with_context(erp_my_task_by_status=True))._build_my_task_html()
        # Status groups: only the first one (Pending) starts open, the rest stay collapsed.
        html = (html or "").replace("<details>", '<details open="open">', 1)
        Task = self.env["project.task"].sudo()
        keys = []

        def _replace(match):
            task = Task.browse(int(match.group(2)))
            key = self._erp_pipeline_task(task)
            keys.append(key)
            return match.group(1) + match.group(3) + self._erp_pipeline_badge(key, re.sub(r"<[^>]+>", "", match.group(4))) + match.group(5)

        html = re.sub(
            r'(<tr class="o_erp_dashboard_my_task_row" data-task-id="(\d+)">)(.*?<td class="o_erp_col_status">)(.*?)(</td>)',
            _replace,
            html or "",
            flags=re.S,
        )
        return self._erp_insert_strip(html, keys)

    # ------------------------------------------------------------------
    # My DT
    # ------------------------------------------------------------------
    def _build_my_dt_html(self):
        self.ensure_one()
        if "document.transmission" not in self.env:
            return super()._build_my_dt_html()
        records = self._get_dashboard_dt_logs().filtered(lambda rec: self._erp_pipeline_dt(rec) in PIPELINE_OPEN)
        state_labels = dict(records._fields["state"].selection) if "state" in records._fields else {}
        # Grouped by status (Pending open, In Progress collapsed), not by due date.
        grouped = {key: [] for key, _label in self._STATUS_BUCKETS}
        for rec in records:
            grouped["in_progress" if self._erp_pipeline_dt(rec) == "in_progress" else "pending"].append(rec)
        grouped_rows = {}
        keys = []
        for key, _label in self._STATUS_BUCKETS:
            bucket = sorted(
                grouped[key],
                key=lambda rec: (fields.Date.to_date(rec.date or rec.create_date) or fields.Date.context_today(self), rec.id or 0),
            )
            rows = []
            for index, rec in enumerate(bucket, start=1):
                due = rec.date or rec.create_date
                pipe = self._erp_pipeline_dt(rec)
                keys.append(pipe)
                # Row checkbox: Done / Delete of the selected DT-Logs (Abdus 2026-12-14)
                rows.append(
                    "<tr data-dt-id='%s'><td class='o_erp_col_pick' style='text-align:center;'>"
                    "<input type='checkbox' class='o_erp_activity_pick o_erp_duty_pick' value='' data-duty-model='dt' data-duty-id='%s'/></td>"
                    "<td>%s</td><td class='o_erp_col_ref'><a href='%s'>%s</a></td><td class='o_erp_col_name'>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        rec.id,
                        rec.id,
                        index,
                        self._record_url("document.transmission", rec.id),
                        html_escape(rec.name or "-"),
                        html_escape(rec.subject or "-"),
                        html_escape(rec.partner_id.display_name if rec.partner_id else "-"),
                        html_escape(rec.project_id.display_name if rec.project_id else "-"),
                        html_escape(rec.user_id.display_name if rec.user_id else "-"),
                        self._erp_pipeline_badge(pipe, state_labels.get(rec.state, rec.state or "")),
                        html_escape(self._format_dashboard_short_date(due) if due else "-"),
                        self._aging_days(due),
                    )
                )
            grouped_rows[key] = rows
        html = self.with_context(erp_status_buckets=True)._render_due_bucket_table(
            "My DT",
            "DT-Log(s)",
            "<th style='width:30px;text-align:center;'><input type='checkbox' class='o_erp_activity_pick_all' title='Select all'/></th>"
            "<th>Sr.</th><th>DT Number</th><th>Subject</th><th>Client</th><th>Project</th><th>Assigned To</th><th>Status</th><th>Date</th><th>Aging Days</th>",
            grouped_rows,
            10,
        )
        btn = ("<button type='button' class='o_erp_activity_wrap_toggle %s' title='%s' style='border:1px solid %s; "
               "background:%s; color:#fff; padding:4px 10px; border-radius:4px; font-size:11px; font-weight:700;'>%s</button>")
        html = html.replace(
            '<div class="o_form_label" style="font-size:18px; margin-bottom:8px;">My DT</div>',
            '<div style="display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:8px;">'
            '<div class="o_form_label" style="font-size:18px; margin-bottom:0;">My DT</div><div style="display:flex; gap:6px;">'
            + btn % ("o_erp_activity_done_selected", "Set the selected DT-Logs to Closed", "#166534", "#14532d", "Done")
            + btn % ("o_erp_activity_delete_selected", "Delete the selected DT-Logs", "#7a2a2a", "#4a1616", "Delete")
            + '</div></div>',
            1,
        )
        return self._erp_insert_strip(html, keys)

    # ------------------------------------------------------------------
    # My Projects
    # ------------------------------------------------------------------
    def _get_live_projects(self):
        """My Projects: only the projects of the rows in My Task, My Activity and My DT."""
        self.ensure_one()
        projects = self._erp_open_my_tasks().mapped("project_id")
        for activity in self._erp_open_activities():
            if activity.res_model == "document.transmission":
                continue  # DT activities are shown as their DT (My DT)
            projects |= self._erp_activity_project(activity)
        if "document.transmission" in self.env:
            dts = self._get_dashboard_dt_logs().filtered(lambda rec: self._erp_pipeline_dt(rec) in PIPELINE_OPEN)
            projects |= dts.mapped("project_id")
        projects = projects.exists().filtered(lambda project: self._project_is_live(project))
        return projects.sorted(key=lambda project: ((project.name or "").lower(), project.id))

    def _build_live_projects_html(self):
        self.ensure_one()
        projects = self._get_live_projects().filtered(lambda p: self._erp_pipeline_project(p) in PIPELINE_OPEN)
        user_ids = set(self._selected_user_ids())
        grouped = {key: [] for key, _label in self._due_bucket_labels()}
        for project in projects:
            grouped[self._due_bucket_key(self._project_due_date(project))].append(project)
        grouped_rows = {}
        keys = []
        for key, _label in self._due_bucket_labels():
            bucket = sorted(
                grouped[key],
                key=lambda project: (self._project_due_date(project) or fields.Date.context_today(self), project.id or 0),
            )
            rows = []
            for index, project in enumerate(bucket, start=1):
                pipe = self._erp_pipeline_project(project)
                keys.append(pipe)
                open_tasks = project.task_ids.filtered(
                    lambda task, ids=user_ids: task.active and self._erp_pipeline_task(task) in PIPELINE_OPEN and (
                        not ids
                        or task.user_id.id in ids
                        or ("erp_process_by_id" in task._fields and task.erp_process_by_id.id in ids)
                        or ("erp_checked_by_id" in task._fields and task.erp_checked_by_id.id in ids)
                        or ("erp_approved_by_id" in task._fields and task.erp_approved_by_id.id in ids)
                    )
                )
                due = self._project_due_date(project)
                rows.append(
                    "<tr data-project-id='%s'><td class='o_erp_col_pick' style='text-align:center;'>"
                    "<input type='checkbox' class='o_erp_duty_pick' data-duty-model='project' data-duty-id='%s'/></td>"
                    "<td>%s</td><td class='o_erp_col_name'><a href='%s'>%s</a></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        project.id,
                        project.id,
                        index,
                        self._record_url("project.project", project.id),
                        html_escape(project.display_name or project.name or "-"),
                        html_escape(project.partner_id.display_name if project.partner_id else "-"),
                        html_escape(project.service_contract_id.display_name if project.service_contract_id else "-"),
                        self._erp_pipeline_badge(pipe, project.project_state_id.name if project.project_state_id else ""),
                        html_escape(project.user_id.display_name if project.user_id else "-"),
                        len(open_tasks),
                        html_escape(self._format_dashboard_short_date(due) if due else "-"),
                        self._aging_days(due),
                    )
                )
            grouped_rows[key] = rows
        html = self._render_due_bucket_table(
            "My Projects",
            "project(s)",
            "<th style='width:30px;'></th><th>Sr.</th><th>Project</th><th>Customer</th><th>CPT</th><th>State</th><th>Manager</th><th>Open Tasks</th><th>Due Date</th><th>Aging Days</th>",
            grouped_rows,
            10,
        )
        # Select projects with the row checkbox, then Done = project state Closed.
        html = html.replace(
            '<div class="o_form_label" style="font-size:18px; margin-bottom:8px;">My Projects</div>',
            '<div style="display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:8px;">'
            '<div class="o_form_label" style="font-size:18px; margin-bottom:0;">My Projects</div>'
            '<button type="button" class="o_erp_activity_wrap_toggle o_erp_activity_done_selected" '
            'title="Set the selected projects to Closed" style="border:1px solid #166534; background:#14532d; color:#fff; '
            'padding:4px 10px; border-radius:4px; font-size:11px; font-weight:700;">Done</button></div>',
            1,
        )
        return self._erp_insert_strip(html, keys)
