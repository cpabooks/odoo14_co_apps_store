from odoo import api, models, fields, _

class ActivityFeedback(models.TransientModel):
    _name = 'activity.feedback'
    _description = 'Activity Feedback'

    message = fields.Text('Feedback')
    activity_id = fields.Many2one('mail.activity', 'Activity')

    def action_done(self):
        activity = self.env["mail.activity"]
        for rec in self:
            if rec.activity_id:
                rec.activity_id.action_set_activity_done(rec.message)
                rec.activity_id.compilation_date = fields.Date.today()
                activity = rec.activity_id
        if activity and hasattr(activity, "_erp_open_done_activity_page"):
            return activity._erp_open_done_activity_page()
        return {"type": "ir.actions.act_window_close"}
