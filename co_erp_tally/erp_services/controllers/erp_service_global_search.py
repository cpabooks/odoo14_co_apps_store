# -*- coding: utf-8 -*-
import re

from odoo import http
from odoo.http import request
from odoo.osv import expression

from ..models.erp_service_unified_shell_common import (
    CPABOOKS_GLOBAL_SEARCH_TYPE_ORDER,
    CPABOOKS_TOP_INVOICE,
    CPABOOKS_TOP_L1_CRM,
    CPABOOKS_TOP_L2_PROJECT,
    CPABOOKS_TOP_L3_TASK,
    CPABOOKS_TOP_L4_CONT_REGISTER,
    CPABOOKS_TOP_L5_CONT_ORDER,
    CPABOOKS_TOP_L6_ACTIVITY,
)


class ErpServiceGlobalSearch(http.Controller):

    @staticmethod
    def _search_tokens(keyword):
        return [token for token in re.split(r"\s+", (keyword or "").strip()) if len(token) >= 2]

    @classmethod
    def _label_matches_keyword(cls, label, keyword):
        """Keep only rows whose visible label contains every search token."""
        tokens = cls._search_tokens(keyword)
        if not tokens:
            return False
        haystack = (label or "").casefold()
        return all(token.casefold() in haystack for token in tokens)

    @classmethod
    def _record_label(cls, record):
        """Use name_get label — same text shown in the search dropdown."""
        if not record:
            return ""
        name_get = record.name_get()
        return name_get[0][1] if name_get else (record.display_name or "")

    @classmethod
    def _keyword_domain(cls, keyword, *fields):
        tokens = cls._search_tokens(keyword)
        if not tokens or not fields:
            return None
        domain = []
        for token in tokens:
            token_domain = expression.OR([[(field, "ilike", token)] for field in fields])
            domain = expression.AND([domain, token_domain]) if domain else token_domain
        return domain

    @classmethod
    def _search_model(cls, env, model_name, keyword, fields, type_label, per_model, results):
        if model_name not in env:
            return
        domain = cls._keyword_domain(keyword, *fields)
        if domain is None:
            return
        search_limit = max(per_model * 8, 24)
        records = env[model_name].search(
            domain,
            limit=search_limit,
            order="write_date desc, id desc",
        )
        added = 0
        for record in records:
            if added >= per_model:
                break
            label = cls._record_label(record)
            if not cls._label_matches_keyword(label, keyword):
                continue
            results.append({
                "model": record._name,
                "res_id": record.id,
                "label": label,
                "type": type_label,
            })
            added += 1

    @classmethod
    def _search_cpt_register(cls, env, keyword, per_model, results):
        """CPT: match only contract number or customer name (same as name_get label)."""
        if "erp.service.contract" not in env:
            return
        tokens = cls._search_tokens(keyword)
        if not tokens:
            return
        Contract = env["erp.service.contract"]
        Partner = env["res.partner"]

        domain = []
        for token in tokens:
            partner_ids = Partner.search([("name", "ilike", token)]).ids
            project_ids = env["project.project"].search([("name", "ilike", token)]).ids
            or_parts = [[("name", "ilike", token)]]
            if partner_ids:
                or_parts.append([("customer_id", "in", partner_ids)])
            if project_ids:
                or_parts.append([("source_project_id", "in", project_ids)])
                or_parts.append([("project_ids", "in", project_ids)])
            token_domain = expression.OR(or_parts) if len(or_parts) > 1 else or_parts[0]
            domain = expression.AND([domain, token_domain]) if domain else token_domain

        records = Contract.search(
            domain,
            limit=max(per_model * 8, 24),
            order="write_date desc, id desc",
        )
        added = 0
        for record in records:
            if added >= per_model:
                break
            label = cls._record_label(record)
            if not cls._label_matches_keyword(label, keyword):
                continue
            results.append({
                "model": record._name,
                "res_id": record.id,
                "label": label,
                "type": CPABOOKS_TOP_L4_CONT_REGISTER,
            })
            added += 1

    @classmethod
    def _search_invoices(cls, env, keyword, per_model, results):
        if "account.move" not in env:
            return
        domain = cls._keyword_domain(keyword, "name", "partner_id.name", "invoice_origin")
        if domain is None:
            return
        domain = expression.AND([domain, [("move_type", "in", ("out_invoice", "out_refund"))]])
        records = env["account.move"].search(
            domain,
            limit=max(per_model * 8, 24),
            order="write_date desc, id desc",
        )
        added = 0
        for record in records:
            if added >= per_model:
                break
            label = cls._record_label(record)
            if not cls._label_matches_keyword(label, keyword):
                continue
            results.append({
                "model": record._name,
                "res_id": record.id,
                "label": label,
                "type": CPABOOKS_TOP_INVOICE,
            })
            added += 1

    @classmethod
    def _search_activities(cls, env, keyword, per_model, results):
        if "mail.activity" not in env:
            return
        domain = cls._keyword_domain(keyword, "summary", "res_name", "user_id.name")
        if domain is None:
            return
        records = env["mail.activity"].search(
            domain,
            limit=max(per_model * 8, 24),
            order="date_deadline asc, id desc",
        )
        added = 0
        for record in records:
            if added >= per_model:
                break
            label = cls._record_label(record)
            if not cls._label_matches_keyword(label, keyword):
                continue
            results.append({
                "model": record._name,
                "res_id": record.id,
                "label": label,
                "type": CPABOOKS_TOP_L6_ACTIVITY,
            })
            added += 1

    @classmethod
    def _filter_results_by_label(cls, results, keyword):
        return [
            row for row in results
            if cls._label_matches_keyword(row.get("label"), keyword)
        ]

    @classmethod
    def _sort_results_by_level(cls, results):
        order = {label: index for index, label in enumerate(CPABOOKS_GLOBAL_SEARCH_TYPE_ORDER)}
        return sorted(
            results,
            key=lambda row: (order.get(row.get("type"), 99), row.get("label") or ""),
        )

    @http.route("/erp_services/global_search", type="json", auth="user")
    def global_search(self, keyword="", limit=20):
        keyword = (keyword or "").strip()
        if len(keyword) < 2:
            return {"results": [], "keyword": keyword, "tokens": []}

        env = request.env
        per_model = max(2, int(limit) // 6)
        results = []
        tokens = self._search_tokens(keyword)

        crm_fields = ["name", "partner_name", "partner_id.name"]
        if "enquiry_number" in env["crm.lead"]._fields:
            crm_fields.append("enquiry_number")

        self._search_model(env, "crm.lead", keyword, crm_fields, CPABOOKS_TOP_L1_CRM, per_model, results)
        self._search_model(
            env, "project.project", keyword, ("name", "partner_id.name"), CPABOOKS_TOP_L2_PROJECT, per_model, results
        )
        self._search_model(
            env,
            "project.task",
            keyword,
            ("name", "task_seq", "project_id.name"),
            CPABOOKS_TOP_L3_TASK,
            per_model,
            results,
        )
        self._search_cpt_register(env, keyword, per_model, results)
        self._search_model(
            env,
            "erp.service.contract.line",
            keyword,
            ("name", "contract_id.name", "partner_id.name", "project_id.name"),
            CPABOOKS_TOP_L5_CONT_ORDER,
            per_model,
            results,
        )
        self._search_activities(env, keyword, per_model, results)
        self._search_invoices(env, keyword, per_model, results)

        results = self._filter_results_by_label(results, keyword)
        results = self._sort_results_by_level(results)
        return {
            "results": results[: int(limit)],
            "keyword": keyword,
            "tokens": tokens,
        }

    # action_xmlid, menu_xmlid — open record in its native ERP Services menu context.
    GLOBAL_SEARCH_OPEN = {
        "crm.lead": (
            "co_erp_tally.erp_service_crm_pipeline_action",
            "co_erp_tally.erp_service_crm_pipeline_menu",
        ),
        "project.project": (
            "project.open_view_project_all",
            "co_erp_tally.erp_service_workspace_projects_all_menu",
        ),
        "project.task": (
            "project.action_view_all_task",
            "co_erp_tally.erp_service_tasks_menu",
        ),
        "erp.service.contract": (
            "co_erp_tally.erp_service_contract_register_action",
            "co_erp_tally.erp_service_cpt_register_menu",
        ),
        "erp.service.contract.line": (
            "co_erp_tally.erp_service_cpt_cont_order_action",
            "co_erp_tally.erp_service_cpt_cont_order_menu",
        ),
        "account.move": (
            "account.action_move_out_invoice_type",
            "co_erp_tally.erp_service_cpt_invoices_menu",
        ),
        "mail.activity": (
            "co_erp_tally.erp_service_activity_action",
            "co_erp_tally.erp_service_workspace_activity_all_menu",
        ),
        "erp.service.spt": (
            "co_erp_tally.erp_service_spt_register_action",
            "co_erp_tally.erp_service_spt_register_menu",
        ),
        "erp.service.spt.line": (
            "co_erp_tally.erp_service_spt_cont_order_action",
            "co_erp_tally.erp_service_spt_cont_order_menu",
        ),
    }

    @classmethod
    def _global_search_open_url(cls, env, model, res_id):
        record = env[model].browse(int(res_id)).exists()
        if not record:
            return False
        cfg = cls.GLOBAL_SEARCH_OPEN.get(model)
        if not cfg:
            return "/web#id=%s&model=%s&view_type=form" % (record.id, model)
        action_xmlid, menu_xmlid = cfg
        action = env.ref(action_xmlid, raise_if_not_found=False)
        menu = env.ref(menu_xmlid, raise_if_not_found=False)
        if not action:
            return "/web#id=%s&model=%s&view_type=form" % (record.id, model)
        parts = ["action=%s" % action.id, "model=%s" % model, "id=%s" % record.id, "view_type=form"]
        if menu:
            parts.insert(1, "menu_id=%s" % menu.id)
        return "/web#" + "&".join(parts)

    @http.route("/erp_services/global_search/open", type="json", auth="user")
    def global_search_open(self, model, res_id):
        env = request.env
        if not model or model not in env or not res_id:
            return False
        url = self._global_search_open_url(env, model, res_id)
        return {"url": url} if url else False
