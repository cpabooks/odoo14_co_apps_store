import calendar
import logging
import re
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.addons.co_erp_tally.tally.hooks import ensure_vat_report_detail_company_columns
from odoo.tools.sql import column_exists


_logger = logging.getLogger(__name__)


BOOKS_MOVE_TYPES = (
    'out_invoice',
    'out_refund',
    'out_receipt',
    'in_invoice',
    'in_refund',
    'in_receipt',
)

STAGGER_SELECTION = [
    ('stagger_1', 'Stagger 1'),
    ('stagger_2', 'Stagger 2'),
    ('stagger_3', 'Stagger 3'),
]

STAGGER_PERIODS = {
    'stagger_1': {
        1: (0, 1, 0, 3),
        2: (0, 4, 0, 6),
        3: (0, 7, 0, 9),
        4: (0, 10, 0, 12),
    },
    'stagger_2': {
        1: (0, 2, 0, 4),
        2: (0, 5, 0, 7),
        3: (0, 8, 0, 10),
        4: (0, 11, 1, 1),
    },
    'stagger_3': {
        1: (0, 3, 0, 5),
        2: (0, 6, 0, 8),
        3: (0, 9, 0, 11),
        4: (0, 12, 1, 2),
    },
}

MONTH_LABELS = {
    1: 'Jan',
    2: 'Feb',
    3: 'Mar',
    4: 'Apr',
    5: 'May',
    6: 'Jun',
    7: 'Jul',
    8: 'Aug',
    9: 'Sep',
    10: 'Oct',
    11: 'Nov',
    12: 'Dec',
}

VAT_MATCH_RATE = 0.05
VAT_MATCH_TOLERANCE = 0.10
VAT_TREE_DIRTY_PARAM = 'co_erp_tally.vat_tree_dirty'


def _last_day_of_month(year, month):
    return calendar.monthrange(year, month)[1]


class VatReportPeriodMixin(models.AbstractModel):
    _name = 'vat.report.period.mixin'
    _description = 'VAT Report Period Helper'

    def _get_period_dates(self, cycle_year, quarter, stagger_type):
        stagger_type = stagger_type or 'stagger_1'
        start_offset, start_month, end_offset, end_month = STAGGER_PERIODS[stagger_type][quarter]
        start_year = cycle_year + start_offset
        end_year = cycle_year + end_offset
        return (
            date(start_year, start_month, 1),
            date(end_year, end_month, _last_day_of_month(end_year, end_month)),
        )

    def _get_period_quarters(self, cycle_year, stagger_type):
        return [
            (quarter, *self._get_period_dates(cycle_year, quarter, stagger_type))
            for quarter in range(1, 5)
        ]

    def _format_stagger_quarter_definition(self, stagger_type, quarter):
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
        return 'Q%s: %s' % (quarter, ', '.join(months))

    def _get_stagger_definition_lines(self, stagger_type):
        return [
            self._format_stagger_quarter_definition(stagger_type, quarter)
            for quarter in range(1, 5)
        ]

    def _get_stagger_definition_text(self, stagger_type):
        label_map = dict(STAGGER_SELECTION)
        return '%s\n%s' % (
            label_map.get(stagger_type, stagger_type),
            '\n'.join(self._get_stagger_definition_lines(stagger_type)),
        )

    def _get_year_bounds(self):
        current_year = fields.Date.today().year
        years = {current_year}

        self.env.cr.execute(
            """
            SELECT DISTINCT EXTRACT(YEAR FROM date)::int
            FROM account_move
            WHERE state = 'posted'
              AND move_type IN %s
            """,
            [BOOKS_MOVE_TYPES],
        )
        years.update(row[0] for row in self.env.cr.fetchall() if row and row[0])

        for summary in self.env['vat.summary.year'].sudo().search([]):
            match = re.search(r'(\d{4})', summary.name or '')
            if match:
                years.add(int(match.group(1)))

        return range(min(years), max(years) + 1)

    def _company_display_name(self, company):
        if not company:
            return ''
        self.env.cr.execute('SELECT name FROM res_company WHERE id = %s', [company.id])
        row = self.env.cr.fetchone()
        return row[0] if row else ''

    def _get_company_settings(self):
        self.env['vat.report.setting'].sudo().with_context(
            skip_vat_tree_rebuild=True,
        ).ensure_default_settings()
        companies = self.env['res.company'].sudo().search([], order='id')
        settings_by_company = {
            setting.company_id.id: setting
            for setting in self.env['vat.report.setting'].sudo().search([])
            if setting.company_id
        }
        result = []
        for company in companies:
            setting = settings_by_company.get(company.id)
            if setting and not setting.active:
                continue
            result.append({
                'company': company,
                'stagger_type': setting.stagger_type if setting else 'stagger_1',
            })
        return result

    def _make_node_vals(
        self,
        *,
        name,
        level_type,
        sequence,
        sales=0.0,
        sale_tax=0.0,
        purchase=0.0,
        purchase_tax=0.0,
        company=False,
        year=False,
        quarter=False,
        date_start=False,
        date_end=False,
        parent=False,
        source_report=False,
        source_year=False,
        stagger_type=False,
    ):
        return {
            'name': name,
            'level_type': level_type,
            'sequence': sequence,
            'sales': sales,
            'sale_tax': sale_tax,
            'purchase': purchase,
            'purchase_tax': purchase_tax,
            'company_id': company.id if company else False,
            'year': year or 0,
            'quarter': quarter or 0,
            'date_start': date_start,
            'date_end': date_end,
            'parent_id': parent.id if parent else False,
            'source_report_id': source_report.id if source_report else False,
            'source_year_id': source_year.id if source_year else False,
            'stagger_type': stagger_type or 'stagger_1',
        }


