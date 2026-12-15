# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class ErpProcessflowDocumentMixin(models.AbstractModel):
    """Quotation processflow table on invoice and CRM."""

    _name = "erp.processflow.document.mixin"
    _description = "Processflow Table"

    erp_processflow_html = fields.Html(
        string="Processflow Table",
        compute="_compute_erp_processflow_html",
        sanitize=False,
    )

    def _erp_pf_sale_order(self):
        self.ensure_one()
        return self.env["sale.order"]

    def _erp_pf_anchor_context(self):
        self.ensure_one()
        return {"erp_pf_anchor": True}

    def _build_erp_processflow_html(self):
        self.ensure_one()
        order = self._erp_pf_sale_order()
        if order:
            return order._build_erp_processflow_html()
        anchor = self.env["sale.order"].new({})
        return anchor.with_context(**self._erp_pf_anchor_context())._build_erp_processflow_html()

    def _compute_erp_processflow_html(self):
        for record in self:
            record.erp_processflow_html = record._build_erp_processflow_html()

    def action_erp_open_processflow_wizard(self):
        self.ensure_one()
        vals = {"step_key": "crm"}
        order = self._erp_pf_sale_order()
        if order:
            vals["sale_order_id"] = order.id
        ctx = self._erp_pf_anchor_context()
        lead = ctx.get("erp_pf_crm")
        task = ctx.get("erp_pf_task")
        if self._name == "crm.lead":
            lead = self
        if lead:
            vals["crm_lead_id"] = lead.id
        if task:
            vals["task_id"] = task.id
        wizard = self.env["erp.sale.processflow.wizard"].create(vals)
        wizard._refresh_step_state()
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise Pending Steps"),
            "res_model": "erp.sale.processflow.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }


class AccountMoveProcessflow(models.Model):
    _name = "account.move"
    _inherit = ["account.move", "erp.processflow.document.mixin"]

    def _erp_pf_sale_order(self):
        self.ensure_one()
        Sale = self.env["sale.order"]
        lines = self.invoice_line_ids
        if lines and "sale_line_ids" in lines._fields:
            orders = lines.mapped("sale_line_ids.order_id")
            if orders:
                return orders.sorted(key=lambda order: order.id)[-1]
        origin = (self.invoice_origin or "").strip()
        if origin:
            order = Sale.search([("name", "=", origin)], order="id desc", limit=1)
            if order:
                return order
        if self.ref:
            order = Sale.search([("name", "=", self.ref)], order="id desc", limit=1)
            if order:
                return order
        return Sale

    def _erp_pf_anchor_context(self):
        self.ensure_one()
        ctx = {"erp_pf_anchor": True, "erp_pf_invoices": self}
        order = self._erp_pf_sale_order()
        if order:
            return ctx
        return ctx

    @api.depends("name", "invoice_origin", "partner_id", "amount_total", "payment_state", "state", "move_type")
    def _compute_erp_processflow_html(self):
        return super()._compute_erp_processflow_html()


class CrmLeadProcessflow(models.Model):
    _name = "crm.lead"
    _inherit = ["crm.lead", "erp.processflow.document.mixin"]

    def _erp_pf_sale_order(self):
        self.ensure_one()
        if "order_ids" in self._fields and self.order_ids:
            return self.order_ids.sorted(key=lambda order: order.id)[-1]
        return self.env["sale.order"].search(
            [("opportunity_id", "=", self.id)], order="id desc", limit=1
        )

    def _erp_pf_anchor_context(self):
        self.ensure_one()
        ctx = {"erp_pf_anchor": True, "erp_pf_crm": self}
        Project = self.env["project.project"].with_context(active_test=False)
        project = Project.search([("crm_lead_id", "=", self.id)], order="id desc", limit=1)
        if project:
            ctx["erp_pf_project"] = project
        Task = self.env["project.task"].with_context(active_test=False)
        task = Task.browse()
        if "crm_lead_id" in Task._fields:
            task = Task.search([("crm_lead_id", "=", self.id)], order="id desc", limit=1)
        if not task and "crm_id" in Task._fields:
            task = Task.search([("crm_id", "=", self.id)], order="id desc", limit=1)
        if task:
            ctx["erp_pf_task"] = task
        return ctx

    @api.depends("name", "partner_id", "expected_revenue")
    def _compute_erp_processflow_html(self):
        return super()._compute_erp_processflow_html()


class ErpServiceContractLineProcessflow(models.Model):
    """Cont. Order form: the same Processflow Table, anchored on this order's project, task, CPT and invoice."""

    _name = "erp.service.contract.line"
    _inherit = ["erp.service.contract.line", "erp.processflow.document.mixin"]

    def _erp_pf_line_task(self):
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False)
        contract = self.contract_id
        if contract and "task_ids" in contract._fields and contract.task_ids:
            return contract.task_ids.sorted(key=lambda task: task.id)[-1]
        if contract and "service_contract_id" in Task._fields:
            task = Task.search([("service_contract_id", "=", contract.id)], order="id desc", limit=1)
            if task:
                return task
        if self.project_id:
            return Task.search([("project_id", "=", self.project_id.id)], order="id desc", limit=1)
        return Task.browse()

    def _erp_pf_sale_order(self):
        self.ensure_one()
        contract = self.contract_id
        if contract and "cpabooks_sale_order_id" in contract._fields and contract.cpabooks_sale_order_id:
            return contract.cpabooks_sale_order_id
        return self.env["sale.order"]

    def _erp_pf_anchor_context(self):
        self.ensure_one()
        ctx = {"erp_pf_anchor": True}
        task = self._erp_pf_line_task()
        project = self.project_id or (task.project_id if task else False)
        if project:
            ctx["erp_pf_project"] = project
        if task:
            ctx["erp_pf_task"] = task
            ctx["erp_pf_task_id"] = task.id
        if self.contract_id:
            ctx["erp_pf_contract_id"] = self.contract_id.id
        if self.invoice_id:
            ctx["erp_pf_invoices"] = self.invoice_id
        return ctx

    def _build_erp_processflow_html(self):
        self.ensure_one()
        anchor = self.env["sale.order"].new({})
        order = self._erp_pf_sale_order()
        ctx = self._erp_pf_anchor_context()
        if order:
            return order.with_context(**ctx)._build_erp_processflow_html()
        return anchor.with_context(**ctx)._build_erp_processflow_html()

    @api.depends("contract_id", "project_id", "invoice_id", "invoice_status", "amount", "invoice_due_date")
    def _compute_erp_processflow_html(self):
        for line in self:
            if not line.id or isinstance(line.id, models.NewId):
                line.erp_processflow_html = False
                continue
            line.erp_processflow_html = line._build_erp_processflow_html()
