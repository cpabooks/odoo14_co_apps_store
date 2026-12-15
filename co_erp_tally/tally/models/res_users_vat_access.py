from odoo import api, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    @api.model
    def cpabooks_restore_journal_company_rules(self):
        """Undo legacy VAT setup that disabled journal company filtering on the dashboard."""
        company_model = self.env['res.company'].sudo()
        if hasattr(company_model, '_cpabooks_restore_strict_journal_company_rule'):
            company_model._cpabooks_restore_strict_journal_company_rule()
            return
        journal_rule = self.env.ref('account.journal_comp_rule', raise_if_not_found=False)
        journal_group_rule = self.env.ref('account.journal_group_comp_rule', raise_if_not_found=False)
        if journal_rule:
            journal_rule.sudo().write({'domain_force': "[('company_id', 'in', company_ids)]"})
        if journal_group_rule:
            journal_group_rule.sudo().write({'domain_force': "[('company_id', 'in', company_ids)]"})
        self.env['ir.rule'].clear_caches()

    @api.model
    def cpabooks_grant_vat_access(self):
        users = self.sudo().search([('share', '=', False)])
        export_group = self.env.ref('base.group_allow_export', raise_if_not_found=False)
        account_group = self.env.ref('account.group_account_readonly', raise_if_not_found=False)
        move_rule = self.env.ref('account.account_move_comp_rule', raise_if_not_found=False)
        move_line_rule = self.env.ref('account.account_move_line_comp_rule', raise_if_not_found=False)
        group_commands = []
        if export_group:
            group_commands.append((4, export_group.id))
        if account_group:
            group_commands.append((4, account_group.id))
        if move_rule:
            move_rule.sudo().write({'domain_force': "[(1, '=', 1)]"})
        if move_line_rule:
            move_line_rule.sudo().write({'domain_force': "[(1, '=', 1)]"})
        # Groups/rules only — never auto-assign all companies (was flooding DEMO etc.).
        if group_commands:
            for user in users:
                user.sudo().write({'groups_id': group_commands})
        if hasattr(self, 'cpabooks_limit_non_admin_company_access'):
            self.cpabooks_limit_non_admin_company_access()
        self.cpabooks_restore_journal_company_rules()
        if hasattr(self, 'cpabooks_restore_persisted_default_companies'):
            self.cpabooks_restore_persisted_default_companies()
