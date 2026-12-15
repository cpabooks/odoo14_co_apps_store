# -*- coding: utf-8 -*-
"""Dashboard additions (Abdus 2026-12-04, 14.0.1.2.835).

* Change User keeps several users (or All) per user; only the first open defaults to the user.
* VT Regi (VAT Registration tasks), CT Regi, Amendment, De-Registration tabs (tasks only).
* CT Filing tab: CT Filing tasks by due date, Reset date moves them one year ahead.
* Documents: upload wizard (Documents Expiry / VAT Returns) and open the customer's documents.
* Project Overview popup (tasks, statuses, activities, VAT / CT filing summary).
"""
import base64
import re

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_escape


def pytz_utc_to(value, tz):
    """Naive UTC datetime -> naive datetime in tz."""
    import pytz
    return pytz.utc.localize(value).astimezone(tz).replace(tzinfo=None)


# Scope group of the dashboard (Abdus 2026-12-13): one tab for every Scope Policy scope that had none.
# (field, page name, title, text the scope name contains, Font Awesome icon)
EXTRA_SCOPE_TABS = [
    ("scope_audit_html", "erp_dashboard_scope_audit", "Audit Support", "audit support", "\\f002"),
    ("scope_bookkeeping_html", "erp_dashboard_scope_bookkeeping", "Bookkeeping", "bookkeeping", "\\f02d"),
    ("scope_cfo_html", "erp_dashboard_scope_cfo", "CFO Services", "cfo services", "\\f201"),
    ("scope_erp_amc_html", "erp_dashboard_scope_erp_amc", "ERP AMC", "erp amc", "\\f021"),
    ("scope_erp_custom_html", "erp_dashboard_scope_erp_custom", "ERP Customization", "erp customization", "\\f0ad"),
    ("scope_erp_impl_html", "erp_dashboard_scope_erp_impl", "ERP Implementation", "erp implementation", "\\f135"),
    ("scope_module_sales_html", "erp_dashboard_scope_module_sales", "Module Sales", "module sales", "\\f07a"),
    ("scope_penalty_html", "erp_dashboard_scope_penalty", "Penalty Application", "penalty", "\\f071"),
    ("scope_various_html", "erp_dashboard_scope_various", "Various Works", "various works", "\\f0ca"),
]


def _scope_name(task):
    return " ".join(((task.contract_scope_id.name if task.contract_scope_id else "") or "").lower().split())


def _print_tab(task, kind):
    """Print Pending Task, after This Month: the dashboard tab a row belongs to (scope first)."""
    if task:
        name = _scope_name(task)
        for key, tab in (("vtr", "VT Regi"), ("ctr", "CT Regi"), ("amend", "Amendment"), ("dereg", "De-Registration")):
            if _scope_matches(task, key):
                return tab
        if "ct filing" in name:
            return "CT Filing"
        if "vat filing" in name or name == "vat 201":
            return "VTF"
    return {"Activity": "Activity", "DT": "DT", "Ticket": "Ticket"}.get(kind, "Task")


def _scope_matches(task, key):
    name = _scope_name(task)
    if key == "vtr":
        return name == "vat registration"
    if key == "ctr":
        return name in ("ct registration", "corporate tax registration")
    if key == "amend":
        return "amendment" in name
    if key == "dereg":
        return "deregistration" in name.replace("-", "").replace(" ", "")
    if key.startswith("has:"):
        return key[4:] in name
    return True


def _short(text, words=3):
    parts = (text or "").split()
    return " ".join(parts[:words]) + (" …" if len(parts) > words else "")


