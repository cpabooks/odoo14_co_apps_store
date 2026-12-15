# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class ErpServicePipelineActions(http.Controller):
    """Done / Delete for the DT-Log and ticket rows of My Pipeline (activities keep their own route)."""

    @http.route("/erp_services/dashboard/duty_bulk_action", type="json", auth="user")
    def duty_bulk_action(self, items=None, action_key=False, **kwargs):
        if action_key not in ("done", "delete"):
            return {"ok": False}
        ids = {"dt": [], "ticket": [], "project": []}
        for item in items or []:
            model = (item or {}).get("model")
            try:
                rec_id = int((item or {}).get("id") or 0)
            except (TypeError, ValueError):
                rec_id = 0
            if model in ids and rec_id:
                ids[model].append(rec_id)
        count = 0
        env = request.env
        if ids["dt"] and "document.transmission" in env:
            dts = env["document.transmission"].browse(ids["dt"]).exists()
            if action_key == "done":
                if hasattr(dts, "action_mark_closed"):
                    dts.action_mark_closed()
                else:
                    dts.write({"state": "closed"})
            else:
                dts.unlink()
            count += len(ids["dt"])
        if ids["ticket"] and "helpdesk.ticket" in env:
            tickets = env["helpdesk.ticket"].browse(ids["ticket"]).exists()
            # Tickets are never deleted from the dashboard: Delete = Cancelled (history kept).
            state = "done" if action_key == "done" else "cancelled"
            if hasattr(tickets, "_set_ticket_state"):
                tickets._set_ticket_state(state)
            count += len(tickets)
        if ids["project"] and action_key == "done":
            # My Projects Done: project state -> the first state that reads as done (e.g. Closed).
            from ..models.erp_service_dashboard_pipeline import _pipeline_from_text
            states = env["erp.service.project.state"].search([])
            done_state = states.filtered(lambda st: _pipeline_from_text(st.name) == "done")[:1]
            if not done_state:
                return {"ok": False}
            projects = env["project.project"].browse(ids["project"]).exists()
            projects.write({"project_state_id": done_state.id})
            count += len(projects)
        return {"ok": True, "count": count}
