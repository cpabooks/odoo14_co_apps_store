# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ErpForecastAllocPickWizard(models.TransientModel):
    _name = "erp.forecast.alloc.pick.wizard"
    _description = "Forecast Load Partner Name"

    forecast_id = fields.Many2one("erp.forecast", required=True, ondelete="cascade")
    target_line_id = fields.Many2one("erp.forecast.line", required=True, ondelete="cascade")
    source_side = fields.Selection(
        [("income", "Income"), ("expense", "Expenses")],
        required=True,
    )
    wizard_mode = fields.Selection(
        [("pick", "Pick"), ("edit", "Edit")],
        default="pick",
        required=True,
    )
    month_label = fields.Char(related="forecast_id.dues_month_label", readonly=True)
    target_task_id = fields.Many2one(related="target_line_id.task_id", readonly=True)
    search_text = fields.Char(string="Search")
    show_unallocated = fields.Boolean(
        string="Unallocated only",
        default=True,
        help="When set, list only opposite lines that still have balance (or a link to this row).",
    )
    line_ids = fields.One2many("erp.forecast.alloc.pick.line", "wizard_id")

    def _partner_label(self, line):
        partner = line._resolved_partner() if hasattr(line, "_resolved_partner") else line.partner_id
        if partner:
            return partner.display_name or partner.name
        forecast = self.forecast_id
        if forecast:
            return forecast._client_label(line)
        return _("No Partner")

    def _link_amount(self, source_line):
        self.ensure_one()
        target = self.target_line_id
        if not source_line or not target:
            return 0.0
        Link = self.env["erp.forecast.alloc.link"]
        if source_line.line_side == "income" and target.line_side == "expense":
            domain = [("income_line_id", "=", source_line.id), ("expense_line_id", "=", target.id)]
        elif source_line.line_side == "expense" and target.line_side == "income":
            domain = [("income_line_id", "=", target.id), ("expense_line_id", "=", source_line.id)]
        else:
            return 0.0
        return Link.search(domain, limit=1).amount or 0.0

    def _line_has_alloc_links(self, source_line):
        self.ensure_one()
        if not source_line:
            return False
        Link = self.env["erp.forecast.alloc.link"]
        if source_line.line_side == "expense":
            return bool(Link.search_count([("expense_line_id", "=", source_line.id)]))
        if source_line.line_side == "income":
            return bool(Link.search_count([("income_line_id", "=", source_line.id)]))
        return False

    def _opposite_alloc_partner_labels(self, source_line):
        """Same labels as main Forecast alloc column (short names when multiple)."""
        self.ensure_one()
        if not source_line:
            return ""
        # Prefer the exact main-table compute (multi partner, short names)
        label = source_line.alloc_partner_label or ""
        if label:
            return label
        Link = self.env["erp.forecast.alloc.link"]
        if source_line.line_side == "expense":
            others = Link.search([("expense_line_id", "=", source_line.id)]).mapped("income_line_id")
        elif source_line.line_side == "income":
            others = Link.search([("income_line_id", "=", source_line.id)]).mapped("expense_line_id")
        else:
            return ""
        partners = []
        seen = set()
        for other in others.filtered(lambda rec: rec and not rec.display_type):
            partner = other._resolved_partner() if hasattr(other, "_resolved_partner") else other.partner_id
            if not partner or partner.id in seen:
                continue
            seen.add(partner.id)
            partners.append(partner)
        if not partners:
            return ""
        shorten = len(partners) >= 2
        Line = self.env["erp.forecast.line"]
        names = []
        for partner in partners:
            full = partner.name or partner.display_name or ""
            names.append(Line._short_alloc_partner_name(full) if shorten else full)
        return ", ".join(names)

    def _line_total_allocated(self, source_line):
        self.ensure_one()
        if not source_line:
            return 0.0
        # Same total as main table Allocated Amount column
        if source_line.amount_allocated:
            return source_line.amount_allocated or 0.0
        Link = self.env["erp.forecast.alloc.link"]
        if source_line.line_side == "expense":
            return sum(Link.search([("expense_line_id", "=", source_line.id)]).mapped("amount"))
        if source_line.line_side == "income":
            return sum(Link.search([("income_line_id", "=", source_line.id)]).mapped("amount"))
        return 0.0

    def _source_lines_with_month_amount(self):
        self.ensure_one()
        forecast = self.forecast_id
        key = forecast._current_dues_month_key()
        needle = (self.search_text or "").strip().lower()
        rows = []
        # Always list opposite-side tasks so user can see pending / already allocated.
        source_lines = forecast._side_line_records(data_only=True, side=self.source_side)
        for line in source_lines:
            amount = getattr(line, "amount_%s" % key, 0.0) or 0.0
            link_here = self._link_amount(line)
            if self.wizard_mode != "edit" and not amount and not link_here and not self._line_has_alloc_links(line):
                continue
            if self.show_unallocated:
                total_alloc = self._line_total_allocated(line)
                remaining = (amount or 0.0) - (total_alloc or 0.0)
                # Keep if still free balance, or already linked to this Allocate-on row
                if remaining <= 0.0001 and not link_here:
                    continue
            partner_name = self._partner_label(line)
            task_name = line.task_id.display_name if line.task_id else ""
            alloc_label = (line.alloc_partner_label or "").lower()
            if needle and needle not in (partner_name or "").lower() and needle not in (task_name or "").lower() and needle not in alloc_label:
                continue
            rows.append((partner_name, line, amount))
        rows.sort(key=lambda item: ((item[0] or "").lower(), (item[1].task_id.name or "").lower(), item[1].id))
        return rows

    def _line_edit_map(self):
        """Preserve checkbox + amount while reloading filtered rows."""
        self.ensure_one()
        edits = {}
        for pick in self.line_ids:
            if not pick.source_line_id:
                continue
            edits[pick.source_line_id.id] = {
                "selected": bool(pick.selected),
                "amount_allocated": pick.amount_allocated or 0.0,
            }
        return edits

    def _prepare_line_vals_list(self, edit_map=None):
        self.ensure_one()
        vals_list = []
        seq = 10
        target = self.target_line_id
        target_partner_name = self._partner_label(target) if target else ""
        edit_map = edit_map or {}
        for _label, line, amount in self._source_lines_with_month_amount():
            partner = line._resolved_partner()
            if partner and not line.partner_id:
                line.partner_id = partner.id
            allocated = self._link_amount(line)
            # Same text as main table Allocated-from column (force into stored Char)
            alloc_label = (line.alloc_partner_label or "").strip()
            if not alloc_label:
                alloc_label = (self._opposite_alloc_partner_labels(line) or "").strip()
            # If this pair already has amount, at least show the Allocate-on partner
            if not alloc_label and (allocated or target_partner_name):
                alloc_label = target_partner_name
            vals = {
                "sequence": seq,
                "source_line_id": line.id,
                "amount_month": amount,
                "amount_allocated": allocated,
                "selected": bool(allocated),
                "alloc_partner_label": alloc_label or False,
                "target_partner_name": target_partner_name or False,
            }
            if line.id in edit_map:
                vals["selected"] = edit_map[line.id]["selected"]
                vals["amount_allocated"] = edit_map[line.id]["amount_allocated"]
            vals_list.append(vals)
            seq += 10
        return vals_list

    def _load_lines(self, edit_map=None):
        self.ensure_one()
        # Refresh link-derived labels/amounts on opposite rows (same as main table)
        side_lines = self.forecast_id._side_line_records(data_only=True, side=self.source_side)
        if side_lines:
            self.forecast_id._sync_alloc_fields_from_links(side_lines)
        if edit_map is None:
            edit_map = self._line_edit_map()
        self.line_ids.unlink()
        vals_list = self._prepare_line_vals_list(edit_map=edit_map)
        if vals_list:
            for vals in vals_list:
                vals["wizard_id"] = self.id
            self.env["erp.forecast.alloc.pick.line"].create(vals_list)
        return True

    def action_filter(self):
        self.ensure_one()
        self._load_lines()
        return self._reopen()

    def action_toggle_unallocated(self):
        """Toggle Unallocated-only ↔ Show all (Income and Expense pick)."""
        self.ensure_one()
        self.show_unallocated = not self.show_unallocated
        self._load_lines()
        return self._reopen()

    @api.onchange("search_text", "show_unallocated")
    def _onchange_alloc_pick_filter(self):
        """Live search / unallocated filter without requiring Search click."""
        if not self.forecast_id or not self.target_line_id or not self.source_side:
            return
        edit_map = self._line_edit_map()
        vals_list = self._prepare_line_vals_list(edit_map=edit_map)
        self.line_ids = [(5, 0, 0)] + [(0, 0, vals) for vals in vals_list]

    def action_open_create(self):
        """Open Create so user can add an opposite-side task and allocate it."""
        self.ensure_one()
        create = self.env["erp.forecast.alloc.create.wizard"].create({
            "pick_wizard_id": self.id,
            "forecast_id": self.forecast_id.id,
            "target_line_id": self.target_line_id.id,
            "source_side": self.source_side,
        })
        title = _("Add Income Task") if self.source_side == "income" else _("Add Expense Task")
        return {
            "type": "ir.actions.act_window",
            "name": title,
            "res_model": "erp.forecast.alloc.create.wizard",
            "res_id": create.id,
            "view_mode": "form",
            "target": "new",
        }

    def _reopen(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "context": {"dialog_size": "extra-large"},
        }

    def _ensure_source_line_for_task(self, task, amount_month=0.0):
        """Find or create the opposite-side forecast line for a task."""
        self.ensure_one()
        forecast = self.forecast_id
        side = self.source_side
        if not task or not forecast or not side:
            raise UserError(_("Pick a task to add."))
        task_type = getattr(task, "erp_task_type", "income") or "income"
        if side == "expense" and task_type != "expense":
            raise UserError(_("Select an expense task."))
        if side == "income" and task_type == "expense":
            raise UserError(_("Select an income task."))
        Line = self.env["erp.forecast.line"]
        line = Line.search([
            ("forecast_id", "=", forecast.id),
            ("task_id", "=", task.id),
            ("line_side", "=", side),
            ("display_type", "=", False),
        ], limit=1)
        key = forecast._current_dues_month_key()
        month_field = "amount_%s" % key
        if line:
            vals = {}
            if amount_month and (getattr(line, month_field, 0.0) or 0.0) != amount_month:
                vals[month_field] = amount_month
            partner = line._resolved_partner()
            if partner and not line.partner_id:
                vals["partner_id"] = partner.id
            if not line.line_visible:
                vals["line_visible"] = True
            if vals:
                line.write(vals)
            return line
        contract = False
        if "service_contract_id" in task._fields and task.service_contract_id:
            contract = task.service_contract_id
        vals = forecast._forecast_line_vals_from_task(task, contract, forecast=forecast)
        vals["forecast_id"] = forecast.id
        vals["line_side"] = side
        vals["line_visible"] = True
        siblings = forecast._side_line_records(data_only=True, side=side)
        vals["sequence"] = (max(siblings.mapped("sequence") or [0]) + 10)
        vals["line_sr"] = (max(siblings.mapped("line_sr") or [0]) + 1)
        if amount_month:
            vals[month_field] = amount_month
        return Line.create(vals)

    def _pair_from_pick(self, pick):
        source = pick.source_line_id
        target = self.target_line_id
        if source.line_side == "income":
            return source, target
        return target, source

    def action_apply(self, line_ids=None):
        """Keep links only for ticked rows with amount; unselect and/or zero removes allocation."""
        self.ensure_one()
        target = self.target_line_id
        if not target:
            raise UserError(_("The selected forecast row is missing."))
        forecast = self.forecast_id
        touched = target
        rows = self.line_ids.filtered(lambda line: line.source_line_id)
        if line_ids:
            # Prefer the rows the UI flushed (amounts); still include other wizard lines
            # so unselected partners can be cleared.
            flushed = self.line_ids.browse(line_ids).exists().filtered(lambda line: line.source_line_id)
            rows = (rows | flushed)
        if not rows:
            raise UserError(_("No partner rows to save."))
        kept = 0
        for pick in rows:
            income, expense = self._pair_from_pick(pick)
            if income.line_side != "income" or expense.line_side != "expense":
                continue
            amount = pick.amount_allocated or 0.0
            if pick.selected and not amount and self.wizard_mode == "pick":
                amount = pick.amount_month or 0.0
            keep = bool(pick.selected) and amount > 0
            if keep:
                forecast._upsert_alloc_link(income, expense, amount)
                kept += 1
            else:
                # Unselected and/or zero → drop allocation for this pair
                forecast._clear_alloc_link(income, expense)
            touched |= pick.source_line_id
        if not kept:
            had_existing = any(self._link_amount(line.source_line_id) for line in rows)
            if not had_existing:
                raise UserError(_("Tick at least one task row, then Use Selected Task."))
        forecast._sync_alloc_fields_from_links(touched)
        # Work finished — clear forecast row checkbox so next Load Partner is clean
        forecast._clear_line_selections()
        return {"type": "ir.actions.act_window_close"}


