# -*- coding: utf-8 -*-
"""Dashboard > Documents VAT Returns (Abdus 2026-12-04).

One row per active VAT Filing project (same list as Documents Expiry): customer,
project, then one column per year from 2018 up to the present year. A cell shows the
quarters (Q1..Q4) of Documents > VAT Returns > VAT Returns <year> that hold a document
of the customer (a document directly in the year folder counts as "n doc").
Rebuilt every time the menu is opened.
"""
import re

from lxml import etree

from odoo import _, api, fields, models
from odoo.tools import html_escape

from .erp_service_doc_expiry import partner_key

FIRST_YEAR = 2018
LAST_YEAR = 2035
_VAT_RETURNS_FOLDER = "VAT Returns"


class ErpServiceDocVatReturnLine(models.Model):
    _name = "erp.service.doc.vat.return.line"
    _description = "Documents VAT Returns (VAT Filing projects)"
    _order = "serial, id"
    _rec_name = "project_id"

    serial = fields.Integer(string="Serial")
    partner_id = fields.Many2one("res.partner", string="Customer Name")
    project_id = fields.Many2one("project.project", string="Project Name", ondelete="cascade")
    qt_html = fields.Html(string="Quarters", sanitize=False, readonly=True)

    for _year in range(FIRST_YEAR, LAST_YEAR + 1):
        locals()["y%s" % _year] = fields.Char(string=str(_year))
    del _year

    @api.model
    def fields_view_get(self, view_id=None, view_type="form", toolbar=False, submenu=False):
        """Year columns only up to the present year."""
        res = super().fields_view_get(view_id=view_id, view_type=view_type, toolbar=toolbar, submenu=submenu)
        if view_type == "tree":
            present = fields.Date.context_today(self).year
            doc = etree.XML(res["arch"])
            for node in doc.xpath("//field[starts-with(@name, 'y')]"):
                found = re.match(r"^y(\d{4})$", node.get("name") or "")
                if found and int(found.group(1)) > present:
                    node.getparent().remove(node)
            res["arch"] = etree.tostring(doc, encoding="unicode")
        return res

    @api.model
    def _erp_year_folders(self):
        """{year: {folder id: quarter label or ''}} for VAT Returns <year> and its Q sub folders."""
        result = {}
        if "documents.folder" not in self.env:
            return result
        Folder = self.env["documents.folder"].sudo()
        present = fields.Date.context_today(self).year
        for year_folder in Folder.search([("name", "=ilike", "%s %%" % _VAT_RETURNS_FOLDER)]):
            found = re.match(r"^\s*VAT Returns\s+(\d{4})\s*$", year_folder.name or "", re.I)
            if not found:
                continue
            year = int(found.group(1))
            if year < FIRST_YEAR or year > min(present, LAST_YEAR):
                continue
            folders = result.setdefault(year, {})
            folders[year_folder.id] = ""
            for child in Folder.search([("parent_folder_id", "=", year_folder.id)]):
                folders[child.id] = (child.name or "").strip()
        return result

    @api.model
    def _erp_doc_link(self, doc):
        if doc.type == "url" and doc.url:
            href, target = doc.url, "_blank"
        elif doc.attachment_id:
            href, target = "/web/content/%s?download=true" % doc.attachment_id.id, ""
        else:
            return html_escape(doc.name or "-")
        return "<a href='%s'%s title='Download'><i class='fa fa-download'></i> %s</a>" % (
            html_escape(href), " target='_blank'" if target else "", html_escape(doc.name or "-"))

    @api.model
    def _erp_qt_html(self, years, cell_by_year):
        """Popup: one collapsible block per year (newest first), Q1..Q4 with the documents."""
        blocks = []
        for year in sorted(years, reverse=True):
            cell = cell_by_year.get(year) or {}
            quarters = cell.get("docs", {})
            have = [q for q in ("Q1", "Q2", "Q3", "Q4") if quarters.get(q)]
            badges = "".join(
                "<span style='display:inline-block;min-width:30px;text-align:center;margin-left:4px;padding:1px 6px;"
                "border-radius:10px;font-size:11px;font-weight:700;color:#fff;background:%s;'>%s</span>"
                % ("#16a34a" if q in have else "#9ca3af", q)
                for q in ("Q1", "Q2", "Q3", "Q4"))
            rows = []
            for label in ("Q1", "Q2", "Q3", "Q4") + tuple(sorted(k for k in quarters if k not in ("Q1", "Q2", "Q3", "Q4"))):
                docs = quarters.get(label) or []
                if not docs and label not in ("Q1", "Q2", "Q3", "Q4"):
                    continue
                rows.append("<tr><td style='width:110px;font-weight:700;padding:4px 8px;'>%s</td><td style='padding:4px 8px;'>%s</td></tr>" % (
                    html_escape(label or _("Year folder")),
                    "<br/>".join(self._erp_doc_link(doc) for doc in docs) if docs
                    else "<span style='color:#9ca3af;'>No document</span>"))
            blocks.append(
                "<details%s style='margin-bottom:6px;border:1px solid #dee2e6;border-radius:6px;'>"
                "<summary style='cursor:pointer;padding:6px 10px;background:#f1f5f9;font-weight:700;'>%s %s"
                "<span style='float:right;font-weight:400;color:#64748b;'>%s/4</span></summary>"
                "<table style='width:100%%;border-collapse:collapse;'>%s</table></details>"
                % (" open='open'" if have else "", year, badges, len(have), "".join(rows)))
        return "".join(blocks) or "<p>No VAT Returns folders.</p>"

    def action_view_qt(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("VAT Returns: %s") % (self.partner_id.display_name or self.project_id.display_name or ""),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.erp_service_doc_vat_return_form").id, "form")],
            "target": "new",
        }

    @api.model
    def action_open_doc_vat_returns(self):
        partner_of = self.env["erp.service.doc.expiry.line"]._erp_vat_filing_projects()
        projects = sorted(partner_of, key=lambda project: (
            (partner_of[project].display_name or "").lower(), (project.name or "").lower()))
        year_folders = self._erp_year_folders()
        names = {partner_key(p.commercial_partner_id) for p in partner_of.values() if p} - {""}
        # (customer key, year) -> {"docs": {quarter label ("" = year folder): [documents]}}
        cells = {}
        if year_folders and "documents.document" in self.env and names:
            folder_year = {}
            for year, folders in year_folders.items():
                for folder_id, label in folders.items():
                    folder_year[folder_id] = (year, label)
            docs = self.env["documents.document"].sudo().search([
                ("folder_id", "in", list(folder_year)),
                ("partner_id", "!=", False),
            ], order="name, id")
            for doc in docs:
                key = partner_key(doc.partner_id.commercial_partner_id)
                if key not in names:
                    continue
                year, label = folder_year[doc.folder_id.id]
                cells.setdefault((key, year), {"docs": {}})["docs"].setdefault(label, []).append(doc)
        present = fields.Date.context_today(self).year
        years = [year for year in range(FIRST_YEAR, min(present, LAST_YEAR) + 1)]
        vals_list = []
        for serial, project in enumerate(projects, start=1):
            partner = partner_of[project]
            key = partner_key(partner.commercial_partner_id) if partner else ""
            vals = {"serial": serial, "partner_id": partner.id or False, "project_id": project.id}
            cell_by_year = {}
            for year in years:
                cell = cells.get((key, year)) if key else None
                if not cell:
                    continue
                cell_by_year[year] = cell
                quarters = [q for q in ("Q1", "Q2", "Q3", "Q4") if cell["docs"].get(q)]
                loose = len(cell["docs"].get("", []))
                parts = quarters + (["%s doc" % loose] if loose else [])
                vals["y%s" % year] = " ".join(parts)
            vals["qt_html"] = self._erp_qt_html(years, cell_by_year)
            vals_list.append(vals)
        self.sudo().search([]).unlink()
        self.sudo().create(vals_list)
        return self.env.ref("co_erp_tally.erp_service_doc_vat_return_action").read()[0]
