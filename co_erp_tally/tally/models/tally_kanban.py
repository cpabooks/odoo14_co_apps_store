from odoo import api, models, fields, _


class CPABooksTally(models.Model):
    _name = 'trial.balance'

class CPABooksTally(models.Model):

    _name = 'cpabooks.tally'

    name = fields.Char('Name')

    def create_tally(self):
        return {
            'name': "Create",
            'type': 'ir.actions.act_window',
            'view_type': 'form',
            'view_mode': 'form',
            'res_model': 'account.account',
            'view_id': self.env.ref('account.view_account_form').id,
            'target': 'new'
        }

    def chart_of_accounts(self):
        return self.env.ref('account.action_account_form').read()[0]

    def revise_chart_of_accounts(self):
        return self.env.ref('co_erp_tally.tally_action_account_form').read()[0]

    def alter(self):
        return self.env.ref('co_erp_tally.action_alter_wizard').read()[0]

    def accounting_vouchers(self):
        # Logic for handling Accounting Voucher button click
        return

    def inventory_vouchers(self):
        # Logic for handling Inventory Vouchers button click
        return

    def order_voucher(self):
        # Logic for handling Order Voucher button click
        return

    def payroll_voucher(self):
        # Logic for handling Payroll Voucher button click
        return

    def banking(self):
        # Logic for handling Banking button click
        return

    def cafm(self):
        # Logic for handling C.A.F.M button click
        return

    def _co_optional_action(self, xmlid):
        action = self.env.ref(xmlid, raise_if_not_found=False)
        if not action:
            from odoo.exceptions import UserError
            raise UserError(_('This report needs the optional module "%s", which is not installed.') % xmlid.split('.')[0])
        return action.sudo().read()[0]

    def trial_balance(self):
        return self._co_optional_action('account_dynamic_reports.action_dynamic_allinone_tb_report')

    def cash_flow(self):
        return self._co_optional_action('account_reports.action_account_report_cs')

    def tally_ledger(self):
        return self.env['tally.ledger.report'].action_open()

    def general_ledger(self):
        return self._co_optional_action('account_dynamic_reports.action_dynamic_allinone_gl_report')

    def partner_ledger(self):
        return self._co_optional_action('account_dynamic_reports.action_dynamic_allinone_plg_report')

    def partner_ageing(self):
        return self._co_optional_action('account_dynamic_reports.action_dynamic_allinone_pa_report')

    def balance_sheet(self):
        return self._co_optional_action('account_dynamic_reports.action_dynamic_allinone_bs_report')

    def profit_loss_ac(self):
        return self._co_optional_action('account_dynamic_reports.action_dynamic_allinone_pl_report')

    def stock_summary(self):
        # Logic for handling Stock Summary button click
        return

    def ratio_analysis(self):
        # Logic for handling Ratio Analysis button click
        return

    def analysis_verification(self):
        # Logic for handling Analysis and Verification button click
        return

    def vat_reports(self):
        return self.env.ref('co_erp_tally.action_vat_reports_menu').read()[0]

    def display(self):
        return self.env.ref('co_erp_tally.action_trial_kanban').read()[0]

    def document_expiry_report(self):
        # Logic for handling Document Expiry Report button click
        return

    def multi_account_printing(self):
        # Logic for handling Multi Account Printing button click
        return

    def quite(self):
        # Logic for handling Quit button click
        return


