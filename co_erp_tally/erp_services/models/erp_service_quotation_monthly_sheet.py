# -*- coding: utf-8 -*-
import base64
import csv
from io import StringIO

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.osv import expression
from odoo.tools import html_escape

from .erp_service_monthly_table_common import esd_billing_amount, filter_zero_rows, monthly_table_form_url, row_has_amount, MASTER_COLUMN_COUNT, MASTER_MONTH_OFFSET


class ErpServiceQuotationMonthlySheetWizard(models.TransientModel):
    _name = "erp.service.quotation.monthly.sheet.wizard"
    _description = "Monthly Quotation Table"

    def _default_period_start(self):
        return (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)

    period_start = fields.Date(string="Period Start", default=_default_period_start, required=True)
    lines_folded = fields.Boolean(string="Lines Folded", default=True)
    sheet_mode = fields.Selection(
        [
            ("cont_order", "Monthly Cont. Order"),
            ("quotation", "Monthly Sales Quotation"),
        ],
        string="Sheet",
        default=lambda self: self.env.context.get("default_sheet_mode") or "cont_order",
        required=True,
    )
    report_html = fields.Html(string="Monthly Sheet", compute="_compute_report_html", sanitize=False)

    def _is_cont_order_sheet(self):
        self.ensure_one()
        return self.sheet_mode != "quotation"

    def _is_quotation_sheet(self):
        self.ensure_one()
        return self.sheet_mode == "quotation"

    def _month_slots(self):
        self.ensure_one()
        start = fields.Date.to_date(self.period_start) if self.period_start else fields.Date.context_today(self)
        start = start.replace(day=1)
        return [
            {
                "start": start + relativedelta(months=index),
                "end": start + relativedelta(months=index + 1, days=-1),
                "label": (start + relativedelta(months=index)).strftime("%b"),
            }
            for index in range(12)
        ]

    def _format_amount(self, amount):
        return "{:,.2f}".format(amount or 0.0)

    def _empty_months(self):
        if self.env.context.get("erp_service_master_wizard_id"):
            return [0.0 for _index in range(MASTER_COLUMN_COUNT)]
        return [0.0 for _index in range(12)]

    def _empty_details(self):
        if self.env.context.get("erp_service_master_wizard_id"):
            return [[] for _index in range(MASTER_COLUMN_COUNT)]
        return [[] for _index in range(12)]

    def _month_index(self, target_date, months):
        target_date = fields.Date.to_date(target_date) if target_date else False
        if not target_date:
            return False
        for index, month in enumerate(months):
            if month["start"] <= target_date <= month["end"]:
                return index
        return False

    def _order_bucket_date(self, order):
        if order.esd_payment_date:
            return order.esd_payment_date
        if not order.date_order:
            return False
        local_dt = fields.Datetime.context_timestamp(self, order.date_order)
        return local_dt.date() if local_dt else False

    def _contract_order_bucket_date(self, line):
        return line.esd_payment_date or line.invoice_due_date

    def _order_scope_label(self, order):
        if order.cpabooks_billing_scope_id:
            return order.cpabooks_billing_scope_id.name
        return self._state_scope_label(order)

    def _quotation_month_index(self, bucket_date, months):
        if not bucket_date:
            return 0
        month_index = self._month_index(bucket_date, months)
        if month_index is not False:
            return month_index
        if bucket_date < months[0]["start"]:
            return 0
        if bucket_date > months[-1]["end"]:
            return len(months) - 1
        return 0

    def _company_ids_for_search(self):
        company_ids = self.env.context.get("allowed_company_ids")
        if not company_ids:
            company_ids = self.env.user.company_ids.ids
        return company_ids

    def _search_open_quotations(self, months):
        """Sale orders / quotations not fully invoiced (L4 pending pipeline)."""
        self.ensure_one()
        if "sale.order" not in self.env:
            return self.env["sale.order"]
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        start_dt = fields.Datetime.to_datetime(date_start)
        end_dt = fields.Datetime.to_datetime(date_end) + relativedelta(days=1)
        company_ids = self._company_ids_for_search()
        date_domain = expression.OR([
            [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
            ["&", ("date_order", ">=", start_dt), ("date_order", "<", end_dt)],
            [("date_order", "=", False)],
            [("date_order", "<", start_dt)],
            [("date_order", ">=", end_dt)],
        ])
        domain = expression.AND([
            [("state", "not in", ("cancel",)), ("company_id", "in", company_ids), ("exclude_from_monthly_master", "=", False)],
            date_domain,
        ])
        orders = self.env["sale.order"].sudo().search(domain, order="state, partner_id, date_order, id")
        return orders.filtered(lambda order: self._sale_order_l4_pending(order))

    def _sale_order_l4_pending(self, order):
        if order.state in ("draft", "sent"):
            return True
        if order.state in ("sale", "done"):
            if "invoice_status" in order._fields:
                return order.invoice_status != "invoiced"
            invoices = order.invoice_ids.filtered(
                lambda move: move.state == "posted" and move.move_type in ("out_invoice", "out_refund")
            )
            if not invoices:
                return True
            return any(
                move.payment_state not in ("paid", "in_payment") and float(move.amount_residual or 0.0) > 0.01
                for move in invoices
            )
        return False

    def _sale_order_l4_pending_amount(self, order):
        esd_amt = esd_billing_amount(order, 0.0)
        if esd_amt > 0.005:
            return esd_amt
        if order.state in ("draft", "sent"):
            return float(order.amount_total or 0.0)
        if "amount_to_invoice" in order._fields:
            return max(float(order.amount_to_invoice or 0.0), 0.0)
        pending = float(order.amount_total or 0.0)
        invoices = order.invoice_ids.filtered(
            lambda move: move.state == "posted" and move.move_type in ("out_invoice", "out_refund")
        )
        for move in invoices:
            sign = -1.0 if move.move_type == "out_refund" else 1.0
            pending -= sign * float(move.amount_total_signed or move.amount_total or 0.0)
        return max(pending, 0.0)

    def _contract_line_l4_pending_amount(self, line):
        esd_amt = esd_billing_amount(line, 0.0)
        if esd_amt > 0.005:
            return esd_amt
        if line.invoice_status in ("cancelled", "paid"):
            return 0.0
        if not line.invoice_id:
            return float(line.amount or 0.0)
        invoice = line.invoice_id
        if invoice.state == "cancel":
            return float(line.amount or 0.0)
        return 0.0

    def _contract_order_search_domain(self, months):
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        return expression.OR([
            [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
            [
                ("esd_payment_date", "=", False),
                ("invoice_due_date", ">=", date_start),
                ("invoice_due_date", "<=", date_end),
            ],
        ])

    def _search_contract_orders(self, months):
        self.ensure_one()
        Line = self.env["erp.service.contract.line"].sudo()
        domain = expression.AND([
            [("exclude_from_monthly_master", "=", False)],
            self._contract_order_search_domain(months),
        ])
        return Line.search(
            domain,
            order="contract_scope, partner_id, invoice_due_date, id",
        )

    def _cpt_linked_to_tasks(self, contract):
        if contract.task_ids or contract.all_task_ids:
            return True
        Task = self.env["project.task"]
        if "linked_cpt_ids" in Task._fields:
            return bool(
                Task.search([("linked_cpt_ids", "in", contract.id)], limit=1)
            )
        return False

    def _cpt_frequency_months(self, frequency):
        return {
            "monthly": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
            "one_time": 0,
        }.get(frequency or "one_time", 0)

    def _cpt_occurrence_amount(self, contract):
        for field_name in ("invoice_value", "monthly_amount", "contract_amount"):
            if field_name in contract._fields and contract[field_name]:
                return float(contract[field_name] or 0.0)
        return 0.0

    def _search_pending_task_linked_cpts(self, months):
        """CPTs linked to tasks but without cont. orders yet (pipeline between L2 and L4)."""
        self.ensure_one()
        Contract = self.env["erp.service.contract"].sudo()
        contracts = Contract.search([
            ("contract_start_date", "!=", False),
            ("billing_line_ids", "=", False),
            "|",
            ("contract_expiry_date", "=", False),
            ("contract_expiry_date", ">=", months[0]["start"]),
        ], order="contract_scope_id, customer_id, contract_start_date, id")
        return contracts.filtered(lambda contract: self._cpt_linked_to_tasks(contract))

    def _state_scope_label(self, order):
        if order.state == "draft":
            return "0_%s" % _("Quotation (Draft)")
        if order.state == "sent":
            return "2_%s" % _("Quotation (Sent)")
        if order.state in ("sale", "done"):
            return "3_%s" % _("Sales Order (Pending Invoice)")
        return "9_%s" % (order.state or "")

    def _stage_sort_key_by_label(self, scope_label):
        if not scope_label:
            return (9999, 0, "")
        parts = str(scope_label).split("_", 1)
        try:
            seq = int(parts[0])
        except ValueError:
            seq = 9999
        rest = parts[1] if len(parts) > 1 else str(scope_label)
        return (seq, 0, rest)

    def _cont_order_scope_name(self, contract=None, line=None):
        if line and line.contract_scope:
            return line.contract_scope
        if contract and contract.contract_scope_id:
            return contract.contract_scope_id.name
        return _("No Scope")

    def _cont_order_scope_id(self, contract=None, line=None):
        """Resolve Many2one scope id for Cont. Order row / create wizard."""
        if line and "contract_scope_id" in line._fields and line.contract_scope_id:
            return line.contract_scope_id.id
        if contract and contract.contract_scope_id:
            return contract.contract_scope_id.id
        scope_name = self._cont_order_scope_name(contract=contract, line=line)
        if scope_name and scope_name != _("No Scope"):
            scope = self.env["erp.service.contract.scope"].sudo().search(
                [("name", "=", scope_name)], limit=1
            )
            if scope:
                return scope.id
        return False

    def _cont_order_rows_grouped_by_customer(self):
        return self._is_cont_order_sheet()

    def _append_cont_order_line_row(self, rows, scope, partner_name, task_label, line, contract, amt, month_index, months, bucket_date=False):
        line = line.sudo()
        line_name = line.name or line.display_name or ""
        lead_url = monthly_table_form_url(self.env, line)
        scope_id = self._cont_order_scope_id(contract=contract, line=line)
        detail_item = {
            "source": _("CPT Cont. Order (pending)"),
            "name": line_name,
            "url": lead_url,
            "amount": amt,
            "line_id": line.id,
            "model": "erp.service.contract.line",
            "scope_id": scope_id,
            "date": fields.Date.to_string(bucket_date) if bucket_date else False,
        }
        if self._cont_order_rows_grouped_by_customer():
            key = (scope, partner_name)
            row = rows.setdefault(
                key,
                {
                    "scope": scope,
                    "scope_id": scope_id,
                    "customer": partner_name,
                    "task": "",
                    "user_name": contract.assigned_user_id.display_name if contract and contract.assigned_user_id else "",
                    "team_name": scope,
                    "lead_url": "",
                    "months": self._empty_months(),
                    "details": self._empty_details(),
                    "children": [],
                    "contract_id": contract.id if contract else False,
                },
            )
            if scope_id and not row.get("scope_id"):
                row["scope_id"] = scope_id
            if contract and not row.get("contract_id"):
                row["contract_id"] = contract.id
            row["months"][month_index] += amt
            row["details"][month_index].append(detail_item)
            child_months = self._empty_months()
            child_details = self._empty_details()
            child_months[month_index] = amt
            child_details[month_index].append(dict(detail_item))
            row["children"].append({
                "scope": scope,
                "scope_id": scope_id,
                "customer": partner_name,
                "task": task_label,
                "user_name": row["user_name"],
                "team_name": scope,
                "lead_url": lead_url,
                "months": child_months,
                "details": child_details,
                "contract_id": contract.id if contract else False,
                "line_id": line.id,
            })
            return
        key = (scope, partner_name, task_label, line.id)
        row = rows.setdefault(
            key,
            {
                "scope": scope,
                "scope_id": scope_id,
                "customer": partner_name,
                "task": task_label,
                "user_name": contract.assigned_user_id.display_name if contract and contract.assigned_user_id else "",
                "team_name": scope,
                "lead_url": lead_url,
                "months": self._empty_months(),
                "details": self._empty_details(),
                "contract_id": contract.id if contract else False,
                "line_id": line.id,
            },
        )
        if scope_id and not row.get("scope_id"):
            row["scope_id"] = scope_id
        row["months"][month_index] += amt
        row["details"][month_index].append(detail_item)

    def _collect_rows(self, months, orders=None, contract_lines=None, pending_cpts=None):
        state_selection = dict(self.env["sale.order"]._fields["state"].selection) if "sale.order" in self.env else {}
        rows = {}
        orders = orders if orders is not None else self.env["sale.order"]
        contract_lines = contract_lines if contract_lines is not None else self.env["erp.service.contract.line"]
        pending_cpts = pending_cpts if pending_cpts is not None else self.env["erp.service.contract"]
        if self._is_quotation_sheet():
            for order in orders:
                order = order.sudo()
                amt = self._sale_order_l4_pending_amount(order)
                if not amt:
                    continue
                bucket_date = self._order_bucket_date(order)
                month_index = self._quotation_month_index(bucket_date, months)
                if self.env.context.get("erp_service_master_wizard_id") and not (hasattr(self, "_uses_master_extended_buckets") and self._uses_master_extended_buckets()):
                    month_index += MASTER_MONTH_OFFSET
                scope = self._order_scope_label(order)
                scope_id = False
                if "cpabooks_billing_scope_id" in order._fields and order.cpabooks_billing_scope_id:
                    scope_id = order.cpabooks_billing_scope_id.id
                elif "service_contract_id" in order._fields and order.service_contract_id and order.service_contract_id.contract_scope_id:
                    scope_id = order.service_contract_id.contract_scope_id.id
                partner = order.partner_id.sudo()
                partner_name = partner.display_name if partner else ""
                order_name = order.name or order.display_name or ""
                opp = order.opportunity_id if "opportunity_id" in order._fields else False
                task_label = ("%s — %s" % (order_name, opp.name)) if opp else order_name
                key = (scope, partner_name, task_label, order.id)
                row = rows.setdefault(
                    key,
                    {
                        "scope": scope,
                        "scope_id": scope_id,
                        "customer": partner_name,
                        "task": task_label,
                        "user_name": order.user_id.display_name if order.user_id else "",
                        "team_name": order.team_id.name if "team_id" in order._fields and order.team_id else "",
                        "lead_url": monthly_table_form_url(self.env, order),
                        "months": self._empty_months(),
                        "details": self._empty_details(),
                    },
                )
                row["months"][month_index] += amt
                row["details"][month_index].append({
                    "source": state_selection.get(order.state, order.state or ""),
                    "name": order_name,
                    "url": row["lead_url"],
                    "amount": amt,
                    "model": "sale.order",
                    "res_id": order.id,
                    "date": fields.Date.to_string(bucket_date) if bucket_date else False,
                })
                if "contract_id" not in row and "service_contract_id" in order._fields and order.service_contract_id:
                    row["contract_id"] = order.service_contract_id.id
            return sorted(rows.values(), key=lambda r: (self._stage_sort_key_by_label(r["scope"]), r["customer"], r["task"]))
        for line in contract_lines:
            line = line.sudo()
            amt = self._contract_line_l4_pending_amount(line)
            if not amt:
                continue
            bucket_date = self._contract_order_bucket_date(line)
            month_index = self._quotation_month_index(bucket_date, months)
            if self.env.context.get("erp_service_master_wizard_id") and not (hasattr(self, "_uses_master_extended_buckets") and self._uses_master_extended_buckets()):
                month_index += MASTER_MONTH_OFFSET
            contract = line.contract_id.sudo()
            partner = line.partner_id.sudo()
            scope = self._cont_order_scope_name(contract=contract, line=line)
            partner_name = partner.display_name if partner else ""
            line_name = line.name or line.display_name or ""
            contract_name = contract.name or line.contract_name or ""
            task_label = "%s — %s" % (line_name, contract_name) if contract_name else line_name
            self._append_cont_order_line_row(
                rows, scope, partner_name, task_label, line, contract, amt, month_index, months,
                bucket_date=bucket_date,
            )
        return sorted(
            rows.values(),
            key=lambda r: (
                self._stage_sort_key_by_label(r["scope"]),
                r["customer"],
                (r.get("children") or [{}])[0].get("task") if r.get("children") else r.get("task"),
            ),
        )

    def _stats_month_totals(self, months, orders=None, contract_lines=None, pending_cpts=None):
        counts = [0 for _ in range(12)]
        amounts = [0.0 for _ in range(12)]
        orders = orders if orders is not None else self.env["sale.order"]
        contract_lines = contract_lines if contract_lines is not None else self.env["erp.service.contract.line"]
        pending_cpts = pending_cpts if pending_cpts is not None else self.env["erp.service.contract"]
        if self._is_cont_order_sheet():
            for line in contract_lines:
                amt = self._contract_line_l4_pending_amount(line)
                if not amt:
                    continue
                mi = self._quotation_month_index(self._contract_order_bucket_date(line), months)
                counts[mi] += 1
                amounts[mi] += amt
        elif self._is_quotation_sheet():
            for order in orders:
                amt = self._sale_order_l4_pending_amount(order)
                if not amt:
                    continue
                mi = self._quotation_month_index(self._order_bucket_date(order), months)
                counts[mi] += 1
                amounts[mi] += amt
        return counts, amounts

    def _render_stats_block(self, months, orders, contract_lines, pending_cpts):
        counts, amounts = self._stats_month_totals(months, orders, contract_lines, pending_cpts)
        hdr = "".join("<th class='o_qms_amount'>%s</th>" % html_escape(m["label"]) for m in months)
        cnt_cells = "".join("<td class='o_qms_amount'>%s</td>" % c for c in counts)
        amt_cells = "".join("<td class='o_qms_amount'>%s</td>" % html_escape(self._format_amount(a)) for a in amounts)
        if self._is_cont_order_sheet():
            line_count = len(contract_lines.filtered(lambda line: self._contract_line_l4_pending_amount(line)))
            total_amount = sum(self._contract_line_l4_pending_amount(line) for line in contract_lines)
            summary_row = (
                "<tr><th>%s</th><td>%s</td><th>%s</th><td class='o_qms_amount'>%s</td></tr>"
            ) % (
                html_escape(_("Total items")),
                line_count,
                html_escape(_("Total amount")),
                html_escape(self._format_amount(total_amount)),
            )
            stats_title = _("Summary - cont. orders (not invoiced)")
        else:
            draft_orders = orders.filtered(lambda o: o.state == "draft")
            sent_orders = orders.filtered(lambda o: o.state == "sent")
            confirmed_orders = orders.filtered(lambda o: o.state in ("sale", "done"))
            order_count = len(orders.filtered(lambda o: self._sale_order_l4_pending_amount(o)))
            total_amount = sum(self._sale_order_l4_pending_amount(order) for order in orders)
            summary_row = (
                "<tr><th>%s</th><td>%s</td><th>%s</th><td>%s</td><th>%s</th><td>%s</td>"
                "<th>%s</th><td>%s</td><th>%s</th><td class='o_qms_amount'>%s</td></tr>"
            ) % (
                html_escape(_("Total items")),
                order_count,
                html_escape(_("Draft")),
                len(draft_orders),
                html_escape(_("Sent")),
                len(sent_orders),
                html_escape(_("To Invoice")),
                len(confirmed_orders),
                html_escape(_("Total amount")),
                html_escape(self._format_amount(total_amount)),
            )
            stats_title = _("Summary — pending sales quotations and orders (not invoiced)")
        return (
            "<div class='o_qms_stats_wrap'>"
            "<h3 class='o_qms_stats_title'>%s</h3>"
            "<table class='o_qms_stats_summary'><tbody>%s</tbody></table>"
            "<table class='o_qms_stats_monthly'><thead><tr><th>%s</th>%s<th class='o_qms_amount'>%s</th></tr></thead>"
            "<tbody>"
            "<tr><td>%s</td>%s<td class='o_qms_amount'>%s</td></tr>"
            "<tr><td>%s</td>%s<td class='o_qms_amount'>%s</td></tr>"
            "</tbody></table></div>"
        ) % (
            html_escape(stats_title),
            summary_row,
            html_escape(_("Month")),
            hdr,
            html_escape(_("Total")),
            html_escape(_("Count")),
            cnt_cells,
            sum(counts),
            html_escape(_("Amount")),
            amt_cells,
            html_escape(self._format_amount(sum(amounts))),
        )

    def _report_title(self):
        self.ensure_one()
        if self._is_cont_order_sheet():
            return _("Monthly Cont. Order Table")
        return _("Monthly Sales Quotation Table")

    def _report_empty_message(self):
        self.ensure_one()
        if self._is_cont_order_sheet():
            return _("No pending cont. orders in this period.")
        return _("No pending sales quotations or orders (not invoiced) in this period.")

    def _report_customer_column_label(self):
        self.ensure_one()
        if self._is_cont_order_sheet():
            return _("Customer / Cont. Order")
        return _("Customer / Quotation")

    def _load_report_sources(self, months):
        self.ensure_one()
        if self._is_cont_order_sheet():
            return (
                self.env["sale.order"],
                self._search_contract_orders(months),
                self.env["erp.service.contract"],
            )
        return (
            self._search_open_quotations(months),
            self.env["erp.service.contract.line"],
            self.env["erp.service.contract"],
        )

    @api.depends("period_start", "lines_folded", "sheet_mode")
    def _compute_report_html(self):
        for wizard in self:
            wizard.report_html = wizard._render_report_html()

    def _render_month_cell(self, amount, details):
        if not amount:
            return "<td class='o_qms_amount'></td>"
        detail_html = []
        for detail in details:
            detail_html.append(
                "<a class='o_qms_source' href='%s'>"
                "<span>%s</span><strong>%s</strong>"
                "</a>"
                % (
                    html_escape(detail["url"]),
                    html_escape(detail["name"]),
                    html_escape(self._format_amount(detail["amount"])),
                )
            )
        return "<td class='o_qms_amount'><details class='o_qms_drill'><summary>%s</summary>%s</details></td>" % (
            self._format_amount(amount),
            "".join(detail_html),
        )

    def _render_total_cell(self, total):
        return "<td class='o_qms_amount o_qms_row_total'>%s</td>" % self._format_amount(total)

    def _render_customer_cell(self, row):
        customer_name = html_escape(row.get("customer") or "-")
        url = row.get("lead_url") or ""
        task = html_escape(row.get("task") or "")
        if url:
            inner = "<a class='o_qms_customer_link' href='%s'>%s</a>" % (html_escape(url), customer_name)
        else:
            inner = "<span class='o_qms_customer_text'>%s</span>" % customer_name
        sub = "<div class='o_qms_task_sub'>%s</div>" % task if task else ""
        return "<div class='o_qms_customer_cell'>%s%s</div>" % (inner, sub)

    def _scope_total_row(self, scope_name, totals):
        cells = "".join("<td class='o_qms_amount o_qms_subtotal'>%s</td>" % self._format_amount(a) for a in totals)
        return (
            "<tr class='o_qms_scope_total'>"
            "<td colspan='2'>%s %s</td>"
            "<td class='o_qms_optional o_qms_col_user'></td>"
            "<td class='o_qms_optional o_qms_col_team'></td>"
            "%s<td class='o_qms_amount'>%s</td></tr>"
        ) % (html_escape(scope_name), html_escape(_("Sub Total")), cells, self._format_amount(sum(totals)))

    def _folded_scope_row(self, scope_name, totals, child_rows, scope_key):
        cells = "".join("<td class='o_qms_amount o_qms_subtotal'>%s</td>" % self._format_amount(a) for a in totals)
        return (
            "<tr class='o_qms_scope_total o_qms_folded_scope' onclick=\"o_qms_toggle_scope(this, '%s')\">"
            "<td colspan='2'><span class='o_qms_folded_label'>%s %s</span></td>"
            "<td class='o_qms_optional o_qms_col_user'></td>"
            "<td class='o_qms_optional o_qms_col_team'></td>"
            "%s<td class='o_qms_amount'>%s</td></tr>%s"
        ) % (
            html_escape(scope_key),
            html_escape(scope_name),
            html_escape(_("Sub Total")),
            cells,
            self._format_amount(sum(totals)),
            "".join(child_rows),
        )

    def _folded_customer_row(self, customer_name, totals, child_rows, scope_key, customer_key):
        cells = "".join("<td class='o_qms_amount o_qms_subtotal'>%s</td>" % self._format_amount(a) for a in totals)
        return (
            "<tr class='o_qms_customer_total o_qms_scope_child o_qms_scope_child_%s' "
            "data-scope='%s' onclick=\"o_qms_toggle_customer(this, '%s')\">"
            "<td class='o_qms_sr'><span class='o_qms_customer_folded_label'></span></td>"
            "<td><span class='o_qms_customer_group_name'>%s</span></td>"
            "<td class='o_qms_optional o_qms_col_user'></td>"
            "<td class='o_qms_optional o_qms_col_team'></td>"
            "%s<td class='o_qms_amount'>%s</td></tr>%s"
        ) % (
            html_escape(scope_key),
            html_escape(scope_key),
            html_escape(customer_key),
            html_escape(customer_name or "-"),
            cells,
            self._format_amount(sum(totals)),
            "".join(child_rows),
        )

    def _render_detail_row(self, serial, row, extra_class="", extra_attrs=""):
        if not row_has_amount(row):
            return ""
        month_cells = "".join(
            self._render_month_cell(amount, row["details"][index]) for index, amount in enumerate(row["months"])
        )
        return (
            "<tr class='o_qms_detail_row %s' %s><td class='o_qms_sr'>%s</td><td>%s</td>"
            "<td class='o_qms_optional o_qms_col_user'>%s</td>"
            "<td class='o_qms_optional o_qms_col_team'>%s</td>%s%s</tr>"
        ) % (
            html_escape(extra_class or ""),
            extra_attrs or "",
            serial,
            self._render_customer_cell(row),
            html_escape(row.get("user_name") or "-"),
            html_escape(row.get("team_name") or "-"),
            month_cells,
            self._render_total_cell(sum(row["months"])),
        )

    def _table_colgroup(self):
        return (
            "<colgroup>"
            "<col class='o_qms_col_sr'/>"
            "<col class='o_qms_col_customer'/>"
            "<col class='o_qms_optional o_qms_col_user'/>"
            "<col class='o_qms_optional o_qms_col_team'/>"
            "%s"
            "<col class='o_qms_col_total'/>"
            "</colgroup>"
        ) % "".join("<col class='o_qms_col_month'/>" for _index in range(12))

    def _render_report_html(self):
        self.ensure_one()
        months = self._month_slots()
        orders, contract_lines, pending_cpts = self._load_report_sources(months)
        stats_html = ""
        rows = filter_zero_rows(self._collect_rows(months, orders, contract_lines, pending_cpts))
        header_months = "".join("<th class='o_qms_amount'>%s</th>" % html_escape(m["label"]) for m in months)
        body_rows = []
        grand_totals = self._empty_months()
        scope_totals = self._empty_months()
        scope_child_rows = []
        current_scope = False
        current_scope_key = ""
        scope_index = 0
        customer_index = 0
        serial = 1

        def append_cont_order_customer(row):
            nonlocal customer_index, serial
            customer_index += 1
            current_customer_key = "qcustomer_%s" % customer_index
            child_rows = []
            child_source = row.get("children") or []
            if child_source:
                for child in child_source:
                    child_rows.append(
                        self._render_detail_row(
                            serial,
                            child,
                            "o_qms_customer_child o_qms_customer_child_%s" % current_customer_key,
                            "data-customer='%s'" % html_escape(current_customer_key),
                        )
                    )
                    serial += 1
            else:
                child_rows.append(
                    self._render_detail_row(
                        serial,
                        row,
                        "o_qms_customer_child o_qms_customer_child_%s" % current_customer_key,
                        "data-customer='%s'" % html_escape(current_customer_key),
                    )
                )
                serial += 1
            scope_child_rows.append(
                self._folded_customer_row(
                    row.get("customer"),
                    row["months"],
                    child_rows,
                    current_scope_key,
                    current_customer_key,
                )
            )

        for row in rows:
            if not row_has_amount(row):
                continue
            if current_scope and current_scope != row["scope"]:
                body_rows.append(self._folded_scope_row(current_scope, scope_totals, scope_child_rows, current_scope_key))
                scope_totals = self._empty_months()
                scope_child_rows = []
            if current_scope != row["scope"]:
                current_scope = row["scope"]
                scope_index += 1
                current_scope_key = "qstate_%s" % scope_index
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                grand_totals[index] += amount
            if self._is_cont_order_sheet():
                append_cont_order_customer(row)
                continue
            detail_row = self._render_detail_row(
                serial,
                row,
                "o_qms_scope_child o_qms_scope_child_%s" % current_scope_key,
                "data-scope='%s'" % html_escape(current_scope_key),
            )
            scope_child_rows.append(detail_row)
            serial += 1

        if current_scope:
            body_rows.append(self._folded_scope_row(current_scope, scope_totals, scope_child_rows, current_scope_key))
        if not body_rows:
            body_rows.append(
                "<tr><td colspan='17' class='o_qms_empty'>%s</td></tr>"
                % html_escape(self._report_empty_message())
            )

        grand_cells = "".join("<td class='o_qms_amount'>%s</td>" % self._format_amount(a) for a in grand_totals)
        body_rows.append(
            "<tr class='o_qms_grand'><td colspan='2'>%s</td>"
            "<td class='o_qms_optional o_qms_col_user'></td>"
            "<td class='o_qms_optional o_qms_col_team'></td>%s"
            "<td class='o_qms_amount'>%s</td></tr>"
            % (html_escape(_("Grand Total")), grand_cells, self._format_amount(sum(grand_totals)))
        )
        period_label = "%s - %s" % (fields.Date.to_string(months[0]["start"]), fields.Date.to_string(months[-1]["end"]))
        return """
            <style>
                .o_qms_wrap{background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;padding:14px;}
                .o_qms_stats_wrap{margin-bottom:16px;}
                .o_qms_stats_title{font-size:15px;margin:0 0 8px;color:#1e293b;}
                .o_qms_stats_summary{border-collapse:collapse;width:100%%;max-width:920px;font-size:12px;margin-bottom:10px;}
                .o_qms_stats_summary th{text-align:left;padding:4px 12px 4px 0;color:#475569;font-weight:700;}
                .o_qms_stats_summary td{padding:4px 16px 4px 0;color:#111827;}
                .o_qms_stats_monthly{border-collapse:collapse;width:100%%;max-width:1320px;font-size:11px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;}
                .o_qms_stats_monthly th{background:#334155;color:#fff;padding:6px;border:1px solid #1e293b;}
                .o_qms_stats_monthly td{padding:5px;border:1px solid #e2e8f0;}
                .o_qms_title{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:10px;}
                .o_qms_title h2{font-size:20px;margin:0;color:#0f172a;}
                .o_qms_scroll{overflow:auto;border:1px solid #cbd5e1;border-radius:6px;background:#fff;}
                .o_qms_table{width:100%%;border-collapse:collapse;table-layout:fixed;min-width:1320px;font-size:12px;}
                .o_qms_col_sr{width:48px;}
                .o_qms_col_customer{width:220px;}
                .o_qms_col_user,.o_qms_col_team{width:140px;}
                .o_qms_col_month{width:86px;}
                .o_qms_col_total{width:104px;}
                .o_qms_table th{position:sticky;top:0;background:#1f2937;color:#fff;padding:8px;border:1px solid #374151;white-space:nowrap;}
                .o_qms_table td{padding:7px;border:1px solid #e2e8f0;vertical-align:middle;color:#111827;}
                .o_qms_customer_cell{display:flex;flex-direction:column;align-items:flex-start;gap:2px;min-width:0;}
                .o_qms_task_sub{font-size:10px;color:#64748b;font-weight:600;line-height:1.2;word-break:break-word;}
                .o_qms_customer_link,.o_qms_customer_text{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:700;}
                .o_qms_customer_link{color:#2563eb;text-decoration:none;}
                .o_qms_customer_link:hover{text-decoration:underline;}
                .o_qms_sr{width:48px;text-align:center;color:#475569;}
                .o_qms_amount{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}
                .o_qms_drill summary{cursor:pointer;list-style:none;font-weight:700;}
                .o_qms_drill summary::-webkit-details-marker{display:none;}
                .o_qms_drill[open] summary{margin-bottom:3px;color:#2563eb;}
                .o_qms_source{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px;align-items:center;text-align:left;text-decoration:none;color:#334155;background:#f8fafc;border:1px solid #e2e8f0;border-radius:4px;margin-top:3px;padding:3px 4px;max-width:100%%;overflow:hidden;}
                .o_qms_source:hover{background:#e0f2fe;color:#0369a1;text-decoration:none;}
                .o_qms_source span{font-size:10px;line-height:1.1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
                .o_qms_source strong{font-size:10px;line-height:1.1;font-weight:700;}
                .o_qms_scope td{background:#faf5ff;color:#7c3aed;font-weight:700;font-size:13px;}
                .o_qms_optional{display:none;}
                #o_qms_col_user_toggle:checked ~ .o_qms_scroll .o_qms_col_user{display:table-cell;}
                #o_qms_col_team_toggle:checked ~ .o_qms_scroll .o_qms_col_team{display:table-cell;}
                .o_qms_column_state{position:absolute;opacity:0;pointer-events:none;}
                .o_qms_columns{position:relative;text-align:left;}
                .o_qms_columns summary{cursor:pointer;list-style:none;color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-weight:800;line-height:1.4;}
                .o_qms_columns summary::-webkit-details-marker{display:none;}
                .o_qms_columns_menu{position:absolute;right:0;z-index:10;margin-top:5px;min-width:155px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:7px;box-shadow:0 10px 24px rgba(15,23,42,.18);}
                .o_qms_columns_menu label{display:block;color:#111827;font-size:12px;line-height:1.9;white-space:nowrap;cursor:pointer;}
                .o_qms_columns_menu label:before{content:"";display:inline-block;width:12px;height:12px;margin-right:7px;vertical-align:-2px;border:1px solid #94a3b8;border-radius:2px;background:#fff;}
                #o_qms_col_user_toggle:checked ~ .o_qms_title label[for="o_qms_col_user_toggle"]:before,
                #o_qms_col_team_toggle:checked ~ .o_qms_title label[for="o_qms_col_team_toggle"]:before{content:"x";color:#fff;background:#16a34a;border-color:#16a34a;text-align:center;font-size:10px;line-height:12px;font-weight:900;}
                .o_qms_folded_scope{cursor:pointer;}
                .o_qms_folded_scope td{background:#faf5ff!important;color:#7c3aed!important;font-weight:700;font-size:12px;border:1px solid #cbd5e1!important;}
                .o_qms_folded_label{white-space:nowrap;}
                .o_qms_folded_label:before{content:"+";display:inline-block;width:16px;margin-right:6px;color:#7c3aed;}
                .o_qms_folded_scope.o_qms_scope_open .o_qms_folded_label:before{content:"-";}
                .o_qms_scope_child{display:none;}
                .o_qms_scope_child.o_qms_scope_child_open{display:table-row;}
                .o_qms_customer_total{cursor:pointer;}
                .o_qms_customer_total td{background:#f0fdf4!important;color:#059669!important;font-weight:700;border:1px solid #cbd5e1!important;}
                .o_qms_customer_folded_label:before{content:"+";display:inline-block;width:16px;color:#059669;font-weight:900;}
                .o_qms_customer_total.o_qms_customer_open .o_qms_customer_folded_label:before{content:"-";}
                .o_qms_customer_group_name{white-space:nowrap;color:#059669;font-weight:700;}
                .o_qms_customer_child{display:none;}
                .o_qms_customer_child.o_qms_customer_child_open{display:table-row;}
                .o_qms_scope_total td{background:#faf5ff!important;color:#7c3aed!important;font-weight:700;border:1px solid #cbd5e1!important;}
                .o_qms_grand td{background:#f8fafc!important;color:#0f172a!important;font-weight:800;border:1px solid #cbd5e1!important;border-top:2px double #cbd5e1!important;border-bottom:2px double #cbd5e1!important;}
                .o_qms_row_total{font-weight:700;background:#f8fafc;}
                .o_qms_empty{text-align:center;color:#64748b;padding:18px!important;}
            </style>
            <script type="text/javascript">
                function o_qms_toggle_scope(row, scopeKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_qms_scope_open');
                    var rows = table.querySelectorAll('.o_qms_scope_child_' + scopeKey);
                    for (var i = 0; i < rows.length; i++) {
                        if (isOpen) { rows[i].classList.add('o_qms_scope_child_open'); }
                        else {
                            rows[i].classList.remove('o_qms_scope_child_open');
                            rows[i].classList.remove('o_qms_customer_open');
                        }
                    }
                    if (!isOpen) {
                        var childRows = table.querySelectorAll('.o_qms_customer_child');
                        for (var j = 0; j < childRows.length; j++) {
                            childRows[j].classList.remove('o_qms_customer_child_open');
                        }
                    }
                }
                function o_qms_toggle_customer(row, customerKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_qms_customer_open');
                    var rows = table.querySelectorAll('.o_qms_customer_child_' + customerKey);
                    for (var i = 0; i < rows.length; i++) {
                        if (isOpen) { rows[i].classList.add('o_qms_customer_child_open'); }
                        else { rows[i].classList.remove('o_qms_customer_child_open'); }
                    }
                }
            </script>
            <div class="o_qms_wrap">
                <input id="o_qms_col_user_toggle" class="o_qms_column_state" type="checkbox"/>
                <input id="o_qms_col_team_toggle" class="o_qms_column_state" type="checkbox"/>
                <div class="o_qms_title">
                    <h2>%s</h2>
                    <div style="display:flex;gap:10px;align-items:flex-end;">
                        <span style="color:#64748b;font-size:12px;">%s</span>
                        <details class="o_qms_columns">
                            <summary>%s</summary>
                            <div class="o_qms_columns_menu">
                                <label for="o_qms_col_user_toggle">%s</label>
                                <label for="o_qms_col_team_toggle">%s</label>
                            </div>
                        </details>
                    </div>
                </div>
                %s
                <div class="o_qms_scroll">
                    <table class="o_qms_table">
                        %s
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>%s</th>
                                <th class="o_qms_optional o_qms_col_user">%s</th>
                                <th class="o_qms_optional o_qms_col_team">%s</th>
                                %s
                                <th class="o_qms_amount">%s</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
        """ % (
            html_escape(self._report_title()),
            html_escape(period_label),
            html_escape(_("Columns")),
            html_escape(_("Salesperson")),
            html_escape(_("Sales Team")),
            stats_html,
            self._table_colgroup(),
            html_escape(self._report_customer_column_label()),
            html_escape(_("Salesperson")),
            html_escape(_("Team")),
            header_months,
            html_escape(_("Total")),
            "".join(body_rows),
        )

    def action_apply(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self._report_title(),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_reset_period(self):
        self.ensure_one()
        self.write({"period_start": self._default_period_start(), "lines_folded": True})
        return self.action_apply()

    def action_fold_lines(self):
        self.ensure_one()
        self.lines_folded = True
        return self.action_apply()

    def action_unfold_lines(self):
        self.ensure_one()
        self.lines_folded = False
        return self.action_apply()

    def action_export_table(self):
        self.ensure_one()
        months = self._month_slots()
        orders, contract_lines, pending_cpts = self._load_report_sources(months)
        rows = self._collect_rows(months, orders, contract_lines, pending_cpts)
        buffer = StringIO()
        writer = csv.writer(buffer)
        label_col = _("Cont. Order") if self._is_cont_order_sheet() else _("Quotation")
        group_col = _("Scope") if self._is_cont_order_sheet() else _("Status group")
        writer.writerow(["Sr.", group_col, "Customer", label_col] + [m["label"] for m in months] + ["Total"])
        serial = 1
        current_scope = False
        scope_totals = self._empty_months()
        grand_totals = self._empty_months()
        for row in rows:
            if current_scope and current_scope != row["scope"]:
                writer.writerow(["", "%s %s" % (current_scope, _("Sub Total")), "", ""] + [self._format_amount(x) for x in scope_totals] + [self._format_amount(sum(scope_totals))])
                scope_totals = self._empty_months()
            current_scope = row["scope"]
            writer.writerow([serial, row["scope"], row["customer"], row["task"]] + [self._format_amount(x) for x in row["months"]] + [self._format_amount(sum(row["months"]))])
            for index, amt in enumerate(row["months"]):
                scope_totals[index] += amt
                grand_totals[index] += amt
            serial += 1
        if current_scope:
            writer.writerow(["", "%s %s" % (current_scope, _("Sub Total")), "", ""] + [self._format_amount(x) for x in scope_totals] + [self._format_amount(sum(scope_totals))])
        writer.writerow(["", _("Grand Total"), "", ""] + [self._format_amount(x) for x in grand_totals] + [self._format_amount(sum(grand_totals))])
        fname = "monthly_cont_order_table.csv" if self._is_cont_order_sheet() else "monthly_sales_quotation_table.csv"
        attachment = self.env["ir.attachment"].create({
            "name": fname,
            "type": "binary",
            "datas": base64.b64encode(buffer.getvalue().encode("utf-8")),
            "mimetype": "text/csv",
            "res_model": self._name,
            "res_id": self.id,
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }

    @api.model
    def _open_monthly_sheet(self, sheet_mode):
        wizard = self.create({"sheet_mode": sheet_mode})
        return wizard.action_apply()

    @api.model
    def action_open_monthly_cont_order_sheet(self):
        return self._open_monthly_sheet("cont_order")

    @api.model
    def action_open_monthly_sales_quotation_sheet(self):
        return self._open_monthly_sheet("quotation")

    @api.model
    def action_open_quotation_monthly_sheet(self):
        """Legacy combined entry → cont. order sheet."""
        return self.action_open_monthly_cont_order_sheet()
