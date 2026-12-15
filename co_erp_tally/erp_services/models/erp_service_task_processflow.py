# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape
from odoo.tools.misc import formatLang


class ProjectTaskProcessflow(models.Model):
    _inherit = "project.task"

    erp_processflow_html = fields.Html(
        string="Processflow Table",
        compute="_compute_erp_processflow_html",
        sanitize=False,
    )

    erp_task_crm_id = fields.Many2one(
        "crm.lead",
        string="CRM",
        compute="_compute_erp_task_crm_id",
        inverse="_inverse_erp_task_crm_id",
    )

    @api.depends("crm_id", "project_id.crm_id")
    def _compute_erp_task_crm_id(self):
        for task in self:
            lead = task.crm_id
            project = task.project_id
            if not lead and project:
                if "crm_lead_id" in project._fields:
                    lead = project.crm_lead_id
                if not lead and "crm_id" in project._fields:
                    lead = project.crm_id
            task.erp_task_crm_id = lead

    def _inverse_erp_task_crm_id(self):
        for task in self:
            if task.crm_id != task.erp_task_crm_id:
                task.crm_id = task.erp_task_crm_id

    def _erp_is_one_time_job(self):
        """True when the job is one-time (one Cont. Order, no repeat schedule)."""
        self.ensure_one()
        freq = (self.cpabooks_shell_invoice_frequency or "").strip().lower().replace("-", "_")
        if freq in ("one_time", "onetime", "once"):
            return True
        period = (self.period or "").strip().lower().replace("-", "_")
        if period in ("once", "one_time", "onetime"):
            return True
        scope = self.contract_scope_id
        if not scope and "cpabooks_shell_scope_id" in self._fields:
            scope = self.cpabooks_shell_scope_id
        if scope:
            sf = (scope.default_invoice_frequency or "").strip().lower()
            if sf in ("one_time", "onetime", "once"):
                return True
            sp = (scope.default_task_period or "").strip().lower()
            if sp in ("once", "one_time", "onetime"):
                return True
        contract = self.service_contract_id
        if not contract and "linked_cpt_ids" in self._fields:
            contract = self.linked_cpt_ids[:1]
        if contract and (contract.invoice_frequency or "").strip().lower() in ("one_time", "onetime", "once"):
            return True
        return False

    def _erp_pf_money(self, amount):
        self.ensure_one()
        if amount in (None, False):
            return "—"
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return "—"
        if not amount:
            return "—"
        currency = self.currency_id or self.env.company.currency_id
        return formatLang(self.env, amount, currency_obj=currency)

    def _erp_pf_crm(self):
        self.ensure_one()
        lead = False
        if "crm_id" in self._fields:
            lead = self.crm_id
        if not lead and "crm_lead_id" in self._fields:
            lead = self.crm_lead_id
        if not lead and self.project_id and "crm_lead_id" in self.project_id._fields:
            lead = self.project_id.crm_lead_id
        return lead

    def _erp_pf_contract(self):
        self.ensure_one()
        if self.service_contract_id:
            return self.service_contract_id
        if "linked_cpt_ids" in self._fields and self.linked_cpt_ids:
            return self.linked_cpt_ids[:1]
        Contract = self.env["erp.service.contract"]
        lead = self._erp_pf_crm()
        if lead:
            found = Contract.search([("crm_lead_id", "=", lead.id)], order="id desc", limit=1)
            if found:
                return found
        project = self.project_id
        if project:
            found = Contract.search([
                "|",
                ("source_project_id", "=", project.id),
                ("project_ids", "in", project.id),
            ], order="id desc", limit=1)
            if found:
                return found
        return Contract.browse()

    def _erp_pf_cont_order(self):
        self.ensure_one()
        contract = self._erp_pf_contract()
        if not contract:
            return self.env["erp.service.contract.line"]
        return contract.billing_line_ids[:1]

    def _erp_pf_activities(self):
        self.ensure_one()
        if "all_activity_ids" in self._fields:
            return self.all_activity_ids
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "project.task"),
            ("res_id", "=", self.id),
        ])

    def _erp_pf_open_activity(self):
        return self._erp_pf_activities().filtered(
            lambda a: (getattr(a, "state", "") or "") not in ("done", "cancel")
        )

    def _erp_pf_status_pill(self, key, label):
        return (
            '<span class="o_erp_pf_pill o_erp_pf_pill_%s">%s</span>'
            % (html_escape(key), html_escape(label))
        )

    def _erp_pf_link(self, model, res_id, label):
        if not res_id:
            return html_escape(label or "—")
        href = "/web#id=%s&model=%s&view_type=form" % (int(res_id), model)
        return '<a href="%s">%s</a>' % (html_escape(href), html_escape(label or "—"))

    def _erp_pf_action(self, action_key, label):
        return (
            '<a href="#" class="o_erp_pf_action" data-task-id="%s" data-action="%s">%s</a>'
            % (self.id, html_escape(action_key), html_escape(label))
        )

    def _erp_pf_rows(self):
        self.ensure_one()
        one_time = self._erp_is_one_time_job()
        lead = self._erp_pf_crm()
        partner = self.partner_id or (self.project_id.partner_id if self.project_id else False)
        project = self.project_id
        contract = self._erp_pf_contract()
        order = self._erp_pf_cont_order()
        activities = self._erp_pf_activities()
        open_acts = self._erp_pf_open_activity()
        done_acts = activities.filtered(lambda a: (getattr(a, "state", "") or "") == "done")
        primary = open_acts[:1] or activities[:1]
        assignee = primary.user_id if primary else False
        task_amt = self.service_amount or getattr(self, "amount", 0.0) or 0.0
        plan_amt = task_amt
        if contract:
            plan_amt = contract.contract_amount or plan_amt
        if order:
            plan_amt = order.amount or getattr(order, "amount_total", 0.0) or plan_amt

        rows = []

        if lead:
            rows.append({
                "sr": "01", "step": "L1 CRM",
                "ref": self._erp_pf_link("crm.lead", lead.id, lead.display_name),
                "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("linked", "Linked"),
                "action": self._erp_pf_link("crm.lead", lead.id, "View CRM"),
                "flags": {"ok": True},
            })
        else:
            rows.append({
                "sr": "01", "step": "L1 CRM", "ref": "—", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("missing", "Missing"),
                "action": self._erp_pf_action("create_crm", "Create CRM / Link Existing"),
                "flags": {"missing": True},
            })

        if partner:
            rows.append({
                "sr": "02", "step": "Customer",
                "ref": self._erp_pf_link("res.partner", partner.id, partner.display_name),
                "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("linked", "Linked"),
                "action": self._erp_pf_link("res.partner", partner.id, "View Customer"),
                "flags": {"ok": True},
            })
        else:
            rows.append({
                "sr": "02", "step": "Customer", "ref": "—", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("missing", "Missing"),
                "action": self._erp_pf_action("link_customer", "Set Customer"),
                "flags": {"missing": True},
            })

        if project:
            rows.append({
                "sr": "03", "step": "L2 Project",
                "ref": self._erp_pf_link("project.project", project.id, project.display_name),
                "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("linked", "Linked"),
                "action": self._erp_pf_link("project.project", project.id, "View Project"),
                "flags": {"ok": True},
            })
        else:
            rows.append({
                "sr": "03", "step": "L2 Project", "ref": "—", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("missing", "Missing"),
                "action": self._erp_pf_action("create_project", "Create Project"),
                "flags": {"missing": True},
            })

        rows.append({
            "sr": "04", "step": "L3 Task",
            "ref": self._erp_pf_link("project.task", self.id, self.display_name),
            "amount": "—",
            "plan": self._erp_pf_money(task_amt),
            "status": self._erp_pf_status_pill("created", "Created"),
            "action": self._erp_pf_link("project.task", self.id, "View Task Plan"),
            "flags": {"ok": True},
        })

        if one_time and not contract:
            rows.append({
                "sr": "05", "step": "L4 CPT Register",
                "ref": "—", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("na", "N/A"),
                "action": "Not required — one-time job",
                "flags": {"na": True},
            })
        elif contract:
            cpt_amt = contract.contract_amount or 0.0
            mismatch = abs((cpt_amt or 0.0) - (task_amt or 0.0)) > 0.009 and task_amt and cpt_amt
            rows.append({
                "sr": "05", "step": "L4 CPT Register",
                "ref": self._erp_pf_link("erp.service.contract", contract.id, contract.display_name),
                "amount": self._erp_pf_money(cpt_amt),
                "plan": self._erp_pf_money(plan_amt),
                "status": self._erp_pf_status_pill("review" if mismatch else "linked", "Review" if mismatch else "Linked"),
                "action": self._erp_pf_link(
                    "erp.service.contract", contract.id,
                    "Check Duplicate Plan" if mismatch else "View CPT",
                ),
                "flags": {"review": bool(mismatch), "ok": not mismatch},
            })
        else:
            rows.append({
                "sr": "05", "step": "L4 CPT Register", "ref": "—", "amount": "—",
                "plan": self._erp_pf_money(plan_amt),
                "status": self._erp_pf_status_pill("missing", "Missing"),
                "action": self._erp_pf_action("create_cpt", "Create CPT"),
                "flags": {"missing": True},
            })

        if order:
            o_amt = order.amount or getattr(order, "amount_total", 0.0) or 0.0
            cpt_amt = (contract.contract_amount or 0.0) if contract else 0.0
            mismatch = abs((o_amt or 0.0) - (cpt_amt or task_amt or 0.0)) > 0.009 and o_amt
            rows.append({
                "sr": "06", "step": "L5 Cont. Order",
                "ref": self._erp_pf_link("erp.service.contract.line", order.id, order.display_name),
                "amount": self._erp_pf_money(o_amt),
                "plan": self._erp_pf_money(plan_amt),
                "status": self._erp_pf_status_pill("review" if mismatch else "linked", "Review" if mismatch else "Linked"),
                "action": self._erp_pf_link(
                    "erp.service.contract.line", order.id,
                    "Link / Reconcile Plan" if mismatch else "View Cont. Order",
                ),
                "flags": {"review": bool(mismatch), "ok": not mismatch},
            })
        else:
            rows.append({
                "sr": "06", "step": "L5 Cont. Order", "ref": "—", "amount": "—",
                "plan": self._erp_pf_money(plan_amt),
                "status": self._erp_pf_status_pill("missing", "Missing"),
                "action": self._erp_pf_action("create_cont_order", "Create Cont. Order"),
                "flags": {"missing": True},
            })

        status = (self.erp_task_status or "") if "erp_task_status" in self._fields else ""
        stage_name = (self.stage_id.name or "") if self.stage_id else ""
        in_prog = status == "in_progress" or "progress" in stage_name.lower() or bool(open_acts)
        if status == "done" or "done" in stage_name.lower():
            rows.append({
                "sr": "07", "step": "In Progress", "ref": "Completed", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("linked", "Done"),
                "action": "—",
                "flags": {"ok": True},
            })
        elif in_prog:
            rows.append({
                "sr": "07", "step": "In Progress", "ref": "In Progress", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("created", "In Progress"),
                "action": "Work ongoing",
                "flags": {"ok": True},
            })
        else:
            rows.append({
                "sr": "07", "step": "In Progress", "ref": "Not Started", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("pending", "Pending"),
                "action": "Start Work",
                "flags": {"pending": True},
            })

        checked = self.erp_checked_by_id if "erp_checked_by_id" in self._fields else False
        approved = self.erp_approved_by_id if "erp_approved_by_id" in self._fields else False
        if done_acts and (checked or approved or status == "done"):
            who = (approved or checked).display_name if (approved or checked) else "Submitted"
            rows.append({
                "sr": "08", "step": "Check / Approve", "ref": html_escape(who),
                "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("linked", "Done"),
                "action": "—",
                "flags": {"ok": True},
            })
        elif activities and not open_acts and done_acts:
            rows.append({
                "sr": "08", "step": "Check / Approve", "ref": "Awaiting check",
                "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("review", "Review"),
                "action": "Check / Approve delivery",
                "flags": {"review": True},
            })
        else:
            rows.append({
                "sr": "08", "step": "Check / Approve", "ref": "Not Submitted",
                "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("pending", "Pending"),
                "action": "Await Delivery",
                "flags": {"pending": True},
            })

        if status == "done" or "done" in stage_name.lower():
            rows.append({
                "sr": "09", "step": "Done", "ref": "Completed", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("linked", "Done"),
                "action": "—",
                "flags": {"ok": True},
            })
        else:
            rows.append({
                "sr": "09", "step": "Done", "ref": "Not Completed", "amount": "—", "plan": "—",
                "status": self._erp_pf_status_pill("pending", "Pending"),
                "action": "Await Approval",
                "flags": {"pending": True},
            })

        return rows

    def _erp_pf_ai_analysis(self, rows):
        self.ensure_one()
        missing = [r["step"] for r in rows if r.get("flags", {}).get("missing")]
        review = [r["step"] for r in rows if r.get("flags", {}).get("review")]
        pending = [r["step"] for r in rows if r.get("flags", {}).get("pending")]
        parts = []
        if missing:
            parts.append("<strong>Missing:</strong> %s." % html_escape(", ".join(missing)))
        if review:
            parts.append("<strong>To correct:</strong> %s." % html_escape(", ".join(review)))
        if pending:
            parts.append("<strong>Pending:</strong> %s." % html_escape(", ".join(pending)))
        if not parts:
            parts.append("All processflow steps look complete for this task.")
        else:
            nxt = (missing or review or pending or [None])[0]
            if nxt:
                parts.append("<strong>Next action:</strong> resolve <em>%s</em>." % html_escape(nxt))
        if self._erp_is_one_time_job():
            parts.append("One-time job: one Cont. Order is created.")
        return (
            '<div class="o_erp_pf_ai">'
            '<div class="o_erp_pf_ai_title">AI analysis</div>'
            '<div class="o_erp_pf_ai_body">%s</div></div>'
            % " ".join(parts)
        )

    def _erp_pf_sale_order(self):
        """Quotation that owns this task's processflow chain."""
        self.ensure_one()
        Sale = self.env["sale.order"]
        if "cpabooks_sale_order_id" in self._fields and self.cpabooks_sale_order_id:
            return self.cpabooks_sale_order_id
        project = self.project_id
        if project and "cpabooks_sale_order_id" in project._fields and project.cpabooks_sale_order_id:
            return project.cpabooks_sale_order_id
        if project:
            order = Sale.search([("project_id", "=", project.id)], order="id desc", limit=1)
            if order:
                return order
        lead = self._erp_pf_crm()
        if lead:
            if "order_ids" in lead._fields and lead.order_ids:
                return lead.order_ids.sorted(key=lambda order: order.id)[-1]
            order = Sale.search([("opportunity_id", "=", lead.id)], order="id desc", limit=1)
            if order:
                return order
        return Sale

    def _build_erp_processflow_html(self):
        """Same table as the quotation (Scope, Frequency, L1–L6, Quotation, Invoice, Payment)."""
        self.ensure_one()
        order = self._erp_pf_sale_order()
        if order:
            return order.with_context(
                erp_pf_task_crm=self._erp_pf_crm(),
                erp_pf_task_id=self.id,
            )._build_erp_processflow_html()
        anchor = self.env["sale.order"].new({
            "partner_id": self.partner_id.id if self.partner_id else False,
        })
        ctx = {
            "erp_pf_anchor": True,
            "erp_pf_task": self,
            "erp_pf_project": self.project_id,
        }
        lead = self._erp_pf_crm()
        if lead:
            ctx["erp_pf_crm"] = lead
        return anchor.with_context(**ctx)._build_erp_processflow_html()

    @api.depends(
        "name",
        "partner_id",
        "project_id",
        "service_contract_id",
        "contract_scope_id",
        "cpabooks_shell_invoice_frequency",
        "period",
        "service_amount",
        "stage_id",
        "user_id",
        "erp_task_status",
        "erp_checked_by_id",
        "erp_approved_by_id",
        "crm_id",
        "project_id.crm_lead_id",
    )
    def _compute_erp_processflow_html(self):
        for task in self:
            task.erp_processflow_html = task._build_erp_processflow_html()

    def action_erp_pf_create_activity(self):
        self.ensure_one()
        return self.action_view_task_activities()

    def action_erp_pf_view_activities(self):
        return self.action_erp_pf_create_activity()

    def action_erp_pf_create_crm(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("CRM"),
            "res_model": "crm.lead",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_partner_id": self.partner_id.id if self.partner_id else False,
                "default_name": self.name,
                "default_type": "opportunity",
            },
        }

    def action_erp_pf_link_customer(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Task"),
            "res_model": "project.task",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }

    def action_erp_pf_create_project(self):
        self.ensure_one()
        if self.project_id:
            return {
                "type": "ir.actions.act_window",
                "res_model": "project.project",
                "res_id": self.project_id.id,
                "view_mode": "form",
                "target": "current",
            }
        return {
            "type": "ir.actions.act_window",
            "name": _("Project"),
            "res_model": "project.project",
            "view_mode": "form",
            "target": "current",
            "context": {
                "default_partner_id": self.partner_id.id if self.partner_id else False,
                "default_name": self.name,
            },
        }

    def action_erp_pf_create_cpt(self):
        self.ensure_one()
        if self._erp_is_one_time_job():
            raise UserError(_("CPT is not created for one-time jobs."))
        if hasattr(self, "action_cpt_create_contract_step"):
            return self.action_cpt_create_contract_step()
        Contract = self.env["erp.service.contract"]
        Contract._sync_contracts_from_tasks(self, match_existing=False)
        contract = self.service_contract_id
        if not contract:
            raise UserError(_("CPT could not be created from this task."))
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT"),
            "res_model": "erp.service.contract",
            "res_id": contract.id,
            "view_mode": "form",
            "target": "current",
        }

    def _erp_pf_ensure_one_time_cont_order(self):
        """Create the parent CPT if needed, then exactly one Cont. Order."""
        self.ensure_one()
        contract = self._erp_pf_contract()
        if not contract:
            if hasattr(self, "action_cpt_create_contract_step"):
                self.action_cpt_create_contract_step()
            else:
                self.env["erp.service.contract"]._sync_contracts_from_tasks(self, match_existing=False)
            self.invalidate_cache()
            contract = self._erp_pf_contract()
        if not contract:
            raise UserError(_("Cont. Order could not be created from this task."))
        updates = {}
        if (contract.invoice_frequency or "") != "one_time":
            updates["invoice_frequency"] = "one_time"
        if not contract.contract_start_date:
            updates["contract_start_date"] = (
                contract.invoice_start_date or fields.Date.context_today(self)
            )
        if not contract.invoice_value and contract.contract_amount:
            updates["invoice_value"] = contract.contract_amount
        if updates:
            contract.with_context(skip_manual_financial_prepare=True).write(updates)
        lines = contract.billing_line_ids.sorted(lambda line: (line.sequence or 0, line.id))
        if not lines:
            contract.action_create_contract_orders()
            lines = contract.billing_line_ids.sorted(lambda line: (line.sequence or 0, line.id))
        extras = lines[1:].filtered(lambda line: not line.invoice_id)
        if extras:
            extras.unlink()
        line = contract.billing_line_ids[:1]
        if not line:
            raise UserError(_("Cont. Order could not be created from this task."))
        return line

    def action_erp_pf_create_cont_order(self):
        self.ensure_one()
        if self._erp_is_one_time_job():
            line = self._erp_pf_ensure_one_time_cont_order()
            return {
                "type": "ir.actions.act_window",
                "name": _("Cont. Order"),
                "res_model": "erp.service.contract.line",
                "res_id": line.id,
                "view_mode": "form",
                "target": "current",
            }
        contract = self._erp_pf_contract()
        if not contract:
            return self.action_erp_pf_create_cpt()
        if not contract.billing_line_ids:
            contract.action_create_contract_orders()
        order = contract.billing_line_ids[:1]
        return {
            "type": "ir.actions.act_window",
            "name": _("Cont. Order"),
            "res_model": "erp.service.contract.line",
            "res_id": order.id if order else False,
            "view_mode": "form",
            "domain": [("contract_id", "=", contract.id)],
            "target": "current",
        }

    def action_erp_pf_create_pending_steps(self):
        """Open Revise Pending Steps wizard (via linked quotation or CRM)."""
        self.ensure_one()
        Sale = self.env["sale.order"]
        order = False
        if "cpabooks_sale_order_id" in self._fields and self.cpabooks_sale_order_id:
            order = self.cpabooks_sale_order_id
        if not order:
            order = Sale.search([("project_id", "=", self.project_id.id)], order="id desc", limit=1) if self.project_id else Sale
            if order is Sale:
                order = False
        if not order and self.project_id and "cpabooks_sale_order_id" in self.project_id._fields:
            order = self.project_id.cpabooks_sale_order_id
        lead = False
        if "crm_lead_id" in self._fields:
            lead = self.crm_lead_id
        if not lead and "crm_id" in self._fields:
            lead = self.crm_id
        if not lead and self.project_id and "crm_lead_id" in self.project_id._fields:
            lead = self.project_id.crm_lead_id
        if order:
            wizard = self.env["erp.sale.processflow.wizard"].create({
                "sale_order_id": order.id,
                "task_id": self.id,
            })
        elif lead:
            # Create a light quotation-less flow via CRM create-all for shell, then wizard from synthetic path
            # Prefer opening wizard bound to a sale if we create/find one; else run CRM create all remaining
            if hasattr(lead, "action_create_cpt_all"):
                # ensure shell first for yearly; wizard still preferred when sale exists
                pass
            wizard = self.env["erp.sale.processflow.wizard"].create({
                "task_id": self.id,
                "crm_lead_id": lead.id,
            })
        else:
            wizard = self.env["erp.sale.processflow.wizard"].create({
                "task_id": self.id,
            })
        wizard.step_key = "project"
        wizard._refresh_step_state()
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise Pending Steps"),
            "res_model": "erp.sale.processflow.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_erp_pf_create_all_pending(self):
        self.ensure_one()
        action = self.action_erp_pf_create_pending_steps()
        wizard = self.env["erp.sale.processflow.wizard"].browse(action["res_id"])
        return wizard.action_create_all_pending()
