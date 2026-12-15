# -*- coding: utf-8 -*-
##############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2024-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
from collections import defaultdict
import calendar
from datetime import date
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class MailActivity(models.Model):
    """This class is used to inherit the mail.activity model"""

    _inherit = "mail.activity"

    # Standalone CPABooks activities (dashboard / manual create) may exist before a task link.
    res_id = fields.Many2oneReference(required=False)

    seq = fields.Char('Name', readonly=True)
    task_id = fields.Many2one(
        'project.task',
        'Select Task',
        domain="[('project_id', '=', project_id)]",
    )
    sub_task_id = fields.Many2one(
        'project.task',
        'Sub Task',
        domain="[('parent_id', '=', task_id)]",
    )
    initial_planned_hour = fields.Float('Initial Planned Hours', default=0.5)
    total_spent_time = fields.Float('Total Spent Time')
    project_id = fields.Many2one('project.project', 'Project')
    scope_group_id = fields.Many2one(related='task_id.scope_group_id', string='Scope Group', store=True, readonly=True)
    activity_project_category_id = fields.Many2one(related='project_id.activity_category_id', string='Project Category', store=True, readonly=True)
    company_id = fields.Many2one('res.company', 'Company')
    issue_id = fields.Many2one('cpa.issue', 'Issue')
    # new added
    compilation_date = fields.Date(string="Completion Date")
    start_date = fields.Date(string="Start Date")
    end_date = fields.Date(string="End Date")
    amount = fields.Float(string='Amount')
    amount_per_year = fields.Float(string='Amount per Year', compute='_compute_amounts', store=True)
    amount_paid = fields.Float(string='Amount Paid')
    amount_due = fields.Float(string='Amount Due', compute='_compute_due', store=True)
    per = fields.Selection([
        ('month', 'Month'),
        ('quarter', 'Quarter'),
        ('year', 'Year'),
        ('once', 'Once'),
    ], string='Per', default='month')

    @api.depends('amount', 'per')
    def _compute_amounts(self):
        for rec in self:
            if rec.per == 'month':
                rec.amount_per_year = rec.amount * 12
            elif rec.per == 'quarter':
                rec.amount_per_year = rec.amount * 4
            elif rec.per == 'year':
                rec.amount_per_year = rec.amount
            elif rec.per == 'once':
                rec.amount_per_year = 0
            else:
                rec.amount_per_year = rec.amount

    @api.depends('amount')
    def _compute_due(self):
        for rec in self:
            rec.amount_due = rec.amount

    @api.depends('timesheet_ids.unit_amount', 'initial_planned_hour')
    def _compute_actual_timesheet_hours(self):
        for rec in self:
            rec.actual_timesheet_hours = sum(rec.timesheet_ids.mapped('unit_amount'))
            rec.activity_variance_hours = rec.initial_planned_hour - rec.actual_timesheet_hours

    time_taken_compilation = fields.Integer(
        string="Time Taken (Days)",
        compute="_compute_time_taken_compilation",
        store=True
    )

    @api.depends('date_deadline', 'compilation_date')
    def _compute_time_taken_compilation(self):
        for rec in self:
            if rec.date_deadline and rec.compilation_date:
                # deadline - compilation_date
                delta = rec.compilation_date - rec.date_deadline
                rec.time_taken_compilation = abs(delta.days)  # absolute value
            else:
                rec.time_taken_compilation = 0

    @api.model
    def action_update_company_id(self):
        for rec in self:
            if rec.task_id:
                rec.company_id = rec.task_id.company_id.id

    @api.onchange('activity_type_id')
    def _onchange_activity_type_id(self):
        if self.activity_type_id:
            if self.activity_type_id.summary:
                self.summary = self.activity_type_id.summary
            if not self.date_deadline:
                self.date_deadline = self._calculate_date_deadline(self.activity_type_id)
            origin_user = self._origin.user_id
            if origin_user:
                self.user_id = origin_user
            elif not self.user_id and self.activity_type_id.default_user_id:
                self.user_id = self.activity_type_id.default_user_id
            elif not self.user_id:
                self.user_id = self.env.user
            if self.activity_type_id.default_description:
                self.note = self.activity_type_id.default_description
            self._sync_schedule_dates()

    @api.constrains('task_id', 'project_id')
    def _check_task_matches_project(self):
        for activity in self:
            if (
                activity.task_id
                and activity.project_id
                and activity.task_id.project_id != activity.project_id
            ):
                raise ValidationError(
                    _('Task "%s" does not belong to project "%s".')
                    % (activity.task_id.display_name, activity.project_id.display_name)
                )

    @api.onchange('project_id')
    def _action_update_task(self):
        if not self.project_id or (
            self.task_id and self.task_id.project_id != self.project_id
        ):
            self.task_id = False

    def _sync_activity_document_link(self):
        """Align res_model/res_id with task_id when a task is selected."""
        IrModel = self.env['ir.model'].sudo()
        for activity in self.filtered('task_id'):
            task = activity.task_id
            model = IrModel._get('project.task')
            if not model:
                continue
            if activity.res_id == task.id and activity.res_model_id == model.id:
                continue
            vals = {
                'res_model_id': model.id,
                'res_id': task.id,
            }
            if activity._origin.id:
                activity.with_context(
                    skip_schedule_sync=True,
                    skip_activity_task_status=True,
                ).write(vals)
            else:
                activity.update(vals)

    def _activity_document_record(self, res_model=None, res_id=None):
        """The record this activity is scheduled on (invoice, order, task...)."""
        res_model = res_model or self.res_model
        res_id = res_id or self.res_id
        if not res_model or not res_id or res_model not in self.env:
            return None
        return self.env[res_model].sudo().browse(res_id).exists() or None

    def _activity_document_partner(self, record):
        if record and 'partner_id' in record._fields and record.partner_id:
            return record.partner_id.commercial_partner_id or record.partner_id
        return self.env['res.partner']

    @api.depends('partner_id', 'res_model', 'res_id')
    def _compute_partner_type_label(self):
        customer_types = ('out_invoice', 'out_refund', 'out_receipt')
        vendor_types = ('in_invoice', 'in_refund', 'in_receipt')
        for rec in self:
            record = rec._activity_document_record()
            move_type = record.move_type if record is not None and 'move_type' in record._fields else False
            label = False
            if move_type in customer_types or (record is not None and record._name == 'sale.order'):
                label = _('Customer')
            elif move_type in vendor_types or (record is not None and record._name == 'purchase.order'):
                label = _('Vendor')
            elif rec.partner_id:
                partner = rec.partner_id.commercial_partner_id
                is_customer = getattr(partner, 'customer_rank', 0) > 0
                is_vendor = getattr(partner, 'supplier_rank', 0) > 0
                if is_customer and is_vendor:
                    label = _('Customer / Vendor')
                elif is_vendor:
                    label = _('Vendor')
                elif is_customer:
                    label = _('Customer')
            rec.partner_type_label = label

    @api.onchange('task_id')
    def get_customer(self):
        if self.task_id and self.task_id.partner_id:
            self.partner_id = self.task_id.partner_id.id
        elif not self.task_id:
            record = self._activity_document_record()
            if record is not None and record._name != 'project.task':
                self.partner_id = self._activity_document_partner(record)
            else:
                self.partner_id = False
        else:
            self.partner_id = False
        self._sync_activity_document_link()
        self._sync_schedule_dates()

    @api.onchange('start_date')
    def _onchange_start_date(self):
        self._sync_schedule_dates()

    def _sync_schedule_dates(self):
        """Keep start/end aligned with Due date (UI source of truth).

        Do not recompute deadline from start/task dates — that was overwriting
        user-selected Due (e.g. Tomorrow) with today or old task.start.
        """
        for rec in self:
            due = rec.date_deadline
            if not due:
                due = fields.Date.context_today(rec) + relativedelta(days=1)
            start_date = due
            end_date = due
            if rec._origin and rec._origin.id:
                vals = {}
                if rec.start_date != start_date:
                    vals['start_date'] = start_date
                if rec.end_date != end_date:
                    vals['end_date'] = end_date
                if rec.date_deadline != due:
                    vals['date_deadline'] = due
                if vals:
                    super(MailActivity, rec.with_context(skip_schedule_sync=True)).write(vals)
                    rec.invalidate_cache(fnames=list(vals.keys()))
            else:
                rec.update({
                    'start_date': start_date,
                    'end_date': end_date,
                    'date_deadline': due,
                })

    @api.model
    def default_get(self, fields_list):
        res = super(MailActivity, self).default_get(fields_list)
        res['company_id'] = self.env.company.id
        # Scheduled from a document's chatter (invoice, order...): keep that document.
        if not res.get('res_model_id') and not res.get('res_model'):
            project_task_model = self.env['ir.model'].sudo().search([
                ('model', '=', 'project.task')
            ], limit=1)
            if project_task_model:
                res.update({
                    'res_model_id': project_task_model.id,
                })
        if not res.get('partner_id') and res.get('res_model') and res.get('res_id'):
            partner = self._activity_document_partner(
                self._activity_document_record(res['res_model'], res['res_id'])
            )
            if partner:
                res['partner_id'] = partner.id
        if not self.env.context.get('skip_activity_schedule_default'):
            tomorrow = fields.Date.context_today(self) + relativedelta(days=1)
            # Force tomorrow: core mail.activity / activity type often pre-fills
            # date_deadline=today (delay_count=0), so setdefault would keep today.
            if not self.env.context.get('default_date_deadline'):
                res['date_deadline'] = tomorrow
            else:
                res.setdefault('date_deadline', tomorrow)
            due = res.get('date_deadline') or tomorrow
            res['start_date'] = due
            res['end_date'] = due
        return res

    @api.model
    def _schedule_preset_values(self, preset):
        """Return due date for quick schedule buttons; start/end mirror due."""
        today = fields.Date.context_today(self)
        if preset == 'today':
            due = today
        elif preset == 'tomorrow':
            due = today + relativedelta(days=1)
        elif preset == 'this_week':
            due = today + relativedelta(days=7)
        elif preset == 'this_month':
            due = today + relativedelta(days=30)
        else:
            due = today + relativedelta(days=1)
        return {
            'start_date': due,
            'end_date': due,
            'date_deadline': due,
        }

    def _apply_schedule_preset(self, preset):
        self.ensure_one()
        self._sync_activity_document_link()
        vals = self._schedule_preset_values(preset)
        if self._origin.id:
            self.with_context(
                skip_schedule_sync=True,
                skip_activity_task_status=True,
            ).write(vals)
        else:
            self.update(vals)
        return False

    def action_schedule_today(self):
        return self._apply_schedule_preset('today')

    def action_schedule_tomorrow(self):
        return self._apply_schedule_preset('tomorrow')

    def action_schedule_this_week(self):
        return self._apply_schedule_preset('this_week')

    def action_schedule_this_month(self):
        return self._apply_schedule_preset('this_month')

    @api.onchange('date_deadline')
    def _onchange_date_deadline_sync_start_end(self):
        """UI shows Due date only; keep start/end aligned in the background."""
        for rec in self:
            if rec.date_deadline:
                rec.start_date = rec.date_deadline
                rec.end_date = rec.date_deadline

    activity_crm_installed = fields.Boolean(compute='_compute_activity_create_flags')
    activity_erp_services_installed = fields.Boolean(compute='_compute_activity_create_flags')

    @api.depends()
    def _compute_activity_create_flags(self):
        crm_installed = 'crm.lead' in self.env
        erp_installed = bool(self.env['ir.module.module'].sudo().search([
            ('name', '=', 'co_erp_tally'),
            ('state', '=', 'installed'),
        ], limit=1))
        for activity in self:
            activity.activity_crm_installed = crm_installed
            activity.activity_erp_services_installed = erp_installed

    @api.model
    def _activity_erp_services_installed(self):
        return bool(self.env['ir.module.module'].sudo().search([
            ('name', '=', 'co_erp_tally'),
            ('state', '=', 'installed'),
        ], limit=1))

    def _activity_shell_helpers(self):
        if not self._activity_erp_services_installed():
            return None
        from odoo.addons.co_erp_tally.erp_services.models import erp_service_unified_shell_common as shell
        return shell

    def _activity_base_create_context(self):
        self.ensure_one()
        ctx = {
            'default_company_id': (self.company_id or self.env.company).id,
        }
        if self.partner_id:
            partner = self.partner_id.commercial_partner_id or self.partner_id
            ctx['default_partner_id'] = partner.id
        if self.project_id:
            ctx['default_project_id'] = self.project_id.id
        if self.task_id:
            ctx['default_task_id'] = self.task_id.id
        if self.user_id:
            ctx['default_user_id'] = self.user_id.id
        if self.summary:
            ctx.setdefault('default_name', self.summary)
        return ctx

    def _activity_shell_create_context(self):
        self.ensure_one()
        ctx = self._activity_base_create_context()
        shell = self._activity_shell_helpers()
        if shell:
            ctx.update(shell._cpabooks_shell_hierarchy_defaults(self))
        return ctx

    def _activity_form_window_action(self, res_model, title, ctx, view_xmlid=None):
        views = [(False, 'form')]
        if view_xmlid:
            view = self.env.ref(view_xmlid, raise_if_not_found=False)
            if view:
                views = [(view.id, 'form')]
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': res_model,
            'view_mode': 'form',
            'views': views,
            'target': 'new',
            'context': ctx,
        }

    def action_activity_create_crm(self):
        self.ensure_one()
        if 'crm.lead' not in self.env:
            raise UserError(_('Install the CRM app to create opportunities from activities.'))
        shell = self._activity_shell_helpers()
        ctx = shell._cpabooks_shell_crm_create_defaults(self) if shell else self._activity_base_create_context()
        ctx.setdefault('default_type', 'opportunity')
        ctx.setdefault('default_user_id', (self.user_id or self.env.user).id)
        ctx.setdefault(
            'default_name',
            self.summary or (self.task_id.name if self.task_id else _('Opportunity')),
        )
        if self.amount:
            ctx.setdefault('default_expected_revenue', self.amount)
        view_xmlid = (
            'co_erp_tally.crm_lead_view_form_inherit_erp_service_cpt'
            if shell else None
        )
        return self._activity_form_window_action('crm.lead', _('Create CRM'), ctx, view_xmlid)

    def action_activity_create_quotation(self):
        self.ensure_one()
        ctx = self._activity_shell_create_context()
        partner = self.partner_id.commercial_partner_id if self.partner_id else False
        ctx.update({
            'default_partner_id': partner.id if partner else ctx.get('default_partner_id'),
            'default_user_id': (self.user_id or self.env.user).id,
            'default_origin': self.summary or self.seq or '',
        })
        return self._activity_form_window_action('sale.order', _('Create Quotation'), ctx)

    def action_activity_create_task(self):
        self.ensure_one()
        shell = self._activity_shell_helpers()
        ctx = shell._cpabooks_shell_task_create_defaults(self) if shell else self._activity_shell_create_context()
        ctx.setdefault(
            'default_name',
            self.summary or (self.task_id.name if self.task_id else _('Task')),
        )
        if self.project_id:
            ctx.setdefault('default_project_id', self.project_id.id)
        return self._activity_form_window_action('project.task', _('Create Task'), ctx)

    def action_activity_create_project(self):
        self.ensure_one()
        ctx = self._activity_shell_create_context()
        ctx.update({
            'default_name': self.summary or (
                self.project_id.name if self.project_id else _('Project')
            ),
            'default_user_id': (self.user_id or self.env.user).id,
            'default_privacy_visibility': 'employees',
        })
        return self._activity_form_window_action('project.project', _('Create Project'), ctx)

    def action_activity_create_cpt_register(self):
        self.ensure_one()
        shell = self._activity_shell_helpers()
        if not shell:
            raise UserError(_(
                'Install CPA Books ERP Services to create CPT registers from activities.'
            ))
        ctx = shell._cpabooks_shell_hierarchy_defaults(self)
        task = getattr(self, '_cpabooks_shell_primary_task', lambda: self.task_id)()
        if task:
            ctx = dict(shell._cpabooks_shell_hierarchy_defaults(task), **ctx)
        partner = self.partner_id.commercial_partner_id if self.partner_id else False
        ctx.update({
            'default_customer_id': ctx.get('default_customer_id') or (partner.id if partner else False),
            'default_source_project_id': (
                ctx.get('default_source_project_id')
                or (self.project_id.id if self.project_id else False)
            ),
            'form_view_initial_mode': 'edit',
        })
        return self._activity_form_window_action(
            'erp.service.contract',
            _('Create CPT Register'),
            ctx,
            'co_erp_tally.erp_service_contract_form_view',
        )

    @api.onchange('task_id')
    def get_task_val(self):
        self.ensure_one()
        if self.task_id:
            self.res_name = self.task_id.name

    def _get_linked_task(self):
        for rec in self:
            if rec.task_id:
                continue
            if rec.res_model == 'project.task' and rec.res_id:
                super(MailActivity, rec.with_context(
                    skip_activity_project_sync=True,
                    skip_activity_task_status=True,
                )).write({
                    'task_id': rec.res_id,
                })

    def _get_project_mail_activity(self):
        self._get_linked_task()
        for rec in self:
            project_id = rec.task_id.project_id.id if rec.task_id and rec.task_id.project_id else False
            if rec.project_id.id != project_id:
                super(MailActivity, rec.with_context(skip_activity_project_sync=True)).write({
                    'project_id': project_id,
                })

    @api.model
    def action_get_project_mail_activity(self):
        """Get project for every activity"""
        activities = self.sudo().search([
            ('res_model', '=', 'project.task'),
            ('res_id', '!=', False),
            '|',
            ('project_id', '=', False),
            ('task_id', '=', False),
        ])
        activities._get_project_mail_activity()

    def _sync_project_from_task_vals(self, vals):
        if vals.get('task_id') and not vals.get('project_id'):
            task = self.env['project.task'].browse(vals['task_id'])
            if task.exists() and task.project_id:
                vals['project_id'] = task.project_id.id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._sync_project_from_task_vals(vals)
            if vals.get('task_id') and vals.get('project_id'):
                task = self.env['project.task'].browse(vals['task_id'])
                if task.exists() and task.project_id and task.project_id.id != vals['project_id']:
                    raise ValidationError(
                        _('Task "%s" does not belong to the selected project.')
                        % task.display_name
                    )
            if vals.get('task_id') and not vals.get('res_id'):
                task = self.env['project.task'].browse(vals['task_id'])
                if task.exists():
                    vals.update({
                        'res_model': 'project.task',
                        'res_id': task.id
                    })
            # Do not copy task.date_start into start_date — Due date is source of truth.
            due = vals.get('date_deadline')
            if due:
                vals['start_date'] = due
                vals['end_date'] = due

            if not vals.get('seq'):
                sequence = self.env['ir.sequence'].next_by_code('activity.sequence')
                vals['seq'] = sequence if sequence else 'DRAFT'
            if vals.get('recurring_activity') and not vals.get('repeat_number'):
                vals['repeat_number'] = {
                    'monthly': 12,
                    'quarterly': 4,
                    'yearly': 1,
                }.get(vals.get('repeat_period') or 'monthly', 12)

        res = super(MailActivity, self).create(vals_list)
        res._get_project_mail_activity()

        if not self.env.context.get('skip_recurring_activity_generation'):
            for activity in res.filtered(lambda rec: rec.recurring_activity):
                activity._generate_recurring_activities()

        for activity in res:
            activity._sync_schedule_dates()
            if activity.task_id and not activity.project_id and activity.task_id.project_id:
                activity.project_id = activity.task_id.project_id.id
            prefix = activity.issue_id.name if activity.issue_id else ''
            name = activity.res_name[:13] if activity.res_name else ''
            summary = ' '.join(part for part in [prefix, name, activity.summary] if part)
            if summary and summary != activity.summary:
                activity.summary = summary
            activity.action_task_status()
            if not activity.timesheet_ids:
                activity.add_timesheet_ids()
            if hasattr(activity, '_ensure_default_checklist_lines'):
                activity._ensure_default_checklist_lines()
        return res

    def add_timesheet_ids(self):
        self.ensure_one()
        employee = self.user_id.employee_id or self.env.user.employee_id
        if not employee:
            return False
        timesheet_vals = {
            'user_id': self.user_id.id,
            'activity_id': self.id,
            'date': date.today(),
            'employee_id': employee.id,
            'name': self.summary,
            'unit_amount': 0.5,
            'company_id': self.env.company.id
        }
        return self.env['activity.timesheet.line'].sudo().create(timesheet_vals)

    def write(self, vals):
        if vals.get('task_id') or vals.get('project_id'):
            for activity in self:
                project_id = vals.get('project_id', activity.project_id.id)
                task_id = vals.get('task_id', activity.task_id.id)
                if task_id and project_id:
                    task = self.env['project.task'].browse(task_id)
                    if task.exists() and task.project_id and task.project_id.id != project_id:
                        raise ValidationError(
                            _('Task "%s" does not belong to the selected project.')
                            % task.display_name
                        )
        res = super(MailActivity, self).write(vals)
        if not self.env.context.get('skip_schedule_sync') and any(
            field in vals for field in ('task_id', 'start_date', 'activity_type_id', 'end_date', 'date_deadline')
        ):
            self._sync_schedule_dates()
        if any(field in vals for field in ('task_id', 'activity_type_id')) and hasattr(self, '_ensure_default_checklist_lines'):
            self._ensure_default_checklist_lines()
        if not self.env.context.get('skip_activity_project_sync'):
            self._get_project_mail_activity()
        if not self.env.context.get('skip_activity_task_status') and any(
            field in vals for field in ('state', 'task_id', 'res_id', 'res_model')
        ):
            self.action_task_status()
        return res

    def reset_date(self):
        for rec in self:
            if rec.date_deadline < date.today():
                rec.date_deadline = date.today()

    def action_duplicate_activity(self):
        self.ensure_one()
        duplicate = self.copy({
            'state': 'planned',
            'active': True,
            'compilation_date': False,
            'activity_done_feedback': False,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Duplicated Activity'),
            'res_model': 'mail.activity',
            'res_id': duplicate.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.depends('task_id', 'res_id', 'res_model')
    def _compute_document_relation(self):
        for rec in self:
            if rec.task_id:
                rec.document_id = rec.task_id.id
            elif rec.res_model == 'project.task' and rec.res_id:
                rec.document_id = rec.res_id
            else:
                rec.document_id = False

    document_id = fields.Many2one('project.task', 'Document Relation', compute=_compute_document_relation, store=True)
    state = fields.Selection(
        [
            ("overdue", "Overdue"),
            ("today", "Today"),
            ("planned", "Planned"),
            ("done", "Done"),
            ("cancel", "Cancelled"),
        ],
        "State",
        compute="_compute_state",
        store=True,
        tracking=True,
        help="state for the activity",
    )
    active = fields.Boolean("Active", default=True,
                            help="The record make Active")
    activity_type = fields.Many2many(
        "activity.tag", string="Activity Type",
        help="Activity type"
    )
    activity_done_feedback = fields.Text('Feedback')
    partner_id = fields.Many2one('res.partner', 'Customer / Vendor')
    partner_type_label = fields.Char('Partner Type', compute='_compute_partner_type_label')
    timesheet_ids = fields.One2many('activity.timesheet.line', 'activity_id', 'Time Sheet')
    actual_timesheet_hours = fields.Float('Actual Timesheet Hours', compute='_compute_actual_timesheet_hours', store=True)
    activity_variance_hours = fields.Float('Variance Hours', compute='_compute_actual_timesheet_hours', store=True)
    aging_days = fields.Integer('Aging Days', compute="_compute_aging_days", store=True)
    recurring_activity = fields.Boolean('Recurring Activity')
    repeat_period = fields.Selection([
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('yearly', 'Yearly'),
    ], string='Repeat Period', default='monthly')
    repeat_day_of_month = fields.Selection(
        [(str(day), str(day)) for day in range(1, 32)],
        string='Day of Month',
        default='1',
    )
    repeat_number = fields.Integer('Activities To Create', default=12)

    @api.depends('create_date', 'compilation_date')
    def _compute_aging_days(self):
        today = fields.Date.today()
        for rec in self:
            if not rec.create_date:
                rec.aging_days = 0
                continue

            create_date_only = rec.create_date.date()

            if rec.compilation_date:
                delta = rec.compilation_date - create_date_only
            else:
                delta = today - create_date_only

            rec.aging_days = delta.days

    def action_mail_on_due_date(self):
        """This function is used to send mails on due date"""
        activity_email = self.env["mail.activity"].search([])
        notification_on_date = (
            self.env["ir.config_parameter"].sudo().get_param("notify_on_due_date")
        )
        notification_on_expiry = (
            self.env["ir.config_parameter"].sudo().get_param("notify_on_expiry")
        )
        for rec in activity_email:
            if notification_on_expiry:
                if rec.date_deadline < date.today():
                    self.env["mail.mail"].sudo().create(
                        {
                            "email_from": self.env.company.email,
                            "author_id": self.env.user.partner_id.id,
                            "body_html": "Hello <br> You missed the %s activity for the document %s </br>"
                                         % (rec.activity_type_id.name, rec.res_name),
                            "subject": "%s Activity missed" % rec.activity_type_id.name,
                            "email_to": rec.user_id.email,
                        }
                    ).send(auto_commit=False)
            if notification_on_date:
                if rec.date_deadline == date.today():
                    self.env["mail.mail"].sudo().create(
                        {
                            "email_from": self.env.company.email,
                            "author_id": self.env.user.partner_id.id,
                            "body_html": "Hello <br> Today is your %s activity for the document %s </br>"
                                         % (rec.activity_type_id.name, rec.res_name),
                            "subject": "Today %s Activity" % rec.activity_type_id.name,
                            "email_to": rec.user_id.email,
                        }
                    ).send(auto_commit=False)

    @api.onchange("res_model", "res_name")
    def _compute_res_id(self):
        """Compute the res id for the document"""
        for rec in self:
            if not rec.res_id:
                if rec.res_model and rec.res_name:
                    res_model_name = self.env["ir.model"].search(
                        [("model", "=", rec.res_model)]
                    )
                    res_model_id = self.env[res_model_name.model].search(
                        [("name", "=", rec.res_name)]
                    )
                    for res in res_model_id:
                        rec.res_id = res.id
                else:
                    return
            else:
                return

    def activity_cancel(self):
        """cancel activity"""
        for rec in self:
            if rec.state == "cancel":
                raise UserError(_("You Cant Cancelled this activity %s") % rec.res_name)
            else:
                rec.action_cancel()

    def activity_done(self):
        """done activity"""
        for rec in self:
            if rec.state == "done":
                raise UserError(_("You Cant Cancelled this activity %s") % rec.res_name)
            else:
                rec._action_done()

    @api.model
    def action_set_activity_done(self, message):
        # self._action_done()
        for rec in self:
            rec.activity_done_feedback = message if message else False
            rec.activity_done()

    def get_activity_count(self):
        """get the activity count details"""
        activity = self.env["mail.activity"]
        all = activity.search([])
        planned = activity.search([("state", "=", "planned")])
        overdue = activity.search([("state", "=", "overdue")])
        today = activity.search([("state", "=", "today")])
        done = activity.search([("state", "=", "done"), ("active", "=", False)])
        cancel = activity.search([("state", "=", "cancel")])
        return {
            "len_all": len(all),
            "len_overdue": len(overdue),
            "len_planned": len(planned),
            "len_today": len(today),
            "len_done": len(done),
            "len_cancel": len(cancel),
        }

    def get_activity(self, id):
        """Function for to get the activity"""
        activity = self.env["mail.activity"].search([("id", "=", id)])
        return {"model": activity.res_model, "res_id": activity.res_id}

    def action_launch_feedback_wizard(self):
        return {
            'name': _('Activity Feedback'),
            'type': 'ir.actions.act_window',
            'res_model': 'activity.feedback',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_activity_id': self.id,
            },
        }

    @api.model
    def _resolve_task_state_key(self, task, prefer_done=False):
        """Return a valid project.task.state key for activity-driven sync."""
        state_field = task._fields.get('state')
        if not state_field:
            return None
        valid_keys = {key for key, _label in state_field._description_selection(self.env)}
        if not valid_keys:
            return None
        if prefer_done:
            preferences = (
                'done',
                'job_completed_invoiced',
                'job_completed',
                'approved',
            )
        else:
            preferences = (
                'pending',
                'in_progress',
                'todo',
                'registered',
            )
        for key in preferences:
            if key in valid_keys:
                return key
            if key == 'in_progress' and 'pending' in valid_keys:
                return 'pending'
        return None

    def action_task_status(self):
        for rec in self.filtered(lambda activity: activity.task_id):
            task = rec.task_id
            if 'state' not in task._fields:
                continue
            all_activity = self.sudo().search([
                ('task_id', '=', task.id),
                ('active', 'in', (True, False)),
            ])
            prefer_done = bool(
                all_activity
                and all(activity.state == 'done' for activity in all_activity)
            )
            new_state = rec._resolve_task_state_key(task, prefer_done=prefer_done)
            if new_state and task.state != new_state:
                task.state = new_state

    @api.onchange('recurring_activity')
    def _onchange_recurring_activity(self):
        if not self.recurring_activity:
            self.repeat_period = 'monthly'
            self.repeat_day_of_month = '1'
            self.repeat_number = 12
        elif not self.repeat_number:
            self.repeat_number = 12

    @api.onchange('repeat_period')
    def _onchange_repeat_period(self):
        default_counts = {
            'monthly': 12,
            'quarterly': 4,
            'yearly': 1,
        }
        for rec in self:
            if rec.recurring_activity and rec.repeat_period and not rec.repeat_number:
                rec.repeat_number = default_counts.get(rec.repeat_period, 12)

    def _get_recurring_deadline(self, occurrence_index):
        self.ensure_one()
        base_deadline = self.date_deadline or fields.Date.context_today(self)
        month_delta = {
            'monthly': occurrence_index,
            'quarterly': occurrence_index * 3,
            'yearly': occurrence_index * 12,
        }.get(self.repeat_period or 'monthly', occurrence_index)
        next_date = base_deadline + relativedelta(months=month_delta)
        target_day = int(self.repeat_day_of_month or next_date.day)
        last_day = calendar.monthrange(next_date.year, next_date.month)[1]
        return next_date.replace(day=min(target_day, last_day))

    def _generate_recurring_activities(self):
        self.ensure_one()
        total_occurrences = max(self.repeat_number or 1, 1)
        if total_occurrences <= 1:
            return self.env['mail.activity']

        generated_activities = self.env['mail.activity']
        for occurrence_index in range(1, total_occurrences):
            vals = self.copy_data({
                'date_deadline': self._get_recurring_deadline(occurrence_index),
                'state': 'planned',
                'activity_done_feedback': False,
                'compilation_date': False,
                'time_taken_compilation': 0,
                'total_spent_time': 0,
            })[0]
            vals.pop('timesheet_ids', None)
            generated_activities |= self.with_context(
                skip_recurring_activity_generation=True
            ).create(vals)
        return generated_activities

    def _action_done(self, feedback=False, attachment_ids=None):
        """ Private implementation of marking activity as done: posting a message, deleting activity
            (since done), and eventually create the automatical next activity (depending on config).
            :param feedback: optional feedback from user when marking activity as done
            :param attachment_ids: list of ir.attachment ids to attach to the posted mail.message
            :returns (messages, activities) where
                - messages is a recordset of posted mail.message
                - activities is a recordset of mail.activity of forced automically created activities
        """
        # marking as 'done'
        messages = self.env['mail.message']
        next_activities_values = []

        # Search for all attachments linked to the activities we are about to unlink. This way, we
        # can link them to the message posted and prevent their deletion.
        attachments = self.env['ir.attachment'].search_read([
            ('res_model', '=', self._name),
            ('res_id', 'in', self.ids),
        ], ['id', 'res_id'])

        activity_attachments = defaultdict(list)
        for attachment in attachments:
            activity_id = attachment['res_id']
            activity_attachments[activity_id].append(attachment['id'])

        for activity in self:
            # extract value to generate next activities
            if activity.force_next:
                Activity = self.env['mail.activity'].with_context(
                    activity_previous_deadline=activity.date_deadline)  # context key is required in the onchange to set deadline
                vals = Activity.default_get(Activity.fields_get())

                vals.update({
                    'previous_activity_type_id': activity.activity_type_id.id,
                    'res_id': activity.res_id,
                    'res_model': activity.res_model,
                    'res_model_id': self.env['ir.model']._get(activity.res_model).id,
                })
                virtual_activity = Activity.new(vals)
                virtual_activity._onchange_previous_activity_type_id()
                virtual_activity._onchange_activity_type_id()
                next_activities_values.append(virtual_activity._convert_to_write(virtual_activity._cache))
            # post message on activity, before deleting it
            if not activity.res_id or not activity.res_model:
                continue
            record = self.env[activity.res_model].browse(activity.res_id)
            if not record.exists():
                continue
            record.message_post_with_view(
                'mail.message_activity_done',
                values={
                    'activity': activity,
                    'feedback': feedback,
                    'display_assignee': activity.user_id != self.env.user
                },
                subtype_id=self.env['ir.model.data'].xmlid_to_res_id('mail.mt_activities'),
                mail_activity_type_id=activity.activity_type_id.id,
                attachment_ids=[(4, attachment_id) for attachment_id in attachment_ids] if attachment_ids else [],
            )

            # Moving the attachments in the message
            # TODO: Fix void res_id on attachment when you create an activity with an image
            # directly, see route /web_editor/attachment/add
            activity_message = record.message_ids[0]
            message_attachments = self.env['ir.attachment'].browse(activity_attachments[activity.id])
            if message_attachments:
                message_attachments.write({
                    'res_id': activity_message.id,
                    'res_model': activity_message._name,
                })
                activity_message.attachment_ids = message_attachments
            messages |= activity_message

        next_activities = self.env['mail.activity'].create(next_activities_values)
        self.state = 'done'
        self.active = False
        self.validate_timesheet()
        self.action_task_status()

        return messages, next_activities

    # def _action_done(self, feedback=False, attachment_ids=None):
    #     """action done function: rewrite the function"""
    #     self.state = 'done'
    #     self.validate_timesheet()
    #     self.action_task_status()
    #     res = super()._action_done()
    #     return res

    def validate_timesheet(self):
        """Safe on a recordset (bulk DT / dashboard Done can mark several activities)."""
        Analytic = self.env['account.analytic.line'].sudo()
        for rec in self:
            if rec.state != 'done':
                continue
            timesheet_ids = Analytic.search([
                ('activity_id', '=', rec.id),
                ('project_id', '=', False),
            ])
            for line in timesheet_ids:
                line.write({
                    'project_id': line.project_id.id
                })

    def action_cancel(self):
        """cancel activities"""
        for rec in self:
            rec.state = 'cancel'
            rec.action_task_status()

    @api.depends("state")
    def _onchange_state(self):
        """change state and type"""
        for rec in self:
            rec.type = rec.state


class MailActivityType(models.Model):
    _inherit = "mail.activity.type"

    default_completion_days = fields.Integer(string="Default Completion Days")
