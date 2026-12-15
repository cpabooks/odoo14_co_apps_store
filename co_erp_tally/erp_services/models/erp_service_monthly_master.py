# -*- coding: utf-8 -*-
import base64
from io import BytesIO
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.tools import html_escape

from .erp_service_monthly_table_common import (
    AMOUNT_EPSILON,
    MASTER_COLUMN_COUNT,
    MASTER_FUTURE_INDEX,
    MASTER_FUTURE_START,
    MASTER_MONTH_OFFSET,
    MASTER_OPENING_INDEX,
    MASTER_Y2027_INDEX,
    esd_billing_amount,
    filter_zero_rows,
    format_master_table_amount,
    master_empty_amounts,
    row_has_amount,
)

MASTER_COLLECT_CTX = {"erp_service_master_extended_buckets": True}


class ErpServiceMonthlyMasterWizard(models.TransientModel):
    _name = "erp.service.monthly.master.wizard"
    _description = "L1 Monthly Master Table"

    def name_get(self):
        title = _("L1 Monthly Master Table")
        return [(record.id, title) for record in self]

    def _default_period_start(self):
        return (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)

    def _default_period_end(self):
        """Default open window: 6 months (last month → +5 months), e.g. Aug 2026 → Jan 2027."""
        start = self._default_period_start()
        last_month_start = start + relativedelta(months=5)
        return last_month_start + relativedelta(months=1, days=-1)

    period_start = fields.Date(string="Period Start", default=_default_period_start, required=True)
    period_end = fields.Date(
        string="Period End",
        default=_default_period_end,
        required=True,
        help="Last month included in the table. Default is a 6-month window from Period Start.",
    )
    lines_folded = fields.Boolean(string="Lines Folded", default=True)
    lines_unfolded_full = fields.Boolean(string="Unfold Full", default=False)
    view_scope_wise = fields.Boolean(
        string="View Scope Wise",
        default=False,
        help="Group by Scope → Customer → document type (CRM/Task/CPT/Order/Quotation/Invoice).",
    )
    view_customer_wise = fields.Boolean(
        string="View Customer Wise",
        default=False,
        help="Group by Customer → Scope → document type (CRM/Task/CPT/Order/Quotation/Invoice).",
    )
    view_amc_task = fields.Boolean(
        string="View AMC Task",
        default=False,
        help="Show only ERP AMC scope tasks in the monthly table, bucketed by due date.",
    )
    view_vat_staggers = fields.Boolean(
        string="VAT Staggers View",
        default=False,
        help="Show only VAT Filing tasks (Stagger 1/2/3) by due date.",
    )
    view_ct_filing = fields.Boolean(
        string="CT Filing View",
        default=False,
        help="Show only CT Filing scope tasks by due date.",
    )
    search_text = fields.Char(
        string="Search",
        help="Filter rows by customer, task, project, scope, salesperson, or team.",
    )
    focus_section_id = fields.Char(
        string="Focused Section",
        help="When set, only this L-section is shown (full-page / popup drill-down).",
    )
    focus_scope_key = fields.Char(
        string="Focused Scope",
        help="When set with a section focus, only this scope sub-total block is shown.",
    )
    report_html = fields.Html(string="Monthly Master Table", compute="_compute_report_html", sanitize=False)

    def _auto_init(self):
        """Ensure wizard columns exist when code is newer than last DB upgrade."""
        from odoo.tools.sql import column_exists, create_column

        res = super()._auto_init()
        for column_name, column_type in (
            ("lines_unfolded_full", "bool"),
            ("view_scope_wise", "bool"),
            ("view_customer_wise", "bool"),
            ("view_amc_task", "bool"),
            ("view_vat_staggers", "bool"),
            ("view_ct_filing", "bool"),
            ("period_end", "date"),
            ("focus_scope_key", "varchar"),
            ("focus_section_id", "varchar"),
            ("search_text", "varchar"),
        ):
            if not column_exists(self.env.cr, self._table, column_name):
                create_column(self.env.cr, self._table, column_name, column_type)
        return res

    def _month_slots(self):
        """Collect window stays 12 months from Period Start (bucket indices stable)."""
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

    def _display_month_slots(self):
        """Visible month columns from Period Start through Period End (default 6)."""
        months = self._month_slots()
        if not months:
            return []
        end = fields.Date.to_date(self.period_end) if self.period_end else months[-1]["end"]
        end_month = end.replace(day=1)
        visible = [m for m in months if m["start"] <= end_month]
        return visible or months[:1]

    def _display_month_count(self):
        return len(self._display_month_slots())

    def _master_column_date(self, column_index, months=None):
        """Map L1 master amount-column index -> date used for create/move.

        Columns: Opening(0) + 12 months(1..12) + Year2027(13) + Future(14).
        """
        months = months or self._month_slots()
        if not months:
            return False
        if column_index == MASTER_OPENING_INDEX:
            return months[0]["start"] + relativedelta(days=-1)
        month_pos = column_index - MASTER_MONTH_OFFSET
        if 0 <= month_pos < len(months):
            return months[month_pos]["start"]
        if column_index == MASTER_Y2027_INDEX:
            return fields.Date.to_date("%s-01-01" % 2027)
        if column_index == MASTER_FUTURE_INDEX:
            return MASTER_FUTURE_START
        return False

    def _format_amount(self, amount):
        return format_master_table_amount(amount)

    def _mm9_short_label(self, text, limit=20):
        """Return (display, full) with display capped for compact name column."""
        full = (text or "").strip() or "-"
        if len(full) <= limit:
            return full, full
        return full[: max(1, limit - 1)] + "…", full

    def _mm9_stable_key(self, *parts):
        """Stable DOM key for fold restore across reloads (name-based, not index)."""
        raw = "_".join(str(p or "").strip() for p in parts)
        safe = "".join(ch if ch.isalnum() else "_" for ch in raw)
        while "__" in safe:
            safe = safe.replace("__", "_")
        return (safe.strip("_") or "x")[:80]

    def _empty_months(self):
        return master_empty_amounts()

    def _visible_amount_totals(self, totals):
        """UI/Excel amount columns: visible months + Year 2027 + Future (no Opening)."""
        totals = list(totals or [])
        n = self._display_month_count()
        if len(totals) >= 15:
            return totals[MASTER_MONTH_OFFSET:MASTER_MONTH_OFFSET + n] + totals[MASTER_Y2027_INDEX:MASTER_FUTURE_INDEX + 1]
        if len(totals) >= 12:
            return totals[:n]
        return [amount for index, amount in enumerate(totals) if index != MASTER_OPENING_INDEX]

    def _visible_amount_total(self, totals):
        return sum(self._visible_amount_totals(totals) or [0.0])

    def _visible_column_count(self):
        """Visible amount cols without Opening: N months + Year 2027 + Future."""
        return self._display_month_count() + 2

    def _scope_sort_key(self, scope_label):
        if not scope_label:
            return (9999, 0, "")
        parts = str(scope_label).split("_", 1)
        try:
            seq = int(parts[0])
        except ValueError:
            seq = 9999
        rest = parts[1] if len(parts) > 1 else str(scope_label)
        return (seq, 0, rest)

    def _sum_rows(self, rows):
        totals = self._empty_months()
        for row in rows:
            for index, amount in enumerate(row.get("months") or []):
                totals[index] += amount or 0.0
        return totals

    def _row_has_amount(self, row):
        months = row.get("months") or []
        if len(months) == 15:
            check_months = months[1:13]
        else:
            check_months = months
        if any(abs(amt) > 0.005 for amt in check_months):
            return True
        details = row.get("details") or []
        if len(details) == 15:
            check_details = details[1:13]
        else:
            check_details = details
        for month_details in check_details:
            if isinstance(month_details, list):
                for detail in month_details:
                    if abs((detail or {}).get("amount") or 0.0) > 0.005:
                        return True
        return False

    def _months_have_amount(self, months):
        return self._row_has_amount({"months": months, "details": []})

    def _filter_zero_rows(self, rows):
        return [row for row in (rows or []) if self._row_has_amount(row)]

    def _row_matches_search(self, row, search_text):
        needle = (search_text or "").strip().lower()
        if not needle:
            return True
        parts = [
            row.get("customer"),
            row.get("task"),
            row.get("project"),
            row.get("scope"),
            row.get("user_name"),
            row.get("team_name"),
            row.get("line_name"),
            row.get("name"),
        ]
        haystack = " ".join(part for part in parts if part).lower()
        return needle in haystack

    def _apply_search_to_sections(self, sections):
        needle = (self.search_text or "").strip()
        if not needle:
            return sections
        filtered_sections = []
        for section in sections:
            rows = [
                row for row in (section.get("rows") or [])
                if self._row_matches_search(row, needle)
            ]
            rows = self._filter_zero_rows(rows)
            if not rows:
                continue
            section_copy = dict(section)
            section_copy["rows"] = rows
            filtered_sections.append(section_copy)
        return filtered_sections

    def _collect_sections(self):
        self.ensure_one()
        task_focus = self._task_scope_focus_mode()
        if task_focus:
            return self._collect_task_focus_sections(task_focus)

        period = self.period_start
        ctx = dict(MASTER_COLLECT_CTX, erp_service_master_wizard_id=self.id)
        Crm = self.env["erp.service.crm.monthly.target.wizard"].with_context(**ctx)
        crm = Crm.new({"period_start": period})
        crm_rows = crm._collect_rows()

        Billing = self.env["erp.service.monthly.billing.wizard"].with_context(**ctx)
        l2 = Billing.new({"period_start": period, "table_type": "task", "view_mode": "all"})
        l3 = Billing.new({"period_start": period, "table_type": "cpt_register", "view_mode": "all"})
        l6 = Billing.new({"period_start": period, "table_type": "unpaid_customer_invoice", "view_mode": "all"})

        Qms = self.env["erp.service.quotation.monthly.sheet.wizard"].with_context(**ctx)
        l4_cont = Qms.new({"period_start": period, "sheet_mode": "cont_order"})
        l4_sq = Qms.new({"period_start": period, "sheet_mode": "quotation"})
        months = l4_cont._month_slots()
        orders, contract_lines, pending_cpts = l4_cont._load_report_sources(months)
        l4_cont_rows = l4_cont._collect_rows(months, orders, contract_lines, pending_cpts)
        sq_orders, sq_lines, sq_cpts = l4_sq._load_report_sources(months)
        l4_sq_rows = l4_sq._collect_rows(months, sq_orders, sq_lines, sq_cpts)

        sections = [
            {
                "section_id": "l1",
                "title": _("L1 From CRM"),
                "layout": "crm",
                "party_column": _("Customer / Opportunity"),
                "rows": crm_rows,
                "empty": _("No opportunities in this period."),
            },
            {
                "section_id": "l2",
                "title": _("L2 From Task"),
                "layout": "billing",
                "party_column": l2._party_column_label(),
                "rows": l2._collect_rows(),
                "billing": l2,
                "empty": l2._report_empty_message(),
            },
            {
                "section_id": "l3",
                "title": _("L3 CPT Cont. Regi"),
                "layout": "billing",
                "party_column": l3._party_column_label(),
                "rows": l3._collect_rows(),
                "billing": l3,
                "empty": l3._report_empty_message(),
            },
            {
                "section_id": "l4co",
                "title": _("L4 From Cont. Order"),
                "layout": "cont_order",
                "party_column": _("Customer / Cont. Order"),
                "rows": l4_cont_rows,
                "empty": l4_cont._report_empty_message(),
            },
            {
                "section_id": "l5sq",
                "title": _("L5 From Quotation"),
                "layout": "quotation",
                "party_column": _("Customer / Quotation"),
                "rows": l4_sq_rows,
                "empty": l4_sq._report_empty_message(),
            },
            {
                "section_id": "l6",
                "title": _("L6 From Invoices"),
                "layout": "billing",
                "party_column": l6._party_column_label(),
                "rows": l6._collect_rows(),
                "billing": l6,
                "empty": l6._report_empty_message(),
            },
        ]
        for section in sections:
            section["rows"] = self._filter_zero_rows(section.get("rows"))
        return self._apply_search_to_sections(sections)

    def _task_scope_focus_mode(self):
        """Active task-only focus: amc | vat | ct | False."""
        if self.view_amc_task:
            return "amc"
        if self.view_vat_staggers:
            return "vat"
        if self.view_ct_filing:
            return "ct"
        return False

    def _normalize_scope_label(self, scope_name):
        name = (scope_name or "").strip()
        if not name:
            return ""
        parts = name.split("_", 1)
        if len(parts) == 2 and parts[0].isdigit():
            name = parts[1].strip() or name
        return name

    def _scope_matches_task_focus(self, scope_name, focus):
        name = self._normalize_scope_label(scope_name).lower()
        if focus == "amc":
            return name == "erp amc" or name == "amc" or name.endswith(" amc")
        if focus == "vat":
            return name == "vat filing"
        if focus == "ct":
            return name == "ct filing"
        return False

    def _vat_stagger_group_label(self, task):
        """Group VAT Filing tasks under Stagger 1/2/3 (or No Stagger)."""
        stagger_map = {
            "stagger_1": _("Stagger 1"),
            "stagger_2": _("Stagger 2"),
            "stagger_3": _("Stagger 3"),
        }
        key = False
        if hasattr(task, "_erp_task_resolve_stagger_key"):
            key = task._erp_task_resolve_stagger_key()
        if not key and "stagger_type" in task._fields:
            key = task.stagger_type if task.stagger_type in stagger_map else False
        return stagger_map.get(key) or _("No Stagger")

    def _collect_task_focus_sections(self, focus):
        """Single L2-style section: tasks only for AMC / VAT staggers / CT Filing."""
        self.ensure_one()
        period = self.period_start
        ctx = dict(MASTER_COLLECT_CTX, erp_service_master_wizard_id=self.id)
        Billing = self.env["erp.service.monthly.billing.wizard"].with_context(**ctx)
        billing = Billing.new({"period_start": period, "table_type": "task", "view_mode": "all"})
        rows = self._collect_focused_scope_task_rows(billing, focus)
        titles = {
            "amc": _("AMC Tasks (by Due Date)"),
            "vat": _("VAT Staggers (Tasks)"),
            "ct": _("CT Filing Tasks"),
        }
        empties = {
            "amc": _("No ERP AMC tasks with due date in this period."),
            "vat": _("No VAT Filing stagger tasks with due date in this period."),
            "ct": _("No CT Filing tasks with due date in this period."),
        }
        sections = [{
            "section_id": "l2_focus",
            "title": titles.get(focus) or _("Tasks"),
            "layout": "billing",
            "party_column": billing._party_column_label(),
            "rows": self._filter_zero_rows(rows),
            "billing": billing,
            "empty": empties.get(focus) or billing._report_empty_message(),
        }]
        return self._apply_search_to_sections(sections)

    def _collect_focused_scope_task_rows(self, billing, focus):
        """Tasks only (no CRM/CPT/invoice/activity), bucketed by date_deadline."""
        months = billing._month_slots()
        Task = self.env["project.task"]
        domain = billing._task_search_domain(months)
        # Prefer due-date presence so Opening/Future still work via extended buckets.
        domain = domain + [("date_deadline", "!=", False)]
        tasks = Task.search(domain, order="date_deadline, partner_id, project_id, id")
        rows = {}
        for task in tasks:
            scope_name = (
                task.contract_scope_id.name
                if "contract_scope_id" in task._fields and task.contract_scope_id
                else (
                    task.service_contract_id.contract_scope_id.name
                    if "service_contract_id" in task._fields
                    and task.service_contract_id
                    and task.service_contract_id.contract_scope_id
                    else _("No Scope")
                )
            )
            if not self._scope_matches_task_focus(scope_name, focus):
                continue
            amount = esd_billing_amount(task, billing._task_amount(task))
            if not amount:
                continue
            bucket_date = fields.Date.to_date(task.date_deadline)
            month_index = billing._month_index(bucket_date, months)
            if month_index is False:
                continue
            group_scope = (
                self._vat_stagger_group_label(task)
                if focus == "vat"
                else self._normalize_scope_label(scope_name) or _("No Scope")
            )
            partner = task.partner_id or task.project_id.partner_id
            task_label = task.display_name or task.name or ""
            key = (group_scope, partner.display_name or "", task_label, task.id)
            row = rows.setdefault(key, {
                "scope": key[0],
                "customer": key[1],
                "task": task_label,
                "project": task.project_id.display_name if task.project_id else "",
                "contract_id": False,
                "contract_url": billing._record_url(task),
                "contract_line_ids": [],
                "forecast_line_ids": [],
                "months": billing._empty_months(),
                "details": billing._empty_details(),
            })
            row["months"][month_index] += amount
            billing._append_source_detail(row, month_index, _("Task"), task, amount, bucket_date)
        return sorted(rows.values(), key=lambda row: (row["scope"], row["customer"], row["task"]))

    @api.depends(
        "period_start",
        "period_end",
        "lines_folded",
        "lines_unfolded_full",
        "view_scope_wise",
        "view_customer_wise",
        "view_amc_task",
        "view_vat_staggers",
        "view_ct_filing",
        "search_text",
        "focus_section_id",
        "focus_scope_key",
    )
    def _compute_report_html(self):
        for wizard in self:
            wizard.report_html = wizard._render_report_html()

    def _parse_url_model_id(self, url):
        if not url or not isinstance(url, str):
            return None, None
        import urllib.parse as urlparse
        import json
        parsed = urlparse.urlparse(url)
        fragment = parsed.fragment or parsed.path
        if not fragment.startswith('#') and '#' in url:
            fragment = url.split('#', 1)[1]
        
        # parse_qs parses query parameters
        params = urlparse.parse_qs(fragment)
        model = params.get('model', [None])[0]
        res_id = params.get('id', [None])[0]
        return model, res_id

    def _detail_action_target(self, detail):
        """Prefer Cont. Order line_id; else explicit model/res_id; else parse document url."""
        if detail.get("line_id"):
            return "erp.service.contract.line", detail.get("line_id")
        if detail.get("model") and detail.get("res_id"):
            return detail.get("model"), detail.get("res_id")
        return self._parse_url_model_id(detail.get("url"))

    def _mm9_detail_record_refs(self, details):
        """Unique movable records inside a month cell."""
        refs = []
        seen = set()
        for detail in details or []:
            model, res_id = self._detail_action_target(detail)
            if not model or not res_id:
                continue
            try:
                res_id = int(res_id)
            except (TypeError, ValueError):
                continue
            key = (model, res_id)
            if key in seen:
                continue
            seen.add(key)
            refs.append({"model": model, "id": res_id})
        return refs

    def _mm9_interact_row_key(self, section_id, row):
        return "|".join([
            str(section_id or ""),
            str(row.get("contract_id") or ""),
            str(row.get("line_id") or ""),
            str(row.get("scope") or ""),
            str(row.get("customer") or ""),
            str(row.get("task") or ""),
        ])

    def _mm9_action_buttons_html(self, model, res_id, inline=False):
        """Delete / Cancel / Remove buttons for amount/drilldown cells."""
        if not model or not res_id:
            return ""
        margin = "margin-right: 5px;" if inline else ""
        valign = "vertical-align: middle; display: inline-block;" if inline else "line-height: 1;"
        return (
            "<button type='button' class='o_mm9_delete_btn fa fa-minus-circle' draggable='false' "
            "data-model='%s' data-res-id='%s' "
            "title='Delete record (database unlink)' style='"
            "color: #ef4444; cursor: pointer; font-size: 13px; background: none; border: none; "
            "padding: 2px; %s %s'"
            "></button>"
            "<button type='button' class='o_mm9_cancel_btn fa fa-ban' draggable='false' "
            "data-model='%s' data-res-id='%s' "
            "title='Cancel this document' style='"
            "color: #b91c1c; cursor: pointer; font-size: 13px; background: none; border: none; "
            "padding: 2px; %s %s'"
            "></button>"
            "<button type='button' class='o_mm9_remove_btn fa fa-times-circle' draggable='false' "
            "data-model='%s' data-res-id='%s' "
            "title='Remove from master table (keep document)' style='"
            "color: #f97316; cursor: pointer; font-size: 13px; background: none; border: none; "
            "padding: 2px; %s %s'"
            "></button>"
            % (
                model, res_id, margin, valign,
                model, res_id, margin, valign,
                model, res_id, margin, valign,
            )
        )

    def _render_month_cell(self, amount, details):
        formatted = self._format_amount(amount)
        if not formatted:
            return "<td class='o_mm9_amount'></td>"
        detail_html = []
        for detail in details or []:
            detail_amount = self._format_amount(detail.get("amount"))
            if not detail_amount:
                continue
            model, res_id = self._detail_action_target(detail)
            buttons_html = self._mm9_action_buttons_html(model, res_id, inline=True)
            detail_html.append(
                "<div style='display: flex; align-items: center; margin-top: 3px;'>"
                "%s"
                "<a class='o_mm9_source' href='%s' style='flex: 1; margin-top: 0;'>"
                "<span>%s</span><strong>%s</strong>"
                "</a>"
                "</div>"
                % (
                    buttons_html,
                    html_escape(detail.get("url") or "#"),
                    html_escape(detail.get("source") or detail.get("name") or ""),
                    html_escape(detail_amount),
                )
            )
        return (
            "<td class='o_mm9_amount'><details class='o_mm9_drill'><summary>%s</summary>%s</details></td>"
            % (formatted, "".join(detail_html))
        )

    def _render_month_cell_editable(
        self,
        amount,
        details,
        contract_id=None,
        month_start=None,
        layout=None,
        consecutive_empty=0,
        prefilled_amount=0.0,
        left_empty=False,
        right_empty=False,
        left_date=None,
        right_date=None,
        left_consecutive=0,
        right_consecutive=0,
        row_key="",
        allow_create=False,
        extra_td_class="",
        scope_id=None,
        scope_name="",
    ):
        """Unified month cell for all L levels: drag-move, drop, left/right create, + create."""
        formatted = self._format_amount(amount)
        date_str = fields.Date.to_string(month_start) if month_start else ""
        contract_attr = int(contract_id) if contract_id else ""
        row_key_esc = html_escape(row_key or "")
        td_extra = extra_td_class or ""
        scope_attr = int(scope_id) if scope_id else ""
        scope_name_esc = html_escape(scope_name or "")
        scope_data = "data-scope-id='%s' data-scope-name='%s'" % (scope_attr, scope_name_esc)

        if not formatted:
            # Empty month: drop target (+ create when allowed)
            if not date_str or not row_key:
                return "<td class='o_mm9_amount%s'></td>" % td_extra
            create_btn = ""
            if allow_create and contract_attr:
                create_btn = (
                    "<button class='o_mm9_missed_btn btn btn-xs btn-warning' "
                    "data-contract-id='%s' data-date='%s' data-consecutive-empty='%s' "
                    "data-prefilled-amount='%s' data-row-key='%s' %s "
                    "title='Create Cont. Order starting from this month' style='"
                    "display: none; position: absolute; top: 50%%; left: 50%%; transform: translate(-50%%, -50%%); "
                    "padding: 1px 6px; font-size: 12px; font-weight: bold; border-radius: 4px; z-index: 5;'"
                    ">+</button>"
                    % (contract_attr, date_str, consecutive_empty, prefilled_amount, row_key_esc, scope_data)
                )
            return (
                "<td class='o_mm9_amount o_mm9_missed_cell o_mm9_drop_target%s' "
                "data-contract-id='%s' data-date='%s' data-consecutive-empty='%s' "
                "data-prefilled-amount='%s' data-row-key='%s' %s "
                "style='position: relative; height: 32px; min-width: 60px;'>"
                "%s"
                "</td>"
                % (
                    td_extra,
                    contract_attr, date_str, consecutive_empty, prefilled_amount, row_key_esc, scope_data,
                    create_btn,
                )
            )

        detail_html = []
        for detail in details or []:
            detail_amount = self._format_amount(detail.get("amount"))
            if not detail_amount:
                continue
            model, res_id = self._detail_action_target(detail)
            buttons_html = self._mm9_action_buttons_html(model, res_id, inline=True)
            detail_html.append(
                "<div style='display: flex; align-items: center; margin-top: 3px;'>"
                "%s"
                "<a class='o_mm9_source' href='%s' style='flex: 1; margin-top: 0;'>"
                "<span>%s</span><strong>%s</strong>"
                "</a>"
                "</div>"
                % (
                    buttons_html,
                    html_escape(detail.get("url") or "#"),
                    html_escape(detail.get("source") or detail.get("name") or ""),
                    html_escape(detail_amount),
                )
            )

        refs = self._mm9_detail_record_refs(details)
        # CPT register cells are forecast occurrences of the same contract —
        # allow Create (+/arrows), but drag-move only real documents (not the CPT itself).
        drag_refs = [r for r in refs if r["model"] != "erp.service.contract"]
        refs_attr = html_escape(
            ",".join("%s:%s" % (r["model"], r["id"]) for r in drag_refs)
        )
        amount_val = float(amount or 0.0)
        left_date_str = fields.Date.to_string(left_date) if left_date else ""
        right_date_str = fields.Date.to_string(right_date) if right_date else ""
        left_arrow = ""
        right_arrow = ""
        if allow_create and contract_attr and left_empty and left_date_str:
            left_arrow = (
                "<button type='button' class='o_mm9_arrow_btn o_mm9_arrow_left' "
                "data-direction='left' data-contract-id='%s' data-date='%s' "
                "data-amount='%s' data-consecutive-empty='%s' data-row-key='%s' %s "
                "title='Create order in previous empty month(s)'>"
                "<i class='fa fa-chevron-left'></i></button>"
                % (contract_attr, left_date_str, amount_val, left_consecutive or 1, row_key_esc, scope_data)
            )
        if allow_create and contract_attr and right_empty and right_date_str:
            right_arrow = (
                "<button type='button' class='o_mm9_arrow_btn o_mm9_arrow_right' "
                "data-direction='right' data-contract-id='%s' data-date='%s' "
                "data-amount='%s' data-consecutive-empty='%s' data-row-key='%s' %s "
                "title='Create order in next empty month(s)'>"
                "<i class='fa fa-chevron-right'></i></button>"
                % (contract_attr, right_date_str, amount_val, right_consecutive or 1, row_key_esc, scope_data)
            )

        drag_cls = " o_mm9_filled_cell"
        drag_attrs = ""
        if date_str and row_key:
            drag_cls += " o_mm9_draggable"
            drag_attrs = (
                " draggable='true' data-contract-id='%s' data-date='%s' data-amount='%s' "
                "data-row-key='%s' data-record-refs='%s' %s "
                "title='Drag to an empty month on this row to copy amount'"
                % (contract_attr, date_str, amount_val, row_key_esc, refs_attr, scope_data)
            )
        return (
            "<td class='o_mm9_amount%s%s'%s style='position: relative;'>"
            "%s"
            "<details class='o_mm9_drill'><summary>%s</summary>%s</details>"
            "%s"
            "</td>"
            % (
                drag_cls,
                td_extra,
                drag_attrs,
                left_arrow,
                formatted,
                "".join(detail_html),
                right_arrow,
            )
        )

    def _render_total_cell(self, total):
        formatted = self._format_amount(total)
        if not formatted:
            return "<td class='o_mm9_amount o_mm9_row_total'></td>"
        return "<td class='o_mm9_amount o_mm9_row_total'>%s</td>" % formatted

    def _render_crm_customer_cell(self, row):
        customer = (row.get("customer") or "").strip()
        task = (row.get("task") or "").strip()
        lead_url = row.get("lead_url") or ""
        if customer:
            main_label = customer
            sub_label = task if task and task != customer else ""
        else:
            main_label = task or "-"
            sub_label = ""
        short, full = self._mm9_short_label(main_label, 20)
        main_html = html_escape(short)
        title_attr = ' title="%s"' % html_escape(full)
        if lead_url:
            inner = "<a class='o_mm9_customer_link' href='%s'%s>%s</a>" % (
                html_escape(lead_url), title_attr, main_html,
            )
        else:
            inner = "<span class='o_mm9_customer_text'%s>%s</span>" % (title_attr, main_html)
        sub = "<div class='o_mm9_task_sub'>%s</div>" % html_escape(sub_label) if sub_label else ""
        return "<div class='o_mm9_customer_cell'>%s%s</div>" % (inner, sub)

    def _render_billing_customer_cell(self, billing_wizard, row):
        raw_name = billing_wizard._party_cell_value(row)
        # Wider Section column (+30px): allow a few more visible characters.
        short_limit = 28 if self._task_scope_focus_mode() else 20
        short, full = self._mm9_short_label(raw_name, short_limit)
        customer_name = html_escape(short)
        title_attr = ' title="%s"' % html_escape(full)
        contract_url = row.get("contract_url") or ""
        if contract_url:
            customer_html = "<a class='o_mm9_customer_link' href='%s'%s>%s</a>" % (
                html_escape(contract_url),
                title_attr,
                customer_name,
            )
        else:
            customer_html = "<span class='o_mm9_customer_text'%s>%s</span>" % (title_attr, customer_name)
        return "<div class='o_mm9_customer_cell'>%s</div>" % customer_html

    def _render_quotation_customer_cell(self, row):
        short, full = self._mm9_short_label(row.get("customer") or "-", 20)
        customer_name = html_escape(short)
        title_attr = ' title="%s"' % html_escape(full)
        url = row.get("lead_url") or ""
        task = html_escape(row.get("task") or "")
        if url:
            inner = "<a class='o_mm9_customer_link' href='%s'%s>%s</a>" % (
                html_escape(url), title_attr, customer_name,
            )
        else:
            inner = "<span class='o_mm9_customer_text'%s>%s</span>" % (title_attr, customer_name)
        sub = "<div class='o_mm9_task_sub'>%s</div>" % task if task else ""
        return "<div class='o_mm9_customer_cell'>%s%s</div>" % (inner, sub)

    def _render_cont_order_line_cell(self, row):
        """Under client fold: show only order/ref (not repeated customer name)."""
        order_label = (row.get("task") or row.get("name") or "").strip()
        if not order_label:
            order_label = (row.get("customer") or "-").strip()
        short, full = self._mm9_short_label(order_label, 20)
        url = row.get("lead_url") or row.get("contract_url") or ""
        label_html = html_escape(short)
        title_attr = ' title="%s"' % html_escape(full)
        if url:
            inner = "<a class='o_mm9_customer_link o_mm9_order_link' href='%s'%s>%s</a>" % (
                html_escape(url),
                title_attr,
                label_html,
            )
        else:
            inner = "<span class='o_mm9_customer_text o_mm9_order_text'%s>%s</span>" % (
                title_attr, label_html,
            )
        return "<div class='o_mm9_customer_cell o_mm9_order_only'>%s</div>" % inner

    def _mm9_row_scope_id(self, row):
        """Resolve scope Many2one id from master-table row / neighbor order details."""
        scope_id = row.get("scope_id")
        if scope_id:
            try:
                return int(scope_id)
            except (TypeError, ValueError):
                pass
        line_id = row.get("line_id")
        if line_id:
            line = self.env["erp.service.contract.line"].browse(int(line_id)).exists()
            if line and line.contract_scope_id:
                return line.contract_scope_id.id
            if line and line.contract_id and line.contract_id.contract_scope_id:
                return line.contract_id.contract_scope_id.id
        # Prefer scope from any month detail that already carries scope_id (left/right order).
        for details in row.get("details") or []:
            for detail in details or []:
                detail_scope = detail.get("scope_id")
                if detail_scope:
                    try:
                        return int(detail_scope)
                    except (TypeError, ValueError):
                        continue
                detail_line_id = detail.get("line_id")
                if detail_line_id:
                    line = self.env["erp.service.contract.line"].browse(int(detail_line_id)).exists()
                    if line and line.contract_scope_id:
                        return line.contract_scope_id.id
        contract_id = row.get("contract_id")
        if contract_id:
            contract = self.env["erp.service.contract"].browse(int(contract_id)).exists()
            if contract and contract.contract_scope_id:
                return contract.contract_scope_id.id
        scope_name = (row.get("scope") or "").strip()
        if scope_name and scope_name != _("No Scope"):
            # Strip optional numeric prefix used in some L4 labels (e.g. "1_CT Filing").
            clean = scope_name
            parts = scope_name.split("_", 1)
            if len(parts) == 2 and parts[0].isdigit():
                clean = parts[1].strip() or scope_name
            scope = self.env["erp.service.contract.scope"].sudo().search(
                ["|", ("name", "=", clean), ("name", "=", scope_name)], limit=1
            )
            if scope:
                return scope.id
        return False

    def _render_detail_row(self, serial, row, section_id, extra_class="", extra_attrs="", layout="crm", billing_wizard=None):
        if not self._row_has_amount(row):
            return ""
        contract_id = row.get("contract_id") or ""
        # Create (+ / arrows) whenever a CPT/Contract is linked — same rule as Cont. Order.
        allow_create = bool(contract_id)
        row_key = self._mm9_interact_row_key(section_id, row)
        scope_id = self._mm9_row_scope_id(row)
        scope_name = (row.get("scope") or "").strip()
        months = self._month_slots()
        month_cells = []
        for index, amount in enumerate(row["months"]):
            if index == MASTER_OPENING_INDEX:
                # Opening Pending column removed from L1 Master UI.
                continue
            month_start = self._master_column_date(index, months)

            consecutive_empty = 0
            prefilled_amount = 0.0
            left_empty = False
            right_empty = False
            left_date = None
            right_date = None
            left_consecutive = 0
            right_consecutive = 0

            # Neighbor / prefilled amount — unified for every L level
            for idx in range(index, len(row["months"])):
                if not row["months"][idx]:
                    consecutive_empty += 1
                else:
                    break
            for idx in range(index - 1, -1, -1):
                if idx == MASTER_OPENING_INDEX:
                    continue
                if row["months"][idx]:
                    prefilled_amount = row["months"][idx]
                    break
            if not prefilled_amount:
                for idx in range(index + 1, len(row["months"])):
                    if row["months"][idx]:
                        prefilled_amount = row["months"][idx]
                        break
            if not prefilled_amount and contract_id:
                contract = self.env["erp.service.contract"].browse(contract_id).exists()
                if contract:
                    prefilled_amount = (
                        contract.monthly_amount
                        or contract.invoice_value
                        or contract.contract_amount
                        or 0.0
                    )
            if amount:
                # Do not treat hidden Opening Pending as a left create target.
                if index > MASTER_MONTH_OFFSET and not row["months"][index - 1]:
                    left_empty = True
                    for idx in range(index - 1, MASTER_OPENING_INDEX, -1):
                        if not row["months"][idx]:
                            left_consecutive += 1
                            left_date = self._master_column_date(idx, months)
                        else:
                            break
                if index + 1 < len(row["months"]) and not row["months"][index + 1]:
                    right_empty = True
                    right_date = self._master_column_date(index + 1, months)
                    for idx in range(index + 1, len(row["months"])):
                        if not row["months"][idx]:
                            right_consecutive += 1
                        else:
                            break

            if index == MASTER_Y2027_INDEX:
                extra_td_class = " o_mm9_col_extra o_mm9_col_y2027"
            elif index == MASTER_FUTURE_INDEX:
                extra_td_class = " o_mm9_col_extra o_mm9_col_future"
            else:
                extra_td_class = " o_mm9_month_slot"

            cell = self._render_month_cell_editable(
                amount,
                row["details"][index],
                contract_id=contract_id,
                month_start=month_start,
                layout=layout,
                consecutive_empty=consecutive_empty,
                prefilled_amount=prefilled_amount,
                left_empty=left_empty,
                right_empty=right_empty,
                left_date=left_date,
                right_date=right_date,
                left_consecutive=left_consecutive,
                right_consecutive=right_consecutive,
                row_key=row_key,
                allow_create=allow_create,
                extra_td_class=extra_td_class,
                scope_id=scope_id,
                scope_name=scope_name,
            )
            month_cells.append(cell)
        month_cells = "".join(month_cells)

        if layout == "billing" and billing_wizard:
            customer_cell = self._render_billing_customer_cell(billing_wizard, row)
        elif layout == "cont_order" and "o_mm9_customer_child" in (extra_class or ""):
            # Nested under client fold: order label only (saves height / no name repeat).
            customer_cell = self._render_cont_order_line_cell(row)
        elif layout in ("quotation", "cont_order"):
            customer_cell = self._render_quotation_customer_cell(row)
        else:
            customer_cell = self._render_crm_customer_cell(row)
        section_attr = "data-section='%s'" % html_escape(section_id)
        scope_row_attrs = "data-scope-id='%s' data-scope-name='%s'" % (
            int(scope_id) if scope_id else "",
            html_escape(scope_name),
        )
        merged_attrs = "%s %s" % (section_attr, scope_row_attrs)
        if extra_attrs:
            merged_attrs = "%s %s" % (extra_attrs, merged_attrs)

        url = row.get("lead_url") or row.get("contract_url") or ""
        model, res_id = self._parse_url_model_id(url)
        if row.get("line_id"):
            model = "erp.service.contract.line"
            res_id = row.get("line_id")
        elif row.get("contract_id") and not model:
            model = "erp.service.contract"
            res_id = row.get("contract_id")
        elif row.get("contract_id") and model not in (
            "crm.lead",
            "project.task",
            "erp.service.contract",
            "erp.service.contract.line",
            "sale.order",
            "account.move",
        ):
            model = "erp.service.contract"
            res_id = row.get("contract_id")
        # Checkbox column + Sr column (side-by-side) to keep row height compact.
        select_html = ""
        if model and res_id:
            select_html = (
                "<label class='o_mm9_select_label' title='Select for bulk action'>"
                "<input type='checkbox' class='o_mm9_row_select' "
                "data-model='%s' data-res-id='%s'/></label>"
                % (html_escape(str(model)), int(res_id))
            )
        create_part = ""

        return (
            "<tr class='o_mm9_detail_row %s' %s>"
            "<td class='o_mm9_check o_mm9_sticky_check'>%s</td>"
            "<td class='o_mm9_sr o_mm9_sticky_sr'><span class='o_mm9_sr_num'>%s</span>%s</td>"
            "<td class='o_mm9_sticky_label'>%s</td>"
            "<td class='o_mm9_optional o_mm9_col_user'>%s</td>"
            "<td class='o_mm9_optional o_mm9_col_team'>%s</td>"
            "<td class='o_mm9_optional o_mm9_col_task'>%s</td>"
            "<td class='o_mm9_optional o_mm9_col_project'>%s</td>"
            "%s%s</tr>"
        ) % (
            html_escape(extra_class or ""),
            merged_attrs,
            select_html,
            serial,
            create_part,
            customer_cell,
            html_escape(row.get("user_name") or "-"),
            html_escape(row.get("team_name") or "-"),
            html_escape(row.get("task") or "-") if layout == "billing" else "",
            html_escape(row.get("project") or "-") if layout == "billing" else "",
            month_cells,
            self._render_total_cell(self._visible_amount_total(row["months"])),
        )

    def _amount_cells(self, totals, subtotal=False):
        base = "o_mm9_amount o_mm9_subtotal" if subtotal else "o_mm9_amount"
        parts = []
        n = self._display_month_count()
        for i, amount in enumerate(self._visible_amount_totals(totals)):
            if i == n:
                extra = " o_mm9_col_extra o_mm9_col_y2027"
            elif i > n:
                extra = " o_mm9_col_extra o_mm9_col_future"
            else:
                extra = " o_mm9_month_slot"
            parts.append("<td class='%s%s'>%s</td>" % (base, extra, self._format_amount(amount)))
        return "".join(parts)

    def _folded_scope_row(self, scope_name, totals, child_rows, section_id, scope_key, serial=1, label_suffix=True):
        if label_suffix:
            label = "%s Sub Total" % (scope_name or "")
        else:
            label = scope_name or "-"
        short, full = self._mm9_short_label(label, 20)
        return (
            "<tr class='o_mm9_scope_total o_mm9_folded_scope o_mm9_section_child o_mm9_section_child_%s' "
            "data-mm9-row-type='scope' data-mm9-section-id='%s' data-mm9-scope-key='%s'>"
            "<td class='o_mm9_check o_mm9_sticky_check'></td>"
            "<td class='o_mm9_sr o_mm9_sticky_sr'><span class='o_mm9_scope_sr'>%s</span></td>"
            "<td class='o_mm9_sticky_label'><span class='o_mm9_folded_label' title='%s'>%s</span></td>"
            "<td class='o_mm9_optional o_mm9_col_user'></td>"
            "<td class='o_mm9_optional o_mm9_col_team'></td>"
            "<td class='o_mm9_optional o_mm9_col_task'></td>"
            "<td class='o_mm9_optional o_mm9_col_project'></td>"
            "%s<td class='o_mm9_amount'>%s</td></tr>%s"
        ) % (
            html_escape(section_id),
            html_escape(section_id),
            html_escape(scope_key),
            int(serial),
            html_escape(full),
            html_escape(short),
            self._amount_cells(totals, subtotal=True),
            self._format_amount(self._visible_amount_total(totals)),
            "".join(child_rows),
        )

    def _folded_customer_row(self, customer_name, totals, child_rows, section_id, scope_key, customer_key):
        child_count = len(child_rows or [])
        label = customer_name or "-"
        if child_count:
            label = "%s (%s)" % (label, child_count)
        short, full = self._mm9_short_label(label, 20)
        return (
            "<tr class='o_mm9_customer_total o_mm9_scope_child o_mm9_scope_child_%s' "
            "data-mm9-row-type='customer' data-mm9-section-id='%s' data-mm9-scope-key='%s' "
            "data-mm9-customer-key='%s' title='Click to show/hide orders'>"
            "<td class='o_mm9_check o_mm9_sticky_check'></td>"
            "<td class='o_mm9_sr o_mm9_sticky_sr'><span class='o_mm9_customer_folded_label'></span></td>"
            "<td class='o_mm9_sticky_label'><span class='o_mm9_customer_group_name' title='%s'>%s</span></td>"
            "<td class='o_mm9_optional o_mm9_col_user'></td>"
            "<td class='o_mm9_optional o_mm9_col_team'></td>"
            "<td class='o_mm9_optional o_mm9_col_task'></td>"
            "<td class='o_mm9_optional o_mm9_col_project'></td>"
            "%s<td class='o_mm9_amount'>%s</td></tr>%s"
        ) % (
            html_escape(scope_key),
            html_escape(section_id),
            html_escape(scope_key),
            html_escape(customer_key),
            html_escape(full),
            html_escape(short),
            self._amount_cells(totals, subtotal=True),
            self._format_amount(self._visible_amount_total(totals)),
            "".join(child_rows),
        )

    def _folded_section_row(self, title, totals, child_rows, section_id):
        short, full = self._mm9_short_label(title, 20)
        return (
            "<tr class='o_mm9_section_total o_mm9_folded_section' "
            "data-mm9-row-type='section' data-mm9-section-id='%s'>"
            "<td colspan='3' class='o_mm9_col_label o_mm9_sticky_block'>"
            "<span class='o_mm9_section_label' title='%s'>%s</span></td>"
            "<td class='o_mm9_optional o_mm9_col_user'></td>"
            "<td class='o_mm9_optional o_mm9_col_team'></td>"
            "<td class='o_mm9_optional o_mm9_col_task'></td>"
            "<td class='o_mm9_optional o_mm9_col_project'></td>"
            "%s<td class='o_mm9_amount'>%s</td></tr>%s"
        ) % (
            html_escape(section_id),
            html_escape(full),
            html_escape(short),
            self._amount_cells(totals, subtotal=True),
            self._format_amount(self._visible_amount_total(totals)),
            "".join(child_rows),
        )

    def _append_scope_group(
        self, section_inner_rows, scope_name, scope_totals, scope_detail_rows, section_id, scope_key, serial=1
    ):
        if self.focus_scope_key and scope_key != self.focus_scope_key:
            return
        if not scope_detail_rows or not self._months_have_amount(scope_totals):
            return
        section_inner_rows.append(
            self._folded_scope_row(
                scope_name, scope_totals, scope_detail_rows, section_id, scope_key, serial=serial
            )
        )

    def _build_scope_only_section(self, section):
        section_id = section["section_id"]
        rows = sorted(
            self._filter_zero_rows(section.get("rows") or []),
            key=lambda r: (self._scope_sort_key(r.get("scope")), r.get("customer"), r.get("task")),
        )
        layout = section["layout"]
        billing = section.get("billing")
        section_totals = self._empty_months()
        task_focus = self._task_scope_focus_mode()

        # AMC / VAT / CT task views: flat expanded task list (no section/scope summary rows).
        if task_focus:
            flat_rows = []
            serial = 1
            for row in rows:
                if not self._row_has_amount(row):
                    continue
                for index, amount in enumerate(row["months"]):
                    section_totals[index] += amount
                detail_row = self._render_detail_row(
                    serial,
                    row,
                    section_id,
                    extra_class="o_mm9_task_focus_row",
                    extra_attrs="",
                    layout=layout,
                    billing_wizard=billing,
                )
                if detail_row:
                    flat_rows.append(detail_row)
                serial += 1
            return "".join(flat_rows), section_totals

        scope_totals = self._empty_months()
        scope_detail_rows = []
        section_inner_rows = []
        current_scope = False
        current_scope_key = ""
        scope_index = 0
        serial = 1

        for row in rows:
            if not self._row_has_amount(row):
                continue
            if current_scope and current_scope != row["scope"]:
                self._append_scope_group(
                    section_inner_rows,
                    current_scope,
                    scope_totals,
                    scope_detail_rows,
                    section_id,
                    current_scope_key,
                    serial=scope_index,
                )
                scope_totals = self._empty_months()
                scope_detail_rows = []
            if current_scope != row["scope"]:
                current_scope = row["scope"]
                scope_index += 1
                current_scope_key = self._mm9_stable_key(section_id, "scope", current_scope)
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                section_totals[index] += amount
            detail_row = self._render_detail_row(
                serial,
                row,
                section_id,
                extra_class="o_mm9_scope_child o_mm9_scope_child_%s" % current_scope_key,
                extra_attrs="data-scope='%s'" % html_escape(current_scope_key),
                layout=layout,
                billing_wizard=billing,
            )
            if detail_row:
                scope_detail_rows.append(detail_row)
            serial += 1

        if current_scope:
            self._append_scope_group(
                section_inner_rows,
                current_scope,
                scope_totals,
                scope_detail_rows,
                section_id,
                current_scope_key,
                serial=scope_index,
            )
        return self._folded_section_row(section["title"], section_totals, section_inner_rows, section_id), section_totals

    def _build_cont_order_section(self, section):
        section_id = section["section_id"]
        rows = sorted(
            self._filter_zero_rows(section.get("rows") or []),
            key=lambda r: (self._scope_sort_key(r.get("scope")), r.get("customer"), r.get("task")),
        )
        section_totals = self._empty_months()
        scope_totals = self._empty_months()
        scope_inner_rows = []
        section_inner_rows = []
        current_scope = False
        current_scope_key = ""
        scope_index = 0
        customer_index = 0
        serial = 1

        for row in rows:
            if not self._row_has_amount(row):
                continue
            if current_scope and current_scope != row["scope"]:
                self._append_scope_group(
                    section_inner_rows,
                    current_scope,
                    scope_totals,
                    scope_inner_rows,
                    section_id,
                    current_scope_key,
                    serial=scope_index,
                )
                scope_totals = self._empty_months()
                scope_inner_rows = []
            if current_scope != row["scope"]:
                current_scope = row["scope"]
                scope_index += 1
                current_scope_key = self._mm9_stable_key(section_id, "scope", current_scope)
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                section_totals[index] += amount
            customer_index += 1
            current_customer_key = self._mm9_stable_key(
                section_id, "cust", current_scope, row.get("customer")
            )
            child_rows = []
            child_source = row.get("children") or []
            if child_source:
                for child in child_source:
                    detail_row = self._render_detail_row(
                        serial,
                        child,
                        section_id,
                        extra_class="o_mm9_customer_child o_mm9_customer_child_%s" % current_customer_key,
                        extra_attrs="data-customer='%s'" % html_escape(current_customer_key),
                        layout="cont_order",
                    )
                    if detail_row:
                        child_rows.append(detail_row)
                    serial += 1
            else:
                detail_row = self._render_detail_row(
                    serial,
                    row,
                    section_id,
                    extra_class="o_mm9_customer_child o_mm9_customer_child_%s" % current_customer_key,
                    extra_attrs="data-customer='%s'" % html_escape(current_customer_key),
                    layout="cont_order",
                )
                if detail_row:
                    child_rows.append(detail_row)
                serial += 1
            scope_inner_rows.append(
                self._folded_customer_row(
                    row.get("customer"),
                    row["months"],
                    child_rows,
                    section_id,
                    current_scope_key,
                    current_customer_key,
                )
            )

        if current_scope:
            self._append_scope_group(
                section_inner_rows,
                current_scope,
                scope_totals,
                scope_inner_rows,
                section_id,
                current_scope_key,
                serial=scope_index,
            )
        return self._folded_section_row(section["title"], section_totals, section_inner_rows, section_id), section_totals

    def _mm9_row_scope_label(self, row):
        return (row.get("scope") or "").strip() or _("No Scope")

    def _mm9_row_customer_label(self, row):
        return (row.get("customer") or "").strip() or _("No Customer")

    def _mm9_sum_row_months(self, totals, row):
        for index, amount in enumerate(row.get("months") or []):
            totals[index] += amount or 0.0

    def _render_value_lines_under_doc(self, section, rows, doc_key):
        """Leaf value / order lines under a document-type fold (green level)."""
        layout = section.get("layout") or "crm"
        billing = section.get("billing")
        html_rows = []
        serial = 1
        sorted_rows = sorted(
            self._filter_zero_rows(rows or []),
            key=lambda r: (r.get("task") or "", r.get("customer") or ""),
        )
        child_cls = "o_mm9_customer_child o_mm9_customer_child_%s" % doc_key
        child_attrs = "data-customer='%s'" % html_escape(doc_key)

        if layout == "cont_order":
            for row in sorted_rows:
                if not self._row_has_amount(row):
                    continue
                child_source = row.get("children") or []
                if child_source:
                    for child in child_source:
                        detail_row = self._render_detail_row(
                            serial,
                            child,
                            section["section_id"],
                            extra_class=child_cls,
                            extra_attrs=child_attrs,
                            layout="cont_order",
                        )
                        if detail_row:
                            html_rows.append(detail_row)
                        serial += 1
                else:
                    detail_row = self._render_detail_row(
                        serial,
                        row,
                        section["section_id"],
                        extra_class=child_cls,
                        extra_attrs=child_attrs,
                        layout="cont_order",
                    )
                    if detail_row:
                        html_rows.append(detail_row)
                    serial += 1
            return html_rows

        for row in sorted_rows:
            if not self._row_has_amount(row):
                continue
            detail_row = self._render_detail_row(
                serial,
                row,
                section["section_id"],
                extra_class=child_cls,
                extra_attrs=child_attrs,
                layout=layout,
                billing_wizard=billing,
            )
            if detail_row:
                html_rows.append(detail_row)
            serial += 1
        return html_rows

    def _render_doc_type_fold(self, section, rows, top_id, mid_key, serial=1):
        """Document type as green fold under mid group (scope_child of mid_key)."""
        doc_key = self._mm9_stable_key(mid_key, "doc", section.get("section_id"))
        totals = self._empty_months()
        for row in rows or []:
            self._mm9_sum_row_months(totals, row)
        value_rows = self._render_value_lines_under_doc(section, rows, doc_key)
        return self._folded_customer_row(
            section.get("title") or section.get("section_id") or "-",
            totals,
            value_rows,
            top_id,
            mid_key,
            doc_key,
        )

    def _iter_section_order(self, sections):
        order = []
        for section in sections:
            sid = section.get("section_id")
            if sid and sid not in order:
                order.append(sid)
        return order

    def _collect_triple_buckets(self, sections, top_key_fn, mid_key_fn):
        """Build nested totals: top → mid → doc(section_id)."""
        buckets = {}
        section_by_id = {}
        for section in sections:
            sid = section.get("section_id")
            if sid:
                section_by_id[sid] = section
            for row in self._filter_zero_rows(section.get("rows") or []):
                if not self._row_has_amount(row):
                    continue
                top_name = top_key_fn(row)
                mid_name = mid_key_fn(row)
                top = buckets.setdefault(top_name, {"totals": self._empty_months(), "mids": {}})
                mid = top["mids"].setdefault(mid_name, {"totals": self._empty_months(), "docs": {}})
                doc = mid["docs"].setdefault(
                    sid,
                    {"section": section, "rows": [], "totals": self._empty_months()},
                )
                doc["rows"].append(row)
                for index, amount in enumerate(row.get("months") or []):
                    amt = amount or 0.0
                    doc["totals"][index] += amt
                    mid["totals"][index] += amt
                    top["totals"][index] += amt
        return buckets, section_by_id

    def _build_scope_wise_report(self, sections):
        """Scope (top) → Customer → document type → value lines. Missing scope → No Scope."""
        buckets, _section_by_id = self._collect_triple_buckets(
            sections,
            top_key_fn=self._mm9_row_scope_label,
            mid_key_fn=self._mm9_row_customer_label,
        )
        section_order = self._iter_section_order(sections)
        body_parts = []
        master_totals = self._empty_months()

        for scope_name in sorted(buckets.keys(), key=self._scope_sort_key):
            top = buckets[scope_name]
            top_id = self._mm9_stable_key("sw", scope_name)
            mid_inner = []
            mid_serial = 0
            for customer_name in sorted(top["mids"].keys(), key=lambda n: (n or "").lower()):
                mid = top["mids"][customer_name]
                mid_serial += 1
                mid_key = self._mm9_stable_key(top_id, "cust", customer_name)
                doc_inner = []
                doc_serial = 0
                for sid in section_order:
                    if sid not in mid["docs"]:
                        continue
                    doc = mid["docs"][sid]
                    doc_serial += 1
                    doc_inner.append(
                        self._render_doc_type_fold(
                            doc["section"], doc["rows"], top_id, mid_key, serial=doc_serial
                        )
                    )
                mid_inner.append(
                    self._folded_scope_row(
                        customer_name,
                        mid["totals"],
                        doc_inner,
                        top_id,
                        mid_key,
                        serial=mid_serial,
                        label_suffix=False,
                    )
                )
            body_parts.append(
                self._folded_section_row(scope_name, top["totals"], mid_inner, top_id)
            )
            for index, amount in enumerate(top["totals"]):
                master_totals[index] += amount
        return "".join(body_parts), master_totals

    def _build_customer_wise_report(self, sections):
        """Customer (top) → Scope → document type → value lines."""
        buckets, _section_by_id = self._collect_triple_buckets(
            sections,
            top_key_fn=self._mm9_row_customer_label,
            mid_key_fn=self._mm9_row_scope_label,
        )
        section_order = self._iter_section_order(sections)
        body_parts = []
        master_totals = self._empty_months()

        for customer_name in sorted(buckets.keys(), key=lambda n: (n or "").lower()):
            top = buckets[customer_name]
            top_id = self._mm9_stable_key("cw", customer_name)
            mid_inner = []
            mid_serial = 0
            for scope_name in sorted(top["mids"].keys(), key=self._scope_sort_key):
                mid = top["mids"][scope_name]
                mid_serial += 1
                mid_key = self._mm9_stable_key(top_id, "scope", scope_name)
                doc_inner = []
                doc_serial = 0
                for sid in section_order:
                    if sid not in mid["docs"]:
                        continue
                    doc = mid["docs"][sid]
                    doc_serial += 1
                    doc_inner.append(
                        self._render_doc_type_fold(
                            doc["section"], doc["rows"], top_id, mid_key, serial=doc_serial
                        )
                    )
                mid_inner.append(
                    self._folded_scope_row(
                        scope_name,
                        mid["totals"],
                        doc_inner,
                        top_id,
                        mid_key,
                        serial=mid_serial,
                        label_suffix=False,
                    )
                )
            body_parts.append(
                self._folded_section_row(customer_name, top["totals"], mid_inner, top_id)
            )
            for index, amount in enumerate(top["totals"]):
                master_totals[index] += amount
        return "".join(body_parts), master_totals

    def _export_headers(self, months):
        return (
            ["Level", "Section", "Scope", "Customer / Party", "Task / Detail"]
            + [month["label"] for month in months]
            + [_("Year 2027"), _("Future"), _("Total")]
        )

    def _export_amount_cells(self, totals):
        visible = self._visible_amount_totals(totals)
        return [self._format_amount(amount) for amount in visible] + [
            self._format_amount(self._visible_amount_total(totals))
        ]

    def _export_line(self, level, section, scope, customer, task, totals):
        return [level, section or "", scope or "", customer or "", task or ""] + self._export_amount_cells(totals)

    def _export_rows_scope_layout(self, section):
        rows = sorted(
            self._filter_zero_rows(section.get("rows") or []),
            key=lambda row: (self._scope_sort_key(row.get("scope")), row.get("customer"), row.get("task")),
        )
        lines = []
        section_title = section["title"]
        section_totals = self._empty_months()
        scope_totals = self._empty_months()
        current_scope = False
        for row in rows:
            if not self._row_has_amount(row):
                continue
            if current_scope and current_scope != row["scope"]:
                lines.append(self._export_line(_("Scope Subtotal"), section_title, current_scope, "", "", scope_totals))
                scope_totals = self._empty_months()
            if current_scope != row["scope"]:
                current_scope = row["scope"]
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                section_totals[index] += amount
            lines.append(
                self._export_line(
                    _("Detail"),
                    section_title,
                    row.get("scope"),
                    row.get("customer"),
                    row.get("task"),
                    row["months"],
                )
            )
        if current_scope:
            lines.append(self._export_line(_("Scope Subtotal"), section_title, current_scope, "", "", scope_totals))
        if lines:
            lines.insert(0, self._export_line(_("Section Total"), section_title, "", "", "", section_totals))
        return lines

    def _export_rows_cont_order_layout(self, section):
        rows = sorted(
            self._filter_zero_rows(section.get("rows") or []),
            key=lambda row: (self._scope_sort_key(row.get("scope")), row.get("customer"), row.get("task")),
        )
        lines = []
        section_title = section["title"]
        section_totals = self._empty_months()
        scope_totals = self._empty_months()
        current_scope = False

        for row in rows:
            if not self._row_has_amount(row):
                continue
            if current_scope and current_scope != row["scope"]:
                lines.append(self._export_line(_("Scope Subtotal"), section_title, current_scope, "", "", scope_totals))
                scope_totals = self._empty_months()
            if current_scope != row["scope"]:
                current_scope = row["scope"]
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                section_totals[index] += amount
            lines.append(
                self._export_line(
                    _("Customer Subtotal"),
                    section_title,
                    row.get("scope"),
                    row.get("customer"),
                    "",
                    row["months"],
                )
            )
            for child in row.get("children") or []:
                lines.append(
                    self._export_line(
                        _("Detail"),
                        section_title,
                        child.get("scope"),
                        child.get("customer"),
                        child.get("task"),
                        child["months"],
                    )
                )
            if not row.get("children"):
                lines.append(
                    self._export_line(
                        _("Detail"),
                        section_title,
                        row.get("scope"),
                        row.get("customer"),
                        row.get("task"),
                        row["months"],
                    )
                )
        if current_scope:
            lines.append(self._export_line(_("Scope Subtotal"), section_title, current_scope, "", "", scope_totals))
        if lines:
            lines.insert(0, self._export_line(_("Section Total"), section_title, "", "", "", section_totals))
        return lines

    def _collect_export_rows(self):
        self.ensure_one()
        months = self._display_month_slots()
        export_rows = []
        master_totals = self._empty_months()
        for section in self._collect_sections():
            if section["layout"] == "cont_order":
                block = self._export_rows_cont_order_layout(section)
            else:
                block = self._export_rows_scope_layout(section)
            for line in block:
                export_rows.append(line)
                if line[0] == _("Section Total"):
                    for index, cell in enumerate(line[5:-1]):
                        try:
                            master_totals[index] += float(cell.replace(",", "") or 0.0)
                        except ValueError:
                            pass
        if export_rows:
            export_rows.append(self._export_line(_("Master Grand Total"), "", "", "", "", master_totals))
        return months, export_rows

    def action_export_excel(self):
        self.ensure_one()
        months, export_rows = self._collect_export_rows()
        headers = self._export_headers(months)
        period_label = "%s_%s" % (
            fields.Date.to_string(months[0]["start"]),
            fields.Date.to_string(months[-1]["end"]),
        )
        filename = "L1_Monthly_Master_%s.xlsx" % period_label

        def check_level(level, target):
            l_str = str(level).strip().lower()
            t_str = str(target).strip().lower()
            t_trans = _(target).strip().lower()
            return l_str == t_str or l_str == t_trans

        # Filter rows based on view folding state:
        # - Unfold Full: Keep everything (including Detail/Order level)
        # - Lines Unfold (Group/Scope unfolded): Keep Section, Scope, and Customer, but exclude Details
        # - Lines Folded (Fully folded): Keep Section and Scope, but exclude Customer and Details
        filtered_rows = []
        for row in export_rows:
            level = row[0]
            if self.lines_unfolded_full:
                filtered_rows.append(row)
            elif not self.lines_folded:
                if not check_level(level, "Detail"):
                    filtered_rows.append(row)
            else:
                if not check_level(level, "Detail") and not check_level(level, "Customer Subtotal"):
                    filtered_rows.append(row)
        export_rows = filtered_rows

        try:
            import xlsxwriter
        except ImportError:
            xlsxwriter = None

        if xlsxwriter:
            output = BytesIO()
            workbook = xlsxwriter.Workbook(output, {"in_memory": True})
            sheet = workbook.add_worksheet("L1 Master"[:31])
            
            # Setup Page Layout & Margins for professional presentation
            sheet.set_landscape()
            sheet.set_paper(9) # A4
            sheet.hide_gridlines(2) # Show gridlines on screen and when printing
            
            # Color palette & Typography definitions (Segoe UI font)
            header_fmt = workbook.add_format({
                "bold": True,
                "bg_color": "#1F4E78",      # Dark Navy Blue
                "font_color": "#FFFFFF",   # White text
                "font_name": "Segoe UI",
                "font_size": 11,
                "border": 1,
                "align": "left",
                "valign": "vcenter"
            })
            
            def make_fmt(base_cfg, num_format=None):
                cfg = dict(base_cfg)
                if num_format:
                    cfg["num_format"] = num_format
                return workbook.add_format(cfg)

            # Style configurations for different row levels
            cfgs = {
                "section": {"bold": True, "bg_color": "#BDD7EE", "font_name": "Segoe UI", "font_size": 11, "border": 1},  # Soft Steel Blue
                "scope": {"bold": True, "bg_color": "#D9E2F3", "font_name": "Segoe UI", "font_size": 10, "border": 1},    # Very Light Blue/Slate
                "customer": {"bold": True, "bg_color": "#F2F4F7", "font_name": "Segoe UI", "font_size": 10, "border": 1}, # Off-white / Slate tint
                "grand": {"bold": True, "bg_color": "#8EA9DB", "font_name": "Segoe UI", "font_size": 11, "border": 1, "bottom": 6}, # Medium Soft Blue, double underline
                "detail": {"bold": False, "bg_color": "#FFFFFF", "font_name": "Segoe UI", "font_size": 10, "border": 1}  # Clean data level with white bg
            }

            formats = {}
            for level, base in cfgs.items():
                formats[level + "_text"] = make_fmt(dict(base, align="left"))
                formats[level + "_num"] = make_fmt(dict(base, align="right"), "#,##0")
                formats[level + "_dec"] = make_fmt(dict(base, align="right"), "#,##0.00")

            # Write headers
            for col, label in enumerate(headers):
                # Header row height
                sheet.set_row(0, 28)
                sheet.write(0, col, label, header_fmt)

            # Analyze structural relationships to construct Excel formulas dynamically
            section_total_row_by_section = {}
            scope_subtotal_rows_by_section = {}
            detail_rows_by_customer_subtotal = {}
            detail_rows_by_scope_subtotal = {}

            current_section = None
            current_scope_details = []
            current_scope_customer_subtotals = []
            current_customer_subtotal_row = None

            for idx, row in enumerate(export_rows):
                level = row[0]
                sect = row[1]
                scope = row[2]
                
                excel_row = idx + 2  # Row 1 is header, Excel is 1-based index
                
                if check_level(level, "Section Total"):
                    current_section = sect
                    section_total_row_by_section[sect] = excel_row
                    scope_subtotal_rows_by_section[sect] = []
                elif check_level(level, "Customer Subtotal"):
                    current_customer_subtotal_row = excel_row
                    current_scope_customer_subtotals.append(excel_row)
                elif check_level(level, "Detail"):
                    if current_customer_subtotal_row is not None:
                        detail_rows_by_customer_subtotal.setdefault(current_customer_subtotal_row, []).append(excel_row)
                    else:
                        current_scope_details.append(excel_row)
                elif check_level(level, "Scope Subtotal"):
                    scope_subtotal_rows_by_section.setdefault(current_section, []).append(excel_row)
                    if current_scope_customer_subtotals:
                        detail_rows_by_scope_subtotal[excel_row] = (list(current_scope_customer_subtotals), True)
                    else:
                        detail_rows_by_scope_subtotal[excel_row] = (list(current_scope_details), False)
                    current_scope_details = []
                    current_scope_customer_subtotals = []
                    current_customer_subtotal_row = None

            def xl_col_to_name(col):
                col_str = ""
                while col >= 0:
                    col_str = chr(col % 26 + 65) + col_str
                    col = col // 26 - 1
                return col_str

            # Write rows with Excel formulas and styles
            for row_index, row in enumerate(export_rows, start=1):
                level_str = row[0]
                sect = row[1]
                scope = row[2]
                
                excel_row = row_index + 1
                sheet.set_row(row_index, 20)  # Spacious row height
                
                if check_level(level_str, "Section Total"):
                    level_key = "section"
                elif check_level(level_str, "Scope Subtotal"):
                    level_key = "scope"
                elif check_level(level_str, "Customer Subtotal"):
                    level_key = "customer"
                elif check_level(level_str, "Master Grand Total"):
                    level_key = "grand"
                else:
                    level_key = "detail"

                text_fmt = formats[level_key + "_text"]
                num_fmt = formats[level_key + "_num"]
                dec_fmt = formats[level_key + "_dec"]

                for col_index, value in enumerate(row):
                    if col_index < 5:
                        sheet.write(row_index, col_index, value or "", text_fmt)
                    else:
                        number = 0.0
                        if value not in (None, ""):
                            try:
                                number = float(str(value).replace(",", ""))
                            except ValueError:
                                pass
                        
                        is_last_col = (col_index == len(row) - 1)
                        
                        if is_last_col:
                            # Row-wise Total formula: SUM(F{excel_row}:{last_month_col}{excel_row})
                            start_col = xl_col_to_name(5)
                            end_col = xl_col_to_name(len(row) - 2)
                            formula = "=SUM(%s%s:%s%s)" % (start_col, excel_row, end_col, excel_row)
                            sheet.write_formula(row_index, col_index, formula, num_fmt, value=number)
                        else:
                            if level_key == "detail":
                                if value in (None, "") or abs(round(number)) == 0:
                                    sheet.write(row_index, col_index, "", text_fmt)
                                else:
                                    sheet.write_number(row_index, col_index, round(number), num_fmt)
                            
                            elif level_key == "customer":
                                details = detail_rows_by_customer_subtotal.get(excel_row, [])
                                if details:
                                    col_letter = xl_col_to_name(col_index)
                                    formula = "=SUM(%s%s:%s%s)" % (col_letter, details[0], col_letter, details[-1])
                                    sheet.write_formula(row_index, col_index, formula, num_fmt, value=number)
                                else:
                                    if abs(round(number)) == 0:
                                        sheet.write(row_index, col_index, "", text_fmt)
                                    else:
                                        sheet.write_number(row_index, col_index, round(number), num_fmt)
                                    
                            elif level_key == "scope":
                                entry = detail_rows_by_scope_subtotal.get(excel_row)
                                if entry:
                                    elements, is_individual = entry
                                    col_letter = xl_col_to_name(col_index)
                                    if is_individual:
                                        cells = ["%s%s" % (col_letter, r) for r in elements]
                                        formula = "=SUM(%s)" % (",".join(cells))
                                    else:
                                        formula = "=SUM(%s%s:%s%s)" % (col_letter, elements[0], col_letter, elements[-1])
                                    sheet.write_formula(row_index, col_index, formula, num_fmt, value=number)
                                else:
                                    if abs(round(number)) == 0:
                                        sheet.write(row_index, col_index, "", text_fmt)
                                    else:
                                        sheet.write_number(row_index, col_index, round(number), num_fmt)
                                    
                            elif level_key == "section":
                                scopes = scope_subtotal_rows_by_section.get(sect, [])
                                if scopes:
                                    col_letter = xl_col_to_name(col_index)
                                    cells = ["%s%s" % (col_letter, r) for r in scopes]
                                    formula = "=SUM(%s)" % (",".join(cells))
                                    sheet.write_formula(row_index, col_index, formula, num_fmt, value=number)
                                else:
                                    if abs(round(number)) == 0:
                                        sheet.write(row_index, col_index, "", text_fmt)
                                    else:
                                        sheet.write_number(row_index, col_index, round(number), num_fmt)
                                    
                            elif level_key == "grand":
                                sections = list(section_total_row_by_section.values())
                                if sections:
                                    col_letter = xl_col_to_name(col_index)
                                    cells = ["%s%s" % (col_letter, r) for r in sections]
                                    formula = "=SUM(%s)" % (",".join(cells))
                                    sheet.write_formula(row_index, col_index, formula, num_fmt, value=number)
                                else:
                                    if abs(round(number)) == 0:
                                        sheet.write(row_index, col_index, "", text_fmt)
                                    else:
                                        sheet.write_number(row_index, col_index, round(number), num_fmt)

            # Set structured column widths for clean look
            col_widths = [12, 18, 18, 28, 38] + [12] * (len(headers) - 5)
            for col, width in enumerate(col_widths):
                sheet.set_column(col, col, width)

            sheet.freeze_panes(1, 5)
            sheet.autofilter(0, 0, len(export_rows), len(headers) - 1)
            workbook.close()
            raw = output.getvalue()
            mimetype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            import csv
            from io import StringIO

            buffer = StringIO()
            writer = csv.writer(buffer)
            writer.writerow(headers)
            writer.writerows(export_rows)
            raw = buffer.getvalue().encode("utf-8-sig")
            filename = filename.replace(".xlsx", ".csv")
            mimetype = "text/csv"

        attachment = self.env["ir.attachment"].sudo().create({
            "name": filename,
            "type": "binary",
            "datas": base64.b64encode(raw),
            "mimetype": mimetype,
            "res_model": self._name,
            "res_id": self.id,
        })
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "self",
        }

    def _render_report_html(self):
        self.ensure_one()
        months = self._display_month_slots()
        sections = self._collect_sections()
        if self.focus_section_id:
            sections = [
                section for section in sections
                if section.get("section_id") == self.focus_section_id
            ]
        body_rows = []
        master_totals = self._empty_months()
        task_focus = self._task_scope_focus_mode()
        scope_wise = bool(self.view_scope_wise) and not bool(self.view_customer_wise) and not task_focus
        customer_wise = bool(self.view_customer_wise) and not task_focus

        if customer_wise:
            regroup_html, master_totals = self._build_customer_wise_report(sections)
            if regroup_html:
                body_rows.append(regroup_html)
        elif scope_wise:
            regroup_html, master_totals = self._build_scope_wise_report(sections)
            if regroup_html:
                body_rows.append(regroup_html)
        else:
            for section in sections:
                if section["layout"] == "cont_order":
                    section_html, section_totals = self._build_cont_order_section(section)
                else:
                    section_html, section_totals = self._build_scope_only_section(section)
                body_rows.append(section_html)
                for index, amount in enumerate(section_totals):
                    master_totals[index] += amount

        empty_colspan = 7 + self._visible_column_count() + 1
        if not any(section.get("rows") for section in sections):
            empty_msg = _("No rows match your search.") if (self.search_text or "").strip() else _(
                "No data found for included monthly tables in this period."
            )
            body_rows.append(
                "<tr><td colspan='%s' class='o_mm9_empty'>%s</td></tr>"
                % (empty_colspan, html_escape(empty_msg))
            )

        if not self.focus_section_id:
            grand_cells = self._amount_cells(master_totals)
            body_rows.append(
                "<tr class='o_mm9_grand'><td colspan='3' class='o_mm9_sticky_block'>%s</td>"
                "<td class='o_mm9_optional o_mm9_col_user'></td>"
                "<td class='o_mm9_optional o_mm9_col_team'></td>"
                "<td class='o_mm9_optional o_mm9_col_task'></td>"
                "<td class='o_mm9_optional o_mm9_col_project'></td>"
                "%s<td class='o_mm9_amount'>%s</td></tr>"
                % (
                    html_escape(_("Master Grand Total")),
                    grand_cells,
                    self._format_amount(self._visible_amount_total(master_totals)),
                )
            )

        header_months = "".join(
            "<th class='o_mm9_amount o_mm9_month_slot'>%s</th>" % html_escape(m["label"]) for m in months
        )
        header_months += (
            "<th class='o_mm9_amount o_mm9_col_extra o_mm9_col_y2027'>%s</th>"
            "<th class='o_mm9_amount o_mm9_col_extra o_mm9_col_future'>%s</th>"
            % (html_escape(_("Year 2027")), html_escape(_("Future")))
        )
        amount_colgroup = (
            "".join("<col class='o_mm9_col_month'/>" for _index in range(len(months)))
            + "<col class='o_mm9_col_month o_mm9_col_extra o_mm9_col_y2027'/>"
            + "<col class='o_mm9_col_month o_mm9_col_extra o_mm9_col_future'/>"
        )
        period_label = "%s - %s" % (
            fields.Date.to_string(months[0]["start"]),
            fields.Date.to_string(months[-1]["end"]),
        )
        if (self.search_text or "").strip():
            period_label = "%s | %s: %s" % (
                period_label,
                _("Search"),
                html_escape(self.search_text.strip()),
            )
        if customer_wise:
            period_label = "%s | %s" % (period_label, html_escape(_("Customer Wise")))
        elif scope_wise:
            period_label = "%s | %s" % (period_label, html_escape(_("Scope Wise")))
        elif task_focus == "amc":
            period_label = "%s | %s" % (period_label, html_escape(_("AMC Task View")))
        elif task_focus == "vat":
            period_label = "%s | %s" % (period_label, html_escape(_("VAT Staggers View")))
        elif task_focus == "ct":
            period_label = "%s | %s" % (period_label, html_escape(_("CT Filing View")))
        wrap_classes = ["o_mm9_wrap"]
        if customer_wise:
            wrap_classes.append("o_mm9_customer_wise")
        elif scope_wise:
            wrap_classes.append("o_mm9_scope_wise")
        elif task_focus:
            wrap_classes.append("o_mm9_task_focus_%s" % task_focus)
        if not self.lines_folded:
            wrap_classes.append("o_mm9_force_open")
        if self.lines_unfolded_full:
            wrap_classes.append("o_mm9_force_open_full")
        if self.focus_section_id and not self.lines_folded:
            wrap_classes.append("o_mm9_expand_all_depths")
        elif self.focus_section_id and self.lines_folded:
            wrap_classes.append("o_mm9_focus_section_open")
        wrap_class = " ".join(wrap_classes)
        focus_banner = ""
        if customer_wise:
            focus_banner = (
                "<div class='o_mm9_focus_banner'>"
                "<strong>%s</strong>"
                "<span class='o_mm9_focus_hint'>%s</span>"
                "</div>"
            ) % (
                html_escape(_("Customer Wise view")),
                html_escape(_(
                    "Top = Customer. Next = Scope (missing scope → No Scope). "
                    "Then document type (CRM / Task / CPT / Cont. Order / Quotation / Invoice)."
                )),
            )
        elif scope_wise:
            focus_banner = (
                "<div class='o_mm9_focus_banner'>"
                "<strong>%s</strong>"
                "<span class='o_mm9_focus_hint'>%s</span>"
                "</div>"
            ) % (
                html_escape(_("Scope Wise view")),
                html_escape(_(
                    "Top = Scope (missing → No Scope). Next = Customer. "
                    "Then document type (CRM / Task / CPT / Cont. Order / Quotation / Invoice) to spot duplicates."
                )),
            )
        elif task_focus == "amc":
            focus_banner = (
                "<div class='o_mm9_focus_banner'>"
                "<strong>%s</strong>"
                "<span class='o_mm9_focus_hint'>%s</span>"
                "</div>"
            ) % (
                html_escape(_("AMC Task view")),
                html_escape(_("Tasks only — ERP AMC scope, placed by Due date.")),
            )
        elif task_focus == "vat":
            focus_banner = (
                "<div class='o_mm9_focus_banner'>"
                "<strong>%s</strong>"
                "<span class='o_mm9_focus_hint'>%s</span>"
                "</div>"
            ) % (
                html_escape(_("VAT Staggers view")),
                html_escape(_("Tasks only — VAT Filing scope, grouped by Stagger 1 / 2 / 3, by Due date.")),
            )
        elif task_focus == "ct":
            focus_banner = (
                "<div class='o_mm9_focus_banner'>"
                "<strong>%s</strong>"
                "<span class='o_mm9_focus_hint'>%s</span>"
                "</div>"
            ) % (
                html_escape(_("CT Filing view")),
                html_escape(_("Tasks only — CT Filing scope, placed by Due date.")),
            )
        elif self.focus_section_id:
            focus_title = next(
                (section.get("title") for section in self._collect_sections()
                 if section.get("section_id") == self.focus_section_id),
                self.focus_section_id,
            )
            focus_banner = (
                "<div class='o_mm9_focus_banner'>"
                "<strong>%s</strong>"
                "<span class='o_mm9_focus_hint'>%s</span>"
                "</div>"
            ) % (
                html_escape(focus_title),
                html_escape(_("Click a client row (+) to show its orders. Double-click an L row for full page.")),
            )
        return """
            <style>
                .o_mm9_wrap{background:#f8fafc;border:1px solid #cbd5e1;border-radius:8px;padding:14px;}
                .o_mm9_title{display:flex;align-items:center;gap:12px;margin-bottom:10px;flex-wrap:wrap;}
                .o_mm9_title h2{font-size:20px;margin:0;color:#0f172a;}
                .o_mm9_scroll{overflow:auto;border:1px solid #cbd5e1;border-radius:6px;background:#fff;max-height:calc(100vh - 220px);}
                .o_mm9_table{width:100%%;border-collapse:separate;border-spacing:0;table-layout:fixed;min-width:1680px;font-size:12px;}
                .o_mm9_col_sr{width:36px;}
                .o_mm9_col_check{width:28px;}
                .o_mm9_col_customer{width:calc(20ch + 30px);}
                .o_mm9_col_user,.o_mm9_col_team,.o_mm9_col_task,.o_mm9_col_project{width:140px;}
                .o_mm9_col_month{width:86px;}
                .o_mm9_col_total{width:88px;}
                /* Sticky month header */
                .o_mm9_table thead th{position:sticky;top:0;z-index:6;background:#1f2937;color:#fff;padding:2px 4px;border:1px solid #374151;white-space:nowrap;line-height:1.1;}
                /* Sticky left: checkbox | Sr | Section/name */
                .o_mm9_table .o_mm9_sticky_check,.o_mm9_table th.o_mm9_check{position:sticky;left:0;z-index:5;background:#fff;min-width:28px;max-width:28px;width:28px;text-align:center;padding:0 1px!important;}
                .o_mm9_table .o_mm9_sticky_sr,.o_mm9_table th.o_mm9_sr{position:sticky;left:28px;z-index:5;background:#fff;min-width:36px;max-width:36px;width:36px;padding:0 1px!important;}
                .o_mm9_table .o_mm9_sticky_label,.o_mm9_table th.o_mm9_col_label{position:sticky;left:64px;z-index:5;background:#fff;min-width:calc(20ch + 30px);max-width:calc(20ch + 30px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding-top:0!important;padding-bottom:0!important;}
                .o_mm9_table .o_mm9_sticky_block{position:sticky;left:0;z-index:5;background:#fff;min-width:calc(28px + 36px + 20ch + 30px);max-width:calc(28px + 36px + 20ch + 30px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
                .o_mm9_table thead th.o_mm9_check,.o_mm9_table thead th.o_mm9_sr{z-index:8;background:#1f2937;}
                .o_mm9_table thead th.o_mm9_col_label{z-index:8;background:#1f2937;left:64px;}
                .o_mm9_table .o_mm9_folded_section .o_mm9_sticky_block{background:#fef3c7!important;}
                .o_mm9_table .o_mm9_folded_scope .o_mm9_sticky_check,.o_mm9_table .o_mm9_folded_scope .o_mm9_sticky_sr,.o_mm9_table .o_mm9_folded_scope .o_mm9_sticky_label{background:#f5f3ff!important;}
                .o_mm9_table .o_mm9_customer_total .o_mm9_sticky_check,.o_mm9_table .o_mm9_customer_total .o_mm9_sticky_sr,.o_mm9_table .o_mm9_customer_total .o_mm9_sticky_label{background:#ecfdf5!important;}
                .o_mm9_table .o_mm9_detail_row .o_mm9_sticky_check,.o_mm9_table .o_mm9_detail_row .o_mm9_sticky_sr,.o_mm9_table .o_mm9_detail_row .o_mm9_sticky_label{background:#fff!important;}
                .o_mm9_table .o_mm9_detail_row:nth-child(even) .o_mm9_sticky_check,
                .o_mm9_table .o_mm9_detail_row:nth-child(even) .o_mm9_sticky_sr,
                .o_mm9_table .o_mm9_detail_row:nth-child(even) .o_mm9_sticky_label{background:#f8fafc!important;}
                .o_mm9_table .o_mm9_grand .o_mm9_sticky_block{background:#064e3b!important;color:#ecfdf5!important;}
                .o_mm9_customer_link,.o_mm9_customer_text,.o_mm9_customer_group_name,.o_mm9_folded_label,.o_mm9_section_label,.o_mm9_order_link,.o_mm9_order_text{max-width:calc(20ch + 30px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:inline-block;vertical-align:middle;line-height:1.1;padding:0;margin:0;}
                /* AMC / VAT / CT: always show flat task rows */
                .o_mm9_wrap.o_mm9_task_focus_amc .o_mm9_task_focus_row,
                .o_mm9_wrap.o_mm9_task_focus_vat .o_mm9_task_focus_row,
                .o_mm9_wrap.o_mm9_task_focus_ct .o_mm9_task_focus_row{display:table-row!important;}
                /* Fit row height to content (AMC flat + detail rows) */
                .o_mm9_wrap.o_mm9_task_focus_amc .o_mm9_detail_row td,
                .o_mm9_wrap.o_mm9_task_focus_vat .o_mm9_detail_row td,
                .o_mm9_wrap.o_mm9_task_focus_ct .o_mm9_detail_row td,
                .o_mm9_detail_row td{padding:0 3px!important;line-height:1.05!important;height:auto!important;}
                .o_mm9_detail_row .o_mm9_drill,.o_mm9_detail_row .o_mm9_drill summary{margin:0;padding:0;line-height:1.05;}
                .o_mm9_detail_row .o_mm9_customer_cell{gap:0!important;line-height:1.05;}
                .o_mm9_detail_row .o_mm9_select_label{height:12px;line-height:1;}
                .o_mm9_detail_row .o_mm9_row_select{width:12px;height:12px;}
                .o_mm9_detail_row .o_mm9_sr_num{font-size:10px;line-height:1;}
                /* Compact: fit 12 months in window; hide Year2027/Future extras */
                .o_mm9_wrap.o_mm9_compact .o_mm9_table{min-width:0!important;width:100%%!important;font-size:11px;}
                .o_mm9_wrap.o_mm9_compact .o_mm9_col_month,.o_mm9_wrap.o_mm9_compact .o_mm9_month_slot{width:54px!important;min-width:48px!important;padding-left:2px!important;padding-right:2px!important;font-size:10px;}
                .o_mm9_wrap.o_mm9_compact .o_mm9_col_total{width:64px!important;}
                .o_mm9_wrap.o_mm9_compact .o_mm9_col_extra{display:none!important;}
                .o_mm9_wrap.o_mm9_compact .o_mm9_scroll{max-height:calc(100vh - 180px);}
                /* Full window: cover navbar + left menus */
                .o_mm9_wrap.o_mm9_full_window{position:fixed!important;inset:0!important;z-index:2100!important;margin:0!important;border-radius:0!important;border:none!important;padding:10px!important;background:#0b1220!important;display:flex;flex-direction:column;}
                .o_mm9_wrap.o_mm9_full_window .o_mm9_title h2{color:#e2e8f0;}
                .o_mm9_wrap.o_mm9_full_window .o_mm9_scroll{flex:1 1 auto;max-height:none!important;height:100%%;background:#111827;}
                body.o_mm9_body_full_window{overflow:hidden!important;}
                body.o_mm9_body_full_window .o_main_navbar,
                body.o_mm9_body_full_window .o_menu_brand,
                body.o_mm9_body_full_window .o_menu_sections,
                body.o_mm9_body_full_window .o_menu_systray{visibility:hidden!important;}
                body.o_mm9_body_full_window .o_control_panel{display:none!important;}
                .o_mm9_view_btns{display:inline-flex;gap:6px;align-items:center;}
                .o_mm9_view_btns .btn{padding:3px 10px;font-size:11px;font-weight:700;}
                .o_mm9_wrap.o_mm9_compact .o_mm9_compact_view_btn{background:#059669;border-color:#047857;color:#fff;}
                .o_mm9_wrap.o_mm9_full_window .o_mm9_full_window_btn{background:#4f46e5;border-color:#4338ca;color:#fff;}
                .o_mm9_select_label{display:inline-flex;margin:0;cursor:pointer;line-height:1;align-items:center;justify-content:center;}
                .o_mm9_row_select,.o_mm9_select_all{width:14px;height:14px;margin:0;cursor:pointer;vertical-align:middle;}
                .o_mm9_sr_num{font-size:11px;line-height:1.2;}
                .o_mm9_row_create_btn{padding:0 4px;font-size:9px;line-height:1.25;border:1px solid #10b981;background:#ecfdf5;color:#047857;border-radius:3px;cursor:pointer;}
                .o_mm9_bulk_actions{position:relative;}
                .o_mm9_actions summary{cursor:pointer;list-style:none;color:#e2e8f0;background:#4f46e5;border:1px solid #4338ca;border-radius:4px;padding:4px 10px;font-weight:700;display:inline-flex;align-items:center;gap:6px;}
                .o_mm9_actions summary::after{content:" ▾";font-size:10px;}
                .o_mm9_actions summary::-webkit-details-marker{display:none;}
                .o_mm9_actions_menu{position:absolute;right:0;z-index:12;margin-top:4px;min-width:180px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:7px;box-shadow:0 10px 24px rgba(15,23,42,.18);display:grid;gap:6px;}
                .o_mm9_actions_menu .btn{width:100%%;padding:3px 8px;font-size:11px;line-height:1.25;text-align:left;}
                .o_mm9_table td{padding:1px 3px;border:1px solid #e2e8f0;vertical-align:middle;color:#111827;line-height:1.1;}
                /* Keep Section/Customer column left-aligned with a small indent. */
                .o_mm9_table td:nth-child(3),.o_mm9_table th:nth-child(3){text-align:left!important;padding-left:8px!important;}
                .o_mm9_customer_cell{display:flex;flex-direction:column;gap:0;min-width:0;line-height:1.05;}
                .o_mm9_customer_link,.o_mm9_customer_text{font-weight:700;color:#2563eb;text-decoration:none;}
                .o_mm9_customer_link:hover{text-decoration:underline;}
                .o_mm9_check{width:28px;text-align:center;padding:2px 2px!important;}
                .o_mm9_sr{width:36px;text-align:center;color:#475569;padding:2px 3px!important;}
                .o_mm9_amount{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}
                .o_mm9_drill summary{cursor:pointer;list-style:none;font-weight:700;}
                .o_mm9_drill summary::-webkit-details-marker{display:none;}
                .o_mm9_source{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px;text-decoration:none;color:#334155;background:#f8fafc;border:1px solid #e2e8f0;border-radius:4px;margin-top:3px;padding:3px 4px;}
                .o_mm9_source:hover{background:#e0f2fe;color:#0369a1;}
                .o_mm9_optional{display:none;}
                #o_mm9_col_user_toggle:checked ~ .o_mm9_scroll .o_mm9_col_user{display:table-cell;}
                #o_mm9_col_team_toggle:checked ~ .o_mm9_scroll .o_mm9_col_team{display:table-cell;}
                #o_mm9_col_task_toggle:checked ~ .o_mm9_scroll .o_mm9_col_task{display:table-cell;}
                #o_mm9_col_project_toggle:checked ~ .o_mm9_scroll .o_mm9_col_project{display:table-cell;}
                .o_mm9_column_state{position:absolute;opacity:0;pointer-events:none;}
                .o_mm9_columns{position:relative;text-align:left;}
                .o_mm9_columns summary{cursor:pointer;list-style:none;color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-weight:800;}
                .o_mm9_columns summary::-webkit-details-marker{display:none;}
                .o_mm9_columns_menu{position:absolute;right:0;z-index:10;margin-top:5px;min-width:170px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:7px;box-shadow:0 10px 24px rgba(15,23,42,.18);}
                .o_mm9_columns_menu label{display:block;font-size:12px;line-height:1.9;cursor:pointer;}
                .o_mm9_toolbar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
                .o_mm9_export_btn{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:6px;border:1px solid #cbd5e1;background:linear-gradient(180deg,#f8fafc 0%%,#e2e8f0 100%%);color:#334155;text-decoration:none;box-shadow:0 1px 0 rgba(255,255,255,.9) inset,0 2px 4px rgba(15,23,42,.08);}
                .o_mm9_export_btn:hover{background:linear-gradient(180deg,#ffffff 0%%,#e2e8f0 100%%);color:#0f172a;border-color:#94a3b8;}
                .o_mm9_export_btn .fa{font-size:14px;}
                .o_mm9_folded_section{cursor:pointer;}
                .o_mm9_folded_section td{background:#fef3c7!important;color:#78350f!important;font-weight:900;font-size:13px;letter-spacing:.02em;border:1px solid #f59e0b!important;border-top:2px solid #f59e0b!important;border-bottom:2px solid #f59e0b!important;}
                .o_mm9_folded_section .o_mm9_amount{color:#78350f!important;font-weight:900;}
                .o_mm9_col_label{text-align:left!important;}
                .o_mm9_section_label{text-align:left;text-transform:uppercase;font-size:12px;letter-spacing:.03em;}
                .o_mm9_section_label:before{content:"+";display:inline-block;width:16px;margin-right:6px;color:#92400e;font-weight:800;}
                .o_mm9_folded_section.o_mm9_section_open .o_mm9_section_label:before{content:"-";}
                .o_mm9_section_child{display:none;}
                .o_mm9_section_child.o_mm9_section_child_open{display:table-row;}
                .o_mm9_folded_scope{cursor:pointer;}
                .o_mm9_folded_scope td{background:#f5f3ff!important;color:#6d28d9!important;font-weight:800;font-size:12px;border:1px solid #a78bfa!important;border-top:2px solid #8b5cf6!important;border-bottom:2px solid #8b5cf6!important;}
                .o_mm9_folded_scope .o_mm9_amount{color:#6d28d9!important;font-weight:800;}
                .o_mm9_folded_scope .o_mm9_sr,.o_mm9_folded_scope .o_mm9_scope_sr{color:#6d28d9!important;font-weight:800;}
                .o_mm9_folded_label:before{content:"+";display:inline-block;width:16px;margin-right:6px;color:#7c3aed;font-weight:800;}
                .o_mm9_folded_label,.o_mm9_customer_group_name,.o_mm9_customer_link,.o_mm9_customer_text{text-align:left!important;}
                .o_mm9_folded_scope.o_mm9_scope_open .o_mm9_folded_label:before{content:"-";}
                .o_mm9_scope_child{display:none;}
                .o_mm9_scope_child.o_mm9_scope_child_open{display:table-row;}
                .o_mm9_row_create_btn{display:none!important;}
                .o_mm9_task_sub{display:none!important;}
                .o_mm9_order_only{gap:0!important;}
                .o_mm9_order_link,.o_mm9_order_text{font-weight:600!important;font-size:11px;color:#334155!important;}
                .o_mm9_customer_total{cursor:pointer;}
                .o_mm9_customer_total td{background:#ecfdf5!important;color:#065f46!important;font-weight:700;border:1px solid #6ee7b7!important;padding:2px 5px!important;}
                .o_mm9_customer_total .o_mm9_amount{color:#065f46!important;font-weight:700;}
                .o_mm9_customer_group_name{font-weight:700;}
                .o_mm9_customer_folded_label:before{content:"+";display:inline-block;width:12px;margin-right:4px;color:#059669;}
                .o_mm9_customer_total.o_mm9_customer_open .o_mm9_customer_folded_label:before{content:"-";}
                .o_mm9_customer_child{display:none;}
                .o_mm9_customer_child.o_mm9_customer_child_open{display:table-row;}
                .o_mm9_detail_row td{background:#fff!important;color:#1e293b!important;font-weight:400;border:1px solid #e2e8f0!important;padding:0 3px!important;line-height:1.05!important;}
                .o_mm9_detail_row:nth-child(even) td{background:#f8fafc!important;}
                .o_mm9_detail_row .o_mm9_customer_link,.o_mm9_detail_row .o_mm9_customer_text{color:#2563eb!important;font-weight:600;line-height:1.05;}
                .o_mm9_detail_row .o_mm9_task_sub{display:none!important;}
                .o_mm9_detail_row.o_mm9_customer_child td{padding:0 3px!important;line-height:1.05!important;}
                .o_mm9_detail_row.o_mm9_customer_child .o_mm9_order_link,
                .o_mm9_detail_row.o_mm9_customer_child .o_mm9_order_text{padding-left:14px;}
                .o_mm9_grand td{background:#064e3b!important;color:#ecfdf5!important;font-weight:900;border:1px solid #10b981!important;border-top:3px solid #10b981!important;border-bottom:3px solid #10b981!important;}
                .o_mm9_grand .o_mm9_amount{color:#ecfdf5!important;font-weight:900;}
                .o_mm9_row_total{font-weight:700;background:#f8fafc;}
                .o_mm9_subtotal{font-weight:900;}
                .o_mm9_empty{text-align:center;color:#64748b;padding:18px!important;}
                .o_mm9_force_open .o_mm9_section_child{display:table-row!important;}
                .o_mm9_force_open_full .o_mm9_section_child{display:table-row!important;}
                .o_mm9_force_open_full .o_mm9_scope_child{display:table-row!important;}
                .o_mm9_force_open_full .o_mm9_customer_child{display:table-row!important;}
                .o_mm9_force_open_full .o_mm9_folded_section .o_mm9_section_label:before,
                .o_mm9_force_open_full .o_mm9_folded_scope .o_mm9_folded_label:before,
                .o_mm9_force_open_full .o_mm9_customer_total .o_mm9_customer_folded_label:before{content:"-";}
                .o_mm9_focus_section_open .o_mm9_section_child{display:table-row!important;}
                .o_mm9_focus_section_open .o_mm9_customer_child.o_mm9_customer_child_open{display:table-row!important;}
                .o_mm9_expand_all_depths .o_mm9_scope_child{display:table-row!important;}
                .o_mm9_expand_all_depths .o_mm9_folded_section .o_mm9_section_label:before,
                .o_mm9_expand_all_depths .o_mm9_folded_scope .o_mm9_folded_label:before{content:"-";}
                /* Keep orders collapsed until user clicks the client row. */
                .o_mm9_expand_all_depths .o_mm9_customer_child{display:none!important;}
                .o_mm9_expand_all_depths .o_mm9_customer_child.o_mm9_customer_child_open{display:table-row!important;}
                .o_mm9_focus_banner{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:10px;padding:8px 12px;background:#e0f2fe;border:1px solid #7dd3fc;border-radius:6px;color:#0c4a6e;font-size:12px;}
                .o_mm9_focus_hint{color:#0369a1;font-weight:500;}
                .o_mm9_missed_cell:hover .o_mm9_missed_btn{display:inline-block!important;}
                .o_mm9_filled_cell{position:relative;padding-left:14px!important;padding-right:14px!important;}
                .o_mm9_draggable{cursor:grab;}
                .o_mm9_draggable.o_mm9_dragging{opacity:.55;cursor:grabbing;}
                .o_mm9_drop_target.o_mm9_drop_hover{background:#ecfdf5!important;outline:2px dashed #10b981;outline-offset:-2px;}
                .o_mm9_arrow_btn{display:none;position:absolute;top:50%%;transform:translateY(-50%%);z-index:6;width:14px;height:16px;padding:0;margin:0;border:none;background:rgba(16,185,129,.12);color:#047857;border-radius:3px;cursor:pointer;line-height:1;font-size:9px;}
                .o_mm9_arrow_btn:hover{background:#10b981;color:#fff;}
                .o_mm9_arrow_left{left:1px;}
                .o_mm9_arrow_right{right:1px;}
                .o_mm9_filled_cell:hover .o_mm9_arrow_btn{display:inline-flex;align-items:center;justify-content:center;}
                .o_mm9_delete_btn,.o_mm9_cancel_btn,.o_mm9_remove_btn{pointer-events:auto!important;position:relative;z-index:8;cursor:pointer;}
            </style>
            <div class="%s">
                %s
                <input id="o_mm9_col_user_toggle" class="o_mm9_column_state" type="checkbox"/>
                <input id="o_mm9_col_team_toggle" class="o_mm9_column_state" type="checkbox"/>
                <input id="o_mm9_col_task_toggle" class="o_mm9_column_state" type="checkbox"/>
                <input id="o_mm9_col_project_toggle" class="o_mm9_column_state" type="checkbox"/>
                <div class="o_mm9_title">
                    <h2>%s</h2>
                    <div class="o_mm9_toolbar">
                        <button class="o_mm9_create_pending_orders_btn btn btn-primary btn-sm" type="button" style="margin-right: 8px;">
                            <i class="fa fa-plus-circle mr-1"></i> %s
                        </button>
                        <span class="o_mm9_bulk_actions">
                            <details class="o_mm9_actions">
                                <summary><i class="fa fa-cog"></i> Bulk Actions</summary>
                                <div class="o_mm9_actions_menu">
                                    <button class="o_mm9_bulk_delete_btn btn btn-danger btn-sm" type="button" title="Delete selected rows from database">
                                        <i class="fa fa-minus-circle"></i> Delete
                                    </button>
                                    <button class="o_mm9_bulk_cancel_btn btn btn-secondary btn-sm" type="button" title="Cancel selected documents">
                                        <i class="fa fa-ban"></i> Cancel
                                    </button>
                                    <button class="o_mm9_bulk_archive_btn btn btn-info btn-sm" type="button" title="Archive selected rows">
                                        <i class="fa fa-archive"></i> Archive
                                    </button>
                                    <button class="o_mm9_bulk_remove_btn btn btn-warning btn-sm" type="button" title="Remove selected rows from master table">
                                        <i class="fa fa-times-circle"></i> Remove
                                    </button>
                                </div>
                            </details>
                        </span>
                        <span class="o_mm9_view_btns">
                            <button class="o_mm9_compact_view_btn btn btn-secondary btn-sm" type="button"
                                    title="Fit 12 months in view; freeze month header and left Section columns">
                                <i class="fa fa-compress"></i> Compact View
                            </button>
                            <button class="o_mm9_full_window_btn btn btn-secondary btn-sm" type="button"
                                    title="Show table over full window (covers main menus)">
                                <i class="fa fa-expand"></i> Full Window
                            </button>
                        </span>
                        <span style="color:#64748b;font-size:12px;">%s</span>
                        <a class="o_mm9_export_btn" href="#" title="%s"
                           onclick="var f=document.querySelector('.o_form_view button[name=action_export_excel]');if(f){f.click();}return false;">
                            <i class="fa fa-download"></i>
                        </a>
                        <details class="o_mm9_columns">
                            <summary>%s</summary>
                            <div class="o_mm9_columns_menu">
                                <label for="o_mm9_col_user_toggle">%s</label>
                                <label for="o_mm9_col_team_toggle">%s</label>
                                <label for="o_mm9_col_task_toggle">%s</label>
                                <label for="o_mm9_col_project_toggle">%s</label>
                            </div>
                        </details>
                    </div>
                </div>
                <div class="o_mm9_scroll">
                    <table class="o_mm9_table">
                        <colgroup>
                            <col class="o_mm9_col_check"/>
                            <col class="o_mm9_col_sr"/>
                            <col class="o_mm9_col_customer"/>
                            <col class="o_mm9_optional o_mm9_col_user"/>
                            <col class="o_mm9_optional o_mm9_col_team"/>
                            <col class="o_mm9_optional o_mm9_col_task"/>
                            <col class="o_mm9_optional o_mm9_col_project"/>
                            %s
                            <col class="o_mm9_col_total"/>
                        </colgroup>
                        <thead>
                            <tr>
                                <th class="o_mm9_check" title="%s">
                                    <label class="o_mm9_select_label">
                                        <input type="checkbox" class="o_mm9_select_all"/>
                                    </label>
                                </th>
                                <th class="o_mm9_sr">Sr.</th>
                                <th class="o_mm9_col_label">%s</th>
                                <th class="o_mm9_optional o_mm9_col_user">%s</th>
                                <th class="o_mm9_optional o_mm9_col_team">%s</th>
                                <th class="o_mm9_optional o_mm9_col_task">%s</th>
                                <th class="o_mm9_optional o_mm9_col_project">%s</th>
                                %s
                                <th class="o_mm9_amount">%s</th>
                            </tr>
                        </thead>
                        <tbody>%s</tbody>
                    </table>
                </div>
            </div>
        """ % (
            wrap_class,
            focus_banner,
            html_escape(
                _("L1 Monthly Master Table (Customer Wise)")
                if customer_wise
                else _("L1 Monthly Master Table (Scope Wise)")
                if scope_wise
                else _("L1 Monthly Master Table")
            ),
            html_escape(_("Create Pending Orders")),
            html_escape(period_label),
            html_escape(_("Export to Excel")),
            html_escape(_("Columns")),
            html_escape(_("Salesperson")),
            html_escape(_("Sales Team")),
            html_escape(_("Task")),
            html_escape(_("Project")),
            amount_colgroup,
            html_escape(_("Select all visible order rows")),
            html_escape(
                _("Customer / Scope / Doc")
                if customer_wise
                else _("Scope / Customer / Doc")
                if scope_wise
                else _("Section")
            ),
            html_escape(_("Salesperson")),
            html_escape(_("Sales Team")),
            html_escape(_("Task")),
            html_escape(_("Project")),
            header_months,
            html_escape(_("Total")),
            "".join(body_rows),
        )

    def _action_new_form(self, res_model, title, context=None, target="current"):
        ctx = dict(self.env.context)
        if context:
            ctx.update(context)
        return {
            "type": "ir.actions.act_window",
            "name": title,
            "res_model": res_model,
            "view_mode": "form",
            "target": target,
            "context": ctx,
        }

    def action_master_create_crm(self):
        self.ensure_one()
        return self._action_new_form(
            "crm.lead",
            _("L1 Create CRM"),
            {
                "default_type": "opportunity",
                "default_user_id": self.env.user.id,
                "form_view_initial_mode": "edit",
            },
            target="current",
        )

    def action_master_create_activity(self):
        self.ensure_one()
        activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        ctx = {
            "default_user_id": self.env.user.id,
            "default_date_deadline": fields.Date.context_today(self),
            "form_view_initial_mode": "edit",
        }
        if activity_type:
            ctx["default_activity_type_id"] = activity_type.id
        view = self.env.ref(
            "co_erp_tally.mail_activity_view_form",
            raise_if_not_found=False,
        )
        action = self._action_new_form("mail.activity", _("L5 Create Activity"), ctx, target="new")
        if view:
            action["views"] = [(view.id, "form")]
            action["view_id"] = view.id
        return action

    def action_master_create_task(self):
        self.ensure_one()
        return self._action_new_form(
            "project.task",
            _("L2 Create Task"),
            {"form_view_initial_mode": "edit"},
            target="current",
        )

    def action_master_create_cpt(self):
        self.ensure_one()
        action = self.env.ref("co_erp_tally.erp_service_contract_create_form_action").read()[0]
        action.setdefault("context", {})
        if isinstance(action["context"], str):
            action["context"] = {}
        action["context"] = dict(action["context"], form_view_initial_mode="edit")
        action["target"] = "current"
        return action

    def action_master_create_cont_order(self):
        self.ensure_one()
        return self._action_new_form(
            "erp.service.contract.line",
            _("L4 Create Cont. Order"),
            {"form_view_initial_mode": "edit"},
            target="current",
        )

    def action_master_create_invoice(self):
        self.ensure_one()
        return self._action_new_form(
            "account.move",
            _("Create Invoice"),
            {
                "default_move_type": "out_invoice",
                "form_view_initial_mode": "edit",
            },
            target="current",
        )

    def action_master_create_bill(self):
        self.ensure_one()
        return self._action_new_form(
            "account.move",
            _("Create Bill"),
            {
                "default_move_type": "in_invoice",
                "form_view_initial_mode": "edit",
            },
            target="current",
        )

    def action_master_create_payment(self):
        self.ensure_one()
        action = self.env.ref("account.action_account_payments", raise_if_not_found=False)
        if action:
            vals = action.read()[0]
            vals.setdefault("context", {})
            if isinstance(vals.get("context"), str):
                vals["context"] = {}
            vals["context"] = dict(vals["context"], default_payment_type="inbound")
            vals["target"] = "current"
            return vals
        return self._action_new_form(
            "account.payment",
            _("Create Payment"),
            {"default_payment_type": "inbound", "form_view_initial_mode": "edit"},
            target="current",
        )

    def action_move_pending_orders(self, line_ids, target_date_str):
        """Back-compat: move Cont. Order lines by id list."""
        records = [{"model": "erp.service.contract.line", "id": int(x)} for x in (line_ids or []) if x]
        return self.action_move_master_records(records, target_date_str)

    def action_move_master_records(self, records, target_date_str):
        """Move any Master Table cell records to another month (update bucket date).

        records: list of dicts {'model': str, 'id': int}
        target_date_str: destination month date (YYYY-MM-DD)
        """
        self.ensure_one()
        if not records or not target_date_str:
            return {"moved": 0, "error": _("Missing record or destination date.")}
        try:
            target_date = fields.Date.from_string(target_date_str)
        except Exception:
            return {"moved": 0, "error": _("Invalid destination date.")}
        target_month_start = target_date.replace(day=1)

        freq_interval = {
            "monthly": 1,
            "quarterly": 3,
            "quarterly_4m": 4,
            "half_yearly": 6,
            "yearly": 12,
        }
        moved = 0
        skipped = 0
        for item in records:
            model = item.get("model")
            res_id = item.get("id")
            if not model or not res_id or model not in self.env:
                skipped += 1
                continue
            record = self.env[model].browse(int(res_id)).exists()
            if not record:
                skipped += 1
                continue
            try:
                if model == "erp.service.contract.line":
                    if record.invoice_id and record.invoice_status not in ("draft", "cancelled", "manual"):
                        skipped += 1
                        continue
                    if record.invoice_status == "paid":
                        skipped += 1
                        continue
                    interval = freq_interval.get(record.invoice_frequency or "monthly", 1)
                    new_due = target_month_start
                    period_start = new_due.replace(day=1)
                    period_end = period_start + relativedelta(months=interval, days=-1)
                    vals = {
                        "invoice_due_date": new_due,
                        "period_start": period_start,
                        "period_end": period_end,
                        "order_date": new_due,
                    }
                    if "esd_payment_date" in record._fields:
                        vals["esd_payment_date"] = new_due
                    record.write(vals)
                    moved += 1
                elif model == "account.move":
                    if record.state == "cancel":
                        skipped += 1
                        continue
                    vals = {}
                    if "esd_payment_date" in record._fields:
                        vals["esd_payment_date"] = target_month_start
                    elif "invoice_date" in record._fields:
                        vals["invoice_date"] = target_month_start
                    if vals:
                        record.write(vals)
                        moved += 1
                    else:
                        skipped += 1
                elif model == "sale.order":
                    if record.state == "cancel":
                        skipped += 1
                        continue
                    vals = {}
                    if "esd_payment_date" in record._fields:
                        vals["esd_payment_date"] = target_month_start
                    if "date_order" in record._fields and not vals:
                        # Keep time if datetime
                        vals["date_order"] = fields.Datetime.to_datetime(target_month_start)
                    if vals:
                        record.write(vals)
                        moved += 1
                    else:
                        skipped += 1
                elif model == "crm.lead":
                    vals = {}
                    if "esd_payment_date" in record._fields:
                        vals["esd_payment_date"] = target_month_start
                    elif "date_deadline" in record._fields:
                        vals["date_deadline"] = target_month_start
                    if vals:
                        record.write(vals)
                        moved += 1
                    else:
                        skipped += 1
                elif model == "project.task":
                    vals = {}
                    if "esd_payment_date" in record._fields:
                        vals["esd_payment_date"] = target_month_start
                    elif "next_billing_date" in record._fields:
                        vals["next_billing_date"] = target_month_start
                    elif "date_deadline" in record._fields:
                        vals["date_deadline"] = target_month_start
                    if vals:
                        record.write(vals)
                        moved += 1
                    else:
                        skipped += 1
                elif model == "erp.service.contract":
                    # CPT register is occurrence-based; shift start date into destination month.
                    vals = {}
                    if "contract_start_date" in record._fields:
                        vals["contract_start_date"] = target_month_start
                    if "esd_payment_date" in record._fields:
                        vals["esd_payment_date"] = target_month_start
                    if vals:
                        record.write(vals)
                        moved += 1
                    else:
                        skipped += 1
                else:
                    skipped += 1
            except Exception:
                skipped += 1

        result = {"moved": moved, "skipped": skipped}
        if moved == 0 and skipped:
            result["error"] = _("Could not move record(s) (locked, cancelled, or unsupported).")
        elif moved == 0:
            result["error"] = _("No records were moved.")
        return result

    def action_create_pending_orders_batch(self, lines_data):
        """
        lines_data: list of dicts:
        [
            {'contract_id': int, 'date': 'YYYY-MM-DD', 'amount': float},
            ...
        ]
        """
        self.ensure_one()
        if not lines_data:
            return 0
        Line = self.env["erp.service.contract.line"]
        Contract = self.env["erp.service.contract"]
        created_count = 0
        for data in lines_data:
            if not isinstance(data, dict):
                continue
            contract_id = data.get("contract_id")
            date_str = data.get("date")
            amount = data.get("amount")
            if not contract_id or not date_str or not amount:
                continue
            try:
                amount_val = float(amount)
            except (TypeError, ValueError):
                continue
            if amount_val <= 0:
                continue
            
            contract = Contract.browse(int(contract_id)).exists()
            if not contract:
                continue
            
            due_date = fields.Date.from_string(date_str)
            period_start = due_date.replace(day=1)
            frequency = contract.invoice_frequency
            if not frequency and contract.billing_line_ids:
                freqs = contract.billing_line_ids.filtered(lambda l: l.invoice_frequency).mapped('invoice_frequency')
                if freqs:
                    frequency = freqs[-1]
            frequency = frequency or "monthly"
            interval = {
                "monthly": 1,
                "quarterly": 3,
                "quarterly_4m": 4,
                "half_yearly": 6,
                "yearly": 12,
            }.get(frequency, 1)
            period_end = period_start + relativedelta(months=interval, days=-1)
            
            vals = {
                "contract_id": contract.id,
                "amount": amount_val,
                "invoice_due_date": due_date,
                "period_start": period_start,
                "period_end": period_end,
                "invoice_frequency": frequency,
                "invoice_status": "draft",
            }
            if "contract_scope_id" in Line._fields:
                scope_id = data.get("scope_id") or data.get("contract_scope_id")
                if scope_id:
                    try:
                        vals["contract_scope_id"] = int(scope_id)
                    except (TypeError, ValueError):
                        scope_id = False
                if not vals.get("contract_scope_id") and contract.contract_scope_id:
                    vals["contract_scope_id"] = contract.contract_scope_id.id
            if "esd_payment_date" in Line._fields:
                vals["esd_payment_date"] = due_date
            if "order_date" in Line._fields:
                vals["order_date"] = due_date
            Line.create(vals)
            created_count += 1
            
        return created_count

    def action_delete_record(self, model, res_id):
        self.ensure_one()
        from odoo.exceptions import UserError
        allowed_models = [
            "crm.lead",
            "project.task",
            "erp.service.contract",
            "erp.service.contract.line",
            "sale.order",
            "account.move",
        ]
        if model not in allowed_models:
            raise UserError(_("Deletion of this model is not allowed."))
        
        record = self.env[model].browse(int(res_id)).exists()
        if record:
            try:
                if model == "account.move" and record.state == "posted":
                    record.button_draft()
                if model == "sale.order" and record.state not in ('draft', 'sent', 'cancel'):
                    record.action_cancel()
                if model == "erp.service.contract":
                    # Prefer hard delete; if blocked by relations, exclude from master instead.
                    try:
                        record.unlink()
                        return True
                    except Exception:
                        if "exclude_from_monthly_master" in record._fields:
                            record.write({
                                "exclude_from_monthly_master": True,
                                "contract_status": "cancelled",
                                "active": False,
                            })
                            return True
                        raise
                record.unlink()
                return True
            except Exception as e:
                return str(e)
        return False

    def action_cancel_record(self, model, res_id):
        self.ensure_one()
        from odoo.exceptions import UserError
        allowed_models = [
            "crm.lead",
            "project.task",
            "erp.service.contract",
            "erp.service.contract.line",
            "sale.order",
            "account.move",
        ]
        if model not in allowed_models:
            raise UserError(_("Cancellation of this model is not allowed."))
        
        record = self.env[model].browse(int(res_id)).exists()
        if record:
            try:
                if model == "crm.lead":
                    lost_stage = record._erp_service_find_stage("LOST")
                    if lost_stage:
                        record.write({"stage_id": lost_stage.id, "active": False})
                    else:
                        record.write({"active": False})
                elif model == "project.task":
                    cancelled_stage = self.env["project.task.type"].search([("name", "ilike", "cancel")], limit=1)
                    if cancelled_stage:
                        record.write({"stage_id": cancelled_stage.id})
                    else:
                        record.write({"active": False})
                elif model == "erp.service.contract.line":
                    record.write({"invoice_status": "cancelled"})
                elif model == "erp.service.contract":
                    vals = {}
                    if "contract_status" in record._fields:
                        vals["contract_status"] = "cancelled"
                    if "active" in record._fields:
                        vals["active"] = False
                    if vals:
                        record.write(vals)
                    else:
                        return _("No cancel action available for this contract.")
                elif model == "sale.order":
                    record.action_cancel()
                elif model == "account.move":
                    record.button_cancel()
                return True
            except Exception as e:
                return str(e)
        return False

    def action_remove_record(self, model, res_id):
        self.ensure_one()
        from odoo.exceptions import UserError
        allowed_models = [
            "crm.lead",
            "project.task",
            "erp.service.contract",
            "erp.service.contract.line",
            "sale.order",
            "account.move",
        ]
        if model not in allowed_models:
            raise UserError(_("Removal of this model is not allowed."))
        
        record = self.env[model].browse(int(res_id)).exists()
        if record:
            try:
                if "exclude_from_monthly_master" in record._fields:
                    record.write({"exclude_from_monthly_master": True})
                    return True
                # Fallback: soft-hide common documents when exclude field missing
                if model == "erp.service.contract" and "contract_status" in record._fields:
                    record.write({"contract_status": "cancelled"})
                    return True
                return _("Field exclude_from_monthly_master is not defined on model %s.") % model
            except Exception as e:
                return str(e)
        return False

    def action_archive_record(self, model, res_id):
        self.ensure_one()
        from odoo.exceptions import UserError
        allowed_models = [
            "crm.lead",
            "project.task",
            "erp.service.contract",
            "erp.service.contract.line",
            "sale.order",
            "account.move",
        ]
        if model not in allowed_models:
            raise UserError(_("Archive of this model is not allowed."))

        record = self.env[model].browse(int(res_id)).exists()
        if not record:
            return False
        try:
            if "active" in record._fields:
                vals = {"active": False}
                if model == "erp.service.contract" and "contract_status" in record._fields:
                    vals["contract_status"] = "cancelled"
                record.write(vals)
                return True
            # Fallback: if model has no active flag, hide from monthly master.
            return self.action_remove_record(model, res_id)
        except Exception as e:
            return str(e)

    def action_bulk_records(self, action, records):
        """Run delete/cancel/remove on multiple selected master-table rows.

        :param action: 'delete' | 'cancel' | 'remove'
        :param records: list of dicts with keys model, id (or res_id)
        :return: dict with ok count, fail count, and first error message if any
        """
        self.ensure_one()
        methods = {
            "delete": self.action_delete_record,
            "cancel": self.action_cancel_record,
            "archive": self.action_archive_record,
            "remove": self.action_remove_record,
        }
        method = methods.get(action)
        if not method:
            return {"ok": 0, "fail": 0, "error": _("Unknown bulk action: %s") % action}

        seen = set()
        ok = 0
        fail = 0
        first_error = ""
        for item in records or []:
            if not isinstance(item, dict):
                fail += 1
                continue
            model = item.get("model")
            res_id = item.get("id") or item.get("res_id")
            try:
                res_id = int(res_id)
            except (TypeError, ValueError):
                fail += 1
                continue
            key = (model, res_id)
            if key in seen:
                continue
            seen.add(key)
            result = method(model, res_id)
            if result is True:
                ok += 1
            else:
                fail += 1
                if not first_error:
                    first_error = result if isinstance(result, str) else _("Action failed.")
        return {"ok": ok, "fail": fail, "error": first_error}

    def action_mm9_compact_view(self):
        """Client-side UI toggle only (handled in JS)."""
        return True

    def action_mm9_full_window(self):
        """Client-side UI toggle only (handled in JS)."""
        return True

    def action_apply(self):
        self.ensure_one()
        self.write({
            "period_start": self.period_start,
            "lines_folded": self.lines_folded,
            "search_text": self.search_text,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("L1 Monthly Master Table"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
            "flags": {"clear_breadcrumbs": False},
        }

    def action_reset_period(self):
        self.ensure_one()
        self.write({
            "period_start": self._default_period_start(),
            "period_end": self._default_period_end(),
            "lines_folded": True,
            "lines_unfolded_full": False,
        })
        return self.action_apply()

    def action_fold_lines(self):
        self.ensure_one()
        self.write({"lines_folded": True, "lines_unfolded_full": False})
        return self.action_apply()

    def action_unfold_lines(self):
        self.ensure_one()
        self.write({"lines_folded": False, "lines_unfolded_full": False})
        return self.action_apply()

    def action_unfold_full_lines(self):
        self.ensure_one()
        self.write({"lines_folded": False, "lines_unfolded_full": True})
        return self.action_apply()

    def _clear_task_scope_focus_vals(self):
        return {
            "view_amc_task": False,
            "view_vat_staggers": False,
            "view_ct_filing": False,
        }

    def action_toggle_view_scope_wise(self):
        """Toggle Scope Wise (Scope → Customer → Doc type) vs Document Wise."""
        self.ensure_one()
        vals = self._clear_task_scope_focus_vals()
        if self.view_scope_wise:
            vals.update({"view_scope_wise": False, "view_customer_wise": False})
        else:
            vals.update({"view_scope_wise": True, "view_customer_wise": False})
        self.write(vals)
        return self.action_apply()

    def action_toggle_view_customer_wise(self):
        """Toggle Customer Wise (Customer → Scope → Doc type) vs Document Wise."""
        self.ensure_one()
        vals = self._clear_task_scope_focus_vals()
        if self.view_customer_wise:
            vals.update({"view_customer_wise": False, "view_scope_wise": False})
        else:
            vals.update({"view_customer_wise": True, "view_scope_wise": False})
        self.write(vals)
        return self.action_apply()

    def action_toggle_view_amc_task(self):
        self.ensure_one()
        turning_on = not self.view_amc_task
        self.write({
            "view_amc_task": turning_on,
            "view_vat_staggers": False,
            "view_ct_filing": False,
            "view_scope_wise": False,
            "view_customer_wise": False,
            "focus_section_id": False,
            "focus_scope_key": False,
        })
        return self.action_apply()

    def action_toggle_view_vat_staggers(self):
        self.ensure_one()
        turning_on = not self.view_vat_staggers
        self.write({
            "view_vat_staggers": turning_on,
            "view_amc_task": False,
            "view_ct_filing": False,
            "view_scope_wise": False,
            "view_customer_wise": False,
            "focus_section_id": False,
            "focus_scope_key": False,
        })
        return self.action_apply()

    def action_toggle_view_ct_filing(self):
        self.ensure_one()
        turning_on = not self.view_ct_filing
        self.write({
            "view_ct_filing": turning_on,
            "view_amc_task": False,
            "view_vat_staggers": False,
            "view_scope_wise": False,
            "view_customer_wise": False,
            "focus_section_id": False,
            "focus_scope_key": False,
        })
        return self.action_apply()

    def _section_title(self, section_id):
        for section in self._collect_sections():
            if section.get("section_id") == section_id:
                return section.get("title") or section_id
        return section_id

    def action_open_section_view(self, section_id, popup=False, expand_all=False, scope_key=False):
        """Open one L-section full page (current) or popup, optionally fully expanded."""
        self.ensure_one()
        self.write({
            "focus_section_id": section_id,
            "focus_scope_key": scope_key or False,
            "lines_folded": not expand_all,
            "lines_unfolded_full": expand_all,
        })
        action = self.action_apply()
        action["target"] = "new" if popup else "current"
        action["name"] = self._section_title(section_id)
        return action

    def action_clear_section_focus(self):
        self.ensure_one()
        self.write({
            "focus_section_id": False,
            "focus_scope_key": False,
            "lines_folded": True,
            "lines_unfolded_full": False,
        })
        return self.action_apply()

    @api.model
    def action_open_monthly_master_table(self):
        wizard = self.create({})
        return wizard.action_apply()

    @api.model
    def action_erp_service_nav_return_master(self, wizard_id):
        wizard = self.browse(wizard_id).exists()
        if wizard:
            return wizard.action_apply()
        return self.action_open_monthly_master_table()

    @api.model
    def action_erp_service_nav_return_dashboard(self, *args, **kwargs):
        return self.env["erp.service.dashboard"].open_dashboard_action()