def _short_note(text, limit=140):
    """Long notes (pasted tracebacks) cut so the print row stays small."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def _fmt_hours(hours, blank_zero=True):
    """Float hours -> HH:MM (Odoo float_time), blank when unset."""
    try:
        value = float(hours or 0.0)
    except (TypeError, ValueError):
        return "-"
    if not value:
        return "-" if blank_zero else "00:00"
    minutes = int(round(abs(value) * 60.0))
    return "%s%02d:%02d" % ("-" if value < 0 else "", minutes // 60, minutes % 60)



def _max_words(text, limit):
    """Print Pending Task: keep rows short, first `limit` words then an ellipsis."""
    words = (text or "").split()
    return " ".join(words[:limit]) + (" \u2026" if len(words) > limit else "")

class ResUsersDashboardPref(models.Model):
    _inherit = "res.users"

    erp_dash_user_ids = fields.Many2many(
        "res.users", "erp_dash_pref_user_rel", "owner_id", "user_id",
        string="Dashboard users", help="Users the My Activity Dashboard shows (Change User), kept until changed.")
    erp_dash_scope = fields.Selection([("selected", "Selected"), ("all", "All")], string="Dashboard scope")


class ErpServiceDashboardTabsV835(models.TransientModel):
    _inherit = "erp.service.dashboard"

    my_ct_regi_html = fields.Html(sanitize=False, readonly=True)
    my_amendment_html = fields.Html(sanitize=False, readonly=True)
    my_dereg_html = fields.Html(sanitize=False, readonly=True)
    ct_filing_html = fields.Html(sanitize=False, readonly=True)
    scope_audit_html = fields.Html(sanitize=False, readonly=True)
    scope_bookkeeping_html = fields.Html(sanitize=False, readonly=True)
    scope_cfo_html = fields.Html(sanitize=False, readonly=True)
    scope_erp_amc_html = fields.Html(sanitize=False, readonly=True)
    scope_erp_custom_html = fields.Html(sanitize=False, readonly=True)
    scope_erp_impl_html = fields.Html(sanitize=False, readonly=True)
    scope_module_sales_html = fields.Html(sanitize=False, readonly=True)
    scope_penalty_html = fields.Html(sanitize=False, readonly=True)
    scope_various_html = fields.Html(sanitize=False, readonly=True)

    # ------------------------------------------------------------------ Change User (multi, kept)
    @api.model
    def _erp_dash_pref_vals(self):
        """The logged-in user's kept Change User choice ({} = none yet: default is the user)."""
        user = self.env.user.sudo()
        if user.erp_dash_scope == "all":
            return {"assigned_scope": "all", "assigned_user_ids": [(5, 0, 0)]}
        users = user.erp_dash_user_ids.filtered(lambda u: u.active and not u.share)
        if users:
            return {"assigned_scope": "selected", "assigned_user_ids": [(6, 0, users.ids)]}
        return {}

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if not self.env.context.get("erp_dash_ignore_pref"):
            values.update(self._erp_dash_pref_vals())
        return values

    def write(self, vals):
        # A dashboard taken over by the logged-in user (stale URL) follows the kept choice.
        if set(vals) == {"dashboard_user_id"} and vals.get("dashboard_user_id") == self.env.uid:
            pref = self._erp_dash_pref_vals()
            if pref:
                return super().write(pref)
        users_changed = "assigned_user_ids" in vals and not self.env.context.get("erp_dash_no_pref")
        if users_changed:
            vals = dict(vals)
            vals.pop("assigned_scope", None)
        result = super().write(vals)
        if users_changed:
            # Change User tags (SAVE): no user = All users; the choice is kept for the next open.
            for dashboard in self:
                scope = "selected" if dashboard.assigned_user_ids else "all"
                if dashboard.assigned_scope != scope:
                    super(ErpServiceDashboardTabsV835, dashboard.with_context(erp_dash_no_pref=True)).write(
                        {"assigned_scope": scope})
            last = self[-1:]
            if last:
                self.env.user.sudo().write({
                    "erp_dash_scope": "selected" if last.assigned_user_ids else "all",
                    "erp_dash_user_ids": [(6, 0, last.assigned_user_ids.ids)],
                })
        return result

    @api.model_create_multi
    def create(self, vals_list):
        # Every open (menu, reload, new tab) creates a dashboard: start it with the kept Change User choice,
        # not the logged-in user (the base create filled the logged-in user before the choice was read).
        if not self.env.context.get("erp_dash_ignore_pref"):
            pref = self._erp_dash_pref_vals()
            if pref:
                for vals in vals_list:
                    if not ({"assigned_user_ids", "assigned_scope", "dashboard_user_id"} & set(vals)):
                        vals.update(pref)
        return super().create(vals_list)

    @api.onchange("assigned_scope", "assigned_user_ids")
    def _onchange_dashboard_filters(self):
        """Tags: empty = All users. Adding / removing a user is instant; the tabs are rebuilt on SAVE."""
        self.assigned_scope = "selected" if self.assigned_user_ids else "all"

    def action_dash_all_users(self):
        """Change User: All Users (kept for the next open until changed again)."""
        self.write({"assigned_user_ids": [(5, 0, 0)]})
        return True

    @api.model
    def erp_dash_set_users(self, dashboard_id, user_ids=None, scope=None):
        """Change User (SAVE): one or more users, or All; kept for the next open until changed again."""
        dashboard = self.browse(int(dashboard_id)).exists()
        me = self.env.user.sudo()
        if scope == "all":
            me.write({"erp_dash_scope": "all", "erp_dash_user_ids": [(5, 0, 0)]})
            vals = {"assigned_scope": "all", "assigned_user_ids": [(5, 0, 0)]}
        else:
            ids = [int(u) for u in (user_ids or []) if str(u).isdigit()]
            users = self.env["res.users"].sudo().browse(ids).exists().filtered(lambda u: u.active and not u.share)
            users = users or self.env.user
            me.write({"erp_dash_scope": "selected", "erp_dash_user_ids": [(6, 0, users.ids)]})
            vals = {"assigned_scope": "selected", "assigned_user_ids": [(6, 0, users.ids)]}
        if dashboard:
            dashboard.write(vals)
        return {"ok": True}

    def _build_dashboard_user_bar_html(self):
        """Change User is the tag field on the form now; the bar keeps the global search only."""
        self.ensure_one()
        return """
            <div class="o_erp_dashboard_user_bar o_erp_dash_user_bar_search_only">
                %s
                <div class="o_erp_gs_wrap">
                    <input type="search" class="o_erp_global_search" autocomplete="off"
                           placeholder="Search all tabs (keyword: project, task, customer, TID...)"/>
                    <span class="o_erp_gs_info"></span>
                </div>
            </div>
        """ % self._erp_today_hours_chips()

    def _erp_today_hours_chips(self):
        """Done today and what is left of the contact hour (contact - done), selected users (Abdus 2026-12-12)."""
        try:
            today = fields.Date.context_today(self)
            uids = self._selected_user_ids() or []
            done = sum((rec.get("hours") or 0.0)
                       for rec in self._erp_done_hours_range(today, today, uids).values()
                       if not uids or rec.get("user_id") in uids)
            contact = sum(self._erp_contact_hours_for_user(uid) for uid in uids)
        except Exception:
            return ""
        left = contact - done
        chip = ("<span class='o_erp_hours_chip' style='display:inline-flex;align-items:center;gap:6px;height:30px;"
                "padding:0 12px;border-radius:6px;font-size:13px;font-weight:600;white-space:nowrap;"
                "background:%s;color:#fff;margin-right:8px;' title='%s'><i class='fa %s'></i>%s <b>%s</b></span>")
        return (chip % ("#15803d", "Hours done today (selected users)", "fa-check-circle", "Done today",
                        _fmt_hours(done, blank_zero=False))
                + chip % ("#b42318" if left > 0.001 else "#0f766e",
                          "Contact hour %s minus done today" % _fmt_hours(contact, blank_zero=False),
                          "fa-hourglass-half", "Remaining",
                          "%s <small style='font-weight:400;opacity:.9;'>(Contact %s &#8722; Done %s)</small>" % (
                              _fmt_hours(left, blank_zero=False), _fmt_hours(contact, blank_zero=False),
                              _fmt_hours(done, blank_zero=False))))

    # ------------------------------------------------------------------ scope task tabs
    def _erp_open_my_tasks(self):
        tasks = super()._erp_open_my_tasks()
        key = self.env.context.get("erp_task_scope_key")
        if key:
            tasks = tasks.filtered(lambda task: _scope_matches(task, key))
        return tasks

    def _erp_scope_task_html(self, key, title):
        html = self.with_context(erp_task_scope_key=key)._build_my_task_html() or ""
        return html.replace('margin-bottom:0;">My Task</div>', 'margin-bottom:0;">%s</div>' % title, 1)

    def _build_my_registration_html(self):
        """VT Regi: VAT Registration tasks only (no activities)."""
        return self._erp_scope_task_html("vtr", "VT Regi")

    def _erp_build_v835_tabs(self):
        vals = {
            "my_ct_regi_html": self._erp_scope_task_html("ctr", "CT Regi"),
            "my_amendment_html": self._erp_scope_task_html("amend", "Amendment"),
            "my_dereg_html": self._erp_scope_task_html("dereg", "De-Registration"),
            "ct_filing_html": self._build_ct_filing_html(),
        }
        for field_name, _page, title, match, _icon in EXTRA_SCOPE_TABS:
            vals[field_name] = self._erp_scope_task_html("has:" + match, title)
        return vals

    def _refresh_project_dashboard_html(self):
        result = super()._refresh_project_dashboard_html()
        for dashboard in self:
            for name, value in dashboard._erp_build_v835_tabs().items():
                dashboard[name] = value
        return result

    def _refresh_live_activity_sections(self):
        result = super()._refresh_live_activity_sections()
        for dashboard in self:
            dashboard.with_context(erp_skip_dashboard_live_refresh=True).write(dashboard._erp_build_v835_tabs())
        return result

    # ------------------------------------------------------------------ CT Filing tab
    @api.model
    def _erp_ct_filing_tasks(self):
        return self.env["project.task"].sudo().search(
            [("contract_scope_id.name", "ilike", "CT Filing")], order="date_deadline, id")

    @api.model
    def _erp_ct_open_year(self):
        """CT Filing of a year end is due the next year by September: Oct-Dec open next year, else this year."""
        today = fields.Date.context_today(self)
        return today.year + 1 if today.month >= 10 else today.year

    def _build_ct_filing_html(self):
        """CT Filing <year> blocks (due date year); the running year open, the others folded."""
        self.ensure_one()
        open_year = self._erp_ct_open_year()
        by_year = {}
        for task in self._erp_ct_filing_tasks():
            year = task.date_deadline.year if task.date_deadline else 0
            by_year.setdefault(year, []).append(task)
        years = sorted(set(by_year) | {open_year - 1, open_year, open_year + 1})
        currency = self.env.company.currency_id
        blocks = []
        for year in years:
            tasks = by_year.get(year, [])
            rows = []
            total = 0.0
            done = 0
            for index, task in enumerate(tasks, start=1):
                key = self._vtf_status_key(task) or "todo"
                done += 1 if key == "done" else 0
                last = (task.last_action or "") if "last_action" in task._fields else ""
                nxt = (task.next_action or "") if "next_action" in task._fields else ""
                amount = task.service_amount if "service_amount" in task._fields else 0.0
                total += amount or 0.0
                customer = task.partner_id.display_name if task.partner_id else ""
                label = html_escape(task.display_name or task.name or "Task")
                rows.append(
                    "<tr class='o_vtf_list_row o_vtf_st_%s%s' data-task-id='%s'>"
                    "<td class='o_vtf_sr'>%s</td><td class='o_vtf_date'>%s</td>"
                    "<td class='o_vtf_task_cell'><a class='o_vtf_task' href='%s' title='%s'>%s</a></td>"
                    "<td title='%s'>%s</td>"
                    "<td class='o_ctf_amount'>%s</td>"
                    "<td class='o_vtf_status_cell o_vtf_status_%s'><select class='o_vtf_field o_vtf_status' data-task-id='%s'"
                    " data-field='erp_task_status' disabled='disabled'>%s</select></td>"
                    "<td class='o_vtf_text_cell'><textarea class='o_vtf_field o_vtf_text' data-task-id='%s' data-field='last_action'"
                    " rows='1' disabled='disabled'>%s</textarea><span class='o_vtf_short' title='%s'>%s</span></td>"
                    "<td class='o_vtf_text_cell'><textarea class='o_vtf_field o_vtf_text' data-task-id='%s' data-field='next_action'"
                    " rows='1' disabled='disabled'>%s</textarea><span class='o_vtf_short' title='%s'>%s</span></td></tr>"
                    % (key, " o_vtf_row_done" if key == "done" else "", task.id, index,
                       html_escape(self._format_dashboard_short_date(task.date_deadline) if task.date_deadline else "-"),
                       html_escape(self._record_url("project.task", task.id)), label, label,
                       html_escape(customer), html_escape(_short(customer, 2)),
                       html_escape("{:,.2f}".format(amount or 0.0)) if amount else "",
                       key, task.id, self._vtf_status_options_html(key),
                       task.id, html_escape(last), html_escape(last), html_escape(_short(last, 2)),
                       task.id, html_escape(nxt), html_escape(nxt), html_escape(_short(nxt, 3))))
            body = "".join(rows) or "<tr><td colspan='8'>No CT Filing task due in %s.</td></tr>" % (year or "-")
            blocks.append("""
                <details class="o_ctf_year"%s>
                    <summary><span>CT Filing %s</span>
                        <span class="o_ctf_year_info">%s task(s) · %s done · Cont. %s %s</span></summary>
                    <div class="o_vtf_list_pane" style="display:block;">
                        <table class="table table-sm table-bordered o_vtf_list_table o_ctf_table">
                            <colgroup><col style="width:34px"/><col style="width:64px"/><col style="width:27%%"/><col style="width:11%%"/>
                            <col style="width:78px"/><col style="width:104px"/><col/><col/></colgroup>
                            <thead><tr><th>Sr.</th><th>Due Date</th><th>Task</th><th>Customer</th><th>Amount</th><th>Status</th>
                            <th>Last Action</th><th>Next Action</th></tr></thead>
                            <tbody>%s</tbody>
                        </table>
                    </div>
                </details>""" % (
                " open='open'" if year == open_year else "", year or _("No due date"), len(tasks), done,
                html_escape(currency.symbol or ""), html_escape("{:,.2f}".format(total)), body))
        return """
            <div class="o_vtf_board o_ctf_board">
                <style>
                    .o_ctf_board .o_ctf_year { border:1px solid #cbd5e1; border-radius:4px; margin:0 0 6px; background:#fff; }
                    .o_ctf_board .o_ctf_year > summary { display:flex; align-items:center; gap:12px; padding:6px 10px; cursor:pointer;
                        font-weight:700; color:#fff; background:#15803d; list-style:none; font-size:15px; }
                    .o_ctf_board .o_ctf_year > summary::-webkit-details-marker { display:none; }
                    .o_ctf_board .o_ctf_year > summary::before { content:"\\25B8"; }
                    .o_ctf_board .o_ctf_year[open] > summary::before { content:"\\25BE"; }
                    .o_ctf_board .o_ctf_year_info { margin-left:auto; font-size:12px; font-weight:600; }
                    .o_ctf_board .o_ctf_table th, .o_ctf_board .o_ctf_table td { padding:1px 5px !important; line-height:1.25 !important;
                        white-space:nowrap !important; overflow:hidden; text-overflow:ellipsis; vertical-align:middle !important; font-size:12px; }
                    .o_ctf_board .o_ctf_table td.o_ctf_amount { text-align:right; }
                    .o_ctf_board .o_ctf_table textarea.o_vtf_text { height:22px !important; min-height:22px !important; resize:none;
                        padding:1px 4px; overflow:hidden; white-space:nowrap; }
                    .o_ctf_board .o_ctf_table select.o_vtf_status { height:20px !important; padding:0 2px; }
                </style>
                <div class="o_ctf_tools" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 6px;">
                    <label style="margin:0;font-weight:700;">Reset date</label>
                    <input type="date" class="o_ctf_reset_date" style="border:1px solid #94a3b8;padding:2px 6px;"/>
                    <button type="button" class="btn btn-sm o_ctf_reset" style="background:#b45309;color:#fff;font-weight:700;">Reset to next year</button>
                    <span style="color:#475569;font-size:12px;">Due on or before the date: one year ahead, To Do. Status / Last / Next Action: EDIT, change, SAVE.</span>
                </div>
                %s
            </div>
        """ % "".join(blocks)

    @api.model
    def erp_ct_filing_reset(self, until_date):
        """Return the CT Filing tasks due on / before the date (the controller moves them)."""
        until = fields.Date.to_date(until_date) if until_date else False
        if not until:
            raise UserError(_("Set the Reset date first."))
        return self._erp_ct_filing_tasks().filtered(lambda task: task.date_deadline and task.date_deadline <= until)


class ProjectTaskCtFilingReset(models.Model):
    _inherit = "project.task"

    def _erp_ct_filing_next_year(self):
        for task in self:
            vals = {"date_deadline": task.date_deadline + relativedelta(years=1)}
            task.with_context(mail_notrack=True).write(vals)


