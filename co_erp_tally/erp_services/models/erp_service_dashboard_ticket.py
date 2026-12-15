# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.tools import html_escape


class ErpServiceDashboardTicket(models.TransientModel):
    _inherit = "erp.service.dashboard"

    my_ticket_html = fields.Html(sanitize=False, readonly=True)

    # ------------------------------------------------------------------
    # Logged-in user owns the dashboard
    # ------------------------------------------------------------------
    def _erp_take_over_foreign_dashboards(self):
        """A dashboard opened from a stale URL (e.g. created in a previous
        login on the same browser) must show the logged-in user, not the
        user of the previous session."""
        if not self.ids or self.env.su:
            return
        self.env.cr.execute(
            "SELECT id, assigned_scope FROM erp_service_dashboard WHERE id IN %s AND create_uid != %s",
            (tuple(self.ids), self.env.uid),
        )
        rows = self.env.cr.fetchall()
        if not rows:
            return
        self.env.cr.execute(
            "UPDATE erp_service_dashboard SET create_uid = %s WHERE id IN %s",
            (self.env.uid, tuple(row[0] for row in rows)),
        )
        self.invalidate_cache(["create_uid"], [row[0] for row in rows])
        own = self.browse([row[0] for row in rows if (row[1] or "selected") != "all"])
        if own:
            own.write({"dashboard_user_id": self.env.uid})

    def read(self, fields=None, load="_classic_read"):
        if not self.env.context.get("erp_skip_dashboard_live_refresh"):
            self._erp_take_over_foreign_dashboards()
        return super().read(fields, load)

    # ------------------------------------------------------------------
    # My Ticket tab
    # ------------------------------------------------------------------
    def _refresh_project_dashboard_html(self):
        result = super()._refresh_project_dashboard_html()
        for dashboard in self:
            dashboard.my_ticket_html = dashboard._build_my_ticket_html()
        return result

    def _refresh_live_activity_sections(self):
        result = super()._refresh_live_activity_sections()
        for dashboard in self:
            dashboard.with_context(erp_skip_dashboard_live_refresh=True).write({
                "my_ticket_html": dashboard._build_my_ticket_html(),
            })
        return result

    def _get_dashboard_tickets(self):
        self.ensure_one()
        Ticket = self.env["helpdesk.ticket"].sudo()
        domain = []
        if self.assigned_scope != "all":
            domain.append(("user_id", "in", self._selected_user_ids()))
        tickets = Ticket.search(domain)
        return tickets.filtered(lambda t: self._erp_pipeline_ticket(t) in ("todo", "in_progress", "hold"))

    def _build_my_ticket_html(self):
        self.ensure_one()
        if "helpdesk.ticket" not in self.env:
            return "<div class='o_form_label'>%s</div>" % html_escape(_("Helpdesk module is not installed."))
        tickets = self._get_dashboard_tickets()
        has_seq = "sequence_no" in tickets._fields
        has_due = "due_date" in tickets._fields
        priority_labels = dict(tickets._fields["priority"].selection) if "priority" in tickets._fields else {}
        colspan = 10
        header_html = (
            "<th style='width:40px;'>Sr.</th><th>Ticket No</th><th style='width:28%'>Subject</th><th>Customer</th>"
            "<th>Assigned To</th><th>Stage</th><th>Priority</th><th>Created</th><th>Due Date</th><th>Aging Days</th>"
        )
        pipes = {ticket.id: self._erp_pipeline_ticket(ticket) for ticket in tickets}
        sections = []
        for key, label in (("todo", "To Do"), ("in_progress", "In Progress"), ("hold", "Hold")):
            group = tickets.filtered(lambda t, k=key: pipes[t.id] == k)
            group = group.sorted(key=lambda t: (t.create_date or fields.Datetime.now(), t.id), reverse=True)
            rows = []
            for index, ticket in enumerate(group, start=1):
                due = (ticket.due_date if has_due else False) or ticket.sla_deadline
                created = ticket.create_date
                rows.append(
                    "<tr><td>%s</td><td><a href='%s'>%s</a></td><td title='%s'>%s</td><td>%s</td><td>%s</td>"
                    "<td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                    % (
                        index,
                        self._record_url("helpdesk.ticket", ticket.id),
                        html_escape((ticket.sequence_no if has_seq else False) or "#%s" % ticket.id),
                        html_escape(ticket.name or ""),
                        html_escape(ticket.name or "-"),
                        html_escape(ticket.partner_id.display_name if ticket.partner_id else (ticket.partner_name or "-")),
                        html_escape(ticket.user_id.display_name if ticket.user_id else "-"),
                        self._erp_pipeline_badge(key, ticket.stage_id.name if ticket.stage_id else ""),
                        html_escape(priority_labels.get(ticket.priority, ticket.priority or "-")),
                        html_escape(self._format_dashboard_short_date(created) if created else "-"),
                        html_escape(self._format_dashboard_short_date(due) if due else "-"),
                        self._aging_days(created),
                    )
                )
            body = "".join(rows) or ("<tr><td colspan='%s'>No records.</td></tr>" % colspan)
            sections.append("""
                <tr><td colspan="%s" style="padding:0;">
                    <details%s>
                        <summary class="o_erp_due_bucket_summary" style="list-style:none;cursor:pointer;background:#20485b !important;color:#ffffff !important;padding:8px 10px;">
                            <span style="color:#ffffff !important;font-weight:700;">%s</span><span style="color:#ffffff !important;"> - %s Ticket(s)</span>
                        </summary>
                        <table class="table table-sm table-bordered mb-0 o_erp_dash_bucket_inner">
                            <thead><tr>%s</tr></thead>
                            <tbody>%s</tbody>
                        </table>
                    </details>
                </td></tr>
            """ % (
                colspan,
                ' open="open"' if key in ("todo", "in_progress") else "",
                html_escape(label),
                len(group),
                header_html,
                body,
            ))
        strip = self._erp_pipeline_strip(list(pipes.values()))
        return """
            <div class="o_erp_activity_status_box o_erp_dash_bucket_box" style="margin-bottom:22px; padding:14px; border:1px solid #456; background:#f7fbfb;">
                <div class="o_form_label" style="font-size:18px; margin-bottom:8px;">My Ticket</div>
                <div style="margin-bottom:10px;"><strong>Assigned To:</strong> %s &#160;&#160; <strong>Open Tickets:</strong> %s
                    &#160;&#160;<a href="/web#model=helpdesk.ticket&amp;view_type=list">All Tickets</a></div>
                %s
                <style>
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_table { width:100%%; table-layout:fixed; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner th,
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner td { vertical-align:top; padding:4px 6px; font-size:12px; color:#0f172a !important; background:#fff !important; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner thead th { color:#0f172a !important; background:#e2e8f0 !important; font-weight:700; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner a { color:#075985 !important; }
                    .o_erp_dash_bucket_box .o_erp_dash_bucket_inner td { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner th,
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner td { color:#f8fafc !important; background:#0f172a !important; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner thead th { color:#f8fafc !important; background:#1e293b !important; }
                    body.o_erp_services_dark_shell:not(.o_erp_services_light_shell) .o_erp_dash_bucket_box .o_erp_dash_bucket_inner a { color:#7dd3fc !important; }
                </style>
                <table class="table table-sm table-bordered o_erp_dash_bucket_table">
                    <tbody>%s</tbody>
                </table>
            </div>
        """ % (
            html_escape(self._user_caption()),
            len(tickets),
            strip,
            "".join(sections),
        )
