# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


STEPS = [
    ("crm", "L1 CRM"),
    ("project", "L2 Project"),
    ("task", "L3 Task"),
    ("cpt", "L4 CPT Register"),
    ("cont_order", "L5 Cont. Order"),
    ("invoice", "Invoice"),
    ("payment", "Payment"),
]


class ErpSaleProcessflowWizard(models.TransientModel):
    _name = "erp.sale.processflow.wizard"
    _description = "Quotation Revise Pending Steps"

    sale_order_id = fields.Many2one("sale.order", required=False, ondelete="cascade")
    task_id = fields.Many2one("project.task", string="Task", ondelete="cascade")
    crm_lead_id = fields.Many2one("crm.lead", string="CRM", ondelete="cascade")
    cpt_id = fields.Many2one("erp.service.contract", string="CPT Register", ondelete="cascade")
    cont_order_id = fields.Many2one("erp.service.contract.line", string="Cont. Order", ondelete="cascade")
    step_key = fields.Selection(selection=STEPS, string="Current Step", default="crm")
    step_label = fields.Char(compute="_compute_step_ui")
    step_status = fields.Char(compute="_compute_step_ui")
    step_detail = fields.Text(compute="_compute_step_ui")
    step_summary_html = fields.Html(compute="_compute_step_ui", sanitize=False)
    one_time_job = fields.Boolean(compute="_compute_step_ui")
    is_last_step = fields.Boolean(compute="_compute_step_ui")
    has_payment_plan = fields.Boolean(
        string="Has Payment Plan",
        help="True only when the current step already has payment-plan lines (hide empty tables).",
    )
    assignee_user_id = fields.Many2one("res.users", string="Assign To")
    # Payment Plan — same columns for CRM / Task / CPT / Cont. Order; shown only when lines exist
    crm_payment_plan_line_ids = fields.One2many(
        related="crm_lead_id.payment_plan_line_ids",
        readonly=False,
        string="Payment Plan",
    )
    task_payment_plan_line_ids = fields.One2many(
        related="task_id.payment_plan_line_ids",
        readonly=False,
        string="Payment Plan",
    )
    cpt_payment_plan_line_ids = fields.One2many(
        related="cpt_id.payment_plan_line_ids",
        readonly=False,
        string="Payment Plan",
    )
    cont_payment_plan_line_ids = fields.One2many(
        related="cont_order_id.payment_plan_line_ids",
        readonly=False,
        string="Payment Plan",
    )
    billing_scope_id = fields.Many2one(
        "erp.service.contract.scope",
        string="Scope",
        help="Change Scope here, then Review/Fix on CRM or Task to save it.",
    )
    invoice_frequency = fields.Selection(
        selection=[
            ("monthly", "Monthly"),
            ("quarterly", "Quarterly"),
            ("quarterly_4m", "4 months"),
            ("stagger_1", "Stagger 1"),
            ("stagger_2", "Stagger 2"),
            ("stagger_3", "Stagger 3"),
            ("half_yearly", "Half Yearly"),
            ("yearly", "Yearly"),
            ("one_time", "One Time"),
        ],
        string="Invoice Frequency",
        help="Taken from Scope default; change Scope to refresh, or override here.",
    )
    crm_name = fields.Char(
        string="CRM Name",
        help="Editable CRM / opportunity name.",
    )
    project_name = fields.Char(
        string="Project Name",
        help="Editable project name.",
    )
    task_name = fields.Char(
        string="Task Name",
        help="Editable task name.",
    )
    task_partner_id = fields.Many2one(
        "res.partner",
        string="Partner Name",
        readonly=True,
    )
    task_partners_partner_id = fields.Many2one(
        "res.partner",
        string="Partner's Partner Name",
        help="Pick or create. Saved on the customer (Partners' Partner).",
    )
    task_amount = fields.Float(
        string="Task Amount (AED)",
        digits=(16, 2),
        readonly=True,
        help="Cont. Amount from the task.",
    )
    ref_name = fields.Char(
        string="Name",
        help="Reference name for CPT / Cont. Order / Invoice / Payment.",
    )
    amount = fields.Float(
        string="Amount (AED)",
        digits=(16, 2),
        help="Quotation / job amount for this step.",
    )
    step_date = fields.Date(
        string="Due Date",
        help="Task due date, or the Cont. Order due date. Invoice and payment steps use their own date.",
    )
    period_start = fields.Date(string="Start Date")
    period_end = fields.Date(string="End Date")
    payment_plan_amount = fields.Char(
        string="Payment Plan",
        compute="_compute_payment_plan_amount",
        store=True,
        readonly=False,
        help="Total of the current step's payment-plan lines; Amount (AED) when the step has none. "
        "Empty on CPT Register and Cont. Order.",
    )
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
    )
    step_title = fields.Char(string="Step", compute="_compute_step_ui")
    step_hint = fields.Char(string="Hint", compute="_compute_step_ui")

    last_message = fields.Char(readonly=True)


    def _normalize_invoice_frequency(self, freq):
        if not freq:
            return False
        freq = str(freq).strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "onetime": "one_time",
            "once": "one_time",
            "one": "one_time",
            "semi_annual": "half_yearly",
            "semi_annually": "half_yearly",
            "semiannual": "half_yearly",
            "halfyearly": "half_yearly",
        }
        freq = aliases.get(freq, freq)
        allowed = {k for k, _ in self._fields["invoice_frequency"].selection}
        return freq if freq in allowed else False

    def _frequency_from_scope(self, scope=None):
        scope = scope or self.billing_scope_id
        if not scope:
            return False
        raw = False
        if "default_invoice_frequency" in scope._fields:
            raw = scope.default_invoice_frequency
        return self._normalize_invoice_frequency(raw)

    @api.onchange("billing_scope_id")
    def _onchange_billing_scope_id(self):
        """When Scope changes, Invoice Frequency follows the scope default."""
        freq = self._frequency_from_scope(self.billing_scope_id)
        if freq:
            self.invoice_frequency = freq
        elif self.billing_scope_id:
            # clear stale monthly/etc when scope has no default
            self.invoice_frequency = False


    @api.depends("sale_order_id", "task_id", "step_key", "assignee_user_id")
    def _compute_step_ui(self):
        for wiz in self:
            order = wiz.sale_order_id
            if not order and wiz.task_id:
                wiz.one_time_job = bool(hasattr(wiz.task_id, "_erp_is_one_time_job") and wiz.task_id._erp_is_one_time_job())
                wiz.step_label = dict(STEPS).get(wiz.step_key, wiz.step_key)
                wiz.step_title = wiz.step_label
                hints = {
                    "crm": _("CRM name."),
                    "project": _("Project name."),
                    "task": "",
                    "cpt": "",
                    "cont_order": "",
                    "invoice": _("Invoice is created from the Cont. Order."),
                    "payment": _("Payment against the Cont. Order invoice."),
                }
                wiz.step_hint = hints.get(wiz.step_key, "")
                wiz.step_status = _("Task mode")
                wiz.step_detail = _("No quotation linked. CRM is optional; invoice and payment use the Cont. Order.")
                wiz.step_summary_html = "<p>%s</p>" % wiz.step_detail
                wiz.is_last_step = wiz.step_key == STEPS[-1][0]
                continue
            if not order:
                wiz.step_label = False
                wiz.step_status = False
                wiz.step_detail = False
                wiz.step_summary_html = False
                if "step_title" in wiz._fields:
                    wiz.step_title = False
                    wiz.step_hint = False
                wiz.one_time_job = False
                wiz.is_last_step = False
                continue
            wiz.one_time_job = order._erp_so_is_one_time()
            wiz.is_last_step = wiz.step_key == STEPS[-1][0]
            label = dict(STEPS).get(wiz.step_key, wiz.step_key)
            wiz.step_label = label
            wiz.step_title = label
            _hints = {
                "crm": "CRM Name",
                "project": "Project Name",
                "task": "",
                "cpt": "",
                "cont_order": "",
                "invoice": "From the Cont. Order",
                "payment": "Against the Cont. Order invoice",
            }
            wiz.step_hint = _hints.get(wiz.step_key, "")
            # Never auto-fill Amount on Payment (that was forcing 350 / second payment)
            if wiz.step_key != "payment" and not wiz.amount:
                wiz.amount = order.amount_total or 0.0
            status, detail = wiz._describe_step(wiz.step_key)
            wiz.step_status = status
            wiz.step_detail = detail
            try:
                wiz.step_summary_html = wiz._build_summary_html()
            except Exception:
                wiz.step_summary_html = "<p>Summary unavailable</p>"

    def _resolve_sale_order(self):
        self.ensure_one()
        if self.sale_order_id:
            return self.sale_order_id
        task = self.task_id
        if task and "cpabooks_sale_order_id" in task._fields and task.cpabooks_sale_order_id:
            self.sale_order_id = task.cpabooks_sale_order_id
            return self.sale_order_id
        if task and task.project_id:
            order = self.env["sale.order"].search([("project_id", "=", task.project_id.id)], order="id desc", limit=1)
            if order:
                self.sale_order_id = order.id
                return order
        return self.env["sale.order"]

    def _refresh_step_state(self):
        """Move current step to first incomplete (or keep / advance)."""
        self.ensure_one()
        order = self._resolve_sale_order()
        if not order and self.task_id:
            lead = self.crm_lead_id
            task = self.task_id
            if not lead and "crm_id" in task._fields:
                lead = task.crm_id
            if not lead and task.project_id and "crm_lead_id" in task.project_id._fields:
                lead = task.project_id.crm_lead_id
            if lead:
                self.crm_lead_id = lead.id
        order = self.sale_order_id
        # Assign To must match Assign User row (activity/task), not quotation salesperson
        self.assignee_user_id = self._resolve_assignee_user(order) or self.assignee_user_id or self.env.user
        if not order and self.task_id:
            if not self.billing_scope_id:
                self.billing_scope_id = self.task_id.contract_scope_id
            if not self.invoice_frequency and "cpabooks_shell_invoice_frequency" in self.task_id._fields:
                self.invoice_frequency = self._normalize_invoice_frequency(
                    self.task_id.cpabooks_shell_invoice_frequency
                )
        if not self.billing_scope_id and order:
            scope = False
            if "cpabooks_billing_scope_id" in order._fields and order.cpabooks_billing_scope_id:
                scope = order.cpabooks_billing_scope_id
            if not scope:
                task = order._erp_so_task() if hasattr(order, "_erp_so_task") else False
                if task:
                    scope = (
                        (task.contract_scope_id if "contract_scope_id" in task._fields else False)
                        or (task.cpabooks_shell_scope_id if "cpabooks_shell_scope_id" in task._fields else False)
                    )
            if not scope:
                lead = order._erp_so_crm() if hasattr(order, "_erp_so_crm") else False
                if lead and "erp_service_scope_id" in lead._fields:
                    scope = lead.erp_service_scope_id
            if scope:
                self.billing_scope_id = scope.id
        # Frequency: never wipe a value the user just set.
        # Load order: task override → existing wizard → scope default.
        if not self.invoice_frequency and order:
            task = order._erp_so_task() if hasattr(order, "_erp_so_task") else False
            freq = False
            if task and "cpabooks_shell_invoice_frequency" in task._fields:
                freq = self._normalize_invoice_frequency(task.cpabooks_shell_invoice_frequency)
            if not freq and self.billing_scope_id:
                freq = self._frequency_from_scope(self.billing_scope_id)
            if freq:
                self.invoice_frequency = freq
        elif not self.invoice_frequency and self.billing_scope_id:
            freq = self._frequency_from_scope(self.billing_scope_id)
            if freq:
                self.invoice_frequency = freq
        if order:
            lead = order._erp_so_crm() if hasattr(order, "_erp_so_crm") else False
            if lead:
                self.crm_lead_id = lead.id
            task = order._erp_so_task() if hasattr(order, "_erp_so_task") else False
            if task:
                self.task_id = task.id
            cpt = order._erp_so_contract() if hasattr(order, "_erp_so_contract") else False
            self.cpt_id = cpt.id if cpt else False
            cont = order._erp_so_cont_order() if hasattr(order, "_erp_so_cont_order") else False
            self.cont_order_id = cont.id if cont else False
        # Do not seed Amount from quotation total on Payment (user types pay amount)
        if order and not self.amount and self.step_key != "payment":
            self.amount = order.amount_total or 0.0
        if order and "currency_id" in order._fields and order.currency_id:
            self.currency_id = order.currency_id.id
        valid = dict(STEPS)
        if not self.step_key or self.step_key not in valid:
            self.step_key = STEPS[0][0]
        self._load_step_context_fields()
        self.has_payment_plan = self._step_has_payment_plan_lines()
        return True

    def _step_has_payment_plan_lines(self):
        """Only show Payment Plan block when the current step already has lines."""
        self.ensure_one()
        key = self.step_key
        if key == "crm":
            lead = self.crm_lead_id
            return bool(lead and lead.payment_plan_line_ids)
        if key == "task":
            task = self.task_id
            return bool(task and task.payment_plan_line_ids)
        if key == "cpt":
            cpt = self.cpt_id
            return bool(cpt and cpt.payment_plan_line_ids)
        if key == "cont_order":
            cont = self.cont_order_id
            return bool(cont and cont.payment_plan_line_ids)
        return False

    def _resolve_assignee_user(self, order=None):
        """Prefer activity / task assignee so Assign To matches the Assign User row."""
        self.ensure_one()
        order = order or self.sale_order_id
        if order and hasattr(order, "_erp_so_activities"):
            acts = order._erp_so_activities()
            open_acts = acts.filtered(
                lambda a: (getattr(a, "state", "") or "") not in ("done", "cancel")
            )
            primary = open_acts[:1] or acts[:1]
            if primary and primary.user_id:
                return primary.user_id
        task = self.task_id
        if not task and order and hasattr(order, "_erp_so_task"):
            task = order._erp_so_task()
        if task and task.user_id:
            return task.user_id
        if order and order.user_id:
            return order.user_id
        return self.env.user

    def _protocol_label(self):
        """P-6070 Isosystems (Audited Financials) — shared CPT / Cont / Activity label."""
        order = self.sale_order_id
        if order and hasattr(order, "_erp_so_protocol_label"):
            return (order._erp_so_protocol_label() or "").strip()
        if order and hasattr(order, "_erp_so_default_task_name"):
            return (order._erp_so_default_task_name() or "").strip()
        return ""

    def _cpt_register_name(self, contract=None):
        """CPT Register display: protocol job label (when CPT applies)."""
        return self._protocol_label()

    def _plain_doc_name(self, record):
        """Document number only. Amount stays on the Amount line."""
        if not record:
            return "—"
        name = (record.display_name or getattr(record, "name", None) or "").strip()
        if " | " in name:
            left, right = name.rsplit(" | ", 1)
            token = right.replace("AED", "").replace(",", "").strip()
            try:
                float(token)
                name = left.strip()
            except ValueError:
                pass
        return name or "—"

    def _wizard_cont_line(self):
        self.ensure_one()
        if self.cont_order_id:
            return self.cont_order_id
        task = self.task_id
        if task and hasattr(task, "_erp_pf_cont_order"):
            line = task._erp_pf_cont_order()
            if line:
                return line
        order = self.sale_order_id
        if order and hasattr(order, "_erp_so_cont_order"):
            return order._erp_so_cont_order()
        return self.env["erp.service.contract.line"]

    def _wizard_invoices(self):
        line = self._wizard_cont_line()
        if line and line.invoice_id:
            return line.invoice_id
        return self.env["account.move"]

    def _cont_order_name(self, line=None):
        """Cont. Order display: same protocol job label."""
        return self._protocol_label()

    def _activity_name(self, acts=None):
        """Activity display: protocol job label."""
        return self._protocol_label()

    def _fill_task_partners(self, task):
        """Partner, then that partner's Partners' Partner, on the task step."""
        self.ensure_one()
        partner = task.partner_id if task and "partner_id" in task._fields else False
        self.task_partner_id = partner.id if partner else False
        other = False
        if task and "erp_partners_partner_id" in task._fields:
            other = task.erp_partners_partner_id
        if not other and partner and "erp_partners_partner_id" in partner._fields:
            other = partner.erp_partners_partner_id
        self.task_partners_partner_id = other.id if other else False
        amount = task.service_amount if task and "service_amount" in task._fields else 0.0
        self.task_amount = amount or 0.0

    def _sync_task_partners_partner(self, task=None):
        """Save the picked Partner's Partner on the task (per task, not on the customer)."""
        self.ensure_one()
        order = self.sale_order_id
        task = task or self.task_id or (
            order._erp_so_task() if order and hasattr(order, "_erp_so_task") else False
        )
        if not task or "erp_partners_partner_id" not in task._fields:
            return ""
        wanted = self.task_partners_partner_id
        if not wanted or task.erp_partners_partner_id == wanted:
            return ""
        task.sudo().write({"erp_partners_partner_id": wanted.id})
        return _("Partner's Partner set to: %s") % wanted.display_name

    def _load_step_context_fields(self):
        """Fill the step-aware name + date from the record for the current step."""
        self.ensure_one()
        order = self.sale_order_id
        key = self.step_key
        today = fields.Date.context_today(self)
        if not order:
            task = self.task_id
            if task:
                if key == "project" and task.project_id:
                    self.project_name = task.project_id.name
                if key in ("task", "activity"):
                    self.task_name = task.name
                if key == "task":
                    self._fill_task_partners(task)
                    self.step_date = task.date_deadline or False
                elif key == "activity":
                    acts = self.env["mail.activity"].with_context(active_test=False).search([
                        ("res_model", "=", "project.task"),
                        ("res_id", "=", task.id),
                    ])
                    open_acts = acts.filtered(lambda act: (act.state or "") not in ("done", "cancel"))
                    primary = open_acts[:1] or acts[:1]
                    if primary and (primary.summary or "").strip():
                        self.task_name = primary.summary
                    self.step_date = (
                        (primary.date_deadline if primary else False)
                        or task.date_deadline
                        or False
                    )
                elif key == "assign":
                    self.assignee_user_id = task.user_id or self.assignee_user_id
                elif not self.step_date and key in ("invoice", "payment"):
                    self.step_date = today
                if key == "cpt":
                    contract = task._erp_pf_contract()
                    self.cpt_id = contract
                    self.ref_name = self._plain_doc_name(contract)
                    if contract:
                        self.amount = contract.contract_amount or 0.0
                        self.period_start = contract.contract_start_date or False
                        self.period_end = contract.contract_expiry_date or False
                elif key == "cont_order":
                    contract = task._erp_pf_contract()
                    line = contract.billing_line_ids[:1] if contract else False
                    self.cont_order_id = line
                    self.ref_name = self._plain_doc_name(line)
                    if line:
                        self.amount = line.amount or 0.0
                        self.step_date = line.invoice_due_date or False
                elif key == "invoice":
                    line = task._erp_pf_cont_order() if hasattr(task, "_erp_pf_cont_order") else False
                    self.cont_order_id = line
                    inv = line.invoice_id if line else False
                    self.ref_name = self._plain_doc_name(inv) if inv else self._plain_doc_name(line)
                    self.amount = (inv.amount_total if inv else (line.amount if line else 0.0)) or 0.0
                    self.step_date = (inv.invoice_date if inv else False) or (line.invoice_due_date if line else False) or False
                elif key == "payment":
                    line = task._erp_pf_cont_order() if hasattr(task, "_erp_pf_cont_order") else False
                    inv = line.invoice_id if line else False
                    self.ref_name = self._plain_doc_name(inv) if inv else "—"
                    self.amount = (
                        inv.amount_residual
                        if inv and inv.amount_residual >= inv.amount_total - 0.0001
                        else 0.0
                    )
                    self.step_date = False
            elif not self.step_date:
                self.step_date = today
            return
        if key == "crm":
            lead = self.crm_lead_id or (order._erp_so_crm() if hasattr(order, "_erp_so_crm") else False)
            if lead:
                self.crm_lead_id = lead.id
                self.crm_name = lead.name or lead.display_name or ""
                self.step_date = lead.date_deadline or today
            else:
                self.step_date = today
        elif key == "project":
            project = order._erp_so_project() if hasattr(order, "_erp_so_project") else False
            lead = self.crm_lead_id or (order._erp_so_crm() if hasattr(order, "_erp_so_crm") else False)
            wanted = self._wanted_project_name(project=project, lead=lead)
            if project:
                # Prefill CRM convention when project still has QT/SO quotation name
                bad = (
                    hasattr(order, "_erp_so_project_looks_like_quotation_name")
                    and order._erp_so_project_looks_like_quotation_name(project)
                )
                self.project_name = wanted if (bad and wanted) else (project.name or wanted or "")
                self.step_date = (
                    (project.date_start if "date_start" in project._fields else False)
                    or (project.date if "date" in project._fields else False)
                    or today
                )
            else:
                self.project_name = wanted or self.project_name or ""
                self.step_date = today
        elif key in ("task", "activity"):
            task = self.task_id or (order._erp_so_task() if hasattr(order, "_erp_so_task") else False)
            default_name = (
                order._erp_so_default_task_name()
                if order and hasattr(order, "_erp_so_default_task_name")
                else ""
            )
            if task:
                self.task_id = task.id
                bad = (
                    hasattr(order, "_erp_so_task_name_looks_bad")
                    and order._erp_so_task_name_looks_bad(task.name)
                )
                self.task_name = default_name if bad and default_name else (task.name or default_name or "")
                if key == "task":
                    self._fill_task_partners(task)
                if key == "activity":
                    acts = order._erp_so_activities() if hasattr(order, "_erp_so_activities") else False
                    primary = acts[:1] if acts else False
                    self.step_date = (primary.date_deadline if primary else False) or task.date_deadline or False
                    self.assignee_user_id = self._resolve_assignee_user(order)
                else:
                    self.step_date = task.date_deadline or False
            else:
                self.task_name = default_name or self.task_name or ""
                self.step_date = today
        elif key == "assign":
            task = order._erp_so_task() if hasattr(order, "_erp_so_task") else False
            self.step_date = (task.date_assign if task and "date_assign" in task._fields else False) or today
            self.assignee_user_id = self._resolve_assignee_user(order)
        elif key == "cpt":
            cpt = order._erp_so_contract() if hasattr(order, "_erp_so_contract") else False
            self.cpt_id = cpt.id if cpt else False
            self.ref_name = self._plain_doc_name(cpt)
            if cpt:
                self.amount = cpt.contract_amount or order.amount_total or 0.0
                self.period_start = cpt.contract_start_date or False
                self.period_end = cpt.contract_expiry_date or False
        elif key == "cont_order":
            cont = order._erp_so_cont_order() if hasattr(order, "_erp_so_cont_order") else False
            self.cont_order_id = cont.id if cont else False
            self.ref_name = self._plain_doc_name(cont)
            self.amount = (cont.amount if cont else 0.0) or 0.0
            self.step_date = (cont.invoice_due_date if cont else False) or False
        elif key == "invoice":
            invs = self._wizard_invoices()
            inv = invs[:1]
            line = self._wizard_cont_line()
            self.ref_name = self._plain_doc_name(inv) if inv else self._plain_doc_name(line)
            self.amount = (inv.amount_total if inv else (line.amount if line else 0.0)) or 0.0
            self.step_date = (inv.invoice_date if inv else False) or (line.invoice_due_date if line else False) or False
        elif key == "payment":
            info = (
                order._erp_so_payment_summary()
                if order and hasattr(order, "_erp_so_payment_summary")
                else {}
            )
            paid = float(info.get("paid") or 0.0)
            due = float(info.get("due") or 0.0)
            # Seed Amount only when nothing paid yet. After a partial payment, leave 0
            # so Save & Close does not silently pay the remaining balance.
            if not self.amount and paid <= 0.0001 and due > 0.0001:
                self.amount = due
            elif paid > 0.0001 and due > 0.0001 and not self.env.context.get("erp_pf_keep_pay_amount"):
                # Reopen after partial: do not keep a leftover amount that would re-pay
                if float(self.amount or 0.0) == due or float(self.amount or 0.0) <= 0.0001:
                    self.amount = 0.0
            if info.get("status_key") == "missing":
                self.ref_name = "—"
            else:
                self.ref_name = "Paid AED %.2f | Due AED %.2f" % (paid, due)
            pays = info.get("payments") or self._erp_so_payments()
            pay = pays[:1] if pays else False
            self.step_date = (pay.date if pay else False) or today
        else:
            self.step_date = today

    def _is_one_time_effective(self):
        """Wizard Frequency wins; else quotation/task effective frequency."""
        self.ensure_one()
        freq = self._normalize_invoice_frequency(self.invoice_frequency)
        if freq:
            return freq == "one_time"
        order = self.sale_order_id
        return bool(order and order._erp_so_is_one_time())

    def _first_pending_key(self):
        self.ensure_one()
        for key, _label in STEPS:
            if self._step_needs_action(key):
                return key
        return "payment"

    def _step_needs_action(self, key):
        order = self.sale_order_id
        one_time = self._is_one_time_effective()
        if key == "crm":
            return False
        if key == "project":
            project = order._erp_so_project()
            if not project:
                return True
            return bool(order._erp_so_crm()) and order._erp_so_project_looks_like_quotation_name(project)
        if key == "task":
            task = order._erp_so_task()
            if not task:
                return True
            if hasattr(order, "_erp_so_task_name_looks_bad") and order._erp_so_task_name_looks_bad(task.name):
                return True
            return False
        if key == "cpt":
            if one_time:
                return False
            return not bool(order._erp_so_contract())
        if key == "cont_order":
            return not bool(order._erp_so_cont_order())
        if key == "activity":
            acts = order._erp_so_activities()
            if acts:
                return False
            task = order._erp_so_task()
            if not task:
                return True
            return not bool(self.env["mail.activity"].sudo().with_context(active_test=False).search_count([
                ("res_model", "=", "project.task"),
                ("res_id", "=", task.id),
            ]))
        if key == "invoice":
            return not bool(self._erp_so_invoices())
        if key == "payment":
            if order and hasattr(order, "_erp_so_payment_summary"):
                info = order._erp_so_payment_summary()
                return info.get("status_key") != "paid"
            invs = self._erp_so_invoices().filtered(lambda m: m.move_type == "out_invoice")
            if not invs:
                return True
            unpaid = invs.filtered(lambda m: (m.payment_state or "") not in ("paid", "in_payment"))
            return bool(unpaid)
        if key == "assign":
            acts = order._erp_so_activities()
            if not acts:
                return True
            open_acts = acts.filtered(lambda a: (getattr(a, "state", "") or "") not in ("done", "cancel"))
            primary = open_acts[:1] or acts[:1]
            return not bool(primary.user_id)
        return False

    def _describe_step(self, key):
        order = self.sale_order_id
        one_time = self._is_one_time_effective()
        if key == "customer":
            if order.partner_id:
                return _("Done"), order.partner_id.display_name
            return _("Missing"), _("Set a customer on the quotation first.")
        if key == "crm":
            lead = order._erp_so_crm()
            if lead:
                return _("Linked"), getattr(lead, "enquiry_number", False) or lead.display_name
            return _("Optional"), _("CRM can be linked when needed.")
        if key == "project":
            project = order._erp_so_project()
            if not project:
                return _("Missing"), _("Create project using CRM naming (P-xxxx Customer).")
            if order._erp_so_project_looks_like_quotation_name(project):
                return _("Rename"), _(
                    "Project is named like the quotation (%s). Will rename to CRM convention."
                ) % (project.name,)
            return _("Linked"), project.display_name
        if key == "task":
            task = order._erp_so_task()
            if task:
                return _("Created"), task.display_name
            return _("Missing"), _("Create L3 Task from CRM / project.")
        if key == "cpt":
            if one_time:
                return _("N/A"), _("Skipped — one-time frequency (no CPT amount).")
            contract = order._erp_so_contract()
            if contract:
                return _("Linked"), self._cpt_register_name(contract) or contract.display_name
            return _("Missing"), _("Create L4 CPT Cont. Register.")
        if key == "cont_order":
            line = order._erp_so_cont_order()
            if line:
                return _("Linked"), self._cont_order_name(line) or line.display_name
            return _("Missing"), _("Create L5 Cont. Order / billing lines.")
        if key == "activity":
            acts = order._erp_so_activities()
            if acts:
                return _("Created"), self._activity_name(acts) or acts[:1].summary or _("Activity")
            return _("Missing"), _("Create L6 Activity on the task.")
        if key == "assign":
            user = self._resolve_assignee_user(order)
            if user:
                return _("Assigned"), user.display_name
            return _("Pending"), _("Assign activity to a user.")
        return _("Unknown"), ""

    def _build_summary_html(self):
        """Compact step list — name + status only."""
        self.ensure_one()
        order = self.sale_order_id
        rows = []
        for key, label in STEPS:
            if key in ("activity", "assign"):
                continue
            needs = self._step_needs_action(key)
            name = "—"
            status = "Pending" if needs else "OK"
            if key == "crm":
                lead = order._erp_so_crm() if order else False
                name = (getattr(lead, "enquiry_number", False) or lead.display_name) if lead else "—"
                status = "OK" if lead else "Optional"
            elif key == "project":
                project = order._erp_so_project() if order else False
                wanted = self._wanted_project_name(project=project)
                name = (self.project_name or wanted or (project.name if project else "")) or "—"
                if project and order._erp_so_crm() and order._erp_so_project_looks_like_quotation_name(project):
                    status = "Rename"
                    name = wanted or name
                else:
                    status = "OK" if project else "Missing"
            elif key == "task":
                task = order._erp_so_task() if order else False
                name = (self.task_name or (task.name if task else "")) or "—"
                if task and order and hasattr(order, "_erp_so_task_name_looks_bad") and order._erp_so_task_name_looks_bad(task.name):
                    status = "Rename"
                    name = self.task_name or (
                        order._erp_so_default_task_name() if hasattr(order, "_erp_so_default_task_name") else name
                    )
                else:
                    status = "OK" if task else "Missing"
            elif key == "cpt":
                if self._is_one_time_effective():
                    # One-time: no CPT name / amount
                    name = "—"
                    status = "Skip"
                    needs = False
                else:
                    cpt = order._erp_so_contract() if order else False
                    name = self._cpt_register_name(cpt) or "—"
                    status = "OK" if cpt else "Missing"
            elif key == "cont_order":
                co = order._erp_so_cont_order() if order else False
                name = self._cont_order_name(co) or "—"
                status = "OK" if co else "Missing"
            elif key == "activity":
                acts = order._erp_so_activities() if order else False
                name = self._activity_name(acts) or "—"
                status = "OK" if acts else "Missing"
            elif key == "assign":
                # Prefer wizard Assign To so the table matches the field above while editing
                assignee = self.assignee_user_id or (
                    self._resolve_assignee_user(order) if order else False
                )
                name = assignee.display_name if assignee else "—"
                status = "OK" if assignee else "Pending"
            elif key == "invoice":
                invs = self._erp_so_invoices()
                amt = self.amount or (order.amount_total if order else 0.0) or 0.0
                if invs:
                    name = "%s | AED %.2f" % (invs[:1].name, invs[:1].amount_total or amt)
                else:
                    name = "AED %.2f" % amt
                status = "OK" if invs else "Missing"
            elif key == "payment":
                info = (
                    order._erp_so_payment_summary()
                    if order and hasattr(order, "_erp_so_payment_summary")
                    else {}
                )
                if not info:
                    name = "—"
                    status = "Missing"
                else:
                    paid = float(info.get("paid") or 0.0)
                    due = float(info.get("due") or 0.0)
                    name = "Paid AED %.2f | Due AED %.2f" % (paid, due)
                    status = info.get("status_label") or "Unpaid"
            active = key == self.step_key
            cls = "o_erp_pf_wiz_active" if active else ""
            mark = "▶" if active else ""
            rows.append(
                "<tr class='%s'><td>%s %s</td><td>%s</td><td>%s</td></tr>"
                % (cls, mark, label, status, name)
            )
        return (
            "<table class='o_erp_pf_table' style='width:100%%'>"
            "<thead><tr><th>Step</th><th>Status</th><th>Name</th></tr></thead>"
            "<tbody>" + "".join(rows) + "</tbody></table>"
        )


    def action_save_and_next(self):
        """Save current step (including Assign To) then advance — replaces separate Save / Next."""
        return self.action_create_current_step()

    def action_create_current_step(self):
        self.ensure_one()
        # Mute mail/SMTP so wizard RPCs cannot hang and drop the web connection.
        self = self.with_context(
            mail_create_nosubscribe=True,
            mail_notrack=True,
            tracking_disable=True,
            mail_activity_quick_update=True,
        )
        order = self._resolve_sale_order() if hasattr(self, "_resolve_sale_order") else self.sale_order_id
        if not order:
            return self._save_task_only_step()
        key = self.step_key
        if self.assignee_user_id:
            self._write_assignee_if_set()
        # Assign step still creates the activity when that step is open.
        if key in ("assign", "activity") and self.assignee_user_id:
            self._ensure_assign()
        if key and key != "customer" and not self._step_needs_action(key):
            msgs = self._sync_step_edits(key)
            if msgs:
                self.last_message = " ".join([m for m in msgs if m])
            else:
                self.last_message = _("Step already complete: %s") % (self.step_label or key)
            if self.env.context.get("erp_pf_save_and_close"):
                return {"type": "ir.actions.act_window_close"}
            self._advance_after_create()
            return self._reopen()
        msg = ""
        if key == "crm":
            msg = self._ensure_crm()
        elif key == "project":
            msg = self._ensure_project()
        elif key == "task":
            msg = self._ensure_task()
        elif key == "cpt":
            msg = self._ensure_cpt()
        elif key == "cont_order":
            msg = self._ensure_cont_order()
        elif key == "activity":
            msg = self._ensure_activity()
        elif key == "assign":
            msg = self._ensure_assign()
        elif key == "invoice":
            msg = self._ensure_invoice()
        elif key == "payment":
            msg = self._ensure_payment()
            if isinstance(msg, dict):
                return msg
        else:
            msg = _("Nothing to do for this step.")
        # Persist step-aware name / scope / amount / frequency / date on Save
        extra = self._sync_step_edits(key)
        if extra:
            msg = ("%s | %s" % (msg, " ".join(extra))).strip(" |")
        self.last_message = msg
        if self.env.context.get("erp_pf_save_and_close"):
            return {"type": "ir.actions.act_window_close"}
        self._advance_after_create()
        return self._reopen()

    def action_save_and_close(self):
        """Last step: save current step (payment amount if entered) and close the wizard."""
        self.ensure_one()
        self = self.with_context(
            erp_pf_save_and_close=True,
            mail_create_nosubscribe=True,
            mail_notrack=True,
            tracking_disable=True,
            mail_activity_quick_update=True,
        )
        order = self._resolve_sale_order() if hasattr(self, "_resolve_sale_order") else self.sale_order_id
        key = self.step_key
        if key == "payment":
            # Only register when user typed an Amount. Amount 0 = close without paying more.
            pay_amt = float(self.amount or 0.0)
            if pay_amt > 0.0001 and (not order or self._step_needs_action("payment")):
                msg = self._ensure_payment()
                if isinstance(msg, dict):
                    return msg
                self.last_message = msg
            return {"type": "ir.actions.act_window_close"}
        res = self.action_create_current_step()
        if isinstance(res, dict) and res.get("type") == "ir.actions.act_window_close":
            return res
        if isinstance(res, dict) and res.get("res_model") and res.get("res_model") != self._name:
            return res
        return {"type": "ir.actions.act_window_close"}

    def _sync_step_edits(self, key):
        """Save only what belongs to the current step (+ shared scope/amount/freq/date)."""
        self.ensure_one()
        msgs = []
        if key in ("crm", "project", "task", "activity", "cpt", "cont_order") and (
            self.billing_scope_id or self.invoice_frequency
        ):
            msgs.append(self._sync_billing_scope())
        if key == "crm" and self.crm_name:
            msgs.append(self._sync_crm_name())
        if key == "project" and self.project_name:
            msgs.append(self._sync_project_name())
        if key in ("task", "activity") and self.task_name:
            msgs.append(self._sync_task_name())
        if key == "task":
            msgs.append(self._sync_task_partners_partner())
        if key in ("cpt", "cont_order"):
            # Repair names previously forced to the task job label
            msgs.append(self._sync_cpt_cont_names())
        if key in ("assign", "activity") and self.assignee_user_id:
            msgs.append(self._ensure_assign())
        if self.step_date:
            msgs.append(self._sync_step_date(key))
        if key in ("crm", "task", "cpt", "cont_order"):
            msgs.append(self._sync_payment_plan_dates(key))
        return [m for m in msgs if m]

    @api.depends("step_key", "amount", "crm_lead_id", "task_id", "cpt_id", "cont_order_id")
    def _compute_payment_plan_amount(self):
        for wiz in self:
            if wiz.step_key in ("cpt", "cont_order"):
                wiz.payment_plan_amount = False
                continue
            lines = wiz._current_payment_plan_lines()
            total = sum(lines.mapped("esd_amount")) if lines else wiz.amount
            wiz.payment_plan_amount = "%.2f" % (total or 0.0)

    def _current_payment_plan_lines(self, key=None):
        """Payment-plan lines for the active CRM / Task / CPT / Cont. Order step."""
        self.ensure_one()
        key = key or self.step_key
        if key == "crm":
            return self.crm_lead_id.payment_plan_line_ids if self.crm_lead_id else self.env["erp.document.payment.plan.line"]
        if key == "task":
            return self.task_id.payment_plan_line_ids if self.task_id else self.env["erp.document.payment.plan.line"]
        if key == "cpt":
            return self.cpt_id.payment_plan_line_ids if self.cpt_id else self.env["erp.document.payment.plan.line"]
        if key == "cont_order":
            return (
                self.cont_order_id.payment_plan_line_ids
                if self.cont_order_id
                else self.env["erp.document.payment.plan.line"]
            )
        return self.env["erp.document.payment.plan.line"]

    def _sync_payment_plan_dates(self, key=None):
        """No date column in wizard — stamp every plan line with the document Date."""
        self.ensure_one()
        key = key or self.step_key
        d = self.step_date
        if not d:
            return ""
        lines = self._current_payment_plan_lines(key)
        if not lines:
            return ""
        to_fix = lines.filtered(lambda l: l.esd_payment_date != d)
        if to_fix:
            to_fix.sudo().with_context(mail_notrack=True, tracking_disable=True).write(
                {"esd_payment_date": d}
            )
            return _("Payment plan date set to %s.") % d
        return ""

    def action_step_back(self):
        self.ensure_one()
        keys = [k for k, _ in STEPS]
        if self.task_id and self.step_key == "project":
            self.last_message = _("Already on first step (L2 Project).")
            return self._reopen()
        if self.step_key in keys:
            idx = keys.index(self.step_key)
            if idx > 0:
                self.step_key = keys[idx - 1]
                self.last_message = _("Back to %s.") % dict(STEPS).get(self.step_key)
            else:
                self.last_message = _("Already on first step (L1 CRM).")
        else:
            self.step_key = STEPS[0][0]
        return self._reopen()


    def action_skip_step(self):
        """Do not create or save this step. Drop unsaved edits and open the next step."""
        self.ensure_one()
        keys = [k for k, _ in STEPS]
        skipped_key = self.step_key
        skipped_label = dict(STEPS).get(skipped_key) or skipped_key
        if skipped_key not in keys:
            self.step_key = STEPS[0][0]
            self.last_message = _("Skipped %s. Nothing was created or saved for this step.") % skipped_label
            return self._reopen()
        idx = keys.index(skipped_key)
        if idx + 1 >= len(keys):
            return {"type": "ir.actions.act_window_close"}
        self.step_key = keys[idx + 1]
        self.last_message = _("Skipped %s. Nothing was created or saved for this step.") % skipped_label
        return self._reopen()

    def action_next_step(self):
        return self.action_skip_step()

    def _save_task_only_step(self):
        self.ensure_one()
        task = self.task_id
        if not task:
            raise UserError(_("Open Revise Pending Steps from a quotation or task."))
        key = self.step_key
        if key == "crm":
            self.last_message = _("CRM is optional and can be linked from the task.")
        elif key == "project":
            if not task.project_id:
                raise UserError(_("Link a project to the task before continuing."))
            name = (self.project_name or "").strip()
            if name and task.project_id.name != name:
                task.project_id.write({"name": name})
            self.last_message = _("Project ready: %s") % task.project_id.display_name
        elif key == "task":
            updates = {}
            name = (self.task_name or "").strip()
            if name and task.name != name:
                updates["name"] = name
            if self.step_date:
                updates["date_deadline"] = self.step_date
            if updates:
                task.write(updates)
            self._sync_task_partners_partner(task)
            if self.billing_scope_id or self.invoice_frequency:
                self._sync_billing_scope()
            self.last_message = _("Task ready: %s") % task.display_name
        elif key in ("cpt", "cont_order"):
            if key == "cont_order" and task._erp_is_one_time_job():
                line = task._erp_pf_ensure_one_time_cont_order()
                contract = line.contract_id
            else:
                contract = task._erp_pf_contract()
                if not contract:
                    task.action_cpt_create_contract_step()
                    contract = task._erp_pf_contract()
                if not contract:
                    raise UserError(_("CPT could not be created from this task."))
                line = contract.billing_line_ids[:1]
                if key == "cont_order" and not line:
                    contract.action_create_contract_orders()
                    line = contract.billing_line_ids[:1]
                    if not line:
                        raise UserError(_("Cont. Order could not be created from this task."))
            self._apply_contract_header(contract)
            if key == "cont_order":
                self._apply_cont_line(line)
                self.last_message = _("Cont. Order ready: %s") % self.ref_name
            else:
                self.last_message = _("CPT ready: %s") % self.ref_name
        elif key == "invoice":
            self._invoice_from_cont_order()
        elif key == "payment":
            msg = self._ensure_payment()
            if isinstance(msg, dict):
                return msg
            self.last_message = msg
        elif key == "activity":
            acts = self.env["mail.activity"].with_context(active_test=False).search([
                ("res_model", "=", "project.task"), ("res_id", "=", task.id),
            ])
            summary = (self.task_name or "").strip() or task.display_name
            due = self.step_date or task.date_deadline or fields.Date.context_today(self)
            if not acts:
                Activity = self.env["mail.activity"]
                vals = {
                    "res_model_id": self.env["ir.model"]._get_id("project.task"),
                    "res_id": task.id,
                    "res_model": "project.task",
                    "summary": summary,
                    "user_id": (task.user_id or self.env.user).id,
                    "date_deadline": due,
                }
                activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
                if activity_type:
                    vals["activity_type_id"] = activity_type.id
                acts = Activity.create(vals)
            else:
                open_acts = acts.filtered(lambda act: act.state not in ("done", "cancel")) or acts
                open_acts.write({"summary": summary, "date_deadline": due})
            self.last_message = _("Activity ready: %s") % summary
        elif key == "assign":
            acts = self.env["mail.activity"].with_context(active_test=False).search([
                ("res_model", "=", "project.task"), ("res_id", "=", task.id),
            ])
            if self.assignee_user_id:
                open_acts = acts.filtered(lambda act: act.state not in ("done", "cancel"))
                if open_acts:
                    open_acts.write({"user_id": self.assignee_user_id.id})
                if task.user_id != self.assignee_user_id:
                    task.write({"user_id": self.assignee_user_id.id})
            self.last_message = _("Assigned: %s") % (
                self.assignee_user_id.display_name if self.assignee_user_id else task.user_id.display_name or ""
            )
        else:
            raise UserError(_("Unknown processflow step: %s") % key)
        if self.env.context.get("erp_pf_save_and_close"):
            return {"type": "ir.actions.act_window_close"}
        self._advance_after_create()
        return self._reopen()


    def _bootstrap_from_task_crm(self):
        """Create available task steps without requiring a CRM or quotation."""
        self.ensure_one()
        task = self.task_id
        if not task:
            raise UserError(_("Open Revise Pending Steps from a quotation or task."))
        if task._erp_is_one_time_job():
            task._erp_pf_ensure_one_time_cont_order()
        else:
            contract = task._erp_pf_contract()
            if not contract:
                task.action_cpt_create_contract_step()
                contract = task._erp_pf_contract()
            if not contract:
                raise UserError(_("CPT could not be created from this task."))
            if not contract.billing_line_ids:
                contract.action_create_contract_orders()
            if not contract.billing_line_ids:
                raise UserError(_("Cont. Order could not be created from this task."))
        # seed activity if missing
        existing_activities = self.env["mail.activity"].with_context(active_test=False).search_count([
            ("res_model", "=", "project.task"),
            ("res_id", "=", task.id),
        ])
        if not existing_activities:
            Activity = self.env["mail.activity"]
            model_id = self.env["ir.model"]._get_id("project.task")
            act_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
            vals = {
                "res_model_id": model_id,
                "res_id": task.id,
                "res_model": "project.task",
                "summary": task.display_name,
                "user_id": (self.assignee_user_id or self.env.user).id,
                "date_deadline": self.step_date or task.date_deadline or fields.Date.context_today(self),
            }
            if act_type:
                vals["activity_type_id"] = act_type.id
            Activity.create(vals)
        return _("Task steps processed. Use the Cont. Order to process invoice and payment steps.")

    def action_create_all_pending(self):
        """Revise all pending steps in order (auto)."""
        self.ensure_one()
        self = self.with_context(
            mail_create_nosubscribe=True,
            mail_notrack=True,
            tracking_disable=True,
            mail_activity_quick_update=True,
        )
        order = self._resolve_sale_order() if hasattr(self, "_resolve_sale_order") else self.sale_order_id
        if not order:
            self.last_message = self._bootstrap_from_task_crm()
            return self._reopen()
        messages = []
        handlers = {
            "customer": lambda: _("Customer already set.") if self.sale_order_id.partner_id else (_ for _ in ()).throw(UserError(_("Set the Customer on the quotation first."))),
            "crm": self._ensure_crm,
            "project": self._ensure_project,
            "task": self._ensure_task,
            "cpt": self._ensure_cpt,
            "cont_order": self._ensure_cont_order,
            "activity": self._ensure_activity,
            "assign": self._ensure_assign,
            "invoice": self._ensure_invoice,
            "payment": self._ensure_payment,
        }
        for _i in range(len(STEPS) + 3):
            if not any(self._step_needs_action(k) for k, _ in STEPS):
                break
            key = self._first_pending_key()
            self.step_key = key
            try:
                msg = handlers[key]()
                messages.append(msg)
                self.last_message = msg
                # Avoid re-running same step forever if detection lags
                if key in ("activity", "assign") and not self._step_needs_action(key):
                    pass
                elif key == "activity" and msg and "Created activity" in msg:
                    # force move on
                    pass
            except UserError as exc:
                self.last_message = str(exc)
                return self._reopen()
        self.last_message = _("Finished: %s") % (" | ".join([m for m in messages if m]) or _("nothing pending"))
        self._refresh_step_state()
        return self._reopen()

    def _advance_after_create(self):
        """Move to the next step in fixed sequence (top → bottom)."""
        keys = [k for k, _ in STEPS]
        if self.step_key in keys:
            idx = keys.index(self.step_key)
            if idx + 1 < len(keys):
                self.step_key = keys[idx + 1]

    def _reopen(self):
        self.ensure_one()
        self._refresh_step_state()
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise Pending Steps"),
            "res_model": "erp.sale.processflow.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": dict(self.env.context),
        }

    def _sync_crm_name(self):
        self.ensure_one()
        order = self.sale_order_id
        lead = self.crm_lead_id or (order._erp_so_crm() if order and hasattr(order, "_erp_so_crm") else False)
        name = (self.crm_name or "").strip()
        if not lead:
            return _("No CRM to rename yet.")
        if not name:
            return _("Enter a CRM Name, then save.")
        if (lead.name or "").strip() == name:
            return _("CRM name already: %s") % name
        lead.sudo().with_context(mail_notrack=True, tracking_disable=True).write({"name": name})
        self.crm_lead_id = lead.id
        return _("CRM renamed to: %s") % name

    def _name_looks_like_quotation(self, name):
        n = (name or "").strip().upper()
        return n.startswith("QT/") or n.startswith("SO/") or n.startswith("S0/")

    def _wanted_project_name(self, project=None, lead=None):
        """CRM convention project name (P-xxxx Partner), never the quotation number."""
        self.ensure_one()
        order = self.sale_order_id
        lead = lead or self.crm_lead_id
        if not lead and order and hasattr(order, "_erp_so_crm"):
            lead = order._erp_so_crm()
        if not project and order and hasattr(order, "_erp_so_project"):
            project = order._erp_so_project()
        typed = (self.project_name or "").strip()
        if typed and not self._name_looks_like_quotation(typed):
            return typed
        # Keep an existing proper project name
        if project and not self._name_looks_like_quotation(project.name):
            return (project.name or "").strip()
        if lead and hasattr(lead, "_cpabooks_cpt_base_name"):
            try:
                base = (lead._cpabooks_cpt_base_name(project=False) or "").strip()
            except Exception:
                base = ""
            if base:
                return base
        return typed

    def _sync_project_name(self):
        self.ensure_one()
        order = self.sale_order_id
        project = order._erp_so_project() if order and hasattr(order, "_erp_so_project") else False
        name = self._wanted_project_name(project=project)
        self.project_name = name
        if not project:
            return _("No project to rename yet.")
        if not name:
            return _("Enter a Project Name, then save.")
        if (project.name or "").strip() == name:
            return _("Project name already: %s") % name
        project.sudo().with_context(mail_notrack=True, tracking_disable=True).write({"name": name})
        return _("Project renamed to: %s") % name

    def _sync_task_name(self):
        self.ensure_one()
        order = self.sale_order_id
        task = self.task_id or (order._erp_so_task() if order and hasattr(order, "_erp_so_task") else False)
        name = (self.task_name or "").strip()
        if not task:
            return _("No task to rename yet.")
        if not name:
            return _("Enter a Task Name, then save.")
        if (task.name or "").strip() == name:
            return _("Task name already: %s") % name
        task.sudo().with_context(mail_notrack=True, tracking_disable=True).write({"name": name})
        self.task_id = task.id
        return _("Task renamed to: %s") % name

    def _sync_step_date(self, key=None):
        """Write Date onto the record that owns the current step."""
        self.ensure_one()
        key = key or self.step_key
        d = self.step_date
        if not d:
            return ""
        order = self.sale_order_id
        if not order:
            return ""
        if key == "crm":
            lead = self.crm_lead_id or (order._erp_so_crm() if hasattr(order, "_erp_so_crm") else False)
            if lead and "date_deadline" in lead._fields and lead.date_deadline != d:
                lead.sudo().with_context(mail_notrack=True, tracking_disable=True).write({"date_deadline": d})
                return _("CRM date saved.")
        elif key == "project":
            project = order._erp_so_project() if hasattr(order, "_erp_so_project") else False
            if project:
                vals = {}
                if "date_start" in project._fields and project.date_start != d:
                    vals["date_start"] = d
                elif "date" in project._fields and project.date != d:
                    vals["date"] = d
                if vals:
                    project.sudo().write(vals)
                    return _("Project date saved.")
        elif key == "task":
            task = self.task_id or (order._erp_so_task() if hasattr(order, "_erp_so_task") else False)
            if task and "date_deadline" in task._fields and task.date_deadline != d:
                task.sudo().with_context(mail_notrack=True, tracking_disable=True).write({"date_deadline": d})
                return _("Task date saved.")
        elif key == "activity":
            acts = order._erp_so_activities() if hasattr(order, "_erp_so_activities") else False
            open_acts = acts.filtered(lambda a: (getattr(a, "state", "") or "") not in ("done", "cancel")) if acts else acts
            targets = open_acts or acts
            if targets:
                to_write = targets.filtered(lambda a: a.date_deadline != d)
                if to_write:
                    to_write.with_context(mail_activity_quick_update=True, mail_notrack=True).write(
                        {"date_deadline": d}
                    )
                    return _("Activity date saved.")
        elif key == "invoice":
            invs = self._erp_so_invoices().filtered(lambda m: m.state == "draft")
            if invs:
                invs.write({"invoice_date": d})
                return _("Invoice date saved.")
        return ""


    def _sync_billing_scope(self):
        """Write Scope + Frequency to quotation, CRM, task, project."""
        self.ensure_one()
        scope = self.billing_scope_id
        freq = self._normalize_invoice_frequency(self.invoice_frequency) or self._frequency_from_scope()
        if not scope and not freq:
            return _("Set Scope and/or Invoice Frequency in this wizard, then Review/Fix.")
        order = self.sale_order_id
        msgs = []
        if order and scope and "cpabooks_billing_scope_id" in order._fields:
            if order.cpabooks_billing_scope_id != scope:
                order.sudo().write({"cpabooks_billing_scope_id": scope.id})
            msgs.append(_("Quotation scope"))
        lead = order._erp_so_crm() if order and hasattr(order, "_erp_so_crm") else False
        if lead and scope:
            lead_vals = {}
            if "erp_service_scope_id" in lead._fields and lead.erp_service_scope_id != scope:
                lead_vals["erp_service_scope_id"] = scope.id
            if lead_vals:
                lead.sudo().write(lead_vals)
            if "erp_service_scope_ids" in lead._fields and scope not in lead.erp_service_scope_ids:
                lead.sudo().write({"erp_service_scope_ids": [(4, scope.id)]})
            msgs.append(_("CRM scope"))
        period_map = {
            "monthly": "month",
            "quarterly": "quarter",
            "yearly": "year",
            "half_yearly": "half_year",
            "one_time": "once",
        }
        task = order._erp_so_task() if order and hasattr(order, "_erp_so_task") else self.task_id
        if task:
            vals = {}
            if scope:
                if "contract_scope_id" in task._fields and task.contract_scope_id != scope:
                    vals["contract_scope_id"] = scope.id
                if "cpabooks_shell_scope_id" in task._fields and task.cpabooks_shell_scope_id != scope:
                    vals["cpabooks_shell_scope_id"] = scope.id
            if freq and "cpabooks_shell_invoice_frequency" in task._fields:
                vals["cpabooks_shell_invoice_frequency"] = freq
            # Keep period in sync so one-time skip follows Frequency (not stuck on once)
            if freq and "period" in task._fields and freq in period_map:
                vals["period"] = period_map[freq]
            if vals:
                task.sudo().with_context(mail_notrack=True, tracking_disable=True).write(vals)
                msgs.append(_("Task"))
        project = order._erp_so_project() if order and hasattr(order, "_erp_so_project") else (task.project_id if task else False)
        if project:
            pvals = {}
            if scope and "cpabooks_shell_scope_id" in project._fields and project.cpabooks_shell_scope_id != scope:
                pvals["cpabooks_shell_scope_id"] = scope.id
            if freq and "cpabooks_shell_invoice_frequency" in project._fields:
                pvals["cpabooks_shell_invoice_frequency"] = freq
            if pvals:
                project.sudo().write(pvals)
                msgs.append(_("Project"))
        bits = []
        if scope:
            bits.append(scope.display_name)
        if freq:
            bits.append(freq)
        return _("Saved %s on: %s") % (", ".join(bits) or "—", ", ".join(msgs) or "—")


    def _ensure_crm(self):
        order = self.sale_order_id
        lead = order._erp_so_crm()
        if lead:
            if "cpabooks_sale_order_id" in lead._fields and not lead.cpabooks_sale_order_id:
                lead.cpabooks_sale_order_id = order.id
            return _("CRM already linked: %s") % lead.display_name

        partner = order._cpabooks_erp_commercial_partner()
        if not partner:
            raise UserError(_("Set a customer on the quotation before creating CRM."))

        amount = order._cpabooks_erp_service_amount()
        vals = {
            "name": order._cpabooks_erp_display_title(),
            "type": "opportunity",
            "partner_id": partner.id,
            "expected_revenue": amount,
            "user_id": order.user_id.id or self.env.user.id,
        }
        if "cpabooks_sale_order_id" in self.env["crm.lead"]._fields:
            vals["cpabooks_sale_order_id"] = order.id
        if order.cpabooks_billing_scope_id and "erp_service_scope_id" in self.env["crm.lead"]._fields:
            vals["erp_service_scope_id"] = order.cpabooks_billing_scope_id.id
            vals["erp_service_scope_ids"] = [(4, order.cpabooks_billing_scope_id.id)]
        if "team_id" in order._fields and order.team_id:
            vals["team_id"] = order.team_id.id

        lead = self.env["crm.lead"].with_context(cpabooks_sale_order_create=True).create(vals)
        order.write({"opportunity_id": lead.id})
        return _("Created CRM: %s") % lead.display_name

    def _ensure_project(self):
        order = self.sale_order_id
        lead = order._erp_so_crm()
        if not lead:
            project = order._erp_so_project()
            if project:
                return _("Project ready: %s") % project.display_name
            partner = order._cpabooks_erp_commercial_partner()
            if not partner:
                raise UserError(_("Set a customer on the quotation before creating a project."))
            name = (self.project_name or "").strip() or partner.display_name
            project = self.env["project.project"].create({"name": name, "partner_id": partner.id})
            order.write({"project_id": project.id})
            if "cust_project_id" in order._fields:
                order.cust_project_id = project.id
            if "cpabooks_sale_order_id" in project._fields:
                project.cpabooks_sale_order_id = order.id
            self.project_name = project.name
            return _("Created project: %s") % project.display_name

        partner = order._cpabooks_erp_commercial_partner() or lead.partner_id
        project = order._erp_so_project()
        wanted = self._wanted_project_name(project=project, lead=lead)

        # Create via CRM helper (correct naming)
        if not project:
            project = lead._ensure_project_for_cpt(partner)
            order.write({"project_id": project.id})
            if "cust_project_id" in order._fields:
                order.cust_project_id = project.id
            if "cpabooks_sale_order_id" in project._fields:
                project.cpabooks_sale_order_id = order.id
            # Force CRM convention name even if helper left a QT-style name
            if wanted and (project.name or "").strip() != wanted:
                project.sudo().with_context(mail_notrack=True, tracking_disable=True).write(
                    {"name": wanted}
                )
            self.project_name = wanted or project.name
            return _("Created project: %s") % project.display_name

        # Link CRM + rename if QT-style name (or wizard/CRM wanted name differs)
        updates = {}
        if not project.crm_lead_id:
            updates["crm_lead_id"] = lead.id
        if "crm_id" in project._fields and not project.crm_id:
            updates["crm_id"] = lead.id
        if not project.partner_id and partner:
            updates["partner_id"] = partner.id
        if "cpabooks_sale_order_id" in project._fields and not project.cpabooks_sale_order_id:
            updates["cpabooks_sale_order_id"] = order.id

        cur = (project.name or "").strip()
        typed = (self.project_name or "").strip()
        if wanted and cur != wanted and not self._name_looks_like_quotation(wanted):
            # Rename QT/SO-style → CRM convention, or apply user-typed proper name
            if (
                order._erp_so_project_looks_like_quotation_name(project)
                or self._name_looks_like_quotation(cur)
                or (
                    typed
                    and not self._name_looks_like_quotation(typed)
                    and typed == wanted
                )
            ):
                updates["name"] = wanted

        if updates:
            project.sudo().with_context(mail_notrack=True, tracking_disable=True).write(updates)
        if order and order.project_id != project:
            order.project_id = project.id
        if order and "cust_project_id" in order._fields:
            order.cust_project_id = project.id
        self.project_name = (project.name or wanted or "").strip()
        return _("Project ready: %s") % project.display_name

    def _ensure_task(self):
        order = self.sale_order_id
        lead = order._erp_so_crm()
        project = order._erp_so_project()
        if not project or (lead and order._erp_so_project_looks_like_quotation_name(project)):
            self._ensure_project()
            project = order._erp_so_project()
        if not project:
            raise UserError(_("Project is required before creating the task."))

        task = order._erp_so_task()
        if not task:
            if lead:
                task = lead._ensure_task_for_cpt(project)
            else:
                name = (self.task_name or "").strip() or order._cpabooks_erp_display_title()
                task = self.env["project.task"].create({
                    "name": name,
                    "project_id": project.id,
                    "partner_id": project.partner_id.id,
                })
        updates = {}
        if "cpabooks_sale_order_id" in task._fields and not task.cpabooks_sale_order_id:
            updates["cpabooks_sale_order_id"] = order.id
        if order.cpabooks_billing_scope_id and not task.contract_scope_id:
            updates["contract_scope_id"] = order.cpabooks_billing_scope_id.id
        amount = order._cpabooks_erp_service_amount()
        if amount and not task.service_amount:
            updates["service_amount"] = amount
        # Default / fix name: Project - (CRM title)
        wanted = (self.task_name or "").strip() or (
            order._erp_so_default_task_name() if hasattr(order, "_erp_so_default_task_name") else ""
        )
        if wanted and (
            not (task.name or "").strip()
            or (hasattr(order, "_erp_so_task_name_looks_bad") and order._erp_so_task_name_looks_bad(task.name))
            or (self.task_name and (task.name or "").strip() != wanted)
        ):
            updates["name"] = wanted
            self.task_name = wanted
        if updates:
            task.write(updates)

        # set shell frequency from scope when available
        if order.cpabooks_billing_scope_id and "cpabooks_shell_invoice_frequency" in task._fields:
            freq = order.cpabooks_billing_scope_id.default_invoice_frequency
            if freq and not task.cpabooks_shell_invoice_frequency:
                task.cpabooks_shell_invoice_frequency = freq
        return _("Task ready: %s") % task.display_name

    def _sync_cpt_cont_names(self):
        """CPT / Cont. Order labels follow protocol: P-6070 Isosystems (Audited Financials)."""
        self.ensure_one()
        order = self.sale_order_id
        if not order or self._is_one_time_effective():
            return ""
        label = self._protocol_label()
        if not label:
            return ""
        msgs = []
        contract = order._erp_so_contract() if hasattr(order, "_erp_so_contract") else False
        if contract:
            self.cpt_id = contract.id
            if "cpabooks_shell_label" in contract._fields:
                shell = (contract.cpabooks_shell_label or "").strip()
                if shell != label:
                    contract.sudo().with_context(
                        mail_notrack=True, tracking_disable=True
                    ).write({"cpabooks_shell_label": label})
                    msgs.append(_("CPT Register"))
        line = order._erp_so_cont_order() if hasattr(order, "_erp_so_cont_order") else False
        if line:
            self.cont_order_id = line.id
            cur = (line.name or "").strip()
            if cur != label:
                line.sudo().with_context(
                    mail_notrack=True, tracking_disable=True
                ).write({"name": label})
                msgs.append(_("Cont. Order"))
        if not msgs:
            return ""
        return _("Named %s: %s") % (", ".join(msgs), label)

    def _ensure_cpt(self):
        order = self.sale_order_id
        # Persist frequency first so skip/create uses the value on screen
        if self.invoice_frequency or self.billing_scope_id:
            self._sync_billing_scope()
        if self._is_one_time_effective():
            return _("Skipped CPT — one-time frequency (amount left empty).")
        task = order._erp_so_task()
        if not task:
            self._ensure_task()
            task = order._erp_so_task()
        if not task:
            raise UserError(_("Task is required before creating CPT."))
        Contract = self.env["erp.service.contract"]
        Contract._sync_contracts_from_tasks(task, match_existing=False)
        task.invalidate_cache()
        contract = task.service_contract_id or order._erp_so_contract()
        if not contract:
            raise UserError(_("CPT could not be created."))
        if "cpabooks_sale_order_id" in contract._fields and not contract.cpabooks_sale_order_id:
            contract.cpabooks_sale_order_id = order.id
        rename = self._sync_cpt_cont_names()
        self.cpt_id = contract.id
        label = self._cpt_register_name(contract) or contract.display_name
        msg = _("CPT ready: %s") % label
        if rename:
            msg = "%s %s" % (msg, rename)
        return msg

    def _ensure_cont_order(self):
        order = self.sale_order_id
        if self.invoice_frequency or self.billing_scope_id:
            self._sync_billing_scope()
        if self._is_one_time_effective():
            task = order._erp_so_task() if order and hasattr(order, "_erp_so_task") else False
            if not task or not hasattr(task, "_erp_pf_ensure_one_time_cont_order"):
                raise UserError(_("Task is required before a one-time Cont. Order."))
            line = task._erp_pf_ensure_one_time_cont_order()
            self.cont_order_id = line.id
            if line.contract_id:
                self.cpt_id = line.contract_id.id
            label = self._cont_order_name(line) or line.display_name
            return _("Cont. Order ready: %s") % label
        contract = order._erp_so_contract()
        if not contract:
            self._ensure_cpt()
            contract = order._erp_so_contract()
        if not contract:
            raise UserError(_("CPT is required before Cont. Order."))
        if not contract.billing_line_ids:
            contract.action_create_contract_orders()
        line = contract.billing_line_ids[:1]
        if not line:
            raise UserError(_("Cont. Order could not be created."))
        rename = self._sync_cpt_cont_names()
        self.cont_order_id = line.id
        label = self._cont_order_name(line) or line.display_name
        msg = _("Cont. Order ready: %s") % label
        if rename:
            msg = "%s %s" % (msg, rename)
        return msg

    def _ensure_activity(self):
        order = self.sale_order_id
        task = order._erp_so_task()
        if not task:
            self._ensure_task()
            task = order._erp_so_task()
        if not task:
            raise UserError(_("Task is required before creating an activity."))
        task.invalidate_cache()
        acts = order._erp_so_activities()
        if not acts:
            # direct search fallback (all_activity_ids may lag)
            acts = self.env["mail.activity"].sudo().with_context(active_test=False).search([
                ("res_model", "=", "project.task"),
                ("res_id", "=", task.id),
            ])
        protocol = self._protocol_label() or (task.name or "").strip() or task.display_name or order.name
        if acts:
            # Keep protocol summary on existing activities when empty / outdated job label
            for act in acts:
                cur = (act.summary or "").strip()
                if protocol and (not cur or cur != protocol):
                    # Only auto-fix when empty or matches old task/project style defaults
                    if (not cur) or cur == (task.name or "").strip() or (
                        order and hasattr(order, "_erp_so_default_task_name")
                        and cur == (order._erp_so_default_task_name() or "").strip()
                    ):
                        act.with_context(
                            mail_activity_quick_update=True,
                            mail_notrack=True,
                            tracking_disable=True,
                        ).write({"summary": protocol})
            return _("Activity already exists (%s).") % len(acts)

        Activity = self.env["mail.activity"].with_context(
            mail_activity_quick_update=True,
            mail_create_nosubscribe=True,
            mail_notrack=True,
        )
        model_id = self.env["ir.model"]._get_id("project.task")
        act_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        vals = {
            "res_model_id": model_id,
            "res_id": task.id,
            "summary": protocol,
            "user_id": (self.assignee_user_id or order.user_id or self.env.user).id,
            "date_deadline": self.step_date or task.date_deadline or fields.Date.context_today(self),
        }
        if act_type:
            vals["activity_type_id"] = act_type.id
        if "task_id" in Activity._fields:
            vals["task_id"] = task.id
        if "project_id" in Activity._fields and task.project_id:
            vals["project_id"] = task.project_id.id
        Activity.create(vals)
        task.invalidate_cache()
        return _("Created activity on task.")

    def _write_assignee_if_set(self):
        """Save Assign To onto the task and open activities. Does not create an activity."""
        self.ensure_one()
        user = self.assignee_user_id
        order = self.sale_order_id
        if not user or not order:
            return
        if hasattr(order, "_erp_so_activities"):
            acts = order._erp_so_activities()
            open_acts = acts.filtered(
                lambda act: (getattr(act, "state", "") or "") not in ("done", "cancel")
            )
            targets = open_acts or acts
            to_write = targets.filtered(lambda act: act.user_id != user)
            if to_write:
                to_write.with_context(
                    mail_create_nosubscribe=True,
                    mail_notrack=True,
                    tracking_disable=True,
                    mail_activity_quick_update=True,
                ).write({"user_id": user.id})
        task = order._erp_so_task() if hasattr(order, "_erp_so_task") else False
        if task and task.user_id != user:
            task.with_context(mail_notrack=True, tracking_disable=True).write({"user_id": user.id})

    def _ensure_assign(self):
        order = self.sale_order_id
        acts = order._erp_so_activities()
        if not acts:
            self._ensure_activity()
            order.invalidate_cache()
            acts = order._erp_so_activities()
        user = self.assignee_user_id or self._resolve_assignee_user(order) or self.env.user
        self.assignee_user_id = user.id
        open_acts = acts.filtered(lambda a: (getattr(a, "state", "") or "") not in ("done", "cancel"))
        targets = open_acts or acts
        to_write = targets.filtered(lambda a: a.user_id.id != user.id)
        if to_write:
            to_write.with_context(
                mail_create_nosubscribe=True,
                mail_notrack=True,
                tracking_disable=True,
                mail_activity_quick_update=True,
            ).write({"user_id": user.id})
        task = order._erp_so_task()
        if task and "user_id" in task._fields and task.user_id.id != user.id:
            task.with_context(mail_notrack=True, tracking_disable=True).write({"user_id": user.id})
        return _("Assigned to %s.") % user.display_name

    def _erp_so_invoices(self):
        order = self.sale_order_id
        if not order:
            return self.env["account.move"]
        if "invoice_ids" in order._fields:
            moves = order.invoice_ids.filtered(
                lambda m: m.move_type in ("out_invoice", "out_refund") and m.state != "cancel"
            )
            if moves:
                return moves.sorted("id")
        return self.env["account.move"].sudo().search([
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("invoice_origin", "=", order.name),
            ("state", "!=", "cancel"),
        ], order="id")

    def _erp_so_payments(self):
        """Payments reconciled to this quotation's invoices (incl. partial)."""
        order = self.sale_order_id
        if order and hasattr(order, "_erp_so_payments"):
            return order._erp_so_payments()
        invoices = self._wizard_invoices().filtered(
            lambda m: m.move_type == "out_invoice" and m.state == "posted"
        )
        if not invoices:
            invoices = self._erp_so_invoices().filtered(
                lambda m: m.move_type == "out_invoice" and m.state == "posted"
            )
        if not invoices:
            return self.env["account.payment"]
        pays = self.env["account.payment"].browse()
        for inv in invoices:
            if hasattr(inv, "_get_reconciled_payments"):
                pays |= inv._get_reconciled_payments()
        return pays

    def _apply_contract_header(self, contract):
        self.ensure_one()
        if not contract:
            return
        vals = {}
        if self.amount:
            vals["contract_amount"] = self.amount
        if self.period_start:
            vals["contract_start_date"] = self.period_start
        if self.period_end:
            vals["contract_expiry_date"] = self.period_end
        if vals:
            contract.with_context(skip_manual_financial_prepare=True).write(vals)
        self.cpt_id = contract.id
        self.ref_name = self._plain_doc_name(contract)
        self.amount = contract.contract_amount or self.amount
        self.period_start = contract.contract_start_date or self.period_start
        self.period_end = contract.contract_expiry_date or self.period_end

    def _apply_cont_line(self, line):
        self.ensure_one()
        if not line:
            return
        vals = {}
        if self.amount:
            vals["amount"] = self.amount
        if self.step_date:
            vals["invoice_due_date"] = self.step_date
        if vals:
            line.write(vals)
        self.cont_order_id = line.id
        self.ref_name = self._plain_doc_name(line)
        self.amount = line.amount or self.amount
        self.step_date = line.invoice_due_date or self.step_date

    def _invoice_from_cont_order(self):
        """Cont. Order is the document to invoice. A sale quotation is not required."""
        self.ensure_one()
        line = self._wizard_cont_line()
        if not line:
            task = self.task_id
            if task and task._erp_is_one_time_job():
                line = task._erp_pf_ensure_one_time_cont_order()
                self.cont_order_id = line.id
        if not line:
            raise UserError(_("Create the Cont. Order before the invoice."))
        if not line.invoice_id:
            line._create_invoices_batch()
            line.invalidate_cache()
        inv = line.invoice_id
        if not inv:
            raise UserError(_("Invoice could not be created from the Cont. Order."))
        self.cont_order_id = line.id
        self.ref_name = self._plain_doc_name(inv)
        self.amount = inv.amount_total or line.amount or 0.0
        self.step_date = inv.invoice_date or line.invoice_due_date or self.step_date
        self.last_message = _("Invoice ready: %s") % self.ref_name

    def _ensure_invoice(self):
        self._invoice_from_cont_order()
        return self.last_message

    def _pick_payment_journal(self):
        """Bank/Cash journal that has an inbound payment method (skip Stripe-only etc.)."""
        Journal = self.env["account.journal"]
        journals = Journal.search(
            [
                ("type", "in", ("bank", "cash")),
                ("company_id", "=", self.env.company.id),
            ],
            order="type, id",
        )
        for journal in journals:
            if journal.inbound_payment_method_ids:
                return journal
        return journals[:1]

    def _ensure_payment(self):
        """Register payment for wizard Amount against the Cont. Order invoice."""
        order = self.sale_order_id
        invoices = self._wizard_invoices().filtered(lambda m: m.move_type == "out_invoice")
        if not invoices:
            self._invoice_from_cont_order()
            invoices = self._wizard_invoices().filtered(lambda m: m.move_type == "out_invoice")
        if not invoices:
            raise UserError(_("Create an invoice before payment."))
        draft = invoices.filtered(lambda m: m.state == "draft")
        for inv in draft:
            inv.action_post()
        unpaid = invoices.filtered(
            lambda m: (m.payment_state or "") not in ("paid", "in_payment") and m.state == "posted"
        )
        if not unpaid:
            pays = self._erp_so_payments()
            if pays:
                return _("Payment already recorded: %s") % ", ".join(pays.mapped("name"))
            return _("Invoice already paid.")

        inv = unpaid[0]
        residual = float(inv.amount_residual or 0.0)
        pay_amt = float(self.amount or 0.0)
        # Never invent a payment amount — user must type it (stops accidental full pay)
        if pay_amt <= 0.0001:
            raise UserError(
                _("Enter the payment Amount to register (remaining due AED %.2f).")
                % residual
            )
        if pay_amt > residual + 0.0001:
            pay_amt = residual

        journal = self._pick_payment_journal()
        if not journal:
            raise UserError(_("No Bank/Cash journal found to register the payment."))
        method = journal.inbound_payment_method_ids[:1]
        if not method:
            raise UserError(
                _("Journal %s has no inbound payment method. Pick Bank or Cash.")
                % journal.display_name
            )

        pay_date = self.step_date or fields.Date.context_today(self)
        Reg = self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=inv.ids,
            active_id=inv.id,
            mail_create_nosubscribe=True,
            mail_notrack=True,
            tracking_disable=True,
        )
        vals = {
            "journal_id": journal.id,
            "payment_method_id": method.id,
            "amount": pay_amt,
            "payment_date": pay_date,
            "communication": inv.name or (order.name if order else ""),
        }
        if inv.currency_id and "currency_id" in Reg._fields:
            vals["currency_id"] = inv.currency_id.id
        reg = Reg.create(vals)
        # Ensure amount sticks (some inherits reset it on create/onchange)
        write_vals = {"amount": pay_amt}
        if "custom_partial_amount" in reg._fields:
            write_vals["custom_partial_amount"] = pay_amt
        reg.write(write_vals)
        reg.action_create_payments()

        if order:
            order.invalidate_cache()
        inv.invalidate_cache()
        info = (
            order._erp_so_payment_summary()
            if order and hasattr(order, "_erp_so_payment_summary")
            else {}
        )
        paid = float(info["paid"]) if info else max(float(inv.amount_total or 0.0) - float(inv.amount_residual or 0.0), 0.0)
        due = float(info["due"]) if info else float(inv.amount_residual or 0.0)
        # Clear Amount so another Save does not auto-register the remaining balance
        self.amount = 0.0
        self.ref_name = "Paid AED %.2f | Due AED %.2f" % (paid, due)
        pays = info.get("payments") or self._erp_so_payments()
        status = info.get("status_label") or ""
        pay_names = ", ".join(pays.mapped("name")) if pays else ""
        return _(
            "Payment registered: %s | Paid AED %.2f | Due AED %.2f%s"
        ) % (
            pay_names or _("OK"),
            paid,
            due,
            (" | %s" % status) if status else "",
        )
