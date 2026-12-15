# -*- coding: utf-8 -*-
from datetime import date

from odoo import fields, models
from odoo.osv import expression

from .erp_service_monthly_table_common import (
    MASTER_OPENING_INDEX,
    master_bucket_index,
    master_empty_amounts,
    master_empty_details,
)


class ErpServiceMonthlyBillingWizardMasterBuckets(models.TransientModel):
    _inherit = "erp.service.monthly.billing.wizard"

    def _uses_master_extended_buckets(self):
        return bool(self.env.context.get("erp_service_master_extended_buckets"))

    def _empty_months(self):
        if self._uses_master_extended_buckets():
            return master_empty_amounts()
        return super()._empty_months()

    def _empty_details(self):
        if self._uses_master_extended_buckets():
            return master_empty_details()
        return super()._empty_details()

    def _month_index(self, target_date, months):
        if self._uses_master_extended_buckets():
            return master_bucket_index(target_date, months, fields.Date.to_date)
        return super()._month_index(target_date, months)

    def _monthly_table_period_end(self, months):
        if self._uses_master_extended_buckets():
            return date(2099, 12, 31)
        return super()._monthly_table_period_end(months)

    def _master_widen_esd_invoice_domain(self, domain, months):
        return domain + [
            "|",
            "|",
            "|",
            ("esd_payment_date", "<", months[0]["start"]),
            ("esd_payment_date", ">", months[-1]["end"]),
            "&",
            ("esd_payment_date", "=", False),
            "|",
            ("invoice_date", "<", months[0]["start"]),
            ("invoice_date", ">", months[-1]["end"]),
        ]

    def _invoice_customer_domain_for_period(self):
        domain = super()._invoice_customer_domain_for_period()
        if not self._uses_master_extended_buckets():
            return domain
        return self._master_widen_esd_invoice_domain(domain, self._month_slots())

    def _vendor_invoice_domain_for_period(self):
        domain = super()._vendor_invoice_domain_for_period()
        if not self._uses_master_extended_buckets():
            return domain
        return self._master_widen_esd_invoice_domain(domain, self._month_slots())

    def _task_search_domain(self, months):
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        if not self._uses_master_extended_buckets():
            sub_dom = expression.OR([
                [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
                [("next_billing_date", ">=", date_start), ("next_billing_date", "<=", date_end)],
                [("date_deadline", ">=", date_start), ("date_deadline", "<=", date_end)],
            ])
        else:
            sub_dom = expression.OR([
                [("esd_payment_date", "<", date_start)],
                [("esd_payment_date", ">=", date_start)],
                [("next_billing_date", "<", date_start)],
                [("next_billing_date", ">=", date_start)],
                [("date_deadline", "<", date_start)],
                [("date_deadline", ">=", date_start)],
            ])
        return expression.AND([[("exclude_from_monthly_master", "=", False)], sub_dom])


class ErpServiceCrmMonthlyTargetWizardMasterBuckets(models.TransientModel):
    _inherit = "erp.service.crm.monthly.target.wizard"

    def _uses_master_extended_buckets(self):
        return bool(self.env.context.get("erp_service_master_extended_buckets"))

    def _empty_months(self):
        if self._uses_master_extended_buckets():
            return master_empty_amounts()
        return super()._empty_months()

    def _empty_details(self):
        if self._uses_master_extended_buckets():
            return master_empty_details()
        return super()._empty_details()

    def _month_index(self, target_date, months):
        if self._uses_master_extended_buckets():
            return master_bucket_index(target_date, months, fields.Date.to_date)
        return super()._month_index(target_date, months)

    def _crm_lead_search_domain(self, months):
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        exclude_domain = self.env["crm.lead"]._erp_service_monthly_report_domain()
        if not self._uses_master_extended_buckets():
            period_domain = expression.OR([
                [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
                [("date_closed", ">=", date_start), ("date_closed", "<=", date_end)],
                [("date_deadline", ">=", date_start), ("date_deadline", "<=", date_end)],
            ])
            return expression.AND([period_domain, exclude_domain])
        period_domain = expression.OR([
            [("esd_payment_date", "<", date_start)],
            [("esd_payment_date", ">=", date_start)],
            [("date_closed", "<", date_start)],
            [("date_closed", ">=", date_start)],
            [("date_deadline", "<", date_start)],
            [("date_deadline", ">=", date_start)],
        ])
        return expression.AND([period_domain, exclude_domain])


class ErpServiceQuotationMonthlySheetWizardMasterBuckets(models.TransientModel):
    _inherit = "erp.service.quotation.monthly.sheet.wizard"

    def _uses_master_extended_buckets(self):
        return bool(self.env.context.get("erp_service_master_extended_buckets"))

    def _empty_months(self):
        if self._uses_master_extended_buckets():
            return master_empty_amounts()
        return super()._empty_months()

    def _empty_details(self):
        if self._uses_master_extended_buckets():
            return master_empty_details()
        return super()._empty_details()

    def _month_index(self, target_date, months):
        if self._uses_master_extended_buckets():
            return master_bucket_index(target_date, months, fields.Date.to_date)
        return super()._month_index(target_date, months)

    def _quotation_month_index(self, bucket_date, months):
        if self._uses_master_extended_buckets():
            if not bucket_date:
                return MASTER_OPENING_INDEX
            month_index = self._month_index(bucket_date, months)
            return month_index if month_index is not False else MASTER_OPENING_INDEX
        return super()._quotation_month_index(bucket_date, months)

    def _contract_order_search_domain(self, months):
        date_start = months[0]["start"]
        date_end = months[-1]["end"]
        if not self._uses_master_extended_buckets():
            return expression.OR([
                [("esd_payment_date", ">=", date_start), ("esd_payment_date", "<=", date_end)],
                [
                    ("esd_payment_date", "=", False),
                    ("invoice_due_date", ">=", date_start),
                    ("invoice_due_date", "<=", date_end),
                ],
            ])
        return expression.OR([
            [("esd_payment_date", "<", date_start)],
            [("esd_payment_date", ">=", date_start)],
            [
                ("esd_payment_date", "=", False),
                ("invoice_due_date", "<", date_start),
            ],
            [
                ("esd_payment_date", "=", False),
                ("invoice_due_date", ">=", date_start),
            ],
        ])

    def _search_contract_orders(self, months):
        self.ensure_one()
        Line = self.env["erp.service.contract.line"].sudo()
        return Line.search(
            self._contract_order_search_domain(months),
            order="contract_scope, partner_id, invoice_due_date, id",
        )
