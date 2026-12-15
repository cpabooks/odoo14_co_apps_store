# -*- coding: utf-8 -*-
"""Print Pending Task (?design=p1): "Activity & Work Performance" one-page report (Abdus 2026-12-13).

01 Workload by due window   02 Recorded vs target hours (target = contract hour, recorded = done hour)
03 Priority activities (overdue, today, tomorrow)   04 Scope pending (tasks by scope, only scopes with items)
05 Today completed (+ total time)   06 Daily work performance   07 Net work pending

wkhtmltopdf 0.12 has no flex / grid: tables only. Printed full bleed (no page margins), so wkhtmltopdf is
called here directly instead of through the company paper format.
"""
import logging
import os
import subprocess
import tempfile
from datetime import timedelta

from odoo import fields, models
from odoo.tools import html_escape

from .erp_service_dashboard_tabs_v835 import _fmt_hours, _max_words, _short_note

_logger = logging.getLogger(__name__)

BG = "#dbe4ee"

CSS = """
* { box-sizing: border-box; -webkit-print-color-adjust: exact; }
html, body { margin: 0; padding: 0; background: %(bg)s; }
body { font-family: 'DejaVu Sans', Arial, sans-serif; color: #1e293b; font-size: 12.5px; }
table { border-collapse: collapse; }
.hd { background: #172a46; color: #fff; padding: 0 40px 14px; border-bottom: 4px solid #2cc4b8; }
.hd .co { color: #5fe0d3; font-weight: bold; font-size: 11.5px; letter-spacing: .5px; }
.hd .ti { font-size: 25px; font-weight: bold; margin: 3px 0 3px; }
.hd .sub { color: #c9d4e2; font-size: 11.5px; }
.pg { padding: 16px 40px 0; }
.kpi { width: 100%%; border-collapse: separate; border-spacing: 0; table-layout: fixed; }
.kpi td.g, .two td.g { width: 10px; padding: 0 !important; background: transparent !important; border: 0 !important; }
.kpi td { color: #fff; padding: 14px 16px 16px; border-radius: 7px; border-left: 5px solid rgba(0,0,0,.35); }
.kpi .n { font-size: 34px; font-weight: bold; line-height: 1.1; }
.kpi .l { font-size: 12.5px; font-weight: bold; text-transform: uppercase; letter-spacing: .3px; }
.two { width: 100%%; border-collapse: separate; border-spacing: 0; margin-top: 18px; table-layout: fixed; }
.two td.g { width: 16px; }
.two > tbody > tr > td.p { vertical-align: top; border-radius: 8px; padding: 0; }
.box { border-radius: 8px; margin-top: 18px; }
.bh { color: #fff; font-weight: bold; font-size: 14.5px; letter-spacing: .4px; text-transform: uppercase;
      padding: 11px 18px; border-radius: 8px 8px 0 0; }
.bb { padding: 12px 14px 14px; }
.bars { width: 100%%; }
.bars td { padding: 6px 4px; font-size: 13px; }
.bars td.lb { width: 40%%; }
.bars td.val { width: 15%%; text-align: right; font-weight: bold; }
.track { height: 11px; border-radius: 6px; background: #d5dde6; position: relative; }
.fill { height: 11px; border-radius: 6px; }
.grid { width: 100%%; table-layout: fixed; }
.grid th { text-align: left; font-size: 12px; font-weight: bold; padding: 8px 8px; white-space: nowrap; }
.grid td { padding: 7px 8px; font-size: 12.5px; vertical-align: top; word-wrap: break-word; }
.grid .r { text-align: right; }
.grid td.sub { color: #475569; }
.grid .ln { font-size: 12px; color: #334155; }
.tot td { font-weight: bold; }
.pfoot { color: #c0392b; font-weight: bold; font-size: 13.5px; padding: 12px 6px 2px; letter-spacing: .3px; }
.net { background: #22385c; color: #fff; border-radius: 8px; margin-top: 14px; padding: 9px 18px 10px; }
.net .t { color: #5fe0d3; font-weight: bold; font-size: 12.5px; letter-spacing: .4px; text-transform: uppercase; }
.net table { width: 100%%; table-layout: fixed; margin-top: 4px; }
.net .k { color: #c9d4e2; font-size: 11.5px; }
.net .v { font-size: 22px; font-weight: bold; line-height: 1.2; }
.fn { color: #475569; font-size: 10.5px; padding: 8px 2px 0; line-height: 1.6; }
tr { page-break-inside: avoid; }
.box, .two, .net { page-break-inside: avoid; }
""" % {"bg": BG}