# ---------------------------------------------------------------------- Documents
class ErpServiceDocUploadWizard(models.TransientModel):
    _name = "erp.service.doc.upload.wizard"
    _description = "Add a document for a customer (Documents app)"

    mode = fields.Selection([("client", "Client document"), ("vat", "VAT Return")], default="client", required=True)
    partner_id = fields.Many2one("res.partner", string="Customer", required=True)
    # Selection (not Many2one): this module does not depend on the Documents app.
    folder_key = fields.Selection(selection="_folder_selection", string="Folder")
    vat_year = fields.Selection(selection="_year_selection", string="Year")
    vat_quarter = fields.Selection([("Q1", "Q1"), ("Q2", "Q2"), ("Q3", "Q3"), ("Q4", "Q4")], string="Quarter")
    file_data = fields.Binary(string="File", required=True, attachment=False)
    file_name = fields.Char(string="File name")
    expiry_date = fields.Date(string="Expiry date")
    return_to = fields.Selection([("expiry", "Documents Expiry"), ("vat", "Documents VAT Returns")])

    @api.model
    def _folder_selection(self):
        if "documents.folder" not in self.env:
            return []
        Folder = self.env["documents.folder"].sudo()
        result = []
        for folder in Folder.search([], order="parent_folder_id, sequence, name"):
            label = folder.name or ""
            if folder.parent_folder_id:
                label = "%s / %s" % (folder.parent_folder_id.name, label)
            result.append((str(folder.id), label))
        return result

    @api.model
    def _year_selection(self):
        present = fields.Date.context_today(self).year
        return [(str(y), str(y)) for y in range(present, 2017, -1)]

    @api.onchange("vat_year", "vat_quarter", "mode")
    def _onchange_vat_folder(self):
        for wiz in self:
            if wiz.mode == "vat" and wiz.vat_year:
                folder = wiz._vat_folder()
                wiz.folder_key = str(folder.id) if folder else False

    def _vat_folder(self):
        Folder = self.env["documents.folder"].sudo()
        year_folder = Folder.search([("name", "=ilike", "VAT Returns %s" % self.vat_year)], limit=1)
        if not year_folder:
            return Folder
        if self.vat_quarter:
            quarter = Folder.search([("parent_folder_id", "=", year_folder.id), ("name", "=ilike", self.vat_quarter)], limit=1)
            if quarter:
                return quarter
        return year_folder

    def action_upload(self):
        self.ensure_one()
        if "documents.document" not in self.env:
            raise UserError(_("The Documents app is not installed."))
        folder = self.env["documents.folder"].sudo().browse(int(self.folder_key)).exists() if self.folder_key else False
        if not folder and self.mode == "vat":
            folder = self._vat_folder()
        if not folder:
            raise UserError(_("Choose the folder (or the VAT year and quarter)."))
        name = self.file_name or _("Document")
        attachment = self.env["ir.attachment"].sudo().create({
            "name": name,
            "datas": self.file_data,
            "res_model": "documents.document",
        })
        vals = {
            "name": name,
            "attachment_id": attachment.id,
            "folder_id": folder.id,
            "partner_id": self.partner_id.id,
        }
        if self.expiry_date and "expiry_date" in self.env["documents.document"]._fields:
            vals["expiry_date"] = self.expiry_date
        document = self.env["documents.document"].sudo().create(vals)
        attachment.sudo().write({"res_id": document.id})
        if self.return_to == "expiry":
            return self.env["erp.service.doc.expiry.line"].action_open_doc_expiry()
        if self.return_to == "vat":
            return self.env["erp.service.doc.vat.return.line"].action_open_doc_vat_returns()
        return {"type": "ir.actions.act_window_close"}


def _documents_action(env, partner, name):
    action = env.ref("documents.document_action").sudo().read()[0]
    commercial = partner.commercial_partner_id or partner
    action.update({
        "name": name,
        "domain": [("partner_id", "child_of", commercial.id)],
        "context": {"default_partner_id": commercial.id},
        "target": "current",
    })
    return action


class ErpServiceDocExpiryLineV835(models.Model):
    _inherit = "erp.service.doc.expiry.line"

    customer_short = fields.Char(string="Customer", compute="_compute_customer_short")

    @api.depends("partner_id")
    def _compute_customer_short(self):
        for line in self:
            line.customer_short = _short(line.partner_id.display_name if line.partner_id else "")

    def action_open_customer_documents(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("This line has no customer."))
        return _documents_action(self.env, self.partner_id, _("Documents: %s") % self.partner_id.display_name)

    def action_add_document(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Add document: %s") % (self.partner_id.display_name or ""),
            "res_model": "erp.service.doc.upload.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_partner_id": self.partner_id.id, "default_mode": "client", "default_return_to": "expiry"},
        }


