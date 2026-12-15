from odoo import fields, models, api


class AccountMove(models.Model):
    _inherit = "account.move"

    project_id = fields.Many2one('project.project', string='Project / Job')

    def _project_analytic_account_id(self):
        self.ensure_one()
        if self.project_id and self.project_id.analytic_account_id:
            return self.project_id.analytic_account_id.id
        return False

    def _apply_project_analytic_to_invoice_lines(self):
        for move in self:
            analytic_id = move._project_analytic_account_id()
            if not analytic_id:
                continue
            for line in move.invoice_line_ids.filtered(lambda l: not l.display_type):
                line.analytic_account_id = analytic_id
            move._cpabooks_sync_invoice_analytic_lines()

    def _cpabooks_sync_invoice_analytic_lines(self):
        """Posted invoices only create analytic items at _post. Fill gaps later."""
        for move in self:
            if move.state != 'posted':
                continue
            lines = move.invoice_line_ids.filtered(
                lambda l: not l.display_type and l.analytic_account_id
            )
            missing = lines.filtered(lambda l: not l.analytic_line_ids)
            if missing:
                missing.create_analytic_lines()

    def _post(self, soft=True):
        self._apply_project_analytic_to_invoice_lines()
        return super()._post(soft=soft)

    @api.model
    def _cpabooks_repair_posted_project_analytic_lines(self):
        lines = self.env['account.move.line'].search([
            ('analytic_account_id', '!=', False),
            ('parent_state', '=', 'posted'),
            ('display_type', '=', False),
        ])
        missing = lines.filtered(lambda l: not l.analytic_line_ids)
        if missing:
            missing.create_analytic_lines()
        return len(missing)

    @api.onchange('project_id')
    def _set_all_analytic_acc(self):
        self._apply_project_analytic_to_invoice_lines()

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        for move, vals in zip(moves, vals_list):
            if vals.get('project_id'):
                move._apply_project_analytic_to_invoice_lines()
        return moves

    def write(self, vals):
        res = super().write(vals)
        if 'project_id' in vals:
            self._apply_project_analytic_to_invoice_lines()
        return res


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.onchange('product_id')
    def _set_analytic_acc(self):
        for rec in self:
            analytic_id = rec.move_id._project_analytic_account_id() if rec.move_id else False
            if analytic_id:
                rec.analytic_account_id = analytic_id
