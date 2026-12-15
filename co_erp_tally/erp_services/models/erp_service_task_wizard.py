# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import erp_service_unified_shell_common as _cp_shell


class ErpServiceTaskWizardLine(models.TransientModel):
    _name = "erp.service.task.wizard.line"
    _description = "Task Wizard Scope Line"

    wizard_id = fields.Many2one(
        "erp.service.task.wizard",
        required=True,
        ondelete="cascade",
    )
    scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        required=True,
    )
    # Float (not Monetary): editable tree Monetary often collapses to currency-only "AED"
    amount = fields.Float(string="Amount", required=True, default=0.0, digits=(16, 2))
    invoice_frequency = fields.Selection(
        selection=_cp_shell._CPABOOKS_SHELL_INVOICE_FREQ,
        string="Inv. Frequency",
        required=True,
        default="yearly",
    )

    @api.onchange("scope_id")
    def _onchange_scope_id_invoice_frequency(self):
        if self.scope_id:
            self.invoice_frequency = self.scope_id.default_invoice_frequency or "yearly"

    @api.model
    def create(self, vals):
        if vals.get("scope_id") and not vals.get("invoice_frequency"):
            scope = self.env["erp.service.contract.scope"].browse(vals["scope_id"])
            vals["invoice_frequency"] = scope.default_invoice_frequency or "yearly"
        return super().create(vals)


