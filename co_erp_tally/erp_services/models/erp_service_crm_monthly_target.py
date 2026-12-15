# -*- coding: utf-8 -*-
import base64
import csv
from io import StringIO

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.osv import expression
from odoo.tools import html_escape

from .erp_service_monthly_table_common import (
    esd_billing_amount,
    filter_zero_rows,
    iter_esd_payment_plan_buckets,
    monthly_table_form_url,
    row_has_amount,
)


class ErpServiceCrmMonthlyTargetWizard(models.TransientModel):
    _name = "erp.service.crm.monthly.target.wizard"
    _description = "Monthly CRM Table"

    def _default_period_start(self):
        return (fields.Date.context_today(self) + relativedelta(months=-1)).replace(day=1)

    period_start = fields.Date(string="Period Start", default=_default_period_start, required=True)
    lines_folded = fields.Boolean(string="Lines Folded", default=True)
    report_html = fields.Html(string="Monthly CRM Table", compute="_compute_report_html", sanitize=False)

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
        return [0.0 for _index in range(12)]

    def _empty_details(self):
        return [[] for _index in range(12)]

    def _month_index(self, target_date, months):
        target_date = fields.Date.to_date(target_date) if target_date else False
        if not target_date:
            return False
        for index, month in enumerate(months):
            if month["start"] <= target_date <= month["end"]:
                return index
        return False

    def _bucket_date(self, lead):
        return lead.esd_payment_date or lead.date_closed or lead.date_deadline

    def _lead_customer_label(self, lead):
        """Customer label for monthly table when partner is not set on the opportunity."""
        if lead.partner_id:
            return lead.partner_id.display_name
        client_company = getattr(lead, "client_company_name", False)
        if client_company:
            return client_company.display_name
        if lead.partner_name:
            return lead.partner_name
        if lead.contact_name:
            return lead.contact_name
        return ""

    def _scope_group_label(self, lead):
        if lead.erp_service_scope_id:
            return lead.erp_service_scope_id.name
        stage = lead.stage_id
        if not stage:
            return _("No Scope")
        return (stage.name or "").strip() or _("No Scope")

    def _stage_group_label(self, lead):
        return self._scope_group_label(lead)

    def _stage_sort_key(self, lead):
        stage = lead.stage_id
        if not stage:
            return (9999, 0, "")
        return (stage.sequence or 0, stage.id or 0, stage.name or "")

    def _crm_lead_search_domain(self, months):
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        period_domain = expression.OR([
            [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
            [("date_closed", ">=", date_start), ("date_closed", "<=", date_end)],
            [("date_deadline", ">=", date_start), ("date_deadline", "<=", date_end)],
        ])
        exclude_domain = self.env["crm.lead"]._erp_service_monthly_report_domain()
        return expression.AND([period_domain, exclude_domain])

    def _collect_rows(self):
        self.ensure_one()
        months = self._month_slots()
        Lead = self.env["crm.lead"]
        leads = Lead.search(self._crm_lead_search_domain(months), order="stage_id, partner_id, id")
        rows = {}
        for lead in leads:
            stage_label = self._stage_group_label(lead)
            partner_name = lead.partner_id.display_name if lead.partner_id else ""
            opp_name = lead.name or ""
            key = (stage_label, partner_name, opp_name, lead.id)
            row = rows.setdefault(
                key,
                {
                    "scope": stage_label,
                    "customer": partner_name,
                    "task": opp_name,
                    "user_name": lead.user_id.display_name if lead.user_id else "",
                    "team_name": lead.team_id.name if lead.team_id else "",
                    "lead_id": lead.id,
                    "lead_url": monthly_table_form_url(self.env, lead),
                    "months": self._empty_months(),
                    "details": self._empty_details(),
                },
            )
            bucket_entries = list(iter_esd_payment_plan_buckets(
                lead,
                fallback_amount=lead.expected_revenue or 0.0,
                fallback_date=self._bucket_date(lead),
            ))
            for bucket_date, amt in bucket_entries:
                if abs(amt) <= 0.005:
                    continue
                month_index = self._month_index(bucket_date, months)
                if month_index is False:
                    continue
                row["months"][month_index] += amt
                row["details"][month_index].append({
                    "source": _("Opportunity"),
                    "name": opp_name or lead.display_name,
                    "url": row["lead_url"],
                    "amount": amt,
                    "model": "crm.lead",
                    "res_id": lead.id,
                    "date": fields.Date.to_string(bucket_date) if bucket_date else False,
                })
        return filter_zero_rows(
            sorted(rows.values(), key=lambda r: (self._stage_sort_key_by_label(r["scope"]), r["customer"], r["task"]))
        )

    def _stage_sort_key_by_label(self, stage_label):
        """Parse leading sequence from label 'N_Name' if present."""
        if not stage_label:
            return (9999, 0, "")
        parts = str(stage_label).split("_", 1)
        try:
            seq = int(parts[0])
        except ValueError:
            seq = 9999
        rest = parts[1] if len(parts) > 1 else str(stage_label)
        return (seq, 0, rest)

    def _report_title(self):
        return _("Monthly CRM Table")

    @api.depends("period_start", "lines_folded")
    def _compute_report_html(self):
        for wizard in self:
            wizard.report_html = wizard._render_report_html()

    def _render_month_cell(self, amount, details):
        if not amount:
            return "<td class='o_mts_amount'></td>"
        detail_html = []
        for detail in details:
            detail_html.append(
                "<a class='o_mts_source' href='%s'>"
                "<span>%s</span><strong>%s</strong>"
                "</a>"
                % (
                    html_escape(detail["url"]),
                    html_escape(detail["source"]),
                    html_escape(self._format_amount(detail["amount"])),
                )
            )
        return "<td class='o_mts_amount'><details class='o_mts_drill'><summary>%s</summary>%s</details></td>" % (
            self._format_amount(amount),
            "".join(detail_html),
        )

    def _render_total_cell(self, total):
        return "<td class='o_mts_amount o_mts_row_total'>%s</td>" % self._format_amount(total)

    def _render_customer_cell(self, row):
        customer = (row.get("customer") or "").strip()
        task = (row.get("task") or "").strip()
        lead_url = row.get("lead_url") or ""
        if customer:
            main_label = customer
            sub_label = task if task and task != customer else ""
        else:
            main_label = task or "-"
            sub_label = ""
        main_html = html_escape(main_label)
        if lead_url:
            inner = "<a class='o_mts_customer_link' href='%s'>%s</a>" % (html_escape(lead_url), main_html)
        else:
            inner = "<span class='o_mts_customer_text'>%s</span>" % main_html
        sub = "<div class='o_mts_task_sub'>%s</div>" % html_escape(sub_label) if sub_label else ""
        return "<div class='o_mts_customer_cell'>%s%s</div>" % (inner, sub)

    def _scope_total_row(self, scope_name, totals):
        cells = "".join("<td class='o_mts_amount o_mts_subtotal'>%s</td>" % self._format_amount(a) for a in totals)
        return (
            "<tr class='o_mts_scope_total'>"
            "<td colspan='2'>%s Sub Total</td>"
            "<td class='o_mts_optional o_mts_col_user'></td>"
            "<td class='o_mts_optional o_mts_col_team'></td>"
            "%s<td class='o_mts_amount'>%s</td></tr>"
        ) % (html_escape(scope_name), cells, self._format_amount(sum(totals)))

    def _folded_scope_row(self, scope_name, totals, child_rows, scope_key):
        cells = "".join("<td class='o_mts_amount o_mts_subtotal'>%s</td>" % self._format_amount(a) for a in totals)
        return (
            "<tr class='o_mts_scope_total o_mts_folded_scope' onclick=\"o_mts_toggle_scope(this, '%s')\">"
            "<td colspan='2'><span class='o_mts_folded_label'>%s Sub Total</span></td>"
            "<td class='o_mts_optional o_mts_col_user'></td>"
            "<td class='o_mts_optional o_mts_col_team'></td>"
            "%s<td class='o_mts_amount'>%s</td></tr>%s"
        ) % (
            html_escape(scope_key),
            html_escape(scope_name),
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
            "<tr class='o_mts_detail_row %s' %s><td class='o_mts_sr'>%s</td><td>%s</td>"
            "<td class='o_mts_optional o_mts_col_user'>%s</td>"
            "<td class='o_mts_optional o_mts_col_team'>%s</td>%s%s</tr>"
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
            "<col class='o_mts_col_sr'/>"
            "<col class='o_mts_col_customer'/>"
            "<col class='o_mts_optional o_mts_col_user'/>"
            "<col class='o_mts_optional o_mts_col_team'/>"
            "%s"
            "<col class='o_mts_col_total'/>"
            "</colgroup>"
        ) % "".join("<col class='o_mts_col_month'/>" for _index in range(12))

    def _render_report_html(self):
        self.ensure_one()
        months = self._month_slots()
        rows = filter_zero_rows(self._collect_rows())
        header_months = "".join("<th class='o_mts_amount'>%s</th>" % html_escape(m["label"]) for m in months)
        body_rows = []
        grand_totals = self._empty_months()
        scope_totals = self._empty_months()
        scope_child_rows = []
        current_scope = False
        current_scope_key = ""
        scope_index = 0
        serial = 1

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
                current_scope_key = "stage_%s" % scope_index
            for index, amount in enumerate(row["months"]):
                scope_totals[index] += amount
                grand_totals[index] += amount
            detail_row = self._render_detail_row(
                serial,
                row,
                "o_mts_scope_child o_mts_scope_child_%s" % current_scope_key,
                "data-scope='%s'" % html_escape(current_scope_key),
            )
            if detail_row:
                scope_child_rows.append(detail_row)
            serial += 1

        if current_scope:
            body_rows.append(self._folded_scope_row(current_scope, scope_totals, scope_child_rows, current_scope_key))
        if not body_rows:
            body_rows.append(
                "<tr><td colspan='17' class='o_mts_empty'>%s</td></tr>" % html_escape(_("No opportunities in this period."))
            )

        grand_cells = "".join("<td class='o_mts_amount'>%s</td>" % self._format_amount(a) for a in grand_totals)
        body_rows.append(
            "<tr class='o_mts_grand'><td colspan='2'>Grand Total</td>"
            "<td class='o_mts_optional o_mts_col_user'></td>"
            "<td class='o_mts_optional o_mts_col_team'></td>%s"
            "<td class='o_mts_amount'>%s</td></tr>" % (grand_cells, self._format_amount(sum(grand_totals)))
        )
        period_label = "%s - %s" % (fields.Date.to_string(months[0]["start"]), fields.Date.to_string(months[-1]["end"]))
        return """
            <style>
                .o_mts_wrap{background:#f8fafc;border:1px solid #d7dde8;border-radius:8px;padding:14px;}
                .o_mts_title{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:10px;}
                .o_mts_title h2{font-size:20px;margin:0;color:#111827;}
                .o_mts_scroll{overflow:auto;border:1px solid #cbd5e1;border-radius:6px;background:#fff;}
                .o_mts_table{width:100%%;border-collapse:collapse;table-layout:fixed;min-width:1320px;font-size:12px;}
                .o_mts_col_sr{width:48px;}
                .o_mts_col_customer{width:220px;}
                .o_mts_col_user,.o_mts_col_team{width:140px;}
                .o_mts_col_month{width:86px;}
                .o_mts_col_total{width:104px;}
                .o_mts_table th{position:sticky;top:0;background:#1f2937;color:#fff;padding:8px;border:1px solid #374151;white-space:nowrap;}
                .o_mts_table td{padding:7px;border:1px solid #e2e8f0;vertical-align:middle;color:#111827;}
                .o_mts_customer_cell{display:flex;align-items:center;gap:7px;min-width:0;}
                .o_mts_customer_link,.o_mts_customer_text{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:700;}
                .o_mts_customer_link{color:#075985;text-decoration:none;}
                .o_mts_customer_link:hover{text-decoration:underline;}
                .o_mts_task_sub{font-size:11px;color:#64748b;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:2px;}
                .o_mts_sr{width:48px;text-align:center;color:#475569;}
                .o_mts_amount{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;}
                .o_mts_drill summary{cursor:pointer;list-style:none;font-weight:700;}
                .o_mts_drill summary::-webkit-details-marker{display:none;}
                .o_mts_drill[open] summary{margin-bottom:3px;color:#075985;}
                .o_mts_source{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px;align-items:center;text-align:left;text-decoration:none;color:#334155;background:#f8fafc;border:1px solid #e2e8f0;border-radius:4px;margin-top:3px;padding:3px 4px;max-width:100%%;overflow:hidden;}
                .o_mts_source:hover{background:#e0f2fe;color:#075985;text-decoration:none;}
                .o_mts_source span{font-size:10px;line-height:1.1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
                .o_mts_source strong{font-size:10px;line-height:1.1;font-weight:700;}
                .o_mts_scope td{background:#e0f2fe;color:#075985;font-weight:700;font-size:13px;}
                .o_mts_optional{display:none;}
                #o_mts_col_user_toggle:checked ~ .o_mts_scroll .o_mts_col_user{display:table-cell;}
                #o_mts_col_team_toggle:checked ~ .o_mts_scroll .o_mts_col_team{display:table-cell;}
                .o_mts_column_state{position:absolute;opacity:0;pointer-events:none;}
                .o_mts_columns{position:relative;text-align:left;}
                .o_mts_columns summary{cursor:pointer;list-style:none;color:#111827;background:#fff;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-weight:800;line-height:1.4;}
                .o_mts_columns summary::-webkit-details-marker{display:none;}
                .o_mts_columns_menu{position:absolute;right:0;z-index:10;margin-top:5px;min-width:155px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;padding:7px;box-shadow:0 10px 24px rgba(15,23,42,.18);}
                .o_mts_columns_menu label{display:block;color:#111827;font-size:12px;line-height:1.9;white-space:nowrap;cursor:pointer;}
                .o_mts_columns_menu label:before{content:"";display:inline-block;width:12px;height:12px;margin-right:7px;vertical-align:-2px;border:1px solid #94a3b8;border-radius:2px;background:#fff;}
                #o_mts_col_user_toggle:checked ~ .o_mts_title label[for="o_mts_col_user_toggle"]:before,
                #o_mts_col_team_toggle:checked ~ .o_mts_title label[for="o_mts_col_team_toggle"]:before{content:"x";color:#fff;background:#2563eb;border-color:#2563eb;text-align:center;font-size:10px;line-height:12px;font-weight:900;}
                .o_mts_folded_scope{cursor:pointer;}
                .o_mts_folded_scope td{background:#fef3c7!important;color:#78350f!important;font-weight:900;border-top:2px solid #f59e0b;border-bottom:2px solid #f59e0b;}
                .o_mts_folded_label{white-space:nowrap;}
                .o_mts_folded_label:before{content:"+";display:inline-block;width:16px;margin-right:6px;color:#92400e;}
                .o_mts_folded_scope.o_mts_scope_open .o_mts_folded_label:before{content:"-";}
                .o_mts_scope_child{display:none;}
                .o_mts_scope_child.o_mts_scope_child_open{display:table-row;}
                .o_mts_scope_total td{background:#fef3c7!important;color:#78350f!important;font-weight:800;border-top:2px solid #f59e0b;border-bottom:2px solid #f59e0b;}
                .o_mts_grand td{background:#064e3b!important;color:#ecfdf5!important;font-weight:900;border-top:3px solid #10b981;border-bottom:3px solid #10b981;}
                .o_mts_row_total{font-weight:700;background:#f8fafc;}
                .o_mts_empty{text-align:center;color:#64748b;padding:18px!important;}
            </style>
            <script type="text/javascript">
                function o_mts_toggle_scope(row, scopeKey) {
                    var table = row.closest('table');
                    if (!table) { return; }
                    var isOpen = row.classList.toggle('o_mts_scope_open');
                    var rows = table.querySelectorAll('.o_mts_scope_child_' + scopeKey);
                    for (var i = 0; i < rows.length; i++) {
                        if (isOpen) { rows[i].classList.add('o_mts_scope_child_open'); }
                        else { rows[i].classList.remove('o_mts_scope_child_open'); }
                    }
                }
            </script>
            <div class="o_mts_wrap">
                <input id="o_mts_col_user_toggle" class="o_mts_column_state" type="checkbox"/>
                <input id="o_mts_col_team_toggle" class="o_mts_column_state" type="checkbox"/>
                <div class="o_mts_title">
                    <h2>%s</h2>
                    <div style="display:flex;gap:10px;align-items:flex-end;">
                        <span style="color:#64748b;font-size:12px;">%s</span>
                        <details class="o_mts_columns">
                            <summary>%s</summary>
                            <div class="o_mts_columns_menu">
                                <label for="o_mts_col_user_toggle">%s</label>
                                <label for="o_mts_col_team_toggle">%s</label>
                            </div>
                        </details>
                    </div>
                </div>
                <div class="o_mts_scroll">
                    <table class="o_mts_table">
                        %s
                        <thead>
                            <tr>
                                <th>Sr.</th>
                                <th>%s</th>
                                <th class="o_mts_optional o_mts_col_user">%s</th>
                                <th class="o_mts_optional o_mts_col_team">%s</th>
                                %s
                                <th class="o_mts_amount">%s</th>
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
            self._table_colgroup(),
            html_escape(_("Customer / Opportunity")),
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
        rows = self._collect_rows()
        buffer = StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["Sr.", "Stage", "Customer", "Opportunity"] + [m["label"] for m in months] + ["Total"])
        serial = 1
        current_scope = False
        scope_totals = self._empty_months()
        grand_totals = self._empty_months()
        for row in rows:
            if current_scope and current_scope != row["scope"]:
                writer.writerow(["", "%s Sub Total" % current_scope, "", ""] + [self._format_amount(x) for x in scope_totals] + [self._format_amount(sum(scope_totals))])
                scope_totals = self._empty_months()
            current_scope = row["scope"]
            writer.writerow([serial, row["scope"], row["customer"], row["task"]] + [self._format_amount(x) for x in row["months"]] + [self._format_amount(sum(row["months"]))])
            for index, amt in enumerate(row["months"]):
                scope_totals[index] += amt
                grand_totals[index] += amt
            serial += 1
        if current_scope:
            writer.writerow(["", "%s Sub Total" % current_scope, "", ""] + [self._format_amount(x) for x in scope_totals] + [self._format_amount(sum(scope_totals))])
        writer.writerow(["", "Grand Total", "", ""] + [self._format_amount(x) for x in grand_totals] + [self._format_amount(sum(grand_totals))])
        attachment = self.env["ir.attachment"].create({
            "name": "crm_monthly_target_sheet.csv",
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
    def action_open_crm_monthly_target_sheet(self):
        wizard = self.create({})
        return wizard.action_apply()
