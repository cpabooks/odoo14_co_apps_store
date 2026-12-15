# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _utc_to_tz(value, tz):
    import pytz
    return pytz.utc.localize(value).astimezone(tz).replace(tzinfo=None)


def _erp_shift_hours(time_from, time_to):
    start = float(time_from or 0.0)
    stop = float(time_to or 0.0)
    if not start and not stop:
        return 0.0
    if stop >= start:
        return stop - start
    return (24.0 - start) + stop


class HrEmployeeDailyContact(models.Model):
    _inherit = "hr.employee"

    daily_contact_hours = fields.Float(
        string="Daily Contact Hour",
        help="Expected working hours per day. Used on Pending Tasks print to compare with done hours.",
    )
    shift_ids = fields.One2many(
        "hr.employee.shift",
        "employee_id",
        string="Shifting",
    )
    shift_total_hours = fields.Float(
        string="Shift Total",
        compute="_compute_shift_total_hours",
        help="Sum of all shift durations. Cannot exceed Daily Contact Hour.",
    )
    shift_from = fields.Float(
        string="Shift From",
        help="Work shift start time (first shift).",
    )
    shift_to = fields.Float(
        string="Shift To",
        help="Work shift end time (first shift).",
    )
    work_pending_hours = fields.Float(
        string="Pending Work Hours",
        compute="_compute_work_pending_hours",
        help="Net remaining hours: yesterday leftover + today's daily hour minus today done.",
    )
    work_pending_as_of = fields.Date(
        string="Pending Work As Of",
        compute="_compute_work_pending_hours",
        help="The date used for Pending Work Hours (today).",
    )

    def _erp_pending_tz(self):
        import pytz
        self.ensure_one()
        name = (
            (self.user_id.tz if self.user_id else False)
            or self.env.context.get("tz")
            or self.env.user.tz
            or "UTC"
        )
        return pytz.timezone(name)

    def _erp_spent_hours(self, record, day):
        if "timesheet_ids" in record._fields:
            lines = record.timesheet_ids.filtered(lambda line: getattr(line, "date", False) == day)
            if lines:
                return sum(lines.mapped("unit_amount") or [0.0])
            return sum(record.timesheet_ids.mapped("unit_amount") or [0.0])
        if "actual_timesheet_hours" in record._fields:
            return record.actual_timesheet_hours or 0.0
        if "effective_hours" in record._fields:
            return record.effective_hours or 0.0
        return 0.0

    def _erp_task_is_done(self, task):
        if task.stage_id and task.stage_id.fold:
            return True
        stage = " ".join(((task.stage_id.name if task.stage_id else "") or "").lower().split())
        return any(token in stage for token in ("done", "complete", "closed", "finish"))

    def _erp_done_hours_on_day(self, day):
        """Hours marked done on `day` for this employee's user (print-matching)."""
        return self._erp_done_hours_in_range(day, day)

    def _erp_done_hours_in_range(self, start_day, end_day):
        """Hours marked done from start_day through end_day inclusive."""
        self.ensure_one()
        user = self.user_id
        if not user:
            return 0.0
        import pytz
        tz = self._erp_pending_tz()
        start = tz.localize(datetime.combine(start_day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        stop = tz.localize(datetime.combine(end_day + timedelta(days=1), time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        hours = 0.0

        def _period_hours(record, done_at):
            done_day = start_day
            if done_at:
                done_day = pytz.utc.localize(done_at).astimezone(tz).date()
            if "timesheet_ids" in record._fields and record.timesheet_ids:
                lines = record.timesheet_ids.filtered(
                    lambda line: getattr(line, "date", False) and start_day <= line.date <= end_day)
                return sum(lines.mapped("unit_amount") or [0.0])
            if start_day <= done_day <= end_day:
                return self._erp_spent_hours(record, done_day)
            return 0.0

        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        for act in Activity.search([
            ("state", "=", "done"),
            ("user_id", "=", user.id),
            ("write_date", ">=", start),
            ("write_date", "<", stop),
        ]):
            hours += _period_hours(act, act.write_date)

        Task = self.env["project.task"].sudo()
        for task in Task.search([
            ("active", "=", True),
            ("user_id", "=", user.id),
            ("date_last_stage_update", ">=", start),
            ("date_last_stage_update", "<", stop),
        ]):
            if not self._erp_task_is_done(task):
                continue
            hours += _period_hours(task, task.date_last_stage_update)
        return hours

    def _erp_net_work_pending(self):
        """Month-to-date: opening 0 on the 1st + daily × days − done this month."""
        self.ensure_one()
        daily = self.daily_contact_hours or 0.0
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        days = today.day
        done = self._erp_done_hours_in_range(month_start, today)
        return daily * days - done

    @api.depends("daily_contact_hours", "user_id")
    def _compute_work_pending_hours(self):
        today = fields.Date.context_today(self)
        for emp in self:
            emp.work_pending_as_of = today
            if not emp.user_id:
                emp.work_pending_hours = 0.0
                continue
            emp.work_pending_hours = emp._erp_net_work_pending()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if not fields_list or "shift_ids" in fields_list:
            res["shift_ids"] = [
                (0, 0, {"name": "Shifting 1", "sequence": 1}),
                (0, 0, {"name": "Shifting 2", "sequence": 2}),
            ]
        return res

    @api.depends("shift_ids", "shift_ids.time_from", "shift_ids.time_to", "shift_ids.hours")
    def _compute_shift_total_hours(self):
        for emp in self:
            emp.shift_total_hours = sum(_erp_shift_hours(line.time_from, line.time_to) for line in emp.shift_ids)

    def _erp_check_shift_total(self):
        for emp in self:
            total = sum(_erp_shift_hours(line.time_from, line.time_to) for line in emp.shift_ids)
            contact = emp.daily_contact_hours or 0.0
            if total > contact + 0.001:
                raise UserError(_(
                    "Shift total (%0.2f h) cannot be more than Daily Contact Hour (%0.2f h)."
                ) % (total, contact))

    @api.constrains("daily_contact_hours", "shift_ids")
    def _constrain_shift_total(self):
        self._erp_check_shift_total()

    def _erp_sync_legacy_shift(self):
        for emp in self:
            first = emp.shift_ids[:1]
            emp.shift_from = first.time_from if first else 0.0
            emp.shift_to = first.time_to if first else 0.0

    def write(self, vals):
        res = super().write(vals)
        if "shift_ids" in vals:
            self._erp_sync_legacy_shift()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._erp_sync_legacy_shift()
        return records


class HrEmployeeShift(models.Model):
    _name = "hr.employee.shift"
    _description = "Employee Shift"
    _order = "sequence, id"

    employee_id = fields.Many2one(
        "hr.employee",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Shift", required=True, default="Shifting")
    time_from = fields.Float(string="From")
    time_to = fields.Float(string="To")
    hours = fields.Float(
        string="Hours",
        compute="_compute_hours",
        store=True,
    )

    @api.depends("time_from", "time_to")
    def _compute_hours(self):
        for line in self:
            line.hours = _erp_shift_hours(line.time_from, line.time_to)

    @api.constrains("time_from", "time_to", "employee_id")
    def _constrain_employee_shift_total(self):
        self.mapped("employee_id")._erp_check_shift_total()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        emp_id = self.env.context.get("default_employee_id")
        count = self.search_count([("employee_id", "=", emp_id)]) if emp_id else 0
        n = count + 1
        if "name" in fields_list and not res.get("name"):
            res["name"] = "Shifting %s" % n
        if "sequence" in fields_list and not res.get("sequence"):
            res["sequence"] = n
        return res
