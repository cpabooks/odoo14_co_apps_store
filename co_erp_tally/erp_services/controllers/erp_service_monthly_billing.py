# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class ErpServiceMonthlyBilling(http.Controller):

    @http.route("/erp_services/monthly_billing/remove", type="http", auth="user")
    def remove_monthly_billing_row(self, wizard_id=False, contract_line_ids="", forecast_line_ids="", **kwargs):
        wizard = request.env["erp.service.monthly.billing.wizard"].browse(int(wizard_id or 0)).exists()
        if wizard:
            contract_ids = self._parse_ids(contract_line_ids)
            forecast_ids = self._parse_ids(forecast_line_ids)

            contract_lines = request.env["erp.service.contract.line"].browse(contract_ids).exists()
            contract_lines.filtered(lambda line: not line.invoice_id).unlink()

            forecast_lines = request.env["erp.service.forecast.line"].browse(forecast_ids).exists()
            forecast_lines.unlink()

        return request.redirect("/web#id=%s&model=erp.service.monthly.billing.wizard&view_type=form" % (wizard.id if wizard else ""))

    @staticmethod
    def _parse_ids(value):
        return [
            int(item)
            for item in (value or "").split(",")
            if item.strip().isdigit()
        ]
