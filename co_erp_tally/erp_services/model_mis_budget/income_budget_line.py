from odoo import models, fields, api, _
from odoo.exceptions import UserError


class IncomeMisBudgetLine(models.Model):
    _name = 'income.mis.budget.line'
    _inherit = ['cpabooks.budget.month.arch.mixin']
    _description = 'L4 CPT Cont. Regi'
    _order = 'sequence, id'

    _month_keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']
    _amount_prefixes = ['actual_cy', 'actual_ly', 'payment_cyp', 'budget_cy', 'budget_ly']

    mis_id = fields.Many2one('mis.budget', 'MIS Budget')
    sequence = fields.Integer('Sequence', default=10)
    display_type = fields.Selection([('line_section', 'Section')], default=False)
    section_name = fields.Char('Section')
    name = fields.Char('Description')
    line_name = fields.Char('Income Name')
    partner_id = fields.Many2one('res.partner', 'Partner')
    partner_display = fields.Char(
        string='Partner',
        compute='_compute_partner_display',
        store=True,
        help='Unified single-line partner label for budget trees.',
    )

    @api.depends('partner_id', 'partner_id.name', 'partner_id.ref', 'partner_id.commercial_company_name')
    def _compute_partner_display(self):
        for rec in self:
            partner = rec.partner_id
            if not partner:
                rec.partner_display = ''
                continue
            # Unify: prefer "ref name" when ref exists, else display_name
            name = (partner.name or '').strip()
            ref = (partner.ref or '').strip()
            if ref and name and ref.lower() not in name.lower():
                rec.partner_display = '%s %s' % (ref, name)
            else:
                rec.partner_display = partner.display_name or name or ref or ''

    ledger_code = fields.Char('Ledger Code', related='actual_cy_account.code', readonly=True)
    has_values = fields.Boolean('Has Values', compute='_compute_has_values', store=True)
    is_duplicate_task = fields.Boolean(
        string='Duplicate Task',
        compute='_compute_is_duplicate_task',
        help='True when another Income line on this budget uses the same Task.',
    )

    @api.depends(
        'task_id',
        'display_type',
        'mis_id',
        'mis_id.income_budget_line_ids.task_id',
        'mis_id.income_budget_line_ids.display_type',
    )
    def _compute_is_duplicate_task(self):
        counts = {}
        for mis in self.mapped('mis_id'):
            for line in mis.income_budget_line_ids:
                if line.display_type or not line.task_id:
                    continue
                key = (mis.id, line.task_id.id)
                counts[key] = counts.get(key, 0) + 1
        for line in self:
            if line.display_type or not line.task_id or not line.mis_id:
                line.is_duplicate_task = False
            else:
                line.is_duplicate_task = counts.get(
                    (line.mis_id.id, line.task_id.id), 0
                ) > 1

    # Actual CY
    actual_cy_account = fields.Many2one('account.account', 'Actual CY')
    actual_cy_jan = fields.Float('JAN', digits=(16, 0))
    actual_cy_feb = fields.Float('FEB', digits=(16, 0))
    actual_cy_mar = fields.Float('MAR', digits=(16, 0))
    actual_cy_apr = fields.Float('APR', digits=(16, 0))
    actual_cy_may = fields.Float('MAY', digits=(16, 0))
    actual_cy_jun = fields.Float('JUN', digits=(16, 0))
    actual_cy_jul = fields.Float('JUL', digits=(16, 0))
    actual_cy_aug = fields.Float('AUG', digits=(16, 0))
    actual_cy_sep = fields.Float('SEP', digits=(16, 0))
    actual_cy_oct = fields.Float('OCT', digits=(16, 0))
    actual_cy_nov = fields.Float('NOV', digits=(16, 0))
    actual_cy_dec = fields.Float('DEC', digits=(16, 0))
    actual_cy_total = fields.Float('Total', compute='_compute_totals', digits=(16, 0))

    # Actual LY (Computed Field)
    actual_ly_account_id = fields.Many2one('account.account', 'Actual LY', readonly=True, compute='_set_accounts')
    actual_ly_jan = fields.Float('JAN', digits=(16, 0))
    actual_ly_feb = fields.Float('FEB', digits=(16, 0))
    actual_ly_mar = fields.Float('MAR', digits=(16, 0))
    actual_ly_apr = fields.Float('APR', digits=(16, 0))
    actual_ly_may = fields.Float('MAY', digits=(16, 0))
    actual_ly_jun = fields.Float('JUN', digits=(16, 0))
    actual_ly_jul = fields.Float('JUL', digits=(16, 0))
    actual_ly_aug = fields.Float('AUG', digits=(16, 0))
    actual_ly_sep = fields.Float('SEP', digits=(16, 0))
    actual_ly_oct = fields.Float('OCT', digits=(16, 0))
    actual_ly_nov = fields.Float('NOV', digits=(16, 0))
    actual_ly_dec = fields.Float('DEC', digits=(16, 0))
    actual_ly_total = fields.Float('Total', compute='_compute_totals', digits=(16, 0))

    # Payment CYP (Computed Field)
    payment_cyp_account = fields.Many2one('account.account', 'Payment CYP', readonly=True, compute='_set_accounts')
    payment_cyp_jan = fields.Float('JAN', digits=(16, 0))
    payment_cyp_feb = fields.Float('FEB', digits=(16, 0))
    payment_cyp_mar = fields.Float('MAR', digits=(16, 0))
    payment_cyp_apr = fields.Float('APR', digits=(16, 0))
    payment_cyp_may = fields.Float('MAY', digits=(16, 0))
    payment_cyp_jun = fields.Float('JUN', digits=(16, 0))
    payment_cyp_jul = fields.Float('JUL', digits=(16, 0))
    payment_cyp_aug = fields.Float('AUG', digits=(16, 0))
    payment_cyp_sep = fields.Float('SEP', digits=(16, 0))
    payment_cyp_oct = fields.Float('OCT', digits=(16, 0))
    payment_cyp_nov = fields.Float('NOV', digits=(16, 0))
    payment_cyp_dec = fields.Float('DEC', digits=(16, 0))
    payment_cyp_total = fields.Float('Total', compute='_compute_totals', digits=(16, 0))

    # Budget CY (Computed Field)
    budget_cy_account = fields.Many2one('account.account', 'Budget CY', readonly=True, compute='_set_accounts')
    budget_cy_jan = fields.Float('JAN', digits=(16, 0))
    budget_cy_feb = fields.Float('FEB', digits=(16, 0))
    budget_cy_mar = fields.Float('MAR', digits=(16, 0))
    budget_cy_apr = fields.Float('APR', digits=(16, 0))
    budget_cy_may = fields.Float('MAY', digits=(16, 0))
    budget_cy_jun = fields.Float('JUN', digits=(16, 0))
    budget_cy_jul = fields.Float('JUL', digits=(16, 0))
    budget_cy_aug = fields.Float('AUG', digits=(16, 0))
    budget_cy_sep = fields.Float('SEP', digits=(16, 0))
    budget_cy_oct = fields.Float('OCT', digits=(16, 0))
    budget_cy_nov = fields.Float('NOV', digits=(16, 0))
    budget_cy_dec = fields.Float('DEC', digits=(16, 0))
    budget_cy_total = fields.Float('Total', compute='_compute_totals', digits=(16, 0))

    # Budget LY (Computed Field)
    budget_ly_account = fields.Many2one('account.account', 'Budget LY', readonly=True, compute='_set_accounts')
    budget_ly_jan = fields.Float('JAN', digits=(16, 0))
    budget_ly_feb = fields.Float('FEB', digits=(16, 0))
    budget_ly_mar = fields.Float('MAR', digits=(16, 0))
    budget_ly_apr = fields.Float('APR', digits=(16, 0))
    budget_ly_may = fields.Float('MAY', digits=(16, 0))
    budget_ly_jun = fields.Float('JUN', digits=(16, 0))
    budget_ly_jul = fields.Float('JUL', digits=(16, 0))
    budget_ly_aug = fields.Float('AUG', digits=(16, 0))
    budget_ly_sep = fields.Float('SEP', digits=(16, 0))
    budget_ly_oct = fields.Float('OCT', digits=(16, 0))
    budget_ly_nov = fields.Float('NOV', digits=(16, 0))
    budget_ly_dec = fields.Float('DEC', digits=(16, 0))
    budget_ly_total = fields.Float('Total', compute='_compute_totals', digits=(16, 0))
    actual_cy_ytd = fields.Float('YTD', compute='_compute_totals', digits=(16, 0))
    actual_ly_ytd = fields.Float('YTD', compute='_compute_totals', digits=(16, 0))
    payment_cyp_ytd = fields.Float('YTD', compute='_compute_totals', digits=(16, 0))
    budget_cy_ytd = fields.Float('YTD', compute='_compute_totals', digits=(16, 0))
    budget_ly_ytd = fields.Float('YTD', compute='_compute_totals', digits=(16, 0))
    ledger_name_display = fields.Char(
        string='Ledger',
        compute='_compute_ledger_name_display',
        help='Account name only (no ledger code) for compact budget trees.',
    )

    @api.depends(
        'actual_cy_account', 'actual_cy_account.name',
        'display_type', 'name', 'line_name',
    )
    def _compute_ledger_name_display(self):
        for rec in self:
            if rec.display_type == 'line_section':
                rec.ledger_name_display = rec.name or rec.line_name or ''
            else:
                rec.ledger_name_display = rec.actual_cy_account.name or ''

    @api.depends('actual_cy_account')
    def _set_accounts(self):
        for rec in self:
            account_id = rec.actual_cy_account.id if rec.actual_cy_account else False
            rec.actual_ly_account_id = account_id
            rec.payment_cyp_account = account_id
            rec.budget_ly_account = account_id
            rec.budget_cy_account = account_id

    @api.depends('actual_cy_jan', 'actual_cy_feb', 'actual_cy_mar', 'actual_cy_apr', 'actual_cy_may', 'actual_cy_jun',
                 'actual_cy_jul', 'actual_cy_aug', 'actual_cy_sep', 'actual_cy_oct', 'actual_cy_nov', 'actual_cy_dec',
                 'actual_ly_jan', 'actual_ly_feb', 'actual_ly_mar', 'actual_ly_apr', 'actual_ly_may', 'actual_ly_jun',
                 'actual_ly_jul', 'actual_ly_aug', 'actual_ly_sep', 'actual_ly_oct', 'actual_ly_nov', 'actual_ly_dec',
                 'payment_cyp_jan', 'payment_cyp_feb', 'payment_cyp_mar', 'payment_cyp_apr', 'payment_cyp_may',
                 'payment_cyp_jun', 'payment_cyp_jul', 'payment_cyp_aug', 'payment_cyp_sep', 'payment_cyp_oct',
                 'payment_cyp_nov', 'payment_cyp_dec',
                 'budget_cy_jan', 'budget_cy_feb', 'budget_cy_mar', 'budget_cy_apr', 'budget_cy_may', 'budget_cy_jun',
                 'budget_cy_jul', 'budget_cy_aug', 'budget_cy_sep', 'budget_cy_oct', 'budget_cy_nov', 'budget_cy_dec',
                 'budget_ly_jan', 'budget_ly_feb', 'budget_ly_mar', 'budget_ly_apr', 'budget_ly_may', 'budget_ly_jun',
                 'budget_ly_jul', 'budget_ly_aug', 'budget_ly_sep', 'budget_ly_oct', 'budget_ly_nov', 'budget_ly_dec',
                 'mis_id.forecast_mon_cy')
    def _compute_totals(self):
        for rec in self:
            # Section month amounts are stored by _refresh_section_lines — do not
            # setattr stored months here (that dirties cache on every recompute).
            if rec.mis_id:
                ytd_months = rec.mis_id._fiscal_ytd_month_keys()
                total_months = rec.mis_id._budget_month_order()
            else:
                ytd_months = self._month_keys[:fields.Date.context_today(rec).month]
                total_months = self._month_keys
            rec.actual_cy_total = sum(getattr(rec, f'actual_cy_{m}') for m in total_months)
            rec.actual_ly_total = sum(getattr(rec, f'actual_ly_{m}') for m in total_months)
            rec.payment_cyp_total = sum(getattr(rec, f'payment_cyp_{m}') for m in total_months)
            rec.budget_cy_total = sum(getattr(rec, f'budget_cy_{m}') for m in total_months)
            rec.budget_ly_total = sum(getattr(rec, f'budget_ly_{m}') for m in total_months)
            rec.actual_cy_ytd = sum(getattr(rec, f'actual_cy_{m}') for m in ytd_months)
            rec.actual_ly_ytd = sum(getattr(rec, f'actual_ly_{m}') for m in ytd_months)
            rec.payment_cyp_ytd = sum(getattr(rec, f'payment_cyp_{m}') for m in ytd_months)
            rec.budget_cy_ytd = sum(getattr(rec, f'budget_cy_{m}') for m in ytd_months)
            rec.budget_ly_ytd = sum(getattr(rec, f'budget_ly_{m}') for m in ytd_months)

    @api.depends(
        'display_type',
        'task_id',
        'task_contract_amount',
        'actual_cy_total', 'actual_ly_total', 'payment_cyp_total', 'budget_cy_total', 'budget_ly_total',
    )
    def _compute_has_values(self):
        for rec in self:
            # Empty section headers must stay visible (domain filters has_values)
            if rec.display_type == 'line_section':
                rec.has_values = True
                continue
            # Load Task rows may have task/cont. amount before month cells are filled
            if rec.task_id or abs(rec.task_contract_amount or 0.0) > 0.0001:
                rec.has_values = True
                continue
            rec.has_values = any(
                abs(value) > 0.0001 for value in [
                    rec.actual_cy_total,
                    rec.actual_ly_total,
                    rec.payment_cyp_total,
                    rec.budget_cy_total,
                    rec.budget_ly_total,
                ]
            )

    def _previous_budget_lines(self, mis_id, exclude_id=None):
        domain = [('mis_id', '=', mis_id)]
        if exclude_id:
            domain.append(('id', '!=', exclude_id))
        return self.search(domain, order='sequence asc, id asc')

    def _inherit_previous_labels(self):
        for rec in self:
            if not rec.mis_id or rec.display_type:
                continue
            previous_lines = rec.mis_id.income_budget_line_ids.filtered(
                lambda line: line.id != rec.id
            ).sorted(lambda line: (line.sequence, line.id or 0))
            previous_line = previous_lines[-1:] if previous_lines else self.env['income.mis.budget.line']
            previous_normal_line = previous_lines.filtered(
                lambda line: not line.display_type
            )[-1:] if previous_lines else self.env['income.mis.budget.line']
            if previous_line and not rec.section_name:
                rec.section_name = (
                    previous_line.line_name
                    if previous_line.display_type == 'line_section'
                    else previous_line.section_name
                )
            if previous_normal_line:
                if not rec.line_name:
                    rec.line_name = previous_normal_line.line_name
                # Ledger must appear immediately on Add a line (Budget CY shows computed copy)
                if not rec.actual_cy_account and previous_normal_line.actual_cy_account:
                    rec.actual_cy_account = previous_normal_line.actual_cy_account
                if not rec.partner_id and previous_normal_line.partner_id:
                    rec.partner_id = previous_normal_line.partner_id
            if rec.line_name and not rec.name:
                rec.name = rec.line_name

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if values.get('display_type'):
            return values
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        if not mis_id:
            return values
        previous_lines = self._previous_budget_lines(mis_id)
        previous_line = previous_lines[-1:] if previous_lines else self.browse()
        previous_normal = previous_lines.filtered(lambda line: not line.display_type)[-1:]
        if previous_line and not values.get('section_name'):
            values['section_name'] = (
                previous_line.line_name
                if previous_line.display_type == 'line_section'
                else previous_line.section_name
            )
        if previous_normal and not values.get('actual_cy_account'):
            values['actual_cy_account'] = previous_normal.actual_cy_account.id
        if previous_normal and not values.get('partner_id') and previous_normal.partner_id:
            values['partner_id'] = previous_normal.partner_id.id
        return values

    @api.onchange('name')
    def _onchange_name(self):
        if self.name and self.line_name != self.name:
            self.line_name = self.name
        self._inherit_previous_labels()

    @api.onchange('line_name')
    def _onchange_line_name(self):
        if self.line_name and self.name != self.line_name:
            self.name = self.line_name
        self._inherit_previous_labels()

    @api.onchange('actual_cy_account')
    def _onchange_actual_cy_account(self):
        self._inherit_previous_labels()

    @api.onchange('mis_id')
    def _onchange_mis_id(self):
        self._inherit_previous_labels()

    @api.onchange('display_type')
    def _onchange_display_type(self):
        if self.display_type == 'line_section':
            self.actual_cy_account = False
            self.partner_id = False
            self.section_name = False

    @api.model
    def create(self, vals):
        vals = dict(vals or {})
        if not vals.get('display_type') and self.env.context.get('default_display_type'):
            vals['display_type'] = self.env.context['default_display_type']
        if vals.get('display_type') == 'line_section':
            if vals.get('mis_id') and not vals.get('name') and not vals.get('line_name'):
                count = self.search_count([('mis_id', '=', vals['mis_id']), ('display_type', '=', 'line_section')]) + 1
                vals['name'] = 'SECT%s - ' % count
            vals.update({
                'actual_cy_account': False,
                'partner_id': False,
                'section_name': False,
            })
        elif vals.get('mis_id'):
            previous_lines = self.search([('mis_id', '=', vals['mis_id'])], order='sequence desc, id desc')
            previous_line = previous_lines[:1]
            previous_normal_line = previous_lines.filtered(lambda line: not line.display_type)[:1]
            if previous_line and not vals.get('section_name'):
                vals.setdefault(
                    'section_name',
                    previous_line.line_name
                    if previous_line.display_type == 'line_section'
                    else previous_line.section_name,
                )
            if previous_normal_line:
                if not vals.get('line_name'):
                    vals.setdefault('line_name', previous_normal_line.line_name)
                if not vals.get('actual_cy_account') and previous_normal_line.actual_cy_account:
                    vals['actual_cy_account'] = previous_normal_line.actual_cy_account.id
                # Do not copy previous partner when Load/Add Task sets partner explicitly
                # (or intentionally leaves it empty). Prevents all rows becoming one customer.
                if (
                    not self.env.context.get('skip_income_partner_inherit')
                    and not vals.get('partner_id')
                    and previous_normal_line.partner_id
                ):
                    vals['partner_id'] = previous_normal_line.partner_id.id
        if vals.get('name') and not vals.get('line_name'):
            vals['line_name'] = vals['name']
        if vals.get('line_name') and not vals.get('name'):
            vals['name'] = vals['line_name']
        record = super().create(vals)
        record._queue_or_refresh_sections()
        return record

    def _queue_or_refresh_sections(self):
        """Defer section rollup when parent mis.budget write batches many line saves."""
        if self.env.context.get('skip_section_refresh'):
            return
        pending = self.env.context.get('cpa_pending_income_section')
        if pending is not None:
            pending.update(self.mapped('mis_id').ids)
            return
        self._refresh_section_lines()

    def write(self, vals):
        if vals.get('name') and not vals.get('line_name'):
            vals['line_name'] = vals['name']
        if vals.get('line_name') and not vals.get('name'):
            vals['name'] = vals['line_name']
        result = super().write(vals)
        if vals.get('task_id') and not self.env.context.get('skip_budget_income_sync'):
            lines = self.filtered(lambda l: l.task_id and not l.display_type)
            for line in lines:
                task = line.task_id
                line.with_context(
                    skip_section_refresh=True,
                    skip_income_freq_reorg=True,
                    skip_budget_income_sync=True,
                ).write({
                    'name': task.name,
                    'line_name': task.name,
                    'partner_id': task.partner_id.id if task.partner_id else False,
                })
            tasks = lines.mapped('task_id')
            budgets = lines.mapped('mis_id')
            if tasks and budgets and 'mis.budget' in self.env:
                self.env['mis.budget']._erp_sync_income_lines_for_tasks(
                    tasks, budgets=budgets
                )
        if vals.get('task_name') and not self.env.context.get('skip_budget_income_sync'):
            for line in self.filtered(lambda l: l.task_id and not l.display_type):
                if line.name != line.task_id.name:
                    line.with_context(
                        skip_section_refresh=True,
                        skip_income_freq_reorg=True,
                        skip_budget_income_sync=True,
                    ).write({
                        'name': line.task_id.name,
                        'line_name': line.task_id.name,
                    })
        self._queue_or_refresh_sections()
        return result

    def unlink(self):
        mis_records = self.mapped('mis_id')
        mis_records.mapped('allocation_line_ids').unlink()
        forecast_lines = self.env['forecast.line.income']
        for rec in self.filtered('mis_id'):
            forecast_lines |= self.env['forecast.line.income'].search([
                ('mis_id', '=', rec.mis_id.id),
                ('sequence', '=', rec.sequence),
                ('display_type', '=', rec.display_type or False),
            ])
        forecast_lines.mapped('income_allocation_ids').unlink()
        if forecast_lines:
            forecast_lines.with_context(skip_budget_sync=True, skip_section_refresh=True).unlink()
        result = super().unlink()
        if mis_records and not self.env.context.get('skip_section_refresh'):
            pending = self.env.context.get('cpa_pending_income_section')
            if pending is not None:
                pending.update(mis_records.ids)
            else:
                mis_records.mapped('income_budget_line_ids')._refresh_section_lines()
        return result

    def _refresh_section_lines(self):
        Line = self.env['income.mis.budget.line']
        Line.flush()
        for mis in self.mapped('mis_id'):
            mis.invalidate_cache(['income_budget_line_ids'])
            lines = mis.income_budget_line_ids.sorted(
                lambda l: (l.sequence or 0, l.id or 0)
            )
            freq_section = None
            freq_members = Line.browse()
            client_section = None
            client_members = Line.browse()

            def flush_section(section_line, member_lines):
                if not section_line:
                    return
                values = section_line._section_rollup_values(member_lines)
                to_write = {}
                for key, value in values.items():
                    if key not in section_line._fields:
                        continue
                    current = section_line[key]
                    if key in ('actual_cy_account', 'partner_id', 'section_name'):
                        if current != value:
                            to_write[key] = value
                    elif abs((current or 0.0) - (value or 0.0)) > 0.0001:
                        to_write[key] = value
                if to_write:
                    section_line.with_context(
                        skip_section_refresh=True, skip_forecast_sync=True
                    ).write(to_write)

            def flush_client():
                nonlocal client_section, client_members
                flush_section(client_section, client_members)
                client_section = None
                client_members = Line.browse()

            def flush_freq():
                nonlocal freq_section, freq_members
                flush_client()
                flush_section(freq_section, freq_members)
                freq_section = None
                freq_members = Line.browse()

            for line in lines:
                if line.display_type == 'line_section':
                    if getattr(line, 'is_nested_client_section', False):
                        flush_client()
                        client_section = line
                        client_members = Line.browse()
                    else:
                        flush_freq()
                        freq_section = line
                        freq_members = Line.browse()
                    continue
                desired_section = (
                    (freq_section.line_name or freq_section.name)
                    if freq_section else False
                )
                if line.section_name != desired_section:
                    line.with_context(
                        skip_section_refresh=True, skip_forecast_sync=True
                    ).write({'section_name': desired_section})
                if client_section:
                    client_members |= line
                if freq_section:
                    freq_members |= line
            flush_freq()

    def _section_member_lines(self):
        self.ensure_one()
        if not self.display_type or not self.mis_id:
            return self.env['income.mis.budget.line']
        lines = self.mis_id.income_budget_line_ids.sorted('sequence')
        start_collecting = False
        members = self.env['income.mis.budget.line']
        nested_self = bool(getattr(self, 'is_nested_client_section', False))
        for line in lines:
            if line == self:
                start_collecting = True
                continue
            if start_collecting and line.display_type == 'line_section':
                if nested_self:
                    break
                if not getattr(line, 'is_nested_client_section', False):
                    break
                continue
            if start_collecting and not line.display_type:
                members |= line
        return members

    def _sync_forecast_from_budget(self):
        forecast_model = self.env['forecast.line.income']
        for rec in self.filtered(lambda line: line.mis_id):
            forecast_line = forecast_model.search([
                ('mis_id', '=', rec.mis_id.id),
                ('sequence', '=', rec.sequence),
                ('display_type', '=', rec.display_type or False),
            ], limit=1)
            if not forecast_line:
                create_vals = {
                    'mis_id': rec.mis_id.id,
                    'sequence': rec.sequence,
                    'display_type': rec.display_type or False,
                    'name': rec.name or rec.line_name,
                    'line_name': rec.line_name,
                    'partner_id': rec.partner_id.id or False,
                }
                if not rec.display_type and rec.actual_cy_account:
                    create_vals['income_account_id'] = rec.actual_cy_account.id
                forecast_line = forecast_model.with_context(skip_budget_sync=True, skip_section_refresh=True).create(create_vals)
            else:
                write_vals = {
                    'sequence': rec.sequence,
                    'name': rec.name or rec.line_name,
                    'line_name': rec.line_name,
                    'partner_id': rec.partner_id.id or False,
                }
                if rec.display_type:
                    write_vals['display_type'] = rec.display_type
                elif rec.actual_cy_account:
                    write_vals['income_account_id'] = rec.actual_cy_account.id
                forecast_line.with_context(skip_budget_sync=True, skip_section_refresh=True).write(write_vals)
            rec.mis_id._load_forecast_budget_values()
            rec.mis_id.get_month_cyp()
            rec.mis_id.forecast_line._refresh_section_lines()

    def _repeat_budget_from(self, prefix, month_key):
        """Fill following empty/zero months with this amount until a non-zero cell."""
        if self.display_type:
            return
        order = (
            self.mis_id._budget_month_order()
            if self.mis_id and hasattr(self.mis_id, '_budget_month_order')
            else self._month_keys
        )
        if month_key not in order:
            return
        source_value = getattr(self, f'{prefix}_{month_key}') or 0.0
        if not source_value:
            return
        for target in order[order.index(month_key) + 1:]:
            current = getattr(self, f'{prefix}_{target}') or 0.0
            if current:
                break
            setattr(self, f'{prefix}_{target}', source_value)

    # Actual CY
    @api.onchange('budget_cy_jan')
    def _onchange_budget_cy_jan(self):
        self._repeat_budget_from('budget_cy', 'jan')

    @api.onchange('budget_cy_feb')
    def _onchange_budget_cy_feb(self):
        self._repeat_budget_from('budget_cy', 'feb')

    @api.onchange('budget_cy_mar')
    def _onchange_budget_cy_mar(self):
        self._repeat_budget_from('budget_cy', 'mar')

    @api.onchange('budget_cy_apr')
    def _onchange_budget_cy_apr(self):
        self._repeat_budget_from('budget_cy', 'apr')

    @api.onchange('budget_cy_may')
    def _onchange_budget_cy_may(self):
        self._repeat_budget_from('budget_cy', 'may')

    @api.onchange('budget_cy_jun')
    def _onchange_budget_cy_jun(self):
        self._repeat_budget_from('budget_cy', 'jun')

    @api.onchange('budget_cy_jul')
    def _onchange_budget_cy_jul(self):
        self._repeat_budget_from('budget_cy', 'jul')

    @api.onchange('budget_cy_aug')
    def _onchange_budget_cy_aug(self):
        self._repeat_budget_from('budget_cy', 'aug')

    @api.onchange('budget_cy_sep')
    def _onchange_budget_cy_sep(self):
        self._repeat_budget_from('budget_cy', 'sep')

    @api.onchange('budget_cy_oct')
    def _onchange_budget_cy_oct(self):
        self._repeat_budget_from('budget_cy', 'oct')

    @api.onchange('budget_cy_nov')
    def _onchange_budget_cy_nov(self):
        self._repeat_budget_from('budget_cy', 'nov')

    @api.onchange('budget_cy_dec')
    def _onchange_budget_cy_dec(self):
        self._repeat_budget_from('budget_cy', 'dec')

    @api.onchange('budget_ly_jan')
    def _onchange_budget_ly_jan(self):
        self._repeat_budget_from('budget_ly', 'jan')

    @api.onchange('budget_ly_feb')
    def _onchange_budget_ly_feb(self):
        self._repeat_budget_from('budget_ly', 'feb')

    @api.onchange('budget_ly_mar')
    def _onchange_budget_ly_mar(self):
        self._repeat_budget_from('budget_ly', 'mar')

    @api.onchange('budget_ly_apr')
    def _onchange_budget_ly_apr(self):
        self._repeat_budget_from('budget_ly', 'apr')

    @api.onchange('budget_ly_may')
    def _onchange_budget_ly_may(self):
        self._repeat_budget_from('budget_ly', 'may')

    @api.onchange('budget_ly_jun')
    def _onchange_budget_ly_jun(self):
        self._repeat_budget_from('budget_ly', 'jun')

    @api.onchange('budget_ly_jul')
    def _onchange_budget_ly_jul(self):
        self._repeat_budget_from('budget_ly', 'jul')

    @api.onchange('budget_ly_aug')
    def _onchange_budget_ly_aug(self):
        self._repeat_budget_from('budget_ly', 'aug')

    @api.onchange('budget_ly_sep')
    def _onchange_budget_ly_sep(self):
        self._repeat_budget_from('budget_ly', 'sep')

    @api.onchange('budget_ly_oct')
    def _onchange_budget_ly_oct(self):
        self._repeat_budget_from('budget_ly', 'oct')

    @api.onchange('budget_ly_nov')
    def _onchange_budget_ly_nov(self):
        self._repeat_budget_from('budget_ly', 'nov')

    @api.onchange('budget_ly_dec')
    def _onchange_budget_ly_dec(self):
        self._repeat_budget_from('budget_ly', 'dec')

    def _erp_resolve_cpt_contract(self):
        """L4 CPT Cont. Regi for this Forecast row (task → project)."""
        self.ensure_one()
        Contract = self.env['erp.service.contract']
        task = self.task_id
        if not task:
            return Contract
        if 'service_contract_id' in task._fields and task.service_contract_id:
            return task.service_contract_id
        if 'linked_cpt_ids' in task._fields and task.linked_cpt_ids:
            return task.linked_cpt_ids[:1]
        project = task.project_id
        if project and 'service_contract_id' in project._fields and project.service_contract_id:
            return project.service_contract_id
        return Contract

    def action_open_cpt_register(self):
        """Open L4 CPT Cont. Regi instead of Income Line form."""
        self.ensure_one()
        cpt = self._erp_resolve_cpt_contract()
        view = self.env.ref(
            'co_erp_tally.erp_service_contract_form_view',
            raise_if_not_found=False,
        )
        tree = self.env.ref(
            'co_erp_tally.erp_service_contract_register_tree_view',
            raise_if_not_found=False,
        )
        if cpt:
            return {
                'type': 'ir.actions.act_window',
                'name': _('L4 CPT Cont. Regi'),
                'res_model': 'erp.service.contract',
                'res_id': cpt.id,
                'view_mode': 'form',
                'views': [(view.id, 'form')] if view else [(False, 'form')],
                'target': 'new',
            }
        # No CPT on task: still show CPT register (not Income Line dialog)
        partner = self.partner_id
        if not partner and self.task_id:
            partner = self.task_id.partner_id or (
                self.task_id.project_id.partner_id if self.task_id.project_id else False
            )
        domain = [('customer_id', '=', partner.id)] if partner else []
        ctx = {
            'default_customer_id': partner.id if partner else False,
            'search_default_customer_id': partner.id if partner else False,
        }
        return {
            'type': 'ir.actions.act_window',
            'name': _('L4 CPT Cont. Regi'),
            'res_model': 'erp.service.contract',
            'view_mode': 'tree,form',
            'views': [
                (tree.id if tree else False, 'tree'),
                (view.id if view else False, 'form'),
            ],
            'domain': domain,
            'context': ctx,
            'target': 'new',
        }

    def get_formview_action(self, access_uid=None):
        """Forecast click/open → CPT form, not Income Line dialog."""
        return self.action_open_cpt_register()

    # @api.depends('mis_id.is_repeat_income')
    # @api.onchange('actual_ly_jan')
    # def action_on_change_actual_ly_jan(self):
    #     if self.mis_id.is_repeat_income:

