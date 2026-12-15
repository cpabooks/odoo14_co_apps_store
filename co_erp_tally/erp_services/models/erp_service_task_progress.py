# -*- coding: utf-8 -*-
from datetime import timedelta
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.tools.float_utils import float_round
from odoo.tools.sql import column_exists, create_column


class ErpServiceTaskScorePoint(models.Model):
    _name = "erp.service.task.score.point"
    _description = "Task Score Point"
    _order = "sequence, id"

    task_id = fields.Many2one("project.task", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    step_sr = fields.Integer(string="Sr.", compute="_compute_step_sr")
    name = fields.Char(required=True, string="Point")
    weight_percent = fields.Float(string="Weight %", default=20.0)
    is_done = fields.Boolean(string="Done")
    is_manual = fields.Boolean(
        string="Manual",
        help="When checked, automatic month Done sync will not change this point.",
    )
    is_auto_month = fields.Boolean(
        string="Auto Month",
        help="ERP AMC monthly score point driven by Cont. start / end.",
    )
    month_start = fields.Date(string="Month Start")
    month_end = fields.Date(string="Month End")
    remarks = fields.Char(string="Remarks")

    def _auto_init(self):
        res = super()._auto_init()
        for column_name, column_type in (
            ("is_auto_month", "bool"),
            ("month_start", "date"),
            ("month_end", "date"),
            ("is_manual", "bool"),
        ):
            if not column_exists(self.env.cr, self._table, column_name):
                create_column(self.env.cr, self._table, column_name, column_type)
        return res

    @api.depends("sequence", "task_id", "task_id.task_score_point_ids.sequence")
    def _compute_step_sr(self):
        for line in self:
            ordered = line.task_id.task_score_point_ids.sorted(lambda rec: (rec.sequence, rec.id))
            line.step_sr = ordered.ids.index(line.id) + 1 if line.id in ordered.ids else 0

    def write(self, vals):
        # User toggles Done → keep after save (do not let calendar sync overwrite).
        if (
            "is_done" in vals
            and not self.env.context.get("skip_task_progress_refresh")
            and not self.env.context.get("erp_amc_month_autosync")
            and "is_manual" not in vals
        ):
            vals = dict(vals, is_manual=True)
        res = super().write(vals)
        if self.env.context.get("skip_task_progress_refresh"):
            return res
        if self.env.context.get("erp_refreshing_task_progress"):
            return res
        if any(
            key in vals
            for key in (
                "is_done",
                "weight_percent",
                "sequence",
                "name",
                "month_start",
                "month_end",
                "is_manual",
            )
        ):
            # Light refresh: recompute this task's scores only (skip month re-seed).
            tasks = self.mapped("task_id").with_context(
                erp_refreshing_task_progress=True,
                skip_task_score_seed=True,
            )
            tasks._compute_task_progress_metrics()
            tasks._compute_task_progress_graph_html()
            tasks._compute_task_progress_motivation_html()
            projects = tasks.mapped("project_id")
            if projects:
                projects.with_context(
                    erp_refreshing_task_progress=True,
                )._erp_refresh_project_progress()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get("skip_task_progress_refresh"):
            records.mapped("task_id")._erp_refresh_task_progress()
        return records

    def unlink(self):
        tasks = self.mapped("task_id")
        res = super().unlink()
        if not self.env.context.get("skip_task_progress_refresh"):
            tasks._erp_refresh_task_progress()
        return res


class ErpServiceVatChecklistLineProgress(models.Model):
    _inherit = "erp.service.vat.checklist.line"

    def write(self, vals):
        res = super().write(vals)
        if any(key in vals for key in ("is_done", "time_minutes")):
            self.mapped("activity_id")._erp_refresh_linked_task_progress()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.mapped("activity_id")._erp_refresh_linked_task_progress()
        return records

    def unlink(self):
        activities = self.mapped("activity_id")
        res = super().unlink()
        activities._erp_refresh_linked_task_progress()
        return res


class ErpServiceCtChecklistLineProgress(models.Model):
    _inherit = "erp.service.ct.checklist.line"

    def write(self, vals):
        res = super().write(vals)
        if any(key in vals for key in ("is_done", "time_minutes")):
            activities = self.mapped("activity_id")
            tasks = self.mapped("task_id")
            if activities:
                activities._erp_refresh_linked_task_progress()
            if tasks:
                tasks._erp_refresh_task_progress()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        activities = records.mapped("activity_id")
        tasks = records.mapped("task_id")
        if activities:
            activities._erp_refresh_linked_task_progress()
        if tasks:
            tasks._erp_refresh_task_progress()
        return records

    def unlink(self):
        activities = self.mapped("activity_id")
        tasks = self.mapped("task_id")
        res = super().unlink()
        if activities:
            activities._erp_refresh_linked_task_progress()
        if tasks:
            tasks._erp_refresh_task_progress()
        return res


class ErpServiceAmcChecklistLineProgress(models.Model):
    _inherit = "erp.service.amc.checklist.line"

    def write(self, vals):
        res = super().write(vals)
        if any(key in vals for key in ("is_done", "time_minutes")):
            self.mapped("task_id")._erp_refresh_task_progress()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.mapped("task_id")._erp_refresh_task_progress()
        return records

    def unlink(self):
        tasks = self.mapped("task_id")
        res = super().unlink()
        tasks._erp_refresh_task_progress()
        return res


class ProjectTask(models.Model):
    _inherit = "project.task"

    _ERP_TASK_SCORE_DEFAULT_POINTS = (
        ("Kickoff / Planning", 20.0),
        ("Data / Inputs Ready", 20.0),
        ("Work in Progress", 20.0),
        ("Review / Draft Ready", 20.0),
        ("Submitted / Closed", 20.0),
    )

    task_score_point_ids = fields.One2many(
        "erp.service.task.score.point",
        "task_id",
        string="Task Score Book",
    )
    task_book_score = fields.Float(
        string="Task Score %",
        compute="_compute_task_progress_metrics",
        store=True,
        help="Score from the Task Score checklist (5 points × 20%). Independent of activity scores.",
    )
    task_activity_score = fields.Float(
        string="Activity Score %",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_use_activity_score = fields.Boolean(
        string="Use Activity in Final Progress",
        default=False,
        help="Off (default): Final Progress uses Task Score only. "
             "On: Final Progress = max(Task Score, Activity Score), same as before.",
    )
    task_progress_percent = fields.Float(
        string="Task Progress %",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_score = fields.Float(
        string="Task Score %",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_earned_amount = fields.Monetary(
        string="Earned Amount",
        currency_field="currency_id",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_pending_amount = fields.Monetary(
        string="Pending Amount",
        currency_field="currency_id",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_days_remaining = fields.Integer(
        string="Days Left",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_remaining_label = fields.Char(
        string="Time Left",
        compute="_compute_task_progress_metrics",
        store=True,
    )
    task_progress_graph_html = fields.Html(
        string="Task Progress Graph",
        compute="_compute_task_progress_graph_html",
        sanitize=False,
    )
    task_progress_motivation_html = fields.Html(
        string="Motivation / Target",
        compute="_compute_task_progress_motivation_html",
        sanitize=False,
    )
    task_progress_activity_ids = fields.Many2many(
        "mail.activity",
        compute="_compute_task_progress_activity_ids",
        string="Score Activities",
    )

    def _auto_init(self):
        columns = {
            "task_book_score": "float8",
            "task_activity_score": "float8",
            "task_use_activity_score": "bool",
            "task_progress_percent": "float8",
            "task_score": "float8",
            "task_earned_amount": "numeric",
            "task_pending_amount": "numeric",
            "task_days_remaining": "int4",
            "task_remaining_label": "varchar",
        }
        for column_name, column_type in columns.items():
            if not column_exists(self.env.cr, "project_task", column_name):
                create_column(self.env.cr, "project_task", column_name, column_type)
                if column_name == "task_use_activity_score":
                    # Default off for all existing tasks.
                    self.env.cr.execute(
                        "UPDATE project_task SET task_use_activity_score = FALSE "
                        "WHERE task_use_activity_score IS NULL"
                    )
        return super()._auto_init()

    @api.model
    def _erp_task_score_table_exists(self):
        self._cr.execute("""
            SELECT 1
              FROM information_schema.tables
             WHERE table_name = 'erp_service_task_score_point'
        """)
        return bool(self._cr.fetchone())

    @api.model
    def _erp_task_default_score_points(self):
        return list(self._ERP_TASK_SCORE_DEFAULT_POINTS)

    def _erp_task_uses_amc_monthly_score(self):
        """ERP AMC scope tasks use 12 monthly auto points instead of 5 general points."""
        self.ensure_one()
        if "erp_amc_has_scope" in self._fields and self.erp_amc_has_scope:
            return True
        scope_name = (self.contract_scope_id.name or "").strip().lower() if self.contract_scope_id else ""
        return "erp" in scope_name and "amc" in scope_name

    def _erp_amc_score_contract_dates(self):
        """Return (start, end) for AMC monthly scoring from Cont. dates."""
        self.ensure_one()
        start = getattr(self, "cpabooks_shell_contract_start", False) or False
        end = getattr(self, "cpabooks_shell_contract_expiry", False) or False
        if not start and self.date_deadline:
            end = fields.Date.to_date(self.date_deadline)
            start = end - relativedelta(months=12) + relativedelta(days=1)
        if start and not end:
            start = fields.Date.to_date(start)
            end = start + relativedelta(months=12) - relativedelta(days=1)
        if start:
            start = fields.Date.to_date(start)
        if end:
            end = fields.Date.to_date(end)
        return start, end

    def _erp_amc_monthly_score_template(self):
        """Build exactly 12 month rows from Cont. start (clipped by Cont. end)."""
        self.ensure_one()
        start, end = self._erp_amc_score_contract_dates()
        if not start:
            return []
        if not end or end < start:
            end = start + relativedelta(months=12) - relativedelta(days=1)

        weights = [float_round(100.0 / 12.0, precision_digits=2)] * 11
        weights.append(float_round(100.0 - sum(weights), precision_digits=2))

        rows = []
        for index in range(12):
            month_start = start + relativedelta(months=index)
            month_end = start + relativedelta(months=index + 1) - relativedelta(days=1)
            if month_start > end:
                # Pad remaining slots on last valid day so UI always shows 12 months.
                month_start = end
                month_end = end
            elif month_end > end:
                month_end = end
            label = month_start.strftime("%b %Y")
            rows.append((label, weights[index], month_start, month_end))
        return rows

    def _erp_task_score_active_stage(self):
        """Monthly/auto Task Score maintenance applies only while work is open."""
        self.ensure_one()
        stage_name = (self.stage_id.name or "").strip()
        return stage_name in ("In Progress", "To Do", "Hold", "Undefined")

    def _erp_sync_amc_monthly_score_points(self, force_reset=False):
        """Ensure 12 auto-month Task Score points for ERP AMC tasks.

        - force_reset=True (status change): clear manual flags, Done = month finished.
        - otherwise: keep user-saved manual Done; only fill missing month rows.
        """
        if self.env.context.get("skip_task_score_seed"):
            return
        if not self._erp_task_score_table_exists():
            return
        today = fields.Date.context_today(self)
        Point = self.env["erp.service.task.score.point"].with_context(
            skip_task_progress_refresh=True,
            erp_amc_month_autosync=True,
        )
        for task in self:
            if not task._erp_task_uses_amc_monthly_score():
                continue
            # Closed tasks: do not keep re-syncing month rows (avoids write loops).
            if not force_reset and not task._erp_task_score_active_stage():
                continue
            template = task._erp_amc_monthly_score_template()
            if not template:
                continue

            existing = task.task_score_point_ids
            legacy = existing.filtered(lambda p: not p.is_auto_month)
            if legacy:
                legacy.with_context(skip_task_progress_refresh=True).unlink()
                existing = task.task_score_point_ids

            by_start = {
                fields.Date.to_date(p.month_start): p
                for p in existing
                if p.month_start
            }
            keep = Point.browse()
            for index, (name, weight, month_start, month_end) in enumerate(template, start=1):
                calendar_done = bool(month_end and month_end < today)
                point = by_start.get(month_start)
                vals = {
                    "sequence": index * 10,
                    "name": name,
                    "weight_percent": weight,
                    "is_auto_month": True,
                    "month_start": month_start,
                    "month_end": month_end,
                }
                if point:
                    updates = dict(vals)
                    if force_reset:
                        updates.update({
                            "is_manual": False,
                            "is_done": calendar_done,
                            "remarks": _("Finished") if calendar_done else _("Pending"),
                        })
                    elif point.is_manual:
                        # Keep user-saved Done; only refresh labels around it.
                        updates["remarks"] = (
                            _("Manual") if point.is_done else _("Pending (manual)")
                        )
                    else:
                        updates.update({
                            "is_done": calendar_done,
                            "remarks": _("Finished") if calendar_done else _("Pending"),
                        })
                    point.write(updates)
                    keep |= point
                else:
                    vals.update({
                        "task_id": task.id,
                        "is_done": calendar_done,
                        "is_manual": False,
                        "remarks": _("Finished") if calendar_done else _("Pending"),
                    })
                    keep |= Point.create(vals)

            obsolete = existing - keep
            if obsolete:
                obsolete.with_context(skip_task_progress_refresh=True).unlink()

    def _erp_ensure_task_score_points(self, force_amc_reset=False):
        if self.env.context.get("skip_task_score_seed"):
            return
        if not self._erp_task_score_table_exists():
            return

        amc_tasks = self.filtered(lambda t: t._erp_task_uses_amc_monthly_score())
        other_tasks = self - amc_tasks
        if amc_tasks:
            amc_tasks._erp_sync_amc_monthly_score_points(force_reset=force_amc_reset)

        template = self._erp_task_default_score_points()
        Point = self.env["erp.service.task.score.point"].with_context(
            skip_task_progress_refresh=True,
            erp_amc_month_autosync=True,
        )
        for task in other_tasks:
            if task.task_score_point_ids:
                continue
            for index, (name, weight) in enumerate(template, start=1):
                Point.create({
                    "task_id": task.id,
                    "sequence": index * 10,
                    "name": name,
                    "weight_percent": weight,
                    "is_done": False,
                    "is_auto_month": False,
                })

    def _erp_activity_progress_score(self, activity):
        """Pick the best available checklist score for one activity."""
        if getattr(activity, "erp_vat_is_filing", False) and "vat_score" in activity._fields:
            return float(activity.vat_score or 0.0)
        if getattr(activity, "erp_ct_is_filing", False) and "ct_score" in activity._fields:
            return float(activity.ct_score or 0.0)
        state = getattr(activity, "state", False)
        if state == "done":
            return 100.0
        if state in ("cancel", "cancelled"):
            return None
        return 0.0

    def _erp_collect_activity_scores(self):
        self.ensure_one()
        scores = []
        activities = self._get_service_activities().get(self.id, self.env["mail.activity"])
        for activity in activities:
            score = self._erp_activity_progress_score(activity)
            if score is None:
                continue
            scores.append(score)
        if getattr(self, "erp_amc_is_schedule", False) and "amc_score" in self._fields:
            scores.append(float(self.amc_score or 0.0))
        if getattr(self, "is_registration_scope", False) and "registration_progress" in self._fields:
            scores.append(float(self.registration_progress or 0.0))
        if getattr(self, "erp_ct_is_filing", False) and "ct_score" in self._fields and self.ct_checklist_line_ids:
            # Task-level CT checklist (when present) also feeds the pool.
            scores.append(float(self.ct_score or 0.0))
        return scores

    def _erp_sync_score_points_from_activity(self, activity_score):
        """Auto-mark non-manual points from activity score bands (20% each)."""
        self.ensure_one()
        if not self.task_score_point_ids:
            return
        ordered = self.task_score_point_ids.sorted(lambda rec: (rec.sequence, rec.id))
        cumulative = 0.0
        for point in ordered:
            cumulative += point.weight_percent or 0.0
            if point.is_manual:
                continue
            should_done = activity_score >= (cumulative - 0.01)
            if bool(point.is_done) != should_done:
                point.with_context(skip_task_progress_refresh=True).write({"is_done": should_done})

    def _erp_format_remaining_label(self, days):
        if days is False or days is None:
            return ""
        if days < 0:
            overdue = abs(days)
            if overdue >= 365:
                years = overdue // 365
                return _("%s year(s) overdue") % years
            if overdue >= 30:
                months = overdue // 30
                return _("%s month(s) overdue") % months
            return _("%s day(s) overdue") % overdue
        if days == 0:
            return _("Due today")
        if days >= 365:
            return _("~%s year(s) left") % (days // 365)
        if days >= 30:
            return _("~%s month(s) left") % (days // 30)
        if days >= 7:
            return _("~%s week(s) left") % (days // 7)
        return _("%s day(s) left") % days

    @api.depends(
        "task_score_point_ids.is_done",
        "task_score_point_ids.weight_percent",
        "task_use_activity_score",
        "service_amount",
        "currency_id",
        "date_deadline",
        "amc_score",
        "registration_progress",
        "ct_score",
        "erp_amc_is_schedule",
        "erp_amc_has_scope",
        "is_registration_scope",
        "erp_ct_is_filing",
        "cpabooks_shell_contract_start",
        "cpabooks_shell_contract_expiry",
        "contract_scope_id",
    )
    def _compute_task_progress_metrics(self):
        today = fields.Date.context_today(self)
        for task in self:
            book_weight = sum(point.weight_percent or 0.0 for point in task.task_score_point_ids)
            book_done = sum(
                (point.weight_percent or 0.0)
                for point in task.task_score_point_ids
                if point.is_done
            )
            if book_weight:
                book_score = 100.0 * book_done / book_weight
            else:
                book_score = 0.0

            activity_scores = task._erp_collect_activity_scores()
            activity_score = (
                sum(activity_scores) / float(len(activity_scores))
                if activity_scores else 0.0
            )

            # Default: Final Progress = Task Score only.
            # Toggle on: Final Progress = max(Task Score, Activity Score).
            if task.task_use_activity_score:
                progress = max(book_score or 0.0, activity_score or 0.0)
            else:
                progress = book_score or 0.0

            progress = float_round(max(min(progress, 100.0), 0.0), precision_digits=2)
            book_score = float_round(max(min(book_score, 100.0), 0.0), precision_digits=2)
            activity_score = float_round(max(min(activity_score, 100.0), 0.0), precision_digits=2)

            amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
            earned = float_round(amount * progress / 100.0, precision_digits=2)
            pending = float_round(max(amount - earned, 0.0), precision_digits=2)

            days_left = False
            remaining_label = ""
            if task.date_deadline:
                days_left = (task.date_deadline - today).days
                remaining_label = task._erp_format_remaining_label(days_left)

            task.task_book_score = book_score
            task.task_activity_score = activity_score
            task.task_progress_percent = progress
            task.task_score = progress
            task.task_earned_amount = earned
            task.task_pending_amount = pending
            task.task_days_remaining = days_left if days_left is not False else 0
            task.task_remaining_label = remaining_label

    @api.depends(
        "task_progress_percent",
        "task_book_score",
        "task_activity_score",
        "task_use_activity_score",
    )
    def _compute_task_progress_graph_html(self):
        for task in self:
            width = max(min(task.task_progress_percent or 0.0, 100.0), 0.0)
            task.task_progress_graph_html = (
                "<div style='max-width:480px'>"
                "<div style='display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px;'>"
                "<span>%s</span><span>%s%%</span>"
                "</div>"
                "<div style='height:14px;background:#d9e2ec;border-radius:999px;overflow:hidden;'>"
                "<div style='height:14px;width:%s%%;background:linear-gradient(90deg,#0f766e,#14b8a6);'></div>"
                "</div>"
                "<div style='margin-top:8px;font-size:12px;opacity:0.85;'>"
                "%s: %s%% &nbsp;|&nbsp; %s: %s%% &nbsp;|&nbsp; %s: %s"
                "</div></div>"
            ) % (
                _("Task Progress"),
                round(width, 2),
                round(width, 2),
                _("Task Score"),
                round(task.task_book_score or 0.0, 2),
                _("Activity Score"),
                round(task.task_activity_score or 0.0, 2),
                _("Use Activity"),
                _("On") if task.task_use_activity_score else _("Off"),
            )

    @api.depends(
        "task_progress_percent",
        "task_earned_amount",
        "task_pending_amount",
        "service_amount",
        "date_deadline",
        "task_remaining_label",
        "currency_id",
    )
    def _compute_task_progress_motivation_html(self):
        today = fields.Date.context_today(self)
        for task in self:
            amount = task.service_amount or getattr(task, "amount", 0.0) or 0.0
            progress = task.task_progress_percent or 0.0
            pending = task.task_pending_amount or 0.0
            earned = task.task_earned_amount or 0.0
            currency = task.currency_id
            fmt = currency.symbol if currency else ""

            def money(value):
                return "%s %s" % (fmt, "{:,.2f}".format(value or 0.0))

            # Motivation targets: finish remaining today / this week / this month.
            week_end = today + timedelta(days=(6 - today.weekday()))
            if today.month == 12:
                month_end = today.replace(day=31)
            else:
                month_end = (today.replace(month=today.month + 1, day=1) - timedelta(days=1))

            due = task.date_deadline
            days_left = (due - today).days if due else None

            today_target = pending
            week_target = pending
            month_target = pending
            if days_left and days_left > 0:
                # Spread remaining billable value across remaining days (simple pace).
                daily = pending / float(days_left)
                days_to_week = max((week_end - today).days + 1, 1)
                days_to_month = max((month_end - today).days + 1, 1)
                week_target = min(pending, daily * days_to_week)
                month_target = min(pending, daily * days_to_month)

            one_point = amount * ((task.task_score_point_ids[:1].weight_percent or 20.0) / 100.0)
            remaining_points = len(task.task_score_point_ids.filtered(lambda p: not p.is_done))
            next_label = _("Next month / point")
            if task._erp_task_uses_amc_monthly_score():
                next_label = _("Next finished month")

            task.task_progress_motivation_html = (
                "<div style='max-width:720px;line-height:1.45'>"
                "<p><strong>%s</strong></p>"
                "<ul>"
                "<li>%s: <strong>%s</strong> (%s%%) — %s: <strong>%s</strong></li>"
                "<li>%s: <strong>%s</strong></li>"
                "<li>%s: <strong>%s</strong></li>"
                "</ul>"
                "<p><strong>%s</strong></p>"
                "<ul>"
                "<li>%s → <strong>%s</strong></li>"
                "<li>%s → <strong>%s</strong></li>"
                "<li>%s → <strong>%s</strong></li>"
                "<li>%s → <strong>%s</strong> (%s)</li>"
                "</ul>"
                "<p style='opacity:0.85'>%s</p>"
                "</div>"
            ) % (
                _("Progress &amp; billing target"),
                _("Earned (by progress)"),
                money(earned),
                round(progress, 2),
                _("Pending"),
                money(pending),
                _("Cont. Amount"),
                money(amount),
                _("Time left"),
                task.task_remaining_label or _("No due date"),
                _("If you finish work…"),
                _("Today (clear remaining)"),
                money(today_target),
                _("This week (paced)"),
                money(week_target),
                _("This month (paced)"),
                money(month_target),
                next_label,
                money(one_point),
                _("%s pending") % remaining_points,
                _(
                    "ERP AMC Task Score = finished months / 12 from Cont. start–end. "
                    "Final progress uses Task Score; turn on Use Activity to take "
                    "max(Task Score, Activity Score)."
                )
                if task._erp_task_uses_amc_monthly_score()
                else _(
                    "Project score = weighted sum of its tasks. "
                    "Final progress uses Task Score; turn on Use Activity to take "
                    "max(Task Score, Activity Score)."
                ),
            )

    def _compute_task_progress_activity_ids(self):
        activity_map = self._get_service_activities()
        empty = self.env["mail.activity"]
        for task in self:
            task.task_progress_activity_ids = activity_map.get(task.id, empty)

    def _erp_refresh_task_progress(self, force_amc_reset=False):
        if self.env.context.get("skip_task_progress_refresh"):
            return
        if self.env.context.get("erp_refreshing_task_progress"):
            return
        tasks = self.exists()
        if not tasks:
            return
        tasks = tasks.with_context(erp_refreshing_task_progress=True)
        tasks._erp_ensure_task_score_points(force_amc_reset=force_amc_reset)
        # Task Score drives Final Progress by default; Activity only when toggle is on.
        tasks._compute_task_progress_metrics()
        tasks._compute_task_progress_graph_html()
        tasks._compute_task_progress_motivation_html()
        projects = tasks.mapped("project_id")
        if projects:
            projects._erp_refresh_project_progress()

    @api.model_create_multi
    def create(self, vals_list):
        tasks = super().create(vals_list)
        tasks._erp_ensure_task_score_points()
        tasks._erp_refresh_task_progress()
        return tasks

    def write(self, vals):
        stage_changed = "stage_id" in vals
        res = super().write(vals)
        if self.env.context.get("erp_refreshing_task_progress"):
            return res
        if self.env.context.get("skip_task_progress_refresh"):
            return res
        watch = {
            "service_amount",
            "amount",
            "date_deadline",
            "contract_scope_id",
            "amc_score",
            "registration_progress",
            "ct_score",
            "cpabooks_shell_contract_start",
            "cpabooks_shell_contract_expiry",
            "task_use_activity_score",
        }
        if stage_changed:
            # Status change → reset AMC months to calendar finished/pending (drop manual).
            self._erp_refresh_task_progress(force_amc_reset=True)
        elif watch.intersection(vals):
            self._erp_refresh_task_progress()
        return res

    @api.model
    def action_open_erp_task_in_progress(self):
        """Open Task in Progress list immediately (no bulk sync on every click).

        Stage sync from open activities still runs on activity create/write/unlink.
        Heavy AMC score refresh is not done here — scores are stored and updated
        when score points / activities change.
        """
        return self.env["ir.actions.act_window"]._for_xml_id(
            "co_erp_tally.erp_service_task_in_progress_action"
        )


class ProjectProject(models.Model):
    _inherit = "project.project"

    erp_project_progress_percent = fields.Float(
        string="Project Progress %",
        compute="_compute_erp_project_progress",
        store=True,
    )
    erp_project_earned_amount = fields.Monetary(
        string="Project Earned",
        currency_field="currency_id",
        compute="_compute_erp_project_progress",
        store=True,
    )
    erp_project_pending_amount = fields.Monetary(
        string="Project Pending",
        currency_field="currency_id",
        compute="_compute_erp_project_progress",
        store=True,
    )
    erp_project_cont_amount = fields.Monetary(
        string="Project Cont. Amount",
        currency_field="currency_id",
        compute="_compute_erp_project_progress",
        store=True,
    )
    erp_project_progress_graph_html = fields.Html(
        string="Project Progress Graph",
        compute="_compute_erp_project_progress_graph_html",
        sanitize=False,
    )

    def _auto_init(self):
        columns = {
            "erp_project_progress_percent": "float8",
            "erp_project_earned_amount": "numeric",
            "erp_project_pending_amount": "numeric",
            "erp_project_cont_amount": "numeric",
        }
        for column_name, column_type in columns.items():
            if not column_exists(self.env.cr, "project_project", column_name):
                create_column(self.env.cr, "project_project", column_name, column_type)
        return super()._auto_init()

    @api.depends(
        "task_ids.task_progress_percent",
        "task_ids.task_earned_amount",
        "task_ids.task_pending_amount",
        "task_ids.service_amount",
        "currency_id",
    )
    def _compute_erp_project_progress(self):
        for project in self:
            tasks = project.task_ids.filtered(lambda t: t.active)
            total_amount = sum(tasks.mapped("service_amount")) or 0.0
            earned = sum(tasks.mapped("task_earned_amount")) or 0.0
            pending = sum(tasks.mapped("task_pending_amount")) or 0.0
            if total_amount:
                # Amount-weighted progress across tasks.
                weighted = sum(
                    (t.service_amount or 0.0) * (t.task_progress_percent or 0.0)
                    for t in tasks
                )
                progress = weighted / total_amount
            elif tasks:
                progress = sum(tasks.mapped("task_progress_percent")) / float(len(tasks))
            else:
                progress = 0.0
            project.erp_project_cont_amount = float_round(total_amount, precision_digits=2)
            project.erp_project_earned_amount = float_round(earned, precision_digits=2)
            project.erp_project_pending_amount = float_round(pending, precision_digits=2)
            project.erp_project_progress_percent = float_round(
                max(min(progress, 100.0), 0.0), precision_digits=2
            )

    @api.depends("erp_project_progress_percent")
    def _compute_erp_project_progress_graph_html(self):
        for project in self:
            width = max(min(project.erp_project_progress_percent or 0.0, 100.0), 0.0)
            project.erp_project_progress_graph_html = (
                "<div style='max-width:480px'>"
                "<div style='display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px;'>"
                "<span>%s</span><span>%s%%</span>"
                "</div>"
                "<div style='height:14px;background:#d9e2ec;border-radius:999px;overflow:hidden;'>"
                "<div style='height:14px;width:%s%%;background:linear-gradient(90deg,#1d4ed8,#3b82f6);'></div>"
                "</div></div>"
            ) % (_("Project Progress"), round(width, 2), round(width, 2))

    def _erp_refresh_project_progress(self):
        projects = self.exists()
        if not projects:
            return
        projects._compute_erp_project_progress()
        projects._compute_erp_project_progress_graph_html()


class MailActivity(models.Model):
    _inherit = "mail.activity"

    def action_duplicate_activity(self):
        """Duplicate activity and open the new record on the ERP shell form."""
        self.ensure_one()
        action = super().action_duplicate_activity()
        if not isinstance(action, dict):
            return action
        form_view = self.env.ref(
            "co_erp_tally.mail_activity_view_form_cpabooks_shell",
            raise_if_not_found=False,
        )
        if form_view:
            action["views"] = [(form_view.id, "form")]
            action["view_id"] = form_view.id
        return action

    def _erp_refresh_linked_task_progress(self):
        Task = self.env["project.task"]
        tasks = self.env["project.task"]
        for activity in self:
            task = False
            if hasattr(activity, "_erp_activity_resolve_task"):
                task = activity._erp_activity_resolve_task(activity)
            if not task and "erp_task_id" in activity._fields and activity.erp_task_id:
                task = activity.erp_task_id
            if not task and "task_id" in activity._fields and activity.task_id:
                task = activity.task_id
            if not task and activity.res_model == "project.task" and activity.res_id:
                task = Task.browse(activity.res_id)
            if task:
                tasks |= task
        if tasks:
            tasks._erp_refresh_task_progress()
