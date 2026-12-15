# -*- coding: utf-8 -*-

from odoo import fields, models, tools


class ErpServiceActivityLog(models.Model):
    _name = "erp.service.activity.log"
    _description = "ERP Services Activity Log"
    _auto = False
    _order = "log_date desc, id desc"

    sr_no = fields.Integer(string="Sr", readonly=True)
    log_date = fields.Datetime(string="Time", readonly=True)
    user_id = fields.Many2one("res.users", string="Updated By", readonly=True)
    assigned_user_id = fields.Many2one("res.users", string="Assigned To", readonly=True)
    project_id = fields.Many2one("project.project", string="Project", readonly=True)
    task_id = fields.Many2one("project.task", string="Task", readonly=True)
    field_name = fields.Char(string="Field", readonly=True)
    old_value = fields.Char(string="Old Value", readonly=True)
    new_value = fields.Char(string="New Value", readonly=True)
    description = fields.Char(string="Log", readonly=True)
    source_model = fields.Char(string="Source Model", readonly=True)
    source_res_id = fields.Integer(string="Source ID", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW %s AS (
                WITH raw_logs AS (
                    SELECT
                        mm.id AS message_id,
                        COALESCE(mtv.id, 0) AS tracking_id,
                        mm.date AS log_date,
                        COALESCE(author_user.id, mm.create_uid) AS user_id,
                        task.user_id AS assigned_user_id,
                        CASE
                            WHEN mm.model = 'project.task' THEN task.project_id
                            WHEN mm.model = 'project.project' THEN project.id
                            ELSE NULL
                        END AS project_id,
                        CASE WHEN mm.model = 'project.task' THEN task.id ELSE NULL END AS task_id,
                        COALESCE(mtv.field_desc, 'Message') AS field_name,
                        COALESCE(
                            mtv.old_value_char,
                            mtv.old_value_text,
                            mtv.old_value_datetime::varchar,
                            mtv.old_value_integer::varchar,
                            mtv.old_value_float::varchar,
                            mtv.old_value_monetary::varchar,
                            ''
                        ) AS old_value,
                        COALESCE(
                            mtv.new_value_char,
                            mtv.new_value_text,
                            mtv.new_value_datetime::varchar,
                            mtv.new_value_integer::varchar,
                            mtv.new_value_float::varchar,
                            mtv.new_value_monetary::varchar,
                            ''
                        ) AS new_value,
                        CASE
                            WHEN mtv.id IS NOT NULL THEN
                                COALESCE(author_partner.name, 'User') || ' updated ' ||
                                COALESCE(mtv.field_desc, 'a field') ||
                                CASE
                                    WHEN COALESCE(mtv.old_value_char, mtv.old_value_text, mtv.old_value_datetime::varchar, mtv.old_value_integer::varchar, mtv.old_value_float::varchar, mtv.old_value_monetary::varchar, '') != ''
                                      OR COALESCE(mtv.new_value_char, mtv.new_value_text, mtv.new_value_datetime::varchar, mtv.new_value_integer::varchar, mtv.new_value_float::varchar, mtv.new_value_monetary::varchar, '') != ''
                                    THEN ' from "' ||
                                        COALESCE(mtv.old_value_char, mtv.old_value_text, mtv.old_value_datetime::varchar, mtv.old_value_integer::varchar, mtv.old_value_float::varchar, mtv.old_value_monetary::varchar, '') ||
                                        '" to "' ||
                                        COALESCE(mtv.new_value_char, mtv.new_value_text, mtv.new_value_datetime::varchar, mtv.new_value_integer::varchar, mtv.new_value_float::varchar, mtv.new_value_monetary::varchar, '') ||
                                        '"'
                                    ELSE ''
                                END
                            ELSE
                                COALESCE(author_partner.name, 'User') || ' added note: ' ||
                                LEFT(NULLIF(REGEXP_REPLACE(COALESCE(mm.body, ''), '<[^>]*>', '', 'g'), ''), 220)
                        END AS description,
                        mm.model AS source_model,
                        mm.res_id AS source_res_id
                    FROM mail_message mm
                    LEFT JOIN mail_tracking_value mtv ON mtv.mail_message_id = mm.id
                    LEFT JOIN res_partner author_partner ON author_partner.id = mm.author_id
                    LEFT JOIN res_users author_user ON author_user.partner_id = author_partner.id
                    LEFT JOIN project_task task ON mm.model = 'project.task' AND task.id = mm.res_id
                    LEFT JOIN project_project project ON mm.model = 'project.project' AND project.id = mm.res_id
                    WHERE mm.model IN ('project.task', 'project.project')
                      AND (
                          mtv.id IS NOT NULL
                          OR NULLIF(REGEXP_REPLACE(COALESCE(mm.body, ''), '<[^>]*>', '', 'g'), '') IS NOT NULL
                      )
                )
                SELECT
                    ROW_NUMBER() OVER (ORDER BY log_date DESC, message_id DESC, tracking_id DESC)::integer AS id,
                    ROW_NUMBER() OVER (ORDER BY log_date DESC, message_id DESC, tracking_id DESC)::integer AS sr_no,
                    log_date,
                    user_id,
                    assigned_user_id,
                    project_id,
                    task_id,
                    field_name,
                    old_value,
                    new_value,
                    description,
                    source_model,
                    source_res_id
                FROM raw_logs
            )
        """ % self._table)