FOOTER = """<!DOCTYPE html><html><head><meta charset="utf-8"/><script>
function subst() { var v = {}, q = document.location.search.substring(1).split('&');
for (var i = 0; i < q.length; i++) { var z = q[i].split('=', 2); v[z[0]] = decodeURIComponent(z[1] || ''); }
function p(n) { n = parseInt(n || '0', 10); return (n < 10 ? '0' : '') + n; }
document.getElementById('p').innerHTML = p(v.page) + ' / ' + p(v.topage); }
</script></head><body onload="subst()" style="margin:0;background:%s;font-family:'DejaVu Sans',Arial,sans-serif;font-size:11px;color:#475569;">
<table style="width:100%%;border-collapse:collapse;"><tr>
<td style="padding:6px 40px 0;">CPAbooks ERP&nbsp;&nbsp;/&nbsp;&nbsp;Employee management report</td>
<td id="p" style="padding:6px 40px 0;text-align:right;"></td></tr></table></body></html>""" % BG

HEADER = """<!DOCTYPE html><html><head><meta charset="utf-8"/><script>
function subst() { var v = {}, q = document.location.search.substring(1).split('&');
for (var i = 0; i < q.length; i++) { var z = q[i].split('=', 2); v[z[0]] = decodeURIComponent(z[1] || ''); }
document.body.style.background = v.page === '1' ? '#172a46' : '%s'; }
</script></head><body onload="subst()" style="margin:0;height:40px;background:%s;"></body></html>""" % (BG, BG)

# Page body height in CSS px (A4 297 mm - 8 mm top - 11 mm bottom, 96 dpi, zoom 0.86; measured 1222), a bit under.
PAGE_PX = 1221.5

# Panel colours: (header, body, table head, table head text, zebra)
C_WORK = ("#0f7c80", "#bfe6e4")
C_HOURS = ("#6a4fa8", "#ddd4f3")
C_PRIO = ("#a84a1a", "#f4d6c0", "#efbb93", "#8a3a10", "#f9e2d1")
C_SCOPE = ("#2558a8", "#c9dcf5", "#a9c6ee", "#1e3f7a", "#dde9f9")
C_DONE = ("#26784a", "#c5e8cf", "#a8d9b6", "#1f6a3e", "#dcf1e2")
C_PERF = ("#a33a5e", "#f3d0dd", "#ecb4c8", "#7f2346", "#f8e1ea")


