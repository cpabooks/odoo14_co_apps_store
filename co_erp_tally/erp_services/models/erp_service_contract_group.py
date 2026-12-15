# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero, float_round, html_escape

from . import erp_service_unified_shell_common as _cp_shell_common

_CPSTMT_IBAN_COMPACT_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{10,34}$", re.I)


def _cpstmt_parse_labeled_bank_value(text):
    """Map messy company-form input (often 'Bank Name: …', 'IBAN: …' in wrong columns) to a semantic key."""
    t = (text or "").strip()
    if not t:
        return None, ""
    patterns = (
        (re.compile(r"(?i)^\s*bank\s*name\s*[:：]\s*(.+)$"), "bank_name"),
        (re.compile(r"(?i)^\s*account\s*name\s*[:：]\s*(.+)$"), "holder"),
        (re.compile(r"(?i)^\s*account\s*(?:no\.?|number)\s*[:：]\s*(.+)$"), "account"),
        (re.compile(r"(?i)^\s*iban\s*[:：]\s*(.+)$"), "iban"),
    )
    for rx, key in patterns:
        m = rx.match(t)
        if m:
            val = m.group(1).strip()
            if key == "account":
                val = re.sub(r"[\s\-]", "", val) or val
            elif key == "iban":
                val = re.sub(r"\s", "", val).upper()
            return key, val
    compact = re.sub(r"\s", "", t)
    if _CPSTMT_IBAN_COMPACT_RE.match(compact):
        return "iban", compact.upper()
    return None, t


def _cpstmt_slots_from_bank_field_values(field_to_default_key, get_value):
    """field_to_default_key: list of (field_name, default_slot). get_value(field_name) -> raw string."""
    slots = dict.fromkeys(("bank_name", "holder", "account", "iban", "address", "branch"), "")
    for field_name, default_key in field_to_default_key:
        raw = get_value(field_name)
        if not raw:
            continue
        raw = str(raw).strip()
        key, val = _cpstmt_parse_labeled_bank_value(raw)
        target = key or default_key
        if target == "account" and key is None:
            val = re.sub(r"[\s\-]", "", raw) if re.match(r"^[\d\s\-]+$", raw) else raw
        elif target == "iban" and key is None:
            c = re.sub(r"\s", "", raw)
            val = c.upper() if _CPSTMT_IBAN_COMPACT_RE.match(c) else raw
        slots[target] = val
    return slots


