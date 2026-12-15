# -*- coding: utf-8 -*-
"""Optional print designs for My Activity Dashboard (?design=p1 / p2 / m1 / m2 on the print routes).

p1 Pending, compact portrait      p2 Pending, detailed landscape
m1 Monthly, management summary    m2 Monthly, detailed list

Same data as the current prints: open items from _erp_pending_rows, hours from _erp_done_hours_range.
p1 and m1 open from the Print buttons; without ?design= the previous prints still open. wkhtmltopdf has no flex / grid / CSS variables: tables only.
"""
from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import fields, models
from odoo.tools import html_escape

from .erp_service_dashboard_tabs_v835 import _fmt_hours, _max_words, _short_note, pytz_utc_to

CSS = """
* { box-sizing: border-box; }
body { margin: 0; font-family: Roboto, Lato, Arial, Helvetica, sans-serif; font-size: 13px; line-height: 1.4; color: #16212c; }
table { border-collapse: collapse; width: 100%; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
.lh td { padding: 0 0 8px; vertical-align: bottom; border-bottom: 2px solid #0f766e; }
.lh img { max-height: 38px; max-width: 170px; }
.lh .co { font-size: 13px; color: #5b6977; }
.lh .ti { font-size: 25px; font-weight: 700; line-height: 1.25; }
.lh .r { text-align: right; font-size: 13px; color: #5b6977; }
.lh .r b { color: #16212c; }
.kp { margin: 10px 0 4px; border: 1px solid #cfd7de; }
.kp td { padding: 7px 12px; border-left: 1px solid #e3e8ec; }
.kp td:first-child { border-left: 0; }
.kp .n { font-size: 25px; font-weight: 700; line-height: 1.15; }
.kp .l { font-size: 12px; color: #5b6977; }
h2 { margin: 16px 0 5px; font-size: 16px; font-weight: 700; page-break-after: avoid; }
h2 span { font-weight: 400; color: #5b6977; font-size: 13px; }
.t th { padding: 5px 6px; text-align: left; font-size: 12px; font-weight: 700; color: #44525f; background: #eef2f4;
        border-top: 1px solid #b9c4cd; border-bottom: 1px solid #b9c4cd; white-space: nowrap; }
.t td { padding: 5px 6px; border-bottom: 1px solid #e1e6ea; vertical-align: top; word-wrap: break-word; }
.t .f td { border-top: 1px solid #b9c4cd; border-bottom: 0; font-weight: 700; }
.t .g td { padding-top: 11px; font-size: 14px; font-weight: 700; border-bottom: 1px solid #0f766e; }
.t .c { text-align: center; } .t th.n, .t td.n { text-align: right; white-space: nowrap; }
.m { color: #5b6977; } .nw { white-space: nowrap; } .b { font-weight: 700; }
.red { color: #b42318; } .amb { color: #9a5b00; } .blu { color: #1d4ed8; } .grn { color: #0f766e; }
.act { font-size: 12px; } .act b { color: #5b6977; }
.tag { font-size: 11px; font-weight: 700; color: #5b6977; }
.note { margin-top: 8px; font-size: 12px; color: #5b6977; }
.tot { margin-top: 10px; padding: 6px 0; border-top: 2px solid #0f766e; font-weight: 700; font-size: 14px; }
.keep { page-break-inside: avoid; }
.aft { margin: 20px 0 2px; padding: 5px 10px; border-left: 5px solid #334155; background: #f1f5f9; font-weight: 700; font-size: 13px; text-transform: uppercase; letter-spacing: .4px; page-break-after: avoid; }
/* tidy layout (2026-12-12): coloured section bars in thead, zebra rows, status pills, uniform summary */
.t { margin-top: 12px; page-break-inside: auto; }
.t .sh th { color: #fff !important; font-size: 13px; font-weight: 700; padding: 6px 8px; text-transform: none; }
.t .sh .shc { font-weight: 400; font-size: 11px; opacity: .9; margin-left: 4px; }
.t tbody tr:nth-child(even) td { background: #f8fafc; }
.t .f td { background: #eef2f4 !important; }
.st { display: inline-block; padding: 1px 7px; border-radius: 9px; font-size: 11px; font-weight: 700; white-space: nowrap; border: 1px solid; }
.st.pend { color: #334155; border-color: #94a3b8; background: #f1f5f9; }
.st.prog { color: #1d4ed8; border-color: #93c5fd; background: #eff6ff; }
.aft { margin: 22px 0 0; padding: 7px 12px; background: #1e293b !important; color: #fff; border: 0 !important; border-radius: 4px; }
/* Daily Work Summary tables (2026-12-12): coloured bars, columns lined up, hours next to their label */
.sum > .sec .sech { color: #fff !important; border: 0 !important; border-radius: 3px 3px 0 0; }
.sum > .sec:nth-child(1) .sech { background: #15803d !important; }
.sum > .sec:nth-child(2) .sech { background: #0f766e !important; }
.sum > .netbox .sech { background: #334155 !important; }
.sum > .sec .sech .cnt { color: #fff !important; opacity: .85; margin-left: 4px; }
.sum table.cmp col:nth-child(1) { width: 5% !important; } .sum table.cmp col:nth-child(2) { width: 10% !important; }
.sum table.cmp col:nth-child(3) { width: 37% !important; } .sum table.cmp col:nth-child(4) { width: 9% !important; }
.sum table.cmp col:nth-child(5) { width: 9% !important; } .sum table.cmp col:nth-child(6) { width: 9% !important; }
.sum table.cmp col:nth-child(7) { width: 21% !important; }
.sum table.cmp td { background: #f8fafc; font-weight: 700; }
.sum table.done tbody tr:nth-child(even) td { background: #f8fafc; }
.sum .chip { display: inline-block; padding: 0 6px; border: 1px solid #cbd5e1; border-radius: 8px; background: #f1f5f9 !important; color: #475569 !important; }
.sum table.netled { table-layout: auto !important; margin-top: 0; }
.sum table.netled thead th { background: #f1f5f9 !important; color: #334155; }
.sum table.netled td:first-child { width: 52% !important; }
.sum table.netled td.hrs { width: 12% !important; text-align: center !important; font-weight: 700; }
.sum table.netled td.note { width: 36% !important; color: #5b6977; }
.sum table.netled tr.net td { background: #fef2f2 !important; font-weight: 700; border-top: 2px solid #334155 !important; }
.sum table.netled tr.net td.hrs { font-size: 14px; }
.t .aftr th { background: #1e293b !important; color: #fff !important; font-size: 12px; letter-spacing: .4px; text-transform: uppercase; padding: 7px 10px; border-color: #1e293b !important; }
.t:has(.aftr) { margin-top: 24px; }
.sumwrap { page-break-inside: auto; }
.dsum { page-break-after: avoid; }
.dsum { background: #0f766e !important; margin-top: 26px; page-break-before: auto; }
.sum .sec { margin: 10px 0 0 !important; border: 0 !important; }
.sum .sech { background: #e2e8f0 !important; color: #16212c !important; font-size: 13px !important; padding: 6px 8px !important;
             border: 1px solid #94a3b8 !important; border-bottom: 0 !important; }
.sum table { table-layout: fixed; width: 100%; }
.sum table.done col:nth-child(1) { width: 5% !important; } .sum table.done col:nth-child(2) { width: 10% !important; }
.sum table.done col:nth-child(3) { width: 37% !important; } .sum table.done col:nth-child(4) { width: 9% !important; }
.sum table.done col:nth-child(5) { width: 9% !important; } .sum table.done col:nth-child(6) { width: 9% !important; }
.sum table.done col:nth-child(7) { width: 21% !important; }
.sum table.cmp { margin-top: -1px; }
.sum table.cmp th { background: #f1f5f9 !important; }
.sum table.netled td:first-child { width: 40%; } .sum table.netled td.hrs { width: 15%; text-align: right; }
.sum .netbox, .sum .monthbox { border: 0 !important; border-radius: 0 !important; margin-top: 10px !important; }
.sum .sec { margin: 12px 0 0; }
.sum .sech { background: none !important; color: #16212c; font-size: 16px; font-weight: 700; padding: 4px 0; }
.sum .cnt { color: #5b6977; font-weight: 400; }
.sum .rows th { padding: 5px 6px; text-align: left; font-size: 12px; background: #eef2f4; border-top: 1px solid #b9c4cd; border-bottom: 1px solid #b9c4cd; }
.sum .rows td { padding: 5px 6px; border-bottom: 1px solid #e1e6ea; vertical-align: top; }
.sum .chip { background: none !important; color: #5b6977; font-size: 11px; font-weight: 700; }
.sum .name, .sum .hrs, .sum .net td { font-weight: 700; }
.sum .short, .sum .late { color: #b42318; } .sum .excess { color: #0f766e; } .sum .note { margin: 0; }
/* full grid borders on every table (no logo, bordered tables: 2026-12-12) */
.t, .sum .rows { border: 1px solid #94a3b8; }
.t th, .t td, .t .f td, .t .g td, .sum .rows th, .sum .rows td { border: 1px solid #94a3b8 !important; }
"""

