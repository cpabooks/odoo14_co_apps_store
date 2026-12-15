# -*- coding: utf-8 -*-
import json
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .project_task_stagger_type import (
    STAGGER_BUDGET_INVOICE_MONTHS,
)

MONTH_KEYS = [
    "jan", "feb", "mar", "apr", "may", "jun",
    "jul", "aug", "sep", "oct", "nov", "dec",
]

BUDGETED_INCOME_NAME = "Budgeted Income"
BUDGETED_EXPENSE_NAME = "Budgeted Expenses"


class MisBudgetErpFeed(models.Model):
    _inherit = "mis.budget"

    def _erp_unhide_budget_task_rows(self):
        """Expand every notebook and turn Hide Zero off so all task rows show."""
        for rec in self:
            blob = rec._budget_page_ui_all() if hasattr(rec, "_budget_page_ui_all") else {}
            for page, st in list((blob or {}).items()):
                if isinstance(st, dict):
                    st["fold"] = False
                    st["show_lines"] = True
                    st["hide_zero"] = False
                    blob[page] = st
            rec.with_context(skip_income_freq_reorg=True).write({
                "budget_fold": False,
                "show_budget_detail_lines": True,
                "budget_hide_past": False,
                "budget_page_ui_state": json.dumps(blob or {}),
            })

    def action_open_add_task_wizard(self):
        """Open search dialog to add missing tasks above Income table."""
        self.ensure_one()
        existing = self.income_budget_line_ids.filtered(
            lambda l: not l.display_type and l.task_id
        ).mapped("task_id").ids
        return {
            "type": "ir.actions.act_window",
            "name": _("Add Task"),
            "res_model": "mis.budget.add.task.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_mis_budget_id": self.id,
                "active_id": self.id,
                "active_model": "mis.budget",
                "existing_task_ids": existing or [0],
            },
        }

    def action_sync_tasks_to_budget(self):
        """Refresh Cont. Amount + Budget CY months from Tasks on this budget; re-section."""
        self.ensure_one()
        tasks = self.income_budget_line_ids.filtered(
            lambda l: not l.display_type and l.task_id
        ).mapped("task_id")
        updated = self._erp_sync_income_lines_for_tasks(tasks, budgets=self)
        self._erp_dedupe_income_task_lines()
        if hasattr(self, "_reorganize_income_lines_by_inv_frequency"):
            self.with_context(skip_budget_income_sync=True)._reorganize_income_lines_by_inv_frequency()
        self.with_context(cpa_seed_all_company_tasks=True)._erp_seed_income_from_related_open_tasks()
        if hasattr(self, "_rebuild_customer_notebook_lines"):
            self._rebuild_customer_notebook_lines()
        self._erp_unhide_budget_task_rows()
        return {
            "type": "ir.actions.act_window",
            "name": _("Budgets"),
            "res_model": "mis.budget",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(
                self.env.context,
                form_view_initial_mode="edit",
                cpa_budget_open_page="budget_income",
                cpa_budget_feed_notice=_(
                    "Sync from Tasks: %(updated)s Income line(s) updated "
                    "(Inv. Frequency section + Cont. Amount + Budget CY months)."
                )
                % {"updated": updated},
            ),
        }

    def action_clear_budget_data(self):
        """Clear all notebook data from current budget."""
        self.ensure_one()
        self.with_context(
            skip_income_freq_reorg=True,
            skip_section_refresh=True,
            skip_budget_income_sync=True,
            cpa_skip_income_seed_reentry=True,
        ).write({
            "income_budget_line_ids": [(5, 0, 0)],
            "expense_budget_line_ids": [(5, 0, 0)],
            "customer_line_ids": [(5, 0, 0)],
            "in_progress_line_ids": [(5, 0, 0)],
            "vendor_line_ids": [(5, 0, 0)],
            "forecast_line": [(5, 0, 0)],
            "forecast_line_expense": [(5, 0, 0)],
            "forecast_line_vendor": [(5, 0, 0)],
            "forecast_line_customer": [(5, 0, 0)],
            "allocation_line_ids": [(5, 0, 0)],
        })
        return self.with_context(
            cpa_budget_feed_notice=_("Clear Data: all budget notebook rows removed."),
            cpa_budget_force_open_page="budget_income",
        )._action_reload_budget_form(force_full=True)

    def _erp_seed_income_from_related_open_tasks(self):
        """Ensure Income contains missing open tasks from same source projects.

        Budget tabs were reading from ``income_budget_line_ids`` only, so if a task
        existed in Projects but had not yet been created on Income, it disappeared
        from both Income and In Progress notebook tabs.  Seed those missing sibling
        tasks first so notebook counts follow the project task list.
        """
        if self.env.context.get("cpa_skip_income_seed_reentry"):
            return 0
        changed = 0
        for rec in self:
            rec_changed = 0
            data_lines = rec.income_budget_line_ids.filtered(lambda l: not l.display_type)
            by_task = {}
            by_name = {}
            for line in data_lines:
                if line.task_id and line.task_id.id not in by_task:
                    by_task[line.task_id.id] = line
                    continue
                key = (line.name or line.line_name or "").strip().lower()
                if key and key not in by_name:
                    by_name[key] = line
            seen = set(by_task.keys())
            for task in rec._erp_active_sibling_tasks(seen):
                if task.id in seen:
                    continue
                seen.add(task.id)
                contract = rec._erp_contract_for_task(task)
                result = rec._erp_upsert_income_from_task(task, contract, by_task, by_name)
                if result in ("created", "updated"):
                    changed += 1
                    rec_changed += 1
            # Full company seed is expensive (every open task). Only run on explicit
            # Load Task / Sync buttons — not on every budget form read().
            if self.env.context.get("cpa_seed_all_company_tasks"):
                for task in rec._erp_budget_load_source_tasks():
                    if task.id in seen:
                        continue
                    seen.add(task.id)
                    contract = rec._erp_contract_for_task(task)
                    result = rec._erp_upsert_income_from_task(task, contract, by_task, by_name)
                    if result in ("created", "updated"):
                        changed += 1
                        rec_changed += 1
            if rec_changed:
                rec._erp_dedupe_income_task_lines()
                if hasattr(rec, "_reorganize_income_lines_by_inv_frequency"):
                    rec.with_context(skip_budget_income_sync=True)._reorganize_income_lines_by_inv_frequency()
        return changed

    def _erp_contract_for_task(self, task):
        """Best CPT Cont. Regi for a project.task (primary, then any task_ids)."""
        Contract = self.env["erp.service.contract"]
        if "primary_task_id" in Contract._fields:
            contract = Contract.search(
                [("primary_task_id", "=", task.id)],
                limit=1,
                order="id desc",
            )
            if contract:
                return contract
        if "task_ids" in Contract._fields:
            return Contract.search(
                [("task_ids", "in", [task.id])],
                limit=1,
                order="id desc",
            )
        return Contract.browse()

    def _erp_resolve_task_frequency_key(self, task, contract=None):
        """Invoice frequency for Forecast month spread (per task).

        Order: Task shell → scope → task.period → CPT (last resort).
        Never let a multi-task CPT frequency override a task that has its own shell
        (e.g. CT Filing Yearly under an AMC CPT that is Monthly for orders).
        """
        if task and "cpabooks_shell_invoice_frequency" in task._fields:
            if task.cpabooks_shell_invoice_frequency:
                return task.cpabooks_shell_invoice_frequency
        if task and getattr(task, "contract_scope_id", False):
            scope = task.contract_scope_id
            period = getattr(scope, "default_task_period", False)
            mapped = {
                "month": "monthly",
                "quarter": "quarterly",
                "year": "yearly",
                "once": "one_time",
            }.get(period or "")
            if mapped:
                return mapped
            inv = getattr(scope, "default_invoice_frequency", False)
            if inv:
                return inv
        if task and "period" in task._fields and task.period:
            period = task.period
            if period in ("month", "monthly"):
                return "monthly"
            if period in ("quarter", "quarterly"):
                return "quarterly"
            if period in ("year", "yearly", "annual"):
                return "yearly"
            if period in ("half_year", "half_yearly"):
                return "half_yearly"
            return period
        if contract and getattr(contract, "invoice_frequency", False):
            return contract.invoice_frequency
        return "monthly"

    def _erp_task_invoice_amount(self, task, contract=None):
        """Per-invoice amount from task fields, preferring the field that matches frequency.

        This prevents stale derived values (e.g. quarterly copied into Cont. Amount)
        from dominating sync/budget math when the frequency-specific field is the
        trustworthy one.
        """
        freq = self._erp_resolve_task_frequency_key(task, contract)
        cont = getattr(task, "service_amount", 0.0) or 0.0
        monthly = getattr(task, "service_monthly_amount", 0.0) or 0.0
        quarterly = getattr(task, "service_quarterly_amount", 0.0) or 0.0
        yearly = getattr(task, "service_yearly_amount", 0.0) or 0.0
        if freq == "monthly":
            return monthly or cont or (yearly / 12.0 if yearly else 0.0)
        if freq in ("quarterly", "stagger_1", "stagger_2", "stagger_3"):
            return quarterly or cont or (yearly / 4.0 if yearly else 0.0)
        if freq == "quarterly_4m":
            return cont or (yearly / 3.0 if yearly else 0.0) or (monthly * 4.0 if monthly else 0.0)
        if freq == "half_yearly":
            return cont or (yearly / 2.0 if yearly else 0.0) or (monthly * 6.0 if monthly else 0.0)
        return yearly or cont or (monthly * 12.0 if monthly else 0.0)

    def _erp_period_amount_step_from_task(self, task, contract=None):
        """Cont. Amount is what falls in Budget CY month cells (Repeat times).

        Task-only: ``service_amount`` and task period splits — never CPT contract
        amount (sibling operational tasks stay empty).
        """
        freq = self._erp_resolve_task_frequency_key(task, contract)
        amount = self._erp_task_invoice_amount(task, contract)
        if freq == "monthly":
            return amount, 1
        if freq in ("quarterly", "stagger_1", "stagger_2", "stagger_3"):
            return amount, 3
        if freq == "quarterly_4m":
            return amount, 4
        if freq == "half_yearly":
            return amount, 6
        return amount, 12

    def _erp_cont_amount_from_task(self, task, contract=None):
        """Cont. Amount = Task period amount only (same as month cells)."""
        amount, _step = self._erp_period_amount_step_from_task(task, contract)
        return amount or 0.0

    def _erp_partner_from_task(self, task, contract=None):
        """Customer for Budget CY / Customers tab: task, then project, then CPT."""
        Partner = self.env["res.partner"]

        def _as_partner(partner):
            if not partner:
                return Partner
            return partner.commercial_partner_id or partner

        if task and "partner_id" in task._fields and task.partner_id:
            return _as_partner(task.partner_id)
        project = task.project_id if task and "project_id" in task._fields else False
        if project and project.partner_id:
            return _as_partner(project.partner_id)
        if contract:
            if "customer_id" in contract._fields and contract.customer_id:
                return _as_partner(contract.customer_id)
            if "partner_id" in contract._fields and contract.partner_id:
                return _as_partner(contract.partner_id)
        return Partner

    def _erp_stagger_invoice_months(self, freq):
        """Fixed calendar months for Stagger Inv. Frequency (not Start Month based)."""
        return STAGGER_BUDGET_INVOICE_MONTHS.get(freq) or ()

    def _erp_task_due_date(self, task, contract=None):
        """Anchor month for Budget CY spread (first due / contract start)."""
        self.ensure_one()
        for source in (contract, task):
            if not source:
                continue
            for fname in (
                "invoice_due_date",
                "contract_start_date",
                "contract_initiated_date",
                "date_start",
                "date_deadline",
                "esd_payment_date",
                "next_billing_date",
            ):
                if fname in source._fields and source[fname]:
                    return fields.Date.to_date(source[fname])
        cy_start, _, _, _ = self._fiscal_period_bounds()
        return cy_start

    def _erp_frequency_step_months(self, freq):
        """Months between Cont. Amount repeats (None = stagger fixed months)."""
        if freq in STAGGER_BUDGET_INVOICE_MONTHS:
            return None
        return {
            "monthly": 1,
            "daily": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 12,
        }.get(freq or "yearly", 12)

    def _erp_budget_cy_vals_place_amount(self, amount, freq, due_date=None):
        """Place Cont. Amount on Budget CY month cells for Inv. Frequency.

        Monthly → every month in the budget fiscal year (always 12 cells).
        Quarterly / 4m / 6m / Yearly → repeat from due-date month every N months.
        Stagger 1/2/3 → fixed calendar bill months (Apr/Jul/Oct/Jan etc.).
        """
        vals = {"budget_cy_%s" % month: False for month in MONTH_KEYS}
        if not amount:
            return vals
        stagger_months = self._erp_stagger_invoice_months(freq)
        if stagger_months:
            for month in stagger_months:
                vals["budget_cy_%s" % month] = amount
            return vals

        step = self._erp_frequency_step_months(freq)
        if not step:
            return vals

        month_order = self._budget_month_order()
        if step == 1:
            for month in month_order:
                vals["budget_cy_%s" % month] = amount
            return vals

        due_key = MONTH_KEYS[0]
        if due_date:
            due = fields.Date.to_date(due_date)
            if due:
                due_key = MONTH_KEYS[due.month - 1]
        due_idx = MONTH_KEYS.index(due_key)
        for month in month_order:
            month_idx = MONTH_KEYS.index(month)
            if (month_idx - due_idx) % 12 % step == 0:
                vals["budget_cy_%s" % month] = amount
        return vals

    def _erp_task_budget_repeat_count(self, task):
        """Repeat 1–12: how many times Cont. Amount falls in Budget CY."""
        count = int(getattr(task, "contract_repeat_count", 0) or 0)
        if count < 1:
            if hasattr(task, "_get_repeat_count_from_scope"):
                count = task._get_repeat_count_from_scope()
            else:
                freq = self._erp_resolve_task_frequency_key(task)
                count = {
                    "monthly": 12,
                    "quarterly": 4,
                    "stagger_1": 4,
                    "stagger_2": 4,
                    "stagger_3": 4,
                    "quarterly_4m": 3,
                    "half_yearly": 2,
                    "yearly": 1,
                    "one_time": 1,
                }.get(freq or "yearly", 1)
        return min(max(int(count or 1), 1), 12)

    def _erp_budget_cy_vals_place_from_due_repeat(self, amount, due_date, repeat_count):
        """Place Cont. Amount `repeat_count` times from Due Date month, wrapping the budget year.

        Repeat 1 → due month only (CT Filing). Repeat 4 → every 3 months from due (VAT Filing).
        """
        vals = {"budget_cy_%s" % month: False for month in MONTH_KEYS}
        if not amount:
            return vals
        month_order = self._budget_month_order() if hasattr(self, "_budget_month_order") else list(MONTH_KEYS)
        due_key = False
        if due_date:
            due = fields.Date.to_date(due_date)
            if due:
                due_key = MONTH_KEYS[due.month - 1]
        try:
            start_idx = month_order.index(due_key) if due_key in month_order else 0
        except (ValueError, TypeError):
            start_idx = 0
        repeat_count = min(max(int(repeat_count or 1), 1), 12)
        step = max(12 // repeat_count, 1)
        for i in range(repeat_count):
            month = month_order[(start_idx + i * step) % len(month_order)]
            vals["budget_cy_%s" % month] = amount
        return vals

    def _erp_budget_cy_vals_from_task(self, task, contract=None):
        """Budget CY months from Task Cont. Amount × Task Inv. Frequency.

        CPT Cont. Regi stays the order/billing register; Forecast months follow the
        task (after optional 1:1 Task→CPT push). Do not override with CPT frequency.
        """
        self.ensure_one()
        amount, _step = self._erp_period_amount_step_from_task(task, contract)
        freq = self._erp_resolve_task_frequency_key(task, contract)
        due_date = self._erp_task_due_date(task, contract)
        return self._erp_budget_cy_vals_place_amount(amount, freq, due_date=due_date)

    def _erp_push_task_financials_to_contract(self, task, contract):
        """Task → L4 CPT when CPT is 1:1 with this task.

        Multi-task CPT (AMC with many L3 tasks): keep existing CPT Amount Details
        for orders; do not overwrite totals/frequency from a single task save.
        """
        if not contract or self.env.context.get("skip_cpt_amount_push"):
            return
        if "task_ids" in contract._fields and len(contract.task_ids) > 1:
            return
        cont = self._erp_task_invoice_amount(task, contract)
        monthly = getattr(task, "service_monthly_amount", 0.0) or 0.0
        quarterly = getattr(task, "service_quarterly_amount", 0.0) or 0.0
        yearly = getattr(task, "service_yearly_amount", 0.0) or 0.0
        if not (cont or monthly or quarterly or yearly):
            return
        # Never overwrite CPT Inv. Frequency from task (user-owned on CPT form).
        freq = contract.invoice_frequency or "monthly"
        vals = {}

        # Per-invoice amount for this Inv. Frequency (Monthly → monthly, not yearly)
        if hasattr(task, "_get_invoice_value_from_amounts"):
            invoice_amount = task._get_invoice_value_from_amounts()
        else:
            invoice_amount = yearly
        if cont:
            invoice_amount = cont
        if freq == "monthly":
            if invoice_amount:
                monthly = invoice_amount
                yearly = monthly * 12.0
                quarterly = monthly * 3.0
            elif monthly:
                invoice_amount = monthly
                yearly = monthly * 12.0
                quarterly = monthly * 3.0
        elif not yearly and monthly:
            yearly = monthly * 12.0

        if hasattr(contract, "_financial_amounts_from_contract_amount") and invoice_amount:
            derived = contract._financial_amounts_from_contract_amount(invoice_amount, freq)
            vals.update({
                "contract_amount": invoice_amount,
                "invoice_value": derived.get("invoice_value") or invoice_amount,
                "monthly_amount": derived.get("monthly_amount") or monthly,
                "quarterly_amount": derived.get("quarterly_amount") or quarterly,
                "yearly_amount": derived.get("yearly_amount") or yearly,
            })
            if "half_yearly_amount" in contract._fields:
                vals["half_yearly_amount"] = derived.get("half_yearly_amount") or 0.0
        else:
            if monthly:
                vals["monthly_amount"] = monthly
            if quarterly:
                vals["quarterly_amount"] = quarterly
            if yearly:
                vals["yearly_amount"] = yearly
            if invoice_amount:
                vals["contract_amount"] = invoice_amount
                vals["invoice_value"] = invoice_amount
        if not vals:
            return
        # Skip identical CPT write (task form save often re-pushes same Cont. Amount)
        dirty = False
        for key, new_val in vals.items():
            if key not in contract._fields:
                continue
            old_val = contract[key]
            if isinstance(new_val, float) or isinstance(old_val, float):
                if abs((old_val or 0.0) - (new_val or 0.0)) > 0.005:
                    dirty = True
                    break
            elif old_val != new_val:
                dirty = True
                break
        if not dirty:
            return
        contract.with_context(
            skip_budget_income_sync=True,
            skip_erp_service_rollup=True,
            skip_profile_link_sync=True,
            mail_notrack=True,
            tracking_disable=True,
        ).write(vals)

    @api.model
    def _erp_sync_income_lines_for_tasks(self, tasks, budgets=None):
        """Update Income lines linked to tasks: Cont. Amount, months, section.

        Fast path: one CPT push per task (not per budget line); skip no-op line writes.
        """
        tasks = tasks.exists()
        if not tasks or "income.mis.budget.line" not in self.env:
            return 0
        if self.env.context.get("skip_budget_income_sync"):
            return 0

        skip_cpt = bool(self.env.context.get("skip_cpt_amount_push"))
        # Push Task Cont. Amount to CPT once per task (not again inside the line loop).
        if not skip_cpt:
            for task in tasks:
                contract = getattr(task, "service_contract_id", False)
                if contract:
                    self._erp_push_task_financials_to_contract(task, contract)

        Line = self.env["income.mis.budget.line"]
        domain = [
            ("task_id", "in", tasks.ids),
            ("display_type", "=", False),
        ]
        if budgets is not None:
            domain.append(("mis_id", "in", budgets.ids))
        lines = Line.search(domain)
        if not lines:
            return 0

        updated = 0
        cosmetic = skip_cpt and self.env.context.get("skip_cpt_amount_push")
        for line in lines:
            task = line.task_id
            if not task:
                continue
            mis = line.mis_id
            contract = mis._erp_contract_for_task(task)
            if cosmetic:
                # Name / partner label only — no month rebuild
                partner = mis._erp_partner_from_task(task, contract)
                vals = {
                    "name": task.name or line.name,
                    "line_name": task.name or line.line_name,
                    "partner_id": partner.id if partner else False,
                }
            else:
                freq_key = mis._erp_resolve_task_frequency_key(task, contract)
                section_name = mis._erp_frequency_section_name(freq_key)
                cont_amount = mis._erp_cont_amount_from_task(task, contract)
                month_vals = mis._erp_budget_cy_vals_from_task(task, contract)
                partner = mis._erp_partner_from_task(task, contract)
                vals = {
                    "task_contract_amount": cont_amount,
                    "section_name": section_name,
                    "partner_id": partner.id if partner else False,
                    "name": task.name or line.name,
                    "line_name": task.name or line.line_name,
                }
                vals.update(month_vals)
            # Skip identical writes (form save often re-sends same amounts)
            dirty = False
            for key, new_val in vals.items():
                if key not in line._fields:
                    continue
                old_val = line[key]
                if isinstance(new_val, float) or isinstance(old_val, float):
                    if abs((old_val or 0.0) - (new_val or 0.0)) > 0.005:
                        dirty = True
                        break
                elif old_val != new_val:
                    dirty = True
                    break
            if not dirty:
                continue
            line.with_context(
                skip_income_freq_reorg=True,
                skip_section_refresh=True,
                skip_budget_income_sync=True,
            ).write(vals)
            updated += 1

        return updated

    def _erp_dedupe_income_task_lines(self):
        """One Income row per task: keep the line with the larger Cont. Amount."""
        for mis in self:
            data = mis.income_budget_line_ids.filtered(
                lambda l: not l.display_type and l.task_id
            )
            keep = {}
            extras = self.env["income.mis.budget.line"]
            for line in data.sorted(lambda l: (l.id or 0)):
                tid = line.task_id.id
                prev = keep.get(tid)
                if not prev:
                    keep[tid] = line
                    continue
                prev_amt = abs(prev.task_contract_amount or 0.0)
                new_amt = abs(line.task_contract_amount or 0.0)
                if new_amt > prev_amt:
                    extras |= prev
                    keep[tid] = line
                else:
                    extras |= line
            if extras:
                extras.with_context(
                    skip_income_freq_reorg=True,
                    skip_section_refresh=True,
                    skip_budget_income_sync=True,
                ).unlink()

    def _erp_create_income_line_from_task(self, task, contract=None):
        """Create one Income budget line for task (Cont. Amount + Budget CY months)."""
        self.ensure_one()
        if "erp.service.contract" not in self.env:
            raise UserError(_("ERP Services CPT Cont. Regi model is not available."))

        existing = self.income_budget_line_ids.filtered(
            lambda l: not l.display_type and l.task_id == task
        )[:1]
        if existing:
            self._erp_sync_income_lines_for_tasks(task, budgets=self)
            return existing

        contract = contract or self._erp_contract_for_task(task)
        self._erp_push_task_financials_to_contract(task, contract)
        contract = self._erp_contract_for_task(task) or contract
        income_ledger = self._erp_ensure_budget_ledger(BUDGETED_INCOME_NAME, "income")
        Line = self.env["income.mis.budget.line"]

        freq_key = self._erp_resolve_task_frequency_key(task, contract)
        amount = self._erp_cont_amount_from_task(task, contract)
        month_vals = self._erp_budget_cy_vals_from_task(task, contract)
        section_name = self._erp_frequency_section_name(freq_key)
        section = self._erp_find_or_create_income_section(section_name)
        seq = self._erp_next_sequence_in_section(section)
        partner = self._erp_partner_from_task(task, contract)
        description = (
            task.name
            or (
                contract.primary_task_name
                if contract and "primary_task_name" in contract._fields
                else False
            )
            or (
                contract.primary_project_id.name
                if contract and contract.primary_project_id
                else False
            )
            or _("Task")
        )
        create_vals = {
            "mis_id": self.id,
            "sequence": seq,
            "actual_cy_account": income_ledger.id,
            "task_id": task.id,
            "task_contract_amount": amount or 0.0,
            "name": description,
            "line_name": description,
            "section_name": section_name,
            "partner_id": partner.id if partner else False,
        }
        create_vals.update(month_vals)
        return Line.with_context(skip_income_partner_inherit=True).create(create_vals)

    def _erp_budget_load_source_tasks(self):
        """Company-wide seed: every active task except Done/Cancelled.

        Includes Undefined so Budget Income can mirror task frequency/status pools
        more closely instead of silently dropping those rows.
        """
        Task = self.env["project.task"]
        domain = [("active", "=", True)]
        if "company_id" in Task._fields:
            domain.append(("company_id", "in", [False, self.env.company.id]))
        if "erp_task_status" in Task._fields:
            domain.append(("erp_task_status", "not in", ["done", "cancelled"]))
        elif "stage_id" in Task._fields:
            domain.append(("stage_id.fold", "=", False))
        return Task.search(domain, order="id asc")

    def _erp_active_sibling_tasks(self, task_ids):
        """All open tasks on the same projects (covers Undefined stage names).

        Load Task used to skip erp_task_status=undefined, so Al Shihr showed
        only the 2 In Progress / To Do rows while the project had 11 tasks.
        """
        Task = self.env["project.task"]
        ids = [tid for tid in (task_ids or []) if tid]
        if not ids:
            return Task
        tasks = Task.browse(ids).exists()
        projects = tasks.mapped("project_id")
        if "cpabooks_is_internal" in projects._fields:
            projects = projects.filtered(lambda p: not p.cpabooks_is_internal)
        if not projects:
            return Task
        domain = [
            ("active", "=", True),
            ("project_id", "in", projects.ids),
        ]
        if "erp_task_status" in Task._fields:
            domain.append(("erp_task_status", "not in", ["done", "cancelled"]))
        elif "stage_id" in Task._fields:
            domain.append(("stage_id.fold", "=", False))
        return Task.search(domain, order="id asc")

    def _erp_tasks_from_contract(self, contract):
        """Every active task on a CPT — project tasks, not only primary_task_id."""
        Task = self.env["project.task"]
        if not contract:
            return Task
        tasks = Task
        if "all_task_ids" in contract._fields:
            tasks |= contract.all_task_ids
        if "task_ids" in contract._fields:
            tasks |= contract.task_ids
        if "primary_task_id" in contract._fields and contract.primary_task_id:
            tasks |= contract.primary_task_id
        if "source_project_id" in contract._fields and contract.source_project_id:
            tasks |= contract.source_project_id.task_ids
        if "project_ids" in contract._fields:
            tasks |= contract.project_ids.mapped("task_ids")
        return tasks.filtered(lambda t: t.active)

    def _erp_upsert_income_from_task(self, task, contract, by_task, by_name):
        """Update or create one Income line for task. Returns 'updated' or 'created'."""
        amount = self._erp_cont_amount_from_task(task, contract)
        month_vals = self._erp_budget_cy_vals_from_task(task, contract)
        partner = self._erp_partner_from_task(task, contract)
        line = by_task.get(task.id)
        if not line:
            name_key = (task.name or "").strip().lower()
            line = by_name.pop(name_key, False) if name_key else False
        if line:
            vals = {
                "task_contract_amount": amount,
                "partner_id": partner.id if partner else False,
            }
            vals.update(month_vals)
            if not line.task_id:
                vals["task_id"] = task.id
            line.with_context(
                skip_income_freq_reorg=True,
                skip_section_refresh=True,
                skip_budget_income_sync=True,
            ).write(vals)
            by_task[task.id] = line
            return "updated"
        self._erp_create_income_line_from_task(task, contract=contract)
        return "created"

    def action_load_cpt_tasks(self):
        """Load Task into Income: CPT Cont. Regi first, else ERP Tasks.

        - Existing income lines matched by task_id: update Cont. Amount + Budget CY
          month amounts from CPT period amount (monthly / quarterly / …).
        - CPT Cont. Reg tasks not yet on this budget: create Income lines
          (Budgeted Income ledger, section = Invoice Frequency) with the same
          Cont. Amount + month spread.
        - If this company has no CPT Cont. Regi, load In Progress / To Do / Hold
          project tasks so Budget CY is not left empty.
        """
        self.ensure_one()
        if "erp.service.contract" not in self.env:
            raise UserError(_("ERP Services CPT Cont. Regi model is not available."))

        Contract = self.env["erp.service.contract"]
        company = self.env.company
        domain = [
            ("company_id", "=", company.id),
            ("contract_status", "not in", ["cancelled"]),
        ]
        if "active" in Contract._fields:
            domain = [("active", "=", True)] + domain
        contracts = Contract.search(domain, order="id asc")

        data_lines = self.income_budget_line_ids.filtered(lambda l: not l.display_type)

        by_task = {}
        for line in data_lines:
            if line.task_id and line.task_id.id not in by_task:
                by_task[line.task_id.id] = line

        # Also match description-only rows to a task name once
        by_name = {}
        for line in data_lines:
            if line.task_id:
                continue
            key = (line.name or line.line_name or "").strip().lower()
            if key and key not in by_name:
                by_name[key] = line

        updated = 0
        created = 0
        skipped = 0
        seen_tasks = set()

        for contract in contracts:
            contract_tasks = self._erp_tasks_from_contract(contract)
            if not contract_tasks:
                skipped += 1
                continue
            for task in contract_tasks:
                if task.id in seen_tasks:
                    continue
                seen_tasks.add(task.id)
                result = self._erp_upsert_income_from_task(
                    task, contract, by_task, by_name
                )
                if result == "updated":
                    updated += 1
                else:
                    created += 1

        extra_tasks = self._erp_budget_load_source_tasks()
        extra_loaded = 0
        for task in extra_tasks:
            if task.id in seen_tasks:
                continue
            seen_tasks.add(task.id)
            contract = self._erp_contract_for_task(task)
            result = self._erp_upsert_income_from_task(
                task, contract, by_task, by_name
            )
            extra_loaded += 1
            if result == "updated":
                updated += 1
            else:
                created += 1

        sibling_tasks = self._erp_active_sibling_tasks(
            seen_tasks | set(by_task.keys())
        )
        for task in sibling_tasks:
            if task.id in seen_tasks:
                continue
            seen_tasks.add(task.id)
            contract = self._erp_contract_for_task(task)
            result = self._erp_upsert_income_from_task(
                task, contract, by_task, by_name
            )
            extra_loaded += 1
            if result == "updated":
                updated += 1
            else:
                created += 1

        if created + updated == 0:
            raise UserError(_(
                "Nothing to load on Budget CY.\n"
                "This company has no CPT Cont. Regi tasks, and no In Progress / "
                "To Do / Hold tasks.\n"
                "Create CPT Cont. Regi, or use Add Task to pick tasks."
            ))
        source = "CPT Cont. Regi"
        if extra_loaded:
            source = "CPT Cont. Regi + ERP Tasks" if contracts else "ERP Tasks"

        self._erp_dedupe_income_task_lines()
        # Put each task under matching Inv. Frequency section; task-number order
        if hasattr(self, "_reorganize_income_lines_by_inv_frequency"):
            self._reorganize_income_lines_by_inv_frequency()
        if hasattr(self, "_rebuild_customer_notebook_lines"):
            self._rebuild_customer_notebook_lines()
        self._erp_unhide_budget_task_rows()

        return {
            "type": "ir.actions.act_window",
            "name": _("Budgets"),
            "res_model": "mis.budget",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(
                self.env.context,
                form_view_initial_mode="edit",
                cpa_budget_open_page="budget_income",
                cpa_budget_feed_notice=_(
                    "Load Task from %(source)s: %(created)s new, "
                    "%(updated)s Cont. Amount + Budget CY months updated, "
                    "%(skipped)s without task."
                )
                % {
                    "source": source,
                    "created": created,
                    "updated": updated,
                    "skipped": skipped,
                },
            ),
        }

    def _erp_cpt_period_amount_and_step(self, contract):
        """Return (period_amount, month_step) from CPT Inv. Frequency + amounts.

        Monthly → monthly_amount every month (step 1)
        Quarterly / Stagger → quarterly_amount every 3 months
        4 months → invoice/period amount every 4 months
        Half Yearly → half_yearly_amount every 6 months
        Yearly / One Time → yearly/invoice amount on Start Month only
        """
        freq = contract.invoice_frequency or "monthly"
        derived = {}
        if hasattr(contract, "_financial_amounts_from_contract_amount"):
            derived = contract._financial_amounts_from_contract_amount(
                contract.contract_amount or 0.0, freq
            )

        if freq == "monthly":
            amount = (
                contract.monthly_amount
                or derived.get("monthly_amount")
                or 0.0
            )
            return amount, 1

        if freq in ("quarterly", "stagger_1", "stagger_2", "stagger_3"):
            amount = (
                contract.quarterly_amount
                or derived.get("quarterly_amount")
                or 0.0
            )
            return amount, 3

        if freq == "quarterly_4m":
            monthly = contract.monthly_amount or derived.get("monthly_amount") or 0.0
            amount = (
                contract.invoice_value
                or (monthly * 4.0 if monthly else 0.0)
                or 0.0
            )
            return amount, 4

        if freq == "half_yearly":
            amount = (
                contract.half_yearly_amount
                or derived.get("half_yearly_amount")
                or 0.0
            )
            return amount, 6

        # yearly / one_time / unknown
        amount = (
            contract.yearly_amount
            or contract.invoice_value
            or contract.contract_amount
            or derived.get("yearly_amount")
            or 0.0
        )
        return amount, 12

    def _erp_budget_cy_vals_from_cpt_contract(self, contract):
        """Budget CY month vals from CPT Cont. Regi (due-date spread, full year)."""
        amount, _step = self._erp_cpt_period_amount_and_step(contract)
        freq = contract.invoice_frequency or "monthly"
        due_date = (
            contract.invoice_due_date
            or contract.contract_start_date
            or getattr(contract, "contract_initiated_date", False)
        )
        return self._erp_budget_cy_vals_place_amount(amount, freq, due_date=due_date)

    def _erp_find_or_create_income_section(self, section_name):
        """Return Income line_section row for section_name (create if missing)."""
        self.ensure_one()
        section = self.income_budget_line_ids.filtered(
            lambda l: l.display_type == "line_section"
            and ((l.name or l.line_name or "") == section_name)
        )[:1]
        if section:
            return section
        max_seq = max(self.income_budget_line_ids.mapped("sequence") or [0])
        return self.env["income.mis.budget.line"].create(
            {
                "mis_id": self.id,
                "sequence": max_seq + 10,
                "display_type": "line_section",
                "name": section_name,
                "line_name": section_name,
            }
        )

    def _erp_next_sequence_in_section(self, section):
        """Sequence just after the last data line under this Income section."""
        self.ensure_one()
        last_seq = section.sequence
        found = False
        for line in self.income_budget_line_ids.sorted(
            key=lambda l: (l.sequence, l.id)
        ):
            if line == section:
                found = True
                continue
            if not found:
                continue
            if line.display_type == "line_section":
                break
            last_seq = line.sequence
        return last_seq + 1

    def action_feed_erp_orders(self):
        """Feed income from CPT Cont. Orders; expense from SPT Cont. Orders.

        Income: amounts by Cont. Order due date into fiscal months; sections named
        from Cont. Order Invoice Frequency (Monthly, Stagger 1, One Time, …).
        Also fills Customers. Expense: SPT Cont. Orders by service date (unchanged).
        """
        self.ensure_one()
        if "erp.service.contract.line" not in self.env:
            raise UserError(_("ERP Services CPT Cont. Order model is not available."))
        if "erp.service.spt.line" not in self.env:
            raise UserError(_("ERP Services SPT Cont. Order model is not available."))

        cy_start, cy_end, ly_start, ly_end = self._fiscal_period_bounds()
        company = self.env.company
        start_label = dict(self._fields["forecast_mon_cy"].selection).get(
            self._budget_start_month_key(), self._budget_start_month_key()
        )

        income_groups, customer_groups = self._erp_collect_cpt_order_groups(
            company, cy_start, cy_end, ly_start, ly_end
        )
        expense_groups = self._erp_collect_spt_budget_groups(
            company, cy_start, cy_end, ly_start, ly_end
        )
        if not income_groups and not expense_groups and not customer_groups:
            raise UserError(_(
                "No CPT Cont. Orders or SPT Cont. Orders in this fiscal year "
                "(%(cy_from)s → %(cy_to)s).\n"
                "Existing Budget lines were not cleared.\n"
                "Use Load Task to fill Income from Tasks."
            ) % {
                "cy_from": fields.Date.to_string(cy_start),
                "cy_to": fields.Date.to_string(cy_end),
            })

        income_ledger = self._erp_ensure_budget_ledger(BUDGETED_INCOME_NAME, "income")
        expense_ledger = self._erp_ensure_budget_ledger(BUDGETED_EXPENSE_NAME, "expense")

        # Wipe previous income/expense/customer lines (including old sections)
        self.income_budget_line_ids.unlink()
        self.expense_budget_line_ids.unlink()
        self.customer_line_ids.unlink()

        self._erp_write_budget_lines(
            line_model="income.mis.budget.line",
            groups=income_groups,
            ledger=income_ledger,
        )
        self._erp_write_budget_lines(
            line_model="expense.mis.budget.line",
            groups=expense_groups,
            ledger=expense_ledger,
        )
        self._erp_write_customer_budget_lines(customer_groups)
        if hasattr(self, "_rebuild_customer_notebook_lines"):
            self._rebuild_customer_notebook_lines()

        return {
            "type": "ir.actions.act_window",
            "name": _("Budgets"),
            "res_model": "mis.budget",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": dict(
                self.env.context,
                form_view_initial_mode="edit",
                cpa_budget_open_page="budget_income",
                cpa_budget_feed_notice=_(
                    "Income: %(income)s Cont. Order groups (due-date months, "
                    "Invoice Frequency sections) + %(customers)s customers. "
                    "Expense: %(expense)s SPT groups. "
                    "Fiscal year starts %(start)s (%(cy_from)s → %(cy_to)s)."
                ) % {
                    "income": len(income_groups),
                    "customers": len(customer_groups),
                    "expense": len(expense_groups),
                    "start": start_label,
                    "cy_from": fields.Date.to_string(cy_start),
                    "cy_to": fields.Date.to_string(cy_end),
                },
            ),
        }

    def _erp_ensure_budget_ledger(self, name, internal_group):
        Account = self.env["account.account"]
        company = self.env.company
        account = Account.search(
            [("name", "=", name), ("company_id", "=", company.id)],
            limit=1,
        )
        if account:
            return account

        AccountType = self.env["account.account.type"]
        account_type = AccountType.search(
            [("internal_group", "=", internal_group)],
            limit=1,
        )
        if not account_type:
            account_type = AccountType.search(
                [("name", "ilike", internal_group)],
                limit=1,
            )
        if not account_type:
            raise UserError(
                _("Cannot create ledger %(name)s: no %(group)s account type found.")
                % {"name": name, "group": internal_group}
            )

        prefix = "BI" if internal_group == "income" else "BE"
        code = self._erp_next_account_code(prefix)
        return Account.create(
            {
                "name": name,
                "code": code,
                "user_type_id": account_type.id,
                "company_id": company.id,
                "reconcile": False,
            }
        )

    def _erp_next_account_code(self, prefix):
        Account = self.env["account.account"]
        company = self.env.company
        existing = Account.search(
            [("code", "=like", "%s%%" % prefix), ("company_id", "=", company.id)],
            order="code desc",
            limit=1,
        )
        if existing and existing.code and existing.code.startswith(prefix):
            suffix = existing.code[len(prefix):]
            try:
                return "%s%04d" % (prefix, int(suffix) + 1)
            except ValueError:
                pass
        return "%s0001" % prefix

    def _erp_empty_month_bucket(self):
        return {key: 0.0 for key in MONTH_KEYS}

    def _erp_frequency_section_name(self, frequency):
        """Section title = Invoice Frequency label (Monthly, Stagger 1, One Time, …)."""
        frequency = frequency or "monthly"
        Line = self.env["erp.service.contract.line"]
        if "invoice_frequency" in Line._fields:
            label = dict(Line._fields["invoice_frequency"].selection or []).get(frequency)
            if label:
                return label
        Contract = self.env["erp.service.contract"]
        if "invoice_frequency" in Contract._fields:
            label = dict(Contract._fields["invoice_frequency"].selection or []).get(frequency)
            if label:
                return label
        return frequency.replace("_", " ").title()

    def _erp_section_key_for_cpt_line(self, line):
        """Budget section from Invoice Frequency only (not Retainers)."""
        if line.invoice_frequency:
            return line.invoice_frequency
        contract = line.contract_id
        if contract and contract.invoice_frequency:
            return contract.invoice_frequency
        return "monthly"

    def _erp_collect_cpt_order_groups(self, company, cy_start, cy_end, ly_start, ly_end):
        """CPT Cont. Orders → income groups by due date; section = Invoice Frequency."""
        Line = self.env["erp.service.contract.line"]
        domain = [
            ("invoice_status", "!=", "cancelled"),
            "|",
            "|",
            "&",
            ("invoice_due_date", ">=", ly_start),
            ("invoice_due_date", "<=", cy_end),
            "&",
            ("order_date", ">=", ly_start),
            ("order_date", "<=", cy_end),
            "&",
            ("period_start", ">=", ly_start),
            ("period_start", "<=", cy_end),
        ]
        if "company_id" in Line._fields:
            domain = [("company_id", "=", company.id)] + domain
        elif "contract_id" in Line._fields:
            domain = [("contract_id.company_id", "=", company.id)] + domain
        lines = Line.search(domain)

        income_groups = {}
        customer_groups = {}

        for line in lines:
            section = self._erp_frequency_section_name(self._erp_section_key_for_cpt_line(line))
            project = line.project_id
            task_name = False
            if line.contract_id:
                task_name = line.contract_id.primary_task_name or (
                    line.contract_id.primary_task_id.name
                    if line.contract_id.primary_task_id
                    else False
                )
            description = (
                (project.name if project else False)
                or task_name
                or line.name
                or _("No description")
            )
            partner_id = line.partner_id.id if line.partner_id else False
            if not partner_id and line.contract_id and line.contract_id.customer_id:
                partner_id = line.contract_id.customer_id.id
            key = (section, description, partner_id)
            if key not in income_groups:
                income_groups[key] = {
                    "section": section,
                    "description": description,
                    "partner_id": partner_id,
                    "cy": self._erp_empty_month_bucket(),
                    "ly": self._erp_empty_month_bucket(),
                }
            when = line.invoice_due_date or line.order_date or line.period_start
            amount = line.amount or 0.0
            self._erp_add_amount(
                income_groups[key], when, amount, cy_start, cy_end, ly_start, ly_end
            )
            if partner_id and when and amount:
                if isinstance(when, str):
                    when_date = fields.Date.from_string(when)
                else:
                    when_date = when
                if cy_start <= when_date <= cy_end:
                    month_key = MONTH_KEYS[when_date.month - 1]
                    if partner_id not in customer_groups:
                        customer_groups[partner_id] = self._erp_empty_month_bucket()
                    customer_groups[partner_id][month_key] += amount

        return income_groups, customer_groups

    def _erp_write_customer_budget_lines(self, customer_groups):
        CustomerLine = self.env["budget.customer.line"]
        for partner_id, months in sorted(
            customer_groups.items(),
            key=lambda item: item[0] or 0,
        ):
            if not any(months.values()):
                continue
            vals = {
                "mis_id": self.id,
                "actual_cy_partner": partner_id,
            }
            for month in MONTH_KEYS:
                vals["budget_cy_%s" % month] = months[month]
            CustomerLine.create(vals)

    def _erp_add_amount(self, bucket, when, amount, cy_start, cy_end, ly_start, ly_end):
        if not when or not amount:
            return
        if isinstance(when, str):
            when = fields.Date.from_string(when)
        month_key = MONTH_KEYS[when.month - 1]
        if cy_start <= when <= cy_end:
            bucket["cy"][month_key] += amount
        elif ly_start <= when <= ly_end:
            bucket["ly"][month_key] += amount

    def _erp_collect_spt_budget_groups(self, company, cy_start, cy_end, ly_start, ly_end):
        """Expense: SPT Cont. Orders by service date (unchanged behaviour)."""
        Line = self.env["erp.service.spt.line"]
        lines = Line.search(
            [
                ("company_id", "=", company.id),
                ("status", "!=", "cancelled"),
                ("service_date", ">=", ly_start),
                ("service_date", "<=", cy_end),
            ]
        )
        groups = {}
        for line in lines:
            expense_type = line.expense_type_id.name if line.expense_type_id else False
            scope = False
            if "spt_register_contract_scope_id" in line._fields and line.spt_register_contract_scope_id:
                scope = line.spt_register_contract_scope_id.name
            section = expense_type or scope or _("Without Scope")

            project_name = False
            task_name = False
            if "spt_register_project_id" in line._fields and line.spt_register_project_id:
                project_name = line.spt_register_project_id.name
            if "spt_register_task_name" in line._fields:
                task_name = line.spt_register_task_name
            if not task_name and line.spt_id and "primary_task_name" in line.spt_id._fields:
                task_name = line.spt_id.primary_task_name
            description = project_name or task_name or line.name or _("No description")
            partner_id = line.partner_id.id if line.partner_id else False
            key = (section, description, partner_id)
            if key not in groups:
                groups[key] = {
                    "section": section,
                    "description": description,
                    "partner_id": partner_id,
                    "cy": self._erp_empty_month_bucket(),
                    "ly": self._erp_empty_month_bucket(),
                }
            when = line.service_date or line.period_start
            self._erp_add_amount(
                groups[key], when, line.amount or 0.0, cy_start, cy_end, ly_start, ly_end
            )
        return groups

    def _erp_write_budget_lines(self, line_model, groups, ledger):
        Line = self.env[line_model]
        by_section = defaultdict(list)
        for _key, data in groups.items():
            if not any(data["cy"].values()) and not any(data["ly"].values()):
                continue
            by_section[data["section"]].append(data)

        sequence = 10
        for section_name in sorted(by_section.keys(), key=lambda s: (s or "").lower()):
            Line.create(
                {
                    "mis_id": self.id,
                    "sequence": sequence,
                    "display_type": "line_section",
                    "name": section_name,
                    "line_name": section_name,
                }
            )
            sequence += 10
            rows = sorted(
                by_section[section_name],
                key=lambda row: (
                    (row["description"] or "").lower(),
                    row["partner_id"] or 0,
                ),
            )
            for row in rows:
                vals = {
                    "mis_id": self.id,
                    "sequence": sequence,
                    "actual_cy_account": ledger.id,
                    "name": row["description"],
                    "line_name": row["description"],
                    "section_name": section_name,
                    "partner_id": row["partner_id"] or False,
                }
                for month in MONTH_KEYS:
                    vals["budget_cy_%s" % month] = row["cy"][month]
                    vals["budget_ly_%s" % month] = row["ly"][month]
                Line.create(vals)
                sequence += 10
