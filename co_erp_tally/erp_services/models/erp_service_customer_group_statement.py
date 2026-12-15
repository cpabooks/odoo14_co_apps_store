# -*- coding: utf-8 -*-
"""Group-level contractual statements via Customer Group (replaces CPT Register - Group UX)."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

CPABOOKS_STATEMENT_TYPES = (
    "full",
    "due",
    "in_progress",
    "partner_customer",
    "partners_partner",
)


def _cpabooks_resolve_customer_group(record):
    """Resolve customer group from project / task / CPT when the related field is empty."""
    record.ensure_one()
    Contract = record.env["erp.service.contract"]
    group = getattr(record, "customer_group_id", False)
    if group:
        return group

    if record._name == "project.project":
        contracts = record._cpabooks_shell_cpt_contracts()
        groups = contracts.mapped("customer_group_id").filtered(lambda cat: cat)
        if groups:
            return groups[0]
        for task in record.task_ids:
            if task.customer_group_id:
                return task.customer_group_id
        partner = record.partner_id.commercial_partner_id or record.partner_id
        if partner:
            name = partner.name or partner.display_name
            return Contract._find_or_create_customer_group(name)

    elif record._name == "project.task":
        contract = record.service_contract_id
        if contract and contract.customer_group_id:
            return contract.customer_group_id
        partner = record.partner_id.commercial_partner_id or record.partner_id
        if partner:
            name = partner.name or partner.display_name
            return Contract._find_or_create_customer_group(name)

    elif record._name == "erp.service.contract":
        partner = record.customer_id.commercial_partner_id or record.customer_id
        if partner:
            name = partner.name or partner.display_name
            return Contract._find_or_create_customer_group(name)

    return record.env["res.partner.category"]


def _cpabooks_statement_group_host(record):
    record.ensure_one()
    category = _cpabooks_resolve_customer_group(record)
    if not category:
        raise UserError(_("Set Customer Group or Customer Partner first."))
    group = _cpabooks_statement_group_host_from_category(category)
    company = record.company_id or record.env.company
    if record._name == "project.project":
        contracts = record._cpabooks_shell_cpt_contracts()
        if contracts:
            contracts._sync_group_register_link()
    elif record._name == "erp.service.contract":
        record._sync_group_register_link()
    else:
        contracts = record.env["erp.service.contract"].search(
            [
                ("customer_group_id", "=", category.id),
                ("company_id", "=", company.id),
            ]
        )
        if contracts:
            contracts._sync_group_register_link()
    return group


def _cpabooks_statement_group_host_from_category(category):
    category.ensure_one()
    Group = category.env["erp.service.contract.group"]
    company = category.env.company
    group = Group.search(
        [("customer_group_id", "=", category.id), ("company_id", "=", company.id)],
        limit=1,
    )
    if not group:
        group = Group.create({"customer_group_id": category.id, "company_id": company.id})
    contracts = category.env["erp.service.contract"].search(
        [("customer_group_id", "=", category.id), ("company_id", "=", company.id)]
    )
    if contracts:
        contracts._sync_group_register_link()
    return group


def _cpabooks_statement_scope_for_record(record):
    record.ensure_one()
    if record._name != "project.project":
        return {}
    contracts = record._cpabooks_shell_cpt_contracts()
    partner = record.partner_id.commercial_partner_id or record.partner_id
    partners_partner_ids = []
    if "erp_partners_partner_id" in record.task_ids._fields:
        partners_partner_ids = record.task_ids.mapped("erp_partners_partner_id").ids
    return {
        "project_id": record.id,
        "contract_ids": contracts.ids,
        "partner_id": partner.id if partner else False,
        "partners_partner_ids": partners_partner_ids,
    }


def _cpabooks_statement_prepare_host(record):
    group = _cpabooks_statement_group_host(record)
    if record._name == "project.project":
        contracts = record._cpabooks_shell_cpt_contracts()
        billing_lines = contracts.mapped("billing_line_ids")
        scope = _cpabooks_statement_scope_for_record(record)
        group_ctx = dict(record.env.context, cpabooks_statement_scope=scope)
        group.with_context(group_ctx).action_reset_contractual_statement_direct(
            billing_lines=billing_lines or None,
        )
        return group.with_context(group_ctx)
    return group


def _cpabooks_statement_mixin_actions(host_getter):
    """Shared project/task/CPT/category actions: open form first, download from group form."""

    def _host(self):
        return host_getter(self)

    def _open_statement(self, statement_type):
        return _host(self).action_open_statement_form(statement_type)

    def action_cpabooks_print_full_statement(self):
        return _open_statement(self, "full")

    def action_cpabooks_print_due_statement(self):
        return _open_statement(self, "due")

    def action_cpabooks_print_in_progress_statement(self):
        return _open_statement(self, "in_progress")

    def action_cpabooks_print_partner_customer_statement(self):
        return _open_statement(self, "partner_customer")

    def action_cpabooks_print_partners_partner_statement(self):
        return _open_statement(self, "partners_partner")

    def action_cpabooks_export_full_statement_excel(self):
        return _open_statement(self, "full")

    def action_cpabooks_export_due_statement_excel(self):
        return _open_statement(self, "due")

    def action_cpabooks_export_in_progress_statement_excel(self):
        return _open_statement(self, "in_progress")

    def action_cpabooks_export_partner_customer_statement_excel(self):
        return _open_statement(self, "partner_customer")

    def action_cpabooks_export_partners_partner_statement_excel(self):
        return _open_statement(self, "partners_partner")

    def action_cpabooks_reset_contractual_statement(self):
        return _host(self).action_reset_contractual_statement()

    def action_cpabooks_create_group_invoice(self):
        return _host(self).action_open_statement_group_form()

    def action_cpabooks_open_group_invoices(self):
        return _host(self).action_open_statement_group_form()

    def action_cpabooks_open_statements(self):
        self.ensure_one()
        wiz = self.env["erp.service.statement.hub.wizard"].create({
            "source_model": self._name,
            "source_id": self.id,
        })
        wiz.action_load_lines()
        return {
            "type": "ir.actions.act_window",
            "name": _("STATEMENTS"),
            "res_model": "erp.service.statement.hub.wizard",
            "view_mode": "form",
            "res_id": wiz.id,
            "target": "new",
        }

    def action_cpabooks_statement_create_selected_invoices(self):
        return _host(self).action_statement_create_selected_invoices()

    def action_cpabooks_statement_register_selected_payments(self):
        return _host(self).action_statement_register_selected_payments()

    return {
        "action_cpabooks_print_full_statement": action_cpabooks_print_full_statement,
        "action_cpabooks_print_due_statement": action_cpabooks_print_due_statement,
        "action_cpabooks_print_in_progress_statement": action_cpabooks_print_in_progress_statement,
        "action_cpabooks_print_partner_customer_statement": action_cpabooks_print_partner_customer_statement,
        "action_cpabooks_print_partners_partner_statement": action_cpabooks_print_partners_partner_statement,
        "action_cpabooks_export_full_statement_excel": action_cpabooks_export_full_statement_excel,
        "action_cpabooks_export_due_statement_excel": action_cpabooks_export_due_statement_excel,
        "action_cpabooks_export_in_progress_statement_excel": action_cpabooks_export_in_progress_statement_excel,
        "action_cpabooks_export_partner_customer_statement_excel": action_cpabooks_export_partner_customer_statement_excel,
        "action_cpabooks_export_partners_partner_statement_excel": action_cpabooks_export_partners_partner_statement_excel,
        "action_cpabooks_reset_contractual_statement": action_cpabooks_reset_contractual_statement,
        "action_cpabooks_create_group_invoice": action_cpabooks_create_group_invoice,
        "action_cpabooks_open_group_invoices": action_cpabooks_open_group_invoices,
        "action_cpabooks_statement_create_selected_invoices": action_cpabooks_statement_create_selected_invoices,
        "action_cpabooks_statement_register_selected_payments": action_cpabooks_statement_register_selected_payments,
        "action_cpabooks_open_statements": action_cpabooks_open_statements,
    }


class ProjectProject(models.Model):
    _inherit = "project.project"

    cpabooks_has_statement_hub = fields.Boolean(
        compute="_compute_cpabooks_has_statement_hub",
        string="Has Statement Hub",
    )

    @api.depends(
        "partner_id",
        "customer_group_id",
        "service_contract_id",
        "task_ids",
        "task_ids.service_contract_id",
    )
    def _compute_cpabooks_has_statement_hub(self):
        for project in self:
            project.cpabooks_has_statement_hub = bool(
                project.partner_id
                or project.customer_group_id
                or project._cpabooks_shell_cpt_contracts()
            )

    locals().update(_cpabooks_statement_mixin_actions(_cpabooks_statement_prepare_host))


class ProjectTask(models.Model):
    _inherit = "project.task"

    locals().update(_cpabooks_statement_mixin_actions(_cpabooks_statement_group_host))


class ErpServiceContract(models.Model):
    _inherit = "erp.service.contract"

    locals().update(_cpabooks_statement_mixin_actions(_cpabooks_statement_group_host))


class ResPartnerCategory(models.Model):
    _inherit = "res.partner.category"

    locals().update(_cpabooks_statement_mixin_actions(_cpabooks_statement_group_host_from_category))
