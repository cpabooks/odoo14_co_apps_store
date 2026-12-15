# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape
from odoo.tools.misc import formatLang


class SaleOrderProcessflow(models.Model):
    _inherit = "sale.order"

    erp_processflow_html = fields.Html(
        string="Processflow Table",
        compute="_compute_erp_processflow_html",
        sanitize=False,
    )

    def _erp_so_billing_scope(self):
        """Task scope wins. The wizard edits the task, not a leftover quotation scope."""
        self.ensure_one()
        task = self._erp_so_task()
        if task:
            # Wizard Scope is contract_scope_id. Shell scope can still hold an older value.
            scope = (
                (task.contract_scope_id if "contract_scope_id" in task._fields else False)
                or (task.cpabooks_shell_scope_id if "cpabooks_shell_scope_id" in task._fields else False)
            )
            if scope:
                return scope
        scope = self.cpabooks_billing_scope_id if "cpabooks_billing_scope_id" in self._fields else False
        if not scope:
            lead = self._erp_so_crm()
            if lead and "erp_service_scope_id" in lead._fields:
                scope = lead.erp_service_scope_id
        return scope

    def _erp_so_is_amc(self):
        """CPT / Cont. Order only apply to AMC scopes."""
        self.ensure_one()
        scope = self._erp_so_billing_scope()
        if not scope:
            return False
        label = "%s %s" % (scope.name or "", scope.display_name or "")
        return "amc" in label.lower()

    def _erp_so_effective_frequency(self):
        """Invoice frequency: task override first, then scope default."""
        self.ensure_one()
        task = self._erp_so_task()
        if task:
            for fname in ("cpabooks_shell_invoice_frequency", "cpabooks_cpt_inv_frequency"):
                if fname in task._fields and task[fname]:
                    return str(task[fname]).strip().lower().replace("-", "_").replace(" ", "_")
        scope = self._erp_so_billing_scope()
        if scope and "default_invoice_frequency" in scope._fields and scope.default_invoice_frequency:
            return str(scope.default_invoice_frequency).strip().lower().replace("-", "_").replace(" ", "_")
        return False

    def _erp_so_is_one_time(self):
        """True when CPT / Cont. Order should be skipped (one-time frequency).

        Prefer the task's saved frequency (wizard override) over the Scope default,
        so changing Frequency to Monthly un-skips CPT even if Scope is Module Sales.
        """
        self.ensure_one()
        if self._erp_so_is_amc():
            return False
        freq = self._erp_so_effective_frequency() or ""
        if freq in ("onetime", "once", "one"):
            freq = "one_time"
        if freq:
            return freq == "one_time"
        task = self._erp_so_task()
        if task and hasattr(task, "_erp_is_one_time_job"):
            # Only use period/scope fallback when no explicit frequency stored
            return task._erp_is_one_time_job()
        scope = self._erp_so_billing_scope()
        if scope:
            sf = (scope.default_invoice_frequency or "").strip().lower()
            if sf in ("one_time", "onetime", "once"):
                return True
            sp = (scope.default_task_period or "").strip().lower()
            if sp in ("once", "one_time", "onetime"):
                return True
        return False

    def _erp_so_crm_title(self):
        """CRM short title for task naming (e.g. Audited Financials)."""
        self.ensure_one()
        lead = self._erp_so_crm()
        if not lead:
            return ""
        name = (lead.name or "").strip()
        name = re.sub(r"^CRM[-\s]?\d+\s*[—\-–:]\s*", "", name, flags=re.I).strip()
        return name

    def _erp_so_default_task_name(self):
        """Protocol label: P-6070 Isosystems (Audited Financials)."""
        self.ensure_one()
        project = self._erp_so_project()
        base = (project.name or "").strip() if project else ""
        title = self._erp_so_crm_title()
        if base and title:
            return "%s (%s)" % (base, title)
        return base or title or ""

    def _erp_so_protocol_label(self):
        """Canonical name for Task default / CPT / Cont. Order / Activity."""
        return self._erp_so_default_task_name() or ""

    def _erp_so_job_label(self):
        """Task display name: keep user revision; empty/bad → protocol default."""
        self.ensure_one()
        task = self._erp_so_task()
        if task and (task.name or "").strip():
            if not self._erp_so_task_name_looks_bad(task.name):
                return (task.name or "").strip()
        return self._erp_so_protocol_label() or ""

    def _erp_so_task_name_looks_bad(self, task_name, project=None):
        """Empty or duplicated project-only names need the protocol default."""
        name = (task_name or "").strip()
        if not name:
            return True
        project = project or self._erp_so_project()
        pname = (project.name or "").strip() if project else ""
        if pname and name == "%s - %s" % (pname, pname):
            return True
        if " - " in name:
            left, right = name.split(" - ", 1)
            if left.strip() and left.strip() == right.strip().strip("()"):
                return True
        return False

    def _erp_so_frequency_label(self):
        """Human invoice frequency next to Scope."""
        self.ensure_one()
        labels = {
            "monthly": "Monthly",
            "quarterly": "Quarterly",
            "quarterly_4m": "4 months",
            "stagger_1": "Stagger 1",
            "stagger_2": "Stagger 2",
            "stagger_3": "Stagger 3",
            "half_yearly": "Half Yearly",
            "yearly": "Yearly",
            "one_time": "One Time",
        }
        key = self._erp_so_effective_frequency() or ""
        if key in ("onetime", "once", "one"):
            key = "one_time"
        if not key:
            return "—"
        return labels.get(key, str(key).replace("_", " ").title())

    def _erp_so_crm(self):
        self.ensure_one()
        if self.env.context.get("erp_pf_anchor"):
            lead = self.env.context.get("erp_pf_crm")
            return lead if lead else self.env["crm.lead"]
        return self.env.context.get("erp_pf_task_crm") or self.opportunity_id

    def _erp_so_project(self):
        self.ensure_one()
        if self.env.context.get("erp_pf_anchor"):
            project = self.env.context.get("erp_pf_project")
            if project:
                return project
            lead = self._erp_so_crm()
            if lead:
                Project = self.env["project.project"].with_context(active_test=False)
                return Project.search([("crm_lead_id", "=", lead.id)], order="id desc", limit=1)
            return self.env["project.project"]
        project = self.project_id
        if project:
            return project
        if "cust_project_id" in self._fields and self.cust_project_id:
            return self.cust_project_id
        lead = self._erp_so_crm()
        if lead:
            Project = self.env["project.project"].with_context(active_test=False)
            return Project.search([("crm_lead_id", "=", lead.id)], order="id desc", limit=1)
        return self.env["project.project"]

    def _erp_so_task(self):
        self.ensure_one()
        pinned = self.env.context.get("erp_pf_task_id")
        if pinned:
            task = self.env["project.task"].browse(pinned).exists()
            if task:
                return task
        if self.env.context.get("erp_pf_anchor"):
            task = self.env.context.get("erp_pf_task")
            return task if task else self.env["project.task"]
        project = self._erp_so_project()
        if not project:
            return self.env["project.task"]
        Task = self.env["project.task"].with_context(active_test=False)
        domain = [("project_id", "=", project.id)]
        if "cpabooks_sale_order_id" in Task._fields:
            linked = Task.search([("cpabooks_sale_order_id", "=", self.id)], limit=1)
            if linked:
                return linked
        lead = self._erp_so_crm()
        if lead and "crm_id" in Task._fields:
            task = Task.search([("crm_id", "=", lead.id), ("project_id", "=", project.id)], order="id desc", limit=1)
            if task:
                return task
        return Task.search(domain, order="id desc", limit=1)

    def _erp_so_contract(self):
        self.ensure_one()
        Contract = self.env["erp.service.contract"]
        pinned = self.env.context.get("erp_pf_contract_id")
        if pinned:
            contract = Contract.browse(pinned).exists()
            if contract:
                return contract
        task = self._erp_so_task()
        if task and task.service_contract_id:
            return task.service_contract_id
        if task and "linked_cpt_ids" in task._fields and task.linked_cpt_ids:
            return task.linked_cpt_ids[:1]
        if "cpabooks_sale_order_id" in Contract._fields:
            found = Contract.search(
                [("cpabooks_sale_order_id", "=", self.id)], order="id desc", limit=1
            )
            if found:
                return found
        lead = self._erp_so_crm()
        if lead:
            found = Contract.search(
                [("crm_lead_id", "=", lead.id)], order="id desc", limit=1
            )
            if found:
                return found
        project = False
        if task:
            project = task.project_id
        if not project and hasattr(self, "_erp_so_project"):
            project = self._erp_so_project()
        if project:
            found = Contract.search([
                "|",
                ("source_project_id", "=", project.id),
                ("project_ids", "in", project.id),
            ], order="id desc", limit=1)
            if found:
                return found
        return Contract.browse()

    def _erp_so_cont_order(self):
        contract = self._erp_so_contract()
        return contract.billing_line_ids[:1] if contract else self.env["erp.service.contract.line"]

    def _erp_so_activities(self):
        task = self._erp_so_task()
        if not task:
            return self.env["mail.activity"]
        if "all_activity_ids" in task._fields:
            return task.all_activity_ids
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "project.task"),
            ("res_id", "=", task.id),
        ])

    def _erp_so_project_looks_like_quotation_name(self, project):
        if not project:
            return False
        pname = (project.name or "").strip()
        oname = (self.name or "").strip()
        if not pname:
            return False
        if oname and pname == oname:
            return True
        upper = pname.upper()
        return upper.startswith("QT/") or upper.startswith("SO/") or upper.startswith("S0")

    def _erp_pf_plan_lines(self, record):
        if not record or isinstance(getattr(record, "id", None), models.NewId):
            return self.env["erp.document.payment.plan.line"]
        if "payment_plan_line_ids" not in record._fields:
            return self.env["erp.document.payment.plan.line"]
        return record.payment_plan_line_ids

    def _erp_pf_same_amount(self, left, right):
        if left is None or right is None:
            return False
        return abs(float(left) - float(right)) < 0.01

    def _erp_pf_plan_once(self, task, contract):
        """One payment-plan total in the table. Same amount is not repeated on Task and CPT."""
        task_lines = self._erp_pf_plan_lines(task)
        cpt_lines = self._erp_pf_plan_lines(contract)
        task_sum = sum(task_lines.mapped("esd_amount")) if task_lines else None
        cpt_sum = sum(cpt_lines.mapped("esd_amount")) if cpt_lines else None
        if task_sum is None and cpt_sum is None:
            task_sum = task.service_amount if task and "service_amount" in task._fields and task.service_amount else None
            cpt_sum = contract.contract_amount if contract and contract.contract_amount else None
            if self._erp_pf_same_amount(task_sum, cpt_sum):
                cpt_sum = None
        elif self._erp_pf_same_amount(task_sum, cpt_sum):
            task_when = min(task_lines.mapped("create_date")) if task_lines else False
            cpt_when = min(cpt_lines.mapped("create_date")) if cpt_lines else False
            if cpt_when and (not task_when or cpt_when < task_when):
                task_sum = None
            else:
                cpt_sum = None
        task_cell = self._erp_pf_money(task_sum) if task_sum is not None else "—"
        cpt_cell = self._erp_pf_money(cpt_sum) if cpt_sum is not None else "—"
        return task_cell, cpt_cell

    def _erp_pf_latest_plan(self, task, contract, cont):
        """Payment Plan sits only on the latest document: Cont. Order, else CPT, else Task.

        Value = that document's own plan lines; else the newest earlier plan; else its amount.
        """
        docs = [
            ("task", task, task.service_amount if task and "service_amount" in task._fields else 0.0),
            ("cpt", contract, contract.contract_amount if contract else 0.0),
            ("cont_order", cont, cont.amount if cont and "amount" in cont._fields else 0.0),
        ]
        docs = [d for d in docs if d[1]]
        if not docs:
            return False, "—"
        latest_key, latest_rec, latest_amt = docs[-1]
        total = None
        for _key, rec, _amt in reversed(docs):
            lines = self._erp_pf_plan_lines(rec)
            if lines:
                total = sum(lines.mapped("esd_amount"))
                break
        if total is None:
            total = latest_amt or next((amt for _k, _r, amt in reversed(docs) if amt), None)
        return latest_key, self._erp_pf_money(total) if total else "—"

    def _erp_pf_quote_plan(self, task_cell, cpt_cell):
        """Quotation repeats a plan only when its own lines are a different total."""
        lines = self._erp_pf_plan_lines(self)
        if not lines:
            return "—"
        shown = self._erp_pf_money(sum(lines.mapped("esd_amount")))
        if shown in (task_cell, cpt_cell):
            return "—"
        return shown

    def _erp_pf_money(self, amount, zero_as_dash=True):
        self.ensure_one()
        # Do not use `in (None, False)` — 0.0 == False in Python.
        if amount is None or amount is False:
            return "—"
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return "—"
        if zero_as_dash and amount == 0.0:
            return "—"
        currency = self.currency_id or self.env.company.currency_id
        return formatLang(self.env, amount, currency_obj=currency)

    def _erp_pf_status_pill(self, key, label):
        return (
            '<span class="o_erp_pf_pill o_erp_pf_pill_%s">%s</span>'
            % (html_escape(key), html_escape(label))
        )

    def _erp_pf_link(self, model, res_id, label):
        if not res_id or isinstance(res_id, models.NewId):
            return html_escape(label or "—")
        try:
            res_int = int(res_id)
        except (TypeError, ValueError):
            return html_escape(label or "—")
        href = "/web#id=%s&model=%s&view_type=form" % (res_int, model)
        return '<a href="%s">%s</a>' % (html_escape(href), html_escape(label or "—"))


    def _erp_so_invoices(self):
        self.ensure_one()
        if self.env.context.get("erp_pf_anchor"):
            moves = self.env.context.get("erp_pf_invoices")
            if not moves:
                return self.env["account.move"]
            return moves.filtered(
                lambda m: m.move_type in ("out_invoice", "out_refund") and m.state != "cancel"
            )
        if "invoice_ids" in self._fields:
            moves = self.invoice_ids.filtered(
                lambda m: m.move_type in ("out_invoice", "out_refund") and m.state != "cancel"
            )
            if moves:
                return moves.sorted("id")
        return self.env["account.move"].sudo().search([
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("invoice_origin", "=", self.name),
            ("state", "!=", "cancel"),
        ], order="id")

    def _erp_so_payments(self):
        """Payments reconciled to THIS quotation's invoices (incl. partial).

        Uses invoice._get_reconciled_payments only — no broad payment searches.
        """
        self.ensure_one()
        invoices = self._erp_so_invoices().filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted"
        )
        if not invoices:
            return self.env["account.payment"]
        pays = self.env["account.payment"].browse()
        for inv in invoices:
            if hasattr(inv, "_get_reconciled_payments"):
                pays |= inv._get_reconciled_payments()
        return pays

    def _erp_so_payment_summary(self):
        """paid / due / status for processflow + wizard Payment step."""
        self.ensure_one()
        invoices = self._erp_so_invoices().filtered(lambda m: m.move_type == "out_invoice")
        posted = invoices.filtered(lambda m: m.state == "posted")
        payments = self._erp_so_payments()
        if not invoices:
            return {
                "paid": 0.0,
                "due": 0.0,
                "total": self.amount_total or 0.0,
                "status_key": "missing",
                "status_label": "Missing",
                "payments": payments,
                "invoices": invoices,
            }
        total = sum(posted.mapped("amount_total")) if posted else (self.amount_total or 0.0)
        residual = sum(posted.mapped("amount_residual")) if posted else total
        if residual < 0:
            residual = 0.0
        paid = max(float(total) - float(residual), 0.0)
        # Prefer payment-state when residual rounding is noisy
        states = set((posted.mapped("payment_state") or [])) if posted else set()
        if not posted:
            status_key, status_label = "missing", "Missing"
        elif residual <= 0.0001 or states.issubset({"paid", "in_payment"}) and states:
            status_key, status_label = "paid", "Fully Paid"
            paid = float(total)
            residual = 0.0
        elif paid > 0.0001:
            status_key, status_label = "partial", "Partially Paid"
        else:
            status_key, status_label = "unpaid", "Unpaid"
        return {
            "paid": paid,
            "due": residual,
            "total": float(total),
            "status_key": status_key,
            "status_label": status_label,
            "payments": payments,
            "invoices": invoices,
        }

    def _erp_so_scope_label(self):
        """Display Scope as stored (quotation, else task/CRM) — no auto-correction."""
        self.ensure_one()
        scope = self._erp_so_billing_scope()
        if scope:
            return scope.display_name or scope.name or "—"
        return "—"

    def _erp_so_processflow_rows(self):
        """Rows: L1 through Cont. Order, then Quotation / Invoice / Payment."""
        self.ensure_one()
        one_time = self._erp_so_is_one_time()
        lead = self._erp_so_crm()
        project = self._erp_so_project()
        task = self._erp_so_task()
        contract = self._erp_so_contract()
        cont = self._erp_so_cont_order()
        amount = self.amount_total or 0.0
        if hasattr(self, "_cpabooks_erp_service_amount"):
            try:
                amount = self._cpabooks_erp_service_amount() or amount
            except Exception:
                pass
        money = self._erp_pf_money(amount)
        scope_lbl = self._erp_so_scope_label()
        freq_lbl = self._erp_so_frequency_label()
        invoices = self._erp_so_invoices()
        payments = self._erp_so_payments()
        rows = []

        def _row(sr, step, ref, amount_s, plan_s, status, action, flags, scope=None, freq=None):
            return {
                "sr": sr,
                "step": step,
                "ref": ref,
                "scope": scope if scope is not None else scope_lbl,
                "freq": freq if freq is not None else freq_lbl,
                "amount": amount_s,
                "plan": plan_s,
                "status": status,
                "action": action,
                "flags": flags or {},
            }

        task_amt = money
        if task and "service_amount" in task._fields and task.service_amount:
            task_amt = self._erp_pf_money(task.service_amount)
        latest_key, latest_plan = self._erp_pf_latest_plan(task, contract, cont)
        task_plan = latest_plan if latest_key == "task" else "—"
        cpt_plan = latest_plan if latest_key == "cpt" else "—"
        cont_plan = latest_plan if latest_key == "cont_order" else "—"
        cpt_amt = self._erp_pf_money(contract.contract_amount) if contract else "N/A"
        cont_amt = self._erp_pf_money(cont.amount) if cont and "amount" in cont._fields else "N/A"
        quote_plan = self._erp_pf_quote_plan(latest_plan, latest_plan)

        protocol = self._erp_so_protocol_label() or "—"

        # 01 L1 CRM — CRM-6070 Isosystems (Audited Financials)
        if lead:
            rows.append(_row(
                "01", "L1 CRM",
                self._erp_pf_link("crm.lead", lead.id, getattr(lead, "enquiry_number", False) or lead.display_name),
                "—", "—",
                self._erp_pf_status_pill("linked", "Linked"),
                self._erp_pf_link("crm.lead", lead.id, "View CRM"),
                {"ok": True}, scope="—", freq="—",
            ))
        else:
            rows.append(_row(
                "01", "L1 CRM", "—", "—", "—",
                self._erp_pf_status_pill("skip", "Optional"),
                "Create / link CRM if needed",
                {"ok": True, "skip": True}, scope="—", freq="—",
            ))

        # 02 L2 Project — P-6070 Isosystems
        if project:
            rename_needed = self._erp_so_project_looks_like_quotation_name(project)
            rows.append(_row(
                "02", "L2 Project",
                self._erp_pf_link("project.project", project.id, project.display_name),
                "N/A", "N/A",
                self._erp_pf_status_pill("review" if rename_needed else "linked", "Rename needed" if rename_needed else "Linked"),
                "Rename to CRM convention" if rename_needed else self._erp_pf_link("project.project", project.id, "View Project"),
                {"review": rename_needed, "ok": not rename_needed},
            ))
        else:
            rows.append(_row(
                "02", "L2 Project", "—", "N/A", "N/A",
                self._erp_pf_status_pill("missing", "Missing"),
                "Create Project (CRM naming)",
                {"missing": True, "pending": True},
            ))

        # 03 L3 Task — user revision kept; empty → protocol
        task_label = self._erp_so_job_label() or protocol
        if task:
            rows.append(_row(
                "03", "L3 Task",
                html_escape(task_label or "—"),
                task_amt, task_plan,
                self._erp_pf_status_pill("created", "Created"),
                self._erp_pf_link("project.task", task.id, "View Task"),
                {"ok": True},
            ))
        else:
            rows.append(_row(
                "03", "L3 Task", protocol if protocol != "—" else "—", "—", "—",
                self._erp_pf_status_pill("missing", "Missing"),
                "Create Task",
                {"missing": True, "pending": True},
            ))

        # 04 L4 CPT — show the register when it exists, including one-time.
        if one_time and not contract:
            rows.append(_row(
                "04", "L4 CPT Register", protocol, "N/A", "N/A",
                self._erp_pf_status_pill("skip", "Skipped"),
                "Skipped (one-time / as stored)",
                {"ok": True, "skip": True},
            ))
        elif contract:
            rows.append(_row(
                "04", "L4 CPT Register",
                self._erp_pf_link(contract._name, contract.id, protocol),
                cpt_amt, cpt_plan,
                self._erp_pf_status_pill("linked", "Linked"),
                self._erp_pf_link(contract._name, contract.id, "View CPT"),
                {"ok": True},
            ))
        else:
            rows.append(_row(
                "04", "L4 CPT Register", protocol, "N/A", "N/A",
                self._erp_pf_status_pill("missing", "Missing"),
                "Create CPT Register",
                {"missing": True, "pending": True},
            ))

        # 05 L5 Cont. Order — one-time still has exactly one order when it exists.
        if one_time and not cont:
            rows.append(_row(
                "05", "L5 Cont. Order", protocol, "N/A", "N/A",
                self._erp_pf_status_pill("missing", "Missing"),
                "Create one Cont. Order",
                {"missing": True, "pending": True},
            ))
        elif cont:
            rows.append(_row(
                "05", "L5 Cont. Order",
                self._erp_pf_link(cont._name, cont.id, protocol),
                cont_amt, cont_plan,
                self._erp_pf_status_pill("linked", "Linked"),
                self._erp_pf_link(cont._name, cont.id, "View Cont. Order"),
                {"ok": True},
            ))
        else:
            rows.append(_row(
                "05", "L5 Cont. Order", protocol, "N/A", "N/A",
                self._erp_pf_status_pill("missing", "Missing"),
                "Create Cont. Order",
                {"missing": True, "pending": True},
            ))

        # Activity and Assign User stay on Revise Pending Steps (Assign To).
        # They are not rows on this table.

        # 06 Quotation
        if self.env.context.get("erp_pf_anchor"):
            rows.append(_row(
                "06", "Quotation", "—", money, quote_plan,
                self._erp_pf_status_pill("missing", "Missing"),
                "Create quotation",
                {"missing": True, "pending": True},
            ))
        else:
            rows.append(_row(
                "06", "Quotation",
                html_escape(self.name or "—"),
                money, quote_plan,
                self._erp_pf_status_pill("created", "Created"),
                "Current quotation",
                {"ok": True},
            ))

        # 09 Invoice
        if invoices:
            inv = invoices[:1]
            inv_amt = sum(invoices.mapped("amount_total"))
            rows.append(_row(
                "07", "Invoice",
                html_escape(inv.name or inv.display_name or "—"),
                self._erp_pf_money(inv_amt), money,
                self._erp_pf_status_pill("created" if inv.state == "posted" else "pending", (inv.state or "draft").title()),
                self._erp_pf_link("account.move", inv.id, "View Invoice"),
                {"ok": True},
            ))
        else:
            rows.append(_row(
                "07", "Invoice", "—", "—", money,
                self._erp_pf_status_pill("missing", "Missing"),
                "Create invoice from quotation",
                {"missing": True, "pending": True},
            ))

        # 10 Payment — Amount = paid, Payment Plan = due
        pay_info = self._erp_so_payment_summary()
        paid_s = self._erp_pf_money(pay_info["paid"], zero_as_dash=False)
        due_s = self._erp_pf_money(pay_info["due"], zero_as_dash=True)
        pay_status_map = {
            "paid": ("created", "Fully Paid"),
            "partial": ("review", "Partially Paid"),
            "unpaid": ("pending", "Unpaid"),
            "missing": ("missing", "Missing"),
        }
        pill_key, pill_lbl = pay_status_map.get(
            pay_info["status_key"], ("pending", pay_info["status_label"])
        )
        pay_recs = pay_info["payments"]
        if pay_recs:
            ref = self._erp_pf_link(
                "account.payment",
                pay_recs[:1].id,
                "Paid %s" % paid_s,
            )
            action = self._erp_pf_link("account.payment", pay_recs[:1].id, "View Payment")
        elif pay_info["invoices"]:
            inv0 = pay_info["invoices"].filtered(lambda m: m.state == "posted")[:1] or pay_info["invoices"][:1]
            ref = "Paid %s" % paid_s
            action = self._erp_pf_link("account.move", inv0.id, "Register Payment") if inv0 else "Register Payment"
        else:
            ref = "—"
            action = "Create invoice first"
        rows.append(_row(
            "08", "Payment",
            ref,
            paid_s,
            due_s,
            self._erp_pf_status_pill(pill_key, pill_lbl),
            action,
            {
                "ok": pay_info["status_key"] == "paid",
                "pending": pay_info["status_key"] in ("unpaid", "partial"),
                "missing": pay_info["status_key"] == "missing",
                "review": pay_info["status_key"] == "partial",
            },
        ))

        return rows

    def _erp_so_ai_analysis(self, rows):
        missing = [r["step"] for r in rows if r.get("flags", {}).get("missing")]
        review = [r["step"] for r in rows if r.get("flags", {}).get("review")]
        pending = [r["step"] for r in rows if r.get("flags", {}).get("pending")]
        parts = []
        if missing:
            parts.append("<strong>Missing:</strong> %s." % html_escape(", ".join(missing)))
        if review:
            parts.append("<strong>To correct:</strong> %s." % html_escape(", ".join(review)))
        if pending:
            parts.append("<strong>Pending:</strong> %s." % html_escape(", ".join(pending)))
        if not parts:
            parts.append("All processflow steps look complete for this quotation.")
        else:
            nxt = (missing or review or pending or [None])[0]
            if nxt:
                parts.append("<strong>Next action:</strong> use <em>Revise Pending Steps</em> for <em>%s</em>." % html_escape(nxt))
        if self._erp_so_is_one_time():
            parts.append("One-time job: one Cont. Order is created.")
        return (
            '<div class="o_erp_pf_ai">'
            '<div class="o_erp_pf_ai_title">AI analysis</div>'
            '<div class="o_erp_pf_ai_body">%s</div></div>'
            % " ".join(parts)
        )

    def _build_erp_processflow_html(self):
        self.ensure_one()
        rows = self._erp_so_processflow_rows()
        active_sr = None
        for row in rows:
            flags = row.get("flags") or {}
            if flags.get("missing") or flags.get("pending") or flags.get("review"):
                active_sr = row["sr"]
                break
        body = []
        for row in rows:
            tr_cls = "o_erp_pf_row"
            if active_sr and row["sr"] == active_sr:
                tr_cls += " o_erp_pf_row_active"
            body.append(
                "<tr class='%s'>"
                "<td class='o_erp_pf_sr'>%s</td><td>%s</td><td>%s</td>"
                "<td>%s</td><td>%s</td>"
                "<td class='o_erp_pf_num'>%s</td><td class='o_erp_pf_num'>%s</td>"
                "<td>%s</td><td>%s</td></tr>"
                % (
                    tr_cls,
                    html_escape(row["sr"]),
                    html_escape(row["step"]),
                    row["ref"],
                    html_escape(row.get("scope") or "—"),
                    html_escape(row.get("freq") or "—"),
                    row["amount"],
                    row["plan"],
                    row["status"],
                    row["action"],
                )
            )
        task = self._erp_so_task()
        acts = self._erp_so_activities()
        open_acts = acts.filtered(
            lambda act: (getattr(act, "state", "") or "") not in ("done", "cancel")
        )
        primary = open_acts[:1] or acts[:1]
        user = (primary.user_id if primary else False) or (task.user_id if task else False)
        assign_html = (
            "<div class='o_erp_pf_assign'>Assign To: %s</div>"
            % html_escape(user.display_name if user else "—")
        )
        return (
            '<div class="o_erp_processflow" data-sale-id="%s">'
            "<style>"
            ".o_erp_pf_table{width:100%%;border-collapse:collapse;font-size:11px;line-height:1.2;}"
            ".o_erp_pf_table th,.o_erp_pf_table td{border:1px solid #8d969e;padding:2px 4px;vertical-align:middle;}"
            ".o_erp_pf_table th{font-size:10px;font-weight:600;white-space:nowrap;}"
            ".o_erp_pf_title{font-size:12px;font-weight:700;margin:0 0 4px 0;}"
            ".o_erp_pf_assign{font-size:12px;font-weight:600;margin:0 0 6px 0;}"
            "</style>"
            "%s"
            '<div class="o_erp_pf_title">Processflow Table</div>'
            '<table class="o_erp_pf_table"><thead><tr>'
            "<th>Sr.</th><th>Step / Record</th><th>Reference / Name</th>"
            "<th>Scope</th><th>Frequency</th>"
            "<th>Amount (AED)</th><th>Payment Plan</th><th>Status</th><th>Remarks / Action</th>"
            "</tr></thead><tbody>%s</tbody></table>%s</div>"
            % (
                self.id if isinstance(self.id, int) else 0,
                assign_html,
                "".join(body),
                self._erp_so_ai_analysis(rows),
            )
        )

    @api.depends(
        "name",
        "partner_id",
        "opportunity_id",
        "project_id",
        "amount_total",
        "cpabooks_billing_scope_id",
    )
    def _compute_erp_processflow_html(self):
        for order in self:
            order.erp_processflow_html = order._build_erp_processflow_html()

    def action_erp_so_open_processflow_wizard(self):
        self.ensure_one()
        wizard = self.env["erp.sale.processflow.wizard"].create({
            "sale_order_id": self.id,
            "step_key": "crm",
        })
        wizard._refresh_step_state()
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise Pending Steps"),
            "res_model": "erp.sale.processflow.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }
