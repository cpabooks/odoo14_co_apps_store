# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

STATEMENT_HUB_ITEMS = (
    ("action_cpabooks_create_group_invoice", "Create Group Invoice"),
    ("action_cpabooks_open_group_invoices", "Open Invoices"),
    ("action_cpabooks_reset_contractual_statement", "Reset Statement"),
    ("action_cpabooks_print_full_statement", "Full Statement PDF"),
    ("action_cpabooks_print_due_statement", "Due Statement PDF"),
    ("action_cpabooks_print_in_progress_statement", "In Progress Statement PDF"),
    ("action_cpabooks_print_partner_customer_statement", "Partner Customer Statement PDF"),
    ("action_cpabooks_print_partners_partner_statement", "Partner's Partner Statement PDF"),
    ("action_cpabooks_export_full_statement_excel", "Full Statement Excel"),
    ("action_cpabooks_export_due_statement_excel", "Due Statement Excel"),
    ("action_cpabooks_export_in_progress_statement_excel", "In Progress Statement Excel"),
    ("action_cpabooks_export_partner_customer_statement_excel", "Partner Customer Statement Excel"),
    ("action_cpabooks_export_partners_partner_statement_excel", "Partner's Partner Statement Excel"),
)


class ErpServiceStatementHubWizard(models.TransientModel):
    _name = "erp.service.statement.hub.wizard"
    _description = "STATEMENTS"

    source_model = fields.Char(required=True)
    source_id = fields.Integer(required=True)
    line_ids = fields.One2many(
        "erp.service.statement.hub.line",
        "wizard_id",
        string="STATEMENTS",
    )

    def action_load_lines(self):
        self.ensure_one()
        Line = self.env["erp.service.statement.hub.line"]
        self.line_ids.unlink()
        seq = 10
        for method, label in STATEMENT_HUB_ITEMS:
            Line.create({
                "wizard_id": self.id,
                "sequence": seq,
                "name": label,
                "method_name": method,
            })
            seq += 10
        return True


class ErpServiceStatementHubLine(models.TransientModel):
    _name = "erp.service.statement.hub.line"
    _description = "STATEMENTS line"
    _order = "sequence, id"

    wizard_id = fields.Many2one(
        "erp.service.statement.hub.wizard",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Statement", required=True, readonly=True)
    method_name = fields.Char(required=True)

    def action_open(self):
        self.ensure_one()
        host = self.wizard_id
        record = self.env[host.source_model].browse(host.source_id)
        if not record.exists() or not hasattr(record, self.method_name):
            raise UserError(_("Statement action is not available."))
        return getattr(record, self.method_name)()
