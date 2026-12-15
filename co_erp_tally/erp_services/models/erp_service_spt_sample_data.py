# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

SPT_DEMO_VENDOR_PREFIX = "SPT Demo Vendor —"
SPT_DEMO_PROFILES = [
    {
        "suffix": "family_rent",
        "expense": "GT Family Expenses",
        "vendor": "%s Family Rent" % SPT_DEMO_VENDOR_PREFIX,
        "amount": 12000.0,
        "frequency": "quarterly",
        "forecast_months": 12,
        "create_bill": True,
        "create_allocation": True,
    },
    {
        "suffix": "office",
        "expense": "GT Office Expenses",
        "vendor": "%s Office" % SPT_DEMO_VENDOR_PREFIX,
        "amount": 4500.0,
        "frequency": "monthly",
        "forecast_months": 6,
        "create_bill": True,
        "create_allocation": False,
    },
    {
        "suffix": "server",
        "expense": "GT Server Expenses",
        "vendor": "%s Cloud Host" % SPT_DEMO_VENDOR_PREFIX,
        "amount": 8000.0,
        "frequency": "yearly",
        "forecast_months": 24,
        "create_bill": True,
        "create_allocation": False,
    },
    {
        "suffix": "vehicle",
        "expense": "GT Vehicle Expenses",
        "vendor": "%s Fleet" % SPT_DEMO_VENDOR_PREFIX,
        "amount": 2500.0,
        "frequency": "monthly",
        "forecast_months": 6,
        "create_bill": False,
        "create_allocation": True,
    },
    {
        "suffix": "license",
        "expense": "GT License Expenses",
        "vendor": "%s Software" % SPT_DEMO_VENDOR_PREFIX,
        "amount": 15000.0,
        "frequency": "one_time",
        "forecast_months": 1,
        "create_bill": False,
        "create_allocation": False,
    },
]


