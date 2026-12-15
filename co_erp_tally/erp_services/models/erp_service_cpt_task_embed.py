# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ErpServiceCptTaskEmbedMixin(models.AbstractModel):
    _name = "erp.service.cpt.task.embed.mixin"
    _description = "Mirror linked task notebook pages on CPT forms"

    embed_task_id = fields.Many2one(
        "project.task",
        compute="_compute_embed_task_id",
        string="Linked Task",
    )
    embed_task_description = fields.Html(related="embed_task_id.description", readonly=False)
    embed_task_timesheet_ids = fields.One2many(related="embed_task_id.timesheet_ids", readonly=False)
    embed_task_child_ids = fields.One2many(related="embed_task_id.child_ids", readonly=False)
    embed_task_description_lines = fields.One2many(related="embed_task_id.description_lines", readonly=False)
    embed_task_activity_count = fields.Integer(related="embed_task_id.activity_count")
    embed_task_activity_forecast_hours = fields.Float(related="embed_task_id.activity_forecast_hours")
    embed_task_activity_actual_hours = fields.Float(related="embed_task_id.activity_actual_hours")
    embed_task_activity_variance_hours = fields.Float(related="embed_task_id.activity_variance_hours")
    embed_task_activity_close_until_date = fields.Date(related="embed_task_id.activity_close_until_date", readonly=False)
    embed_task_is_closed = fields.Boolean(related="embed_task_id.is_closed")
    embed_task_is_group = fields.Boolean(related="embed_task_id.is_group", readonly=False)
    embed_task_erp_message_board_html = fields.Html(related="embed_task_id.erp_message_board_html")
    embed_task_erp_document_line_ids = fields.One2many(related="embed_task_id.erp_document_line_ids", readonly=False)
    embed_task_registration_progress = fields.Float(related="embed_task_id.registration_progress")
    embed_task_registration_document_line_ids = fields.One2many(
        related="embed_task_id.registration_document_line_ids",
        readonly=False,
    )
    embed_task_all_activity_ids = fields.Many2many(related="embed_task_id.all_activity_ids")
    embed_task_payment_plan_line_ids = fields.One2many(related="embed_task_id.payment_plan_line_ids", readonly=False)
    embed_task_payment_plan_bucket_html = fields.Html(related="embed_task_id.payment_plan_bucket_html")
    embed_task_active = fields.Boolean(related="embed_task_id.active", readonly=False)
    embed_task_parent_id = fields.Many2one(related="embed_task_id.parent_id", readonly=False)
    embed_task_planned_hours = fields.Float(related="embed_task_id.planned_hours", readonly=False)
    embed_task_remarks = fields.Text(related="embed_task_id.remarks", readonly=False)
    embed_task_tag_ids = fields.Many2many(related="embed_task_id.tag_ids", readonly=False)
    embed_task_date_deadline = fields.Date(related="embed_task_id.date_deadline", readonly=False)
    embed_task_task_seq = fields.Char(related="embed_task_id.task_seq")
    embed_task_service_contract_id = fields.Many2one(related="embed_task_id.service_contract_id")
    embed_task_frequency_id = fields.Many2one(related="embed_task_id.frequency_id", readonly=False)
    embed_task_last_action = fields.Text(related="embed_task_id.last_action", readonly=False)
    embed_task_date_start = fields.Date(related="embed_task_id.date_start", readonly=False)
    embed_task_priority = fields.Selection(related="embed_task_id.priority", readonly=False)

    @api.depends()
    def _compute_embed_task_id(self):
        for record in self:
            if record._name == "erp.service.contract":
                record.embed_task_id = record.primary_task_id or record.all_task_ids[:1]
            elif record._name == "erp.service.contract.line":
                contract = record.contract_id
                record.embed_task_id = (
                    (contract.primary_task_id or contract.all_task_ids[:1]) if contract else False
                )
            elif record._name == "erp.service.spt":
                record.embed_task_id = record.primary_task_id or record.all_task_ids[:1]
            elif record._name == "erp.service.spt.line":
                spt = record.spt_id
                record.embed_task_id = (
                    (spt.primary_task_id or spt.all_task_ids[:1]) if spt else False
                )
            else:
                record.embed_task_id = False

    def action_open_embed_task(self):
        self.ensure_one()
        task = self.embed_task_id
        if not task:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": task.display_name,
            "res_model": "project.task",
            "res_id": task.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_embed_close_activities_until_date(self):
        for record in self:
            task = record.embed_task_id
            if task and hasattr(task, "action_close_activities_until_date"):
                task.action_close_activities_until_date()
        return True

    def action_embed_regenerate_task_tid(self):
        for record in self:
            task = record.embed_task_id
            if task and hasattr(task, "action_regenerate_task_tid"):
                task.action_regenerate_task_tid()
        return True

    def action_embed_open_service_contract(self):
        self.ensure_one()
        task = self.embed_task_id
        if task and hasattr(task, "action_open_service_contract"):
            return task.action_open_service_contract()
        return False
