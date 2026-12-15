# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape
from odoo.tools.misc import formatLang


SPT_PF_STEPS = [
    ("register", "L1 SPT Register"),
    ("order", "L2 SPT Orders"),
    ("bill", "L3 SPT Bills"),
    ("payment", "L4 SPT Payments"),
]


class ErpServiceSptLineProcessflow(models.Model):
    _inherit = "erp.service.spt.line"

    spt_processflow_html = fields.Html(
        string="Process Flow Table - SPT",
        compute="_compute_spt_processflow_html",
        sanitize=False,
    )

    def _spt_pf_money(self, amount, zero_as_dash=True):
        self.ensure_one()
        if amount is None or amount is False:
            return "—"
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            return "—"
        if zero_as_dash and amount == 0.0:
            return "—"
        currency = self.currency_id or self.env.company.currency_id
        return formatLang(self.env, amount, currency_obj=currency)

    def _spt_pf_status_pill(self, key, label):
        return (
            '<span class="o_erp_pf_pill o_erp_pf_pill_%s">%s</span>'
            % (html_escape(key), html_escape(label))
        )

    def _spt_pf_link(self, model, res_id, label):
        if not res_id:
            return html_escape(label or "—")
        try:
            res_int = int(res_id)
        except (TypeError, ValueError):
            return html_escape(label or "—")
        href = "/web#id=%s&model=%s&view_type=form" % (res_int, model)
        return '<a href="%s">%s</a>' % (html_escape(href), html_escape(label or "—"))

    def _spt_pf_scope_label(self):
        self.ensure_one()
        spt = self.spt_id
        if spt and "contract_scope_id" in spt._fields and spt.contract_scope_id:
            return spt.contract_scope_id.display_name
        if self.expense_type_id:
            return self.expense_type_id.display_name
        return "—"

    def _spt_pf_freq_label(self):
        self.ensure_one()
        spt = self.spt_id
        if spt and spt.frequency:
            return dict(spt._fields["frequency"].selection).get(spt.frequency, spt.frequency)
        return "—"

    def _spt_pf_bills(self):
        self.ensure_one()
        Move = self.env["account.move"].sudo()
        bills = self.bill_id
        if "service_spt_line_id" in Move._fields:
            bills |= Move.search([
                ("service_spt_line_id", "=", self.id),
                ("move_type", "in", ("in_invoice", "in_refund")),
                ("state", "!=", "cancel"),
            ])
        return bills.filtered(lambda m: m.state != "cancel")

    def _spt_pf_payments(self):
        self.ensure_one()
        bills = self._spt_pf_bills().filtered(lambda m: m.state == "posted")
        payments = self.env["account.payment"]
        for bill in bills:
            if hasattr(bill, "_get_reconciled_payments"):
                payments |= bill._get_reconciled_payments()
        return payments

    def _spt_pf_is_paid(self):
        self.ensure_one()
        if self.status == "paid":
            return True
        bills = self._spt_pf_bills().filtered(lambda m: m.state == "posted")
        if bills and all((b.payment_state or "") in ("paid", "in_payment") for b in bills):
            return True
        return False

    def _spt_pf_plan_amount(self):
        """Single payment-plan figure: user plan line, else latest document amount."""
        self.ensure_one()
        if self._spt_pf_is_paid():
            return 0.0
        if "payment_plan_line_ids" in self._fields and self.payment_plan_line_ids:
            return sum(self.payment_plan_line_ids.mapped("esd_amount") or [0.0])
        bills = self._spt_pf_bills()
        posted = bills.filtered(lambda m: m.state == "posted")
        if posted:
            residual = sum(posted.mapped("amount_residual"))
            if residual > 0.004:
                return residual
        if bills:
            return sum(bills.mapped("amount_total")) or (self.amount or 0.0)
        return self.amount or 0.0

    def _spt_pf_plan_row_key(self):
        """Only the latest document shows Payment Plan; paid documents show none."""
        self.ensure_one()
        if self._spt_pf_is_paid():
            return False
        if self._spt_pf_payments():
            return "payment"
        if self._spt_pf_bills():
            return "bill"
        return "order"

    def _spt_processflow_rows(self):
        self.ensure_one()
        spt = self.spt_id
        amount = self.amount or 0.0
        money = self._spt_pf_money(amount)
        plan_key = self._spt_pf_plan_row_key()
        plan_one = self._spt_pf_money(self._spt_pf_plan_amount()) if plan_key else "—"
        dash = "—"
        scope = self._spt_pf_scope_label()
        freq = self._spt_pf_freq_label()
        bills = self._spt_pf_bills()
        payments = self._spt_pf_payments()
        rows = []

        def _row(sr, step, ref, amount_s, plan_s, status, action, flags):
            return {
                "sr": sr,
                "step": step,
                "ref": ref,
                "scope": scope,
                "freq": freq,
                "amount": amount_s,
                "plan": plan_s,
                "status": status,
                "action": action,
                "flags": flags or {},
            }

        if spt:
            rows.append(_row(
                "01", "L1 SPT Register",
                self._spt_pf_link("erp.service.spt", spt.id, spt.display_name or spt.name or "—"),
                self._spt_pf_money(spt.invoice_value or spt.total_amount or 0.0),
                dash,
                self._spt_pf_status_pill("linked", "Linked"),
                self._spt_pf_link("erp.service.spt", spt.id, "View Register"),
                {"ok": True},
            ))
        else:
            rows.append(_row(
                "01", "L1 SPT Register", "—", "—", "—",
                self._spt_pf_status_pill("missing", "Missing"),
                "Link SPT Register",
                {"missing": True, "pending": True},
            ))

        rows.append(_row(
            "02", "L2 SPT Orders",
            html_escape(self.name or "—"),
            money,
            plan_one if plan_key == "order" else dash,
            self._spt_pf_status_pill("created", (self.status or "open").title()),
            "Current order",
            {"ok": True, "review": not (self.amount or 0.0)},
        ))

        if bills:
            bill = bills[:1]
            bill_amt = sum(bills.mapped("amount_total"))
            state_lbl = (bill.state or "draft").title()
            pill = "created" if bill.state == "posted" else "pending"
            rows.append(_row(
                "03", "L3 SPT Bills",
                self._spt_pf_link("account.move", bill.id, bill.name or bill.display_name or "Draft Bill"),
                self._spt_pf_money(bill_amt, zero_as_dash=False),
                plan_one if plan_key == "bill" else dash,
                self._spt_pf_status_pill(pill, state_lbl),
                self._spt_pf_link("account.move", bill.id, "View Bill"),
                {"ok": bill.state == "posted", "pending": bill.state != "posted"},
            ))
        else:
            rows.append(_row(
                "03", "L3 SPT Bills", "—", "—", dash,
                self._spt_pf_status_pill("missing", "Missing"),
                "Create Bill",
                {"missing": True, "pending": True},
            ))

        paid = 0.0
        due = amount
        posted = bills.filtered(lambda m: m.state == "posted")
        if posted:
            residual = sum(posted.mapped("amount_residual"))
            total = sum(posted.mapped("amount_total"))
            paid = max(total - residual, 0.0)
            due = residual
        if payments:
            pay = payments[:1]
            status_key = "created" if due <= 0.004 else "review"
            status_lbl = "Fully Paid" if due <= 0.004 else "Partially Paid"
            rows.append(_row(
                "04", "L4 SPT Payments",
                self._spt_pf_link("account.payment", pay.id, pay.display_name or "Payment"),
                self._spt_pf_money(paid, zero_as_dash=False),
                plan_one if plan_key == "payment" else dash,
                self._spt_pf_status_pill(status_key, status_lbl),
                self._spt_pf_link("account.payment", pay.id, "View Payment"),
                {"ok": due <= 0.004, "pending": due > 0.004, "review": due > 0.004},
            ))
        elif posted:
            rows.append(_row(
                "04", "L4 SPT Payments", "—",
                self._spt_pf_money(paid, zero_as_dash=False),
                plan_one if plan_key == "payment" else dash,
                self._spt_pf_status_pill("pending", "Unpaid"),
                "Register Payment",
                {"pending": True},
            ))
        else:
            rows.append(_row(
                "04", "L4 SPT Payments", "—", "—", dash,
                self._spt_pf_status_pill("missing", "Missing"),
                "Create bill first",
                {"missing": True, "pending": True},
            ))
        return rows

    def _spt_processflow_ai(self, rows):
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
            parts.append("All SPT processflow steps look complete for this order.")
        else:
            nxt = (missing or review or pending or [None])[0]
            if nxt:
                parts.append(
                    "<strong>Next action:</strong> use <em>Revise SPT Steps</em> for <em>%s</em>."
                    % html_escape(nxt)
                )
        return (
            '<div class="o_erp_pf_ai">'
            '<div class="o_erp_pf_ai_title">AI analysis</div>'
            '<div class="o_erp_pf_ai_body">%s</div></div>'
            % " ".join(parts)
        )

    def _build_spt_processflow_html(self):
        self.ensure_one()
        rows = self._spt_processflow_rows()
        active_sr = None
        for row in rows:
            flags = row.get("flags") or {}
            if flags.get("missing") or flags.get("pending") or flags.get("review"):
                active_sr = row["sr"]
                break
        body = []
        for row in rows:
            tr_cls = "o_erp_pf_row"
            if active_sr and row["sr"] == active_sr:
                tr_cls += " o_erp_pf_row_active"
            body.append(
                "<tr class='%s'>"
                "<td class='o_erp_pf_sr'>%s</td><td>%s</td><td>%s</td>"
                "<td>%s</td><td>%s</td>"
                "<td class='o_erp_pf_num'>%s</td><td class='o_erp_pf_num'>%s</td>"
                "<td>%s</td><td>%s</td></tr>"
                % (
                    tr_cls,
                    html_escape(row["sr"]),
                    html_escape(row["step"]),
                    row["ref"],
                    html_escape(row.get("scope") or "—"),
                    html_escape(row.get("freq") or "—"),
                    row["amount"],
                    row["plan"],
                    row["status"],
                    row["action"],
                )
            )
        return (
            '<div class="o_erp_processflow" data-spt-line-id="%s">'
            '<div class="o_erp_pf_title">Process Flow Table - SPT</div>'
            '<table class="o_erp_pf_table"><thead><tr>'
            "<th>Sr.</th><th>Step / Record</th><th>Reference / Name</th>"
            "<th>Scope</th><th>Frequency</th>"
            "<th>Amount (AED)</th><th>Payment Plan</th><th>Status</th><th>Remarks / Action</th>"
            "</tr></thead><tbody>%s</tbody></table>%s</div>"
            % (self.id or 0, "".join(body), self._spt_processflow_ai(rows))
        )

    @api.depends("name", "amount", "status", "spt_id", "bill_id", "bill_state", "bill_payment_state")
    def _compute_spt_processflow_html(self):
        for line in self:
            line.spt_processflow_html = line._build_spt_processflow_html()

    def _spt_pf_relink_existing_bill(self):
        self.ensure_one()
        if self.bill_id:
            return self.bill_id
        bills = self._spt_pf_bills()
        if bills:
            self.bill_id = bills[:1].id
            return self.bill_id
        return self.env["account.move"]

    def action_spt_revise_steps(self):
        self.ensure_one()
        wizard = self.env["erp.service.spt.processflow.wizard"].create({
            "spt_line_id": self.id,
            "step_key": "register",
        })
        wizard._refresh_step_state()
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise SPT Steps"),
            "res_model": "erp.service.spt.processflow.wizard",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_spt_generate_all_steps(self):
        """One click: correct links, create missing bill, do not register payment."""
        self.ensure_one()
        wizard = self.env["erp.service.spt.processflow.wizard"].create({
            "spt_line_id": self.id,
            "step_key": "register",
        })
        wizard.action_generate_all_steps()
        form = self.env.ref("co_erp_tally.erp_service_spt_cont_order_form_view", raise_if_not_found=False)
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "erp.service.spt.line",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(form.id, "form")] if form else [(False, "form")],
            "target": "current",
            "context": {"erp_open_processflow": True},
        }


