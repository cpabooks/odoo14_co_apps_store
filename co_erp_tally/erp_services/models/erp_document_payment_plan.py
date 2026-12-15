# -*- coding: utf-8 -*-
from calendar import monthrange

from dateutil.relativedelta import SU, relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html_escape

PAYMENT_PLAN_PARENT_FIELDS = (
    'sale_order_id',
    'move_id',
    'crm_lead_id',
    'project_task_id',
    'project_id',
    'spt_id',
    'spt_line_id',
    'service_contract_id',
    'service_contract_line_id',
    'mail_activity_id',
    'account_payment_id',
    'forecast_id',
)

FORECAST_PLAN_MAX_YEAR = 2030

# Prefer leaf/document-specific parents when several defaults are in context.
PAYMENT_PLAN_PARENT_PRIORITY = (
    'service_contract_line_id',
    'spt_line_id',
    'project_task_id',
    'sale_order_id',
    'move_id',
    'account_payment_id',
    'mail_activity_id',
    'crm_lead_id',
    'service_contract_id',
    'spt_id',
    'project_id',
    'forecast_id',
)


def payment_plan_month_slots(anchor_date):
    """Twelve month columns for the payment-plan bucket table."""
    anchor = fields.Date.to_date(anchor_date)
    start = anchor.replace(day=1)
    return [
        {
            'start': start + relativedelta(months=index),
            'end': start + relativedelta(months=index + 1, days=-1),
            'label': (start + relativedelta(months=index)).strftime('%b %Y'),
            'short': (start + relativedelta(months=index)).strftime('%b'),
        }
        for index in range(12)
    ]


def payment_plan_month_index(target_date, months):
    target_date = fields.Date.to_date(target_date) if target_date else False
    if not target_date:
        return False
    for index, month in enumerate(months):
        if month['start'] <= target_date <= month['end']:
            return index
    return False


def payment_plan_bucket_label(payment_date, anchor_date=None):
    if not payment_date:
        return ''
    anchor = fields.Date.to_date(anchor_date) if anchor_date else fields.Date.to_date(payment_date)
    months = payment_plan_month_slots(anchor)
    index = payment_plan_month_index(payment_date, months)
    if index is not False:
        return months[index]['label']
    payment_date = fields.Date.to_date(payment_date)
    if payment_date < months[0]['start']:
        return _('Before %s') % months[0]['label']
    return _('After %s') % months[-1]['label']


