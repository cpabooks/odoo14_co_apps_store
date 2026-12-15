# -*- coding: utf-8 -*-

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError


DEFAULT_EXPENSE_TYPES = [
    "GT Family Expenses",
    "GT Abu Dhabi Expenses",
    "GT Auralee Expenses",
    "GT Sajid Expenses",
    "GT Visa / Insurance Expense",
    "GT Vaction Expenses",
    "GT Vehicle Expenses",
    "GT Server Expenses",
    "GT CARD PAY",
    "GT Salaries",
    "GT House Rent & Utilities",
    "GT Backlog Payments",
    "GT Loan and Interest Payment",
]


class ErpServiceExpenseType(models.Model):
    _name = "erp.service.expense.type"
    _description = "SPT Expense Type"
    _order = "sequence, name"

    name = fields.Char(required=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.model
    def ensure_default_expense_types(self):
        for index, name in enumerate(DEFAULT_EXPENSE_TYPES, start=1):
            expense_type = self.search([("name", "=", name)], limit=1)
            if not expense_type:
                self.create({"name": name, "sequence": index * 10})
            elif expense_type.sequence != index * 10:
                expense_type.sequence = index * 10
        return True


class ErpServiceExpenseName(models.Model):
    _name = "erp.service.expense.name"
    _description = "SPT Expense Name"
    _order = "name"

    name = fields.Char(required=True, index=True)
    partner_id = fields.Many2one("res.partner", string="Vendor Partner", index=True)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ("erp_service_expense_name_uniq", "unique(name)", "Expense name already exists."),
    ]

    def write(self, vals):
        result = super().write(vals)
        if "partner_id" in vals:
            spts = self.env["erp.service.spt"].search([("expense_name_id", "in", self.ids)])
            spts._spt_sync_vendor_from_expense_name()
        return result