FOOTER = """<!DOCTYPE html><html><head><meta charset="utf-8"/><script>
function subst() { var v = {}, q = document.location.search.substring(1).split('&');
for (var i = 0; i < q.length; i++) { var z = q[i].split('=', 2); v[z[0]] = decodeURIComponent(z[1] || ''); }
document.getElementById('p').innerHTML = 'Page ' + v.page + ' of ' + v.topage; }
</script></head><body onload="subst()" style="margin:0;font-family:Roboto,Arial,sans-serif;font-size:11px;color:#5b6977;">
<table style="width:100%%;border-top:1px solid #cfd7de;"><tr><td style="padding-top:4px;">%s</td>
<td id="p" style="padding-top:4px;text-align:right;"></td></tr></table></body></html>"""

SECTION_COLOURS = {"overdue": "#b42318", "today": "#b45309", "tomorrow": "#1d4ed8", "week": "#1d4ed8",
                   "month": "#0f766e", "tab": "#475569"}

BUCKETS = (("overdue", "Overdue"), ("today", "Today"), ("tomorrow", "Tomorrow"), ("week", "This Week"),
           ("month", "This Month"), ("after", "After This Month"), ("nodue", "No due date"))


class ErpServiceDashboardPrintDesigns(models.TransientModel):
    _inherit = "erp.service.dashboard"

    # ------------------------------------------------------------------ shared pieces
    def _erp_pd_bucket(self, due, today):
        """Same clubs as My Pipeline, counted from the print date."""
        due = fields.Date.to_date(due) if due else False
        if not due:
            return "nodue"
        if due < today:
            return "overdue"
        if due == today:
            return "today"
        if due == today + relativedelta(days=1):
            return "tomorrow"
        if due <= today + relativedelta(days=7):
            return "week"
        return "month" if (due.year, due.month) == (today.year, today.month) else "after"

    def _erp_pd_rows(self):
        today = self._erp_print_today()
        # Same item twice (e.g. a repeating activity due today and tomorrow): print it once,
        # the earliest due (rows come sorted by due date) (Abdus 2026-12-13).
        rows, seen = [], set()
        for row in self._erp_pending_rows():
            key = (row["type"], " ".join((row["name"] or "").lower().split()),
                   " ".join((row.get("task") or "").lower().split()), row.get("user_id") or 0)
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
        for row in rows:
            row["bucket"] = self._erp_pd_bucket(row["due"], today)
            row["prog"] = row["status_key"] in ("in_progress", "hold")
        return rows

    def _erp_pd_head(self, title, period):
        company = self.env.company
        return (
            "<table class='lh'><tr><td><div class='co'>%s</div><div class='ti'>%s</div></td>"
            "<td class='r'><b>%s</b><br/>%s<br/>Printed %s</td></tr></table>" % (
                html_escape(company.name or ""), html_escape(title),
                html_escape(self._erp_print_employee_caption()), html_escape(period),
                fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")))

    def _erp_pd_figures(self, cells):
        width = 100.0 / len(cells)
        return "<table class='kp'><tr>%s</tr></table>" % "".join(
            "<td style='width:%.2f%%'><div class='n %s'>%s</div><div class='l'>%s</div></td>" % (
                width, klass, html_escape(str(value)), html_escape(label)) for label, value, klass in cells)

    def _erp_pd_age(self, due, today):
        if not due:
            return "-"
        days = (today - fields.Date.to_date(due)).days
        if days > 0:
            return "<span class='red b'>%s d late</span>" % days
        return "<span class='amb b'>today</span>" if not days else "<span class='m'>in %s d</span>" % -days

    def _erp_pd_due(self, due):
        return fields.Date.to_date(due).strftime("%d %b %Y") if due else "-"

    def _erp_pd_status(self, row):
        return "<span class='st prog'>In Progress</span>" if row["prog"] else "<span class='st pend'>Pending</span>"

    def _erp_pd_open_figures(self, rows):
        return [
            ("Open items", len(rows), ""),
            ("Pending", len([r for r in rows if not r["prog"]]), ""),
            ("In Progress", len([r for r in rows if r["prog"]]), "blu"),
            ("of these, Overdue", len([r for r in rows if r["bucket"] == "overdue"]), "red"),
            ("of these, Due Today", len([r for r in rows if r["bucket"] == "today"]), "amb"),
        ]

    # ------------------------------------------------------------------ Pending
    def _erp_pd_pending_html(self, detailed):
        today = self._erp_print_today()
        rows = self._erp_pd_rows()
        esc = lambda value: html_escape(value or "")  # noqa: E731
        out = [self._erp_pd_head("Pending Activity Report", "As of %s" % today.strftime("%d %B %Y")),
               self._erp_pd_figures(self._erp_pd_open_figures(rows))]
        number = 0
        # Up to This Month by date; after that (and no due date) one section per tab / scope (Abdus 2026-12-12).
        sections = [(key, label, [row for row in rows if row["bucket"] == key])
                    for key, label in BUCKETS if key not in ("after", "nodue")]
        later = [row for row in rows if row["bucket"] in ("after", "nodue")]
        tab_order = ["Task", "VT Regi", "CT Regi", "Amendment", "De-Registration", "DT", "Activity", "VTF",
                     "CT Filing", "Ticket"]
        tabs = tab_order + sorted({row.get("tab") or row["type"] for row in later} - set(tab_order))
        for tab in tabs:
            sections.append(("tab", tab, [row for row in later if (row.get("tab") or row["type"]) == tab]))
        after_shown = False
        for key, label, items in sections:
            if not items:
                continue
            divider = ""
            if key == "tab" and not after_shown:
                after_shown = True
                divider = "<tr class='aftr'><th colspan='%s'>After This Month &#183; by tab</th></tr>" % (
                    10 if detailed else 7)
            body = []
            for row in items:
                number += 1
                name = (row["name"] or "-").strip()
                ref = (row.get("ref") or "").strip()
                if ref and name.startswith(ref):
                    name = name[len(ref):].lstrip(" -:") or name
                task = row.get("task") if row["type"] != "Task" else row.get("project")
                if detailed:
                    body.append(
                        "<tr><td class='m'>%s</td><td><span class='tag'>%s</span><br/>%s</td><td class='b'>%s</td>"
                        "<td>%s</td><td>%s</td><td>%s</td><td class='nw'>%s</td><td class='nw'>%s</td>"
                        "<td class='nw'>%s</td><td class='n'>%s</td></tr>" % (
                            number, esc(row["type"]), esc(ref), esc(name), esc(task) or "-",
                            esc(row["next"] or row["last"]) or "-", esc(row["user"]) or "-",
                            self._erp_pd_due(row["due"]), self._erp_pd_age(row["due"], today),
                            self._erp_pd_status(row), esc(_fmt_hours(row.get("hours")))))
                else:
                    # Last / Next action and the dashboard tab (VT Regi, CT Filing, ...), as on the previous print.
                    action = "".join(
                        "<div class='act'><b>%s:</b> %s</div>" % (label_, esc(_short_note(text.strip())))
                        for label_, text in (("Last", row["last"] or ""), ("Next", row["next"] or "")) if text.strip())
                    tab = row.get("tab") if row.get("tab") != row["type"] else ""
                    # Name max 4 words, Task max 5 words in their own column (Abdus 2026-12-12).
                    # Type in its own column after #; no small line under the Name; Age only (Abdus 2026-12-13).
                    body.append(
                        "<tr><td class='m'>%s</td><td class='nw'>%s</td><td><b>%s</b>%s</td>"
                        "<td>%s</td><td class='nw'>%s</td><td class='nw'>%s</td><td class='n'>%s</td></tr>" % (
                            number, esc(" ".join(filter(None, [row["type"], tab and "(%s)" % tab]))),
                            esc(_max_words(name, 4)), action, esc(_max_words(task, 5)) or "-",
                            self._erp_pd_age(row["due"], today), self._erp_pd_status(row),
                            esc(_fmt_hours(row.get("hours")))))
            hours = esc(_fmt_hours(sum(row.get("hours") or 0.0 for row in items), blank_zero=False))
            if detailed:
                widths = (3, 11, 22, 16, 18, 9, 7, 5, 6, 3)
                heads = ("#", "Type / Reference", "Duty", "Task / Project", "New action", "Assigned to", "Due date",
                         "Age", "Status", "EST")
                span = 9
            else:
                widths = (4, 12, 34, 26, 9, 9, 6)
                heads = ("#", "Type", "Name", "Task", "Age", "Status", "EST")
                span = 6
            # Section title sits in <thead>: it repeats on a new page and never stays alone at a page foot.
            colour = SECTION_COLOURS.get(key, "#334155")
            out.append(
                "<table class='t' style='table-layout:fixed'><colgroup>%s</colgroup>"
                "<thead>%s<tr class='sh'><th colspan='%s' style='background:%s;border-color:%s !important'>%s"
                " <span class='shc'>%s item%s</span></th></tr><tr>%s</tr></thead>"
                "<tbody>%s<tr class='f'><td colspan='%s'>%s total: %s</td><td class='n'>%s</td></tr>"
                "</tbody></table>" % (
                    "".join("<col style='width:%s%%'/>" % w for w in widths), divider, span + 1, colour, colour,
                    label, len(items), "" if len(items) == 1 else "s",
                    "".join("<th%s>%s</th>" % (" class='n'" if h == "EST" else "", h) for h in heads),
                    "".join(body), span, label, len(items), hours))
        out.append("<div class='tot'>Overall total: %s open item%s</div>" % (len(rows), "" if len(rows) == 1 else "s")
                   if rows else "<p>No pending task or activity.</p>")
        colours = {}
        out.append("<div class='sumwrap'><div class='aft dsum'>Daily Work Summary &#183; Done &amp; Net Work Pending</div>"
                   "<div class='sum'>%s</div></div>" % self._erp_done_yesterday_section(esc, colours))
        return "".join(out)

    # ------------------------------------------------------------------ Monthly
    def _erp_pd_month_done_rows(self, start_date, end_date):
        """Items behind the Done figures of _erp_done_hours_range (same three searches)."""
        tz = pytz.timezone(self.env.user.tz or self.env.context.get("tz") or "UTC")
        to_utc = lambda day: tz.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)  # noqa: E731
        start, stop = to_utc(start_date), to_utc(end_date + timedelta(days=1))
        everyone = self.assigned_scope == "all"
        user_ids = self._selected_user_ids() or [0]
        rows = []

        def add(record, kind, ref, name, project, due, done_day):
            rows.append({
                "type": kind, "ref": ref or "", "name": (name or "-").strip(), "project": project or "", "due": due,
                "done": done_day, "user": record.user_id.name or "-", "user_id": record.user_id.id or 0,
                "hours": self._erp_spent_hours_in_period(record, start_date, end_date, done_day),
            })

        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        field = "erp_done_on" if "erp_done_on" in Activity._fields else "write_date"
        domain = [("state", "=", "done"), (field, ">=", start), (field, "<", stop)]
        if not everyone:
            domain.append(("user_id", "in", user_ids))
        for act in Activity.search(domain, order="%s asc" % field):
            project = self._erp_activity_project(act)
            add(act, "DT" if "dt_source_id" in act._fields and act.dt_source_id else "Activity",
                str(self._get_activity_reference(act) or ""), act.summary or act.activity_type_id.name or act.res_name,
                project.name if project else act.res_name, act.date_deadline, pytz_utc_to(act[field], tz).date())
        domain = [("active", "=", True), ("date_last_stage_update", ">=", start), ("date_last_stage_update", "<", stop)]
        if not everyone:
            domain += ["|", "|", "|", ("user_id", "in", user_ids), ("erp_process_by_id", "in", user_ids),
                       ("erp_checked_by_id", "in", user_ids), ("erp_approved_by_id", "in", user_ids)]
        for task in self.env["project.task"].sudo().search(domain, order="date_last_stage_update asc"):
            if self._erp_pipeline_task(task) == "done":
                add(task, "Task", (task.task_seq or "") if "task_seq" in task._fields else "", task.name,
                    task.project_id.name, task.date_deadline, pytz_utc_to(task.date_last_stage_update, tz).date())
        if "helpdesk.ticket" in self.env and "job_closing_date" in self.env["helpdesk.ticket"]._fields:
            domain = [("job_closing_date", ">=", start_date), ("job_closing_date", "<=", end_date)]
            if not everyone:
                domain.append(("user_id", "in", user_ids))
            for ticket in self.env["helpdesk.ticket"].sudo().search(domain, order="job_closing_date asc"):
                if self._erp_pipeline_ticket(ticket) == "done":
                    add(ticket, "Ticket", (ticket.sequence_no or "") if "sequence_no" in ticket._fields else "",
                        ticket.name, ticket.project_id.name if "project_id" in ticket._fields else "",
                        ticket.due_date if "due_date" in ticket._fields else False, ticket.job_closing_date)
        return rows

    def _erp_pd_group(self, rows, done, key):
        """{name: [completed, pending, in progress, overdue]}"""
        out = {}
        for row in done:
            out.setdefault(row.get(key) or "-", [0, 0, 0, 0])[0] += 1
        for row in rows:
            rec = out.setdefault(row.get(key) or "-", [0, 0, 0, 0])
            rec[2 if row["prog"] else 1] += 1
            rec[3] += 1 if row["bucket"] == "overdue" else 0
        return out

    def _erp_pd_rate(self, done, total):
        return "%.0f%%" % (100.0 * done / total) if total else "-"

    def _erp_pd_group_table(self, title, head, groups, limit=False):
        items = sorted(groups.items(), key=lambda kv: (-sum(kv[1][:3]), kv[0]))
        shown = items[:limit] if limit else items
        body = []
        for name, (done, pend, prog, late) in shown:
            total = done + pend + prog
            body.append("<tr><td>%s</td><td class='n'>%s</td><td class='n'>%s</td><td class='n'>%s</td><td class='n'>%s</td>"
                        "<td class='n %s'>%s</td><td class='n b'>%s</td></tr>" % (
                            html_escape(name), total, done, pend, prog, "red b" if late else "", late,
                            self._erp_pd_rate(done, total)))
        more = "<div class='note'>%s more not listed; every item is in the figures above.</div>" % (
            len(items) - len(shown)) if len(items) > len(shown) else ""
        return ("<h2>%s</h2><table class='t'><thead><tr><th>%s</th><th class='n'>Total</th><th class='n'>Completed</th>"
                "<th class='n'>Pending</th><th class='n'>In Progress</th><th class='n'>Overdue</th><th class='n'>Completion</th>"
                "</tr></thead><tbody>%s</tbody></table>%s" % (
                    title, head, "".join(body) or "<tr><td colspan='7'>No item.</td></tr>", more))

    def _erp_pd_monthly_html(self, detailed):
        today = self._erp_print_today()
        start = today.replace(day=1)
        rows = self._erp_pd_rows()
        done = self._erp_pd_month_done_rows(start, today)
        pend = len([r for r in rows if not r["prog"]])
        prog = len(rows) - pend
        period = "%s, 1 to %s" % (today.strftime("%B %Y"), today.day)
        out = [self._erp_pd_head("Monthly Activity Report", period), self._erp_pd_figures([
            ("Total = completed + open", len(done) + len(rows), ""), ("Completed this month", len(done), "grn"),
            ("Pending", pend, ""), ("In Progress", prog, "blu"),
            ("of open, Overdue", len([r for r in rows if r["bucket"] == "overdue"]), "red"),
            ("Completion", self._erp_pd_rate(len(done), len(done) + len(rows)), "grn"),
        ])]
        # Hours: the ledger of the current Monthly print, same formula.
        user_ids = self._selected_user_ids() or []
        hours = self._erp_done_hours_range(start, today, list(user_ids))
        people = self._erp_pd_group(rows, done, "user_id")
        users = self.env["res.users"].sudo().browse(user_ids).filtered(lambda u: u.active and not u.share)
        body = []
        listed = [0, 0, 0, 0]
        for user in users.sorted(lambda u: (u.name or "").lower()):
            rec = people.pop(user.id, [0, 0, 0, 0])
            listed = [a + b for a, b in zip(listed, rec)]
            add = self._erp_contact_hours_for_user(user.id) * today.day
            spent = (hours.get(user.id) or {}).get("hours") or 0.0
            net = add - spent
            body.append(
                "<tr><td class='b'>%s</td>%s<td class='n'>%s</td><td class='n'>%s</td><td class='n b %s'>%s</td></tr>" % (
                    html_escape(user.name or "-"), self._erp_pd_people_cells(rec),
                    html_escape(_fmt_hours(add, blank_zero=False)), html_escape(_fmt_hours(spent, blank_zero=False)),
                    "red" if net > 0.001 else "grn", html_escape(_fmt_hours(net, blank_zero=False))))
        if people:
            # Items the selected users check / approve but that belong to somebody else, or have no assignee.
            rest = [sum(values) for values in zip(*people.values())]
            body.append("<tr><td>Other or no assignee</td>%s<td class='n'>-</td><td class='n'>-</td>"
                        "<td class='n'>-</td></tr>" % self._erp_pd_people_cells(rest))
        out.append(
            "<h2>By employee</h2><table class='t'><thead><tr><th>Employee</th><th class='n'>Total</th><th class='n'>Completed</th>"
            "<th class='n'>Pending</th><th class='n'>In Progress</th><th class='n'>Overdue</th><th class='n'>Completion</th>"
            "<th class='n'>Add time</th><th class='n'>Done time</th><th class='n'>Net pending</th></tr></thead>"
            "<tbody>%s</tbody></table>" % "".join(body))
        out.append("<div class='keep'>%s</div>" % self._erp_pd_group_table(
            "By type", "Type", self._erp_pd_group(rows, done, "type")))
        if not detailed:
            out.append(self._erp_pd_group_table("By project", "Project", self._erp_pd_group(rows, done, "project"), 15))
        else:
            out.append(self._erp_pd_item_table("Completed", sorted(
                done, key=lambda r: (r["user"], r["done"])), today, True))
            out.append(self._erp_pd_item_table("Open", sorted(
                rows, key=lambda r: (r["user"] or "-", r["due"] or today + relativedelta(years=50))), today, False))
        out.append(
            "<div class='note'>Completed = activities marked done, tasks moved to a done stage and tickets closed from the 1st to "
            "the print date. Pending and In Progress = open items on the print date. Overdue is part of these open items and is "
            "not added again. Completion = completed / (completed + open). Cancelled items are not counted. "
            "Add time = daily contact hours x %s days so far; net pending = opening (00:00 on the 1st) + add time - done time.</div>"
            % today.day)
        return "".join(out)

    def _erp_pd_people_cells(self, rec):
        total = sum(rec[:3])
        return "<td class='n'>%s</td><td class='n'>%s</td><td class='n'>%s</td><td class='n'>%s</td><td class='n %s'>%s</td><td class='n b'>%s</td>" % (
            total, rec[0], rec[1], rec[2], "red b" if rec[3] else "", rec[3], self._erp_pd_rate(rec[0], total))

    def _erp_pd_item_table(self, title, rows, today, closed):
        esc = lambda value: html_escape(value or "")  # noqa: E731
        body = []
        last = None
        for index, row in enumerate(rows, start=1):
            person = row["user"] or "-"
            if person != last:
                count = len([r for r in rows if (r["user"] or "-") == person])
                body.append("<tr class='g'><td colspan='8'>%s <span class='m'>%s</span></td></tr>" % (esc(person), count))
                last = person
            body.append(
                "<tr><td class='m'>%s</td><td><span class='tag'>%s</span><br/>%s</td><td class='b'>%s</td><td>%s</td>"
                "<td class='nw'>%s</td><td class='nw'>%s</td><td class='nw'>%s</td><td class='n'>%s</td></tr>" % (
                    index, esc(row["type"]), esc(row.get("ref")), esc(row["name"]), esc(row["project"]) or "-",
                    self._erp_pd_due(row["due"]),
                    self._erp_pd_due(row["done"]) if closed else self._erp_pd_age(row["due"], today),
                    "<span class='grn b'>Done</span>" if closed else self._erp_pd_status(row),
                    esc(_fmt_hours(row.get("hours")))))
        return (
            "<h2>%s <span>%s item%s</span></h2><table class='t' style='table-layout:fixed'><colgroup>"
            "<col style='width:4%%'/><col style='width:13%%'/><col style='width:35%%'/><col style='width:20%%'/>"
            "<col style='width:9%%'/><col style='width:8%%'/><col style='width:7%%'/><col style='width:4%%'/></colgroup>"
            "<thead><tr><th>#</th><th>Type / Reference</th><th>Duty</th><th>Project</th><th>Due date</th><th>%s</th>"
            "<th>Status</th><th class='n'>%s</th></tr></thead><tbody>%s</tbody></table>" % (
                title, len(rows), "" if len(rows) == 1 else "s", "Completed" if closed else "Age", "Time" if closed else "EST",
                "".join(body) or "<tr><td colspan='8'>No item.</td></tr>"))

    # ------------------------------------------------------------------ PDF
    def _erp_print_design_html(self, design):
        self.ensure_one()
        body = (self._erp_pd_pending_html(design == "p2") if design in ("p1", "p2")
                else self._erp_pd_monthly_html(design == "m2"))
        return "<!DOCTYPE html><html><head><meta charset='utf-8'/><title>%s</title><style>%s</style></head><body>%s</body></html>" % (
            "Pending Activity Report" if design in ("p1", "p2") else "Monthly Activity Report", CSS, body)

    def _erp_print_design_pdf(self, design):
        footer = FOOTER % html_escape("%s  |  %s" % (
            self.env.company.name or "", self._erp_print_employee_caption()[:120]))
        return self.env["ir.actions.report"]._run_wkhtmltopdf(
            [self._erp_print_design_html(design).encode("utf-8")],
            footer=footer.encode("utf-8"),
            landscape=design != "p1",
            specific_paperformat_args={
                "data-report-margin-top": 10, "data-report-margin-bottom": 14,
                "data-report-header-spacing": 0,
            },
            set_viewport_size=True,
        )