class VatReportNodeMixin(models.AbstractModel):
    _name = 'vat.report.node.mixin'
    _description = 'VAT Report Node Mixin'

    name = fields.Char(required=True)
    level_type = fields.Selection([
        ('all_years', 'All Years'),
        ('year', 'Year'),
        ('year_summary', 'Year Summary'),
        ('quarter', 'Quarter'),
        ('company', 'Company'),
    ], required=True, index=True)
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one('res.company', string='Company', index=True)
    year = fields.Integer(string='Year', index=True)
    quarter = fields.Integer(string='Quarter', index=True)
    date_start = fields.Date(string='Start Date')
    date_end = fields.Date(string='End Date')
    stagger_type = fields.Selection(STAGGER_SELECTION, string='VAT Stagger Type', default='stagger_1')
    sales = fields.Float(string='Sales')
    sale_tax = fields.Float(string='Sales Tax')
    purchase = fields.Float(string='Purchase')
    purchase_tax = fields.Float(string='Purchase Tax')
    net_vat_position = fields.Float(string='Net VAT Position', compute='_compute_net_vat', store=True)
    source_report_id = fields.Many2one('vat.summary.report', string='FTA Source Report')
    source_year_id = fields.Many2one('vat.summary.year', string='FTA Source Year')

    _parent_name = 'parent_id'
    _parent_store = True
    _order = 'sequence, id'

    @api.depends('sale_tax', 'purchase_tax')
    def _compute_net_vat(self):
        for rec in self:
            rec.net_vat_position = rec.sale_tax - rec.purchase_tax

    def _table_exists(self, table_name):
        self.env.cr.execute('SELECT to_regclass(%s)', [table_name])
        result = self.env.cr.fetchone()
        return bool(result and result[0])

    def _storage_tables_ready(self, *table_names):
        missing_tables = [table_name for table_name in table_names if not self._table_exists(table_name)]
        if missing_tables:
            _logger.warning(
                'Skipping VAT report rebuild for %s because required tables are missing: %s',
                self._name,
                ', '.join(missing_tables),
            )
            return False
        return True

    @api.onchange('sales', 'purchase')
    def _onchange_fta_amounts(self):
        for rec in self:
            rec.sale_tax = round((rec.sales or 0.0) * VAT_MATCH_RATE, 2)
            rec.purchase_tax = round((rec.purchase or 0.0) * VAT_MATCH_RATE, 2)
            rec.net_vat_position = rec.sale_tax - rec.purchase_tax

    def _vat_report_company_ids(self):
        """Companies selected in the switcher (multi-company / intercompany)."""
        company_ids = list(self.env.companies.ids)
        if not company_ids and self.env.company:
            company_ids = [self.env.company.id]
        return company_ids

    def _vat_report_open_domain(self):
        return [
            ('level_type', '=', 'all_years'),
            ('company_id', 'in', self._vat_report_company_ids()),
        ]

    def _mark_vat_report_trees_dirty(self):
        """Invoice Confirm must not rebuild VAT trees; mark stale for next report open."""
        if self.env.context.get('skip_vat_report_sync') or self.env.context.get('skip_vat_tree_rebuild'):
            return
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(VAT_TREE_DIRTY_PARAM) != '1':
            icp.set_param(VAT_TREE_DIRTY_PARAM, '1')

    def _flush_dirty_vat_report_trees(self):
        if self.env.context.get('skip_vat_tree_rebuild'):
            return False
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(VAT_TREE_DIRTY_PARAM) != '1':
            return False
        ctx = dict(
            self.env.context,
            skip_vat_report_sync=True,
            skip_fta_sync=True,
            skip_vat_tree_rebuild=True,
        )
        self.env['vat.report.books.node'].with_context(ctx).sudo()._rebuild_tree()
        self.env['vat.report.review.node'].with_context(ctx).sudo()._rebuild_tree()
        self.env['vat.report.fta.node'].with_context(ctx).sudo()._rebuild_tree()
        icp.set_param(VAT_TREE_DIRTY_PARAM, '0')
        return True

    def _tree_needs_rebuild(self):
        sudo_self = self.sudo().with_context(active_test=False)
        if not sudo_self.search_count([]):
            return True

        root_domain = [('level_type', '=', 'all_years'), ('parent_id', '=', False)]
        root_nodes = sudo_self.search(root_domain, order='id')
        if not root_nodes:
            return True

        # Legacy consolidated tree used a single company-less root that rolled up
        # every company — rebuild into one root per company.
        if any(not root.company_id for root in root_nodes):
            return True

        expected_companies = {
            company_info['company'].id
            for company_info in self._get_company_settings()
        }
        root_companies = set(root_nodes.mapped('company_id').ids)
        if expected_companies and root_companies != expected_companies:
            return True

        root_label = self._root_label()
        if any(root.name != root_label for root in root_nodes):
            return True

        invalid_top_level = sudo_self.search_count([
            ('parent_id', '=', False),
            ('level_type', '!=', 'all_years'),
        ])
        return bool(invalid_top_level)

    def _ensure_tree_ready(self):
        if self._flush_dirty_vat_report_trees():
            return
        if self._tree_needs_rebuild():
            self.sudo()._rebuild_tree()


