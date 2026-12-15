# -*- coding: utf-8 -*-
from odoo import api, models, _


class MailActivity(models.Model):
    _inherit = "mail.activity"

    @api.model
    def _erp_other_scopes_exclude_domain(self):
        """Activities whose scope is not VAT Filing or CT Filing."""
        return [
            ("erp_auto_generated", "!=", True),
            ("summary", "not ilike", "Contract renewal"),
            ("summary", "not ilike", "Auto Generated -%"),
            ("erp_vat_is_filing", "!=", True),
            ("erp_ct_is_filing", "!=", True),
            "|",
            ("erp_contract_scope_id", "=", False),
            "&",
            ("erp_contract_scope_id.name", "not ilike", "VAT Filing"),
            ("erp_contract_scope_id.name", "not ilike", "CT Filing"),
        ]

    @api.model
    def _erp_other_scopes_list_domain(self):
        start, end = self._erp_vat_focus_six_month_bounds()
        return [
            ("date_deadline", ">=", start),
            ("date_deadline", "<=", end),
        ] + self._erp_other_scopes_exclude_domain()

    @api.model
    def _erp_other_scopes_action_context(self):
        return {
            "search_default_other_scopes": 1,
            "search_default_focus_six_months": 1,
            "search_default_group_by_due_month": 1,
            "erp_other_scopes_six_month": 1,
        }

    @api.model
    def _search(self, args, offset=0, limit=None, order=None, count=False, access_rights_uid=None):
        args = list(args or [])
        if self.env.context.get("erp_other_scopes_six_month"):
            start, end = self._erp_vat_focus_six_month_bounds()
            args += [
                ("date_deadline", ">=", start),
                ("date_deadline", "<=", end),
            ]
        return super(MailActivity, self)._search(
            args,
            offset=offset,
            limit=limit,
            order=order,
            count=count,
            access_rights_uid=access_rights_uid,
        )

    @api.model
    def action_open_erp_other_scopes_activities(self):
        action = self.env.ref(
            "co_erp_tally.erp_service_other_scopes_activities_action"
        ).read()[0]
        action = self._erp_mail_activity_action_with_views(
            action,
            "co_erp_tally.erp_service_other_scopes_activities_tree_view",
        )
        action["domain"] = self._erp_other_scopes_list_domain()
        action["context"] = self._erp_other_scopes_action_context()
        return action