class ErpServiceSptProcessflowWizard(models.TransientModel):
    _name = "erp.service.spt.processflow.wizard"
    _description = "Revise SPT Steps"

    spt_line_id = fields.Many2one("erp.service.spt.line", required=True, ondelete="cascade")
    step_key = fields.Selection(SPT_PF_STEPS, default="register", required=True)
    step_title = fields.Char(readonly=True)
    step_hint = fields.Char(readonly=True)
    is_last_step = fields.Boolean()
    currency_id = fields.Many2one(related="spt_line_id.currency_id", readonly=True)
    register_name = fields.Char(string="Register Name")
    partner_id = fields.Many2one("res.partner", string="Vendor / Payee")
    order_name = fields.Char(string="Order Name")
    amount = fields.Monetary()
    due_date = fields.Date(string="Due Date")
    payment_plan_amount = fields.Monetary(string="Payment Plan")
    is_paid = fields.Boolean()
    ref_name = fields.Char(string="Linked Record", readonly=True)
    last_message = fields.Text(readonly=True)
    step_summary_html = fields.Html(sanitize=False)

    def _step_keys(self):
        return [key for key, _label in SPT_PF_STEPS]

    def _refresh_step_state(self):
        self.ensure_one()
        line = self.spt_line_id
        spt = line.spt_id
        keys = self._step_keys()
        if self.step_key not in keys:
            self.step_key = keys[0]
        labels = dict(SPT_PF_STEPS)
        self.step_title = labels.get(self.step_key) or self.step_key
        self.is_last_step = self.step_key == keys[-1]
        self.register_name = spt.name if spt else False
        self.partner_id = line.partner_id or (spt.partner_id if spt else False)
        self.order_name = line.name
        self.is_paid = line._spt_pf_is_paid()
        if self.is_paid:
            self.payment_plan_amount = 0.0
        else:
            self.payment_plan_amount = line._spt_pf_plan_amount()
        bills = line._spt_pf_bills()
        pays = line._spt_pf_payments()
        residual = 0.0
        posted = bills.filtered(lambda m: m.state == "posted")
        if posted:
            residual = sum(posted.mapped("amount_residual"))
        elif bills:
            residual = sum(bills.mapped("amount_total")) or (line.amount or 0.0)
        if self.step_key == "payment":
            self.amount = 0.0
            self.due_date = fields.Date.context_today(self)
        elif self.step_key == "bill":
            self.amount = line.amount or (bills[:1].amount_total if bills else 0.0)
            self.due_date = (
                (bills[:1].invoice_date if bills else False)
                or line.esd_payment_date
                or line.period_start
                or line.service_date
            )
        else:
            self.amount = line.amount
            self.due_date = line.esd_payment_date or line.period_start or line.service_date
        hints = {
            "register": _("Check register name and vendor, then Save & Next."),
            "order": _("Check order name, amount and due date, then Save & Next."),
            "bill": _("Create the vendor bill if it is missing. Amount and date apply to the bill."),
            "payment": _("Enter payment amount and date (remaining due AED %.2f).") % residual,
        }
        self.step_hint = hints.get(self.step_key, "")
        if self.step_key == "bill":
            self.ref_name = bills[:1].display_name if bills else _("No bill yet")
        elif self.step_key == "payment":
            self.ref_name = pays[:1].display_name if pays else _("No payment yet")
        else:
            self.ref_name = (spt.display_name if self.step_key == "register" and spt else line.name)
        self.step_summary_html = line._build_spt_processflow_html()
        return True

    def action_step_back(self):
        self.ensure_one()
        keys = self._step_keys()
        idx = keys.index(self.step_key) if self.step_key in keys else 0
        self.step_key = keys[max(idx - 1, 0)]
        self._refresh_step_state()
        return self._reopen()

    def _apply_current_step(self, create_missing=True):
        self.ensure_one()
        line = self.spt_line_id
        spt = line.spt_id
        msg = []
        if self.step_key == "register":
            if not spt:
                raise UserError(_("This order has no SPT register."))
            vals = {}
            if self.register_name and self.register_name != spt.name:
                vals["name"] = self.register_name
            if self.partner_id and spt.partner_id != self.partner_id:
                vals["partner_id"] = self.partner_id.id
            if vals:
                spt.write(vals)
                msg.append(_("Register updated."))
            else:
                msg.append(_("Register already linked."))
        elif self.step_key == "order":
            vals = {}
            if self.order_name and self.order_name != line.name:
                vals["name"] = self.order_name
            if self.amount is not False and abs((line.amount or 0.0) - (self.amount or 0.0)) > 0.004:
                vals["amount"] = self.amount or 0.0
            if self.due_date and line.esd_payment_date != self.due_date:
                vals["esd_payment_date"] = self.due_date
            if not (line.amount or 0.0) and spt:
                fallback = spt.invoice_value or spt.monthly_amount or spt.total_amount or 0.0
                if fallback and "amount" not in vals:
                    vals["amount"] = fallback
            if vals:
                line.write(vals)
                msg.append(_("Order updated."))
            else:
                msg.append(_("Order already complete."))
            if hasattr(line, "_sync_spt_pay_plan_from_due"):
                line._sync_spt_pay_plan_from_due()
            note = self._sync_one_payment_plan()
            if note:
                msg.append(note)
        elif self.step_key == "bill":
            bill = line._spt_pf_relink_existing_bill()
            if not bill and create_missing:
                bill = line._create_spt_bill()
                line.bill_id = bill.id
                msg.append(_("Bill created."))
            elif bill:
                if not line.bill_id:
                    line.bill_id = bill.id
                msg.append(_("Bill already linked."))
            else:
                msg.append(_("Bill still missing."))
            note = self._sync_one_payment_plan()
            if note:
                msg.append(note)
        elif self.step_key == "payment":
            if create_missing:
                msg.append(self._ensure_spt_payment())
                note = self._sync_one_payment_plan()
                if note:
                    msg.append(note)
            else:
                msg.append(_("Payment left pending (FULL SPT does not auto-pay)."))
        self.last_message = " ".join(msg)
        return msg

    def action_save_and_next(self):
        self.ensure_one()
        self._apply_current_step(create_missing=True)
        keys = self._step_keys()
        idx = keys.index(self.step_key) if self.step_key in keys else 0
        if idx < len(keys) - 1:
            self.step_key = keys[idx + 1]
        self._refresh_step_state()
        return self._reopen()

    def action_save_and_close(self):
        self.ensure_one()
        self._apply_current_step(create_missing=True)
        return {"type": "ir.actions.act_window_close"}

    def _sync_one_payment_plan(self):
        """Keep a single payment-plan line on the SPT order, or none if paid."""
        self.ensure_one()
        line = self.spt_line_id
        Plan = self.env["erp.document.payment.plan.line"].sudo().with_context(
            skip_spt_pay_plan_sync=True,
            skip_forecast_plan_esd_sync=True,
        )
        plans = line.payment_plan_line_ids if "payment_plan_line_ids" in line._fields else Plan.browse()
        if line._spt_pf_is_paid():
            if plans:
                plans.unlink()
            return _("Payment plan cleared (paid).")
        amount = self.payment_plan_amount or 0.0
        if amount <= 0.0001:
            return False
        due = self.due_date or line.esd_payment_date or line.period_start or line.service_date
        extra = plans[1:]
        if extra:
            extra.unlink()
        target = plans[:1]
        vals = {"esd_amount": amount, "esd_payment_date": due}
        if target:
            target.write(vals)
        else:
            Plan.create(dict(
                vals,
                spt_line_id=line.id,
                spt_id=line.spt_id.id if line.spt_id else False,
            ))
        return _("Payment plan set to AED %.2f.") % amount

    def _pick_spt_payment_journal(self):
        journals = self.env["account.journal"].search(
            [("type", "in", ("bank", "cash")), ("company_id", "=", self.env.company.id)],
            order="type, id",
        )
        for journal in journals:
            if journal.outbound_payment_method_ids:
                return journal
        return journals[:1]

    def _ensure_spt_payment(self):
        """Register vendor payment for wizard Amount against the unpaid bill."""
        line = self.spt_line_id
        bills = line._spt_pf_bills()
        if not bills:
            bill = line._spt_pf_relink_existing_bill()
            if not bill:
                bill = line._create_spt_bill()
                line.bill_id = bill.id
            bills = line._spt_pf_bills()
        if not bills:
            raise UserError(_("Create a bill before payment."))
        draft = bills.filtered(lambda m: m.state == "draft")
        for bill in draft:
            if hasattr(bill, "action_post"):
                bill.action_post()
        unpaid = bills.filtered(
            lambda m: (m.payment_state or "") not in ("paid", "in_payment") and m.state == "posted"
        )
        if not unpaid:
            pays = line._spt_pf_payments()
            if pays:
                return _("Payment already recorded: %s") % ", ".join(pays.mapped("name"))
            return _("Bill already paid.")
        bill = unpaid[0]
        residual = float(bill.amount_residual or 0.0)
        pay_amt = float(self.amount or 0.0)
        if pay_amt <= 0.0001:
            raise UserError(
                _("Enter the payment Amount to register (remaining due AED %.2f).") % residual
            )
        if pay_amt > residual + 0.0001:
            pay_amt = residual
        journal = self._pick_spt_payment_journal()
        if not journal:
            raise UserError(_("No Bank/Cash journal found to register the payment."))
        method = journal.outbound_payment_method_ids[:1]
        if not method:
            raise UserError(
                _("Journal %s has no outbound payment method. Pick Bank or Cash.")
                % journal.display_name
            )
        pay_date = self.due_date or fields.Date.context_today(self)
        Reg = self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=bill.ids,
            active_id=bill.id,
            mail_create_nosubscribe=True,
            mail_notrack=True,
            tracking_disable=True,
        )
        vals = {
            "journal_id": journal.id,
            "payment_method_id": method.id,
            "amount": pay_amt,
            "payment_date": pay_date,
            "communication": bill.name or line.name,
        }
        if bill.currency_id and "currency_id" in Reg._fields:
            vals["currency_id"] = bill.currency_id.id
        reg = Reg.create(vals)
        write_vals = {"amount": pay_amt}
        if "custom_partial_amount" in reg._fields:
            write_vals["custom_partial_amount"] = pay_amt
        reg.write(write_vals)
        reg.action_create_payments()
        return _("Payment of AED %.2f registered on %s.") % (pay_amt, pay_date)

    def action_generate_all_steps(self):
        self.ensure_one()
        keys = self._step_keys()
        notes = []
        for key in keys:
            self.step_key = key
            self._refresh_step_state()
            create_missing = key != "payment"
            notes.extend(self._apply_current_step(create_missing=create_missing) or [])
        self.step_key = keys[0]
        self._refresh_step_state()
        self.last_message = " ".join(notes)
        return True

    def _reopen(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Revise SPT Steps"),
            "res_model": "erp.service.spt.processflow.wizard",
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