class VatReportMoveDetailMixin(models.AbstractModel):
    _name = 'vat.report.move.detail.mixin'
    _description = 'VAT Report Move Detail Mixin'

    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    move_id = fields.Many2one('account.move', string='Voucher / Journal Entry')
    move_date = fields.Date(string='Date')
    partner_id = fields.Many2one('res.partner', string='Partner')
    move_type = fields.Selection(selection=[
        ('entry', 'Journal Entry'),
        ('out_invoice', 'Customer Invoice'),
        ('out_refund', 'Customer Credit Note'),
        ('in_invoice', 'Vendor Bill'),
        ('in_refund', 'Vendor Credit Note'),
        ('out_receipt', 'Sales Receipt'),
        ('in_receipt', 'Purchase Receipt'),
    ], string='Move Type')
    sales = fields.Float(string='Sales')
    sale_tax = fields.Float(string='Sales Tax')
    purchase = fields.Float(string='Purchase')
    purchase_tax = fields.Float(string='Purchase Tax')
    net_vat_position = fields.Float(string='Net VAT Position', compute='_compute_net_vat', store=True)

    def _auto_init(self):
        if self._auto:
            ensure_vat_report_detail_company_columns(self.env.cr)
        return super()._auto_init()

    def _register_hook(self):
        super()._register_hook()
        if (
            self._auto
            and 'company_id' in self._fields
            and not column_exists(self.env.cr, self._table, 'company_id')
        ):
            ensure_vat_report_detail_company_columns(self.env.cr)

    @api.depends('sale_tax', 'purchase_tax')
    def _compute_net_vat(self):
        for rec in self:
            rec.net_vat_position = rec.sale_tax - rec.purchase_tax

    def action_open_move(self):
        self.ensure_one()
        if not self.move_id:
            return False
        return {
            'name': _('Voucher / Journal Entry'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': self.move_id.id,
            'target': 'current',
            'context': {
                'allowed_company_ids': [self.move_id.company_id.id],
            },
        }


class VatReportMoveNodeMixin(models.AbstractModel):
    _name = 'vat.report.move.node.mixin'
    _description = 'VAT Report Move Node Mixin'
    _inherit = ['vat.report.node.mixin', 'vat.report.period.mixin']

    def _get_detail_move_ids(self):
        self.ensure_one()
        node_ids = self.search([('id', 'child_of', self.id)]).ids
        detail_model = self.env[self._detail_model_name()].sudo()
        return detail_model.search([('node_id', 'in', node_ids)]).mapped('move_id').ids

    def _get_detail_node_ids(self):
        self.ensure_one()
        return self.search([('id', 'child_of', self.id)]).ids

    def _open_move_action(self, name, move_ids):
        move_ids = list(set(move_ids))
        company_ids = self.env['account.move'].sudo().browse(move_ids).mapped('company_id').ids
        return {
            'name': name,
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'tree,form',
            'target': 'current',
            'domain': [('id', 'in', move_ids)],
            'context': {
                'allowed_company_ids': company_ids,
            },
        }

    def action_view_sales_moves(self):
        self.ensure_one()
        node_ids = self._get_detail_node_ids()
        move_ids = self.env[self._detail_model_name()].sudo().search([
            ('node_id', 'in', node_ids),
            ('move_type', 'in', ('out_invoice', 'out_refund', 'out_receipt')),
        ]).mapped('move_id').ids
        return self._open_move_action(_('VAT Sales Entries'), move_ids)

    def action_view_purchase_moves(self):
        self.ensure_one()
        node_ids = self._get_detail_node_ids()
        move_ids = self.env[self._detail_model_name()].sudo().search([
            ('node_id', 'in', node_ids),
            ('move_type', 'in', ('in_invoice', 'in_refund', 'in_receipt')),
        ]).mapped('move_id').ids
        return self._open_move_action(_('VAT Purchase Entries'), move_ids)

    def action_view_vat_moves(self):
        self.ensure_one()
        return self._open_move_action(_('VAT Entries'), self._get_detail_move_ids())

    def action_open_detail_lines(self):
        self.ensure_one()
        node_ids = self._get_detail_node_ids()
        return {
            'name': _('VAT Detail Lines'),
            'type': 'ir.actions.act_window',
            'res_model': self._detail_model_name(),
            'view_mode': 'tree',
            'target': 'current',
            'domain': [('node_id', 'in', node_ids)],
        }

    def _get_move_totals(self, move):
        sales = sale_tax = purchase = purchase_tax = 0.0
        if move.move_type in ('out_invoice', 'out_receipt'):
            sales = move.amount_untaxed
            sale_tax = move.amount_tax
        elif move.move_type == 'out_refund':
            sales = -move.amount_untaxed
            sale_tax = -move.amount_tax
        elif move.move_type in ('in_invoice', 'in_receipt'):
            purchase = move.amount_untaxed
            purchase_tax = move.amount_tax
        elif move.move_type == 'in_refund':
            purchase = -move.amount_untaxed
            purchase_tax = -move.amount_tax
        return {
            'sales': sales,
            'sale_tax': sale_tax,
            'purchase': purchase,
            'purchase_tax': purchase_tax,
        }

    def _get_review_reason(self, move_totals):
        base_amount = abs(move_totals['sales']) or abs(move_totals['purchase'])
        tax_amount = abs(move_totals['sale_tax']) or abs(move_totals['purchase_tax'])
        if not base_amount:
            return _('No sales or purchase base found')
        if not tax_amount:
            return _('Tax missing on posted entry')
        expected_tax = round(base_amount * VAT_MATCH_RATE, 2)
        difference = abs(tax_amount - expected_tax)
        if difference > VAT_MATCH_TOLERANCE:
            return _('Tax does not match 5%% VAT')
        return False

    def _classify_move(self, move):
        move_totals = self._get_move_totals(move)
        reason = self._get_review_reason(move_totals)
        bucket = 'review' if reason else 'books'
        return bucket, move_totals, reason

    def _prepare_move_detail_vals(self, node_id, sequence, move, move_totals, review_reason=False):
        vals = {
            'node_id': node_id,
            'sequence': sequence,
            'name': move.name or move.ref or _('Entry %s') % move.id,
            'move_id': move.id,
            'move_date': move.date,
            'partner_id': move.partner_id.id,
            'move_type': move.move_type,
            'sales': move_totals['sales'],
            'sale_tax': move_totals['sale_tax'],
            'purchase': move_totals['purchase'],
            'purchase_tax': move_totals['purchase_tax'],
        }
        if 'review_reason' in self.env[self._detail_model_name()]._fields:
            vals['review_reason'] = review_reason or False
        return vals

    def _collect_bucket_data(self, company, date_start, date_end, bucket_name):
        totals = {
            'sales': 0.0,
            'sale_tax': 0.0,
            'purchase': 0.0,
            'purchase_tax': 0.0,
        }
        details = []
        moves = self.env['account.move'].sudo().search(
            [
                ('company_id', '=', company.id),
                ('state', '=', 'posted'),
                ('move_type', 'in', BOOKS_MOVE_TYPES),
                ('date', '>=', date_start),
                ('date', '<=', date_end),
            ],
            order='date, id',
        )
        sequence = 1
        for move in moves:
            move_bucket, move_totals, review_reason = self._classify_move(move)
            if move_bucket != bucket_name:
                continue
            totals['sales'] += move_totals['sales']
            totals['sale_tax'] += move_totals['sale_tax']
            totals['purchase'] += move_totals['purchase']
            totals['purchase_tax'] += move_totals['purchase_tax']
            details.append((sequence, move, move_totals, review_reason))
            sequence += 1
        return totals, details

    def _detail_model_name(self):
        raise NotImplementedError()

    def _root_label(self):
        raise NotImplementedError()

    def _year_summary_label(self, year):
        raise NotImplementedError()

    def _bucket_name(self):
        raise NotImplementedError()

    def _purge_tree_storage(self):
        detail_model = self.env[self._detail_model_name()].sudo()
        if not self._storage_tables_ready(self._table, detail_model._table):
            return False
        self.env.cr.execute('DELETE FROM "%s"' % detail_model._table)
        self.env.cr.execute('DELETE FROM "%s"' % self._table)
        detail_model.invalidate_cache()
        self.invalidate_cache()
        return True

    def _build_company_move_tree(self, company, stagger_type, company_items):
        """Build one All-Years tree scoped to a single company (intercompany-safe)."""
        if not company_items:
            self.create(self._make_node_vals(
                name=self._root_label(),
                level_type='all_years',
                sequence=1,
                company=company,
                stagger_type=stagger_type,
            ))
            return

        root = self.create(self._make_node_vals(
            name=self._root_label(),
            level_type='all_years',
            sequence=1,
            company=company,
            stagger_type=stagger_type,
            sales=sum(item['sales'] for item in company_items),
            sale_tax=sum(item['sale_tax'] for item in company_items),
            purchase=sum(item['purchase'] for item in company_items),
            purchase_tax=sum(item['purchase_tax'] for item in company_items),
        ))

        for year_index, year in enumerate(sorted({item['year'] for item in company_items}), start=1):
            year_items = [item for item in company_items if item['year'] == year]
            year_node = self.create(self._make_node_vals(
                name=str(year),
                level_type='year',
                sequence=year_index * 100,
                company=company,
                year=year,
                date_start=min(item['date_start'] for item in year_items),
                date_end=max(item['date_end'] for item in year_items),
                parent=root,
                stagger_type=stagger_type,
                sales=sum(item['sales'] for item in year_items),
                sale_tax=sum(item['sale_tax'] for item in year_items),
                purchase=sum(item['purchase'] for item in year_items),
                purchase_tax=sum(item['purchase_tax'] for item in year_items),
            ))
            summary_node = self.create(self._make_node_vals(
                name=self._year_summary_label(year),
                level_type='year_summary',
                sequence=year_index * 100 + 10,
                company=company,
                year=year,
                date_start=year_node.date_start,
                date_end=year_node.date_end,
                parent=year_node,
                stagger_type=stagger_type,
                sales=year_node.sales,
                sale_tax=year_node.sale_tax,
                purchase=year_node.purchase,
                purchase_tax=year_node.purchase_tax,
            ))
            for quarter in range(1, 5):
                quarter_items = [item for item in year_items if item['quarter'] == quarter]
                if not quarter_items:
                    continue
                for company_item in quarter_items:
                    quarter_node = self.create(self._make_node_vals(
                        name=_('VAT Summary Q%s/%s') % (quarter, year),
                        level_type='quarter',
                        sequence=year_index * 100 + 10 + quarter,
                        company=company,
                        year=year,
                        quarter=quarter,
                        date_start=company_item['date_start'],
                        date_end=company_item['date_end'],
                        parent=summary_node,
                        stagger_type=stagger_type,
                        sales=company_item['sales'],
                        sale_tax=company_item['sale_tax'],
                        purchase=company_item['purchase'],
                        purchase_tax=company_item['purchase_tax'],
                    ))
                    company_node = self.create(self._make_node_vals(
                        name=self._company_display_name(company),
                        level_type='company',
                        sequence=quarter * 100 + company.id,
                        company=company,
                        year=year,
                        quarter=quarter,
                        date_start=company_item['date_start'],
                        date_end=company_item['date_end'],
                        parent=quarter_node,
                        stagger_type=company_item['stagger_type'],
                        sales=company_item['sales'],
                        sale_tax=company_item['sale_tax'],
                        purchase=company_item['purchase'],
                        purchase_tax=company_item['purchase_tax'],
                    ))
                    detail_vals = [
                        self._prepare_move_detail_vals(company_node.id, sequence, move, move_totals, review_reason)
                        for sequence, move, move_totals, review_reason in company_item['details']
                    ]
                    if detail_vals:
                        self.env[self._detail_model_name()].sudo().create(detail_vals)

    def _build_move_tree(self):
        self = self.sudo()
        if not self._purge_tree_storage():
            return

        items_by_company = {}
        bucket_name = self._bucket_name()
        for year in self._get_year_bounds():
            for company_info in self._get_company_settings():
                company = company_info['company']
                stagger_type = company_info['stagger_type']
                for quarter in range(1, 5):
                    date_start, date_end = self._get_period_dates(year, quarter, stagger_type)
                    totals, details = self._collect_bucket_data(company, date_start, date_end, bucket_name)
                    if not details:
                        continue
                    items_by_company.setdefault(company.id, {
                        'company': company,
                        'stagger_type': stagger_type,
                        'items': [],
                    })['items'].append({
                        'company': company,
                        'stagger_type': stagger_type,
                        'year': year,
                        'quarter': quarter,
                        'date_start': date_start,
                        'date_end': date_end,
                        'details': details,
                        **totals,
                    })

        company_settings = self._get_company_settings()
        if not company_settings:
            return

        for company_info in company_settings:
            company = company_info['company']
            packed = items_by_company.get(company.id) or {
                'company': company,
                'stagger_type': company_info['stagger_type'],
                'items': [],
            }
            self._build_company_move_tree(
                packed['company'],
                packed['stagger_type'],
                packed['items'],
            )


class VatReportBooksNode(models.Model):
    _name = 'vat.report.books.node'
    _description = 'VAT Reports - Books'
    _inherit = 'vat.report.move.node.mixin'

    parent_id = fields.Many2one('vat.report.books.node', string='Parent', index=True, ondelete='cascade')
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('vat.report.books.node', 'parent_id', string='Children')
    detail_ids = fields.One2many('vat.report.books.detail', 'node_id', string='Detail Lines')

    def _detail_model_name(self):
        return 'vat.report.books.detail'

    def _root_label(self):
        return _('All Years Summary - Books')

    def _year_summary_label(self, year):
        return _('VAT Summary %s - Books') % year

    def _bucket_name(self):
        return 'books'

    def _rebuild_tree(self):
        self._build_move_tree()

    def action_open_stagger_settings(self):
        self.ensure_one()
        self.env['vat.report.setting'].sudo().ensure_default_settings()
        action = self.env.ref('co_erp_tally.action_vat_report_setting').read()[0]
        if self.company_id:
            action['domain'] = [('company_id', '=', self.company_id.id)]
            action['context'] = {
                'default_company_id': self.company_id.id,
                'allowed_company_ids': [self.company_id.id],
            }
        return action

    @api.model
    def action_open_report(self):
        self._ensure_tree_ready()
        action = self.env.ref('co_erp_tally.action_vat_summary_books_year').read()[0]
        action['domain'] = self._vat_report_open_domain()
        return action


class VatReportBooksDetail(models.Model):
    _name = 'vat.report.books.detail'
    _description = 'VAT Reports - Books Detail'
    _inherit = 'vat.report.move.detail.mixin'
    _order = 'sequence, id'

    node_id = fields.Many2one('vat.report.books.node', required=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='node_id.company_id',
        store=True,
        index=True,
    )


class VatReportReviewNode(models.Model):
    _name = 'vat.report.review.node'
    _description = 'VAT Reports - Review'
    _inherit = 'vat.report.move.node.mixin'

    parent_id = fields.Many2one('vat.report.review.node', string='Parent', index=True, ondelete='cascade')
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('vat.report.review.node', 'parent_id', string='Children')
    detail_ids = fields.One2many('vat.report.review.detail', 'node_id', string='Detail Lines')

    def _detail_model_name(self):
        return 'vat.report.review.detail'

    def _root_label(self):
        return _('All Years Summary - Review')

    def _year_summary_label(self, year):
        return _('VAT Summary %s - Review') % year

    def _bucket_name(self):
        return 'review'

    def _rebuild_tree(self):
        self._build_move_tree()

    @api.model
    def action_open_report(self):
        self._ensure_tree_ready()
        action = self.env.ref('co_erp_tally.action_vat_summary_review_year').read()[0]
        action['domain'] = self._vat_report_open_domain()
        return action


class VatReportReviewDetail(models.Model):
    _name = 'vat.report.review.detail'
    _description = 'VAT Reports - Review Detail'
    _inherit = 'vat.report.move.detail.mixin'
    _order = 'sequence, id'

    node_id = fields.Many2one('vat.report.review.node', required=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company',
        string='Company',
        related='node_id.company_id',
        store=True,
        index=True,
    )
    review_reason = fields.Char(string='Review Reason')


class VatReportFtaNode(models.Model):
    _name = 'vat.report.fta.node'
    _description = 'VAT Reports - FTA'
    _inherit = ['vat.report.node.mixin', 'vat.report.period.mixin']

    FTA_START_YEAR = 2018

    parent_id = fields.Many2one('vat.report.fta.node', string='Parent', index=True, ondelete='cascade')
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('vat.report.fta.node', 'parent_id', string='Children')
    detail_ids = fields.One2many('vat.report.fta.detail', 'node_id', string='Detail Lines')
    fta_in_dialog = fields.Boolean(compute='_compute_fta_in_dialog')

    def _compute_fta_in_dialog(self):
        in_dialog = bool(self.env.context.get('fta_dialog'))
        for rec in self:
            rec.fta_in_dialog = in_dialog

    def action_fta_dialog_save(self):
        """Footer Save of the edit popup: the form saves first, then close."""
        return {'type': 'ir.actions.act_window_close'}

    def _root_label(self):
        return _('All Years Summary - FTA')

    def _quarter_label(self, quarter, year):
        return 'VAT Summary Q%s/%s' % (quarter, year)

    def _year_label(self, year):
        return 'VAT Summary %s' % year

    def action_open_detail_lines(self):
        self.ensure_one()
        return {
            'name': _('FTA Detail Lines'),
            'type': 'ir.actions.act_window',
            'res_model': 'vat.report.fta.detail',
            'view_mode': 'tree',
            'target': 'current',
            'domain': [('node_id', '=', self.id)],
        }

    def action_edit_fta_entries(self):
        self.ensure_one()
        return {
            'name': self.name,
            'type': 'ir.actions.act_window',
            'res_model': 'vat.report.fta.node',
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'current',
            'context': {
                'form_view_initial_mode': 'edit',
            },
        }

    def action_open_manual_entries(self):
        self.ensure_one()
        self.with_context(skip_fta_sync=True)._ensure_fta_source_data()
        company_ids = self._get_company_settings()
        allowed_company_ids = [company_info['company'].id for company_info in company_ids]
        year_action = self.env.ref('co_erp_tally.action_vat_summary_year_source').read()[0]
        year_action['context'] = {
            'default_company_id': self.company_id.id or self.env.company.id,
            'allowed_company_ids': allowed_company_ids,
        }
        report_action = self.env.ref('co_erp_tally.action_vat_summary_report').read()[0]
        report_action['context'] = dict(year_action['context'])

        if self.source_report_id:
            report_action.update({
                'view_mode': 'form',
                'res_id': self.source_report_id.id,
            })
            return report_action
        if self.source_year_id:
            year_action.update({
                'view_mode': 'form',
                'res_id': self.source_year_id.id,
            })
            return year_action
        if self.year and self.quarter:
            report_action['domain'] = [('name', '=ilike', self._quarter_label(self.quarter, self.year))]
            return report_action
        if self.year:
            year_action['domain'] = [('name', '=ilike', self._year_label(self.year))]
        return year_action

    def action_open_source_summary(self):
        self.ensure_one()
        if self.source_report_id:
            return {
                'name': _('VAT Summary Detail - FTA'),
                'type': 'ir.actions.act_window',
                'res_model': 'vat.summary.report',
                'view_mode': 'form',
                'res_id': self.source_report_id.id,
                'target': 'current',
                'context': {
                    'default_company_id': self.company_id.id or self.env.company.id,
                    'allowed_company_ids': [self.company_id.id] if self.company_id else self.env.user.company_ids.ids,
                },
            }
        if self.source_year_id:
            return {
                'name': _('VAT Summary Report - FTA'),
                'type': 'ir.actions.act_window',
                'res_model': 'vat.summary.year',
                'view_mode': 'form',
                'res_id': self.source_year_id.id,
                'target': 'current',
                'context': {
                    'default_company_id': self.source_year_id.company_id.id,
                    'allowed_company_ids': [self.source_year_id.company_id.id],
                },
            }
        return False

    def action_reset_stagger(self):
        self.sudo()._rebuild_tree()
        return self.action_open_report()

    def action_load_data_format_for_fta(self):
        self.sudo()._ensure_tree_ready()
        return self.action_open_report()

    def _fta_amount_fields(self):
        return ('sales', 'sale_tax', 'purchase', 'purchase_tax')

    def _get_fta_stagger_type(self):
        self.env['vat.report.setting'].sudo().ensure_default_settings()
        setting = self.env['vat.report.setting'].sudo().search([
            ('company_id', '=', self.env.company.id),
            ('active', '=', True),
        ], limit=1)
        if not setting:
            setting = self.env['vat.report.setting'].sudo().search([('active', '=', True)], limit=1)
        return setting.stagger_type if setting else 'stagger_1'

    def _get_fta_year_range(self):
        current_year = fields.Date.today().year
        return range(self.FTA_START_YEAR, current_year + 1)

    def _get_fta_companies(self):
        companies = [item['company'] for item in self._get_company_settings()]
        return companies or self.env['res.company'].sudo().search([], order='name, id')

    def _get_fta_quarter_periods(self, year, stagger_type):
        return self._get_period_quarters(year, stagger_type)

    def _rollup_fta_totals(self):
        quarter_nodes = self.filtered(lambda rec: rec.level_type == 'quarter')
        if quarter_nodes:
            for rec in quarter_nodes:
                totals = {
                    field_name: sum(rec.detail_ids.mapped(field_name))
                    for field_name in self._fta_amount_fields()
                }
                rec.with_context(fta_rollup=True).write(totals)

        year_nodes = self.filtered(lambda rec: rec.level_type == 'year')
        if year_nodes:
            for rec in year_nodes:
                totals = {
                    field_name: sum(rec.child_ids.mapped(field_name)) + sum(rec.detail_ids.mapped(field_name))
                    for field_name in self._fta_amount_fields()
                }
                rec.with_context(fta_rollup=True).write(totals)

        root_nodes = self.filtered(lambda rec: rec.level_type == 'all_years')
        if root_nodes:
            for rec in root_nodes:
                totals = {
                    field_name: sum(rec.child_ids.mapped(field_name)) + sum(rec.detail_ids.mapped(field_name))
                    for field_name in self._fta_amount_fields()
                }
                rec.with_context(fta_rollup=True).write(totals)

    def write(self, vals):
        """Sales / Purchase typed on a quarter row (Children list) go into its
        detail line, so the rollup and the FTA source keep them."""
        manual_keys = ('sales', 'purchase')
        if not self.env.context.get('fta_rollup') and vals.get('stagger_type'):
            vals = dict(vals)
            stagger = vals.pop('stagger_type')
            for company in (self.mapped('company_id') or self.env.company):
                self._fta_apply_company_stagger(company, stagger)
            if not vals:
                return True
        if self.env.context.get('fta_rollup') or not any(k in vals for k in manual_keys):
            return super().write(vals)
        quarters = self.filtered(lambda rec: rec.level_type == 'quarter')
        if not quarters:
            return super().write(vals)
        rest = {k: v for k, v in vals.items()
                if k not in manual_keys + ('sale_tax', 'purchase_tax', 'net_vat_position')}
        res = super().write(rest) if rest else True
        Detail = self.env['vat.report.fta.detail']
        for rec in quarters:
            amounts = {k: vals[k] or 0.0 for k in manual_keys if k in vals}
            details = rec.detail_ids
            if len(details) > 1:
                raise UserError(_(
                    '%s has %s detail lines. Change the amounts in its Details tab.'
                ) % (rec.name, len(details)))
            if details:
                details.write(amounts)
            else:
                company = rec.company_id or self.env.company
                Detail.create(dict(amounts, **{
                    'node_id': rec.id,
                    'sequence': 1,
                    'name': self._company_display_name(company) or rec.name,
                    'company_id': company.id,
                    'period_start': rec.date_start,
                    'period_end': rec.date_end,
                }))
        others = self - quarters
        if others:
            super(VatReportFtaNode, others).write(vals)
        return res

    def _fta_apply_company_stagger(self, company, stagger):
        """Stagger is a company setting: save it in VAT Settings and move this
        company's FTA quarters to the new dates in place (no tree rebuild, so
        entered amounts stay)."""
        Setting = self.env['vat.report.setting'].sudo()
        Setting.ensure_default_settings()
        setting = Setting.search([('company_id', '=', company.id)], limit=1)
        if setting and setting.stagger_type != stagger:
            setting.write({'stagger_type': stagger})
        nodes = self.sudo().search([('company_id', '=', company.id)])
        writer = super(VatReportFtaNode, nodes.with_context(fta_rollup=True))
        writer.write({'stagger_type': stagger})
        for rec in nodes.filtered(lambda r: r.level_type == 'quarter' and r.year and r.quarter):
            periods = {q: (start, end) for q, start, end in self._get_fta_quarter_periods(rec.year, stagger)}
            start, end = periods.get(rec.quarter, (rec.date_start, rec.date_end))
            super(VatReportFtaNode, rec.with_context(fta_rollup=True)).write(
                {'date_start': start, 'date_end': end}
            )
            rec.detail_ids.with_context(skip_fta_rollup=True).write(
                {'period_start': start, 'period_end': end}
            )
            if rec.source_report_id:
                rec.source_report_id.report_ids.write({'period_start': start, 'period_end': end})

    def _sync_fta_source_report(self):
        """Mirror quarter detail lines into vat.summary.report (the FTA source).
        _rebuild_tree() deletes every FTA node/detail and rebuilds them from
        vat.summary.report, so entries saved only on FTA lines were lost."""
        Report = self.env['vat.summary.report'].sudo()
        Line = self.env['vat.summary.report.line'].sudo()
        for rec in self.sudo().filtered(lambda r: r.level_type == 'quarter' and r.year and r.quarter):
            company = rec.company_id or self.env.company
            name = self._quarter_label(rec.quarter, rec.year)
            report = rec.source_report_id or Report.search([
                ('name', '=ilike', name), ('company_id', '=', company.id),
            ], order='id', limit=1)
            if not report:
                report = Report.create({'name': name, 'company_id': company.id})
            report.report_ids.unlink()
            for detail in rec.detail_ids.sorted(key=lambda d: (d.sequence, d.id)):
                if not (detail.sales or detail.purchase):
                    continue
                Line.create({
                    'vat_id': report.id,
                    'company_id': (detail.company_id or company).id,
                    'period_start': detail.period_start or rec.date_start,
                    'period_end': detail.period_end or rec.date_end,
                    'sales': detail.sales,
                    'purchase': detail.purchase,
                })
            if rec.source_report_id != report:
                super(VatReportFtaNode, rec.with_context(fta_rollup=True)).write(
                    {'source_report_id': report.id}
                )

    def _refresh_fta_totals(self):
        nodes = self
        pending = self.mapped('parent_id')
        while pending:
            nodes |= pending
            pending = pending.mapped('parent_id') - nodes
        for level in ('quarter', 'year', 'all_years'):
            nodes.filtered(lambda rec: rec.level_type == level)._rollup_fta_totals()

    def _build_fta_company_details(self, node, companies):
        detail_vals = []
        if hasattr(companies, 'ids'):
            company_list = companies
        else:
            company_list = companies if isinstance(companies, (list, tuple)) else [companies]
        for sequence, company in enumerate(company_list, start=1):
            detail_vals.append({
                'node_id': node.id,
                'sequence': sequence,
                'name': self._company_display_name(company),
                'company_id': company.id,
                'period_start': node.date_start,
                'period_end': node.date_end,
                'sales': 0.0,
                'sale_tax': 0.0,
                'purchase': 0.0,
                'purchase_tax': 0.0,
            })
        if detail_vals:
            self.env['vat.report.fta.detail'].sudo().with_context(skip_fta_rollup=True).create(detail_vals)

    def _ensure_fta_source_data(self):
        self.env['vat.summary.year'].sudo().action_create_summary_data()
        self.env['vat.summary.report'].sudo().action_create_summary_data()

    def _build_fta_report_line_details(self, node, report):
        detail_vals = []
        for sequence, line in enumerate(report.report_ids.sorted(key=lambda rec: (rec.period_start or fields.Date.today(), rec.id)), start=1):
            detail_vals.append({
                'node_id': node.id,
                'sequence': sequence,
                'name': self._company_display_name(report.company_id) or report.name,
                'company_id': report.company_id.id,
                'period_start': line.period_start,
                'period_end': line.period_end,
                'sales': line.sales or 0.0,
                'purchase': line.purchase or 0.0,
            })
        if detail_vals:
            self.env['vat.report.fta.detail'].sudo().with_context(skip_fta_rollup=True).create(detail_vals)

    def _rebuild_tree(self):
        self = self.sudo()
        detail_model = self.env['vat.report.fta.detail'].sudo()
        if not self._storage_tables_ready(self._table, detail_model._table):
            return
        self.env.cr.execute('DELETE FROM "%s"' % detail_model._table)
        self.env.cr.execute('DELETE FROM "%s"' % self._table)
        detail_model.invalidate_cache()
        self.invalidate_cache()

        year_model = self.env['vat.summary.year'].sudo()
        report_model = self.env['vat.summary.report'].sudo()
        companies = self._get_fta_companies()
        if not companies:
            return

        for company in companies:
            stagger_type = 'stagger_1'
            for company_info in self._get_company_settings():
                if company_info['company'].id == company.id:
                    stagger_type = company_info['stagger_type']
                    break

            root = self.create(self._make_node_vals(
                name=self._root_label(),
                level_type='all_years',
                sequence=1,
                company=company,
                stagger_type=stagger_type,
            ))

            for year_index, year in enumerate(self._get_fta_year_range(), start=1):
                year_name = self._year_label(year)
                year_summary = year_model.search([
                    ('name', '=ilike', year_name),
                    ('company_id', '=', company.id),
                ], order='id')
                year_node = self.create(self._make_node_vals(
                    name=year_name,
                    level_type='year',
                    sequence=year_index * 100,
                    company=company,
                    stagger_type=stagger_type,
                    sales=sum(year_summary.mapped('sales')),
                    sale_tax=sum(year_summary.mapped('sale_tax')),
                    purchase=sum(year_summary.mapped('purchase')),
                    purchase_tax=sum(year_summary.mapped('purchase_tax')),
                    year=year,
                    date_start=fields.Date.from_string('%s-01-01' % year),
                    date_end=fields.Date.from_string('%s-12-31' % year),
                    parent=root,
                    source_year=year_summary[:1] if year_summary else False,
                ))
                for quarter, start_date, end_date in self._get_fta_quarter_periods(year, stagger_type):
                    quarter_name = self._quarter_label(quarter, year)
                    quarter_reports = report_model.search([
                        ('name', '=ilike', quarter_name),
                        ('company_id', '=', company.id),
                    ], order='id')
                    quarter_node = self.create(self._make_node_vals(
                        name=quarter_name,
                        level_type='quarter',
                        sequence=year_index * 100 + quarter,
                        company=company,
                        sales=sum(quarter_reports.mapped('report_ids.sales')),
                        sale_tax=sum(quarter_reports.mapped('report_ids.sale_tax')),
                        purchase=sum(quarter_reports.mapped('report_ids.purchase')),
                        purchase_tax=sum(quarter_reports.mapped('report_ids.purchase_tax')),
                        year=year,
                        quarter=quarter,
                        date_start=start_date,
                        date_end=end_date,
                        parent=year_node,
                        stagger_type=stagger_type,
                        source_report=quarter_reports[:1] if quarter_reports else False,
                    ))
                    if quarter_reports:
                        for report in quarter_reports:
                            self._build_fta_report_line_details(quarter_node, report)
                    elif year_summary:
                        self._build_fta_company_details(quarter_node, company)

        self.search([])._refresh_fta_totals()

    @api.model
    def action_open_report(self):
        self._ensure_tree_ready()
        action = self.env.ref('co_erp_tally.action_vat_reports_fta').read()[0]
        action['domain'] = self._vat_report_open_domain()
        return action


class VatReportFtaDetail(models.Model):
    _name = 'vat.report.fta.detail'
    _description = 'VAT Reports - FTA Detail'
    _order = 'sequence, id'

    node_id = fields.Many2one('vat.report.fta.node', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', string='Company')
    period_start = fields.Date(string='Period Start')
    period_end = fields.Date(string='Period End')
    sales = fields.Float(string='Sales')
    sale_tax = fields.Float(string='Sales Tax', compute='_compute_sale_tax', store=True)
    purchase = fields.Float(string='Purchase')
    purchase_tax = fields.Float(string='Purchase Tax', compute='_compute_purchase_tax', store=True)
    net_vat_position = fields.Float(string='Net VAT Position', compute='_compute_net_vat', store=True)

    @api.depends('sales')
    def _compute_sale_tax(self):
        for rec in self:
            rec.sale_tax = round((rec.sales or 0.0) * VAT_MATCH_RATE, 2)

    @api.depends('purchase')
    def _compute_purchase_tax(self):
        for rec in self:
            rec.purchase_tax = round((rec.purchase or 0.0) * VAT_MATCH_RATE, 2)

    @api.depends('sale_tax', 'purchase_tax')
    def _compute_net_vat(self):
        for rec in self:
            rec.net_vat_position = rec.sale_tax - rec.purchase_tax

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get('skip_fta_rollup'):
            nodes = records.mapped('node_id')
            nodes._refresh_fta_totals()
            nodes._sync_fta_source_report()
        return records

    def write(self, vals):
        nodes = self.mapped('node_id')
        res = super().write(vals)
        if not self.env.context.get('skip_fta_rollup'):
            nodes |= self.mapped('node_id')
            nodes._refresh_fta_totals()
            nodes._sync_fta_source_report()
        return res

    def action_delete_line(self):
        self.unlink()
        return False

    def unlink(self):
        nodes = self.mapped('node_id')
        res = super().unlink()
        if not self.env.context.get('skip_fta_rollup'):
            nodes = nodes.exists()
            nodes._refresh_fta_totals()
            nodes._sync_fta_source_report()
        return res
