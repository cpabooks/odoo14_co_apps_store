# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CrmLead(models.Model):
    _inherit = "crm.lead"

    def _cpabooks_crm_display_ref(self):
        self.ensure_one()
        if "enquiry_number" in self._fields:
            ref = (self.enquiry_number or "").strip()
            if ref and ref.upper() not in ("NEW", "DRAFT", "/"):
                return ref
        return (self.name or "").strip() or _("CRM")

    def _cpabooks_crm_company_first_word(self):
        """First word of commercial partner, Title Case (e.g. Isosystems)."""
        self.ensure_one()
        partner = self.partner_id.commercial_partner_id or self.partner_id
        if not partner or not (partner.name or "").strip():
            return ""
        words = [w for w in (partner.name or "").split() if w]
        return words[0].title() if words else ""

    def name_get(self):
        """CRM-6070 Isosystems (Audited Financials) — ref + company first word + (title)."""
        result = []
        for lead in self:
            ref = lead._cpabooks_crm_display_ref()
            opportunity = (lead.name or "").strip()
            # Avoid doubling if name already stores the enquiry ref
            if opportunity and ref and opportunity.upper().startswith(ref.upper()):
                opportunity = opportunity[len(ref):].strip(" —–-:").strip()
            company = lead._cpabooks_crm_company_first_word()
            if ref and company and opportunity and opportunity != ref:
                label = "%s %s (%s)" % (ref, company, opportunity)
            elif ref and opportunity and opportunity != ref:
                label = "%s (%s)" % (ref, opportunity)
            else:
                label = ref or opportunity or _("CRM")
            result.append((lead.id, label))
        return result

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        args = list(args or [])
        if not name:
            return self.search(args, limit=limit).name_get()
        domain = [
            "|",
            "|",
            ("name", operator, name),
            ("partner_id", operator, name),
            ("partner_name", operator, name),
        ]
        if "enquiry_number" in self._fields:
            domain = ["|"] + domain + [("enquiry_number", operator, name)]
        return self.search(args + domain, limit=limit).name_get()

    erp_service_scope_id = fields.Many2one("erp.service.contract.scope", string="Scope Group")
    erp_service_scope_ids = fields.Many2many(
        "erp.service.contract.scope",
        "crm_lead_erp_service_scope_rel",
        "lead_id",
        "scope_id",
        string="Scope Tags",
        help="Selected scopes become task scopes. CRM name uses them after the customer label.",
    )
    cpabooks_contract_start_date = fields.Date(string="Contract Start Date")
    cpabooks_contract_end_date = fields.Date(string="Contract End Date")
    erp_service_marked_lost = fields.Boolean(string="Marked Lost (ERP)", copy=False)
    erp_service_marked_closed = fields.Boolean(string="Marked Closed (ERP)", copy=False)
    erp_service_exclude_monthly_report = fields.Boolean(
        string="Exclude from ERP Monthly Report",
        compute="_compute_erp_service_exclude_monthly_report",
        store=True,
    )
    erp_service_contract_count = fields.Integer(compute="_compute_erp_service_counts", string="CPT")
    erp_service_project_count = fields.Integer(compute="_compute_erp_service_counts", string="Projects")
    erp_service_task_count = fields.Integer(compute="_compute_erp_service_counts", string="L2 Task")
    erp_service_show_master_nav = fields.Boolean(compute="_compute_erp_service_master_nav")
    erp_service_master_wizard_id = fields.Integer(compute="_compute_erp_service_master_nav")

    def _compute_erp_service_master_nav(self):
        wizard_id = self.env.context.get("erp_service_master_wizard_id")
        try:
            wizard_id = int(wizard_id) if wizard_id else 0
        except (TypeError, ValueError):
            wizard_id = 0
        for lead in self:
            lead.erp_service_master_wizard_id = wizard_id
            lead.erp_service_show_master_nav = bool(wizard_id)

    def action_return_erp_monthly_master(self):
        """Return to the L1 master table when opened from monthly report drill-down."""
        Wizard = self.env["erp.service.monthly.master.wizard"].sudo()
        wizard_id = self.env.context.get("erp_service_master_wizard_id")
        try:
            wizard_id = int(wizard_id) if wizard_id else 0
        except (TypeError, ValueError):
            wizard_id = 0
        if wizard_id:
            wizard = Wizard.browse(wizard_id).exists()
            if wizard:
                return wizard.action_apply()
        return Wizard.action_open_monthly_master_table()

    @api.depends(
        "erp_service_marked_lost",
        "erp_service_marked_closed",
        "stage_id",
        "stage_id.name",
        "stage_id.is_won",
        "stage_id.fold",
        "active",
        "probability",
    )
    def _compute_erp_service_exclude_monthly_report(self):
        for lead in self:
            lead.erp_service_exclude_monthly_report = lead._erp_service_is_excluded_from_monthly_report()

    def _erp_service_is_excluded_from_monthly_report(self):
        self.ensure_one()
        if self.erp_service_marked_lost or self.erp_service_marked_closed:
            return True
        stage = self.stage_id
        stage_name = (stage.name or "").upper() if stage else ""
        if "LOST" in stage_name:
            return True
        if stage and stage.is_won:
            return True
        if "WON" in stage_name:
            return True
        if not self.active and (self.probability or 0) <= 0:
            return True
        return False

    @api.model
    def _erp_service_monthly_report_domain(self):
        return [("erp_service_exclude_monthly_report", "=", False), ("exclude_from_monthly_master", "=", False)]

    def _erp_service_find_stage(self, *name_parts, is_won=None, exclude_tokens=None):
        self.ensure_one()
        exclude_tokens = [token.upper() for token in (exclude_tokens or [])]
        domain = ["|", ("team_id", "=", False), ("team_id", "=", self.team_id.id)]
        if is_won is not None:
            domain.append(("is_won", "=", is_won))
        stages = self.env["crm.stage"].search(domain, order="sequence, id")
        tokens = [part.upper() for part in name_parts if part]
        for stage in stages:
            name = (stage.name or "").upper()
            if exclude_tokens and any(token in name for token in exclude_tokens):
                continue
            if tokens and all(token in name for token in tokens):
                return stage
        for stage in stages:
            name = (stage.name or "").upper()
            if exclude_tokens and any(token in name for token in exclude_tokens):
                continue
            if tokens and any(token in name for token in tokens):
                return stage
        if is_won:
            return stages.filtered("is_won")[:1]
        return self.env["crm.stage"]

    def action_erp_service_mark_lost(self):
        for lead in self:
            stage = lead._erp_service_find_stage("LOST", exclude_tokens=("WON",))
            if not stage:
                stage = lead._erp_service_find_stage("CLOSED", "LOST", exclude_tokens=("WON",))
            vals = {
                "erp_service_marked_lost": True,
                "erp_service_marked_closed": False,
                "probability": 0,
                "active": False,
            }
            if stage:
                vals["stage_id"] = stage.id
            lead.write(vals)
        return True

    def action_erp_service_mark_closed(self):
        for lead in self:
            stage = lead._erp_service_find_stage("WON", is_won=True)
            if not stage:
                stage = lead._erp_service_find_stage("WON")
            vals = {
                "erp_service_marked_closed": True,
                "erp_service_marked_lost": False,
                "probability": 100,
                "active": True,
                "date_closed": fields.Date.context_today(lead),
            }
            if stage:
                vals["stage_id"] = stage.id
            lead.write(vals)
        return True

    def _compute_erp_service_counts(self):
        Contract = self.env["erp.service.contract"].with_context(active_test=False)
        Project = self.env["project.project"].with_context(active_test=False)
        Task = self.env["project.task"].with_context(active_test=False)
        has_task_crm = "crm_id" in Task._fields
        for lead in self:
            lead.erp_service_contract_count = Contract.search_count([("crm_lead_id", "=", lead.id)])
            lead.erp_service_project_count = Project.search_count([("crm_lead_id", "=", lead.id)])
            if has_task_crm:
                lead.erp_service_task_count = Task.search_count([("crm_id", "=", lead.id)])
            else:
                lead.erp_service_task_count = Task.search_count([
                    "|",
                    ("project_id.crm_lead_id", "=", lead.id),
                    ("service_contract_id.crm_lead_id", "=", lead.id),
                ])

    def _ensure_erp_service_partner(self):
        self.ensure_one()
        partner = self.partner_id.commercial_partner_id or self.partner_id
        if partner:
            return partner
        partner_name = self.partner_name or self.name
        if not partner_name:
            raise UserError(_("Set a Customer or Company Name on the CRM before creating CPT."))
        partner_vals = {
            "name": partner_name,
            "is_company": True,
            "company_type": "company",
            "phone": self.phone or False,
            "mobile": self.mobile or False,
            "email": self.email_from or False,
            "website": self.website or False,
            "street": self.street or False,
            "street2": self.street2 or False,
            "city": self.city or False,
            "zip": self.zip or False,
            "state_id": self.state_id.id or False,
            "country_id": self.country_id.id or False,
        }
        partner = self.env["res.partner"].with_context(default_type="contact").create(partner_vals)
        self.write({"partner_id": partner.id})
        return partner

    def _ensure_profile_contract_line(self, contract):
        self.ensure_one()
        profile_contract = contract.contract_ids[:1]
        if profile_contract:
            return profile_contract
        scope = self.erp_service_scope_id or self.env["erp.service.contract.scope"].search([], order="name, id", limit=1)
        return self.env["erp.service.profile.contract"].create({
            "profile_id": contract.id,
            "customer_id": contract.customer_id.id,
            "crm_lead_id": self.id,
            "scope_id": scope.id,
            "amount_total": self.expected_revenue or 0.0,
            "yearly_amount": self.expected_revenue or 0.0,
        })

    def _get_cpt_scope_name(self):
        self.ensure_one()
        if self.erp_service_scope_ids:
            return " & ".join(self.erp_service_scope_ids.mapped("name"))
        return (self.erp_service_scope_id.name or "").strip()

    def _cpabooks_cpt_customer_label(self, short_name=False):
        """Short label: first two words of customer, Title Case (e.g. Red Cross)."""
        self.ensure_one()
        if short_name:
            return (short_name or "").strip()
        partner = self.partner_id.commercial_partner_id or self.partner_id
        if partner and (partner.name or "").strip():
            words = [w for w in (partner.name or "").split() if w]
            if words:
                return " ".join(words[:2]).title()
        name = (self.name or "").strip()
        # Strip leading CRM-6057 - if present
        if name.upper().startswith("CRM-") and " - " in name:
            name = name.split(" - ", 1)[1].strip()
        elif " - " in name:
            name = name.split(" - ", 1)[0].strip()
        words = [w for w in name.split() if w]
        return " ".join(words[:2]).title() if words else name

    @api.model
    def _cpabooks_partners_partner_suffix(self, customer=False, partners_partner=False):
        """If Partner's Partner ≠ Customer → ' (Zayed City)' from first two words."""
        cust = False
        if customer:
            cust = customer.commercial_partner_id or customer
        pp = False
        if partners_partner:
            pp = partners_partner.commercial_partner_id or partners_partner
        if not cust or not pp:
            return ""
        if cust.id == pp.id:
            return ""
        raw = (pp.name or pp.display_name or "").strip()
        if not raw:
            return ""
        skip = {
            "llc", "ltd", "l.l.c", "l.l.c.", "inc", "co.", "corp", "fzc",
            "fz-llc", "pvt", "private",
        }
        words = [w for w in raw.split() if w]
        filtered = [w for w in words if w.lower().rstrip(".,") not in skip]
        use = (filtered or words)[:2]
        if not use:
            return ""
        return " (%s)" % " ".join(use).title()

    def _cpabooks_cpt_name_prefix(self):
        """CRM enquiry → project/task prefix. CRM-6057 → P-6057 (not PID / path)."""
        self.ensure_one()
        ref = ""
        if "enquiry_number" in self._fields:
            ref = (self.enquiry_number or "").strip()
        if not ref or ref.upper() in ("NEW", "DRAFT", "/"):
            return ""
        upper = ref.upper()
        if upper.startswith("CRM-"):
            return "P-" + ref[4:].strip()
        if upper.startswith("CRM"):
            rest = ref[3:].lstrip("-/ ").strip()
            if "/" in rest:
                rest = rest.split("/")[-1].strip()
            return "P-" + rest if rest else ""
        return ref

    def _cpabooks_cpt_base_name(self, short_name=False, partners_partner=False, project=False):
        """Shared L2 name: 'P-6065 Samurai Resturant' (4-digit prefix, no scope)."""
        self.ensure_one()
        Task = self.env["project.task"]
        prefix = Task._cpabooks_format_p_prefix_from_project(project) if project else self._cpabooks_cpt_name_prefix()
        label = self._cpabooks_cpt_customer_label(short_name=short_name)
        if prefix and label:
            return "%s %s" % (prefix, label)
        return prefix or label or _("CRM")

    def _get_cpt_display_name(
        self,
        partner=False,
        with_scope=False,
        scope=False,
        short_name=False,
        partners_partner=False,
        project=False,
    ):
        """Task / CPT style: 'P-6065 CFO Services (Samurai Resturant / PP)'."""
        self.ensure_one()
        Task = self.env["project.task"]
        prefix = Task._cpabooks_format_p_prefix_from_project(project) if project else self._cpabooks_cpt_name_prefix()
        label = self._cpabooks_cpt_customer_label(short_name=short_name)
        pp = partners_partner
        customer = partner or self.partner_id
        parenthetical = Task._cpabooks_task_name_parenthetical(label, partners_partner=pp, customer=customer)
        scope_name = ""
        if with_scope:
            if scope:
                scope_name = (scope.name or "").strip()
            if not scope_name:
                scope_name = self._get_cpt_scope_name()
        if with_scope and scope_name:
            parts = [p for p in (prefix, scope_name) if p]
            name = " ".join(parts)
            return "%s %s" % (name, parenthetical) if parenthetical else name
        if prefix and label:
            return "%s %s" % (prefix, label)
        return prefix or label or _("CRM")

    @api.model
    def _sync_erp_service_scope_from_ids(self, scope_ids):
        """Keep legacy single scope in sync with the first selected tag."""
        scopes = scope_ids if hasattr(scope_ids, "ids") else self.env["erp.service.contract.scope"].browse(scope_ids or [])
        return {
            "erp_service_scope_ids": [(6, 0, scopes.ids)],
            "erp_service_scope_id": scopes[:1].id if scopes else False,
        }

    @api.model
    def _crm_name_from_scopes(self, customer_label, scopes):
        label = (customer_label or "").strip() or _("Customer")
        scope_names = [name for name in scopes.mapped("name") if name]
        if not scope_names:
            return label
        if len(scope_names) == 1:
            return "%s - %s" % (label, scope_names[0])
        return "%s - %s" % (label, " & ".join(scope_names))

    def _ensure_tasks_for_scopes(
        self,
        project,
        scopes=None,
        partners_partner=False,
        short_name=False,
        scope_amounts=None,
        scope_frequencies=None,
    ):
        """Create one task per CRM scope tag (reuses existing task for same scope)."""
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False, skip_registration_documents=True)
        Contract = self.env["erp.service.contract"]
        scopes = scopes if scopes is not None else (self.erp_service_scope_ids or self.erp_service_scope_id)
        if not scopes:
            return self.env["project.task"]
        scope_amounts = scope_amounts or {}
        scope_frequencies = scope_frequencies or {}
        created = self.env["project.task"]
        for scope in scopes:
            domain = [("project_id", "=", project.id), ("contract_scope_id", "=", scope.id)]
            if "crm_id" in Task._fields:
                domain = [("crm_id", "=", self.id), ("project_id", "=", project.id), ("contract_scope_id", "=", scope.id)]
            task = Task.search(domain, order="id desc", limit=1)
            _scope, start_date, end_date, period = self._scope_task_defaults_for(scope)
            task_name = self._get_cpt_display_name(
                project.partner_id,
                with_scope=True,
                scope=scope,
                short_name=short_name,
                partners_partner=partners_partner,
                project=project,
            )
            partner_id = project.partner_id.id if project.partner_id else False
            partners_partner_id = (partners_partner.id if partners_partner else False) or partner_id
            amount = scope_amounts.get(scope.id)
            if amount is None:
                amount = self.expected_revenue or 0.0
            inv_freq = scope_frequencies.get(scope.id) or (
                Contract._default_invoice_frequency_from_scope(scope) if scope else "one_time"
            )
            if task:
                updates = {}
                if task.project_id != project:
                    updates["project_id"] = project.id
                if not task.partner_id and partner_id:
                    updates["partner_id"] = partner_id
                if (
                    partners_partner_id
                    and partner_id
                    and "erp_partners_partner_id" in self.env["res.partner"]._fields
                ):
                    customer = self.env["res.partner"].browse(partner_id)
                    current = customer.erp_partners_partner_id
                    if not current or current == customer:
                        customer.write({"erp_partners_partner_id": partners_partner_id})
                if scope and not task.contract_scope_id:
                    updates["contract_scope_id"] = scope.id
                if "period" in Task._fields and (not task.period or period):
                    updates["period"] = period
                if "cpabooks_shell_invoice_frequency" in Task._fields and inv_freq:
                    updates["cpabooks_shell_invoice_frequency"] = inv_freq
                if "stagger_type" in Task._fields and inv_freq in (
                    "monthly", "quarterly", "yearly", "stagger_1", "stagger_2", "stagger_3", "daily",
                ):
                    updates["stagger_type"] = inv_freq
                if amount and (not task.service_amount or scope.id in scope_amounts):
                    updates["service_amount"] = amount
                    updates["amount"] = amount
                    if hasattr(task, "_task_period_amounts_from_invoice_amount"):
                        derived = task._task_period_amounts_from_invoice_amount(amount, inv_freq)
                        # Cont. Amount stays the wizard amount; only period splits update
                        updates["service_monthly_amount"] = derived.get("service_monthly_amount") or 0.0
                        updates["service_quarterly_amount"] = derived.get("service_quarterly_amount") or 0.0
                        updates["service_yearly_amount"] = derived.get("service_yearly_amount") or 0.0
                        updates["service_amount"] = amount
                        updates["amount"] = amount
                if not task.date_deadline:
                    updates["date_deadline"] = end_date
                if "date_start" in Task._fields and not task.date_start:
                    updates["date_start"] = start_date
                if not task.next_billing_date:
                    updates["next_billing_date"] = start_date
                if task_name and (task.name or "").strip() != task_name:
                    updates["name"] = task_name
                if updates:
                    task.with_context(skip_scope_frequency_sync=True).write(updates)
                created |= task
                continue
            vals = {
                "name": task_name,
                "project_id": project.id,
                "partner_id": partner_id,
                "service_amount": amount,
                "amount": amount,
                "date_deadline": end_date,
                "next_billing_date": start_date,
                "contract_scope_id": scope.id,
            }
            if "date_start" in Task._fields:
                vals["date_start"] = start_date
            if "user_id" in Task._fields:
                vals["user_id"] = self.user_id.id or self.env.user.id
            if "crm_id" in Task._fields:
                vals["crm_id"] = self.id
            if "period" in Task._fields:
                vals["period"] = period
            if "cpabooks_shell_invoice_frequency" in Task._fields and inv_freq:
                vals["cpabooks_shell_invoice_frequency"] = inv_freq
            if "stagger_type" in Task._fields and inv_freq in (
                "monthly", "quarterly", "yearly", "stagger_1", "stagger_2", "stagger_3", "daily",
            ):
                vals["stagger_type"] = inv_freq
            if (
                partners_partner_id
                and partner_id
                and "erp_partners_partner_id" in self.env["res.partner"]._fields
            ):
                customer = self.env["res.partner"].browse(partner_id)
                current = customer.erp_partners_partner_id
                if not current or current == customer:
                    customer.write({"erp_partners_partner_id": partners_partner_id})
            created_task = Task.with_context(
                skip_scope_frequency_sync=True,
                skip_task_period_amount_sync=True,
            ).create(vals)
            if amount and hasattr(created_task, "_task_period_amounts_from_invoice_amount"):
                derived = created_task._task_period_amounts_from_invoice_amount(amount, inv_freq)
                created_task.with_context(
                    skip_scope_frequency_sync=True,
                    skip_task_period_amount_sync=True,
                ).write({
                    "service_amount": amount,
                    "amount": amount,
                    "service_monthly_amount": derived.get("service_monthly_amount") or 0.0,
                    "service_quarterly_amount": derived.get("service_quarterly_amount") or 0.0,
                    "service_yearly_amount": derived.get("service_yearly_amount") or 0.0,
                })
            created |= created_task
        return created

    def _scope_task_defaults_for(self, scope):
        self.ensure_one()
        start_date = self.cpabooks_contract_start_date or (
            self.create_date.date() if self.create_date else fields.Date.context_today(self)
        )
        if self.cpabooks_contract_end_date:
            end_date = self.cpabooks_contract_end_date
        elif scope and scope.contract_term_unit == "days":
            end_date = start_date + relativedelta(days=max(int(scope.contract_term_value or 1), 1) - 1)
        elif scope and scope.contract_term_unit == "months":
            end_date = start_date + relativedelta(months=max(int(scope.contract_term_value or 1), 1), days=-1)
        else:
            years = max(int((scope.contract_term_value if scope and scope.contract_term_unit == "years" else 1) or 1), 1)
            end_date = start_date + relativedelta(years=years, days=-1)
        period = scope.default_task_period if scope and scope.default_task_period else "year"
        return scope, start_date, end_date, period

    @api.model
    def action_open_task_wizard(self):
        """Blank wizard, or pre-filled modify wizard when opened from selected task(s)."""
        ctx = self.env.context
        if ctx.get("active_model") == "project.task" and ctx.get("active_ids"):
            return self.env["erp.service.task.wizard"].action_open_from_tasks(ctx["active_ids"])
        return {
            "type": "ir.actions.act_window",
            "name": _("Task Wizard"),
            "res_model": "erp.service.task.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"erp_task_wizard_blank": 1},
        }

    def _link_cpt_project_on_lead(self, project):
        self.ensure_one()
        if not project:
            return project
        lead_vals = {}
        if "project_id" in self._fields and self.project_id != project:
            lead_vals["project_id"] = project.id
        if lead_vals:
            self.write(lead_vals)
        project_vals = {}
        if not project.crm_lead_id:
            project_vals["crm_lead_id"] = self.id
        if "crm_id" in project._fields and not project.crm_id:
            project_vals["crm_id"] = self.id
        if project_vals:
            project.write(project_vals)
        return project

    def _ensure_project_for_cpt(self, partner):
        self.ensure_one()
        Project = self.env["project.project"].with_context(active_test=False)
        project = Project.search([("crm_lead_id", "=", self.id)], order="id desc", limit=1)
        if not project and "project_id" in self._fields and self.project_id:
            project = self.project_id
        if project:
            updates = {}
            if not project.partner_id and partner:
                updates["partner_id"] = partner.id
            if not project.crm_lead_id:
                updates["crm_lead_id"] = self.id
            if "crm_id" in project._fields and not project.crm_id:
                updates["crm_id"] = self.id
            if updates:
                project.write(updates)
            return self._link_cpt_project_on_lead(project)
        short = self._cpabooks_cpt_customer_label() if partner else False
        project_name = self._cpabooks_cpt_base_name(short_name=short, project=False)
        project_vals = {
            "name": project_name,
            "partner_id": partner.id,
            "crm_lead_id": self.id,
            "user_id": self.user_id.id or self.env.user.id,
            "service_amount": self.expected_revenue or 0.0,
            "service_yearly_amount": self.expected_revenue or 0.0,
        }
        if "crm_id" in Project._fields:
            project_vals["crm_id"] = self.id
        project = Project.create(project_vals)
        return self._link_cpt_project_on_lead(project)

    def _scope_task_defaults(self):
        self.ensure_one()
        scope = self.erp_service_scope_id or self.erp_service_scope_ids[:1]
        return self._scope_task_defaults_for(scope)

    @api.onchange("erp_service_scope_ids")
    def _onchange_erp_service_scope_ids(self):
        for lead in self:
            lead.erp_service_scope_id = lead.erp_service_scope_ids[:1]

    @api.onchange("erp_service_scope_id")
    def _onchange_erp_service_scope_id_tags(self):
        for lead in self:
            if lead.erp_service_scope_id and lead.erp_service_scope_id not in lead.erp_service_scope_ids:
                lead.erp_service_scope_ids = [(4, lead.erp_service_scope_id.id)]

    @api.onchange("partner_id")
    def _onchange_partner_clear_contact_person(self):
        """Do not auto-fill Contact Person from Customer company name."""
        self.contact_name = False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            # Keep Contact Person empty unless the user explicitly typed a value
            if "contact_name" not in vals or not (vals.get("contact_name") or "").strip():
                vals["contact_name"] = False
            scope_cmds = vals.get("erp_service_scope_ids")
            if scope_cmds and not vals.get("erp_service_scope_id"):
                # Extract ids from (6, 0, ids) command when present
                for cmd in scope_cmds:
                    if isinstance(cmd, (list, tuple)) and len(cmd) >= 3 and cmd[0] == 6 and cmd[2]:
                        vals["erp_service_scope_id"] = cmd[2][0]
                        break
            elif vals.get("erp_service_scope_id") and not scope_cmds:
                vals["erp_service_scope_ids"] = [(6, 0, [vals["erp_service_scope_id"]])]
        leads = super().create(vals_list)
        # Standard CRM partner onchange may still copy company into contact_name
        for lead in leads:
            if lead.contact_name and lead.partner_id:
                pname = (lead.partner_id.name or "").strip()
                cname = (lead.contact_name or "").strip()
                if cname == pname or cname == (lead.partner_id.display_name or "").strip():
                    lead.with_context(skip_erp_service_rollup=True).write({"contact_name": False})
        return leads

    def write(self, vals):
        if vals.get("erp_service_scope_ids") and "erp_service_scope_id" not in vals:
            scopes = self.env["erp.service.contract.scope"]
            # Resolve after write via temporary preview is hard; sync first id from (6,0,ids)
            for cmd in vals["erp_service_scope_ids"]:
                if isinstance(cmd, (list, tuple)) and len(cmd) >= 3 and cmd[0] == 6:
                    vals["erp_service_scope_id"] = cmd[2][0] if cmd[2] else False
                    break
        elif vals.get("erp_service_scope_id") and "erp_service_scope_ids" not in vals:
            vals["erp_service_scope_ids"] = [(4, vals["erp_service_scope_id"])]
        return super().write(vals)

    def _ensure_task_for_cpt(self, project):
        self.ensure_one()
        Task = self.env["project.task"].with_context(active_test=False)
        domain = [("project_id", "=", project.id)]
        if "crm_id" in Task._fields:
            domain = [("crm_id", "=", self.id), ("project_id", "=", project.id)]
        task = Task.search(domain, order="id desc", limit=1)
        scope, start_date, end_date, period = self._scope_task_defaults()
        task_name = self._get_cpt_display_name(project.partner_id, with_scope=True)
        if task:
            updates = {}
            if task.project_id != project:
                updates["project_id"] = project.id
            if not task.partner_id and project.partner_id:
                updates["partner_id"] = project.partner_id.id
            if scope and not task.contract_scope_id:
                updates["contract_scope_id"] = scope.id
            if "period" in Task._fields and not task.period:
                updates["period"] = period
            if not task.date_deadline:
                updates["date_deadline"] = end_date
            if "date_start" in Task._fields and not task.date_start:
                updates["date_start"] = start_date
            if not task.next_billing_date:
                updates["next_billing_date"] = start_date
            if not task.name:
                updates["name"] = task_name
            if updates:
                task.write(updates)
            return task
        vals = {
            "name": task_name,
            "project_id": project.id,
            "partner_id": project.partner_id.id,
            "service_amount": self.expected_revenue or 0.0,
            "date_deadline": end_date,
            "next_billing_date": start_date,
        }
        if "date_start" in Task._fields:
            vals["date_start"] = start_date
        if "user_id" in Task._fields:
            vals["user_id"] = self.user_id.id or self.env.user.id
        if "crm_id" in Task._fields:
            vals["crm_id"] = self.id
        if "period" in Task._fields:
            vals["period"] = period
        if scope:
            vals["contract_scope_id"] = scope.id
        return Task.create(vals)

    def action_create_cpt_bundle(self):
        self.ensure_one()
        self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
        partner = self._ensure_erp_service_partner()
        project = self._ensure_project_for_cpt(partner)
        return {
            "type": "ir.actions.act_window",
            "name": _("Project"),
            "res_model": "project.project",
            "res_id": project.id,
            "view_mode": "form",
            "views": [(self.env.ref("project.edit_project").id, "form")],
            "target": "current",
        }

    def action_create_cpt_all(self):
        self.ensure_one()
        self.env["erp.service.contract.scope"].sudo()._ensure_default_scope_setup()
        partner = self._ensure_erp_service_partner()
        project = self._ensure_project_for_cpt(partner)
        task = self._ensure_task_for_cpt(project)
        # One-time jobs: Customer + Project + Task only (no CPT / Cont. Order)
        if task._erp_is_one_time_job():
            self._link_cpt_project_on_lead(project)
            if hasattr(project, "_cpabooks_sync_shell_main_links"):
                project._cpabooks_sync_shell_main_links()
            return {
                "type": "ir.actions.act_window",
                "name": _("Task"),
                "res_model": "project.task",
                "res_id": task.id,
                "view_mode": "form",
                "views": [(False, "form")],
                "target": "current",
            }
        Contract = self.env["erp.service.contract"]
        _created_count, _linked_existing_count, touched_contracts, _summary = Contract._sync_contracts_from_tasks(
            task,
            match_existing=False,
        )
        task.invalidate_cache(["service_contract_id", "service_profile_contract_id"], task.ids)
        contract = task.service_contract_id or touched_contracts[:1]
        if not contract:
            contract = Contract.search([("crm_lead_id", "=", self.id)], order="id desc", limit=1)
        if not contract:
            raise UserError(_("CPT could not be created from the CRM task."))
        contract_updates = {}
        if not contract.source_project_id:
            contract_updates["source_project_id"] = project.id
        base_name = self._get_cpt_display_name(
            partner=partner,
            with_scope=True,
            scope=task.contract_scope_id,
            partners_partner=(
                task.erp_partners_partner_id
                if "erp_partners_partner_id" in task._fields
                else False
            ),
        )
        if "cpabooks_shell_label" in contract._fields and not (contract.cpabooks_shell_label or "").strip():
            contract_updates["cpabooks_shell_label"] = base_name
        if self.expected_revenue and not contract.contract_amount:
            contract_updates["contract_amount"] = self.expected_revenue
            contract_updates["invoice_value"] = self.expected_revenue
        if self.cpabooks_contract_start_date:
            contract_updates["contract_start_date"] = self.cpabooks_contract_start_date
            contract_updates["contract_initiated_date"] = self.cpabooks_contract_start_date
        if self.cpabooks_contract_end_date:
            contract_updates["contract_expiry_date"] = self.cpabooks_contract_end_date
        if contract_updates:
            contract.write(contract_updates)
        profile_contract = self._ensure_profile_contract_line(contract)
        project.with_context(skip_erp_service_rollup=True, skip_profile_link_sync=True).write({
            "service_contract_id": contract.id,
            "service_profile_contract_id": profile_contract.id,
        })
        task.with_context(skip_erp_service_rollup=True).write({
            "service_contract_id": contract.id,
            "service_profile_contract_id": profile_contract.id,
        })
        if not contract.billing_line_ids:
            contract.action_create_contract_orders()
        self._link_cpt_project_on_lead(project)
        project._cpabooks_sync_shell_main_links()
        return {
            "type": "ir.actions.act_window",
            "name": _("CPT"),
            "res_model": "erp.service.contract",
            "res_id": contract.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_contract_form_view").id, "form")],
            "target": "current",
        }
