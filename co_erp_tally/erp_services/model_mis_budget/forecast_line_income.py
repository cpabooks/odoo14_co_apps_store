from odoo import api, fields, models


MONTH_KEYS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec']


class ForecastLineIncome(models.Model):
    _name = 'forecast.line.income'
    _description = 'Income Forecast Line'
    _order = 'sequence, id'

    mis_id = fields.Many2one('mis.budget', 'MIS', ondelete='cascade')
    sequence = fields.Integer('Sr.', default=10)
    display_type = fields.Selection([('line_section', 'Section')], default=False)
    section_name = fields.Char('Section')
    name = fields.Char('Description')
    income_account_id = fields.Many2one(
        'account.account',
        'Ledger Name',
        domain="[('deprecated', '=', False), ('internal_group', '=', 'income')]",
    )
    ledger_code = fields.Char('Ledger Code', related='income_account_id.code', readonly=True)
    line_name = fields.Char('Income Name')
    partner_id = fields.Many2one('res.partner', 'Partner')
    income_opening = fields.Float('Opening BLN', digits=(16, 0))
    income_cy = fields.Float('CM', digits=(16, 0))
    income_cm = fields.Float('CM', related='income_cy', readonly=False, digits=(16, 0))
    income_nm = fields.Float('NM', digits=(16, 0))
    income_cyp = fields.Float('PM', digits=(16, 0))
    income_pm = fields.Float('PM', related='income_cyp', readonly=False, digits=(16, 0))
    income_receipt = fields.Float('Variance', compute='_compute_receipt', store=True, digits=(16, 0))
    income_net_bln = fields.Float('Net Due', compute='_compute_net_bln', store=True, digits=(16, 0))
    income_allocation_ids = fields.One2many('forecast.line.allocation', 'income_line_id', string='Allocations')
    income_allocated_amount = fields.Float('Allocated', compute='_compute_allocation_totals', digits=(16, 0))
    income_pending_amount = fields.Float('Pending', compute='_compute_allocation_totals', digits=(16, 0))
    allocation_note = fields.Char('Note', compute='_compute_allocation_note')
    has_values = fields.Boolean('Has Values', compute='_compute_has_values', store=True)

    @api.depends('income_cy', 'income_cyp')
    def _compute_receipt(self):
        for rec in self:
            rec.income_receipt = rec.income_cy - rec.income_cyp

    @api.depends('income_cy', 'income_cyp', 'mis_id.forecast_line.sequence', 'mis_id.forecast_line.display_type', 'mis_id.forecast_line.income_net_bln')
    def _compute_net_bln(self):
        for rec in self:
            if rec.display_type == 'line_section':
                rec.income_net_bln = 0.0
            else:
                rec.income_net_bln = rec.income_cy - rec.income_cyp

    @api.depends(
        'income_net_bln',
        'income_allocation_ids.amount',
        'mis_id.forecast_line.sequence',
        'mis_id.forecast_line.display_type',
        'mis_id.forecast_line.income_pending_amount',
    )
    def _compute_allocation_totals(self):
        for rec in self:
            if rec.display_type == 'line_section':
                rec.income_allocated_amount = 0.0
                rec.income_pending_amount = 0.0
                continue
            allocated = sum(rec.income_allocation_ids.mapped('amount'))
            rec.income_allocated_amount = allocated
            rec.income_pending_amount = rec.income_net_bln - allocated

    @api.depends('income_allocation_ids.note')
    def _compute_allocation_note(self):
        for rec in self:
            if rec.display_type == 'line_section':
                rec.allocation_note = False
                continue
            notes = [note.strip() for note in rec.income_allocation_ids.mapped('note') if note and note.strip()]
            rec.allocation_note = '; '.join(notes) if notes else False

    @api.depends(
        'income_opening', 'income_cy', 'income_nm', 'income_cyp', 'income_net_bln',
        'income_allocated_amount', 'income_pending_amount'
    )
    def _compute_has_values(self):
        for rec in self:
            rec.has_values = any(
                abs(value) > 0.0001 for value in [
                    rec.income_opening,
                    rec.income_cy,
                    rec.income_nm,
                    rec.income_cyp,
                    rec.income_net_bln,
                    rec.income_allocated_amount,
                    rec.income_pending_amount,
                ]
            )

    @api.onchange('display_type')
    def _onchange_display_type(self):
        if self.display_type == 'line_section':
            self.income_account_id = False
            self.partner_id = False
            self.section_name = False

    @api.onchange('mis_id')
    def _onchange_mis_id(self):
        if self.mis_id and not self.display_type and not self.name and not self.line_name:
            previous_line = self.mis_id.forecast_line.filtered(
                lambda line: line.id != self.id and not line.display_type
            ).sorted('sequence')[-1:]
            if previous_line:
                self.name = previous_line.name or previous_line.line_name
                self.line_name = previous_line.line_name or previous_line.name
                self.income_account_id = previous_line.income_account_id
                self.partner_id = previous_line.partner_id

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        mis_id = values.get('mis_id') or self.env.context.get('default_mis_id')
        if mis_id and not values.get('display_type'):
            previous_line = self.search([
                ('mis_id', '=', mis_id),
                ('display_type', '=', False),
            ], order='sequence desc, id desc', limit=1)
            if previous_line:
                values.setdefault('mis_id', mis_id)
                values.setdefault('name', previous_line.name or previous_line.line_name)
                values.setdefault('line_name', previous_line.line_name or previous_line.name)
                values.setdefault('income_account_id', previous_line.income_account_id.id)
                values.setdefault('partner_id', previous_line.partner_id.id)
        return values

    @api.onchange('name')
    def _onchange_name(self):
        if self.name and self.line_name != self.name:
            self.line_name = self.name

    @api.onchange('line_name')
    def _onchange_line_name(self):
        if self.line_name and self.name != self.line_name:
            self.name = self.line_name

    @api.onchange('income_account_id')
    def _onchange_income_account_id(self):
        if self.income_account_id and not self.display_type:
            self.name = self.income_account_id.name
            self.line_name = self.income_account_id.name

    @api.model
    def action_search_income_ledgers(self):
        """Open income ledger picker (used by Add a line control on forecast table)."""
        mis = self.env['mis.budget'].browse(self.env.context.get('default_mis_id'))
        if not mis:
            return False
        return mis.action_open_forecast_income_ledger_wizard()

    def action_open_allocation(self):
        self.ensure_one()
        if self.display_type:
            return False
        return {
            'name': 'Allocate Income',
            'type': 'ir.actions.act_window',
            'res_model': 'forecast.allocation.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_mis_id': self.mis_id.id,
                'default_source_type': 'income',
                'default_income_line_id': self.id,
            },
        }

    @api.model
    def create(self, vals):
        if vals.get('display_type') == 'line_section':
            if vals.get('mis_id') and not vals.get('name') and not vals.get('line_name'):
                count = self.search_count([('mis_id', '=', vals['mis_id']), ('display_type', '=', 'line_section')]) + 1
                vals['name'] = 'SECT%s - ' % count
            vals.update({
                'income_account_id': False,
                'partner_id': False,
                'section_name': False,
            })
        elif vals.get('mis_id') and not vals.get('income_account_id'):
            previous_line = self.search([
                ('mis_id', '=', vals['mis_id']),
                ('display_type', '=', False),
            ], order='sequence desc, id desc', limit=1)
            if previous_line:
                vals.setdefault('income_account_id', previous_line.income_account_id.id)
                vals.setdefault('partner_id', previous_line.partner_id.id)
                vals.setdefault('line_name', previous_line.line_name)
                vals.setdefault('name', previous_line.name or previous_line.line_name)
        if vals.get('name') and not vals.get('line_name'):
            vals['line_name'] = vals['name']
        if vals.get('line_name') and not vals.get('name'):
            vals['name'] = vals['line_name']
        return super().create(vals)

    def write(self, vals):
        if vals.get('name') and not vals.get('line_name'):
            vals['line_name'] = vals['name']
        if vals.get('line_name') and not vals.get('name'):
            vals['name'] = vals['line_name']
        return super().write(vals)

    def unlink(self):
        mis_records = self.mapped('mis_id')
        mis_records.mapped('allocation_line_ids').unlink()
        self.mapped('income_allocation_ids').unlink()
        result = super().unlink()
        mis_records.mapped('forecast_line')._refresh_section_lines()
        return result

    def _refresh_section_lines(self):
        for mis in self.mapped('mis_id'):
            lines = mis.forecast_line.sorted('sequence')
            current_section = None
            current_members = self.env['forecast.line.income']

            for line in lines:
                if line.display_type == 'line_section':
                    if current_section:
                        current_section.with_context(skip_section_refresh=True, skip_budget_sync=True).write({
                            'income_cy': 0.0,
                            'income_nm': 0.0,
                            'income_cyp': 0.0,
                        })
                    current_section = line
                    current_members = self.env['forecast.line.income']
                    continue
                desired_section = current_section.line_name if current_section else False
                if line.section_name != desired_section:
                    line.with_context(skip_budget_sync=True, skip_section_refresh=True).write({'section_name': desired_section})
                if current_section:
                    current_members |= line
            if current_section:
                current_section.with_context(skip_section_refresh=True, skip_budget_sync=True).write({
                    'income_cy': 0.0,
                    'income_nm': 0.0,
                    'income_cyp': 0.0,
                })

    def _section_member_lines(self):
        self.ensure_one()
        if not self.display_type or not self.mis_id:
            return self.env['forecast.line.income']
        lines = self.mis_id.forecast_line.sorted('sequence')
        start_collecting = False
        members = self.env['forecast.line.income']
        for line in lines:
            if line == self:
                start_collecting = True
                continue
            if start_collecting and line.display_type == 'line_section':
                break
            if start_collecting and not line.display_type:
                members |= line
        return members

