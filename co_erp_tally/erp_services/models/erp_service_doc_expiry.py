# -*- coding: utf-8 -*-
"""Dashboard > Documents Expiry (Abdus 2026-12-04).

One row per active project with an open VAT Filing task: customer, project and the
expiry date of the customer's Trade License, Emirates ID and Passport (Documents app,
folders of the same name, latest expiry). Rebuilt every time the menu is opened.
"""
from odoo import api, fields, models

# Documents > Workspace "Documents - Clients" sub folders -> column
_DOC_PARENT_FOLDER = "Documents - Clients"
_DOC_FOLDERS = {
    "trade_license_expiry": "Trade License",
    "eid_expiry": "Emirates ID",
    "passport_expiry": "Passport",
    "trn_expiry": "VAT Certificate (TRN)",
    "tax_certificate_expiry": "Tax Certificate",
    "chamber_expiry": "Chamber of commerce",
}


def partner_key(partner):
    """Customer key for matching documents: the (commercial) contact name, case / spaces ignored."""
    return " ".join((partner.name or "").lower().split()) if partner else ""


class ErpServiceDocExpiryLine(models.Model):
    _name = "erp.service.doc.expiry.line"
    _description = "Documents Expiry (VAT Filing projects)"
    _order = "serial, id"
    _rec_name = "project_id"

    serial = fields.Integer(string="Serial")
    partner_id = fields.Many2one("res.partner", string="Customer Name")
    project_id = fields.Many2one("project.project", string="Project", ondelete="cascade")
    trade_license_expiry = fields.Date(string="Trade Licence")
    eid_expiry = fields.Date(string="EID")
    passport_expiry = fields.Date(string="Passport")
    trn_expiry = fields.Date(string="VAT Certificate (TRN)")
    tax_certificate_expiry = fields.Date(string="Tax Certificate")
    chamber_expiry = fields.Date(string="Chamber of Commerce")

    @api.model
    def _erp_vat_filing_projects(self):
        Task = self.env["project.task"].sudo()
        tasks = Task.search([
            ("project_id", "!=", False),
            "|",
            ("contract_scope_id.name", "ilike", "VAT Filing"),
            ("contract_scope_id.name", "=ilike", "VAT 201"),
        ])
        projects = tasks.mapped("project_id").filtered("active")
        if "project_state_id" in projects._fields:
            projects = projects.filtered(lambda project: not any(
                word in (project.project_state_id.name or "").lower() for word in ("closed", "done")))
        # Customer: the project's, else the customer of its VAT Filing task.
        partner_by_project = {}
        for task in tasks:
            if task.partner_id and task.project_id.id not in partner_by_project:
                partner_by_project[task.project_id.id] = task.partner_id
        return {project: (project.partner_id or partner_by_project.get(project.id) or self.env["res.partner"])
                for project in projects}

    @api.model
    def _erp_expiry_by_partner(self, partners):
        """{(customer key, field name): latest expiry date}"""
        result = {}
        if "documents.document" not in self.env or not partners:
            return result
        Folder = self.env["documents.folder"].sudo()
        Document = self.env["documents.document"].sudo()
        # Same customer saved twice (two contacts, same name): match the documents by name.
        names = {partner_key(p) for p in partners.mapped("commercial_partner_id")} - {""}
        for field_name, folder_name in _DOC_FOLDERS.items():
            folders = Folder.search([("name", "=ilike", folder_name),
                                     ("parent_folder_id.name", "=ilike", _DOC_PARENT_FOLDER)])
            if not folders:
                folders = Folder.search([("name", "=ilike", folder_name)])
            if not folders:
                continue
            docs = Document.search([
                ("folder_id", "in", folders.ids),
                ("partner_id", "!=", False),
                ("expiry_date", "!=", False),
            ])
            for doc in docs:
                name = partner_key(doc.partner_id.commercial_partner_id)
                if name not in names:
                    continue
                key = (name, field_name)
                if not result.get(key) or doc.expiry_date > result[key]:
                    result[key] = doc.expiry_date
        return result
        Folder = self.env["documents.folder"].sudo()
        Document = self.env["documents.document"].sudo()
        commercial = partners.mapped("commercial_partner_id")
        # Same customer saved twice (two contacts, same name): match the documents by name too.
        names = {partner_key(p) for p in commercial if partner_key(p)}
        commercial_ids = (commercial | self.env["res.partner"].sudo().search([("name", "in", [p.name for p in commercial if p.name])])).ids
        for field_name, folder_name in _DOC_FOLDERS.items():
            folders = Folder.search([("name", "=ilike", folder_name),
                                     ("parent_folder_id.name", "=ilike", _DOC_PARENT_FOLDER)])
            if not folders:
                folders = Folder.search([("name", "=ilike", folder_name)])
            if not folders:
                continue
            docs = Document.search([
                ("folder_id", "in", folders.ids),
                ("partner_id.commercial_partner_id", "in", commercial_ids),
                ("expiry_date", "!=", False),
            ]) if commercial_ids else []
            for doc in docs:
                key = (partner_key(doc.partner_id.commercial_partner_id), field_name)
                if not result.get(key) or doc.expiry_date > result[key]:
                    result[key] = doc.expiry_date
        return result

    @api.model
    def action_open_doc_expiry(self):
        partner_of = self._erp_vat_filing_projects()
        projects = sorted(partner_of, key=lambda project: (
            (partner_of[project].display_name or "").lower(), (project.name or "").lower()))
        partners = self.env["res.partner"]
        for partner in partner_of.values():
            partners |= partner
        expiry = self._erp_expiry_by_partner(partners)
        vals_list = []
        for serial, project in enumerate(projects, start=1):
            partner = partner_of[project]
            commercial = partner_key(partner.commercial_partner_id) if partner else False
            vals = {"serial": serial, "partner_id": partner.id or False, "project_id": project.id}
            for field_name in _DOC_FOLDERS:
                vals[field_name] = expiry.get((commercial, field_name), False) if commercial else False
            vals_list.append(vals)
        self.sudo().search([]).unlink()
        self.sudo().create(vals_list)
        return self.env.ref("co_erp_tally.erp_service_doc_expiry_action").read()[0]