class ErpServiceTaskWizard(models.TransientModel):
    _name = "erp.service.task.wizard"
    _description = "Task Wizard — CRM → Project → Tasks (+ optional CPT)"

    wizard_mode = fields.Selection(
        [("new", "New"), ("modify", "Modify")],
        string="Mode",
        default="new",
        required=True,
    )
    crm_lead_id = fields.Many2one("crm.lead", string="CRM Opportunity", readonly=True)
    project_id = fields.Many2one("project.project", string="Project", readonly=True)
    source_task_ids = fields.Many2many(
        "project.task",
        "erp_service_task_wizard_source_task_rel",
        "wizard_id",
        "task_id",
        string="Selected Tasks",
        readonly=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Customer Partner",
        required=True,
    )
    partners_partner_id = fields.Many2one(
        "res.partner",
        string="Partner's Partner",
        help="Defaults to the same customer partner. Change only when needed.",
    )
    short_name = fields.Char(
        string="Short Name",
        required=True,
        help="First two words of the customer, Title Case (e.g. Red Cross).",
    )
    line_ids = fields.One2many(
        "erp.service.task.wizard.line",
        "wizard_id",
        string="Scopes & Amounts",
    )
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Responsible",
        default=lambda self: self.env.user,
    )
    expected_revenue = fields.Monetary(
        string="Potential Amount",
        compute="_compute_expected_revenue",
        store=False,
    )

    @api.depends("line_ids.amount")
    def _compute_expected_revenue(self):
        for wiz in self:
            wiz.expected_revenue = sum(wiz.line_ids.mapped("amount"))

    @api.model
    def _short_name_from_partner(self, partner):
        """First two words of partner name, Title Case — e.g. Red Cross."""
        if not partner:
            return ""
        name = (partner.commercial_partner_id.name or partner.name or "").strip()
        words = [w for w in name.split() if w]
        if not words:
            return ""
        return " ".join(words[:2]).title()

    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        if not self.partner_id:
            return
        if not self.partners_partner_id:
            self.partners_partner_id = self.partner_id
        self.short_name = self._short_name_from_partner(self.partner_id)

    @api.onchange("partners_partner_id")
    def _onchange_partners_partner_blank(self):
        if self.partner_id and not self.partners_partner_id:
            self.partners_partner_id = self.partner_id

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if self.env.context.get("erp_task_wizard_blank"):
            self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
            for key in (
                "partner_id",
                "partners_partner_id",
                "short_name",
                "customer_label",
                "crm_lead_id",
                "project_id",
                "source_task_ids",
                "scope_ids",
                "line_ids",
                "expected_revenue",
            ):
                res.pop(key, None)
            res.setdefault("wizard_mode", "new")
        return res

    @api.model
    def create(self, vals):
        vals.setdefault("wizard_mode", "new")
        return super().create(vals)

    @api.model
    def action_open_from_tasks(self, task_ids):
        """Pre-fill wizard from selected task(s) for step-by-step review / correction."""
        Task = self.env["project.task"]
        tasks = Task.browse(task_ids).exists()
        if not tasks:
            raise UserError(_("Select at least one task to open the wizard."))
        self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
        task = tasks[:1]
        project = task.project_id
        if not project:
            raise UserError(_("Selected task has no project. Link a project first."))
        lead = (
            task.crm_id
            if "crm_id" in task._fields and task.crm_id
            else project.crm_lead_id or (project.crm_id if "crm_id" in project._fields else False)
        )
        partner = task.partner_id or project.partner_id
        if not partner:
            raise UserError(_("Selected task has no customer partner."))
        pp = task.erp_partners_partner_id if "erp_partners_partner_id" in task._fields else partner
        line_cmds = []
        seen_scopes = set()
        for t in tasks.sorted("id"):
            if not t.contract_scope_id or t.contract_scope_id.id in seen_scopes:
                continue
            seen_scopes.add(t.contract_scope_id.id)
            freq = self._task_invoice_frequency(t)
            line_cmds.append((0, 0, {
                "scope_id": t.contract_scope_id.id,
                "amount": t.service_amount or getattr(t, "amount", 0.0) or 0.0,
                "invoice_frequency": freq or "yearly",
            }))
        if not line_cmds:
            scope = task.contract_scope_id or self.env["erp.service.contract.scope"].search([], limit=1)
            if scope:
                line_cmds.append((0, 0, {
                    "scope_id": scope.id,
                    "amount": task.service_amount or getattr(task, "amount", 0.0) or 0.0,
                    "invoice_frequency": self._task_invoice_frequency(task) or scope.default_invoice_frequency or "yearly",
                }))
        wizard = self.create({
            "wizard_mode": "modify",
            "crm_lead_id": lead.id if lead else False,
            "project_id": project.id,
            "source_task_ids": [(6, 0, tasks.ids)],
            "partner_id": partner.id,
            "partners_partner_id": (pp.id if pp else partner.id),
            "short_name": self._short_name_from_partner(partner),
            "user_id": task.user_id.id or self.env.user.id,
            "line_ids": line_cmds,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Task Wizard — Review / Update"),
            "res_model": "erp.service.task.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def _require_lines(self):
        self.ensure_one()
        lines = self.line_ids.filtered(lambda line: line.scope_id)
        if not lines:
            raise UserError(_("Add at least one Scope with Amount."))
        return lines

    def _create_crm_project_tasks(self):
        """Create CRM → Project → Tasks; return (lead, project, tasks)."""
        self.ensure_one()
        lines = self._require_lines()
        self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()

        partner = self.partner_id.commercial_partner_id or self.partner_id
        partners_partner = self.partners_partner_id or partner
        short = (self.short_name or "").strip() or self._short_name_from_partner(partner)
        if not short:
            raise UserError(_("Set a Short Name (first two words of the customer)."))

        pp_suffix = self.env["crm.lead"]._cpabooks_partners_partner_suffix(
            customer=partner,
            partners_partner=partners_partner,
        )
        crm_label = "%s%s" % (short, pp_suffix) if pp_suffix else short

        scopes = lines.mapped("scope_id")
        total = sum(lines.mapped("amount"))
        Lead = self.env["crm.lead"]
        lead_vals = {
            "name": crm_label,
            "type": "opportunity",
            "partner_id": partner.id,
            "expected_revenue": total,
            "user_id": self.user_id.id or self.env.user.id,
        }
        lead_vals.update(Lead._sync_erp_service_scope_from_ids(scopes))
        lead = Lead.create(lead_vals)

        lead.flush()
        if "enquiry_number" in lead._fields:
            lead.invalidate_cache(["enquiry_number", "name"], lead.ids)
            enquiry = (lead.enquiry_number or "").strip()
        else:
            enquiry = ""
        if enquiry and enquiry.upper() not in ("NEW", "DRAFT", "/"):
            lead.write({"name": "%s - %s" % (enquiry, crm_label)})
        else:
            lead.write({"name": crm_label})

        project = lead._ensure_project_for_cpt(partner)
        project_name = lead._cpabooks_cpt_base_name(short_name=short, project=project)
        project.write({
            "name": project_name,
            "partner_id": partner.id,
            "service_amount": total,
            "service_yearly_amount": total,
        })

        scope_amounts = {line.scope_id.id: line.amount or 0.0 for line in lines}
        scope_frequencies = {line.scope_id.id: line.invoice_frequency for line in lines if line.invoice_frequency}
        tasks = lead._ensure_tasks_for_scopes(
            project,
            scopes=scopes,
            partners_partner=partners_partner,
            short_name=short,
            scope_amounts=scope_amounts,
            scope_frequencies=scope_frequencies,
        )
        if not tasks:
            raise UserError(_("Could not create tasks from the selected scopes."))
        self._apply_corrected_task_project_names(project, tasks)
        return lead, project, tasks

    def _update_crm_project_tasks(self):
        """Modify mode: update existing CRM / project / tasks from wizard lines."""
        self.ensure_one()
        lines = self._require_lines()
        project = self.project_id
        if not project:
            raise UserError(_("No project linked to update."))
        lead = self.crm_lead_id or project.crm_lead_id or (
            project.crm_id if "crm_id" in project._fields else False
        )
        if not lead:
            raise UserError(_("Link a CRM opportunity to this project before updating."))
        partner = self.partner_id.commercial_partner_id or self.partner_id
        partners_partner = self.partners_partner_id or partner
        short = (self.short_name or "").strip() or self._short_name_from_partner(partner)
        if not short:
            raise UserError(_("Set a Short Name (first two words of the customer)."))
        scopes = lines.mapped("scope_id")
        total = sum(lines.mapped("amount"))
        Lead = self.env["crm.lead"]
        lead.write({
            "partner_id": partner.id,
            "expected_revenue": total,
            "user_id": self.user_id.id or self.env.user.id,
            **Lead._sync_erp_service_scope_from_ids(scopes),
        })
        project_name = lead._cpabooks_cpt_base_name(short_name=short, project=project)
        project.write({
            "name": project_name,
            "partner_id": partner.id,
            "service_amount": total,
            "service_yearly_amount": total,
        })
        scope_amounts = {line.scope_id.id: line.amount or 0.0 for line in lines}
        scope_frequencies = {line.scope_id.id: line.invoice_frequency for line in lines if line.invoice_frequency}
        tasks = lead._ensure_tasks_for_scopes(
            project,
            scopes=scopes,
            partners_partner=partners_partner,
            short_name=short,
            scope_amounts=scope_amounts,
            scope_frequencies=scope_frequencies,
        )
        if not tasks:
            raise UserError(_("Could not update tasks from the selected scopes."))
        self._apply_corrected_task_project_names(project, tasks)
        return lead, project, tasks

    def _apply_corrected_task_project_names(self, project, tasks):
        write_ctx = dict(
            skip_erp_service_rollup=True,
            skip_registration_documents=True,
            skip_erp_tid_dedupe=True,
        )
        tasks = tasks.exists()
        if project and tasks:
            new_pname = tasks[:1]._erp_build_corrected_project_name()
            if new_pname and (project.name or "").strip() != new_pname:
                project.with_context(**write_ctx).write({"name": new_pname})
        for task in tasks:
            new_name = task._erp_build_corrected_task_name()
            if new_name and (task.name or "").strip() != new_name:
                task.with_context(**write_ctx).write({"name": new_name})

    def _task_invoice_frequency(self, task):
        Contract = self.env["erp.service.contract"]
        if "cpabooks_shell_invoice_frequency" in task._fields and task.cpabooks_shell_invoice_frequency:
            return task.cpabooks_shell_invoice_frequency
        mapped = Contract._map_task_invoice_frequency(task) if task else False
        if mapped:
            return mapped
        if task and task.contract_scope_id:
            return Contract._default_invoice_frequency_from_scope(task.contract_scope_id)
        return "one_time"

    def _create_cpt_for_all_tasks(self, lead, project, tasks, force_frequency=False):
        """One CPT for the given tasks; amounts summed like Load task info."""
        self.ensure_one()
        tasks = tasks.exists()
        if not tasks:
            raise UserError(_("No tasks to attach to CPT."))
        Contract = self.env["erp.service.contract"]
        main = tasks[:1]
        Contract._sync_contracts_from_tasks(main, match_existing=False)
        main.invalidate_cache(["service_contract_id", "service_profile_contract_id"], main.ids)
        contract = main.service_contract_id
        if not contract:
            raise UserError(_("CPT could not be created from the tasks."))

        profile_contract = lead._ensure_profile_contract_line(contract)
        freq = force_frequency or self._task_invoice_frequency(main)
        if not freq and main.contract_scope_id:
            freq = Contract._default_invoice_frequency_from_scope(main.contract_scope_id)

        # Scope label: single-scope CPT uses that scope; multi-scope same freq keeps first
        scope = main.contract_scope_id
        if len(tasks.mapped("contract_scope_id")) == 1:
            scope = tasks.mapped("contract_scope_id")[:1]

        cvals = {
            "source_project_id": project.id,
            "crm_lead_id": lead.id,
        }
        if scope:
            cvals["contract_scope_id"] = scope.id
        if freq:
            cvals["invoice_frequency"] = freq
        if main.stage_id:
            cvals["stage_id"] = main.stage_id.id
            cvals["contract_status"] = Contract._contract_status_from_stage(main.stage_id)
        # CPT Name: same pattern as Task — P-6060 Red Cross - CT Filing (Zayed City)
        if "cpabooks_shell_label" in contract._fields:
            shell_label = main._erp_build_corrected_task_name() or lead._get_cpt_display_name(
                partner=self.partner_id,
                with_scope=True,
                scope=scope or main.contract_scope_id,
                short_name=(self.short_name or "").strip(),
                partners_partner=self.partners_partner_id or self.partner_id,
                project=project,
            )
            cvals["cpabooks_shell_label"] = shell_label
        contract.write(cvals)

        # Primary project CPT = first created / last write; keep link for navigation
        project.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
            "service_contract_id": contract.id,
            "service_profile_contract_id": profile_contract.id,
        })
        tasks.with_context(skip_erp_service_rollup=True).write({
            "service_contract_id": contract.id,
            "service_profile_contract_id": profile_contract.id,
            "linked_cpt_ids": [(4, contract.id)],
        })
        if hasattr(contract, "action_load_task_info"):
            contract.action_load_task_info()
        if hasattr(project, "_cpabooks_sync_shell_main_links"):
            project._cpabooks_sync_shell_main_links()
        return contract

    def _create_cpts_by_invoice_frequency(self, lead, project, tasks):
        """One CPT per Inv. Frequency (Yearly tasks together; Quarterly separate; etc.)."""
        self.ensure_one()
        groups = {}
        for task in tasks:
            freq = self._task_invoice_frequency(task) or "one_time"
            groups.setdefault(freq, self.env["project.task"])
            groups[freq] |= task
        contracts = self.env["erp.service.contract"]
        # Stable order: yearly / quarterly / staggers / others
        order = [
            "monthly", "quarterly", "quarterly_4m",
            "stagger_1", "stagger_2", "stagger_3",
            "half_yearly", "yearly", "one_time",
        ]
        for freq in sorted(groups.keys(), key=lambda f: (order.index(f) if f in order else 99, f)):
            contracts |= self._create_cpt_for_all_tasks(
                lead, project, groups[freq], force_frequency=freq
            )
        return contracts

    def action_create_bundle(self):
        """CRM → Project → Tasks → one CPT per Inv. Frequency (or update when modify)."""
        if self.wizard_mode == "modify":
            lead, project, tasks = self._update_crm_project_tasks()
        else:
            lead, project, tasks = self._create_crm_project_tasks()
        contracts = self._create_cpts_by_invoice_frequency(lead, project, tasks)
        vat_id = self.env.context.get("vat_registration_id")
        if vat_id and "dt.vat.registration" in self.env and tasks:
            vat = self.env["dt.vat.registration"].browse(vat_id).exists()
            if vat:
                link_vals = {}
                if not vat.task_id:
                    link_vals["task_id"] = tasks[:1].id
                if project and not vat.project_id:
                    link_vals["project_id"] = project.id
                if self.partner_id and not vat.partner_id:
                    link_vals["partner_id"] = self.partner_id.id
                if link_vals:
                    vat.write(link_vals)
        form_view = self.env.ref("co_erp_tally.erp_service_contract_form_view")
        if len(contracts) == 1:
            return {
                "type": "ir.actions.act_window",
                "name": _("CPT"),
                "res_model": "erp.service.contract",
                "res_id": contracts.id,
                "view_mode": "form",
                "views": [(form_view.id, "form")],
                "target": "current",
            }
        return {
            "type": "ir.actions.act_window",
            "name": _("CPTs (%s)") % len(contracts),
            "res_model": "erp.service.contract",
            "domain": [("id", "in", contracts.ids)],
            "view_mode": "tree,form",
            "views": [(False, "tree"), (form_view.id, "form")],
            "target": "current",
        }

    def action_create_bundle_with_cpt(self):
        """Alias — same as action_create_bundle (kept for any old button refs)."""
        return self.action_create_bundle()