class ErpServiceSptSampleData(models.Model):
    _inherit = "erp.service.spt"

    is_sample_data = fields.Boolean(copy=False, index=True)

    @api.model
    def _spt_demo_get_expense_type(self, name):
        self.env["erp.service.expense.type"].ensure_default_expense_types()
        return self.env["erp.service.expense.type"].search([("name", "=", name)], limit=1)

    @api.model
    def _spt_demo_get_or_create_vendor(self, name):
        partner = self.env["res.partner"].search([("name", "=", name)], limit=1)
        if partner:
            return partner
        return self.env["res.partner"].create({
            "name": name,
            "supplier_rank": 1,
        })

    @api.model
    def _spt_demo_cpt_contract_lines(self, limit=5):
        ContractLine = self.env["erp.service.contract.line"]
        sample_lines = ContractLine.search([
            ("contract_id.is_sample_data", "=", True),
            ("invoice_status", "!=", "cancelled"),
            ("amount", ">", 0),
        ], order="invoice_due_date asc, id asc", limit=limit)
        if sample_lines:
            return sample_lines
        return ContractLine.search([
            ("invoice_status", "!=", "cancelled"),
            ("amount", ">", 0),
        ], order="invoice_due_date asc, id asc", limit=limit)

    @api.model
    def _spt_demo_create_allocation(self, expense_line, contract_line):
        if not expense_line or not contract_line:
            return self.env["erp.service.income.expense.allocation"]
        amount = min(expense_line.amount or 0.0, contract_line.amount or 0.0)
        if not amount:
            return self.env["erp.service.income.expense.allocation"]
        existing = self.env["erp.service.income.expense.allocation"].search([
            ("expense_line_id", "=", expense_line.id),
            ("contract_line_id", "=", contract_line.id),
        ], limit=1)
        if existing:
            return existing
        return self.env["erp.service.income.expense.allocation"].create({
            "expense_line_id": expense_line.id,
            "income_type": "contract_order",
            "contract_line_id": contract_line.id,
            "amount": amount,
            "allocation_date": fields.Date.context_today(self),
            "note": "SPT demo allocation",
        })

    @api.model
    def action_load_spt_demo_data_global(self):
        self = self.sudo()
        today = fields.Date.context_today(self)
        created_registers = self.browse()
        created_lines = self.env["erp.service.spt.line"].browse()
        created_bills = self.env["account.move"].browse()
        created_allocations = self.env["erp.service.income.expense.allocation"].browse()
        cpt_lines = self._spt_demo_cpt_contract_lines(limit=5)
        cpt_index = 0

        for index, profile in enumerate(SPT_DEMO_PROFILES, start=1):
            expense_type = self._spt_demo_get_expense_type(profile["expense"])
            if not expense_type:
                continue
            vendor = self._spt_demo_get_or_create_vendor(profile["vendor"])
            start_date = today + relativedelta(days=index - 1)
            end_date = start_date + relativedelta(months=profile["forecast_months"], days=-1)
            register = self.create({
                "expense_type_id": expense_type.id,
                "partner_id": vendor.id,
                "total_amount": profile["amount"],
                "start_date": start_date,
                "end_date": end_date,
                "contract_initiated_date": start_date,
                "forecast_months": profile["forecast_months"],
                "status": "active",
                "is_sample_data": True,
                "note": "SPT demo register (%s)" % profile["suffix"],
            })
            if register.item_ids:
                register.item_ids[:1].write({"frequency": profile["frequency"]})
            register._ensure_spt_cont_order_schedule()
            lines = register.service_line_ids.filtered(lambda line: line.status != "cancelled")
            lines.write({"is_sample_data": True})
            created_registers |= register
            created_lines |= lines

            first_line = lines.sorted(lambda line: (line.service_date or today, line.id))[:1]
            if profile.get("create_bill") and first_line and not first_line.bill_id:
                first_line._create_spt_bill()
                if first_line.bill_id:
                    created_bills |= first_line.bill_id

            if profile.get("create_allocation") and first_line and cpt_lines:
                contract_line = cpt_lines[cpt_index % len(cpt_lines)]
                cpt_index += 1
                allocation = self._spt_demo_create_allocation(first_line, contract_line)
                created_allocations |= allocation

        message = _(
            "Loaded %(registers)s SPT registers, %(lines)s cont order lines, %(bills)s bills, %(allocations)s income allocations."
        ) % {
            "registers": len(created_registers),
            "lines": len(created_lines),
            "bills": len(created_bills),
            "allocations": len(created_allocations),
        }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Load SPT Demo Data"),
                "message": message,
                "sticky": False,
                "type": "success",
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }

    @api.model
    def action_clear_spt_demo_data_global(self):
        self = self.sudo()
        sample_registers = self.search([("is_sample_data", "=", True)])
        if not sample_registers:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Clean SPT Demo Data"),
                    "message": _("No SPT demo data found."),
                    "sticky": False,
                    "type": "warning",
                },
            }
        lines = sample_registers.mapped("service_line_ids")
        allocations = self.env["erp.service.income.expense.allocation"].search([
            ("expense_line_id", "in", lines.ids),
        ])
        bills = lines.mapped("bill_id")
        allocation_count = len(allocations)
        bill_count = len(bills)
        register_count = len(sample_registers)
        line_count = len(lines)

        allocations.unlink()
        for bill in bills:
            if bill.state == "posted" and hasattr(bill, "button_cancel"):
                bill.button_cancel()
            if bill.state == "draft":
                bill.unlink()
        lines.unlink()
        sample_registers.unlink()

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Clean SPT Demo Data"),
                "message": _(
                    "Removed %(registers)s registers, %(lines)s cont order lines, %(bills)s bills, %(allocations)s allocations."
                ) % {
                    "registers": register_count,
                    "lines": line_count,
                    "bills": bill_count,
                    "allocations": allocation_count,
                },
                "sticky": False,
                "type": "success",
                "next": {"type": "ir.actions.client", "tag": "reload"},
            },
        }


class ErpServiceSptLineSampleData(models.Model):
    _inherit = "erp.service.spt.line"

    is_sample_data = fields.Boolean(copy=False, index=True)