class ErpServiceContractGroup(models.Model):
    _name = "erp.service.contract.group"
    _description = "CPT Cont. Register Group"
    _order = "name, id"

    name = fields.Char(string="Group Name", compute="_compute_name", store=True)
    customer_group_id = fields.Many2one("res.partner.category", string="Customer Group", required=True, index=True)
    invoice_partner_id = fields.Many2one(
        "res.partner",
        string="Invoice On",
        domain=[("is_company", "=", True)],
        help="Customer that will receive the consolidated invoice for this group.",
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    active = fields.Boolean(default=True)

    contract_ids = fields.One2many("erp.service.contract", "contract_group_register_id", string="CPT")
    customer_ids = fields.Many2many("res.partner", compute="_compute_related_sets", string="Customers")
    contact_ids = fields.Many2many("res.partner", compute="_compute_related_sets", string="Contacts")
    project_ids = fields.Many2many("project.project", compute="_compute_related_sets", string="Projects")
    task_ids = fields.Many2many("project.task", compute="_compute_related_sets", string="Tasks")
    billing_line_ids = fields.Many2many("erp.service.contract.line", compute="_compute_related_sets", string="Contract Orders")
    invoice_ids = fields.Many2many("account.move", compute="_compute_related_sets", string="Invoices")

    contract_count = fields.Integer(compute="_compute_totals", store=True)
    customer_count = fields.Integer(compute="_compute_totals", store=True)
    contact_count = fields.Integer(compute="_compute_totals", store=True)
    project_count = fields.Integer(compute="_compute_totals", store=True)
    task_count = fields.Integer(compute="_compute_totals", store=True)
    billing_line_count = fields.Integer(compute="_compute_totals", store=True)
    invoice_count = fields.Integer(compute="_compute_totals", store=True)

    total_contract_amount = fields.Monetary(string="Total Contract Amount", compute="_compute_totals", store=True, currency_field="currency_id")
    total_paid_amount = fields.Monetary(string="Paid Amount", compute="_compute_totals", store=True, currency_field="currency_id")
    total_due_amount = fields.Monetary(string="Due Amount", compute="_compute_totals", store=True, currency_field="currency_id")
    total_yearly_amount = fields.Monetary(string="Yearly Amount", compute="_compute_totals", store=True, currency_field="currency_id")
    uninvoiced_amount = fields.Monetary(string="Uninvoiced Amount", compute="_compute_totals", store=True, currency_field="currency_id")
    next_invoice_due = fields.Date(string="Next Invoice Due", compute="_compute_totals", store=True)

    state_summary = fields.Char(string="State", compute="_compute_totals", store=True)
    summary_html = fields.Html(string="Summary", compute="_compute_summary_html", sanitize=False)
    currency_id = fields.Many2one("res.currency", compute="_compute_currency_id", store=True)

    _sql_constraints = [
        ("erp_service_contract_group_unique", "unique(customer_group_id, company_id)", "A CPT Cont. Register - Group already exists for this customer group and company."),
    ]

    @api.depends("customer_group_id.name")
    def _compute_name(self):
        for group in self:
            group.name = group.customer_group_id.name or _("Unnamed Group")

    @api.depends("company_id")
    def _compute_currency_id(self):
        for group in self:
            group.currency_id = group.company_id.currency_id

    @api.depends(
        "contract_ids",
        "contract_ids.customer_id",
        "contract_ids.client_contact_id",
        "contract_ids.project_ids",
        "contract_ids.source_project_id",
        "contract_ids.task_ids",
        "contract_ids.billing_line_ids",
        "contract_ids.billing_line_ids.invoice_id",
        "contract_ids.billing_line_ids.amount",
        "contract_ids.billing_line_ids.invoice_status",
        "contract_ids.contract_amount",
        "contract_ids.paid_amount",
        "contract_ids.due_amount",
        "contract_ids.yearly_amount",
        "contract_ids.next_invoice_due",
        "contract_ids.contract_status",
    )
    def _compute_totals(self):
        for group in self:
            contracts = group.contract_ids
            customers = contracts.mapped("customer_id")
            contacts = contracts.mapped("client_contact_id")
            projects = contracts.mapped("project_ids") | contracts.mapped("source_project_id")
            tasks = contracts.mapped("task_ids")
            billing_lines = contracts.mapped("billing_line_ids")
            invoices = billing_lines.mapped("invoice_id") | self.env["account.move"].search([("service_contract_group_id", "=", group.id)])
            due_dates = [due_date for due_date in contracts.mapped("next_invoice_due") if due_date]
            states = sorted(set(filter(None, contracts.mapped("contract_status"))))
            open_lines = billing_lines.filtered(lambda line: not line.invoice_id and line.invoice_status in ("draft", "manual"))
            group.contract_count = len(contracts)
            group.customer_count = len(customers)
            group.contact_count = len(contacts)
            group.project_count = len(projects)
            group.task_count = len(tasks)
            group.billing_line_count = len(billing_lines)
            group.invoice_count = len(invoices)
            group.total_contract_amount = sum(contracts.mapped("contract_amount"))
            group.total_paid_amount = sum(contracts.mapped("paid_amount"))
            group.total_due_amount = sum(contracts.mapped("due_amount"))
            group.total_yearly_amount = sum(contracts.mapped("yearly_amount"))
            group.uninvoiced_amount = sum(open_lines.mapped("amount"))
            group.next_invoice_due = min(due_dates) if due_dates else False
            group.state_summary = ", ".join(states) if states else "draft"

    @api.depends(
        "contract_ids",
        "contract_ids.customer_id",
        "contract_ids.client_contact_id",
        "contract_ids.project_ids",
        "contract_ids.source_project_id",
        "contract_ids.task_ids",
        "contract_ids.billing_line_ids",
        "contract_ids.billing_line_ids.invoice_id",
    )
    def _compute_related_sets(self):
        for group in self:
            contracts = group.contract_ids
            group.customer_ids = contracts.mapped("customer_id")
            group.contact_ids = contracts.mapped("client_contact_id")
            group.project_ids = contracts.mapped("project_ids") | contracts.mapped("source_project_id")
            group.task_ids = contracts.mapped("task_ids")
            group.billing_line_ids = contracts.mapped("billing_line_ids")
            group.invoice_ids = contracts.mapped("billing_line_ids.invoice_id") | self.env["account.move"].search([("service_contract_group_id", "=", group.id)])

    @api.depends(
        "name",
        "invoice_partner_id",
        "contract_count",
        "customer_count",
        "contact_count",
        "project_count",
        "task_count",
        "billing_line_count",
        "invoice_count",
        "total_contract_amount",
        "total_paid_amount",
        "total_due_amount",
        "total_yearly_amount",
        "uninvoiced_amount",
        "next_invoice_due",
        "state_summary",
        "customer_ids.name",
        "contact_ids.name",
    )
    def _compute_summary_html(self):
        for group in self:
            customer_names = ", ".join(group.customer_ids.mapped("display_name")[:8])
            contact_names = ", ".join(group.contact_ids.mapped("display_name")[:8])
            next_due = fields.Date.to_string(group.next_invoice_due) if group.next_invoice_due else "-"
            rows = [
                (_("Invoice On"), group.invoice_partner_id.display_name or "-"),
                (_("Customers"), "%s%s" % (group.customer_count, (" | " + customer_names) if customer_names else "")),
                (_("Contacts"), "%s%s" % (group.contact_count, (" | " + contact_names) if contact_names else "")),
                (_("CPT"), str(group.contract_count)),
                (_("Projects"), str(group.project_count)),
                (_("Tasks"), str(group.task_count)),
                (_("Contract Orders"), str(group.billing_line_count)),
                (_("Invoices"), str(group.invoice_count)),
                (_("State"), group.state_summary or "-"),
                (_("Next Invoice Due"), next_due),
            ]
            cells = "".join(
                "<tr><th style='text-align:left;padding:6px 10px 6px 0;'>%s</th><td style='padding:6px 0;'>%s</td></tr>"
                % (html_escape(label), html_escape(value))
                for label, value in rows
            )
            group.summary_html = (
                "<div class='o_group_summary'>"
                "<h3 style='margin:0 0 12px;'>%s</h3>"
                "<table class='table table-sm table-borderless'>%s</table>"
                "</div>"
            ) % (html_escape(group.name or ""), cells)

    @api.onchange("customer_group_id")
    def _onchange_customer_group_id(self):
        if self.customer_group_id and not self.invoice_partner_id:
            partner = self._guess_invoice_partner(self.contract_ids)
            self.invoice_partner_id = partner.id if partner else False

    @api.model
    def _guess_invoice_partner(self, contracts):
        partners = contracts.mapped("customer_id").mapped("commercial_partner_id").filtered(lambda partner: partner and partner.is_company)
        return partners[:1] if partners else self.env["res.partner"]

    @api.model
    def _prepare_group_vals_from_contract(self, contract):
        invoice_partner = self._guess_invoice_partner(contract)
        return {
            "customer_group_id": contract.customer_group_id.id,
            "company_id": contract.company_id.id,
            "invoice_partner_id": invoice_partner.id if invoice_partner else False,
        }

    @api.model
    def _find_or_create_from_contract(self, contract):
        self = self.sudo()
        if not contract.customer_group_id:
            return self.env["erp.service.contract.group"]
        group = self.search([
            ("customer_group_id", "=", contract.customer_group_id.id),
            ("company_id", "=", contract.company_id.id),
        ], limit=1)
        if not group:
            group = self.create(self._prepare_group_vals_from_contract(contract))
        elif not group.invoice_partner_id:
            invoice_partner = self._guess_invoice_partner(contract)
            if invoice_partner:
                group.write({"invoice_partner_id": invoice_partner.id})
        return group

    def _cleanup_empty_groups(self):
        empty_groups = self.filtered(lambda group: not group.contract_ids)
        if empty_groups:
            empty_groups.unlink()
        return True

    @api.model
    def _sync_groups_from_contracts(self):
        contracts = self.env["erp.service.contract"].with_context(active_test=False).search([("customer_group_id", "!=", False)])
        contracts._sync_group_register_link()
        return True

    @api.model
    def action_open_contract_group_register_with_sync(self):
        self._sync_groups_from_contracts()
        return self.env.ref("co_erp_tally.erp_service_contract_group_register_action").read()[0]

    def action_open_contracts(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_contract_register_action").read()[0]
        action["domain"] = [("contract_group_register_id", "=", self.id)]
        action["context"] = {"default_contract_group_register_id": self.id}
        action["name"] = _("CPT for %s") % self.name
        return action

    def action_open_projects(self):
        self.ensure_one()
        action = self.env.ref("project.open_view_project_all").read()[0]
        action["view_mode"] = "tree,form,kanban"
        action["domain"] = [("service_contract_id.contract_group_register_id", "=", self.id)]
        action["context"] = {"default_partner_id": self.invoice_partner_id.id}
        action["name"] = _("Projects for %s") % self.name
        return action

    def action_open_tasks(self):
        self.ensure_one()
        domain = [
            "|",
            ("service_contract_id.contract_group_register_id", "=", self.id),
            ("project_id.service_contract_id.contract_group_register_id", "=", self.id),
        ]
        tasks = self.env["project.task"].search(domain, order="id asc")
        return _cp_shell_common._cpabooks_task_window_action(
            self.env,
            tasks,
            _("Tasks for %s") % self.name,
        )

    def action_open_billing_lines(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_contract_line_action").read()[0]
        action["domain"] = [("contract_id.contract_group_register_id", "=", self.id)]
        action["context"] = {"search_default_group_customer_group": 1}
        action["name"] = _("Contract Orders for %s") % self.name
        return action

    def action_open_invoices(self):
        self.ensure_one()
        action = self.env.ref("account.action_move_out_invoice_type").read()[0]
        action["domain"] = [("service_contract_group_id", "=", self.id)]
        action["context"] = {"default_move_type": "out_invoice", "default_partner_id": self.invoice_partner_id.id}
        action["name"] = _("Invoices for %s") % self.name
        return action

    def action_create_group_invoice(self):
        self.ensure_one()
        if not self.invoice_partner_id:
            raise UserError(_("Set the Invoice On customer before creating a group invoice."))
        lines = self.billing_line_ids.filtered(lambda line: not line.invoice_id and line.invoice_status in ("draft", "manual"))
        if not lines:
            raise UserError(_("There are no uninvoiced contract orders available for this group."))
        income_account = lines[0]._get_income_account()
        contract_names = lines.mapped("contract_id.name")
        invoice_vals = {
            "move_type": "out_invoice",
            "partner_id": self.invoice_partner_id.id,
            "invoice_date": min(lines.mapped("invoice_due_date")) or fields.Date.context_today(self),
            "invoice_origin": ", ".join(contract_names[:6]) + ("..." if len(contract_names) > 6 else ""),
            "service_contract_group_id": self.id,
            "invoice_line_ids": [],
        }
        for line in lines.sorted(lambda rec: (rec.invoice_due_date or fields.Date.context_today(self), rec.contract_id.name or "", rec.sequence or 0)):
            description = "%s | %s | %s" % (
                line.name,
                line.contract_id.name or "",
                line.partner_id.display_name or line.contract_id.customer_id.display_name or "",
            )
            invoice_vals["invoice_line_ids"].append((0, 0, {
                "name": description,
                "quantity": 1.0,
                "price_unit": line.amount,
                "account_id": income_account.id,
            }))
        move_fields = self.env["account.move"]._fields
        payment_reference = "GRP/%s/%s" % (self.customer_group_id.name or "GROUP", fields.Date.context_today(self).strftime("%Y%m%d"))
        if "invoice_payment_ref" in move_fields:
            invoice_vals["invoice_payment_ref"] = payment_reference
        elif "payment_reference" in move_fields:
            invoice_vals["payment_reference"] = payment_reference
        invoice = self.env["account.move"].create(invoice_vals)
        lines.write({"invoice_id": invoice.id, "invoice_status": "draft"})
        return {
            "type": "ir.actions.act_window",
            "name": _("Invoice"),
            "res_model": "account.move",
            "res_id": invoice.id,
            "view_mode": "form",
            "target": "current",
        }


class ErpServiceContractGroupStatement(models.Model):
    _inherit = "erp.service.contract.group"

    statement_line_ids = fields.One2many(
        "erp.service.contract.statement.line",
        "group_id",
        string="Contractual Statement",
    )

    def action_open_statement_group_form(self):
        """Open the customer-group statement workspace (CPT Register - Group form)."""
        self.ensure_one()
        form_view = self.env.ref(
            "co_erp_tally.erp_service_contract_group_form_view",
            raise_if_not_found=False,
        )
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "erp.service.contract.group",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(form_view.id, "form")] if form_view else [(False, "form")],
            "target": "current",
        }

    def action_open_statement_form(self, statement_type="full"):
        """Open statement form first; user downloads PDF/Excel from form buttons."""
        self.ensure_one()
        if not self.statement_line_ids:
            self.action_reset_contractual_statement_direct()
        action = self.action_open_statement_group_form()
        action["name"] = self._statement_report_title(statement_type)
        ctx = dict(self.env.context)
        ctx["cpabooks_statement_type"] = statement_type
        ctx["statement_type"] = statement_type
        action["context"] = ctx
        return action

    def action_reset_contractual_statement(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Reset Contractual Statement"),
            "res_model": "erp.service.contract.statement.reset.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_group_id": self.id,
                "default_until_date": fields.Date.context_today(self),
            },
        }

    def _statement_payment_ref(self, invoice):
        if not invoice:
            return ""
        for field_name in ("payment_reference", "invoice_payment_ref", "ref"):
            if field_name in invoice._fields and invoice[field_name]:
                return invoice[field_name]
        return ""

    def _statement_invoice_ref(self, invoice):
        if not invoice:
            return ""
        return invoice.name or invoice.payment_reference if "payment_reference" in invoice._fields else invoice.name or ""

    def _statement_payment_date(self, invoice):
        if not invoice:
            return False
        try:
            payments = invoice._get_reconciled_payments()
            payment_dates = [payment.date for payment in payments if payment.date]
            return max(payment_dates) if payment_dates else False
        except Exception:
            return False

    def _statement_aging_days(self, aging_date, due_amount):
        if not aging_date or due_amount <= 0:
            return 0
        today = fields.Date.context_today(self)
        aging_date = fields.Date.from_string(aging_date)
        return max((today - aging_date).days, 0)

    def _statement_vals_from_line(self, billing_line, sequence, remarks=False):
        contract = billing_line.contract_id
        invoice = billing_line.invoice_id
        invoice_amount = billing_line.invoice_amount or (invoice.amount_total if invoice else 0.0)
        payment_amount = billing_line.payment_amount or (max((invoice.amount_total or 0.0) - (invoice.amount_residual or 0.0), 0.0) if invoice else 0.0)
        due_amount = max((invoice_amount or billing_line.amount or 0.0) - payment_amount, 0.0)
        aging_date = invoice.invoice_date if invoice else billing_line.invoice_due_date
        contract_scope = contract.contract_scope_id.display_name if contract.contract_scope_id else ""
        return {
            "sequence": sequence,
            "contract_id": contract.id,
            "contract_order_line_id": billing_line.id,
            "invoice_id": invoice.id if invoice else False,
            "contract_no": contract.name or "",
            "contract_date": contract.contract_start_date,
            "contract_amount": contract.contract_amount,
            "customer_name": contract.customer_id.display_name or billing_line.partner_id.display_name or "",
            "scope_name": contract_scope or getattr(billing_line, "contract_scope", "") or "",
            "contract_order_ref": billing_line.name or "",
            "contract_order_amount": billing_line.amount,
            "work_status": dict(billing_line._fields["invoice_status"].selection).get(billing_line.invoice_status, billing_line.invoice_status or ""),
            "invoice_date": invoice.invoice_date if invoice else False,
            "invoice_ref": self._statement_invoice_ref(invoice),
            "invoice_amount": invoice_amount,
            "payment_amount": payment_amount,
            "payment_date": self._statement_payment_date(invoice),
            "payment_ref": self._statement_payment_ref(invoice),
            "due_amount": due_amount,
            "aging_days": self._statement_aging_days(aging_date, due_amount),
            "currency_id": billing_line.currency_id.id or contract.currency_id.id or self.env.company.currency_id.id,
            "remarks": remarks or "",
        }

    def _statement_scope(self):
        scope = self.env.context.get("cpabooks_statement_scope") or {}
        return scope if isinstance(scope, dict) else {}

    def _statement_report_lines(self, statement_type="full"):
        self.ensure_one()
        lines = self.statement_line_ids
        scope = self._statement_scope()
        contract_ids = scope.get("contract_ids") or []
        if contract_ids:
            lines = lines.filtered(lambda line: line.contract_id.id in contract_ids)

        if statement_type == "due":
            lines = lines.filtered(lambda line: line.due_amount > 0)
        elif statement_type == "in_progress":
            active_contract_statuses = ("draft", "active", "in_progress", "on_going", "hold")
            open_invoice_statuses = ("draft", "open", "manual")
            lines = lines.filtered(
                lambda line: (
                    (line.contract_id and line.contract_id.contract_status in active_contract_statuses)
                    or (
                        line.contract_order_line_id
                        and line.contract_order_line_id.invoice_status in open_invoice_statuses
                    )
                )
            )
        elif statement_type == "partner_customer":
            partner_id = scope.get("partner_id")
            if partner_id:
                partner = self.env["res.partner"].browse(partner_id).exists()
                commercial_id = partner.commercial_partner_id.id if partner else False
                if commercial_id:
                    lines = lines.filtered(
                        lambda line: (
                            (
                                line.contract_id.customer_id
                                and line.contract_id.customer_id.commercial_partner_id.id == commercial_id
                            )
                            or (
                                line.contract_order_line_id.partner_id
                                and line.contract_order_line_id.partner_id.commercial_partner_id.id == commercial_id
                            )
                        )
                    )
        elif statement_type == "partners_partner":
            partners_partner_ids = scope.get("partners_partner_ids") or []
            if partners_partner_ids:
                lines = lines.filtered(
                    lambda line: (
                        line.contract_id.erp_partners_partner_id.id in partners_partner_ids
                        or any(
                            task.erp_partners_partner_id.id in partners_partner_ids
                            for task in line.contract_id.task_ids
                        )
                    )
                )
        return lines

    def _statement_report_currency(self, statement_lines):
        self.ensure_one()
        currencies = statement_lines.mapped("currency_id")
        return currencies if len(currencies) == 1 else self.env.company.currency_id

    def _statement_bank_detail_lines(self):
        """Bank lines for PDF/XLSX — same data as invoices/quotations where possible.

        Priority: (1) ``company.bank_details`` if present (e.g. KCS-style), (2) company
        report fields ``bank_name`` / ``bank_account_number`` / … on ``res.company``
        (professional templates / company settings), (3) standard ``partner_id.bank_ids``.
        """
        self.ensure_one()
        company = self.company_id
        partner = company.partner_id

        def _row(bank_name="", holder="", account="", iban="", address="", branch=""):
            return {
                "bank_name": (bank_name or "").strip(),
                "holder": (holder or "").strip(),
                "account": (account or "").strip(),
                "iban": (iban or "").strip(),
                "address": (address or "").strip(),
                "branch": (branch or "").strip(),
            }

        rows = []
        holder_default = (partner.name or company.name or "").strip()
        bank_field_specs = [
            ("bank_name", "bank_name"),
            ("bank_account_number", "account"),
            ("bank_iban_number", "iban"),
            ("bank_address", "address"),
            ("bank_branch", "branch"),
        ]

        bank_details_recs = self.env["bank.details"].browse()
        if "bank_details" in company._fields:
            try:
                with self.env.cr.savepoint():
                    bank_details_recs = company.bank_details
            except Exception:
                bank_details_recs = self.env["bank.details"].browse()
        if bank_details_recs:
            for rec in bank_details_recs:
                pairs = [(f, k) for f, k in bank_field_specs if hasattr(rec, f)]
                slots = _cpstmt_slots_from_bank_field_values(
                    pairs,
                    lambda fn: getattr(rec, fn, "") or "",
                )
                rows.append(_row(**slots))

        if not rows:
            pairs = [(f, k) for f, k in bank_field_specs if f in company._fields]
            if pairs and any((company[f] or "").strip() for f, _ in pairs):
                slots = _cpstmt_slots_from_bank_field_values(
                    pairs,
                    lambda fn: company[fn],
                )
                rows.append(_row(**slots))

        if not rows and partner and partner.bank_ids:
            Bank = self.env["res.partner.bank"]
            banks = partner.bank_ids
            if "sequence" in Bank._fields:
                banks = banks.sorted(lambda b: (b.sequence or 0, b.id))
            else:
                banks = banks.sorted(lambda b: b.id)
            for rec in banks:
                if rec.bank_id:
                    bank_name = rec.bank_id.name or ""
                elif "main_bank_id" in rec._fields and rec.main_bank_id:
                    bank_name = rec.main_bank_id.display_name or ""
                else:
                    bank_name = ""
                iban = (rec.iban or "").strip() if "iban" in rec._fields else ""
                rows.append(
                    _row(
                        bank_name,
                        rec.acc_holder_name or holder_default,
                        rec.acc_number or "",
                        iban,
                        "",
                        "",
                    )
                )

        return [r for r in rows if any(r.values())]

    def _statement_net_due_words(self, statement_lines):
        """Phrase for PDF footer, e.g. Net due amount four hundred dirhams only."""
        self.ensure_one()
        currency = self._statement_report_currency(statement_lines)
        digits = currency.decimal_places
        total = float_round(sum(statement_lines.mapped("due_amount")), precision_digits=digits)
        if float_is_zero(total, precision_digits=digits):
            return _("Amount in word: Net due amount zero dirhams only")
        text = currency.amount_to_text(total).strip().lower()
        for suffix in (" and zero fils", " and zero fil", " and no fils", " and no fil"):
            if text.endswith(suffix):
                text = text[: -len(suffix)].strip()
        if text.endswith(" only"):
            text = text[: -len(" only")].strip()
        return _("Amount in word: Net due amount %s only") % text

    def _statement_report_title(self, statement_type="full"):
        today = fields.Date.context_today(self)
        date_text = fields.Date.to_string(today)
        titles = {
            "due": _("Due Statement as of %s"),
            "in_progress": _("In Progress Statement as of %s"),
            "partner_customer": _("Partner Customer Statement as of %s"),
            "partners_partner": _("Partner's Partner Statement as of %s"),
        }
        if statement_type in titles:
            return titles[statement_type] % date_text
        return _("Statement as of %s") % date_text

    def action_reset_contractual_statement_direct(self, until_date=False, billing_lines=None):
        StatementLine = self.env["erp.service.contract.statement.line"]
        cutoff_date = until_date or fields.Date.context_today(self)
        for group in self:
            old_remarks = {
                line.contract_order_line_id.id: line.remarks
                for line in group.statement_line_ids
                if line.contract_order_line_id and line.remarks
            }
            group.statement_line_ids.unlink()
            sequence = 1
            if billing_lines is None:
                billing_lines = group.billing_line_ids
            billing_lines = billing_lines.filtered(lambda line: line.invoice_due_date and line.invoice_due_date <= cutoff_date)
            for billing_line in billing_lines.sorted(lambda line: (
                line.contract_id.name or "",
                line.invoice_due_date or fields.Date.context_today(self),
                line.sequence or 0,
                line.id,
            )):
                vals = group._statement_vals_from_line(billing_line, sequence, old_remarks.get(billing_line.id))
                vals["group_id"] = group.id
                StatementLine.create(vals)
                sequence += 1
        return True

    def action_statement_create_selected_invoices(self):
        for group in self:
            lines = group.statement_line_ids.filtered(lambda line: line.selected and line.contract_order_line_id and not line.invoice_id)
            if lines:
                lines.mapped("contract_order_line_id").action_create_selected_invoices()
                group.action_reset_contractual_statement_direct()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_statement_register_selected_payments(self):
        for group in self:
            lines = group.statement_line_ids.filtered(lambda line: line.selected and line.contract_order_line_id and line.invoice_id)
            if lines:
                lines.mapped("contract_order_line_id").action_register_selected_payments()
                group.action_reset_contractual_statement_direct()
        return {"type": "ir.actions.client", "tag": "reload"}

    def _statement_report_action(self, statement_type="full"):
        self.ensure_one()
        if not self.statement_line_ids:
            self.action_reset_contractual_statement_direct()
        return self.env.ref("co_erp_tally.action_report_erp_service_contractual_statement").with_context(
            statement_type=statement_type,
        ).report_action(self)

    def action_print_contractual_statement(self):
        return self._statement_report_action("full")

    def action_print_due_statement(self):
        return self._statement_report_action("due")

    def _statement_excel_action(self, statement_type="full"):
        self.ensure_one()
        if not self.statement_line_ids:
            self.action_reset_contractual_statement_direct()
        return {
            "type": "ir.actions.act_url",
            "url": "/erp_services/contractual_statement_xlsx/%s/%s" % (self.id, statement_type),
            "target": "self",
        }

    def action_export_full_statement_excel(self):
        return self._statement_excel_action("full")

    def action_export_due_statement_excel(self):
        return self._statement_excel_action("due")
