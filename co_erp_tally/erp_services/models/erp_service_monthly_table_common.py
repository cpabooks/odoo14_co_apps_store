# -*- coding: utf-8 -*-
"""Shared helpers for monthly report tables (L1–L9)."""

import json
from datetime import date
from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.tools.safe_eval import safe_eval

AMOUNT_EPSILON = 0.005

# Window actions used so drill-down links keep Odoo breadcrumb navigation.
MONTHLY_TABLE_FORM_ACTION_XMLIDS = {
    "crm.lead": "crm.crm_lead_action_pipeline",
    "sale.order": "sale.action_quotations",
    "account.move": "account.action_move_out_invoice_type",
    "account.move.in": "account.action_move_in_invoice_type",
    "project.task": "project.action_view_task",
    "erp.service.contract": "co_erp_tally.erp_service_contract_action",
    "erp.service.contract.line": "co_erp_tally.erp_service_contract_line_action",
    "mail.activity": "co_erp_tally.mail_activity_all_action",
    "erp.service.spt.line": "co_erp_tally.erp_service_spt_cont_order_action",
    "erp.service.spt": "co_erp_tally.erp_service_spt_register_action",
}


def payment_plan_schedule_source(record):
    """Own payment-plan lines, or parent SPT register plan for service lines."""
    if not record:
        return record
    lines = getattr(record, "payment_plan_line_ids", None)
    if lines:
        return record
    if record._name == "erp.service.spt.line" and record.spt_id:
        parent_lines = getattr(record.spt_id, "payment_plan_line_ids", None)
        if parent_lines:
            return record.spt_id
    return record


def payment_plan_primary_date(record, fallback_date=None, fallback_amount=0.0):
    """Earliest ESD date with a non-zero amount from plan lines or header fallback."""
    if not record:
        return False
    plan_source = payment_plan_schedule_source(record)
    dates = []
    for bucket_date, amount in iter_esd_payment_plan_buckets(
        plan_source,
        fallback_amount=fallback_amount,
        fallback_date=fallback_date,
    ):
        if abs(float(amount or 0.0)) > AMOUNT_EPSILON:
            dates.append(fields.Date.to_date(bucket_date))
    return min(dates) if dates else False


def payment_plan_amount_on_date(record, target_date, fallback_amount=0.0, fallback_date=None):
    """Sum plan-line amounts that fall on target_date."""
    if not record or not target_date:
        return 0.0
    plan_source = payment_plan_schedule_source(record)
    target_date = fields.Date.to_date(target_date)
    has_plan = bool(getattr(plan_source, "payment_plan_line_ids", None))
    total = 0.0
    for bucket_date, amount in iter_esd_payment_plan_buckets(
        plan_source,
        fallback_amount=0.0 if has_plan else fallback_amount,
        fallback_date=None if has_plan else fallback_date,
    ):
        if fields.Date.to_date(bucket_date) == target_date:
            total += float(amount or 0.0)
    if has_plan:
        return total
    if abs(total) > AMOUNT_EPSILON:
        return total
    header_date = getattr(plan_source, "esd_payment_date", None)
    if header_date and fields.Date.to_date(header_date) == target_date:
        header_amount = getattr(plan_source, "esd_amount", None)
        if header_amount not in (None, False) and abs(float(header_amount)) > AMOUNT_EPSILON:
            return float(header_amount)
    return float(fallback_amount or 0.0) if abs(float(fallback_amount or 0.0)) > AMOUNT_EPSILON else 0.0


def iter_esd_payment_plan_buckets(record, fallback_amount=0.0, fallback_date=None):
    """Yield (date, amount) pairs from payment-plan lines, or one header fallback."""
    if not record:
        return
    lines = getattr(record, "payment_plan_line_ids", None)
    if lines:
        for line in lines.sorted(key=lambda l: (l.sequence, l.id)):
            amount = float(line.esd_amount or 0.0)
            if line.esd_payment_date and abs(amount) > AMOUNT_EPSILON:
                yield line.esd_payment_date, amount
        if lines:
            return
    payment_date = fallback_date
    if payment_date is None:
        payment_date = getattr(record, "esd_payment_date", None)
    amount = esd_billing_amount(record, fallback_amount, include_payment_plan=False)
    if payment_date and abs(amount) > AMOUNT_EPSILON:
        yield payment_date, amount