class ErpServiceDashboardPrintPendingV2(models.TransientModel):
    _inherit = "erp.service.dashboard"

    # ------------------------------------------------------------------ data
    def _erp_pp2_hours(self, today, done_rows):
        """Target = contract hour, recorded = done hour; per user, summed for the print."""
        include_ids = self._selected_user_ids()
        yesterday = today - timedelta(days=1)
        today_rows = [r for r in done_rows if r["when"] == "today"]
        yday_rows = [r for r in done_rows if r["when"] != "today"]
        today_map = self._erp_done_hours_by_user(today_rows, include_ids)
        yday_map = self._erp_done_hours_by_user(yday_rows, include_ids)
        before_map, days_before = {}, 0
        if today.day > 1:
            days_before = yesterday.day
            before_map = self._erp_done_hours_range(today.replace(day=1), yesterday, include_ids)
        target = opening = 0.0
        for key in set(today_map) | set(yday_map):
            rec = today_map.get(key) or yday_map.get(key) or {}
            uid = rec.get("user_id") or 0
            daily = self._erp_contact_hours_for_user(uid)
            target += daily
            if today.day > 1:
                done_before = (before_map.get(uid) or before_map.get(key) or {}).get("hours") or 0.0
                opening += daily * days_before - done_before
        rec_today = sum(r.get("hours") or 0.0 for r in today_rows)
        rec_yday = sum(r.get("hours") or 0.0 for r in yday_rows)
        return {
            "yesterday": yesterday, "today_rows": today_rows, "yday_rows": yday_rows,
            "target": target, "rec_today": rec_today, "rec_yday": rec_yday,
            "opening": opening, "net": opening + target - rec_today,
        }

    # ------------------------------------------------------------------ pieces
    @staticmethod
    def _erp_pp2_h(value, dash=False):
        if dash and not value:
            return "&#8212;"
        return html_escape(_fmt_hours(value, blank_zero=False))

    @staticmethod
    def _erp_pp2_signed(value):
        text = _fmt_hours(abs(value), blank_zero=False)
        return ("-" if value < -0.0001 else "+") + text

    def _erp_pp2_box(self, number, title, colours, inner, extra_title=""):
        return (
            "<div class='bh' style='background:%s'>%s&nbsp;&nbsp;/&nbsp;&nbsp;%s%s</div>"
            "<div class='bb'>%s</div>" % (colours[0], number, title, extra_title, inner))

    def _erp_pp2_bars(self, items, maximum):
        out = []
        for label, value, text, colour, text_colour in items:
            width = 0 if not maximum else max(3.0, 100.0 * (value or 0.0) / maximum) if value else 0
            fill = "<div class='fill' style='width:%.1f%%;background:%s'></div>" % (width, colour) if width else ""
            out.append(
                "<tr><td class='lb'>%s</td><td><div class='track'>%s</div></td>"
                "<td class='val' style='color:%s'>%s</td></tr>" % (label, fill, text_colour, text))
        return "<table class='bars'>%s</table>" % "".join(out)

    def _erp_pp2_grid(self, colours, widths, heads, body_rows, total_row=None, right=(), row_bgs=None):
        head = "".join(
            "<th style='color:%s;background:%s%s'>%s</th>" % (
                colours[3], colours[2], ";text-align:right" if i in right else "", h)
            for i, h in enumerate(heads))
        body = []
        for n, cells in enumerate(body_rows):
            bg = "#ffffff" if n % 2 == 0 else colours[4]
            if row_bgs and n < len(row_bgs) and row_bgs[n]:
                bg = row_bgs[n][n % 2] if isinstance(row_bgs[n], tuple) else row_bgs[n]
            body.append("<tr>%s</tr>" % "".join(
                "<td class='%s' style='background:%s'>%s</td>" % ("r" if i in right else "", bg, c)
                for i, c in enumerate(cells)))
        if total_row:
            bg = "#ffffff" if len(body_rows) % 2 == 0 else colours[4]
            body.append("<tr class='tot'>%s</tr>" % "".join(
                "<td class='%s' style='background:%s'>%s</td>" % ("r" if i in right else "", bg, c)
                for i, c in enumerate(total_row)))
        return (
            "<table class='grid'><colgroup>%s</colgroup><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (
                "".join("<col style='width:%s%%'/>" % w for w in widths), head, "".join(body)))

    # ------------------------------------------------------------------ page
    def _erp_pp2_html(self):
        self.ensure_one()
        esc = lambda value: html_escape(value or "")  # noqa: E731
        today = self._erp_print_today()
        rows = self._erp_pd_rows()
        _t, _y, _tz, done_rows = self._erp_done_yesterday_rows()
        hours = self._erp_pp2_hours(today, done_rows)
        company = (self.env.company.name or "").strip()
        parts = company.split(" ", 1)
        company_txt = " / ".join(esc(p) for p in parts).upper()
        printed = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")
        employee = (self._erp_print_employee_caption() or "").rstrip(".").upper()

        overdue = [r for r in rows if r["bucket"] == "overdue"]
        due_today = [r for r in rows if r["bucket"] == "today"]
        tomorrow = [r for r in rows if r["bucket"] == "tomorrow"]
        future = [r for r in rows if r["bucket"] not in ("overdue", "today", "tomorrow")]
        prog = [r for r in rows if r["prog"]]

        out = [
            "<div class='hd'><div class='co'>%s</div><div class='ti'>Activity &amp; Work Performance</div>"
            "<div class='sub'>%s&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;As of %s&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;Printed %s</div></div>" % (
                company_txt, esc(employee), today.strftime("%d %b %Y"), printed),
            "<div class='pg'>",
        ]
        # KPI cards
        cards = (("Open items", len(rows), "#22385c"), ("Pending", len(rows) - len(prog), "#0f7c80"),
                 ("In progress", len(prog), "#6a4fa8"), ("Overdue", len(overdue), "#b83c50"),
                 ("Due today", len(due_today), "#9a6417"))
        out.append("<table class='kpi'><tr>%s</tr></table>" % "<td class='g'></td>".join(
            "<td style='background:%s'><div class='n'>%s</div><div class='l'>%s</div></td>" % (c, n, l)
            for l, n, c in cards))

        # 01 workload + 02 hours
        work = [("Overdue", len(overdue), str(len(overdue)), "#c0394f", "#b83c50")]
        if due_today:
            work.append(("Due today", len(due_today), str(len(due_today)), "#b7791f", "#9a6417"))
        work += [("Tomorrow", len(tomorrow), str(len(tomorrow)), "#6a4fa8", "#6a4fa8"),
                 ("Future / no date", len(future), str(len(future)), "#0f7c80", "#0f7c80")]
        work_html = self._erp_pp2_bars(work, max([w[1] for w in work] + [1]))
        hrs = [
            ("Yesterday target", hours["target"], self._erp_pp2_h(hours["target"], True), "#6a4fa8", "#6a4fa8"),
            ("Yesterday Done", hours["rec_yday"], self._erp_pp2_h(hours["rec_yday"], True), "#0f7c80", "#0f7c80"),
            ("Today target", hours["target"], self._erp_pp2_h(hours["target"], True), "#6a4fa8", "#6a4fa8"),
            ("Today Done", hours["rec_today"], self._erp_pp2_h(hours["rec_today"], True), "#0f7c80", "#0f7c80"),
        ]
        hrs_html = self._erp_pp2_bars(hrs, max([h[1] for h in hrs] + [0.01]))
        out.append(
            "<table class='two'><tr><td class='p' style='background:%s'>%s</td><td class='g'></td>"
            "<td class='p' style='background:%s'>%s</td></tr></table>" % (
                C_WORK[1], self._erp_pp2_box("01", "Workload by due window", C_WORK, work_html),
                C_HOURS[1], self._erp_pp2_box("02", "Recorded vs target hours", C_HOURS, hrs_html)))

        # 03 priority
        prio = overdue + due_today + tomorrow
        body = []
        for n, row in enumerate(prio, 1):
            name = (row["name"] or "-").strip()
            ref = (row.get("ref") or "").strip()
            if ref and name.startswith(ref):
                name = name[len(ref):].lstrip(" -:") or name
            lines = "".join(
                "<div class='ln'>%s: %s</div>" % (k, esc(_short_note(v.strip())))
                for k, v in (("Last", row["last"] or ""), ("Next", row["next"] or "")) if v.strip())
            task = row.get("task") if row["type"] != "Task" else row.get("project")
            days = (today - fields.Date.to_date(row["due"])).days if row["due"] else 0
            age = "%s d late" % days if days > 0 else ("Today" if days == 0 else "Tomorrow")
            body.append([
                "%s / %s" % (n, esc(row.get("tab") or row["type"])),
                "%s%s" % (esc(_max_words(name, 6)), lines),
                esc(_max_words(task, 5)) or "-",
                age, "In Progress" if row["prog"] else "Pending",
                esc(_fmt_hours(row.get("hours"), blank_zero=False)),
            ])
        if not body:
            body.append(["-", "No overdue or tomorrow item.", "", "", "", ""])
        heads = ("# / Type", "Activity / Last &amp; next action", "Task", "Age", "Status", "EST")
        prio_table = self._erp_pp2_grid(C_PRIO, (15, 34, 22, 11, 11, 7), heads, body)
        foot = ["OVERDUE&nbsp;&nbsp;%s / %s h" % (len(overdue), self._erp_pp2_h(sum(r.get("hours") or 0 for r in overdue)))]
        if due_today:
            foot.append("TODAY&nbsp;&nbsp;%s / %s h" % (len(due_today), self._erp_pp2_h(sum(r.get("hours") or 0 for r in due_today))))
        foot.append("TOMORROW&nbsp;&nbsp;%s / %s h" % (len(tomorrow), self._erp_pp2_h(sum(r.get("hours") or 0 for r in tomorrow))))
        title = "Priority activities&nbsp;&nbsp;&nbsp;&#8226;&nbsp;&nbsp;&nbsp;%s" % (
            "Overdue, today &amp; tomorrow" if due_today else "Overdue &amp; tomorrow")
        out.append("<div class='box' style='background:%s'>%s</div>" % (C_PRIO[1], self._erp_pp2_box(
            "03", title, C_PRIO,
            prio_table + "<div class='pfoot'>%s</div>" % "&nbsp;&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;&nbsp;".join(foot))))

        # 04 scope + 05 today completed
        tasks = [r for r in rows if r["type"] == "Task"]
        others = [r for r in rows if r["type"] != "Task"]
        scopes = []
        for row in tasks:
            label = (row.get("scope") or "").strip() or "No scope"
            if label not in scopes:
                scopes.append(label)
        srows, tp, ti, te = [], 0, 0, 0.0
        for label in scopes:
            items = [r for r in tasks if ((r.get("scope") or "").strip() or "No scope") == label]
            p_ = len([r for r in items if not r["prog"]])
            i_ = len(items) - p_
            e_ = sum(r.get("hours") or 0.0 for r in items)
            tp, ti, te = tp + p_, ti + i_, te + e_
            srows.append([esc(label), p_, i_, len(items), self._erp_pp2_h(e_)])
        scope_total = ["Total", tp, ti, tp + ti, self._erp_pp2_h(te)] if srows else None
        if not srows:
            srows = [["No pending task.", "", "", "", ""]]
        scope_html = self._erp_pp2_grid(C_SCOPE, (34, 15, 16, 13, 22),
                                        ("Scope", "Pending", "In prog.", "Open", "EST"), srows, scope_total)
        # 05: today's done items, then yesterday's under their own sub-head with subtotal (Abdus 2026-12-14)
        # Yesterday part in amber so it stands apart from today's green (Abdus 2026-12-14)
        drows, dbgs = [], []
        for label, day, items, rec in (("Today", today, hours["today_rows"], hours["rec_today"]),
                                       ("Yesterday", hours["yesterday"], hours["yday_rows"], hours["rec_yday"])):
            is_y = label == "Yesterday"
            grp = "<b style='color:%s'>%%s</b>" % ("#92400e" if is_y else C_DONE[3])
            start = len(drows)
            drows.append([grp % ("%s &#183; %s &nbsp;(%s)" % (label, day.strftime("%d %b"), len(items))), "",
                          grp % self._erp_pp2_h(rec, True)])
            if not items:
                drows.append(["<span style='color:#64748b'>No activity completed %s.</span>" % label.lower(), "", ""])
            for row in items:
                delta = (row["due"] - day).days if row.get("due") else None
                age = "-" if delta is None else ("+%s" % delta if delta > 0 else str(delta))
                drows.append(["&nbsp;&nbsp;" + esc(_max_words((row["name"] or "").replace("**", ""), 10)), age, self._erp_pp2_h(row.get("hours"), True)])
            dbgs += [("#fde68a", "#fde68a") if (is_y and i == start) else (("#fffbeb", "#fef3c7") if is_y else None)
                     for i in range(start, len(drows))]
        # No 2-day total row: each day's sub-head already shows its time (Abdus 2026-12-15)
        done_html = self._erp_pp2_grid(C_DONE, (70, 14, 16), ("Activity (Done)", "Age", "Time"), drows, None,
                                       row_bgs=dbgs)
        n_done = len(hours["today_rows"])
        n_yday = len(hours["yday_rows"])
        out.append(
            "<table class='two'><tr><td class='p' style='background:%s'>%s</td><td class='g'></td>"
            "<td class='p' style='background:%s'>%s</td></tr></table>" % (
                C_SCOPE[1], self._erp_pp2_box("04", "Scope pending", C_SCOPE, scope_html),
                C_DONE[1], self._erp_pp2_box(
                    "05", "Completed&nbsp;&nbsp;&#8226;&nbsp;&nbsp;Today %s / Yesterday %s" % (n_done, n_yday),
                    C_DONE, done_html)))

        # 06 daily work performance
        perf = []
        for label, day, qty, rec in (("Yesterday", hours["yesterday"], len(hours["yday_rows"]), hours["rec_yday"]),
                                     ("Today", today, len(hours["today_rows"]), hours["rec_today"])):
            perf.append(["%s (%s)" % (label, day.strftime("%d %b")), qty, self._erp_pp2_h(hours["target"], True),
                         self._erp_pp2_h(rec, True), self._erp_pp2_signed(rec - hours["target"])])
        perf_html = self._erp_pp2_grid(C_PERF, (30, 15, 17, 17, 21),
                                       ("Period", "Done qty", "Target", "Done time", "Difference"), perf)
        out.append("<div class='box' style='background:%s'>%s</div>" % (
            C_PERF[1], self._erp_pp2_box("06", "Daily work performance", C_PERF, perf_html)))

        # 07 net work pending
        net = hours["net"]
        out.append(
            "<div class='net'><div class='t'>07&nbsp;&nbsp;/&nbsp;&nbsp;Net work pending</div><table><tr>"
            "<td><div class='k'>Opening balance</div><div class='v'>%s</div></td>"
            "<td><div class='k'>Daily target (+)</div><div class='v'>%s</div></td>"
            "<td><div class='k'>Recorded (-)</div><div class='v'>%s</div></td>"
            "<td><div class='k'>Net pending</div><div class='v' style='color:%s'>%s</div></td>"
            "</tr></table></div>" % (
                self._erp_pp2_h(hours["opening"]), self._erp_pp2_h(hours["target"]),
                self._erp_pp2_h(hours["rec_today"]), "#f6a8b3" if net > 0.001 else "#86efac",
                self._erp_pp2_h(net)))

        notes = ["Scope = task category. Other activities: %s pending / EST %s. Future details excluded; included in overall counts." % (
            len(others), self._erp_pp2_h(sum(r.get("hours") or 0.0 for r in others)))]
        line2 = []
        if not hours["yday_rows"]:
            line2.append("Yesterday: no completed activity.")
        line2.append("Dash indicates unrecorded time. Hours shown as HH:MM.")
        notes.append(" ".join(line2))
        out.append("<div class='fn'>%s</div></div>" % "<br/>".join(notes))
        return ("<!DOCTYPE html><html><head><meta charset='utf-8'/><title>Activity &amp; Work Performance</title>"
                "<style>%s</style><!--FILL--></head><body>%s</body></html>" % (CSS, "".join(out)))

    # ------------------------------------------------------------------ Monthly (?design=m1), same look (Abdus 2026-12-13)
    def _erp_mm2_html(self):
        self.ensure_one()
        esc = lambda value: html_escape(value or "")  # noqa: E731
        today = self._erp_print_today()
        start = today.replace(day=1)
        rows = self._erp_pd_rows()
        done = self._erp_pd_month_done_rows(start, today)
        prog = [r for r in rows if r["prog"]]
        pend = len(rows) - len(prog)
        overdue = [r for r in rows if r["bucket"] == "overdue"]
        total = len(done) + len(rows)
        company = (self.env.company.name or "").strip()
        company_txt = " / ".join(esc(p) for p in company.split(" ", 1)).upper()
        printed = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")
        employee = (self._erp_print_employee_caption() or "").rstrip(".").upper()

        # Hours: same ledger as the monthly print (opening 00:00 on the 1st, target = contract hour x days).
        user_ids = list(self._selected_user_ids() or [])
        hours = self._erp_done_hours_range(start, today, user_ids)
        users = self.env["res.users"].sudo().browse(user_ids).filtered(lambda u: u.active and not u.share)
        people = self._erp_pd_group(rows, done, "user_id")
        emp_rows, t_target, t_done, listed = [], 0.0, 0.0, [0, 0, 0, 0]
        for user in users.sorted(lambda u: (u.name or "").lower()):
            rec = people.pop(user.id, [0, 0, 0, 0])
            listed = [a + b for a, b in zip(listed, rec)]
            target = self._erp_contact_hours_for_user(user.id) * today.day
            spent = (hours.get(user.id) or {}).get("hours") or 0.0
            t_target, t_done = t_target + target, t_done + spent
            n = sum(rec[:3])
            emp_rows.append([esc(user.name or "-"), n, rec[0], rec[1], rec[2], rec[3], self._erp_pd_rate(rec[0], n),
                             self._erp_pp2_h(target), self._erp_pp2_h(spent, True), self._erp_pp2_h(target - spent)])
        if people:
            rest = [sum(values) for values in zip(*people.values())]
            n = sum(rest[:3])
            emp_rows.append(["Other or no assignee", n, rest[0], rest[1], rest[2], rest[3],
                             self._erp_pd_rate(rest[0], n), "-", "-", "-"])
        net = t_target - t_done

        out = [
            "<div class='hd'><div class='co'>%s</div><div class='ti'>Monthly Activity &amp; Work Performance</div>"
            "<div class='sub'>%s&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;%s, 1 to %s&nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp;Printed %s</div></div>" % (
                company_txt, esc(employee), today.strftime("%B %Y"), today.day, printed),
            "<div class='pg'>",
        ]
        cards = (("Total items", total, "#22385c"), ("Completed", len(done), "#26784a"),
                 ("Pending", pend, "#0f7c80"), ("In progress", len(prog), "#6a4fa8"),
                 ("Overdue", len(overdue), "#b83c50"))
        out.append("<table class='kpi'><tr>%s</tr></table>" % "<td class='g'></td>".join(
            "<td style='background:%s'><div class='n'>%s</div><div class='l'>%s</div></td>" % (c, n, l)
            for l, n, c in cards))

        work = [("Completed", len(done), str(len(done)), "#26784a", "#26784a"),
                ("Pending", pend, str(pend), "#0f7c80", "#0f7c80"),
                ("In progress", len(prog), str(len(prog)), "#6a4fa8", "#6a4fa8"),
                ("Overdue (open)", len(overdue), str(len(overdue)), "#c0394f", "#b83c50")]
        work_html = self._erp_pp2_bars(work, max(total, 1)) + (
            "<div style='padding:6px 4px 0;font-weight:bold;color:#0f7c80'>Completion&nbsp;&nbsp;%s</div>"
            % self._erp_pd_rate(len(done), total))
        hrs = [("Target to date", t_target, self._erp_pp2_h(t_target, True), "#6a4fa8", "#6a4fa8"),
               ("Done to date", t_done, self._erp_pp2_h(t_done, True), "#0f7c80", "#0f7c80"),
               ("Net pending", max(net, 0.0), self._erp_pp2_h(net), "#c0394f", "#b83c50" if net > 0.001 else "#26784a")]
        hrs_html = self._erp_pp2_bars(hrs, max([h[1] for h in hrs] + [0.01])) + (
            "<div style='padding:6px 4px 0;color:#475569'>Target = contract hour x %s days</div>" % today.day)
        out.append(
            "<table class='two'><tr><td class='p' style='background:%s'>%s</td><td class='g'></td>"
            "<td class='p' style='background:%s'>%s</td></tr></table>" % (
                C_WORK[1], self._erp_pp2_box("01", "Month completion", C_WORK, work_html),
                C_HOURS[1], self._erp_pp2_box("02", "Month hours", C_HOURS, hrs_html)))

        heads = ("Employee", "Total", "Done", "Pending", "In prog.", "Overdue", "Rate", "Target", "Done h", "Net")
        out.append("<div class='box' style='background:%s'>%s</div>" % (C_PRIO[1], self._erp_pp2_box(
            "03", "By employee", C_PRIO, self._erp_pp2_grid(
                C_PRIO, (22, 7, 7, 8, 8, 8, 7, 11, 11, 11), heads,
                emp_rows or [["No employee.", "", "", "", "", "", "", "", "", ""]], right=(1, 2, 3, 4, 5, 6, 7, 8, 9)))))

        def group_rows(key, limit=False):
            items = sorted(self._erp_pd_group(rows, done, key).items(), key=lambda kv: (-sum(kv[1][:3]), kv[0]))
            shown = items[:limit] if limit else items
            blank = "No project" if key == "project" else "-"
            body = [[esc(name if name and name != "-" else blank), sum(v[:3]), v[0], v[1], v[2], v[3],
                     self._erp_pd_rate(v[0], sum(v[:3]))] for name, v in shown]
            return body, len(items) - len(shown)

        heads = ("%s", "Total", "Completed", "Pending", "In prog.", "Overdue", "Completion")
        type_rows, _more = group_rows("type")
        out.append("<div class='box' style='background:%s'>%s</div>" % (C_SCOPE[1], self._erp_pp2_box(
            "04", "By type", C_SCOPE, self._erp_pp2_grid(
                C_SCOPE, (34, 11, 11, 11, 11, 11, 11), (heads[0] % "Type",) + heads[1:],
                type_rows or [["No item.", "", "", "", "", "", ""]], right=(1, 2, 3, 4, 5, 6)))))
        proj_rows, more = group_rows("project", 15)
        note = ("<div style='padding:8px 4px 0;color:#475569'>%s more not listed; every item is in the figures above.</div>"
                % more) if more else ""
        # Long list: may continue on the next page (no blank gap at the foot of page 1).
        out.append("<div class='box' style='background:%s;page-break-inside:auto'>%s</div>" % (C_DONE[1], self._erp_pp2_box(
            "05", "By project&nbsp;&nbsp;&#8226;&nbsp;&nbsp;top 15", C_DONE, self._erp_pp2_grid(
                C_DONE, (34, 11, 11, 11, 11, 11, 11), (heads[0] % "Project",) + heads[1:],
                proj_rows or [["No item.", "", "", "", "", "", ""]], right=(1, 2, 3, 4, 5, 6)) + note)))

        out.append(
            "<div class='net'><div class='t'>06&nbsp;&nbsp;/&nbsp;&nbsp;Net work pending (month)</div><table><tr>"
            "<td><div class='k'>Opening (1st)</div><div class='v'>00:00</div></td>"
            "<td><div class='k'>Target to date (+)</div><div class='v'>%s</div></td>"
            "<td><div class='k'>Done (-)</div><div class='v'>%s</div></td>"
            "<td><div class='k'>Net pending</div><div class='v' style='color:%s'>%s</div></td>"
            "</tr></table></div>" % (
                self._erp_pp2_h(t_target), self._erp_pp2_h(t_done),
                "#f6a8b3" if net > 0.001 else "#86efac", self._erp_pp2_h(net)))
        out.append(
            "<div class='fn'>Completed = activities marked done, tasks moved to a done stage and tickets closed from the 1st "
            "to the print date. Pending / In progress = open items on the print date; Overdue is part of them.<br/>"
            "Completion = completed / (completed + open). Target = contract hour x %s days; net = opening (00:00 on the 1st) "
            "+ target - done. Hours shown as HH:MM.</div></div>" % today.day)
        return ("<!DOCTYPE html><html><head><meta charset='utf-8'/><title>Monthly Activity &amp; Work Performance</title>"
                "<style>%s</style><!--FILL--></head><body>%s</body></html>" % (CSS, "".join(out)))

    def _erp_pp2_pdf(self, design="p1"):
        """Full-bleed A4: wkhtmltopdf called directly (company paper format margins would leave white edges)."""
        tmp = tempfile.mkdtemp(prefix="erp_pp2_")
        body_path = os.path.join(tmp, "body.html")
        foot_path = os.path.join(tmp, "footer.html")
        head_path = os.path.join(tmp, "header.html")
        pdf_path = os.path.join(tmp, "report.pdf")
        try:
            html = self._erp_mm2_html() if design == "m1" else self._erp_pp2_html()
            with open(foot_path, "w", encoding="utf-8") as handle:
                handle.write(FOOTER)
            with open(head_path, "w", encoding="utf-8") as handle:
                handle.write(HEADER)
            # Pass 1 counts the pages; pass 2 stretches the light background to the end of the last page.
            pages = 0
            for fill in (None, True):
                if fill:
                    if not pages:
                        break
                    html = html.replace("<!--FILL-->", "<style>body { min-height: %spx; }</style>" % (pages * PAGE_PX))
                with open(body_path, "w", encoding="utf-8") as handle:
                    handle.write(html)
                if not self._erp_pp2_run(body_path, head_path, foot_path, pdf_path):
                    return self._erp_print_design_pdf_v1(design)
                if not fill:
                    pages = self._erp_pp2_count_pages(pdf_path)
            with open(pdf_path, "rb") as handle:
                return handle.read()
        finally:
            for path in (body_path, foot_path, head_path, pdf_path):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            try:
                os.rmdir(tmp)
            except OSError:
                pass

    @staticmethod
    def _erp_pp2_count_pages(pdf_path):
        try:
            from PyPDF2 import PdfFileReader
            with open(pdf_path, "rb") as handle:
                return PdfFileReader(handle, strict=False).getNumPages()
        except Exception:  # pragma: no cover - keep the print working without the fill
            return 0

    def _erp_pp2_run(self, body_path, head_path, foot_path, pdf_path):
        from odoo.addons.base.models.ir_actions_report import _get_wkhtmltopdf_bin
        cmd = [_get_wkhtmltopdf_bin(), "--quiet", "--encoding", "utf-8", "--page-size", "A4",
               "--margin-top", "8", "--margin-left", "0", "--margin-right", "0", "--margin-bottom", "11",
               "--header-html", head_path, "--header-spacing", "0",
               "--footer-html", foot_path, "--footer-spacing", "0", "--disable-smart-shrinking",
               "--dpi", "96", "--zoom", "0.86", "--print-media-type", body_path, pdf_path]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        if proc.returncode not in (0, 1) or not os.path.exists(pdf_path):
            _logger.warning("Pending print v2 failed: %s", proc.stderr[-500:])
            return False
        return True

    def _erp_print_design_pdf_v1(self, design):
        return super(ErpServiceDashboardPrintPendingV2, self)._erp_print_design_pdf(design)

    def _erp_print_design_pdf(self, design):
        if design in ("p1", "m1"):
            return self._erp_pp2_pdf(design)
        return super()._erp_print_design_pdf(design)
