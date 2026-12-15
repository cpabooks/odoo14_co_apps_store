from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


class TestTaskProcessflow(TransactionCase):
    def test_all_at_once_runs_existing_wizard(self):
        task = self.env["project.task"].browse(123)
        wizard = self.env["erp.sale.processflow.wizard"].create({})
        result = {"type": "ir.actions.act_window_close"}
        with patch.object(
            type(task), "action_erp_pf_create_pending_steps",
            return_value={"res_id": wizard.id},
        ) as open_wizard, patch.object(
            type(wizard), "action_create_all_pending", return_value=result,
        ) as run_all:
            self.assertEqual(task.action_erp_pf_create_all_pending(), result)
            open_wizard.assert_called_once_with()
            run_all.assert_called_once_with()

    def test_all_at_once_propagates_wizard_errors(self):
        task = self.env["project.task"].browse(123)
        wizard = self.env["erp.sale.processflow.wizard"].create({})
        with patch.object(
            type(task), "action_erp_pf_create_pending_steps",
            return_value={"res_id": wizard.id},
        ), patch.object(
            type(wizard), "action_create_all_pending", side_effect=UserError("Blocked"),
        ):
            with self.assertRaises(UserError):
                task.action_erp_pf_create_all_pending()

    def test_bulk_task_steps_do_not_require_crm_or_duplicate_activity(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        task = wizard.task_id
        task._erp_is_one_time_job.return_value = False
        task._erp_pf_contract.return_value = MagicMock()
        task._erp_pf_contract.return_value.billing_line_ids = [1]
        activity_model = wizard.env.__getitem__.return_value
        activity_model.with_context.return_value.search_count.return_value = 1

        message = wizard_model._bootstrap_from_task_crm(wizard)

        self.assertIn("cont. order", message.lower())
        task.action_cpt_create_contract_step.assert_not_called()
        task._erp_pf_contract.return_value.action_create_contract_orders.assert_not_called()
        activity_model.create.assert_not_called()

    def test_crm_is_not_a_pending_quotation_step(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard._is_one_time_effective.return_value = False
        self.assertFalse(wizard_model._step_needs_action(wizard, "crm"))

    def test_task_only_project_step_advances_without_running_bulk(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard.step_key = "project"
        wizard.project_name = ""
        wizard.env.context = {}
        wizard._reopen.return_value = {"type": "ir.actions.act_window"}

        result = wizard_model._save_task_only_step(wizard)

        self.assertEqual(result["type"], "ir.actions.act_window")
        wizard._advance_after_create.assert_called_once_with()
        wizard._bootstrap_from_task_crm.assert_not_called()
        wizard.task_id.project_id.write.assert_not_called()

    def test_task_only_invoice_requires_quotation(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard.step_key = "invoice"
        with self.assertRaises(UserError):
            wizard_model._save_task_only_step(wizard)

    def test_task_only_payment_save_and_close_registers_entered_amount(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard.with_context.return_value = wizard
        wizard._resolve_sale_order.return_value = False
        wizard.step_key = "payment"
        wizard.amount = 200.0
        wizard._ensure_payment.return_value = "Payment registered"

        result = wizard_model.action_save_and_close(wizard)

        wizard._ensure_payment.assert_called_once_with()
        self.assertEqual(result, {"type": "ir.actions.act_window_close"})
        self.assertEqual(wizard.last_message, "Payment registered")

    def test_task_only_payment_save_and_close_with_zero_does_not_register(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard.with_context.return_value = wizard
        wizard._resolve_sale_order.return_value = False
        wizard.step_key = "payment"
        wizard.amount = 0.0

        result = wizard_model.action_save_and_close(wizard)

        wizard._ensure_payment.assert_not_called()
        self.assertEqual(result, {"type": "ir.actions.act_window_close"})

    def test_task_only_payment_does_not_prefill_partial_balance(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard.sale_order_id = False
        wizard.step_key = "payment"
        invoice = wizard.task_id._erp_pf_cont_order.return_value.invoice_id
        invoice.amount_total = 200.0
        invoice.amount_residual = 125.0
        with patch.object(fields.Date, "context_today", return_value="2026-01-01"):
            wizard_model._load_step_context_fields(wizard)
        self.assertEqual(wizard.amount, 0.0)

    def test_task_only_payment_uses_invoice_without_quotation(self):
        wizard_model = type(self.env["erp.sale.processflow.wizard"])
        wizard = MagicMock()
        wizard.sale_order_id = False
        wizard.amount = 75.0
        wizard.step_date = "2026-01-01"
        invoice = MagicMock()
        invoice.name = "INV/TEST/1"
        invoice.amount_total = 200.0
        invoice.amount_residual = 200.0
        invoice.currency_id = False
        invoices = wizard._wizard_invoices.return_value.filtered.return_value
        invoices.filtered.side_effect = [[], [invoice]]
        wizard._pick_payment_journal.return_value.inbound_payment_method_ids = [MagicMock(id=9)]
        wizard._erp_so_payments.return_value = False
        register = wizard.env.__getitem__.return_value.with_context.return_value.create.return_value
        register.action_create_payments.side_effect = lambda: setattr(invoice, "amount_residual", 125.0)

        message = wizard_model._ensure_payment(wizard)

        register.action_create_payments.assert_called_once_with()
        self.assertIn("Paid AED 75.00 | Due AED 125.00", message)
        self.assertEqual(wizard.amount, 0.0)

    def test_task_wizard_starts_after_optional_crm_and_advances(self):
        project = self.env["project.project"].create({"name": "Processflow test"})
        task = self.env["project.task"].create({"name": "Test task", "project_id": project.id})
        wizard_model = self.env["erp.sale.processflow.wizard"]
        with patch.object(
            type(wizard_model), "_resolve_sale_order", return_value=self.env["sale.order"],
        ), patch.object(
            type(wizard_model), "_bootstrap_from_task_crm",
            side_effect=AssertionError("Save & Next must not run all steps"),
        ):
            action = task.action_erp_pf_create_pending_steps()
            wizard = wizard_model.browse(action["res_id"])
            self.assertEqual(wizard.step_key, "project")
            wizard.action_step_back()
            self.assertEqual(wizard.step_key, "project")
            wizard.action_save_and_next()
            self.assertEqual(wizard.step_key, "task")
            wizard.action_save_and_next()
            self.assertEqual(wizard.step_key, "cpt")
            for expected in ("cont_order", "activity", "assign", "invoice"):
                wizard.action_skip_step()
                self.assertEqual(wizard.step_key, expected)
            with self.assertRaises(UserError):
                wizard.action_save_and_next()