class ErpDocumentPaymentPlanLine(models.Model):
    _name = 'erp.document.payment.plan.line'
    _description = 'Document Payment Plan Line'
    _order = 'sequence, id'

    sequence = fields.Integer(string='Sr.', default=10)
    sale_order_id = fields.Many2one('sale.order', string='Sale Order', ondelete='cascade', index=True)
    move_id = fields.Many2one('account.move', string='Invoice', ondelete='cascade', index=True)
    crm_lead_id = fields.Many2one('crm.lead', string='CRM Opportunity', ondelete='cascade', index=True)
    project_task_id = fields.Many2one('project.task', string='Task', ondelete='cascade', index=True)
    project_id = fields.Many2one('project.project', string='Project', ondelete='cascade', index=True)
    spt_id = fields.Many2one('erp.service.spt', string='SPT Register', ondelete='cascade', index=True)
    spt_line_id = fields.Many2one(
        'erp.service.spt.line',
        string='SPT Cont Order',
        ondelete='cascade',
        index=True,
    )
    service_contract_id = fields.Many2one(
        'erp.service.contract',
        string='CPT Cont. Register',
        ondelete='cascade',
        index=True,
    )
    service_contract_line_id = fields.Many2one(
        'erp.service.contract.line',
        string='CPT Cont. Order',
        ondelete='cascade',
        index=True,
    )
    mail_activity_id = fields.Many2one(
        'mail.activity',
        string='Activity',
        ondelete='cascade',
        index=True,
    )
    account_payment_id = fields.Many2one(
        'account.payment',
        string='Payment Voucher',
        ondelete='cascade',
        index=True,
    )
    esd_payment_date = fields.Date(
        string='ESD Date',
        required=True,
        default=fields.Date.context_today,
    )
    plan_due_date = fields.Date(
        string='Due Date',
        help='CPT Due date day in this forecast month (falls back to Cont. ending).',
    )
    forecast_slot_key = fields.Char(
        string='Forecast Slot',
        index=True,
        copy=False,
        help='Generated Payment Plan slot (year total or legacy month key).',
    )
    forecast_id = fields.Many2one(
        'erp.forecast',
        string='Forecast',
        ondelete='cascade',
        index=True,
    )
    esd_amount = fields.Float(string='ESD Amount')
    esd_allocated_amount = fields.Float(
        string='Allocated',
        help='Manually entered allocation amount; leave empty until allocated.',
    )
    currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        default=lambda self: self.env.company.currency_id.id,
    )
    table_bucket = fields.Char(
        string='Table Bucket',
        compute='_compute_table_bucket',
        help='Month column used in ERP monthly billing / quotation tables.',
    )
    notes = fields.Char(string='Remarks')
    receive_bucket = fields.Selection(
        selection='_receive_bucket_selection',
        string='Receive By',
        compute='_compute_receive_bucket',
        store=True,
        index=True,
        group_expand='_expand_receive_buckets',
    )
    task_name = fields.Char(
        related='project_task_id.name',
        string='Task Name',
        readonly=True,
    )
    task_last_action = fields.Text(
        related='project_task_id.last_action',
        string='Last Action',
        readonly=False,
    )
    task_next_action = fields.Text(
        related='project_task_id.next_action',
        string='Next Action',
        readonly=False,
    )
    income_contract_line_id = fields.Many2one(
        'erp.service.contract.line',
        string='Income CPT (L2)',
        domain="[('invoice_status', '!=', 'cancelled')]",
        ondelete='set null',
        index=True,
        help='CPT L2 Cont. Order income source this expense payment is funded from.',
    )
    income_project_id = fields.Many2one(
        'project.project',
        string='Income Project',
        related='income_contract_line_id.project_id',
        readonly=True,
    )
    expense_spt_line_id = fields.Many2one(
        'erp.service.spt.line',
        string='Expense SPT (L2)',
        domain="[('status', '!=', 'cancelled')]",
        ondelete='set null',
        index=True,
        help='SPT L2 Cont. Order expense funded from this CPT income payment.',
    )
    expense_project_id = fields.Many2one(
        'project.project',
        string='Expense Project',
        related='expense_spt_line_id.spt_id.source_project_id',
        readonly=True,
    )
    quick_expense_type_id = fields.Many2one(
        'erp.service.expense.type',
        string='Expenses Type',
        store=False,
    )
    quick_expense_name_id = fields.Many2one(
        'erp.service.expense.name',
        string='Expenses Name',
        store=False,
    )

    @api.model
    def _receive_bucket_selection(self):
        today = fields.Date.context_today(self)
        year = today.year
        items = [
            ('7', 'Payment to receive by 7 days'),
            ('15', 'Payment to receive by 15 days'),
            ('21', 'Payment to receive by 21 days'),
            ('30', 'Payment to receive by 30 days'),
            ('this_year', 'This year %s' % year),
            ('y%s' % (year + 1), 'Next year %s' % (year + 1)),
        ]
        for y in range(year + 2, FORECAST_PLAN_MAX_YEAR + 1):
            items.append(('y%s' % y, 'Year %s' % y))
        return items

    @api.model
    def _expand_receive_buckets(self, values, domain, order):
        today = fields.Date.context_today(self)
        year = today.year
        keys = ['7', '15', '21', '30', 'this_year']
        for y in range(year + 1, FORECAST_PLAN_MAX_YEAR + 1):
            keys.append('y%s' % y)
        extra = [
            v for v in (values or [])
            if v and v not in keys and not (
                str(v).startswith('y') and str(v)[1:].isdigit()
                and int(str(v)[1:]) > FORECAST_PLAN_MAX_YEAR
            )
        ]
        extra.sort()
        return keys + extra

    @api.model
    def _receive_bucket_for_date(self, esd_date, today=None):
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        esd_date = fields.Date.to_date(esd_date) if esd_date else False
        if not esd_date:
            return False
        days = (esd_date - today).days
        if days <= 7:
            return '7'
        if days <= 15:
            return '15'
        if days <= 21:
            return '21'
        if days <= 30:
            return '30'
        if esd_date.year == today.year:
            return 'this_year'
        if esd_date.year > FORECAST_PLAN_MAX_YEAR:
            return False
        return 'y%s' % esd_date.year

    @api.model
    def _due_day_from_contract(self, contract):
        due = False
        if contract:
            due = contract.contract_due_date or contract.contract_expiry_date
        if due:
            return fields.Date.to_date(due).day
        return 1

    @api.model
    def _date_with_due_day(self, year, month, due_day):
        last = monthrange(year, month)[1]
        return fields.Date.to_date('%04d-%02d-%02d' % (year, month, min(int(due_day or 1), last)))

    def _recompute_receive_buckets(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.receive_bucket = rec._receive_bucket_for_date(rec.esd_payment_date, today)

    @api.depends('esd_payment_date')
    def _compute_receive_bucket(self):
        self._recompute_receive_buckets()

    @api.model
    def _parent_record_from_defaults(self, vals=None):
        ctx = self.env.context
        vals = vals or {}
        for field_name in PAYMENT_PLAN_PARENT_FIELDS:
            parent_id = vals.get(field_name) or ctx.get('default_%s' % field_name)
            if parent_id:
                parent = self.env[self._fields[field_name].comodel_name].browse(parent_id)
                if parent.exists():
                    return parent
        return self.env['crm.lead'].browse()

    @api.model
    def _crm_lead_from_parent(self, parent):
        if not parent:
            return self.env['crm.lead'].browse()
        if parent._name == 'crm.lead':
            return parent
        if parent._name == 'sale.order':
            return parent.opportunity_id or self.env['crm.lead'].browse()
        if parent._name == 'project.task':
            if 'crm_id' in parent._fields and parent.crm_id:
                return parent.crm_id
            if 'crm_lead_id' in parent._fields and parent.crm_lead_id:
                return parent.crm_lead_id
            if parent.project_id:
                return self._crm_lead_from_parent(parent.project_id)
        if parent._name == 'project.project':
            if 'crm_lead_id' in parent._fields and parent.crm_lead_id:
                return parent.crm_lead_id
            if 'crm_id' in parent._fields and parent.crm_id:
                return parent.crm_id
        if parent._name == 'erp.service.contract':
            return parent.crm_lead_id or self.env['crm.lead'].browse()
        if parent._name == 'erp.service.contract.line':
            return self._crm_lead_from_parent(parent.contract_id) if parent.contract_id else self.env['crm.lead'].browse()
        if parent._name == 'erp.service.spt':
            task = parent.primary_task_id if 'primary_task_id' in parent._fields else self.env['project.task']
            if not task and 'all_task_ids' in parent._fields:
                task = parent.all_task_ids[:1]
            if task:
                return self._crm_lead_from_parent(task)
        if parent._name == 'erp.service.spt.line':
            if parent.spt_id:
                return self._crm_lead_from_parent(parent.spt_id)
        if parent._name == 'mail.activity':
            task = parent.erp_task_id if 'erp_task_id' in parent._fields and parent.erp_task_id else False
            if not task and 'task_id' in parent._fields and parent.task_id:
                task = parent.task_id
            if task:
                return self._crm_lead_from_parent(task)
        if parent._name == 'account.move' and parent.invoice_origin and 'sale.order' in self.env:
            order = self.env['sale.order'].search([('name', '=', parent.invoice_origin)], limit=1)
            if order:
                return self._crm_lead_from_parent(order)
        return self.env['crm.lead'].browse()

    @api.model
    def _crm_date_amount_defaults(self, parent):
        """Default ESD date to today; amount from linked CRM/parent. User can edit after insert."""
        lead = self._crm_lead_from_parent(parent)
        # Always today so Add a line does not inherit CRM/parent back-dates.
        payment_date = fields.Date.context_today(self)
        amount = 0.0
        if lead:
            amount = lead.esd_amount or lead.expected_revenue or 0.0
        if parent and parent._name != 'crm.lead':
            if not amount and 'esd_amount' in parent._fields and parent.esd_amount:
                amount = parent.esd_amount
            if not amount:
                if parent._name == 'project.task' and 'service_amount' in parent._fields:
                    amount = parent.service_amount or 0.0
                elif parent._name == 'erp.service.contract' and 'contract_amount' in parent._fields:
                    amount = parent.contract_amount or 0.0
                elif parent._name == 'erp.service.contract.line' and 'amount' in parent._fields:
                    amount = parent.amount or 0.0
                elif parent._name == 'sale.order' and 'amount_total' in parent._fields:
                    amount = parent.amount_total or 0.0
                elif parent._name == 'account.move' and 'amount_total' in parent._fields:
                    amount = abs(parent.amount_total or 0.0)
                elif parent._name == 'erp.service.spt.line':
                    amount = parent.amount or parent.due_amount or 0.0
                elif parent._name == 'erp.service.spt':
                    amount = (
                        parent.monthly_amount
                        or parent.total_amount
                        or parent.due_amount
                        or 0.0
                    )
                elif parent._name == 'mail.activity' and 'amount' in parent._fields:
                    amount = parent.amount or 0.0
                elif parent._name == 'account.payment' and 'amount' in parent._fields:
                    amount = parent.amount or 0.0
        return payment_date, amount

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        parent = self._parent_record_from_defaults(res)
        if not parent:
            return res
        payment_date, amount = self._crm_date_amount_defaults(parent)
        if 'esd_payment_date' in fields_list and not res.get('esd_payment_date'):
            res['esd_payment_date'] = payment_date
        if 'esd_amount' in fields_list and res.get('esd_amount') in (None, False):
            res['esd_amount'] = amount
        if parent._name == 'erp.service.spt.line' and 'income_contract_line_id' in fields_list:
            if not res.get('income_contract_line_id') and parent.allocation_ids:
                income_line = parent.allocation_ids.filtered('contract_line_id')[:1].contract_line_id
                if income_line:
                    res['income_contract_line_id'] = income_line.id
        if parent._name == 'erp.service.contract.line' and 'expense_spt_line_id' in fields_list:
            if not res.get('expense_spt_line_id'):
                allocation = self.env['erp.service.income.expense.allocation'].search([
                    ('contract_line_id', '=', parent.id),
                    ('expense_line_id', '!=', False),
                ], limit=1)
                if allocation.expense_line_id:
                    res['expense_spt_line_id'] = allocation.expense_line_id.id
        return res

    @api.onchange(
        'sale_order_id',
        'move_id',
        'crm_lead_id',
        'project_task_id',
        'project_id',
        'spt_id',
        'spt_line_id',
        'service_contract_id',
        'service_contract_line_id',
        'mail_activity_id',
        'account_payment_id',
    )
    def _onchange_payment_plan_parent_crm_defaults(self):
        parent = self._get_parent_record()
        if not parent:
            return
        payment_date, amount = self._crm_date_amount_defaults(parent)
        if not self.esd_payment_date:
            self.esd_payment_date = payment_date
        if not self.esd_amount:
            self.esd_amount = amount

    def _get_parent_record(self):
        self.ensure_one()
        for field_name in PAYMENT_PLAN_PARENT_FIELDS:
            parent = self[field_name]
            if parent:
                return parent
        return self.env[self._name].browse()

    @api.model
    def _esd_date_from_option(self, option, today=None):
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        if option == 'today':
            return today
        if option == 'tomorrow':
            return today + relativedelta(days=1)
        if option == 'this_week':
            return today + relativedelta(weekday=SU(-1))
        if option == 'this_month':
            return today + relativedelta(day=31)
        raise UserError(_('Unknown ESD schedule option.'))

    def _apply_esd_schedule_option(self, option):
        self.ensure_one()
        esd_date = self._esd_date_from_option(option)
        self.write({'esd_payment_date': esd_date})
        return True

    def action_save_and_close_payment_plan_line(self):
        """Persist the line (object buttons save first) and close the x2many popup."""
        self.ensure_one()
        if not self.esd_payment_date:
            raise UserError(_('ESD Date is required.'))
        return {'type': 'ir.actions.act_window_close'}

    @api.onchange("project_id")
    def _onchange_forecast_quick_add_project(self):
        if not self.env.context.get("forecast_quick_add"):
            return
        task = self.project_task_id
        if task and self.project_id and task.project_id != self.project_id:
            self.project_task_id = False

    @api.onchange("project_task_id")
    def _onchange_forecast_quick_add_task(self):
        if not self.env.context.get("forecast_quick_add"):
            return
        task = self.project_task_id
        if task and task.project_id:
            self.project_id = task.project_id

    def action_forecast_quick_add(self):
        """Forecast Quick add. Project alone is enough; Task is optional."""
        self.ensure_one()
        if not self.esd_payment_date:
            raise UserError(_("Enter the date."))
        if not self.esd_amount:
            raise UserError(_("Enter the amount."))
        task = self.project_task_id
        if task:
            if task.project_id and self.project_id and task.project_id != self.project_id:
                raise UserError(_("That task is not in the selected project."))
            if task.project_id and not self.project_id:
                self.project_id = task.project_id
            return {"type": "ir.actions.act_window_close"}
        if not self.project_id:
            raise UserError(_("Select a project."))
        return {"type": "ir.actions.act_window_close"}

    def action_forecast_quick_add_pay(self):
        """To pay Quick add. Expenses type is enough; Expenses name is optional."""
        self.ensure_one()
        if not self.esd_payment_date:
            raise UserError(_("Enter the date."))
        if not self.esd_amount:
            raise UserError(_("Enter the amount."))
        if not self.spt_id:
            raise UserError(_("Select an expenses type."))
        return {"type": "ir.actions.act_window_close"}

    def _forecast_pay_quick_add_spt(self, type_id, name_id):
        """Reuse the company SPT for this type and name, or open a new one."""
        company_id = self.env.context.get("forecast_quick_add_company_id") or self.env.company.id
        Spt = self.env["erp.service.spt"].sudo()
        domain = [
            ("expense_type_id", "=", type_id),
            ("company_id", "=", company_id),
            ("status", "not in", ("cancelled", "done")),
        ]
        if name_id:
            domain.append(("expense_name_id", "=", name_id))
        else:
            domain.append(("expense_name_id", "=", False))
        spt = Spt.search(domain, order="id desc", limit=1)
        if spt:
            return spt
        return Spt.with_context(skip_spt_auto_cont_orders=True).create({
            "expense_type_id": type_id,
            "expense_name_id": name_id or False,
            "company_id": company_id,
            "status": "active",
        })

    def _sync_followup_from_esd_date(self):
        Followup = self.env['erp.service.payment.followup']
        for line in self:
            parent = line._get_parent_record()
            if not parent or 'erp_payment_followup_id' not in parent._fields:
                continue
            if not line.esd_payment_date:
                continue
            try:
                with self.env.cr.savepoint():
                    Followup._register_from_source(parent, line.esd_payment_date)
            except UserError:
                # Parent may not have customer yet while the line is being edited.
                continue

    def _sync_expense_schedule_from_payment_plan(self):
        ExpenseSchedule = self.env['erp.service.expense.payment.schedule']
        for line in self:
            parent = line._get_parent_record()
            if not parent:
                continue
            if parent._name == 'erp.service.spt':
                ExpenseSchedule._register_from_spt(parent)
            elif parent._name == 'erp.service.spt.line':
                ExpenseSchedule._register_from_spt_line(parent)

    def action_esd_today(self):
        return self._apply_esd_schedule_option('today')

    def action_esd_tomorrow(self):
        return self._apply_esd_schedule_option('tomorrow')

    def action_esd_this_week(self):
        return self._apply_esd_schedule_option('this_week')

    def action_esd_this_month(self):
        return self._apply_esd_schedule_option('this_month')

    @api.depends('esd_payment_date')
    def _compute_table_bucket(self):
        for line in self:
            line.table_bucket = payment_plan_bucket_label(
                line.esd_payment_date, line.esd_payment_date,
            )

    @api.model
    def _ensure_single_parent_in_vals(self, vals, existing=None):
        """Keep exactly one parent when context/defaults set several (e.g. CPT + Cont Order)."""
        vals = dict(vals)
        existing = existing or {}
        present = []
        for field_name in PAYMENT_PLAN_PARENT_PRIORITY:
            if field_name in vals:
                if vals.get(field_name):
                    present.append(field_name)
            elif existing.get(field_name):
                present.append(field_name)
        if len(present) <= 1:
            return vals
        keep = present[0]
        for field_name in PAYMENT_PLAN_PARENT_FIELDS:
            if field_name == keep:
                continue
            if field_name in vals and vals.get(field_name):
                vals[field_name] = False
            elif field_name not in vals and existing.get(field_name):
                vals[field_name] = False
        return vals

    @api.constrains(*PAYMENT_PLAN_PARENT_FIELDS)
    def _check_single_parent(self):
        for line in self:
            parents = [field_name for field_name in PAYMENT_PLAN_PARENT_FIELDS if line[field_name]]
            if len(parents) > 1:
                # Heal lines that received multiple defaults (contract + cont order, etc.).
                keep = next(
                    (field_name for field_name in PAYMENT_PLAN_PARENT_PRIORITY if line[field_name]),
                    parents[0],
                )
                clear_vals = {
                    field_name: False
                    for field_name in PAYMENT_PLAN_PARENT_FIELDS
                    if field_name != keep and line[field_name]
                }
                if clear_vals:
                    super(ErpDocumentPaymentPlanLine, line).write(clear_vals)
                parents = [field_name for field_name in PAYMENT_PLAN_PARENT_FIELDS if line[field_name]]
            if len(parents) != 1:
                raise ValidationError(
                    _('Each payment plan line must belong to exactly one document.')
                )

    def _payment_plan_parents_by_model(self):
        """Group parent documents by model (Odoo recordsets cannot mix models)."""
        grouped = {}
        for field_name in PAYMENT_PLAN_PARENT_FIELDS:
            comodel = self._fields[field_name].comodel_name
            parents = self.mapped(field_name)
            if parents:
                grouped[comodel] = grouped.get(comodel, self.env[comodel]) | parents
        return grouped

    def _sync_payment_plan_parents(self, extra_grouped=None):
        to_sync = {}
        for grouped in (self._payment_plan_parents_by_model(), extra_grouped or {}):
            for comodel, parents in grouped.items():
                to_sync[comodel] = to_sync.get(comodel, self.env[comodel]) | parents
        for parents in to_sync.values():
            if hasattr(parents, '_sync_esd_header_from_payment_plan_lines'):
                parents._sync_esd_header_from_payment_plan_lines()
            if hasattr(parents, '_sync_payment_followup_amounts'):
                parents._sync_payment_followup_amounts()

    def _invalidate_forecast_plan_boards(self):
        if self.env.context.get('skip_forecast_plan_esd_sync'):
            return
        Forecast = self.env['erp.forecast']
        company_ids = set(self.mapped('project_task_id.company_id').ids)
        company_ids.update(self.mapped('project_id.company_id').ids)
        company_ids.update(self.mapped('spt_id.company_id').ids)
        company_ids.update(self.env.companies.ids)
        company_ids = [cid for cid in company_ids if cid]
        forecasts = Forecast.search(
            [('company_id', 'in', company_ids)] if company_ids else []
        )
        forecasts.invalidate_cache(['payment_plan_board_html'])

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            vals = dict(vals)
            type_id = vals.pop("quick_expense_type_id", False)
            name_id = vals.pop("quick_expense_name_id", False)
            if type_id:
                spt = self._forecast_pay_quick_add_spt(type_id, name_id)
                vals["spt_id"] = spt.id
                vals["forecast_slot_key"] = vals.get("forecast_slot_key") or "fc-quick-pay"
            vals = self._ensure_single_parent_in_vals(vals)
            parent = self._parent_record_from_defaults(vals)
            if parent:
                payment_date, amount = self._crm_date_amount_defaults(parent)
                if not vals.get('esd_payment_date'):
                    vals['esd_payment_date'] = payment_date
                if vals.get('esd_amount') in (None, False):
                    vals['esd_amount'] = amount
            # Paid must stay 0 unless Payment done / explicit write sets it.
            if 'esd_paid_amount' not in vals:
                vals['esd_paid_amount'] = 0.0
            prepared.append(vals)
        lines = super().create(prepared)
        lines._sync_payment_plan_parents()
        lines._sync_followup_from_esd_date()
        lines._sync_expense_schedule_from_payment_plan()
        lines._invalidate_forecast_plan_boards()
        return lines

    def write(self, vals):
        vals = dict(vals)
        if len(self) == 1 and any(field_name in vals for field_name in PAYMENT_PLAN_PARENT_FIELDS):
            existing = {
                field_name: self[field_name].id
                for field_name in PAYMENT_PLAN_PARENT_FIELDS
                if self[field_name]
            }
            vals = self._ensure_single_parent_in_vals(vals, existing=existing)
        parents_before = self._payment_plan_parents_by_model()
        result = super().write(vals)
        self._sync_payment_plan_parents(extra_grouped=parents_before)
        if 'esd_payment_date' in vals or 'esd_amount' in vals:
            self._sync_followup_from_esd_date()
            self._sync_expense_schedule_from_payment_plan()
        self._invalidate_forecast_plan_boards()
        return result

    def unlink(self):
        self._invalidate_forecast_plan_boards()
        parents_before = self._payment_plan_parents_by_model()
        result = super().unlink()
        ExpenseSchedule = self.env['erp.service.expense.payment.schedule']
        for parents in parents_before.values():
            if hasattr(parents, '_sync_esd_header_from_payment_plan_lines'):
                parents._sync_esd_header_from_payment_plan_lines()
            for parent in parents:
                if parent._name == 'erp.service.spt':
                    ExpenseSchedule._register_from_spt(parent)
                elif parent._name == 'erp.service.spt.line':
                    ExpenseSchedule._register_from_spt_line(parent)
        return result


class ErpDocumentPaymentPlanMixin(models.AbstractModel):
    _name = 'erp.document.payment.plan.mixin'
    _description = 'Payment plan (ESD lines and monthly table bucket)'

    payment_plan_bucket_html = fields.Html(
        string='Monthly Table Bucket',
        compute='_compute_payment_plan_bucket_html',
        sanitize=False,
    )

    def _payment_plan_anchor_date(self):
        self.ensure_one()
        dates = [
            fields.Date.to_date(d)
            for d in self.payment_plan_line_ids.mapped('esd_payment_date')
            if d
        ]
        if dates:
            return min(dates)
        return fields.Date.context_today(self)

    @api.depends(
        'payment_plan_line_ids.esd_payment_date',
        'payment_plan_line_ids.esd_amount',
    )
    def _compute_payment_plan_bucket_html(self):
        for record in self:
            anchor = record._payment_plan_anchor_date()
            months = payment_plan_month_slots(anchor)
            amounts = [0.0] * len(months)
            for line in record.payment_plan_line_ids:
                if not line.esd_payment_date:
                    continue
                amount = line.esd_amount or 0.0
                index = payment_plan_month_index(line.esd_payment_date, months)
                if index is not False:
                    amounts[index] += amount
            record.payment_plan_bucket_html = record._render_payment_plan_bucket_table(months, amounts)

    @api.model
    def _render_payment_plan_bucket_table(self, months, amounts):
        headers = ''.join(
            '<th class="text-center">%s</th>' % html_escape(month['short'])
            for month in months
        )
        cells = []
        for amount in amounts:
            if abs(amount) < 0.005:
                cells.append('<td class="text-right text-muted"></td>')
            elif abs(amount - round(amount)) < 0.005:
                cells.append(
                    '<td class="text-right"><strong>%s</strong></td>'
                    % html_escape('{:,.0f}'.format(amount))
                )
            else:
                cells.append(
                    '<td class="text-right"><strong>%s</strong></td>'
                    % html_escape('{:,.2f}'.format(amount))
                )
        return (
            '<div class="o_erp_payment_plan_bucket">'
            '<p class="text-muted mb-2">%s</p>'
            '<table class="table table-sm table-bordered o_erp_payment_plan_bucket_table">'
            '<thead><tr>%s</tr></thead>'
            '<tbody><tr>%s</tr></tbody>'
            '</table></div>'
        ) % (
            html_escape(_('Monthly totals from payment plan lines (by ESD date).')),
            headers,
            ''.join(cells),
        )

    def _sync_esd_header_from_payment_plan_lines(self):
        """Keep legacy header ESD fields in sync for monthly reports (hidden on forms)."""
        for record in self:
            if 'esd_payment_date' not in record._fields and 'esd_amount' not in record._fields:
                continue
            lines = record.payment_plan_line_ids
            write_vals = {}
            if lines:
                dates = [fields.Date.to_date(d) for d in lines.mapped('esd_payment_date') if d]
                if dates and 'esd_payment_date' in record._fields:
                    write_vals['esd_payment_date'] = min(dates)
                if 'esd_amount' in record._fields:
                    write_vals['esd_amount'] = sum(lines.mapped('esd_amount'))
                total = sum(lines.mapped('esd_amount') or [0.0])
                if record._name == 'project.task' and 'service_amount' in record._fields:
                    if abs((record.service_amount or 0.0) - total) > 0.004:
                        write_vals['service_amount'] = total
                if record._name == 'erp.service.contract' and 'contract_amount' in record._fields:
                    if len(lines) == 1 and abs((record.contract_amount or 0.0) - total) > 0.004:
                        write_vals['contract_amount'] = total
            if write_vals:
                record.sudo().write(write_vals)

    def _sync_payment_followup_amounts(self):
        """Refresh open follow-up board amounts after payment plan edits."""
        for record in self:
            if "erp_payment_followup_id" not in record._fields:
                continue
            followup = record.erp_payment_followup_id
            if followup and followup.state == "open":
                followup.invalidate_cache(
                    fnames=[
                        "followup_amount",
                        "amt_today",
                        "amt_tomorrow",
                        "amt_next_week",
                        "amt_next_month",
                        "col_today",
                        "col_tomorrow",
                        "col_next_week",
                        "col_next_month",
                    ],
                )

    def action_sync_payment_plan_from_esd(self):
        """Keep for upgraded DB / Studio views that still reference this button."""
        for record in self:
            if not record.payment_plan_line_ids and record.esd_payment_date:
                self.env['erp.document.payment.plan.line'].create(
                    record._prepare_payment_plan_line_from_header()
                )
        return True

    def _prepare_payment_plan_line_from_header(self):
        self.ensure_one()
        Line = self.env['erp.document.payment.plan.line']
        payment_date, amount = Line._crm_date_amount_defaults(self)
        vals = {
            'sequence': 10,
            'esd_payment_date': self.esd_payment_date or payment_date,
            'esd_amount': self.esd_amount or amount or 0.0,
        }
        if self._name == 'sale.order':
            vals['sale_order_id'] = self.id
        elif self._name == 'account.move':
            vals['move_id'] = self.id
        elif self._name == 'crm.lead':
            vals['crm_lead_id'] = self.id
        elif self._name == 'project.task':
            vals['project_task_id'] = self.id
        elif self._name == 'project.project':
            vals['project_id'] = self.id
        elif self._name == 'erp.service.spt':
            vals['spt_id'] = self.id
        elif self._name == 'erp.service.spt.line':
            vals['spt_line_id'] = self.id
        elif self._name == 'erp.service.contract':
            vals['service_contract_id'] = self.id
        elif self._name == 'erp.service.contract.line':
            vals['service_contract_line_id'] = self.id
        elif self._name == 'mail.activity':
            vals['mail_activity_id'] = self.id
        elif self._name == 'account.payment':
            vals['account_payment_id'] = self.id
        return vals

    def _copy_payment_plan_to_move(self, move):
        self.ensure_one()
        if not move:
            return
        move.payment_plan_line_ids.unlink()
        Line = self.env['erp.document.payment.plan.line']
        for line in self.payment_plan_line_ids:
            Line.create({
                'move_id': move.id,
                'sequence': line.sequence,
                'esd_payment_date': line.esd_payment_date,
                'esd_amount': line.esd_amount,
                'notes': line.notes,
            })


class CrmLeadPaymentPlan(models.Model):
    _name = 'crm.lead'
    _inherit = ['crm.lead', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'crm_lead_id',
        string='Payment Plan Lines',
    )


class SaleOrderPaymentPlan(models.Model):
    _name = 'sale.order'
    _inherit = ['sale.order', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'sale_order_id',
        string='Payment Plan Lines',
    )

    def _create_invoices(self, grouped=False, final=False):
        moves = super()._create_invoices(grouped=grouped, final=final)
        for order in self:
            for move in order.invoice_ids:
                if move in moves:
                    order._copy_payment_plan_to_move(move)
        return moves


class AccountMovePaymentPlan(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'move_id',
        string='Payment Plan Lines',
    )


class ProjectTaskPaymentPlan(models.Model):
    _name = 'project.task'
    _inherit = ['project.task', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'project_task_id',
        string='Payment Plan Lines',
    )


class ProjectProjectPaymentPlan(models.Model):
    _name = 'project.project'
    _inherit = ['project.project', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'project_id',
        string='Payment Plan Lines',
    )

    esd_payment_date = fields.Date(string='ESD Payment Date', index=True)
    esd_amount = fields.Float(string='ESD Amount')


class MailActivityPaymentPlan(models.Model):
    _name = 'mail.activity'
    _inherit = ['mail.activity', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'mail_activity_id',
        string='Payment Plan Lines',
    )


class AccountPaymentPaymentPlan(models.Model):
    _name = 'account.payment'
    _inherit = ['account.payment', 'erp.document.payment.plan.mixin']

    payment_plan_line_ids = fields.One2many(
        'erp.document.payment.plan.line',
        'account_payment_id',
        string='Payment Plan Lines',
    )