class ErpServiceSpt(models.Model):
    _name = "erp.service.spt"
    _description = "SPT Register"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "start_date asc, id asc"

    name = fields.Char(string="SPT No.", required=True, copy=False, default="New", tracking=True)
    expense_type_id = fields.Many2one(
        "erp.service.expense.type",
        string="Expenses Type",
        required=True,
        tracking=True,
    )
    expense_name_id = fields.Many2one(
        "erp.service.expense.name",
        string="Expenses Name",
        tracking=True,
        help="e.g. medical exp, sajid school fees, sajid flat rent, Medicine & Doctor Exp.",
    )
    expense_name = fields.Char(
        related="expense_name_id.name",
        store=True,
        readonly=True,
        string="Expenses Name (text)",
    )
    register_expense_name = fields.Char(
        compute="_compute_register_expense_name",
        string="Expense Name",
    )
    spt_cont_name = fields.Char(
        compute="_compute_spt_cont_name",
        string="SPT Cont. Name",
    )

    @api.depends("name", "expense_name_id", "expense_name", "expense_name_id.name")
    def _compute_spt_cont_name(self):
        for record in self:
            number = (record.name or "").strip()
            expense = (
                (record.expense_name_id.name if record.expense_name_id else False)
                or record.expense_name
                or ""
            ).strip()
            if number and expense:
                record.spt_cont_name = "%s (%s)" % (number, expense)
            else:
                record.spt_cont_name = number or expense or False

    def _spt_cleaned_expense_label(self):
        self.ensure_one()
        label = (self.expense_name_id.name or self.expense_name or "").strip()
        if not label and "primary_task_name" in self._fields:
            label = (self.primary_task_name or "").strip()
        if not label:
            return False
        prefixes = []
        if self.source_project_id:
            prefixes.append(self.source_project_id.display_name or "")
            prefixes.append(self.source_project_id.name or "")
        if self.expense_type_id:
            prefixes.append(self.expense_type_id.name or "")
        seen = set()
        for prefix in prefixes:
            prefix = (prefix or "").strip()
            key = prefix.lower()
            if not prefix or key in seen:
                continue
            seen.add(key)
            if label.lower() == key:
                return False
            for sep in (" - ", " – ", ": ", " / "):
                start = prefix + sep
                if label.lower().startswith(start.lower()):
                    label = label[len(start):].strip()
                    break
        if self.expense_type_id and label.lower() == (self.expense_type_id.name or "").strip().lower():
            return False
        return label or False

    @api.depends("expense_name_id", "expense_name", "expense_type_id", "source_project_id")
    def _compute_register_expense_name(self):
        for record in self:
            record.register_expense_name = record._spt_cleaned_expense_label()

    partner_id = fields.Many2one(
        "res.partner",
        string="Vendor Partner Name",
        domain=[],
    )

    @api.onchange("expense_name_id")
    def _onchange_expense_name_vendor(self):
        vendor = self.expense_name_id.partner_id if self.expense_name_id else False
        if vendor:
            self.partner_id = vendor

    def _spt_vendor_from_expense_name(self):
        self.ensure_one()
        return self.expense_name_id.partner_id if self.expense_name_id else self.env["res.partner"]

    def _spt_sync_vendor_from_expense_name(self):
        """Vendor / Payee follows the vendor stored on Expenses Name."""
        for spt in self:
            vendor = spt._spt_vendor_from_expense_name()
            if vendor and spt.partner_id != vendor:
                super(ErpServiceSpt, spt).write({"partner_id": vendor.id})
        self._spt_sync_order_register_fields()
        return True

    def _spt_sync_order_register_fields(self):
        """If L1 type/name/vendor changes, move every L2 order with it."""
        Line = self.env["erp.service.spt.line"]
        lines = self.mapped("service_line_ids")
        if not lines:
            return True
        for fname in ("expense_type_id", "partner_id", "expense_name_id"):
            field = Line._fields.get(fname)
            if field and field.related and field.store:
                self.env.add_to_compute(field, lines)
        lines.recompute()
        return True
    responsible_user_id = fields.Many2one("res.users", default=lambda self: self.env.user, tracking=True)
    company_id = fields.Many2one("res.company", default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one("res.currency", related="company_id.currency_id", store=True, readonly=True)
    start_date = fields.Date(default=fields.Date.context_today, tracking=True)
    end_date = fields.Date()
    forecast_months = fields.Integer(default=12)
    status = fields.Selection(
        [
            ("draft", "Draft"),
            ("active", "Active"),
            ("on_hold", "On Hold"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        tracking=True,
    )
    item_ids = fields.One2many("erp.service.spt.item", "spt_id", string="Expense Items")
    service_line_ids = fields.One2many(
        "erp.service.spt.line",
        "spt_id",
        string="Services",
        domain=[("register_active", "=", True)],
        copy=False,
    )
    total_amount = fields.Monetary(string="Total Amount", default=0.0, tracking=True)
    monthly_amount = fields.Monetary(
        string="Monthly Amount",
        currency_field="currency_id",
    )
    quarterly_amount = fields.Monetary(
        string="Quarterly Amount",
        currency_field="currency_id",
    )
    yearly_amount = fields.Monetary(
        string="Yearly Amount",
        currency_field="currency_id",
    )
    paid_amount = fields.Monetary(string="Paid Amount", default=0.0, tracking=True)
    due_amount = fields.Monetary(
        string="Due Amount",
        compute="_compute_due_amount",
        store=True,
        tracking=True,
    )
    service_line_count = fields.Integer(compute="_compute_service_line_count")
    note = fields.Text()

    def _spt_prepare_expense_name_vals(self, vals):
        vals = dict(vals)
        raw = vals.get("expense_name")
        if raw and not vals.get("expense_name_id"):
            name = (raw or "").strip()
            Name = self.env["erp.service.expense.name"]
            rec = Name.search([("name", "=", name)], limit=1)
            if not rec and name:
                rec = Name.create({"name": name})
            if rec:
                vals["expense_name_id"] = rec.id
            vals.pop("expense_name", None)
        return vals

    def get_formview_action(self, access_uid=None):
        self.ensure_one()
        action = super().get_formview_action(access_uid=access_uid)
        action["target"] = "current"
        return action

    @api.model
    def create(self, vals):
        vals = self._spt_prepare_expense_name_vals(vals)
        if vals.get("name", "New") == "New":
            vals["name"] = self._next_spt_name()
        record = super().create(vals)
        if not vals.get("item_ids"):
            record._ensure_default_item()
        record._spt_sync_vendor_from_expense_name()
        record._spt_sync_cpt_period_amounts()
        return record

    def copy(self, default=None):
        """Duplicate the SPT register only. Cont. orders stay on the original expense."""
        self.ensure_one()
        default = dict(default or {})
        default["service_line_ids"] = []
        new = super(
            ErpServiceSpt,
            self.with_context(skip_spt_cont_order_schedule=True, skip_spt_auto_cont_orders=True),
        ).copy(default)
        new._spt_drop_copied_cont_orders()
        new._spt_sync_vendor_from_expense_name()
        if not new._spt_vendor_from_expense_name():
            new.partner_id = False
        return new

    def _spt_drop_copied_cont_orders(self):
        """Remove any Cont. Orders that arrived with Duplicate (they belong to the source SPT)."""
        for spt in self:
            lines = spt.service_line_ids
            if not lines:
                continue
            spt.with_context(skip_spt_cont_order_schedule=True).action_clear_spt_cont_orders()
        return True

    @api.model
    def _migrate_expense_name_dropdown(self):
        Name = self.env["erp.service.expense.name"]
        cr = self.env.cr
        if "expense_name_id" not in self._fields:
            return True
        cr.execute(
            """
            SELECT DISTINCT TRIM(expense_name)
              FROM erp_service_spt
             WHERE expense_name_id IS NULL
               AND TRIM(COALESCE(expense_name, '')) <> ''
            """
        )
        for (label,) in cr.fetchall() or []:
            rec = Name.search([("name", "=", label)], limit=1)
            if not rec:
                rec = Name.create({"name": label})
            cr.execute(
                """
                UPDATE erp_service_spt
                   SET expense_name_id = %s
                 WHERE expense_name_id IS NULL
                   AND TRIM(expense_name) = %s
                """,
                [rec.id, label],
            )
        return True

    @api.model
    def ensure_default_spt_items(self):
        for record in self.search([("item_ids", "=", False)]):
            record._ensure_default_item()
        return True

    def _ensure_default_item(self):
        for record in self:
            if record.item_ids or not record.expense_type_id:
                continue
            self.env["erp.service.spt.item"].create({
                "spt_id": record.id,
                "name": record.expense_name_id.name or record.expense_name or "Expense",
                "amount": record.total_amount or 0.0,
                "frequency": record.frequency or "monthly",
                "start_date": record.start_date,
            })

    def _get_spt_line_amount(self, item):
        """Per-period line amount (invoice value for one cont order row)."""
        self.ensure_one()
        per_invoice = self._spt_per_invoice_amount()
        if per_invoice:
            return per_invoice
        if item.amount:
            return item.amount
        if getattr(self, "invoice_value", False):
            return self.invoice_value
        return self.total_amount or 0.0

    def _spt_schedule_start_date(self):
        self.ensure_one()
        return (
            self.start_date
            or getattr(self, "contract_start_date", False)
            or getattr(self, "contract_initiated_date", False)
            or fields.Date.context_today(self)
        )

    def _spt_schedule_amount(self):
        self.ensure_one()
        return self._spt_per_invoice_amount() or getattr(self, "invoice_value", 0.0) or self.total_amount or 0.0

    def _apply_spt_line_create_defaults(self, vals):
        """Prefill cont order line fields from register (CPT-style)."""
        self.ensure_one()
        if not self.item_ids:
            self._ensure_default_item()
        self._sync_item_amounts_from_register()
        item = self.item_ids[:1]
        if not item:
            return vals
        vals = dict(vals)
        vals.setdefault("spt_id", self.id)
        vals.setdefault("item_id", item.id)
        expense_name = self.expense_type_id.name if self.expense_type_id else False
        vals.setdefault("name", expense_name or item.name or self.name)
        service_date = vals.get("service_date") or self.start_date or fields.Date.context_today(self)
        vals.setdefault("service_date", service_date)
        vals.setdefault("period_start", service_date)
        frequency = item.frequency or self._spt_invoice_frequency()
        if not vals.get("period_end"):
            vals["period_end"] = self._spt_period_end_for_start(
                service_date, frequency, cap=self.end_date,
            )
        if not vals.get("amount"):
            vals["amount"] = self._get_spt_line_amount(item)
        vals.setdefault("status", "open")
        vals.setdefault("register_active", True)
        # SPT due date is the start of this order period, not period end (CPT).
        vals.setdefault(
            "esd_payment_date",
            vals.get("period_start") or vals.get("service_date") or self.start_date,
        )
        return vals

    def _ensure_spt_cont_order_schedule(self):
        """Refresh existing L2 lines. Do not recreate lines the user deleted."""
        if self.env.context.get("skip_spt_cont_order_schedule"):
            return
        for spt in self:
            amount = spt._spt_schedule_amount()
            if not amount:
                continue
            start = spt._spt_schedule_start_date()
            patch = {}
            if not spt.start_date:
                patch["start_date"] = start
            if not spt.end_date and getattr(spt, "contract_expiry_date", False):
                patch["end_date"] = spt.contract_expiry_date
            if patch:
                spt.write(patch)
            if not spt.item_ids:
                spt._ensure_default_item()
            spt._sync_item_amounts_from_register()
            frequency = spt._spt_invoice_frequency()
            if frequency and spt.item_ids:
                spt.item_ids[:1].write({"frequency": frequency})
            if not spt.service_line_ids:
                continue
            item = spt.item_ids[:1]
            line_amount = spt._get_spt_line_amount(item)
            open_lines = spt.service_line_ids.filtered(
                lambda line: line.status not in ("cancelled", "paid") and not line.bill_id
            )
            if line_amount and open_lines:
                open_lines.write({"amount": line_amount})

    def _spt_order_month_key(self, value):
        day = value
        if not day:
            return False
        if not hasattr(day, "year"):
            day = fields.Date.to_date(day)
        if not day:
            return False
        return (day.year, day.month)

    def _spt_line_month_key(self, line):
        return self._spt_order_month_key(
            line.service_date or line.period_start or line.esd_payment_date
        )

    def _spt_taken_order_months(self):
        """Year-month keys that already have a non-cancelled order on this register."""
        self.ensure_one()
        months = set()
        for line in self.service_line_ids.filtered(lambda rec: rec.status != "cancelled"):
            key = self._spt_line_month_key(line)
            if key:
                months.add(key)
        return months

    def _spt_find_order_for_month(self, service_date, item=None):
        self.ensure_one()
        key = self._spt_order_month_key(service_date)
        if not key:
            return self.env["erp.service.spt.line"]
        year, month = key
        month_start = fields.Date.to_date("%04d-%02d-01" % (year, month))
        month_end = month_start + relativedelta(months=1, days=-1)
        lines = self.service_line_ids.filtered(
            lambda rec: rec.status != "cancelled" and self._spt_line_month_key(rec) == key
        )
        if not lines:
            Line = self.env["erp.service.spt.line"]
            domain = [
                ("spt_id", "=", self.id),
                ("status", "!=", "cancelled"),
                "|",
                "&",
                ("service_date", ">=", month_start),
                ("service_date", "<=", month_end),
                "&",
                ("period_start", ">=", month_start),
                ("period_start", "<=", month_end),
            ]
            if item:
                domain = ["&", ("item_id", "in", [item.id, False])] + domain
            lines = Line.search(domain, order="id asc")
        if item:
            preferred = lines.filtered(lambda rec: rec.item_id == item)
            if preferred:
                lines = preferred
        return lines[:1]

    def _spt_drop_duplicate_month_orders(self):
        """Keep one order per calendar month; extra copies are removed."""
        Line = self.env["erp.service.spt.line"]
        for spt in self:
            grouped = {}
            for line in spt.service_line_ids.filtered(lambda rec: rec.status != "cancelled"):
                key = spt._spt_line_month_key(line)
                if not key:
                    continue
                grouped.setdefault(key, Line)
                grouped[key] |= line
            extras = Line
            for lines in grouped.values():
                if len(lines) < 2:
                    continue
                billed = lines.filtered(lambda rec: rec.bill_id)
                keep = (billed or lines).sorted("id")[:1]
                extras |= lines - keep
            if extras:
                extras.with_context(skip_spt_cont_order_schedule=True)._unlink_linked_cont_order_documents()
                extras.with_context(skip_spt_cont_order_schedule=True).unlink()
        return True

    def _spt_last_order_period_end(self):
        self.ensure_one()
        lines = self.service_line_ids.filtered(lambda line: line.status != "cancelled")
        dates = [value for value in lines.mapped("period_end") if value]
        if not dates:
            dates = [value for value in lines.mapped("service_date") if value]
        return max(dates) if dates else False

    def _spt_wizard_date_range(self):
        """Next orders start after the last created order and run until the register end."""
        self.ensure_one()
        register_from, register_to = self._spt_generate_date_range()
        last_end = self._spt_last_order_period_end()
        date_from = last_end + relativedelta(days=1) if last_end else register_from
        date_to = register_to or date_from
        if date_to < date_from:
            date_to = date_from
        return date_from, date_to

    def _spt_cont_order_period_vals_list(self, item, date_from, date_to, clip_to_item=True):
        """Build cont order period rows for one expense item (preview or create)."""
        self.ensure_one()
        step = {
            "monthly": relativedelta(months=1),
            "quarterly": relativedelta(months=3),
            "yearly": relativedelta(years=1),
            "one_time": None,
        }[item.frequency]
        if clip_to_item:
            current = max(item.start_date or self.start_date or date_from, date_from)
            end = min(filter(None, [item.end_date, self.end_date, date_to])) if (item.end_date or self.end_date) else date_to
        else:
            current = date_from
            end = date_to
        line_amount = self._get_spt_line_amount(item)
        expense_name = self.expense_type_id.name if self.expense_type_id else False
        line_name = item.name or expense_name or self.name
        frequency_label = dict(item._fields["frequency"].selection).get(item.frequency, item.frequency)
        self._spt_sync_vendor_from_expense_name()
        vendor = self._spt_vendor_from_expense_name() or self.partner_id
        partner_name = vendor.display_name if vendor else ""
        expense_type_name = expense_name or ""
        rows = []
        sequence = 1
        while current <= end:
            period_end = self._spt_period_end_for_start(
                current, item.frequency, cap=end,
            )
            rows.append({
                "sequence": sequence,
                "item_id": item.id,
                "name": line_name,
                "period_start": current,
                "period_end": period_end,
                "service_date": current,
                "amount": line_amount,
                "expense_type_name": expense_type_name,
                "partner_name": partner_name,
                "frequency_label": frequency_label,
                "esd_payment_date": current,
            })
            sequence += 1
            if not step:
                break
            current = current + step
        return rows

    def _preview_spt_cont_order_line_vals_list(self, date_from=None, date_to=None):
        self.ensure_one()
        if not self.item_ids:
            self._ensure_default_item()
        self._sync_item_amounts_from_register()
        if not date_from or not date_to:
            date_from, date_to = self._spt_wizard_date_range()
        if not date_from or not date_to or date_to < date_from:
            return []
        self._spt_drop_duplicate_month_orders()
        taken = self._spt_taken_order_months()
        rows = []
        for item in self.item_ids.filtered("active"):
            for row in self._spt_cont_order_period_vals_list(item, date_from, date_to, clip_to_item=False):
                if self._spt_order_month_key(row.get("service_date")) in taken:
                    continue
                rows.append(row)
        for index, row in enumerate(rows, start=1):
            row["sequence"] = index
        return rows

    @api.model
    def _spt_cont_order_list_context(self):
        return dict(
            self.env.context,
            create=False,
            cpabooks_spt_cont_order_list=True,
            search_default_since_last_month=1,
            search_default_group_service_year=1,
            search_default_group_service_month=2,
        )

    @api.model
    def _spt_prepare_act_window(self, xmlid, views=None, **updates):
        """Build act_window dict with views list required by the Odoo 14 web client."""
        action = self.env.ref(xmlid)
        action_vals = dict(action.read()[0])
        if views is None:
            views = [
                (line.view_id.id, line.view_mode)
                for line in action.view_ids.sorted("sequence")
                if line.view_id
            ]
            if not views:
                primary_mode = (action_vals.get("view_mode") or "form").split(",")[0].strip()
                view_id = action_vals.get("view_id")
                if isinstance(view_id, (list, tuple)):
                    view_id = view_id[0] if view_id else False
                views = [(view_id or False, primary_mode)]
        action_vals["views"] = views
        if views:
            action_vals["view_id"] = views[0][0]
        action_vals.update(updates)
        return action_vals

    def _create_spt_cont_orders_from_wizard_preview(self, preview_lines):
        """Create L2 cont order lines from wizard preview (user may edit date and amount)."""
        self.ensure_one()
        self._spt_sync_vendor_from_expense_name()
        self._spt_drop_duplicate_month_orders()
        preview_lines = preview_lines.sorted(lambda line: (line.sequence or 0, line.service_date or fields.Date.today(), line.id))
        if not self.item_ids:
            self._ensure_default_item()
        Line = self.env["erp.service.spt.line"].with_context(skip_spt_cont_order_schedule=True)
        created = Line
        skipped = Line
        for preview in preview_lines:
            item = preview.item_id or self.item_ids.filtered("active")[:1]
            if not item:
                raise UserError(_("No expense item on the register to attach cont order lines."))
            service_date = preview.service_date
            existing = self._spt_find_order_for_month(service_date, item)
            if existing:
                skipped |= existing
                continue
            period_start = preview.period_start or service_date
            period_end = preview.period_end or period_start
            if item.frequency == "one_time":
                period_start = period_end = service_date
            created |= Line.create({
                "spt_id": self.id,
                "item_id": item.id,
                "name": preview.name or item.name,
                "period_start": period_start,
                "period_end": period_end,
                "service_date": service_date,
                "esd_payment_date": preview.esd_payment_date or period_start or service_date,
                "amount": preview.amount,
                "status": "open",
            })
        if not created:
            return skipped
        return created

    def _ensure_spt_cont_order_lines_for_register(self):
        self.ensure_one()
        amount = self._spt_schedule_amount()
        if not amount:
            raise UserError(_("Set contract amount on the register before creating cont orders."))
        self._ensure_spt_cont_order_schedule()
        lines = self.service_line_ids.filtered(lambda line: line.status != "cancelled")
        if not lines:
            lines = self._generate_spt_cont_order_lines()
        if not lines:
            raise UserError(
                _("Could not generate SPT cont order lines. Set contract dates and frequency on the register, then try again.")
            )
        return lines

    def _action_open_spt_cont_order_list(self, lines=None):
        """Open L2 cont order tree list for this register (no single form)."""
        self.ensure_one()
        if lines is None:
            lines = self.service_line_ids.filtered(lambda line: line.status != "cancelled")
        if not lines:
            raise UserError(_("No SPT cont order lines found for this register."))
        tree_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_tree_view")
        form_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_form_view")
        return self._spt_prepare_act_window(
            "co_erp_tally.erp_service_spt_cont_order_action",
            views=[(tree_view.id, "tree"), (form_view.id, "form")],
            name=_("L2-SPT Cont. Order — %s") % self.display_name,
            domain=[("id", "in", lines.ids)],
            context=self._spt_cont_order_list_context(),
        )

    def action_open_spt_cont_order_wizard(self):
        self.ensure_one()
        amount = self._spt_schedule_amount()
        if not amount:
            raise UserError(_("Set contract amount on the register before creating cont orders."))
        preview_vals = self._preview_spt_cont_order_line_vals_list()
        if not preview_vals:
            raise UserError(
                _("Could not build cont order preview. Set contract dates and frequency on the register, then try again.")
            )
        form_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_wizard_view_form")
        return self._spt_prepare_act_window(
            "co_erp_tally.erp_service_spt_cont_order_wizard_action",
            views=[(form_view.id, "form")],
            target="new",
            context=dict(
                self.env.context,
                default_spt_id=self.id,
                default_preview_line_ids=[(0, 0, vals) for vals in preview_vals],
            ),
        )

    def _action_open_spt_cont_order_from_register(self, prefer_first_line=False):
        """Generate L2 lines from this register and open full tree list."""
        self.ensure_one()
        lines = self._ensure_spt_cont_order_lines_for_register()
        return self._action_open_spt_cont_order_list(lines)

    @api.model
    def action_open_spt_cont_order_menu(self):
        """Open L2 cont orders; auto-generate lines from registers like CPT schedule."""
        registers = self.search([
            ("status", "in", ("draft", "active", "on_hold")),
            ("active", "=", True),
        ])
        created = self.env["erp.service.spt.line"]
        for register in registers:
            register._ensure_spt_cont_order_schedule()
            created |= self.env["erp.service.spt.line"].search([
                ("spt_id", "in", registers.ids),
                ("status", "!=", "cancelled"),
            ])
        if not created:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("L2-SPT Cont. Order"),
                    "message": _(
                        "No cont order lines found. Set amount, dates, and frequency on L1-SPT registers, or use Settings → Load Demo Data."
                    ),
                    "sticky": False,
                    "type": "warning",
                },
            }
        tree_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_tree_view")
        form_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_form_view")
        return self._spt_prepare_act_window(
            "co_erp_tally.erp_service_spt_cont_order_action",
            views=[(tree_view.id, "tree"), (form_view.id, "form")],
            name=_("L2 SPT Cont. Order (SPO)"),
            domain=[("id", "in", created.ids)],
            context=self._spt_cont_order_list_context(),
        )

    def _sync_item_amounts_from_register(self):
        for record in self:
            amount = record._spt_per_invoice_amount()
            if not amount or not record.item_ids:
                continue
            record.item_ids.write({"amount": amount})

    def write(self, vals):
        vals = self._spt_prepare_expense_name_vals(vals)
        result = super().write(vals)
        if "expense_name_id" in vals:
            self._spt_sync_vendor_from_expense_name()
        if {"expense_type_id", "expense_name_id", "partner_id"} & set(vals):
            self._spt_sync_order_register_fields()
        if "total_amount" in vals:
            self._sync_item_amounts_from_register()
        if not self.env.context.get("skip_spt_financial_sync") and (
            {"total_amount", "frequency"} & set(vals)
        ):
            self._spt_sync_cpt_period_amounts()
        return result

    @api.model
    def _next_spt_name(self):
        year = fields.Date.context_today(self).strftime("%Y")
        prefix = "SPT/%s/" % year
        last = self.search([("name", "like", prefix + "%")], order="name desc", limit=1)
        next_number = 1
        if last and last.name:
            try:
                next_number = int(last.name.split("/")[-1]) + 1
            except (TypeError, ValueError):
                next_number = 1
        return "%s%04d" % (prefix, next_number)

    @api.model
    def _frequency_month_count(self, frequency):
        return {
            "monthly": 1,
            "quarterly": 3,
            "yearly": 12,
            "one_time": 1,
        }.get(frequency or "monthly", 1)

    @api.model
    def _spt_period_end_for_start(self, start, frequency, cap=None):
        """One billing window: 01/01→31/01, 05/01→04/02, matching monthly amount."""
        start = fields.Date.to_date(start)
        if not start:
            return start
        if (frequency or "monthly") == "one_time":
            end = start
        else:
            months = self._frequency_month_count(frequency) or 1
            end = start + relativedelta(months=months, days=-1)
        cap = fields.Date.to_date(cap) if cap else False
        if cap and end > cap:
            end = cap
        return end

    def _spt_invoice_frequency(self):
        self.ensure_one()
        return self.frequency or "monthly"

    def _spt_financial_amounts(self, amount=None, frequency=None):
        """Cont. Amount = invoice for Inv. Frequency (monthly 3000 → monthly 3000)."""
        self.ensure_one()
        amount = self.total_amount if amount is None else (amount or 0.0)
        frequency = frequency or self._spt_invoice_frequency() or "monthly"
        return self.env["erp.service.contract"]._financial_amounts_from_contract_amount(
            amount, frequency
        )

    def _spt_contract_invoice_count(self):
        """Number of invoice/cont-order rows across the contract period."""
        self.ensure_one()
        frequency = self._spt_invoice_frequency()
        if frequency == "one_time":
            return 1
        freq_months = self._frequency_month_count(frequency)
        period_months = self._spt_period_months()
        if not freq_months:
            return 1
        return max(period_months // freq_months, 1)

    def _spt_amounts_from_total(self, total=None):
        self.ensure_one()
        amounts = self._spt_financial_amounts(total)
        currency = self.currency_id
        monthly = amounts["monthly_amount"]
        quarterly = amounts["quarterly_amount"]
        yearly = amounts["yearly_amount"]
        if currency:
            monthly = currency.round(monthly)
            quarterly = currency.round(quarterly)
            yearly = currency.round(yearly)
        return monthly, quarterly, yearly

    def _spt_per_invoice_amount(self):
        self.ensure_one()
        return self._spt_financial_amounts().get("invoice_value") or 0.0

    def _spt_sync_cpt_period_amounts(self):
        """Same stored split as CPT register (onchange + write)."""
        if self.env.context.get("skip_spt_financial_sync"):
            return
        Contract = self.env["erp.service.contract"]
        for spt in self:
            amounts = Contract._financial_amounts_from_contract_amount(
                spt.total_amount or 0.0,
                spt._spt_invoice_frequency(),
            )
            spt.with_context(skip_spt_financial_sync=True).write({
                "monthly_amount": amounts["monthly_amount"],
                "quarterly_amount": amounts["quarterly_amount"],
                "yearly_amount": amounts["yearly_amount"],
            })

    @api.depends("total_amount", "paid_amount")
    def _compute_due_amount(self):
        for record in self:
            record.due_amount = (record.total_amount or 0.0) - (record.paid_amount or 0.0)

    def _sync_register_amounts_from_lines(self):
        if self.env.context.get("skip_spt_register_amount_sync"):
            return
        for record in self:
            lines = record.service_line_ids.filtered(lambda line: line.status != "cancelled")
            if not lines:
                continue
            paid = sum(lines.mapped("payment_amount"))
            record.with_context(skip_spt_register_amount_sync=True).write({
                "paid_amount": paid,
            })

    def _compute_service_line_count(self):
        for record in self:
            record.service_line_count = len(record.service_line_ids)

    def action_set_active(self):
        self.write({"status": "active"})

    def action_set_done(self):
        self.write({"status": "done"})

    def _spt_generate_date_range(self):
        self.ensure_one()
        date_from = self._spt_schedule_start_date()
        if self.end_date:
            date_to = self.end_date
        elif getattr(self, "contract_expiry_date", False):
            date_to = self.contract_expiry_date
        elif self.forecast_months:
            date_to = date_from + relativedelta(months=int(self.forecast_months), days=-1)
        else:
            date_to = date_from + relativedelta(months=6, days=-1)
        return date_from, date_to

    def _generate_spt_lines_for_item(self, item, date_from, date_to):
        created = self.env["erp.service.spt.line"]
        for row in self._spt_cont_order_period_vals_list(item, date_from, date_to):
            existing = self._spt_find_order_for_month(row["service_date"], item)
            if existing:
                if row.get("amount") and not existing.amount:
                    existing.write({"amount": row["amount"]})
            else:
                created |= self.env["erp.service.spt.line"].with_context(
                    skip_spt_cont_order_schedule=True,
                ).create({
                    "spt_id": self.id,
                    "item_id": item.id,
                    "name": row["name"],
                    "period_start": row["period_start"],
                    "period_end": row["period_end"],
                    "service_date": row["service_date"],
                    "amount": row["amount"],
                    "status": "open",
                })
        return created

    def _generate_spt_cont_order_lines(self, date_from=None, date_to=None):
        self.ensure_one()
        self._spt_sync_vendor_from_expense_name()
        self._spt_drop_duplicate_month_orders()
        if not self.item_ids:
            self._ensure_default_item()
        self._sync_item_amounts_from_register()
        if date_from is None or date_to is None:
            date_from, date_to = self._spt_generate_date_range()
        if date_to < date_from:
            raise UserError(_("End Date must be on or after Start Date."))
        created = self.env["erp.service.spt.line"]
        for item in self.item_ids.filtered("active"):
            created |= self._generate_spt_lines_for_item(item, date_from, date_to)
        return created

    def action_clear_spt_cont_orders(self):
        """Remove active L2 cont order lines from this register (with linked docs)."""
        Line = self.env["erp.service.spt.line"]
        for spt in self:
            lines = Line.search([
                ("spt_id", "=", spt.id),
                ("register_active", "=", True),
            ])
            if lines:
                lines._unlink_linked_cont_order_documents()
                lines.unlink()
        return True

    def action_open_generate_wizard(self):
        self.ensure_one()
        return self.action_open_spt_cont_order_wizard()

    def action_open_service_review(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("SPT - Service Review"),
            "res_model": "erp.service.spt.line",
            "view_mode": "tree,form,pivot,graph",
            "domain": [("spt_id", "=", self.id)],
            "context": {"default_spt_id": self.id, "search_default_group_by_spt_bucket": 1},
        }


class ErpServiceSptItem(models.Model):
    _name = "erp.service.spt.item"
    _description = "SPT Expense Item"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    spt_id = fields.Many2one("erp.service.spt", required=True, ondelete="cascade")
    expense_type_id = fields.Many2one(related="spt_id.expense_type_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="spt_id.currency_id", store=True, readonly=True)
    name = fields.Char(string="Expense Item / Service", required=True)
    amount = fields.Monetary(default=0.0)
    frequency = fields.Selection(
        [("monthly", "Monthly"), ("quarterly", "Quarterly"), ("yearly", "Yearly"), ("one_time", "One Time")],
        default="monthly",
        required=True,
    )
    start_date = fields.Date()
    end_date = fields.Date()
    active = fields.Boolean(default=True)
    note = fields.Text()


class ErpServiceSptLine(models.Model):
    _name = "erp.service.spt.line"
    _description = "SPT Service Review"
    _order = "spt_review_bucket_order asc, service_date asc, spt_id asc, id asc"

    spt_id = fields.Many2one("erp.service.spt", required=True, ondelete="cascade")
    item_id = fields.Many2one("erp.service.spt.item", string="Expense Item", ondelete="set null")
    expense_type_id = fields.Many2one(related="spt_id.expense_type_id", store=True, readonly=True, string="Expenses Type")
    expense_name_id = fields.Many2one(
        related="spt_id.expense_name_id",
        store=True,
        readonly=True,
        string="Expenses Name",
    )
    partner_id = fields.Many2one(related="spt_id.partner_id", store=True, readonly=True)
    company_id = fields.Many2one(related="spt_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="spt_id.currency_id", store=True, readonly=True)
    name = fields.Char(required=True)
    period_start = fields.Date(string="Start Date")
    period_end = fields.Date(string="End Date")
    service_date = fields.Date(string="Start Date", required=True)
    esd_payment_date = fields.Date(
        string="Due Date",
        index=True,
        help="SPT due date is the start of the order period (not CPT period end).",
    )
    period_year = fields.Char(compute="_compute_spt_period_year", string="Year", store=True)
    period_year_order = fields.Integer(compute="_compute_spt_period_year", string="Year Order", store=True, index=True)
    amount = fields.Monetary()
    payment_amount = fields.Monetary()
    due_amount = fields.Monetary(compute="_compute_due_amount", store=True)
    status = fields.Selection(
        [("draft", "Draft"), ("open", "Open"), ("paid", "Paid"), ("cancelled", "Cancelled"), ("manual", "Manual")],
        default="draft",
    )
    review_bucket = fields.Selection(
        [("overdue", "Overdue"), ("this_month", "This Month"), ("future", "Future"), ("paid", "Paid")],
        compute="_compute_review_bucket",
        store=True,
    )
    spt_review_bucket = fields.Char(string="Service Bucket", index=True, copy=False)
    spt_review_bucket_order = fields.Integer(string="Service Bucket Order", index=True, copy=False)
    note = fields.Text()
    register_active = fields.Boolean(string="Show on Register", default=True, index=True)

    @api.model_create_multi
    def create(self, vals_list):
        prepared = []
        for vals in vals_list:
            spt_id = vals.get("spt_id")
            if spt_id:
                spt = self.env["erp.service.spt"].browse(spt_id).exists()
                if spt:
                    vals = spt._apply_spt_line_create_defaults(vals)
            prepared.append(vals)
        lines = super().create(prepared)
        lines._sync_spt_review_bucket()
        lines.with_context(skip_spt_pay_plan_sync=True)._sync_spt_pay_plan_from_due()
        lines.mapped("spt_id")._sync_register_amounts_from_lines()
        return lines

    def _spt_realign_period_dates(self):
        """Keep Start/End as one frequency window (monthly 05/01–04/02, not a full year)."""
        for line in self:
            if line.bill_id:
                continue
            spt = line.spt_id
            if not spt:
                continue
            start = line.service_date or line.period_start
            if not start:
                continue
            freq = (line.item_id.frequency if line.item_id else False) or spt._spt_invoice_frequency()
            expected_end = spt._spt_period_end_for_start(start, freq, cap=spt.end_date)
            values = {}
            if line.period_start != start:
                values["period_start"] = start
            if line.period_end != expected_end:
                values["period_end"] = expected_end
            if values:
                super(ErpServiceSptLine, line).write(values)

    def write(self, vals):
        result = super().write(vals)
        if "service_date" in vals and "period_end" not in vals:
            self._spt_realign_period_dates()
        if "service_date" in vals and not self.env.context.get("skip_spt_review_bucket_sync"):
            self._sync_spt_review_bucket()
        if any(field in vals for field in ("amount", "payment_amount", "status", "spt_id")):
            self.mapped("spt_id")._sync_register_amounts_from_lines()
        if (
            not self.env.context.get("skip_spt_pay_plan_sync")
            and any(field in vals for field in ("esd_payment_date", "amount", "period_start", "service_date", "status"))
        ):
            self.with_context(skip_spt_pay_plan_sync=True)._sync_spt_pay_plan_from_due()
        return result

    def _spt_line_due_date(self):
        self.ensure_one()
        return self.esd_payment_date or self.period_start or self.service_date

    def _sync_spt_pay_plan_from_due(self):
        """Keep one To pay ESD line per SPT order, dated at period start."""
        Plan = self.env["erp.document.payment.plan.line"].sudo().with_context(
            skip_spt_pay_plan_sync=True,
            skip_forecast_plan_esd_sync=True,
        )
        for line in self:
            if line.status in ("cancelled", "paid"):
                continue
            due = line._spt_line_due_date()
            if not due or not (line.amount or 0.0):
                continue
            if line.esd_payment_date != due:
                super(ErpServiceSptLine, line).with_context(skip_spt_pay_plan_sync=True).write({
                    "esd_payment_date": due,
                })
            plans = line.payment_plan_line_ids if "payment_plan_line_ids" in line._fields else Plan.browse()
            target = plans[:1]
            amount = line.amount or 0.0
            if target:
                plan_vals = {}
                if target.esd_payment_date != due:
                    plan_vals["esd_payment_date"] = due
                if abs((target.esd_amount or 0.0) - amount) > 0.004:
                    plan_vals["esd_amount"] = amount
                if plan_vals:
                    target.write(plan_vals)
            else:
                Plan.create({
                    "esd_payment_date": due,
                    "esd_amount": amount,
                    "spt_line_id": line.id,
                    "spt_id": line.spt_id.id if line.spt_id else False,
                })


    def unlink(self):
        spts = self.mapped("spt_id")
        result = super().unlink()
        spts._sync_register_amounts_from_lines()
        return result

    @api.depends("esd_payment_date", "period_start", "service_date")
    def _compute_spt_period_year(self):
        for line in self:
            period_date = line.esd_payment_date or line.period_start or line.service_date
            year = fields.Date.to_date(period_date).year if period_date else 0
            line.period_year = str(year) if year else ""
            line.period_year_order = year or 0

    @api.depends("amount", "payment_amount")
    def _compute_due_amount(self):
        for line in self:
            line.due_amount = line.amount - line.payment_amount

    @api.depends("service_date", "status")
    def _compute_review_bucket(self):
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        month_end = month_start + relativedelta(months=1, days=-1)
        for line in self:
            if line.status == "paid":
                line.review_bucket = "paid"
            elif line.service_date and line.service_date < today:
                line.review_bucket = "overdue"
            elif line.service_date and month_start <= line.service_date <= month_end:
                line.review_bucket = "this_month"
            else:
                line.review_bucket = "future"

    def action_mark_paid(self):
        for line in self:
            line.write({"payment_amount": line.amount, "status": "paid"})

    @api.model
    def _get_spt_review_bucket_values(self, service_date, today=False):
        today = fields.Date.to_date(today) if today else fields.Date.context_today(self)
        due_date = fields.Date.to_date(service_date) if service_date else False
        if not due_date:
            return {"spt_review_bucket": _("Service Without Date"), "spt_review_bucket_order": 999999}
        current_month_start = today.replace(day=1)
        if due_date < current_month_start:
            prior_month = current_month_start - relativedelta(months=1)
            return {
                "spt_review_bucket": _("Service %s and Prior %s") % (prior_month.strftime("%B"), prior_month.strftime("%Y")),
                "spt_review_bucket_order": 0,
            }
        month_delta = (due_date.year - current_month_start.year) * 12 + (due_date.month - current_month_start.month)
        if month_delta <= 11:
            bucket_month = current_month_start + relativedelta(months=month_delta)
            return {
                "spt_review_bucket": _("Service %s") % bucket_month.strftime("%B %Y"),
                "spt_review_bucket_order": month_delta + 1,
            }
        return {
            "spt_review_bucket": _("Service %s") % due_date.year,
            "spt_review_bucket_order": 1000 + due_date.year,
        }

    def _sync_spt_review_bucket(self):
        today = fields.Date.context_today(self)
        for line in self:
            values = line._get_spt_review_bucket_values(line.service_date, today=today)
            super(ErpServiceSptLine, line.with_context(skip_spt_review_bucket_sync=True)).write(values)

    @api.model
    def sync_all_spt_review_buckets(self):
        lines = self.search([])
        if lines:
            lines._sync_spt_review_bucket()
        return True

    @api.model
    def action_open_spt_review(self):
        self.sync_all_spt_review_buckets()
        action = self.env.ref("co_erp_tally.erp_service_spt_billing_review_action").read()[0]
        action["context"] = {
            "search_default_group_period_year": 1,
            "search_default_group_due_month": 1,
        }
        return action

    def action_create_selected_bills(self):
        last = self.browse()
        for line in self:
            if line.bill_id or not hasattr(line, "_create_spt_bill"):
                continue
            bill = line._create_spt_bill()
            if bill and not line.bill_id:
                line.bill_id = bill.id
            last = line
        if last and last.bill_id:
            return last.action_view_bill()
        return True

    def action_register_selected_payments(self):
        line = self.filtered("bill_id")[:1]
        if not line:
            raise UserError(_("Create a bill before registering payment."))
        return line.action_register_bill_payment()

    def name_get(self):
        if self.env.context.get("spt_search_expense_name"):
            result = []
            for record in self:
                expense = (
                    (record.expense_name_id.name if record.expense_name_id else False)
                    or record.expense_name
                    or record.name
                    or ""
                )
                result.append((record.id, expense))
            return result
        return super().name_get()

    @api.model
    def _name_search(self, name="", args=None, operator="ilike", limit=100, name_get_uid=None):
        args = list(args or [])
        if self.env.context.get("spt_search_expense_name"):
            domain = args
            if name:
                domain = args + [
                    "|", "|", "|", "|",
                    ("expense_name_id.name", operator, name),
                    ("expense_name", operator, name),
                    ("name", operator, name),
                    ("expense_type_id.name", operator, name),
                    ("partner_id.name", operator, name),
                ]
            return self._search(domain, limit=limit or 200, access_rights_uid=name_get_uid)
        return super()._name_search(name=name, args=args, operator=operator, limit=limit, name_get_uid=name_get_uid)

    @api.model
    def action_create_spt_cont_order(self):
        """Open a blank L2 spt cont order form (SPO) without the preview wizard."""
        wizard = self.env["erp.service.create.from.wizard"].create({"target_type": "spt_cont_order"})
        action = wizard.action_create_blank()
        action["name"] = _("Create SPO")
        return action


class ErpServiceSptGenerateWizard(models.TransientModel):
    _name = "erp.service.spt.generate.wizard"
    _description = "Generate SPT Order from Register"

    spt_id = fields.Many2one(
        "erp.service.spt",
        string="SPT Register",
        domain=[("frequency", "!=", "one_time")],
    )
    spt_ids = fields.Many2many(
        "erp.service.spt",
        "erp_service_spt_generate_wizard_spt_rel",
        "wizard_id",
        "spt_id",
        string="SPT Register",
        domain=[("frequency", "!=", "one_time")],
        help="All recurring registers by default. Search by expenses name.",
    )
    period = fields.Selection(
        [
            ("current_month", "Current Month"),
            ("next_3_months", "Next 3 Months"),
            ("quarterly", "Quarterly (3 Months)"),
            ("next_6_months", "Next 6 Months"),
            ("next_12_months", "Next 12 Months"),
            ("custom", "Custom"),
        ],
        default="next_6_months",
        required=True,
    )
    date_from = fields.Date(default=fields.Date.context_today, required=True)
    date_to = fields.Date(required=True)

    @api.onchange("period", "date_from")
    def _onchange_period(self):
        start = self.date_from or fields.Date.context_today(self)
        if self.period == "current_month":
            self.date_from = start.replace(day=1)
            self.date_to = self.date_from + relativedelta(months=1, days=-1)
        elif self.period == "next_3_months":
            self.date_to = start + relativedelta(months=3, days=-1)
        elif self.period == "quarterly":
            quarter_start = start.replace(month=((start.month - 1) // 3) * 3 + 1, day=1)
            self.date_from = quarter_start
            self.date_to = quarter_start + relativedelta(months=3, days=-1)
        elif self.period == "next_6_months":
            self.date_to = start + relativedelta(months=6, days=-1)
        elif self.period == "next_12_months":
            self.date_to = start + relativedelta(months=12, days=-1)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        start = vals.get("date_from") or fields.Date.context_today(self)
        vals.setdefault("date_to", start + relativedelta(months=6, days=-1))
        if "spt_ids" in fields_list and not vals.get("spt_ids"):
            registers = self.env["erp.service.spt"].search([
                ("status", "in", ("draft", "active", "on_hold")),
                ("frequency", "!=", "one_time"),
            ])
            vals["spt_ids"] = [(6, 0, registers.ids)]
        return vals

    def action_generate_services(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError(_("Date To must be after Date From."))
        registers = self.spt_ids.filtered(lambda spt: spt.frequency != "one_time")
        if not registers and self.spt_id:
            registers = self.spt_id
        if not registers:
            registers = self.env["erp.service.spt"].search([
                ("status", "in", ("draft", "active", "on_hold")),
                ("frequency", "!=", "one_time"),
            ])
        created = self.env["erp.service.spt.line"]
        for register in registers:
            created |= register._generate_spt_cont_order_lines(self.date_from, self.date_to)
        tree_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_tree_view")
        form_view = self.env.ref("co_erp_tally.erp_service_spt_cont_order_form_view")
        return {
            "type": "ir.actions.act_window",
            "name": _("L2 SPT Cont. Order (SPO)"),
            "res_model": "erp.service.spt.line",
            "view_mode": "tree,form,pivot,graph",
            "view_id": tree_view.id,
            "views": [
                (tree_view.id, "tree"),
                (form_view.id, "form"),
                (False, "pivot"),
                (False, "graph"),
            ],
            "domain": [("id", "in", created.ids)] if created else [("spt_id", "in", registers.ids)],
            "context": self.env["erp.service.spt"]._spt_cont_order_list_context(),
        }

    def _generate_for_item(self, register, item):
        return register._generate_spt_lines_for_item(item, self.date_from, self.date_to)
