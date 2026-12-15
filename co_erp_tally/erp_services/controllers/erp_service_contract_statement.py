# -*- coding: utf-8 -*-
from io import BytesIO

from odoo import http
from odoo.http import content_disposition, request

CPABOOKS_STATEMENT_TYPE_LABELS = {
    "full": "Full Statement",
    "due": "Due Statement",
    "in_progress": "In Progress Statement",
    "partner_customer": "Partner Customer Statement",
    "partners_partner": "Partner's Partner Statement",
}


class ErpServiceContractStatementExport(http.Controller):

    @http.route("/erp_services/contractual_statement_xlsx/<int:group_id>/<string:statement_type>", type="http", auth="user")
    def export_contractual_statement_xlsx(self, group_id, statement_type="full", **kwargs):
        group = request.env["erp.service.contract.group"].browse(group_id).exists()
        if not group:
            return request.not_found()
        statement_type = statement_type if statement_type in CPABOOKS_STATEMENT_TYPE_LABELS else "full"
        if not group.statement_line_ids:
            group.action_reset_contractual_statement_direct()
        output = BytesIO()
        self._write_xlsx(output, group, statement_type)
        filename = "%s - %s.xlsx" % (
            CPABOOKS_STATEMENT_TYPE_LABELS.get(statement_type, "Full Statement"),
            group.name or "Contractual Statement",
        )
        headers = [
            ("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("Content-Disposition", content_disposition(filename)),
        ]
        return request.make_response(output.getvalue(), headers=headers)

    def _write_xlsx(self, output, group, statement_type):
        import xlsxwriter

        workbook = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = workbook.add_worksheet("Statement")
        title_format = workbook.add_format({
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "font_size": 14,
            "font_color": "#1e3a5f",
            "bg_color": "#f4f6f9",
            "border": 1,
            "border_color": "#d4dbe4",
        })
        label_format = workbook.add_format({"bold": True, "font_color": "#1e3a5f"})
        header_format = workbook.add_format({
            "bold": True,
            "align": "center",
            "valign": "vcenter",
            "font_color": "#f8fafc",
            "bg_color": "#1e3a5f",
            "border": 1,
            "border_color": "#152a45",
        })
        cell_format = workbook.add_format({
            "border": 0,
            "bottom": 1,
            "bottom_color": "#e2e8f0",
            "font_color": "#1e293b",
        })
        cell_alt_format = workbook.add_format({
            "border": 0,
            "bottom": 1,
            "bottom_color": "#e2e8f0",
            "bg_color": "#f8fafc",
            "font_color": "#1e293b",
        })
        date_format = workbook.add_format({
            "border": 0,
            "bottom": 1,
            "bottom_color": "#e2e8f0",
            "num_format": "dd/mm/yyyy",
            "font_color": "#1e293b",
        })
        date_alt_format = workbook.add_format({
            "border": 0,
            "bottom": 1,
            "bottom_color": "#e2e8f0",
            "bg_color": "#f8fafc",
            "num_format": "dd/mm/yyyy",
            "font_color": "#1e293b",
        })
        amount_format = workbook.add_format({
            "border": 0,
            "bottom": 1,
            "bottom_color": "#e2e8f0",
            "num_format": "#,##0.00",
            "font_color": "#1e293b",
        })
        amount_alt_format = workbook.add_format({
            "border": 0,
            "bottom": 1,
            "bottom_color": "#e2e8f0",
            "bg_color": "#f8fafc",
            "num_format": "#,##0.00",
            "font_color": "#1e293b",
        })
        total_label_format = workbook.add_format({
            "bold": True,
            "font_color": "#f8fafc",
            "bg_color": "#2d4a6f",
            "border": 1,
            "border_color": "#1e3a5f",
        })
        total_amount_format = workbook.add_format({
            "bold": True,
            "font_color": "#f8fafc",
            "bg_color": "#2d4a6f",
            "border": 1,
            "border_color": "#1e3a5f",
            "num_format": "#,##0.00",
        })
        total_empty_format = workbook.add_format({
            "bold": True,
            "font_color": "#f8fafc",
            "bg_color": "#2d4a6f",
            "border": 1,
            "border_color": "#1e3a5f",
        })

        headers = [
            "Sr.", "Contr. Date", "Contr. Amount", "Customer Name", "Scope name", "Status", "Aging Days",
            "Invoice Date", "Invoice Ref", "Inv. Amount", "Pmt Amt", "Pmt Date", "Due Amount", "Remarks",
        ]
        lines = group._statement_report_lines(statement_type)

        sheet.merge_range(0, 0, 0, len(headers) - 1, group._statement_report_title(statement_type), title_format)
        sheet.write(2, 0, "Customer Group:", label_format)
        sheet.write(2, 1, group.name or "")
        for col, header in enumerate(headers):
            sheet.write(4, col, header, header_format)

        widths = [5, 12, 14, 24, 22, 14, 12, 12, 18, 12, 12, 12, 12, 28]
        for col, width in enumerate(widths):
            sheet.set_column(col, col, width)

        row = 5
        for idx, line in enumerate(lines):
            alt = idx % 2 == 1
            cf = cell_alt_format if alt else cell_format
            df = date_alt_format if alt else date_format
            af = amount_alt_format if alt else amount_format
            sheet.write_number(row, 0, line.sequence or 0, cf)
            if line.contract_date:
                sheet.write_datetime(row, 1, line.contract_date, df)
            else:
                sheet.write(row, 1, "", df)
            sheet.write_number(row, 2, line.contract_amount or 0.0, af)
            sheet.write(row, 3, line.customer_name or "", cf)
            sheet.write(row, 4, line.scope_name or "", cf)
            sheet.write(row, 5, line.work_status or "", cf)
            sheet.write_number(row, 6, line.aging_days or 0, cf)
            if line.invoice_date:
                sheet.write_datetime(row, 7, line.invoice_date, df)
            else:
                sheet.write(row, 7, "", df)
            sheet.write(row, 8, line.invoice_ref or "", cf)
            sheet.write_number(row, 9, line.invoice_amount or 0.0, af)
            sheet.write_number(row, 10, line.payment_amount or 0.0, af)
            if line.payment_date:
                sheet.write_datetime(row, 11, line.payment_date, df)
            else:
                sheet.write(row, 11, "", df)
            sheet.write_number(row, 12, line.due_amount or 0.0, af)
            sheet.write(row, 13, line.remarks or "", cf)
            row += 1

        sheet.write(row, 0, "", total_empty_format)
        sheet.write(row, 1, "Total", total_label_format)
        sheet.write_number(row, 2, sum(lines.mapped("contract_amount")), total_amount_format)
        for col in range(3, 9):
            sheet.write(row, col, "", total_empty_format)
        sheet.write_number(row, 9, sum(lines.mapped("invoice_amount")), total_amount_format)
        sheet.write_number(row, 10, sum(lines.mapped("payment_amount")), total_amount_format)
        sheet.write(row, 11, "", total_empty_format)
        sheet.write_number(row, 12, sum(lines.mapped("due_amount")), total_amount_format)
        sheet.write(row, 13, "", total_empty_format)

        bank_fmt_label = workbook.add_format({"bold": True, "font_color": "#1e3a5f"})
        bank_fmt_cell = workbook.add_format({"font_color": "#334155"})
        row += 2
        bank_lines = group._statement_bank_detail_lines()
        if bank_lines:
            sheet.merge_range(row, 0, row, len(headers) - 1, "Bank details — remittance", title_format)
            row += 1
            for block in bank_lines:
                if block.get("bank_name"):
                    sheet.write(row, 0, "Bank", bank_fmt_label)
                    sheet.write(row, 1, block["bank_name"], bank_fmt_cell)
                    row += 1
                if block.get("holder"):
                    sheet.write(row, 0, "Account name", bank_fmt_label)
                    sheet.write(row, 1, block["holder"], bank_fmt_cell)
                    row += 1
                if block.get("account"):
                    sheet.write(row, 0, "Account no.", bank_fmt_label)
                    sheet.write(row, 1, block["account"], bank_fmt_cell)
                    row += 1
                if block.get("iban"):
                    sheet.write(row, 0, "IBAN", bank_fmt_label)
                    sheet.write(row, 1, block["iban"], bank_fmt_cell)
                    row += 1
                if block.get("address"):
                    sheet.write(row, 0, "Bank address", bank_fmt_label)
                    sheet.write(row, 1, block["address"], bank_fmt_cell)
                    row += 1
                if block.get("branch"):
                    sheet.write(row, 0, "Branch", bank_fmt_label)
                    sheet.write(row, 1, block["branch"], bank_fmt_cell)
                    row += 1
                row += 1
        workbook.close()
