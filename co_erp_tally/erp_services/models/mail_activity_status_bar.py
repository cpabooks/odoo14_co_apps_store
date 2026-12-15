# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.tools import html_escape

# Same steps as Helpdesk tickets, shown as the clickable status bar at the
# top right of the activity form.
ACTIVITY_STEPS = [
    ("todo", "To Do"),
    ("in_progress", "In Progress"),
    ("hold", "Hold"),
    ("done", "Done"),
    ("cancelled", "Cancelled"),
]
OPEN_STEPS = ("todo", "in_progress", "hold")


class MailActivityStep(models.Model):
    """Ticket-like step on activities, kept in sync with ``state``.

    Clicking Done runs the real Mark-as-Done, Cancelled runs Cancel, and
    To Do / In Progress / Hold reopen a closed activity. When the activity
    is done or cancelled by any other button, the step follows.
    """

    _inherit = "mail.activity"

    erp_last_action = fields.Text(string="Last Action", copy=False)
    erp_next_action = fields.Text(string="Next Action", copy=False)
    cpabooks_step = fields.Selection(
        ACTIVITY_STEPS,
        string="Step",
        default="todo",
        copy=False,
        index=True,
    )

    def write(self, vals):
        if self.env.context.get("cpabooks_step_sync"):
            return super().write(vals)
        step = vals.get("cpabooks_step")
        state = vals.get("state")
        if state and not step:
            if state == "done":
                vals = dict(vals, cpabooks_step="done")
            elif state == "cancel":
                vals = dict(vals, cpabooks_step="cancelled")
        res = super().write(vals)
        if state and not step and state not in ("done", "cancel"):
            reopened = self.filtered(lambda rec: rec.cpabooks_step in ("done", "cancelled"))
            if reopened:
                reopened.with_context(cpabooks_step_sync=True).write({"cpabooks_step": "todo"})
        if step:
            self._cpabooks_apply_step(step)
        return res

    def _cpabooks_apply_step(self, step):
        if step == "done":
            for rec in self.filtered(lambda r: r.state != "done"):
                rec.action_done()
        elif step == "cancelled":
            todo = self.filtered(lambda r: r.state != "cancel")
            if todo:
                todo.action_cancel()
        elif step in OPEN_STEPS:
            for rec in self.with_context(active_test=False).filtered(
                lambda r: r.state in ("done", "cancel") or not r.active
            ):
                rec._cpabooks_step_reopen()

    def _cpabooks_step_reopen(self):
        self.ensure_one()
        if self.date_deadline:
            state = self._compute_state_from_date(self.date_deadline, self.user_id.sudo().tz)
        else:
            state = "planned"
        self.with_context(active_test=False, cpabooks_step_sync=True).write({
            "active": True,
            "state": state,
        })

    def action_cpabooks_send_back(self):
        """Send Back (Abdus 2026-12-12): reopen as To Do and log who sent it back."""
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now()).strftime("%d/%m/%Y %H:%M")
        for rec in self.with_context(active_test=False):
            old = dict(ACTIVITY_STEPS).get(rec.cpabooks_step, rec.cpabooks_step or "")
            rec.write({"cpabooks_step": "todo"})
            body = _("<b>Sent back to To Do</b> by %s on %s (was %s): %s") % (
                html_escape(self.env.user.name), now, html_escape(old), html_escape(rec.summary or rec.activity_type_id.name or ""))
            rec.message_post(body=body, message_type="comment", subtype_xmlid="mail.mt_note")
            if rec.res_model and rec.res_id and rec.res_model in self.env:
                doc = self.env[rec.res_model].browse(rec.res_id).exists()
                if doc and hasattr(doc, "message_post"):
                    doc.message_post(body=body, message_type="comment", subtype_xmlid="mail.mt_note")
        return True
