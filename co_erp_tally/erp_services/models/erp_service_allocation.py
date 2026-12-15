# -*- coding: utf-8 -*-

from odoo import _, api, fields, models, tools
from odoo.exceptions import ValidationError


class ErpServiceIncomeSource(models.Model):
    _name = "erp.service.income.source"
    _description = "ERP Service Income Source"
    _auto = False
    _rec_name = "name"
    _order = "table_name, source_date desc, id desc"

    name = fields.Char(readonly=True)
    table_name = fields.Char(string="Table", readonly=True)
    source_name = fields.Char(string="Income Head", readonly=True)
    income_type = fields.Selection(
        [("contract_order", "Cont. Order"), ("invoice", "Invoice")],
        readonly=True,
    )
    source_model = fields.Char(readonly=True)
    source_res_id = fields.Integer(readonly=True)
    source_date = fields.Date(readonly=True)
    amount = fields.Float(readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)

    @api.model
    def _source_id(self, model_name, res_id):
        res_id = int(res_id or 0)
        if res_id <= 0:
            return False
        if model_name == "erp.service.contract.line":
            return res_id
        return False

    @api.model
    def _browse_existing_source(self, source_id):
        source = self.browse(source_id)
        return source if source.exists() else self.browse()

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW erp_service_income_source AS (
                SELECT
                    line.id AS id,
                    CONCAT_WS(
                        ' | ',
                        COALESCE(NULLIF(line.name, ''), NULLIF(line.contract_scope, ''), contract.name),
                        to_char(COALESCE(line.amount, 0), 'FM999,999,990.00')
                    ) AS name,
                    'L4 Cont. Order'::varchar AS table_name,
                    COALESCE(NULLIF(line.contract_scope, ''), NULLIF(line.name, ''), contract.name) AS source_name,
                    'contract_order'::varchar AS income_type,
                    'erp.service.contract.line'::varchar AS source_model,
                    line.id AS source_res_id,
                    COALESCE(line.esd_payment_date, line.invoice_due_date) AS source_date,
                    line.amount AS amount,
                    contract.company_id AS company_id
                FROM erp_service_contract_line line
                JOIN erp_service_contract contract ON contract.id = line.contract_id
                LEFT JOIN res_partner partner ON partner.id = line.partner_id
                WHERE line.invoice_status != 'cancelled'
            )
        """)


class ErpServiceIncomeExpenseAllocation(models.Model):
    _name = "erp.service.income.expense.allocation"
    _description = "Income Expense Allocation"
    _order = "allocation_date desc, id desc"

    name = fields.Char(compute="_compute_name", store=True)
    allocation_date = fields.Date(default=fields.Date.context_today, required=True)
    expense_line_id = fields.Many2one("erp.service.spt.line", string="Expense", required=True, ondelete="cascade")
    income_type = fields.Selection(
        [("all", "All"), ("contract_order", "Cont. Order"), ("invoice", "Invoice")],
        default="contract_order",
        required=True,
    )
    contract_line_id = fields.Many2one(
        "erp.service.contract.line",
        string="Income Cont. Order",
        domain="[('invoice_status', '!=', 'cancelled')]",
        context={
            "tree_view_ref": "co_erp_tally.erp_service_contract_line_income_allocation_tree_view",
            "search_view_ref": "co_erp_tally.erp_service_contract_line_income_allocation_search_view",
        },
    )
    invoice_id = fields.Many2one(
        "account.move",
        string="Income Invoice",
        domain="[('move_type', 'in', ('out_invoice', 'out_refund')), ('state', '!=', 'cancel')]",
    )
    income_source_id = fields.Many2one(
        "erp.service.income.source",
        string="Income Source",
        compute="_compute_income_source_id",
        inverse="_inverse_income_source_id",
        readonly=False,
        domain="[('income_type', '=', 'contract_order')]",
        help="Select a CPT L2 Cont. Order income line (name and amount shown).",
    )
    currency_id = fields.Many2one(related="expense_line_id.currency_id", readonly=True)
    amount = fields.Monetary(required=True, currency_field="currency_id")
    note = fields.Char()
    income_date = fields.Date(compute="_compute_income_values", store=True)
    income_amount = fields.Monetary(compute="_compute_income_values", currency_field="currency_id")
    income_allocated_amount = fields.Monetary(compute="_compute_income_values", currency_field="currency_id")
    income_unallocated_amount = fields.Monetary(compute="_compute_income_values", currency_field="currency_id")

    @api.depends("expense_line_id", "contract_line_id", "invoice_id", "amount")
    def _compute_name(self):
        for rec in self:
            income = rec.contract_line_id.name if rec.contract_line_id else rec.invoice_id.name
            rec.name = "%s -> %s" % (rec.expense_line_id.name or _("Expense"), income or _("Income"))

    @api.depends("contract_line_id", "invoice_id")
    def _compute_income_source_id(self):
        Source = self.env["erp.service.income.source"]
        for rec in self:
            source_id = False
            if rec.contract_line_id:
                source_id = Source._source_id("erp.service.contract.line", rec.contract_line_id.id)
            rec.income_source_id = Source._browse_existing_source(source_id)

    def _inverse_income_source_id(self):
        for rec in self:
            rec._apply_income_source()

    def _apply_income_source(self):
        for rec in self:
            source = rec.income_source_id
            if not source or not source.exists():
                rec.contract_line_id = False
                rec.invoice_id = False
                continue
            if source.source_model == "erp.service.contract.line":
                rec.income_type = "contract_order"
                rec.contract_line_id = source.source_res_id
                rec.invoice_id = False
            elif source.source_model == "account.move":
                rec.income_type = "invoice"
                rec.invoice_id = source.source_res_id
                rec.contract_line_id = False

    @api.depends("income_type", "contract_line_id", "invoice_id", "amount")
    def _compute_income_values(self):
        grouped_contracts = {rec.contract_line_id.id for rec in self if rec.contract_line_id}
        grouped_invoices = {rec.invoice_id.id for rec in self if rec.invoice_id}
        Allocation = self.env["erp.service.income.expense.allocation"]
        contract_alloc = {}
        invoice_alloc = {}
        if grouped_contracts:
            data = Allocation.read_group(
                [("contract_line_id", "in", list(grouped_contracts))],
                ["amount:sum"],
                ["contract_line_id"],
            )
            contract_alloc = {row["contract_line_id"][0]: row["amount"] for row in data if row.get("contract_line_id")}
        if grouped_invoices:
            data = Allocation.read_group(
                [("invoice_id", "in", list(grouped_invoices))],
                ["amount:sum"],
                ["invoice_id"],
            )
            invoice_alloc = {row["invoice_id"][0]: row["amount"] for row in data if row.get("invoice_id")}
        for rec in self:
            if rec.contract_line_id:
                amount = rec.contract_line_id.amount or 0.0
                allocated = contract_alloc.get(rec.contract_line_id.id, 0.0)
                rec.income_date = rec.contract_line_id.esd_payment_date or rec.contract_line_id.invoice_due_date
                rec.income_amount = amount
                rec.income_allocated_amount = allocated
                rec.income_unallocated_amount = amount - allocated
            elif rec.invoice_id:
                sign = -1.0 if rec.invoice_id.move_type == "out_refund" else 1.0
                amount = sign * float(rec.invoice_id.amount_total_signed or rec.invoice_id.amount_total or 0.0)
                allocated = invoice_alloc.get(rec.invoice_id.id, 0.0)
                rec.income_date = rec.invoice_id.esd_payment_date or rec.invoice_id.invoice_date
                rec.income_amount = amount
                rec.income_allocated_amount = allocated
                rec.income_unallocated_amount = amount - allocated
            else:
                rec.income_date = False
                rec.income_amount = 0.0
                rec.income_allocated_amount = 0.0
                rec.income_unallocated_amount = 0.0

    @api.onchange("income_type")
    def _onchange_income_type(self):
        for rec in self:
            if rec.income_type == "contract_order":
                rec.invoice_id = False
            elif rec.income_type == "invoice":
                rec.contract_line_id = False

    @api.onchange("contract_line_id")
    def _onchange_contract_line_id(self):
        for rec in self:
            if rec.contract_line_id:
                rec.income_type = "contract_order"
                rec.invoice_id = False
        self._suggest_allocation_amount_from_income()

    @api.onchange("income_source_id")
    def _onchange_income_source_id(self):
        self._apply_income_source()
        self._suggest_allocation_amount_from_income()

    def _suggest_allocation_amount_from_income(self):
        for rec in self:
            if not rec.contract_line_id and not rec.invoice_id:
                continue
            expense_left = 0.0
            if rec.expense_line_id:
                expense_left = rec.expense_line_id.unallocated_expense_amount
                if not expense_left and rec.expense_line_id.amount:
                    allocated = sum(rec.expense_line_id.allocation_ids.mapped("amount"))
                    expense_left = (rec.expense_line_id.amount or 0.0) - allocated
            income_left = rec.income_unallocated_amount or 0.0
            suggested = min(
                [value for value in (expense_left, income_left) if value > 0],
                default=expense_left or income_left,
            )
            if suggested > 0 and (not rec.amount or rec.amount <= 0):
                rec.amount = suggested

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        expense_line_id = self.env.context.get("default_expense_line_id")
        if expense_line_id and "amount" in fields_list and not res.get("amount"):
            line = self.env["erp.service.spt.line"].browse(expense_line_id).exists()
            if line:
                res["amount"] = line.unallocated_expense_amount or line.amount or 0.0
        return res

    @api.constrains("income_type", "contract_line_id", "invoice_id", "amount")
    def _check_allocation(self):
        for rec in self:
            if rec.amount <= 0:
                raise ValidationError(_("Allocation amount must be greater than zero."))
            if rec.income_type == "contract_order" and not rec.contract_line_id:
                raise ValidationError(_("Select an income Cont. Order."))
            if rec.income_type == "invoice" and not rec.invoice_id:
                raise ValidationError(_("Select an income Invoice."))
            if rec.income_type == "all" and not (rec.contract_line_id or rec.invoice_id):
                raise ValidationError(_("Select an income Cont. Order or an income Invoice."))
            if rec.contract_line_id and rec.invoice_id:
                raise ValidationError(_("Select either an income Cont. Order or an income Invoice, not both."))


class ErpServiceSptLineAllocation(models.Model):
    _inherit = "erp.service.spt.line"

    allocation_ids = fields.One2many(
        "erp.service.income.expense.allocation",
        "expense_line_id",
        string="Income Allocations",
    )
    allocated_income_amount = fields.Monetary(
        string="Allocated Income",
        compute="_compute_allocation_amounts",
        currency_field="currency_id",
        store=True,
    )
    unallocated_expense_amount = fields.Monetary(
        string="Unallocated Expense",
        compute="_compute_allocation_amounts",
        currency_field="currency_id",
        store=True,
    )

    @api.depends("amount", "allocation_ids.amount")
    def _compute_allocation_amounts(self):
        for line in self:
            allocated = sum(line.allocation_ids.mapped("amount"))
            line.allocated_income_amount = allocated
            line.unallocated_expense_amount = (line.amount or 0.0) - allocated

    def action_open_income_allocations(self):
        self.ensure_one()
        tree_view = self.env.ref(
            "co_erp_tally.erp_service_spt_line_income_allocation_tree_view"
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("%s / Income Allocations") % self.display_name,
            "res_model": "erp.service.income.expense.allocation",
            "view_mode": "tree",
            "views": [(tree_view.id, "tree")],
            "domain": [("expense_line_id", "=", self.id)],
            "context": {
                "default_expense_line_id": self.id,
                "default_amount": self.unallocated_expense_amount or self.amount,
            },
            "target": "current",
        }


class AccountMoveIncomeAllocation(models.Model):
    _inherit = "account.move"

    income_allocation_ids = fields.One2many("erp.service.income.expense.allocation", "invoice_id")
    allocated_expense_amount = fields.Monetary(
        compute="_compute_income_allocation_amounts",
        currency_field="currency_id",
        string="Allocated Expenses",
    )
    unallocated_income_amount = fields.Monetary(
        compute="_compute_income_allocation_amounts",
        currency_field="currency_id",
        string="Unallocated Income",
    )

    @api.depends("amount_total", "amount_total_signed", "income_allocation_ids.amount")
    def _compute_income_allocation_amounts(self):
        for move in self:
            sign = -1.0 if move.move_type == "out_refund" else 1.0
            income_amount = sign * float(move.amount_total_signed or move.amount_total or 0.0)
            allocated = sum(move.income_allocation_ids.mapped("amount"))
            move.allocated_expense_amount = allocated
            move.unallocated_income_amount = income_amount - allocated

    def action_open_expense_allocations(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Expense Allocations"),
            "res_model": "erp.service.income.expense.allocation",
            "view_mode": "tree,form",
            "domain": [("invoice_id", "=", self.id)],
            "context": {
                "default_income_type": "invoice",
                "default_invoice_id": self.id,
                "default_amount": self.unallocated_income_amount,
            },
            "target": "current",
        }


class ErpServiceContractLineIncomeAllocation(models.Model):
    _inherit = "erp.service.contract.line"

    contract_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        compute="_compute_contract_scope_id",
        inverse="_inverse_contract_scope_id",
        store=True,
        readonly=False,
    )
    income_allocation_ids = fields.One2many("erp.service.income.expense.allocation", "contract_line_id")
    allocated_expense_amount = fields.Monetary(
        compute="_compute_income_allocation_amounts",
        currency_field="currency_id",
        string="Allocated Expenses",
    )
    unallocated_income_amount = fields.Monetary(
        compute="_compute_income_allocation_amounts",
        currency_field="currency_id",
        string="Unallocated Income",
    )

    @api.depends("contract_id", "contract_id.contract_scope_id")
    def _compute_contract_scope_id(self):
        for line in self:
            line.contract_scope_id = line.contract_id.contract_scope_id

    def _inverse_contract_scope_id(self):
        for line in self.filtered("contract_id"):
            scope = line.contract_scope_id
            if line.contract_id.contract_scope_id == scope:
                continue
            line.contract_id.write({"contract_scope_id": scope.id if scope else False})

    def name_get(self):
        if self.env.context.get('payment_plan_cpt2_display'):
            result = []
            for line in self:
                label = (line.project_id.name or line.name or _("CPT Cont. Order")).strip()
                result.append((line.id, label))
            return result
        result = []
        for line in self:
            head = (line.name or line.contract_scope or line.contract_name or "").strip()
            if line.amount:
                amount_label = "{:,.2f}".format(line.amount)
                label = "%s | %s" % (head, amount_label) if head else amount_label
            else:
                label = head or _("CPT Cont. Order")
            result.append((line.id, label))
        return result

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = list(args or [])
        if self.env.context.get('payment_plan_cpt2_display') and name:
            domain = [
                "|",
                "|",
                ("project_id.name", operator, name),
                ("name", operator, name),
                ("contract_name", operator, name),
            ]
            records = self.search(args + domain, limit=limit)
            return records.name_get()
        if name:
            domain = [
                "|", "|", "|", "|", "|", "|", "|",
                ("name", operator, name),
                ("contract_name", operator, name),
                ("contract_scope", operator, name),
                ("contract_scope_id", operator, name),
                ("partner_id", operator, name),
                ("customer_group_id", operator, name),
                ("project_id", operator, name),
                ("contract_id", operator, name),
            ]
            records = self.search(args + domain, limit=limit)
        else:
            records = self.search(args, limit=limit)
        return records.name_get()

    @api.depends("amount", "income_allocation_ids.amount")
    def _compute_income_allocation_amounts(self):
        for line in self:
            allocated = sum(line.income_allocation_ids.mapped("amount"))
            line.allocated_expense_amount = allocated
            line.unallocated_income_amount = (line.amount or 0.0) - allocated

    def action_open_expense_allocations(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Expense Allocations"),
            "res_model": "erp.service.income.expense.allocation",
            "view_mode": "tree,form",
            "domain": [("contract_line_id", "=", self.id)],
            "context": {
                "default_income_type": "contract_order",
                "default_contract_line_id": self.id,
                "default_amount": self.unallocated_income_amount,
            },
            "target": "current",
        }