class ErpForecastAllocPickLine(models.TransientModel):
    _name = "erp.forecast.alloc.pick.line"
    _description = "Forecast Load Partner Line"
    _order = "sequence, id"

    wizard_id = fields.Many2one("erp.forecast.alloc.pick.wizard", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    selected = fields.Boolean(string=" ")
    display_type = fields.Selection([("line_section", "Section")])
    name = fields.Char(string="Section")
    source_line_id = fields.Many2one("erp.forecast.line", ondelete="cascade")
    # Same columns as main Income / Expense Alloc tables (related from source line)
    line_sr = fields.Integer(related="source_line_id.line_sr", readonly=True, string="Sr.")
    line_label = fields.Char(related="source_line_id.line_label", readonly=True, string="Task Name")
    task_id = fields.Many2one(related="source_line_id.task_id", readonly=True, string="Task")
    invoice_frequency = fields.Selection(
        related="source_line_id.invoice_frequency",
        readonly=True,
        string="Inv. Frequency",
    )
    est_hours_freq = fields.Float(
        related="source_line_id.est_hours_freq",
        readonly=True,
        string="Est Hrs (Freq)",
    )
    contract_amount = fields.Float(
        related="source_line_id.contract_amount",
        readonly=True,
        digits=(16, 0),
    )
    partner_id = fields.Many2one(
        related="source_line_id.partner_id",
        readonly=True,
        string="Partner",
    )
    amount_current = fields.Float(
        related="source_line_id.amount_current",
        readonly=True,
        string="Current",
        digits=(16, 0),
    )
    # Stored (not related) so popup always shows names — filled in _prepare_line_vals_list
    alloc_partner_label = fields.Char(string="Allocated from")
    target_partner_name = fields.Char(
        string="Allocate-on Partner",
        help="Partner of the selected (Allocate on) forecast line.",
    )
    # Editable amount for this pair (Apply); prefilled from existing link
    amount_allocated = fields.Float(string="Allocated Amount", digits=(16, 0))
    amount_due = fields.Float(
        related="source_line_id.amount_due",
        readonly=True,
        string="Balance Pending",
        digits=(16, 0),
    )
    amount_month = fields.Float(string="AUG", digits=(16, 0))
    amount_balance = fields.Float(
        related="source_line_id.amount_due",
        readonly=True,
        string="Balance",
        digits=(16, 0),
    )


class ErpForecastAllocCreateWizard(models.TransientModel):
    _name = "erp.forecast.alloc.create.wizard"
    _description = "Forecast Alloc Create Task"

    pick_wizard_id = fields.Many2one(
        "erp.forecast.alloc.pick.wizard",
        required=True,
        ondelete="cascade",
    )
    forecast_id = fields.Many2one("erp.forecast", required=True, ondelete="cascade")
    target_line_id = fields.Many2one("erp.forecast.line", required=True, ondelete="cascade")
    source_side = fields.Selection(
        [("income", "Income"), ("expense", "Expenses")],
        required=True,
    )
    month_label = fields.Char(related="forecast_id.dues_month_label", readonly=True)
    target_task_id = fields.Many2one(related="target_line_id.task_id", readonly=True)
    task_id = fields.Many2one(
        "project.task",
        string="Task Name",
        required=True,
    )
    partner_id = fields.Many2one("res.partner", string="Partner", readonly=True)
    amount_month = fields.Float(string="Month Amount", digits=(16, 0))
    amount_allocated = fields.Float(string="Allocate", digits=(16, 0))

    @api.onchange("source_side")
    def _onchange_source_side_domain(self):
        if self.source_side == "expense":
            return {"domain": {"task_id": [("erp_task_type", "=", "expense")]}}
        return {
            "domain": {
                "task_id": [
                    "|",
                    ("erp_task_type", "=", False),
                    ("erp_task_type", "!=", "expense"),
                ]
            }
        }

    @api.onchange("task_id")
    def _onchange_task_id(self):
        task = self.task_id
        if not task:
            self.partner_id = False
            return
        if self.source_side == "expense" and task.erp_vendor_partner_id:
            self.partner_id = task.erp_vendor_partner_id
        else:
            self.partner_id = task.partner_id if "partner_id" in task._fields else False
        forecast = self.forecast_id
        contract = False
        if "service_contract_id" in task._fields and task.service_contract_id:
            contract = task.service_contract_id
        if forecast:
            vals = forecast._forecast_line_vals_from_task(task, contract, forecast=forecast)
            key = forecast._current_dues_month_key()
            amount = vals.get("amount_%s" % key) or vals.get("contract_amount") or 0.0
            self.amount_month = amount
            if not self.amount_allocated:
                self.amount_allocated = amount

    def action_create_and_allocate(self):
        self.ensure_one()
        pick = self.pick_wizard_id
        if not pick:
            raise UserError(_("The Load Partner popup is missing."))
        task = self.task_id
        if not task:
            raise UserError(_("Select a task to add."))
        amount_month = self.amount_month or 0.0
        amount = self.amount_allocated or amount_month or 0.0
        if not amount:
            raise UserError(_("Enter an allocate amount."))
        if not amount_month:
            amount_month = amount
        source = pick._ensure_source_line_for_task(task, amount_month=amount_month)
        target = pick.target_line_id
        forecast = pick.forecast_id
        if source.line_side == "income":
            income, expense = source, target
        else:
            income, expense = target, source
        if income.line_side != "income" or expense.line_side != "expense":
            raise UserError(_("Income and expense sides do not match for allocation."))
        forecast._upsert_alloc_link(income, expense, amount)
        forecast._sync_alloc_fields_from_links(income | expense)
        pick._load_lines()
        for row in pick.line_ids.filtered(lambda rec: rec.source_line_id == source):
            row.write({
                "selected": True,
                "amount_allocated": amount,
            })
        return pick._reopen()
