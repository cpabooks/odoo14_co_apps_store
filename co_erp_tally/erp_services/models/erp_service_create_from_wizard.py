# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

from . import erp_service_unified_shell_common as _shell


class ErpServiceCreateFromWizard(models.TransientModel):
    _name = "erp.service.create.from.wizard"
    _description = "Create ERP document from previous record"

    target_type = fields.Selection(
        [
            ("crm", "CRM"),
            ("project", "Project"),
            ("task", "Task"),
            ("cpt_register", "Cont. Register"),
            ("cpt_cont_order", "Cont. Order"),
            ("spt_cont_order", "SPT Cont. Order"),
            ("invoice", "Invoice"),
            ("activity", "Activity"),
        ],
        string="Create",
        required=True,
        readonly=True,
    )
    source_document_id = fields.Reference(
        selection=[
            ("crm.lead", "CRM"),
            ("project.project", "Project"),
            ("project.task", "Task"),
            ("erp.service.contract", "Cont. Register"),
            ("erp.service.contract.line", "Cont. Order"),
            ("erp.service.spt", "SPT Register"),
            ("erp.service.spt.line", "SPT Cont. Order"),
            ("account.move", "Invoice"),
            ("mail.activity", "Activity"),
        ],
        string="Copy from previous document",
    )

    @api.model
    def _target_titles(self):
        return {
            "crm": _("L1 Create CRM"),
            "project": _("L2 Create Project"),
            "task": _("L3 Create Task"),
            "cpt_register": _("L1 CPT Cont. Regi (AMC)"),
            "cpt_cont_order": _("L2 CPT Cont. Order"),
            "spt_cont_order": _("Create SPT Cont. Order (SPO)"),
            "cpt_invoice": _("L3 CPT Invoice"),
            "cpt_payment": _("L4 CPT Receipt"),
            "invoice": _("Create Invoice"),
            "activity": _("L6 Create Activity"),
        }

    @api.model
    def _wizard_form_views(self):
        form_view = self.env.ref(
            "co_erp_tally.erp_service_create_from_wizard_form_view",
            raise_if_not_found=False,
        )
        return [(form_view.id, "form")] if form_view else [(False, "form")]

    @api.model
    def action_open_create_wizard(self, target_type, source_record=None):
        ctx = {"default_target_type": target_type}
        if source_record and source_record.exists():
            ctx.update({
                "default_source_document_id": "%s,%s" % (source_record._name, source_record.id),
                "cpabooks_shell_source_model": source_record._name,
                "cpabooks_shell_source_id": source_record.id,
            })
        titles = self._target_titles()
        return {
            "type": "ir.actions.act_window",
            "name": titles.get(target_type, _("Create")),
            "res_model": self._name,
            "view_mode": "form",
            "views": self._wizard_form_views(),
            "target": "new",
            "context": ctx,
        }

    def _resolve_source_record(self):
        self.ensure_one()
        if self.source_document_id:
            return self.source_document_id
        ctx = self.env.context
        model = ctx.get("cpabooks_shell_source_model")
        res_id = ctx.get("cpabooks_shell_source_id")
        if model and res_id:
            return self.env[model].browse(res_id).exists()
        active_model = ctx.get("active_model")
        active_id = ctx.get("active_id")
        if active_model and active_id:
            active = self.env[active_model].browse(active_id).exists()
            if active:
                return active
        if self.target_type == "crm":
            return self.env["crm.lead"]
        return self.env["project.project"]

    def _target_model_name(self):
        return {
            "crm": "crm.lead",
            "project": "project.project",
            "task": "project.task",
            "cpt_register": "erp.service.contract",
            "cpt_cont_order": "erp.service.contract.line",
            "spt_cont_order": "erp.service.spt.line",
            "invoice": "account.move",
            "activity": "mail.activity",
        }.get(self.target_type)

    def _filter_context_for_target(self, ctx):
        """Drop default_* keys that are not fields on the target model."""
        model_name = self._target_model_name()
        if not model_name or model_name not in self.env:
            return ctx
        target_fields = self.env[model_name]._fields
        # Activity create still needs CPT / ERP shell ids in context for autofill.
        activity_keep = set()
        if self.target_type == "activity":
            activity_keep = {
                "default_service_contract_id",
                "default_erp_customer_id",
                "default_erp_customer_group_id",
                "default_erp_contract_scope_id",
                "default_erp_task_id",
                "default_erp_project_id",
                "default_contract_scope_id",
                "default_customer_group_id",
                "default_partner_id",
                "default_customer_id",
                "default_task_id",
                "default_project_id",
                "default_summary",
                "default_company_id",
                "cpabooks_shell_source_model",
                "cpabooks_shell_source_id",
                "cpabooks_activity_summary_pending",
            }
        filtered = {}
        for key, val in (ctx or {}).items():
            if key.startswith("default_"):
                field_name = key[8:]
                if field_name not in target_fields and key not in activity_keep:
                    continue
            filtered[key] = val
        return filtered

    def _copy_same_type_fields(self, source):
        self.ensure_one()
        if not source or not source.exists():
            return {}
        target = self.target_type
        if target == "crm" and source._name == "crm.lead":
            vals = {
                "default_name": source.name,
                "default_type": source.type or "opportunity",
                "default_user_id": source.user_id.id if source.user_id else self.env.user.id,
            }
            if source.expected_revenue:
                vals["default_expected_revenue"] = source.expected_revenue
            if "erp_service_scope_id" in source._fields and source.erp_service_scope_id:
                vals["default_erp_service_scope_id"] = source.erp_service_scope_id.id
            if source.description:
                vals["default_description"] = source.description
            return vals
        if target == "crm" and source._name == "project.project":
            vals = {
                "default_name": source.name,
                "default_type": "opportunity",
                "default_user_id": source.user_id.id if source.user_id else self.env.user.id,
            }
            if source.partner_id:
                vals["default_partner_id"] = source.partner_id.id
            if "service_amount" in source._fields and source.service_amount:
                vals["default_expected_revenue"] = source.service_amount
            return vals
        if target == "project" and source._name == "project.project":
            vals = {
                "default_name": source.name,
                "default_user_id": source.user_id.id if source.user_id else self.env.user.id,
            }
            if source.partner_id:
                vals["default_partner_id"] = source.partner_id.id
            if "service_contract_id" in source._fields and source.service_contract_id:
                vals["default_service_contract_id"] = source.service_contract_id.id
            return vals
        if target == "task" and source._name == "project.task":
            vals = {
                "default_name": source.name,
                "default_user_id": source.user_id.id if source.user_id else self.env.user.id,
            }
            for src_field, dst_field in (
                ("service_amount", "default_service_amount"),
                ("amount", "default_amount"),
                ("period", "default_period"),
                ("date_deadline", "default_date_deadline"),
                ("date_start", "default_date_start"),
                ("remarks", "default_remarks"),
            ):
                if src_field in source._fields and source[src_field]:
                    vals[dst_field] = source[src_field]
            return vals
        if target == "task" and source._name == "project.project":
            return _shell._cpabooks_shell_contract_vals_to_defaults(
                _shell._cpabooks_shell_task_vals_from_project(source)
            )
        if target == "cpt_register" and source._name == "erp.service.contract":
            vals = {"default_name": source.name}
            for src_field, dst_field in (
                ("contract_amount", "default_contract_amount"),
                ("invoice_frequency", "default_invoice_frequency"),
                ("contract_initiated_date", "default_contract_initiated_date"),
                ("contract_start_date", "default_contract_start_date"),
                ("contract_expiry_date", "default_contract_expiry_date"),
                ("renewal_date", "default_renewal_date"),
            ):
                if src_field in source._fields and source[src_field]:
                    vals[dst_field] = source[src_field]
            return vals
        if target == "cpt_register" and source._name == "project.project":
            vals = {
                "default_cpabooks_shell_label": (source.display_name or source.name or "").strip(),
            }
            if hasattr(source, "_get_project_rollup_amounts"):
                amounts = source._get_project_rollup_amounts()
                amount = amounts.get("service_amount") or 0.0
                if amount:
                    vals["default_contract_amount"] = amount
                    vals["default_invoice_value"] = amount
            initiated = source._cpabooks_project_initiated_date() if hasattr(source, "_cpabooks_project_initiated_date") else False
            start = source._cpabooks_project_start_date() if hasattr(source, "_cpabooks_project_start_date") else initiated
            if initiated:
                vals["default_contract_initiated_date"] = initiated
            if start:
                vals["default_contract_start_date"] = start
            Contract = source.env["erp.service.contract"]
            task = source.env["project.task"]
            scope = source.env["erp.service.contract.scope"]
            if hasattr(_shell, "_cpabooks_shell_cpt_register_scope_from_project"):
                task, scope = _shell._cpabooks_shell_cpt_register_scope_from_project(source)
            if scope:
                vals["default_contract_scope_id"] = scope.id
            frequency = (
                Contract._map_task_invoice_frequency(task)
                if task
                else Contract._default_invoice_frequency_from_scope(scope)
            )
            if frequency:
                vals["default_invoice_frequency"] = frequency
            if start and frequency:
                vals["default_contract_expiry_date"] = Contract._get_contract_end_date(start, frequency, scope)
                vals["default_renewal_date"] = Contract._get_contract_renewal_date(start, frequency, scope)
            if source.user_id:
                vals["default_assigned_user_id"] = source.user_id.id
            return vals
        if target == "cpt_cont_order" and source._name == "project.task":
            contract = _shell._cpabooks_shell_resolve_task_contract(source)
            vals = {"default_name": source.name or _("Cont. Order")}
            if contract:
                vals["default_contract_id"] = contract.id
            amount = source.service_amount or getattr(source, "amount", 0.0) or 0.0
            if amount:
                vals["default_amount"] = amount
            elif contract:
                vals["default_amount"] = contract.invoice_value or contract.contract_amount or 0.0
            return vals
        if target == "cpt_cont_order" and source._name == "erp.service.contract.line":
            vals = {"default_contract_id": source.contract_id.id}
            for src_field, dst_field in (
                ("invoice_frequency", "default_invoice_frequency"),
                ("period_start", "default_period_start"),
                ("period_end", "default_period_end"),
                ("invoice_due_date", "default_invoice_due_date"),
                ("amount", "default_amount"),
            ):
                if src_field in source._fields and source[src_field]:
                    vals[dst_field] = source[src_field]
            return vals
        if target == "spt_cont_order" and source._name == "erp.service.spt.line":
            vals = {"default_spt_id": source.spt_id.id}
            for src_field, dst_field in (
                ("period_start", "default_period_start"),
                ("period_end", "default_period_end"),
                ("service_date", "default_service_date"),
                ("amount", "default_amount"),
            ):
                if src_field in source._fields and source[src_field]:
                    vals[dst_field] = source[src_field]
            return vals
        if target == "invoice" and source._name == "account.move":
            vals = {"default_move_type": "out_invoice"}
            if source.partner_id:
                vals["default_partner_id"] = source.partner_id.id
            if source.invoice_date:
                vals["default_invoice_date"] = source.invoice_date
            if source.invoice_origin:
                vals["default_invoice_origin"] = source.invoice_origin
            if "service_contract_id" in source._fields and source.service_contract_id:
                vals["default_service_contract_id"] = source.service_contract_id.id
            if "service_contract_line_id" in source._fields and source.service_contract_line_id:
                vals["default_service_contract_line_id"] = source.service_contract_line_id.id
            return vals
        if target == "activity" and source._name == "mail.activity":
            vals = {
                "default_summary": False,
                "cpabooks_activity_summary_pending": True,
                "default_user_id": source.user_id.id if source.user_id else self.env.user.id,
            }
            if source.date_deadline:
                vals["default_date_deadline"] = source.date_deadline
            if source.activity_type_id:
                vals["default_activity_type_id"] = source.activity_type_id.id
            if "note" in source._fields and source.note:
                vals["default_note"] = source.note
            return vals
        return {}

    def _context_for_target(self, source):
        self.ensure_one()
        if source and source.exists() and source._name != self._name:
            if self.target_type == "crm":
                ctx = _shell._cpabooks_shell_crm_create_defaults(source)
            elif self.target_type == "project":
                ctx = _shell._cpabooks_shell_project_create_defaults(source)
            elif self.target_type == "task":
                ctx = _shell._cpabooks_shell_task_create_defaults(source)
            elif self.target_type == "activity":
                ctx = _shell._cpabooks_shell_activity_create_defaults(source)
            elif self.target_type == "cpt_cont_order":
                ctx = _shell._cpabooks_shell_cont_order_create_defaults(source)
            elif self.target_type == "spt_cont_order":
                ctx = _shell._cpabooks_shell_spt_cont_order_create_defaults(source)
            elif self.target_type == "cpt_register":
                ctx = _shell._cpabooks_shell_cpt_register_create_defaults(source)
            elif self.target_type == "invoice":
                ctx = _shell._cpabooks_shell_invoice_create_defaults(source)
            else:
                ctx = _shell._cpabooks_shell_hierarchy_defaults(source)
            ctx.update(self._copy_same_type_fields(source))
            return self._filter_context_for_target(ctx)
        return {}

    def _build_create_context(self):
        self.ensure_one()
        ctx = self._context_for_target(self._resolve_source_record())
        ctx.setdefault("form_view_initial_mode", "edit")
        if self.target_type == "task":
            ctx.setdefault("skip_registration_documents", True)
        return self._filter_context_for_target(ctx)

    def _action_open_target(self, ctx):
        self.ensure_one()
        titles = self._target_titles()
        if self.target_type == "crm":
            erp_form = self.env.ref(
                "co_erp_tally.crm_lead_view_form_inherit_erp_service_cpt",
                raise_if_not_found=False,
            )
            views = [(erp_form.id, "form")] if erp_form else [(False, "form")]
            return {
                "type": "ir.actions.act_window",
                "name": titles["crm"],
                "res_model": "crm.lead",
                "view_mode": "form",
                "views": views,
                "target": "current",
                "context": ctx,
            }
        if self.target_type == "project":
            return {
                "type": "ir.actions.act_window",
                "name": titles["project"],
                "res_model": "project.project",
                "view_mode": "form",
                "views": [(False, "form")],
                "target": "current",
                "context": ctx,
            }
        if self.target_type == "task":
            source = self._resolve_source_record()
            action = _shell._cpabooks_shell_open_task_create_form(self.env, source)
            action["context"] = dict(action.get("context") or {}, **ctx)
            return action
        if self.target_type == "cpt_register":
            form_view = self.env.ref(
                "co_erp_tally.erp_service_contract_form_view",
                raise_if_not_found=False,
            )
            views = [(form_view.id, "form")] if form_view else [(False, "form")]
            return {
                "type": "ir.actions.act_window",
                "name": titles["cpt_register"],
                "res_model": "erp.service.contract",
                "view_mode": "form",
                "views": views,
                "target": "current",
                "context": ctx,
            }
        if self.target_type == "cpt_cont_order":
            form_view = self.env.ref(
                "co_erp_tally.erp_service_cpt_cont_order_form_view",
                raise_if_not_found=False,
            )
            views = [(form_view.id, "form")] if form_view else [(False, "form")]
            return {
                "type": "ir.actions.act_window",
                "name": titles["cpt_cont_order"],
                "res_model": "erp.service.contract.line",
                "view_mode": "form",
                "views": views,
                "target": "current",
                "context": ctx,
            }
        if self.target_type == "spt_cont_order":
            form_view = self.env.ref(
                "co_erp_tally.erp_service_spt_cont_order_form_view",
                raise_if_not_found=False,
            )
            views = [(form_view.id, "form")] if form_view else [(False, "form")]
            return {
                "type": "ir.actions.act_window",
                "name": titles["spt_cont_order"],
                "res_model": "erp.service.spt.line",
                "view_mode": "form",
                "views": views,
                "target": "current",
                "context": ctx,
            }
        if self.target_type == "invoice":
            invoice_form = self.env.ref("account.view_move_form", raise_if_not_found=False)
            views = [(invoice_form.id, "form")] if invoice_form else [(False, "form")]
            return {
                "type": "ir.actions.act_window",
                "name": titles["invoice"],
                "res_model": "account.move",
                "view_mode": "form",
                "views": views,
                "target": "current",
                "context": ctx,
            }
        if self.target_type == "activity":
            activity_form = self.env.ref(
                "co_erp_tally.mail_activity_view_form",
                raise_if_not_found=False,
            )
            views = [(activity_form.id, "form")] if activity_form else [(False, "form")]
            return {
                "type": "ir.actions.act_window",
                "name": titles["activity"],
                "res_model": "mail.activity",
                "view_mode": "form",
                "views": views,
                "target": "new",
                "context": ctx,
            }
        return {
            "type": "ir.actions.act_window",
            "name": titles.get(self.target_type, _("Create")),
            "res_model": self._name,
            "view_mode": "form",
            "views": self._wizard_form_views(),
            "target": "new",
        }

    def action_create_blank(self):
        self.ensure_one()
        ctx = self.env.context
        if self.target_type == "task" and ctx.get("active_model") == "project.project" and ctx.get("active_id"):
            project = self.env["project.project"].browse(ctx["active_id"]).exists()
            if project:
                return project.action_cpabooks_shell_create_task()
        ctx = self._context_for_target(self._resolve_source_record())
        ctx.setdefault("form_view_initial_mode", "edit")
        if self.target_type == "task":
            ctx.setdefault("skip_registration_documents", True)
        return self._action_open_target(ctx)

    def action_create_from_source(self):
        self.ensure_one()
        if not self.source_document_id:
            return self.action_create_blank()
        return self._action_open_target(self._build_create_context())