class ErpServiceDocVatReturnLineV835(models.Model):
    _inherit = "erp.service.doc.vat.return.line"

    customer_short = fields.Char(string="Customer", compute="_compute_customer_short")

    @api.depends("partner_id")
    def _compute_customer_short(self):
        for line in self:
            line.customer_short = _short(line.partner_id.display_name if line.partner_id else "")

    def action_add_vat_document(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        quarter = "Q%s" % ((today.month - 1) // 3 + 1)
        return {
            "type": "ir.actions.act_window",
            "name": _("Add VAT Return: %s") % (self.partner_id.display_name or ""),
            "res_model": "erp.service.doc.upload.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_partner_id": self.partner_id.id, "default_mode": "vat", "default_return_to": "vat",
                        "default_vat_year": str(today.year), "default_vat_quarter": quarter},
        }

    def action_open_customer_documents(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(_("This line has no customer."))
        return _documents_action(self.env, self.partner_id, _("Documents: %s") % self.partner_id.display_name)


# ---------------------------------------------------------------------- Project Overview
class ProjectProjectOverview(models.Model):
    _inherit = "project.project"

    erp_overview_html = fields.Html(string="Project Overview", compute="_compute_erp_overview_html", sanitize=False)

    def _erp_overview_data(self):
        """Numbers shared by the overview popup and the WhatsApp / Email card."""
        self.ensure_one()
        Dash = self.env["erp.service.dashboard"].sudo()
        Task = self.env["project.task"].sudo()
        tasks = Task.search([("project_id", "=", self.id)], order="date_deadline, id")
        today = fields.Date.context_today(self)
        status = {}
        for task in tasks:
            key = Dash._vtf_status_key(task) or "todo"
            status[key] = status.get(key, 0) + 1
        Activity = self.env["mail.activity"].sudo().with_context(active_test=False)
        act_domain = ["|", "&", ("res_model", "=", "project.task"), ("res_id", "in", tasks.ids or [0]),
                      "&", ("res_model", "=", "project.project"), ("res_id", "=", self.id)]
        activities = Activity.search(act_domain)
        open_acts = activities.filtered(lambda a: a.state not in ("done", "cancel") and a.active)
        overdue = open_acts.filtered(lambda a: a.date_deadline and a.date_deadline < today)
        done_acts = activities.filtered(lambda a: a.state == "done")

        def by_key(key):
            return tasks.filtered(lambda t: _scope_matches(t, key))

        vat = tasks.filtered(lambda t: "vat filing" in _scope_name(t) or _scope_name(t) == "vat 201")
        ct = tasks.filtered(lambda t: "ct filing" in _scope_name(t))
        vat_info = {}
        if vat:
            from .project_task_stagger_type import STAGGER_DUE_MONTHS
            main = vat[:1]
            stagger = Dash._vtf_task_stagger_key(main)
            labels = {"stagger_1": "Stagger 1 (Jan/Apr/Jul/Oct)", "stagger_2": "Stagger 2 (Feb/May/Aug/Nov)",
                      "stagger_3": "Stagger 3 (Mar/Jun/Sep/Dec)"}
            next_date = False
            if stagger and main.date_deadline:
                months = STAGGER_DUE_MONTHS.get(stagger) or ()
                repeat = main.erp_stagger_repeat if "erp_stagger_repeat" in main._fields else 4
                dates = [d for d in Dash._vtf_repeat_dates(main.date_deadline, months, max(repeat or 4, 8)) if d >= today]
                next_date = dates[0] if dates else False
            start = min([d for d in vat.mapped("date_start") if d] or [False]) if "date_start" in vat._fields else False
            vat_info = {
                "stagger": labels.get(stagger, "-"),
                "status": Dash._vtf_status_label(Dash._vtf_status_key(main)),
                "start": start,
                "due": main.date_deadline,
                "next": next_date,
                "returns": self._erp_vat_returns_on_file(),
            }
        return {
            "tasks": tasks, "status": status, "open_acts": open_acts, "overdue": overdue, "done_acts": done_acts,
            "vtr": by_key("vtr"), "ctr": by_key("ctr"), "amend": by_key("amend"), "dereg": by_key("dereg"),
            "vat": vat, "ct": ct, "vat_info": vat_info,
        }

    def _erp_vat_returns_on_file(self):
        """Quarters with a VAT Return document of the customer: (count, first, last)."""
        partner = self.partner_id
        if not partner or "documents.document" not in self.env:
            return (0, "", "")
        VatLine = self.env["erp.service.doc.vat.return.line"]
        year_folders = VatLine._erp_year_folders()
        folder_label = {}
        for year, folders in year_folders.items():
            for folder_id, label in folders.items():
                if label in ("Q1", "Q2", "Q3", "Q4"):
                    folder_label[folder_id] = "%s %s" % (year, label)
        if not folder_label:
            return (0, "", "")
        commercial = partner.commercial_partner_id or partner
        docs = self.env["documents.document"].sudo().search([
            ("folder_id", "in", list(folder_label)), ("partner_id", "child_of", commercial.id)])
        quarters = sorted({folder_label[d.folder_id.id] for d in docs})
        return (len(quarters), quarters[0] if quarters else "", quarters[-1] if quarters else "")

    def _compute_erp_overview_html(self):
        for project in self:
            project.erp_overview_html = project._erp_overview_render() if project.id else ""

    def _erp_overview_render(self):
        self.ensure_one()
        data = self._erp_overview_data()
        Dash = self.env["erp.service.dashboard"].sudo()

        def fmt(day):
            return day.strftime("%d/%m/%Y") if day else "-"

        colors = {"todo": "#475569", "in_progress": "#f59e0b", "done": "#16a34a", "hold": "#a855f7",
                  "follow_up": "#dc2626", "cancelled": "#64748b"}
        chips = "".join(
            "<span style='display:inline-block;margin:0 6px 4px 0;padding:3px 10px;border-radius:12px;color:#fff;"
            "font-weight:700;background:%s;'>%s: %s</span>" % (colors.get(k, "#334155"), html_escape(Dash._vtf_status_label(k)), n)
            for k, n in sorted(data["status"].items(), key=lambda kv: -kv[1]))
        cards = [
            ("Tasks", len(data["tasks"])),
            ("Open activities", len(data["open_acts"])),
            ("Overdue activities", len(data["overdue"])),
            ("Done activities", len(data["done_acts"])),
        ]
        card_html = "".join(
            "<div style='flex:1;min-width:120px;border:1px solid #cbd5e1;border-radius:8px;padding:8px 10px;background:#f8fafc;'>"
            "<div style='font-size:11px;color:#64748b;'>%s</div><div style='font-size:22px;font-weight:700;color:#0f172a;'>%s</div></div>"
            % (label, value) for label, value in cards)
        vat_info = data["vat_info"]
        filing = []
        if vat_info:
            count, first, last = vat_info["returns"]
            filing.append(("VAT Filing", "%s · status %s · due %s · next filing %s · started %s · returns on file: %s%s" % (
                vat_info["stagger"], vat_info["status"], fmt(vat_info["due"]), fmt(vat_info["next"]),
                fmt(vat_info["start"]), count, (" (%s → %s)" % (first, last)) if count else "")))
        for task in data["ct"][:3]:
            filing.append(("CT Filing", "%s · due %s · %s" % (
                task.name or "", fmt(task.date_deadline), Dash._vtf_status_label(Dash._vtf_status_key(task)))))
        for key, label in (("vtr", "VAT Registration"), ("ctr", "CT Registration"), ("amend", "Amendment"), ("dereg", "De-Registration")):
            for task in data[key][:3]:
                filing.append((label, "%s · %s · due %s" % (
                    task.name or "", Dash._vtf_status_label(Dash._vtf_status_key(task)), fmt(task.date_deadline))))
        filing_html = "".join(
            "<tr><td style='font-weight:700;white-space:nowrap;padding:4px 8px;'>%s</td><td style='padding:4px 8px;'>%s</td></tr>"
            % (html_escape(a), html_escape(b)) for a, b in filing) or "<tr><td colspan='2'>No VAT / CT task.</td></tr>"
        open_by_task = {}
        for act in data["open_acts"]:
            if act.res_model == "project.task":
                open_by_task[act.res_id] = open_by_task.get(act.res_id, 0) + 1
        rows = []
        for task in data["tasks"]:
            key = Dash._vtf_status_key(task) or "todo"
            rows.append(
                "<tr><td style='padding:3px 6px;text-align:left;'>%s</td><td style='padding:3px 6px;'>%s</td>"
                "<td style='padding:3px 6px;color:%s;font-weight:700;'>%s</td><td style='padding:3px 6px;white-space:nowrap;'>%s</td>"
                "<td style='padding:3px 6px;' title='%s'>%s</td><td style='padding:3px 6px;' title='%s'>%s</td>"
                "<td style='padding:3px 6px;text-align:right;white-space:nowrap;'>%s</td>"
                "<td style='padding:3px 6px;text-align:center;'>%s</td></tr>" % (
                    html_escape(task.name or ""), html_escape(task.contract_scope_id.name if task.contract_scope_id else "-"),
                    colors.get(key, "#334155"), html_escape(Dash._vtf_status_label(key)),
                    "" if key == "done" else fmt(task.date_deadline),
                    html_escape(task.last_action or ""), html_escape(_short(task.last_action or "", 6)),
                    html_escape(task.next_action or ""), html_escape(_short(task.next_action or "", 6)),
                    html_escape("{:,.2f}".format(task.service_amount)) if getattr(task, "service_amount", 0) else "",
                    open_by_task.get(task.id, 0)))
        return """
            <div class="o_erp_project_overview" style="font-size:13px;">
                <div style="font-size:18px;font-weight:700;color:#1d4ed8;">%s</div>
                <div style="color:#475569;margin-bottom:8px;">Customer: %s</div>
                <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;">%s</div>
                <div style="margin-bottom:8px;">%s</div>
                <div style="font-weight:700;margin:6px 0 4px;">Tasks</div>
                <table style="width:100%%;border-collapse:collapse;" border="1">
                    <thead><tr style="background:#20485b;color:#fff;"><th style="padding:4px 6px;text-align:left;">Task</th><th style="padding:4px 6px;">Scope</th>
                    <th style="padding:4px 6px;">Status</th><th style="padding:4px 6px;">Due</th><th style="padding:4px 6px;">Last Action</th>
                    <th style="padding:4px 6px;">Next Action</th><th style="padding:4px 6px;">Cont. Amount</th>
                    <th style="padding:4px 6px;">Open Act.</th></tr></thead>
                    <tbody>%s</tbody>
                </table>
            </div>
        """ % (html_escape(self.name or ""), html_escape(self.partner_id.display_name if self.partner_id else "-"),
               card_html, chips or "", "".join(rows) or "<tr><td colspan='8'>No task.</td></tr>")

    def action_open_project_overview(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Project Overview: %s") % (self.name or ""),
            "res_model": "project.project",
            "res_id": self.id,
            "view_mode": "form",
            "views": [(self.env.ref("co_erp_tally.view_project_overview_popup").id, "form")],
            "target": "new",
        }


# ---------------------------------------------------------------------- Print Pending Task
class ErpServiceDashboardPendingPrint(models.TransientModel):
    _inherit = "erp.service.dashboard"

    def action_print_pending_tasks(self):
        """Popup first: date (default today) and users (default the dashboard's selected users)."""
        self.ensure_one()
        users = self.env["res.users"] if self.assigned_scope == "all" else self._selected_users()
        return {
            "type": "ir.actions.act_window",
            "name": "Print Pending Task",
            "res_model": "erp.pending.print.wizard",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {
                "default_dashboard_id": self.id,
                "default_user_ids": [(6, 0, users.ids)],
                "dialog_size": "medium",
            },
        }

    def _erp_print_today(self):
        """Print date: the popup's date (Print Pending Task), else today."""
        value = self.env.context.get("erp_print_date")
        return fields.Date.to_date(value) if value else fields.Date.context_today(self)

    def action_print_monthly_tasks(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": "/erp_services/dashboard/%s/monthly_print?design=m1" % self.id,
            "target": "new",
        }

    def _erp_print_employee_caption(self):
        """Employee name(s) for the top-left of the prints (employee name, else user name)."""
        self.ensure_one()
        print_ids = self.env.context.get("erp_print_user_ids")
        if print_ids == [] or (print_ids is None and self.assigned_scope == "all"):
            return "All Employees"
        names = []
        for user in self._selected_users():
            emp = self._erp_employee_for_user(user.id)
            names.append((emp.name if emp else "") or user.name or "-")
        return ", ".join(names) or "No Employee"

    def _erp_print_head_html(self, esc, title, colour, today, right_html):
        """Print header as a table (wkhtmltopdf has no flex): employee name big on the top left."""
        return (
            "<table class='head' style='background:%s;'><tr>"
            "<td class='hl'><div class='emp'>%s</div>"
            "<div class='meta'>%s &#183; %s</div></td>"
            "<td class='hr'>%s</td></tr></table>" % (
                colour, esc(self._erp_print_employee_caption()), esc(title),
                esc(today.strftime("%d/%m/%Y")), right_html))

    def _erp_due_age_html(self, due, today, esc):
        """Signed age only: overdue negative, future positive."""
        if not due:
            return "-"
        delta = (due - today).days
        if delta < 0:
            return "<span class='age late'>%s</span>" % delta
        if delta > 0:
            return "<span class='age'>+%s</span>" % delta
        return "<span class='age now'>0</span>"

    def _erp_print_colgroup(self, with_task=False):
        """Same 7 columns on every print table so they line up (Pending print: 8, with Task after Name)."""
        if with_task:
            return (
                "<colgroup>"
                "<col style='width:4%'/><col style='width:7%'/><col style='width:24%'/><col style='width:17%'/>"
                "<col style='width:9%'/><col style='width:10%'/><col style='width:7%'/><col style='width:22%'/>"
                "</colgroup>"
            )
        return (
            "<colgroup>"
            "<col style='width:4%'/><col style='width:8%'/><col style='width:30%'/>"
            "<col style='width:13%'/><col style='width:12%'/><col style='width:8%'/><col style='width:25%'/>"
            "</colgroup>"
        )

    def _erp_print_as_pdf(self, html, landscape=True):
        """Convert print HTML to PDF (wkhtmltopdf)."""
        html = re.sub(r'<div class="bar">[\s\S]*?</div>', "", html or "")
        if isinstance(html, str):
            html = html.encode("utf-8")
        return self.env["ir.actions.report"]._run_wkhtmltopdf(
            [html],
            header=None,
            footer=None,
            landscape=landscape,
            specific_paperformat_args={
                "data-report-margin-top": 6,
                "data-report-margin-bottom": 6,
                "data-report-margin-left": 6,
                "data-report-margin-right": 6,
                "data-report-header-spacing": 0,
            },
            set_viewport_size=True,
        )

    def _erp_pending_rows(self):
        """Open tasks and open activities of the selected users (Change User), by due date."""
        self.ensure_one()
        today = self._erp_print_today()
        rows = []
        for task in self._erp_open_my_tasks():
            # VAT filing (VTF) tasks are not printed; their activities are (Abdus 2026-12-13).
            if self._vtf_scope_is_vat_filing(task):
                continue
            key = self._vtf_status_key(task) or "todo"
            rows.append({
                "type": "Task",
                "created": task.create_date,
                "name": task.display_name or task.name or "",
                "task": task.name or "",
                "tab": _print_tab(task, "Task"),
                "scope": task.contract_scope_id.name if "contract_scope_id" in task._fields and task.contract_scope_id else "",
                "project": task.project_id.name if task.project_id else "",
                "user": task.user_id.name if task.user_id else "",
                "user_id": task.user_id.id if task.user_id else 0,
                "ref": (task.task_seq or "") if "task_seq" in task._fields else "",
                "due": task.date_deadline,
                "status": self._vtf_status_label(key),
                "status_key": key,
                "hours": task.planned_hours if "planned_hours" in task._fields else 0.0,
                "last": (task.last_action or "") if "last_action" in task._fields else "",
                "next": (task.next_action or "") if "next_action" in task._fields else "",
            })
        for act in self._erp_open_activities():
            kind = "DT" if "dt_source_id" in act._fields and act.dt_source_id else "Activity"
            progress = getattr(act, "erp_progress", False)
            state = {"overdue": "Overdue", "today": "Today", "planned": "Planned"}.get(act.state, act.state or "")
            note = re.sub(r"<[^>]+>", " ", act.note or "")
            project = self._erp_activity_project(act) if hasattr(self, "_erp_activity_project") else False
            hours = 0.0
            if "initial_planned_hour" in act._fields:
                hours = act.initial_planned_hour or 0.0
            elif "x_estimated_hours" in act._fields:
                hours = act.x_estimated_hours or 0.0
            act_task = self._erp_activity_task(act) if hasattr(self, "_erp_activity_task") else False
            rows.append({
                "type": kind,
                "created": act.create_date,
                "name": act.summary or (act.activity_type_id.name if act.activity_type_id else "") or act.res_name or "",
                "task": act_task.name if act_task else "",
                # Activities of VTF tasks print as their own type (Activity / DT), not "VTF" (Abdus 2026-12-13).
                "tab": kind if _print_tab(act_task, kind) == "VTF" else _print_tab(act_task, kind),
                "project": project.name if project else (act.res_name or ""),
                "user": act.user_id.name if act.user_id else "",
                "user_id": act.user_id.id if act.user_id else 0,
                "ref": str(self._get_activity_reference(act) or ""),
                "due": act.date_deadline,
                "status": "In Progress" if progress == "in_progress" else state,
                "status_key": "in_progress" if progress == "in_progress" else ("follow_up" if act.state == "overdue" else "todo"),
                "hours": hours,
                "last": (act.erp_last_action or "") if "erp_last_action" in act._fields else "",
                "next": ((act.erp_next_action or "") if "erp_next_action" in act._fields else "") or " ".join(note.split()),
            })
        # Helpdesk tickets work like activities: EST hours (30 min until timesheet EST is entered).
        if "helpdesk.ticket" in self.env and hasattr(self, "_get_dashboard_tickets"):
            for ticket in self._get_dashboard_tickets():
                pipe = self._erp_pipeline_ticket(ticket)
                due = (
                    ("due_date" in ticket._fields and ticket.due_date)
                    or ("ticket_date" in ticket._fields and ticket.ticket_date)
                    or (ticket.create_date and ticket.create_date.date())
                )
                hours = ticket.est_hours if "est_hours" in ticket._fields else 0.5
                rows.append({
                    "type": "Ticket",
                    "created": ticket.create_date,
                    "name": (ticket.name or "").strip(),
                    "task": ticket.task_id.name if "task_id" in ticket._fields and ticket.task_id else "",
                    "tab": "Ticket",
                    "project": ticket.project_id.name if "project_id" in ticket._fields and ticket.project_id else "",
                    "user": ticket.user_id.name if ticket.user_id else "",
                    "user_id": ticket.user_id.id if ticket.user_id else 0,
                    "ref": (ticket.sequence_no or "") if "sequence_no" in ticket._fields else "",
                    "due": due,
                    "status": "In Progress" if pipe in ("in_progress", "hold") else "Pending",
                    "status_key": "in_progress" if pipe in ("in_progress", "hold") else "todo",
                    "hours": hours,
                    "last": (ticket.last_action or "") if "last_action" in ticket._fields else "",
                    "next": (ticket.next_action or "") if "next_action" in ticket._fields else "",
                })
        # Same due date: oldest created first, not by name (Abdus 2026-12-14).
        far = fields.Datetime.to_datetime("2100-01-01 00:00:00")
        rows.sort(key=lambda row: (row["due"] or today.replace(year=today.year + 50), row.get("created") or far))
        return rows

    def _erp_done_yesterday_rows(self):
        """Activities marked done and tasks moved to a done stage today or yesterday
        (user's time zone), for the selected users (Change User)."""
        self.ensure_one()
        import pytz
        from datetime import datetime, time, timedelta
        today = self._erp_print_today()
        yesterday = today - timedelta(days=1)
        tz = pytz.timezone(self.env.user.tz or self.env.context.get("tz") or "UTC")
        start = tz.localize(datetime.combine(yesterday, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        stop = start + timedelta(days=2)
        user_ids = self._selected_user_ids()
        rows = []

        def _when_for(done_at):
            if not done_at:
                return "yesterday"
            local = pytz_utc_to(done_at, tz)
            if local.date() == today:
                return "today"
            return "yesterday"

        def _spent_hours(record, day):
            if "timesheet_ids" in record._fields:
                lines = record.timesheet_ids.filtered(lambda line: getattr(line, "date", False) == day)
                if lines:
                    return sum(lines.mapped("unit_amount") or [0.0])
                return sum(record.timesheet_ids.mapped("unit_amount") or [0.0])
            if "actual_timesheet_hours" in record._fields:
                return record.actual_timesheet_hours or 0.0
            if "effective_hours" in record._fields:
                return record.effective_hours or 0.0
            return 0.0

        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        # erp_done_on, not write_date: an upgrade rewrites write_date of old done activities.
        done_field = "erp_done_on" if "erp_done_on" in Activity._fields else "write_date"
        domain = [("state", "=", "done"), (done_field, ">=", start), (done_field, "<", stop)]
        if self.assigned_scope != "all":
            domain.append(("user_id", "in", user_ids or [0]))
        for act in Activity.search(domain, order="%s asc" % done_field):
            note = re.sub(r"<[^>]+>", " ", act.note or "")
            project = self._erp_activity_project(act) if hasattr(self, "_erp_activity_project") else False
            done_at = act[done_field]
            when = _when_for(done_at)
            rows.append({
                "type": "DT" if "dt_source_id" in act._fields and act.dt_source_id else "Activity",
                "name": act.summary or (act.activity_type_id.name if act.activity_type_id else "") or act.res_name or "",
                "project": project.name if project else (act.res_name or ""),
                "user": act.user_id.name if act.user_id else "",
                "user_id": act.user_id.id if act.user_id else 0,
                "due": act.date_deadline,
                "done_at": done_at,
                "when": when,
                "hours": _spent_hours(act, today if when == "today" else yesterday),
                "note": " ".join(note.split()),
            })
        Task = self.env["project.task"].sudo()
        tdomain = [("active", "=", True), ("date_last_stage_update", ">=", start), ("date_last_stage_update", "<", stop)]
        if self.assigned_scope != "all":
            tdomain += ["|", "|", "|", ("user_id", "in", user_ids or [0]), ("erp_process_by_id", "in", user_ids or [0]),
                        ("erp_checked_by_id", "in", user_ids or [0]), ("erp_approved_by_id", "in", user_ids or [0])]
        for task in Task.search(tdomain, order="date_last_stage_update asc"):
            if not hasattr(self, "_erp_pipeline_task") or self._erp_pipeline_task(task) != "done":
                continue
            when = _when_for(task.date_last_stage_update)
            rows.append({
                "type": "Task",
                "name": task.display_name or task.name or "",
                "project": task.project_id.name if task.project_id else "",
                "user": task.user_id.name if task.user_id else "",
                "user_id": task.user_id.id if task.user_id else 0,
                "due": task.date_deadline,
                "done_at": task.date_last_stage_update,
                "when": when,
                "hours": _spent_hours(task, today if when == "today" else yesterday),
                "note": (task.last_action or "") if "last_action" in task._fields else "",
            })
        if "helpdesk.ticket" in self.env and "job_closing_date" in self.env["helpdesk.ticket"]._fields:
            Ticket = self.env["helpdesk.ticket"].sudo()
            kdomain = [("job_closing_date", ">=", yesterday), ("job_closing_date", "<=", today)]
            if self.assigned_scope != "all":
                kdomain.append(("user_id", "in", user_ids or [0]))
            for ticket in Ticket.search(kdomain):
                if self._erp_pipeline_ticket(ticket) != "done":
                    continue
                day = ticket.job_closing_date
                when = "today" if day == today else "yesterday"
                rows.append({
                    "type": "Ticket",
                    "name": (ticket.name or "").strip(),
                    "project": ticket.project_id.name if "project_id" in ticket._fields and ticket.project_id else "",
                    "user": ticket.user_id.name if ticket.user_id else "",
                    "user_id": ticket.user_id.id if ticket.user_id else 0,
                    "due": ticket.due_date if "due_date" in ticket._fields else False,
                    "done_at": ticket.write_date,
                    "when": when,
                    "hours": _spent_hours(ticket, day),
                    "note": (ticket.last_action or "") if "last_action" in ticket._fields else "",
                })
        rows.sort(key=lambda row: (
            0 if row["when"] == "today" else 1,
            row["done_at"] or start,
            row["type"],
            row["name"],
        ))
        return today, yesterday, tz, rows

    def _erp_employee_for_user(self, user_id):
        Emp = self.env["hr.employee"].sudo()
        if not user_id:
            return Emp.browse()
        return Emp.search([("user_id", "=", user_id)], limit=1)

    def _erp_contact_hours_for_user(self, user_id):
        emp = self._erp_employee_for_user(user_id)
        if not emp or "daily_contact_hours" not in emp._fields:
            return 0.0
        return emp.daily_contact_hours or 0.0

    def _erp_done_hours_by_user(self, day_rows, include_user_ids):
        by_user = {}
        for row in day_rows:
            uid = row.get("user_id") or 0
            key = uid or (row.get("user") or "-")
            rec = by_user.setdefault(key, {
                "name": row.get("user") or "-",
                "user_id": uid,
                "qty": 0,
                "hours": 0.0,
            })
            rec["qty"] += 1
            rec["hours"] += row.get("hours") or 0.0
        if self.assigned_scope != "all":
            for uid in include_user_ids or []:
                if uid in by_user:
                    continue
                if any(item["user_id"] == uid for item in by_user.values()):
                    continue
                user = self.env["res.users"].browse(uid)
                by_user[uid] = {"name": user.name or "-", "user_id": uid, "qty": 0, "hours": 0.0}
        return by_user

    def _erp_estimated_hours_html(self, esc, include_user_ids, today_rows, yday_rows):
        """Ledger: opening = leftover from 1st through yesterday (0 on the 1st)."""
        from datetime import timedelta
        today_map = self._erp_done_hours_by_user(today_rows, include_user_ids)
        yday_map = self._erp_done_hours_by_user(yday_rows, include_user_ids)
        keys = set(list(today_map) + list(yday_map))
        if not keys:
            return ""
        today = self._erp_print_today()
        month_start = today.replace(day=1)
        yesterday = today - timedelta(days=1)
        before_map = {}
        days_before = 0
        if today.day > 1:
            days_before = yesterday.day
            before_map = self._erp_done_hours_range(month_start, yesterday, include_user_ids)
        blocks = []
        for key in sorted(keys, key=lambda k: (today_map.get(k) or yday_map.get(k) or {}).get("name") or ""):
            rec = today_map.get(key) or yday_map.get(key) or {}
            uid = rec.get("user_id") or 0
            daily = self._erp_contact_hours_for_user(uid)
            t_done = (today_map.get(key) or {}).get("hours") or 0.0
            done_before = (before_map.get(uid) or before_map.get(key) or {}).get("hours") or 0.0
            opening = 0.0 if today.day == 1 else (daily * days_before - done_before)
            net = opening + daily - t_done
            net_klass = "short" if net > 0.001 else ("excess" if net < -0.001 else "ok")
            name = esc(rec.get("name") or "-")
            blocks.append(
                "<table class='rows netled'>"
                "<thead><tr><th colspan='3'>%s — pending hours</th></tr></thead>"
                "<tbody>"
                "<tr><td>Time opening balance</td><td class='hrs'>%s</td>"
                "<td class='note'>1st through yesterday (0 on 1st of month)</td></tr>"
                "<tr><td>Add time today</td><td class='hrs daily'>%s</td>"
                "<td class='note'>Daily contact hour</td></tr>"
                "<tr><td>Less work done</td><td class='hrs'>%s</td>"
                "<td class='note'>Today's done hours (day's work)</td></tr>"
                "<tr class='net'><td>Net work pending</td><td class='hrs %s'>%s</td>"
                "<td class='note'>Opening + Daily − Done</td></tr>"
                "</tbody></table>" % (
                    name,
                    esc(_fmt_hours(opening, blank_zero=False)),
                    esc(_fmt_hours(daily, blank_zero=False)),
                    esc(_fmt_hours(t_done, blank_zero=False)),
                    net_klass, esc(_fmt_hours(net, blank_zero=False))))
        return (
            "<div class='sec netbox'><div class='sech'>"
            "Net Work Pending <span class='cnt'>%s</span></div>"
            "<div class='netwrap'>%s</div></div>" % (
                len(blocks), "".join(blocks)))

    def _erp_spent_hours_in_period(self, record, start_date, end_date, done_day):
        if "timesheet_ids" in record._fields and record.timesheet_ids:
            lines = record.timesheet_ids.filtered(
                lambda line: getattr(line, "date", False)
                and start_date <= line.date <= end_date)
            return sum(lines.mapped("unit_amount") or [0.0])
        if done_day and start_date <= done_day <= end_date:
            if "actual_timesheet_hours" in record._fields:
                return record.actual_timesheet_hours or 0.0
            if "effective_hours" in record._fields:
                return record.effective_hours or 0.0
        return 0.0

    def _erp_done_hours_range(self, start_date, end_date, include_user_ids):
        """Done hours per user from start_date through end_date (inclusive)."""
        import pytz
        from datetime import datetime, time, timedelta
        tz = pytz.timezone(self.env.user.tz or self.env.context.get("tz") or "UTC")
        start = tz.localize(datetime.combine(start_date, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        stop = tz.localize(datetime.combine(end_date + timedelta(days=1), time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        by_user = {}

        def _add(uid, name, hours, qty=1):
            key = uid or (name or "-")
            rec = by_user.setdefault(key, {"name": name or "-", "user_id": uid or 0, "hours": 0.0, "qty": 0})
            rec["hours"] += hours or 0.0
            rec["qty"] += qty

        Activity = self.env["mail.activity"].with_context(active_test=False).sudo()
        # erp_done_on, not write_date: an upgrade rewrites write_date of old done activities.
        done_field = "erp_done_on" if "erp_done_on" in Activity._fields else "write_date"
        domain = [("state", "=", "done"), (done_field, ">=", start), (done_field, "<", stop)]
        if self.assigned_scope != "all":
            domain.append(("user_id", "in", include_user_ids or [0]))
        for act in Activity.search(domain):
            uid = act.user_id.id if act.user_id else 0
            done_day = pytz_utc_to(act[done_field], tz).date() if act[done_field] else end_date
            _add(uid, act.user_id.name if act.user_id else "-",
                 self._erp_spent_hours_in_period(act, start_date, end_date, done_day))

        Task = self.env["project.task"].sudo()
        tdomain = [("active", "=", True), ("date_last_stage_update", ">=", start),
                   ("date_last_stage_update", "<", stop)]
        if self.assigned_scope != "all":
            tdomain += ["|", "|", "|", ("user_id", "in", include_user_ids or [0]),
                        ("erp_process_by_id", "in", include_user_ids or [0]),
                        ("erp_checked_by_id", "in", include_user_ids or [0]),
                        ("erp_approved_by_id", "in", include_user_ids or [0])]
        for task in Task.search(tdomain):
            if not hasattr(self, "_erp_pipeline_task") or self._erp_pipeline_task(task) != "done":
                continue
            uid = task.user_id.id if task.user_id else 0
            done_day = pytz_utc_to(task.date_last_stage_update, tz).date() if task.date_last_stage_update else end_date
            _add(uid, task.user_id.name if task.user_id else "-",
                 self._erp_spent_hours_in_period(task, start_date, end_date, done_day))

        # Tickets closed in the period count like activities (Abdus 2026-12-10).
        if "helpdesk.ticket" in self.env and "job_closing_date" in self.env["helpdesk.ticket"]._fields:
            kdomain = [("job_closing_date", ">=", start_date), ("job_closing_date", "<=", end_date)]
            if self.assigned_scope != "all":
                kdomain.append(("user_id", "in", include_user_ids or [0]))
            for ticket in self.env["helpdesk.ticket"].sudo().search(kdomain):
                if hasattr(self, "_erp_pipeline_ticket") and self._erp_pipeline_ticket(ticket) != "done":
                    continue
                uid = ticket.user_id.id if ticket.user_id else 0
                _add(uid, ticket.user_id.name if ticket.user_id else "-",
                     self._erp_spent_hours_in_period(ticket, start_date, end_date, ticket.job_closing_date))

        for uid in include_user_ids or []:
            if uid in by_user or any(item["user_id"] == uid for item in by_user.values()):
                continue
            user = self.env["res.users"].browse(uid)
            by_user[uid] = {"name": user.name or "-", "user_id": uid, "hours": 0.0, "qty": 0}
        return by_user

    def _erp_monthly_report_html(self, esc, include_user_ids, today_rows=None, yday_rows=None):
        """Short month-to-date report. Opening is always 0 on the 1st."""
        today = self._erp_print_today()
        month_start = today.replace(day=1)
        days = today.day
        user_ids = list(include_user_ids or self._selected_user_ids() or [])
        month_map = self._erp_done_hours_range(month_start, today, user_ids)
        if not user_ids:
            return ""
        users = self.env["res.users"].browse(user_ids).filtered(lambda u: u.active and not u.share)
        body = []
        for user in users.sorted(lambda u: (u.name or "").lower()):
            uid = user.id
            rec = month_map.get(uid) or {}
            daily = self._erp_contact_hours_for_user(uid)
            add = daily * days
            done = rec.get("hours") or 0.0
            opening = 0.0
            net = opening + add - done
            klass = "short" if net > 0.001 else ("excess" if net < -0.001 else "ok")
            body.append(
                "<tr>"
                "<td class='name'>%s</td>"
                "<td class='hrs'>%s</td>"
                "<td class='sr'>%s</td>"
                "<td class='hrs daily'>%s</td>"
                "<td class='hrs'>%s</td>"
                "<td class='hrs net %s'>%s</td>"
                "</tr>" % (
                    esc(user.name or "-"),
                    esc(_fmt_hours(opening, blank_zero=False)),
                    days,
                    esc(_fmt_hours(add, blank_zero=False)),
                    esc(_fmt_hours(done, blank_zero=False)),
                    klass, esc(_fmt_hours(net, blank_zero=False))))
        month_label = today.strftime("%B %Y")
        return (
            "<div class='sec monthbox'><div class='sech'>"
            "Monthly report — %s <span class='cnt'>%s days</span></div>"
            "<table class='rows monthsum'><thead><tr>"
            "<th>Employee</th><th>Opening</th><th>Days</th>"
            "<th>Add time</th><th>Less done</th><th>Net pending</th>"
            "</tr></thead><tbody>%s</tbody></table>"
            "<div class='txt monthnote'>Opening resets to 00:00 on the 1st of every month. "
            "Add time = Daily contact × days so far. Net = Opening + Add − Done.</div></div>" % (
                esc(month_label), days, "".join(body)))

    def _erp_done_compare_html(self, esc, day_rows, include_user_ids):
        by_user = self._erp_done_hours_by_user(day_rows, include_user_ids)
        if not by_user:
            return ""
        body = []
        for rec in sorted(by_user.values(), key=lambda item: item["name"] or ""):
            contact = self._erp_contact_hours_for_user(rec["user_id"])
            done = rec["hours"] or 0.0
            diff = done - contact
            if contact <= 0:
                result = "Set contact hour"
                klass = "muted"
            elif done + 0.001 < contact:
                result = "Short work"
                klass = "short"
            elif done > contact + 0.001:
                result = "Excess work"
                klass = "excess"
            else:
                result = "On target"
                klass = "ok"
            diff_txt = _fmt_hours(diff) if contact else "-"
            body.append(
                "<tr><td colspan='3' class='name'>%s</td><td class='sr'>%s</td>"
                "<td class='due'>%s</td><td class='due'>%s</td>"
                "<td class='due %s'>%s &#183; %s</td></tr>" % (
                    esc(rec["name"]), rec["qty"],
                    esc(_fmt_hours(contact)), esc(_fmt_hours(done)),
                    klass, esc(diff_txt), esc(result)))
        return (
            "<table class='rows cmp'>%s<thead><tr>"
            "<th colspan='3'>Employee</th><th>Done Qty</th><th>Contact</th><th>Done Hour</th>"
            "<th>Diff / Work</th></tr></thead><tbody>%s</tbody></table>" % (
                self._erp_print_colgroup(), "".join(body)))

    def _erp_done_day_table(self, esc, type_colours, title, colour, day_rows, include_user_ids):
        body = []
        for sr, row in enumerate(day_rows, 1):
            body.append(
                "<tr><td class='sr'>%s</td>"
                "<td><span class='chip' style='background:%s'>%s</span></td>"
                "<td class='name'>%s</td>"
                "<td class='due'>%s</td>"
                "<td><span class='pill ok'>Done</span></td>"
                "<td class='due'>%s</td><td class='txt'>%s</td></tr>" % (
                    sr, type_colours.get(row["type"], "#334155"), esc(row["type"]),
                    esc(row["name"]),
                    self._erp_due_age_html(row["due"], self._erp_print_today(), esc),
                    esc(_fmt_hours(row.get("hours"))), esc(_short_note(row["note"]))))
        if not body:
            body.append("<tr><td colspan='7' style='color:#64748b'>No activity or task was done.</td></tr>")
        return (
            "<div class='sec'><div class='sech' style='background:%s'>%s <span class='cnt'>%s</span></div>"
            "<table class='rows done'>%s<thead><tr>"
            "<th class='sr'>#</th><th>Type</th><th>Name</th><th>Age</th>"
            "<th>Status</th><th>Time</th><th>Note</th></tr></thead>"
            "<tbody>%s</tbody></table>%s</div>" % (
                colour, title, len(day_rows), self._erp_print_colgroup(), "".join(body),
                self._erp_done_compare_html(esc, day_rows, include_user_ids)))

    def _erp_done_yesterday_section(self, esc, type_colours):
        today, yesterday, _tz, rows = self._erp_done_yesterday_rows()
        include_ids = self._selected_user_ids()
        today_rows = [row for row in rows if row["when"] == "today"]
        yday_rows = [row for row in rows if row["when"] != "today"]
        return (
            self._erp_done_day_table(
                esc, type_colours,
                "Yesterday Done (%s)" % esc(yesterday.strftime("%d/%m/%Y")),
                "#15803d", yday_rows, include_ids)
            # Today Done back after Yesterday Done (Abdus 2026-12-12).
            + self._erp_done_day_table(
                esc, type_colours,
                "Today Done (%s)" % esc(today.strftime("%d/%m/%Y")),
                "#0f766e", today_rows, include_ids)
            + self._erp_estimated_hours_html(esc, include_ids, today_rows, yday_rows))

    def _erp_pending_print_html(self):
        """Print Pending Task, laid out like My Pipeline: summary cards, then one coloured section per due
        bucket (Overdue, Today, This Week, ...), with Pending / In Progress and days late on every row."""
        self.ensure_one()
        today = self._erp_print_today()
        type_colours = {"Task": "#1d4ed8", "Activity": "#7c3aed", "DT": "#0f766e", "Ticket": "#b45309"}
        bucket_colours = {
            "overdue": "#dc2626", "today": "#ea580c", "tomorrow": "#d97706", "week": "#ca8a04",
            "month": "#16a34a", "month_1": "#0d9488", "month_2": "#0891b2", "month_3": "#2563eb",
            "later": "#4f46e5", "nodue": "#64748b",
        }
        data = self._erp_pending_rows()

        def bucket_of(due):
            # Same clubs as My Pipeline, counted from the print date; past This Month -> "after".
            due = fields.Date.to_date(due) if due else False
            if not due:
                return "after"
            if due < today:
                return "overdue"
            if due == today:
                return "today"
            if due == today + relativedelta(days=1):
                return "tomorrow"
            if due <= today + relativedelta(days=7):
                return "week"
            if (due.year, due.month) == (today.year, today.month):
                return "month"
            return "after"

        near = (("overdue", "Overdue"), ("today", "Today"), ("tomorrow", "Tomorrow"),
                ("week", "This Week"), ("month", "This Month"))
        grouped = {key: [] for key, _label in near}
        later = []
        for row in data:
            key = bucket_of(row["due"])
            row["bucket"] = key
            row["pipe"] = "in_progress" if row["status_key"] in ("in_progress", "hold") else "pending"
            (later if key == "after" else grouped[key]).append(row)
        # After This Month: no more date clubs, one plain list per dashboard tab (scope).
        tab_colours = (
            ("Task", "#c2410c"), ("VT Regi", "#1d4ed8"), ("CT Regi", "#0e7490"), ("Amendment", "#9333ea"),
            ("De-Registration", "#be185d"), ("DT", "#047857"), ("Activity", "#7c3aed"),
            ("VTF", "#b45309"), ("CT Filing", "#15803d"), ("Ticket", "#334155"),
        )
        blocks = [(label, bucket_colours.get(key, "#334155"), grouped[key]) for key, label in near]
        for tab, colour in tab_colours:
            items = [row for row in later if row.get("tab", row["type"]) == tab]
            blocks.append((tab, colour, items))
        tab_labels = {tab for tab, _colour in tab_colours}

        def esc(value):
            return html_escape(value or "")

        sections = []
        sr = 0
        divider = False
        for label, colour, items in blocks:
            if not items:
                continue
            if label in tab_labels and not divider:
                # One heading for every tab list (no more "· after This Month" on each section).
                divider = True
                sections.append("<div class='after'>After This Month &middot; by tab</div>")
            body = []
            for row in items:
                sr += 1
                due = row["due"]
                pipe = row["pipe"]
                last = (row["last"] or "").strip()
                nxt = (row["next"] or "").strip()
                action = ""
                if last:
                    action += "<div class='act'><span class='k'>L</span> %s</div>" % esc(_short_note(last))
                if nxt:
                    action += "<div class='act'><span class='k'>N</span> %s</div>" % esc(_short_note(nxt))
                body.append(
                    "<tr><td class='sr'>%s</td>"
                    "<td><span class='chip' style='background:%s'>%s</span></td>"
                    "<td class='name'>%s</td>"
                    "<td class='txt'>%s</td>"
                    "<td class='due'>%s</td>"
                    "<td><span class='pill %s'>%s</span></td>"
                    "<td class='due'>%s</td>"
                    "<td class='txt'>%s</td></tr>" % (
                        sr, type_colours.get(row["type"], "#334155"), esc(row["type"]),
                        esc(_max_words(row["name"], 4)),
                        esc(_max_words(row.get("task"), 5)) or "—",
                        self._erp_due_age_html(due, today, esc),
                        "prog" if pipe == "in_progress" else "pend",
                        "In Progress" if pipe == "in_progress" else "Pending",
                        esc(_fmt_hours(row.get("hours"))),
                        action or "—"))
            total = sum((row.get("hours") or 0.0) for row in items)
            sections.append(
                "<div class='sec'><table class='sechtab' style='background:%s'>%s<tr>"
                "<td colspan='6' class='sech'>%s <span class='cnt'>%s</span></td>"
                "<td class='sech tot'>%s</td><td class='sech'></td></tr></table>"
                "<table class='rows pend'>%s<thead><tr>"
                "<th class='sr'>#</th><th>Type</th><th>Name</th><th>Task</th>"
                "<th>Age</th><th>Status</th><th>EST Time</th>"
                "<th>Last / Next</th></tr></thead>"
                "<tbody>%s</tbody></table></div>" % (
                    colour, self._erp_print_colgroup(True), esc(label), len(items),
                    esc(_fmt_hours(total, blank_zero=False)), self._erp_print_colgroup(True), "".join(body)))

        return """<!DOCTYPE html><html><head><meta charset="utf-8"/><title>Pending Tasks</title>
<style>
  @page { size: A4 portrait; margin: 8mm; }
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; box-sizing: border-box; }
  body { font-family: 'Roboto', 'Lato', Arial, Helvetica, sans-serif; margin: 0 auto; color: #0f172a; font-size: 10px; max-width: 1000px; }
  table.head { width: 100%%; border-collapse: collapse; color: #fff; margin-bottom: 4px; }
  table.head td { padding: 8px 12px; vertical-align: middle; }
  table.head .hl { text-align: left; } table.head .hr { text-align: right; }
  table.head .emp { font-size: 18px; font-weight: 700; line-height: 1.2; } table.head .meta { font-size: 11px; margin-top: 2px; }
  .head .big { font-size: 22px; font-weight: 800; text-align: right; line-height: 1; } .head .big small { display: block; font-size: 10px; font-weight: 400; }
  table.sechtab { width: 100%%; border-collapse: collapse; table-layout: fixed; }
  table.sechtab td.tot { font-size: 12px; white-space: nowrap; padding-left: 6px; }
  .bar { margin: 6px 0; } .bar button { background: #b45309; color: #fff; border: 0; padding: 4px 12px; border-radius: 4px; font-weight: 700; cursor: pointer; }
  .top { display: flex; gap: 8px; align-items: flex-start; margin: 6px 0 4px; }
  .cards { display: flex; flex-wrap: wrap; gap: 6px; flex: 1; }
  .card { border: 2px solid; border-radius: 6px; padding: 3px 8px; min-width: 72px; text-align: center; background: #fff; }
  .card .n { font-size: 18px; font-weight: 800; line-height: 1.1; } .card .l { font-size: 10px; color: #334155; font-weight: 700; }
  .users { border-collapse: collapse; font-size: 10px; min-width: 210px; }
  .users th { background: #20485b; color: #fff; padding: 2px 5px; text-align: left; } .users td { padding: 2px 5px; border-bottom: 1px solid #e2e8f0; }
  .c { text-align: center; } .red { color: #dc2626; font-weight: 700; } .amber { color: #d97706; font-weight: 700; }
  .flow { display: flex; align-items: center; gap: 6px; margin: 4px 0; flex-wrap: wrap; }
  .arrow { color: #64748b; font-size: 14px; } .types { margin-left: 8px; }
  .stack { display: flex; height: 7px; border-radius: 5px; overflow: hidden; margin: 3px 0 8px; background: #e2e8f0; }
  .stack span { display: block; height: 100%%; }
  .pill { display: inline-block; border-radius: 8px; padding: 1px 6px; font-weight: 700; font-size: 9px; border: 1px solid; white-space: nowrap; }
  .pill.pend { color: #334155; border-color: #334155; background: #f1f5f9; } .pill.prog { color: #1d4ed8; border-color: #1d4ed8; background: #eff6ff; }
  .chip { display: inline-block; color: #fff; border-radius: 8px; padding: 0 6px; font-weight: 700; font-size: 9px; white-space: nowrap; }
  .tables { width: 100%%; margin: 0; }
  .sec { margin: 14px 0; width: 100%%; border: 1px solid #94a3b8; border-radius: 4px; overflow: visible; page-break-inside: auto; }
  .sech { color: #fff; font-weight: 800; padding: 4px 8px; font-size: 12px; white-space: nowrap; }
  .after { margin: 18px 0 4px; padding: 4px 10px; border-left: 5px solid #334155; background: #f1f5f9; color: #334155; font-weight: 800; font-size: 12px; text-transform: uppercase; letter-spacing: .4px; }
  .keybox { margin-top: 26px; border: 3px solid #0f766e; border-radius: 8px; background: #f0fdfa; padding: 0 8px 8px; page-break-inside: avoid; }
  .keycut { margin-top: 22px; border-top: 2px dashed #64748b; text-align: center; height: 0; }
  .keyhead { margin: 0 -8px 6px; padding: 8px 12px; background: #0f766e; color: #fff; font-size: 15px; font-weight: 800; border-radius: 5px 5px 0 0; }
  .keyhead small { display: block; font-size: 10px; font-weight: 400; opacity: .9; }
  .sech .cnt { background: rgba(255,255,255,.25); border-radius: 8px; padding: 0 6px; margin-left: 4px; }
  table.rows { width: 100%%; border-collapse: collapse; table-layout: fixed; }
  table.rows th { background: #e2e8f0; color: #334155; text-align: left; padding: 4px 6px; font-size: 10px; border: 1px solid #94a3b8; white-space: nowrap; }
  table.rows td { padding: 4px 6px; border: 1px solid #94a3b8; vertical-align: top; word-wrap: break-word; overflow-wrap: break-word; }
  table.rows tr:nth-child(even) td { background: #f8fafc; } table.rows tr { page-break-inside: avoid; }
  .sr { text-align: center; color: #64748b; width: 4%%; }
  .name { font-weight: 700; white-space: normal; } .sub { font-weight: 400; color: #64748b; font-size: 10px; }
  td.due { font-weight: 700; }
  .age { font-size: 12px; font-weight: 800; color: #0f766e; }
  .age.late { color: #dc2626; } .age.now { color: #ea580c; }
  .txt { color: #334155; font-size: 10px; }
  .act .k { color: #64748b; font-weight: 800; }
  .short { color: #dc2626; font-weight: 800; } .excess { color: #15803d; font-weight: 800; }
  .ok { color: #0369a1; font-weight: 800; } .muted { color: #64748b; font-weight: 700; }
  table.cmp { margin-top: 0; border-top: 0; }
  table.bal { margin-top: 6px; }
  table.bal td:first-child { font-weight: 700; }
  table.bal tr.net td { background: #ecfdf5; font-weight: 800; }
  .netbox { margin-top: 10px; border: 2px solid #0f766e; border-radius: 8px; }
  .netbox .sech { background: #0f766e; padding: 6px 10px; font-size: 13px; letter-spacing: .02em; }
  .netwrap { padding: 0; }
  table.netled { width: 100%%; }
  table.netled th { background: #115e59; color: #fff; text-align: left; font-size: 12px; padding: 6px 10px; }
  table.netled td { padding: 6px 10px; font-size: 12px; }
  table.netled td:first-child { font-weight: 700; width: 38%%; }
  table.netled td.hrs { font-variant-numeric: tabular-nums; font-weight: 800; text-align: right; width: 14%%; }
  table.netled td.daily { color: #1d4ed8; }
  table.netled td.note { color: #64748b; font-weight: 400; font-size: 11px; }
  table.netled tr.net td { background: #ecfdf5; font-weight: 800; font-size: 13px; }
  table.netled tr.net td.short { color: #dc2626; background: #fef2f2; }
  table.netled tr.net td.excess { color: #15803d; background: #f0fdf4; }
  .monthbox { margin-top: 10px; border: 2px solid #1d4ed8; border-radius: 8px; }
  .monthbox .sech { background: #1d4ed8; padding: 6px 10px; font-size: 13px; }
  table.monthsum th { background: #dbeafe; color: #1e3a8a; text-align: center; font-size: 11px; padding: 6px 10px; }
  table.monthsum td { text-align: center; padding: 7px 10px; font-size: 12px; }
  table.monthsum td.name { text-align: left; font-weight: 800; background: #eff6ff; }
  table.monthsum td.hrs { font-variant-numeric: tabular-nums; font-weight: 800; }
  table.monthsum td.daily { color: #1d4ed8; }
  table.monthsum td.net { font-size: 14px; }
  table.monthsum td.short { background: #fef2f2; color: #dc2626; }
  table.monthsum td.excess { background: #f0fdf4; color: #15803d; }
  .monthnote { padding: 6px 10px; background: #f8fafc; }
  @media print { .bar { display: none; } body { margin: 0; } }
</style></head><body>
%s
<div class="tables">%s</div>
</body></html>""" % (self._erp_print_head_html(esc, "Pending Tasks", "#0f766e", today,
                                               "<div class='big'>%s<small>open items</small></div>" % len(data)),
                     ("".join(sections) or "<p>No pending task or activity.</p>")
                     # Yesterday Done + Net Work Pending: the key part, set apart in its own highlighted box.
                     + "<div class='keycut'></div><div class='keybox'><div class='keyhead'>Daily Work Summary"
                     "<small>Yesterday Done &amp; Net Work Pending</small></div>%s</div>"
                     % self._erp_done_yesterday_section(esc, type_colours))

    def _erp_monthly_print_html(self):
        """Standalone print page for the month-to-date hours report."""
        self.ensure_one()
        today = self._erp_print_today()
        include_ids = self._selected_user_ids()

        def esc(value):
            return html_escape(value or "")

        report = self._erp_monthly_report_html(esc, include_ids)
        month_label = today.strftime("%B %Y")
        return """<!DOCTYPE html><html><head><meta charset="utf-8"/>
<title>Monthly Task — %s</title>
<style>
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; box-sizing: border-box; }
  body { font-family: 'Roboto', 'Lato', Arial, Helvetica, sans-serif; margin: 8px 10px; color: #0f172a; font-size: 11px; }
  table.head { width: 100%%; border-collapse: collapse; color: #fff; margin-bottom: 4px; }
  table.head td { padding: 10px 14px; vertical-align: middle; }
  table.head .hl { text-align: left; } table.head .hr { text-align: right; }
  table.head .emp { font-size: 18px; font-weight: 700; line-height: 1.2; } table.head .meta { font-size: 11px; margin-top: 2px; }
  .head .big { font-size: 18px; font-weight: 800; text-align: right; }
  .bar { margin: 8px 0; } .bar button { background: #1d4ed8; color: #fff; border: 0; padding: 4px 12px; border-radius: 4px; font-weight: 700; cursor: pointer; }
  .tables { width: max-content; max-width: 100%%; margin: 0 auto; }
  .sec { margin: 6px 0 2px; width: 100%%; border: 1px solid #94a3b8; border-radius: 5px; overflow: hidden; }
  .sech { color: #fff; font-weight: 800; padding: 3px 8px; font-size: 12px; }
  .sech .cnt { background: rgba(255,255,255,.25); border-radius: 8px; padding: 0 6px; margin-left: 4px; }
  table.rows { width: 100%%; border-collapse: collapse; }
  table.rows th { background: #e2e8f0; color: #334155; text-align: left; padding: 2px 6px; font-size: 10px; border: 1px solid #94a3b8; }
  table.rows td { padding: 2px 6px; border: 1px solid #94a3b8; vertical-align: top; white-space: nowrap; }
  .sr { text-align: center; color: #64748b; }
  .name { font-weight: 700; } .txt { color: #334155; font-size: 10px; }
  .short { color: #dc2626; font-weight: 800; } .excess { color: #15803d; font-weight: 800; } .ok { color: #0369a1; font-weight: 800; }
  .netbox { margin-top: 10px; border: 2px solid #0f766e; border-radius: 8px; }
  .netbox .sech { background: #0f766e; padding: 6px 10px; font-size: 13px; }
  table.netled { width: 100%%; }
  table.netled th { background: #115e59; color: #fff; text-align: left; font-size: 12px; padding: 6px 10px; }
  table.netled td { padding: 6px 10px; font-size: 12px; }
  table.netled td:first-child { font-weight: 700; width: 38%%; }
  table.netled td.hrs { font-variant-numeric: tabular-nums; font-weight: 800; text-align: right; width: 14%%; }
  table.netled td.daily { color: #1d4ed8; }
  table.netled td.note { color: #64748b; font-weight: 400; font-size: 11px; }
  table.netled tr.net td { background: #ecfdf5; font-weight: 800; font-size: 13px; }
  table.netled tr.net td.short { color: #dc2626; background: #fef2f2; }
  table.netled tr.net td.excess { color: #15803d; background: #f0fdf4; }
  .monthbox { margin-top: 10px; border: 2px solid #1d4ed8; border-radius: 8px; }
  .monthbox .sech { background: #1d4ed8; padding: 6px 10px; font-size: 13px; }
  table.monthsum th { background: #dbeafe; color: #1e3a8a; text-align: center; font-size: 11px; padding: 6px 10px; }
  table.monthsum td { text-align: center; padding: 7px 10px; font-size: 12px; }
  table.monthsum td.name { text-align: left; font-weight: 800; background: #eff6ff; }
  table.monthsum td.hrs { font-variant-numeric: tabular-nums; font-weight: 800; }
  table.monthsum td.daily { color: #1d4ed8; }
  table.monthsum td.net { font-size: 14px; }
  table.monthsum td.short { background: #fef2f2; color: #dc2626; }
  table.monthsum td.excess { background: #f0fdf4; color: #15803d; }
  .monthnote { padding: 6px 10px; background: #f8fafc; }
  @media print { .bar { display: none; } body { margin: 0; } }
</style></head><body>
%s
<div class="tables">%s</div>
</body></html>""" % (
            esc(month_label),
            self._erp_print_head_html(esc, "Monthly Task", "#1d4ed8", today,
                                      "<div class='big'>%s</div>" % esc(month_label)),
            report or "<p>No monthly hours for the selected users.</p>",
        )


# ---------------------------------------------------------------------- VTF Excel
class ErpServiceDashboardVtfExcel(models.TransientModel):
    _inherit = "erp.service.dashboard"

    @api.model
    def erp_vtf_export_rows(self, year, month):
        """VTF table rows of one month (same rows and order as the VTF tab)."""
        import html as html_mod
        rows = []
        dash = self.with_context(erp_vtf_collect=rows, erp_dash_ignore_pref=True).new({"name": "VTF"})
        dash._build_vtf_dashboard_html()
        out = []
        for row in rows:
            if row["date"].year != int(year) or row["date"].month != int(month):
                continue
            # Same status the table's Status list shows (Other / Undefined have no entry there: To Do)
            key = row["status_key"] or "todo"
            if key not in ("todo", "in_progress", "done", "hold", "follow_up", "cancelled"):
                key = "todo"
            out.append({
                "date": row["date"],
                "task": html_mod.unescape(row["label"] or ""),
                "stagger": row.get("stagger") or "",
                "status_key": key,
                "status": self._vtf_status_label(key),
                "score": float(row.get("score") or 0.0),
                "last": row.get("last_action") or "",
                "next": row.get("next_action") or "",
            })
        return out

    @api.model
    def erp_vtf_xlsx(self, year, month):
        """(filename, bytes) of the VTF month as a formatted Excel sheet."""
        import io
        import xlsxwriter
        from datetime import date

        year, month = int(year), int(month)
        rows = self.erp_vtf_export_rows(year, month)
        title = "VAT Filing (VTF) - %s" % date(year, month, 1).strftime("%B %Y")
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = book.add_worksheet(date(year, month, 1).strftime("VTF %b %Y"))
        f_title = book.add_format({"bold": True, "font_size": 15, "font_color": "#ffffff", "bg_color": "#20485b",
                                   "valign": "vcenter"})
        f_sub = book.add_format({"italic": True, "font_color": "#475569"})
        f_head = book.add_format({"bold": True, "font_color": "#ffffff", "bg_color": "#0f766e", "border": 1,
                                  "border_color": "#0b5f58", "align": "center", "valign": "vcenter", "text_wrap": True})
        base = {"border": 1, "border_color": "#e2e8f0", "valign": "top", "font_color": "#0f172a"}
        f_cell = book.add_format(dict(base))
        f_wrap = book.add_format(dict(base, text_wrap=True))
        f_center = book.add_format(dict(base, align="center"))
        f_date = book.add_format(dict(base, num_format="dd/mm/yyyy", align="center"))
        f_task = book.add_format(dict(base, bold=True, text_wrap=True))
        f_score = book.add_format(dict(base, num_format="0%", align="center"))
        status_fmt = {
            key: book.add_format(dict(base, bold=True, align="center", font_color="#ffffff", bg_color=colour))
            for key, colour in (("follow_up", "#dc2626"), ("in_progress", "#d97706"), ("todo", "#475569"),
                                ("hold", "#a855f7"), ("cancelled", "#64748b"), ("done", "#16a34a"))
        }
        f_total = book.add_format({"bold": True, "font_color": "#20485b", "top": 2, "top_color": "#20485b"})
        f_total_pct = book.add_format({"bold": True, "font_color": "#20485b", "top": 2, "top_color": "#20485b",
                                       "num_format": "0%", "align": "center"})

        headers = ["Sr.", "Date", "Task", "Stagger", "Status", "Score", "Last Action", "Next Action"]
        widths = [6, 12, 48, 11, 13, 9, 40, 40]
        sheet.merge_range(0, 0, 0, len(headers) - 1, title, f_title)
        sheet.set_row(0, 26)
        counts = {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        summary = "%s tasks" % len(rows) + ("  |  " + "  ".join("%s: %s" % (k, v) for k, v in counts.items()) if counts else "")
        summary += "  |  printed %s" % self._erp_print_today().strftime("%d/%m/%Y")
        sheet.merge_range(1, 0, 1, len(headers) - 1, summary, f_sub)
        for col, (head, width) in enumerate(zip(headers, widths)):
            sheet.write(3, col, head, f_head)
            sheet.set_column(col, col, width)
        sheet.set_row(3, 20)
        r = 4
        for index, row in enumerate(rows, start=1):
            sheet.write_number(r, 0, index, f_center)
            sheet.write_datetime(r, 1, datetime_from_date(row["date"]), f_date)
            sheet.write(r, 2, row["task"], f_task)
            sheet.write(r, 3, row["stagger"], f_center)
            sheet.write(r, 4, row["status"], status_fmt.get(row["status_key"], f_center))
            sheet.write_number(r, 5, min(max(row["score"], 0.0), 100.0) / 100.0, f_score)
            sheet.write(r, 6, row["last"], f_wrap)
            sheet.write(r, 7, row["next"], f_wrap)
            r += 1
        if rows:
            sheet.conditional_format(4, 5, r - 1, 5, {"type": "data_bar", "bar_color": "#86efac",
                                                      "min_type": "num", "min_value": 0,
                                                      "max_type": "num", "max_value": 1})
            sheet.autofilter(3, 0, r - 1, len(headers) - 1)
            sheet.write(r, 2, "Total %s tasks, average score" % len(rows), f_total)
            sheet.write_formula(r, 5, "=AVERAGE(F5:F%s)" % r, f_total_pct,
                                sum(x["score"] for x in rows) / len(rows) / 100.0)
        else:
            sheet.write(4, 0, "No VAT filing task this month.", f_cell)
        sheet.freeze_panes(4, 3)
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.repeat_rows(3)
        book.close()
        return "VTF_%04d_%02d.xlsx" % (year, month), output.getvalue()


def datetime_from_date(value):
    from datetime import datetime
    return datetime(value.year, value.month, value.day)
