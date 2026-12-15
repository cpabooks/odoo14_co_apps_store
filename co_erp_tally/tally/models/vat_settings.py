from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .vat_books_report import MONTH_LABELS, STAGGER_PERIODS, STAGGER_SELECTION


class VatReportSetting(models.Model):
    _name = 'vat.report.setting'
    _description = 'VAT Report Setting'
    _order = 'company_id'

    name = fields.Char(compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', required=True, ondelete='cascade')
    active = fields.Boolean(default=True)
    stagger_type = fields.Selection(STAGGER_SELECTION, required=True, default='stagger_1', string='VAT Stagger Type')
    stagger_definition = fields.Text(compute='_compute_stagger_definitions', readonly=True, string='Selected Stagger Definition')
    all_stagger_definitions = fields.Text(compute='_compute_stagger_definitions', readonly=True, string='All Stagger Definitions')

    _sql_constraints = [
        ('vat_report_setting_company_unique', 'unique(company_id)', 'Each company can have only one VAT setting.'),
    ]

    @api.depends('company_id', 'stagger_type')
    def _compute_name(self):
        label_map = dict(self._fields['stagger_type'].selection)
        company_ids = [rec.company_id.id for rec in self if rec.company_id]
        names = {}
        if company_ids:
            # SQL only: avoid ORM _read of res.company (schema-drift fields crash).
            self.env.cr.execute(
                'SELECT id, name FROM res_company WHERE id IN %s',
                [tuple(company_ids)],
            )
            names = dict(self.env.cr.fetchall())
        for rec in self:
            company_name = names.get(rec.company_id.id, '') if rec.company_id else ''
            rec.name = '%s - %s' % (company_name, label_map.get(rec.stagger_type, rec.stagger_type))

    @api.depends('stagger_type')
    def _compute_stagger_definitions(self):
        label_map = dict(self._fields['stagger_type'].selection)
        common_definitions = []
        for stagger_key, stagger_label in STAGGER_SELECTION:
            common_definitions.append('%s\n%s' % (
                stagger_label,
                '\n'.join(self._get_stagger_definition_lines(stagger_key)),
            ))
        common_text = '\n\n'.join(common_definitions)
        for rec in self:
            rec.stagger_definition = '%s\n%s' % (
                label_map.get(rec.stagger_type, rec.stagger_type),
                '\n'.join(rec._get_stagger_definition_lines(rec.stagger_type)),
            )
            rec.all_stagger_definitions = common_text

    def _get_stagger_definition_lines(self, stagger_type):
        lines = []
        for quarter in range(1, 5):
            start_offset, start_month, end_offset, end_month = STAGGER_PERIODS[stagger_type][quarter]
            months = []
            current_month = start_month
            current_offset = start_offset
            while True:
                label = MONTH_LABELS[current_month]
                if current_offset:
                    label = '%s (next year)' % label
                months.append(label)
                if current_month == end_month and current_offset == end_offset:
                    break
                current_month += 1
                if current_month > 12:
                    current_month = 1
                    current_offset += 1
            lines.append('Q%s: %s' % (quarter, ', '.join(months)))
        return lines

    @api.constrains('company_id')
    def _check_company_id(self):
        for rec in self:
            if not rec.company_id:
                raise ValidationError('Company is required.')

    @api.model
    def ensure_default_settings(self):
        settings_model = self.sudo().with_context(active_test=False, skip_vat_tree_rebuild=True)
        existing = {}
        for rec in settings_model.search([], order='id'):
            if rec.company_id and rec.company_id.id not in existing:
                existing[rec.company_id.id] = rec
        create_vals = []
        self.env.cr.execute('SELECT id FROM res_company ORDER BY id')
        for (company_id,) in self.env.cr.fetchall():
            if company_id not in existing and not settings_model.search_count([('company_id', '=', company_id)]):
                create_vals.append({
                    'company_id': company_id,
                    'active': True,
                    'stagger_type': 'stagger_1',
                })
        if create_vals:
            settings_model.with_context(skip_vat_report_sync=True).create(create_vals)

    def _sync_vat_report_structures(self):
        if self.env.context.get('skip_vat_tree_rebuild') or self.env.context.get('skip_vat_report_sync'):
            return
        ctx = dict(self.env.context, skip_vat_report_sync=True, skip_fta_sync=True)
        self.env['vat.report.books.node'].with_context(ctx).sudo()._rebuild_tree()
        self.env['vat.report.review.node'].with_context(ctx).sudo()._rebuild_tree()

    def action_load_data_format_for_fta(self):
        self.ensure_one()
        return self.env['vat.report.fta.node'].sudo().action_load_data_format_for_fta()

    def action_reset_stagger_for_fta(self):
        self.ensure_one()
        return self.env['vat.report.fta.node'].sudo().action_reset_stagger()

    def action_apply_stagger_to_all_companies(self):
        self.ensure_one()
        self.sudo().ensure_default_settings()
        all_settings = self.sudo().search([])
        all_settings.write({'stagger_type': self.stagger_type, 'active': self.active})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': 'VAT Settings Updated',
                'message': 'Applied %s to all companies.' % dict(self._fields['stagger_type'].selection).get(
                    self.stagger_type, self.stagger_type
                ),
                'sticky': False,
                'type': 'success',
            },
        }

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get('skip_vat_report_sync'):
            records._sync_vat_report_structures()
        return records

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get('skip_vat_report_sync') and {'stagger_type', 'active', 'company_id'} & set(vals):
            self._sync_vat_report_structures()
        return res

    def unlink(self):
        res = super().unlink()
        if not self.env.context.get('skip_vat_report_sync'):
            self._sync_vat_report_structures()
        return res