def esd_billing_amount(record, fallback=0.0, include_payment_plan=True):
    """Prefer Cont. Amount on tasks, else payment-plan / ESD, else fallback.

    project.task Cont. Amount (service_amount) is the billing source of truth.
    Stale esd_amount (often old CRM totals) must not override Cont in L1/monthly tables.
    """
    if not record:
        return float(fallback or 0.0)
    if getattr(record, "_name", None) == "project.task":
        cont = float(
            getattr(record, "service_amount", None)
            or getattr(record, "amount", None)
            or 0.0
        )
        if abs(cont) > AMOUNT_EPSILON:
            return cont
    if include_payment_plan:
        lines = getattr(record, "payment_plan_line_ids", None)
        if lines:
            total = sum(float(line.esd_amount or 0.0) for line in lines)
            if abs(total) > AMOUNT_EPSILON:
                return total
    esd_amount = getattr(record, "esd_amount", None)
    if esd_amount not in (None, False) and abs(float(esd_amount)) > AMOUNT_EPSILON:
        return float(esd_amount)
    if callable(fallback):
        return float(fallback() or 0.0)
    return float(fallback or 0.0)


def monthly_table_form_url(env, record, master_wizard_id=None):
    """Build a /web# URL that opens the record form with a menu action (breadcrumbs)."""
    if not record:
        return "#"
    model = record._name
    xmlid = MONTHLY_TABLE_FORM_ACTION_XMLIDS.get(model)
    if model == "account.move":
        xmlid = (
            MONTHLY_TABLE_FORM_ACTION_XMLIDS["account.move.in"]
            if record.move_type in ("in_invoice", "in_refund")
            else MONTHLY_TABLE_FORM_ACTION_XMLIDS["account.move"]
        )
    action_id = False
    if xmlid:
        action = env.ref(xmlid, raise_if_not_found=False)
        if action:
            action_id = action.id
    wizard_id = master_wizard_id or env.context.get("erp_service_master_wizard_id")
    ctx_param = ""
    if wizard_id:
        ctx_param = "&context=" + quote(
            json.dumps({"erp_service_master_wizard_id": int(wizard_id)})
        )
    if action_id:
        return "/web#action=%s&model=%s&id=%s&view_type=form%s" % (
            action_id, model, record.id, ctx_param,
        )
    return "/web#id=%s&model=%s&view_type=form%s" % (record.id, model, ctx_param)


def monthly_table_action_context(env, action_vals):
    """Normalize action dict context (string or dict) for programmatic opens."""
    ctx = action_vals.get("context") or {}
    if isinstance(ctx, str):
        ctx = safe_eval(ctx) or {}
    return dict(ctx)

# L1 master: opening + 12 months + calendar 2027 (after window) + future years
MASTER_COLUMN_COUNT = 15
MASTER_OPENING_INDEX = 0
MASTER_MONTH_OFFSET = 1
MASTER_Y2027_INDEX = 13
MASTER_FUTURE_INDEX = 14
MASTER_FUTURE_START = date(2028, 1, 1)


def master_empty_amounts():
    return [0.0 for _index in range(MASTER_COLUMN_COUNT)]


def master_empty_details():
    return [[] for _index in range(MASTER_COLUMN_COUNT)]


def master_bucket_index(target_date, months, to_date):
    """Map a bucket date to L1 master column index (0..14) or False."""
    target_date = to_date(target_date) if target_date else False
    if not target_date:
        return False
    if target_date < months[0]["start"]:
        return MASTER_OPENING_INDEX
    for index, month in enumerate(months):
        if month["start"] <= target_date <= month["end"]:
            return MASTER_MONTH_OFFSET + index
    if target_date > months[-1]["end"]:
        if target_date.year == 2027:
            return MASTER_Y2027_INDEX
        if target_date.year > 2027 or target_date >= MASTER_FUTURE_START:
            return MASTER_FUTURE_INDEX
        return MASTER_FUTURE_INDEX
    return False


def row_total(row):
    return sum(row.get("months") or [])


def format_master_table_amount(amount):
    """Blank for zero; comma grouping; rounded to nearest integer (no decimals)."""
    if amount in (None, False):
        return ""
    value = float(amount)
    rounded = round(value)
    if abs(rounded) == 0:
        return ""
    return "{:,.0f}".format(rounded)


def row_has_amount(row):
    if abs(row_total(row)) > AMOUNT_EPSILON:
        return True
    for month_details in row.get("details") or []:
        if not isinstance(month_details, list):
            continue
        for detail in month_details:
            if abs((detail or {}).get("amount") or 0.0) > AMOUNT_EPSILON:
                return True
    return False


def filter_zero_rows(rows):
    return [row for row in (rows or []) if row_has_amount(row)]
