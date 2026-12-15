# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.osv.expression import AND


class ResPartnerErpStats(models.Model):
    _inherit = 'res.partner'

    cpabooks_erp_cpt_register_count = fields.Integer(
        compute='_compute_cpabooks_erp_service_counts',
    )
    cpabooks_erp_cpt_order_count = fields.Integer(
        compute='_compute_cpabooks_erp_service_counts',
    )
    available_est_time_monthly = fields.Float(
        string="Available Est Time. Monthly",
        digits=(16, 1),
        help="Hours this assigned person can spend per month. Shown as Avl Time on Forecast In Progress.",
    )
    erp_partners_partner_id = fields.Many2one(
        "res.partner",
        string="Partners' Partner",
        index=True,
        help="Shown read-only on tasks. Defaults to this customer. "
             "Recursive links (A↔B) are broken on save.",
    )
    cpabooks_erp_project_ids = fields.Many2many(
        "project.project",
        string="Projects",
        compute="_compute_cpabooks_erp_notebook_lists",
    )
    cpabooks_erp_task_ids = fields.Many2many(
        "project.task",
        string="Tasks",
        compute="_compute_cpabooks_erp_notebook_lists",
    )
    cpabooks_erp_activity_ids = fields.Many2many(
        "mail.activity",
        string="Activities",
        compute="_compute_cpabooks_erp_notebook_lists",
    )

    def init(self):
        # Code can land on live before -u; missing column 500s every res.partner read (login).
        # ALTER only when the column is missing: ALTER takes a table lock even with IF NOT EXISTS,
        # and on a busy live database -u then fails with "lock timeout" (Abdus 2026-12-10).
        from odoo.tools.sql import column_exists
        for column, sql_type in (("available_est_time_monthly", "DOUBLE PRECISION"),
                                 ("erp_partners_partner_id", "INTEGER")):
            if not column_exists(self.env.cr, "res_partner", column):
                self.env.cr.execute("ALTER TABLE res_partner ADD COLUMN IF NOT EXISTS %s %s" % (column, sql_type))

    def _erp_ensure_partners_partner_default(self):
        """Default Partners' Partner to self when empty."""
        for partner in self:
            if not partner.erp_partners_partner_id:
                partner.with_context(skip_erp_pp_recursion=True).write({
                    "erp_partners_partner_id": partner.id,
                })

    def _erp_break_partners_partner_recursion(self):
        """If A→B→…→A, set the conflicting link back to self."""
        if self.env.context.get("skip_erp_pp_recursion"):
            return
        for partner in self:
            other = partner.erp_partners_partner_id
            if not other or other == partner:
                continue
            seen = {partner.id}
            cur = other
            while cur and cur.erp_partners_partner_id:
                nxt = cur.erp_partners_partner_id
                if nxt.id in seen:
                    cur.with_context(skip_erp_pp_recursion=True).write({
                        "erp_partners_partner_id": cur.id,
                    })
                    break
                seen.add(cur.id)
                if len(seen) > 20:
                    break
                cur = nxt

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        to_default = partners.filtered(lambda p: not p.erp_partners_partner_id)
        if to_default:
            to_default._erp_ensure_partners_partner_default()
        partners._erp_break_partners_partner_recursion()
        return partners

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("skip_erp_pp_recursion"):
            return res
        if "erp_partners_partner_id" in vals:
            self._erp_break_partners_partner_recursion()
        empty = self.filtered(lambda p: not p.erp_partners_partner_id)
        if empty:
            empty._erp_ensure_partners_partner_default()
        return res

    def _cpabooks_erp_partner_ids(self):
        self.ensure_one()
        root = self.commercial_partner_id or self
        return self.env['res.partner'].search([('id', 'child_of', root.id)]).ids

    def _cpabooks_erp_cpt_register_domain(self):
        partner_ids = self._cpabooks_erp_partner_ids()
        return [('customer_id', 'in', partner_ids)]

    def _cpabooks_erp_cpt_order_domain(self):
        partner_ids = self._cpabooks_erp_partner_ids()
        order_ids = set()
        for model_name in ('erp.service.crm.amount.line', 'erp.service.forecast.line'):
            AmountLine = self.env.get(model_name)
            if not AmountLine or 'sale_order_id' not in AmountLine._fields:
                continue
            linked = AmountLine.sudo().search([
                ('partner_id', 'in', partner_ids),
                ('sale_order_id', '!=', False),
            ]).mapped('sale_order_id').ids
            order_ids.update(linked)
        if order_ids:
            return [('id', 'in', list(order_ids)), ('state', '!=', 'cancel')]
        return [
            ('partner_id', 'in', partner_ids),
            ('state', '!=', 'cancel'),
        ]

    def _compute_cpabooks_erp_service_counts(self):
        Contract = self.env['erp.service.contract'].sudo()
        SaleOrder = self.env['sale.order'].sudo()
        for partner in self:
            register_domain = partner._cpabooks_erp_cpt_register_domain()
            order_domain = partner._cpabooks_erp_cpt_order_domain()
            partner.cpabooks_erp_cpt_register_count = Contract.search_count(register_domain)
            partner.cpabooks_erp_cpt_order_count = SaleOrder.search_count(order_domain)

    def _compute_cpabooks_erp_notebook_lists(self):
        Project = self.env["project.project"].sudo()
        Task = self.env["project.task"].sudo().with_context(active_test=False)
        Activity = self.env["mail.activity"].sudo().with_context(active_test=False)
        for partner in self:
            partner_ids = partner._cpabooks_erp_partner_ids()
            if not partner_ids:
                partner.cpabooks_erp_project_ids = Project
                partner.cpabooks_erp_task_ids = Task
                partner.cpabooks_erp_activity_ids = Activity
                continue
            projects = Project.search(
                [("partner_id", "in", partner_ids)],
                order="name,id",
            )
            tasks = Task.search(
                [("partner_id", "in", partner_ids)],
                order="date_deadline asc,id desc",
            )
            activity_domain = [("partner_id", "in", partner_ids)]
            if "erp_customer_id" in Activity._fields:
                activity_domain = [
                    "|",
                    ("partner_id", "in", partner_ids),
                    ("erp_customer_id", "in", partner_ids),
                ]
            activities = Activity.search(activity_domain, order="date_deadline asc,id desc")
            partner.cpabooks_erp_project_ids = projects
            partner.cpabooks_erp_task_ids = tasks
            partner.cpabooks_erp_activity_ids = activities

    def _cpabooks_erp_customer_partner(self):
        self.ensure_one()
        partner = self.commercial_partner_id or self
        if partner.is_company or partner.company_type == 'company':
            return partner
        return partner.commercial_partner_id or partner

    def action_cpabooks_erp_view_cpt_register(self):
        self.ensure_one()
        if not self.cpabooks_erp_cpt_register_count:
            return self.action_cpabooks_erp_create_cpt_register()
        action = self.env.ref(
            'co_erp_tally.erp_service_contract_register_action',
        ).read()[0]
        action['domain'] = self._cpabooks_erp_cpt_register_domain()
        customer = self._cpabooks_erp_customer_partner()
        action['context'] = dict(
            self.env.context,
            default_customer_id=customer.id,
            default_customer_group_name=customer.display_name,
        )
        action['name'] = _('CPT Cont. Register — %s') % self.display_name
        return action

    def action_cpabooks_erp_create_cpt_register(self):
        self.ensure_one()
        customer = self._cpabooks_erp_customer_partner()
        ctx = {
            'default_customer_id': customer.id,
            'default_company_id': self.env.company.id,
            'form_view_initial_mode': 'edit',
        }
        category = customer.category_id[:1]
        if category:
            ctx['default_customer_group_id'] = category.id
            ctx['default_customer_group_name'] = category.name
        return {
            'type': 'ir.actions.act_window',
            'name': _('L3 Create Contract'),
            'res_model': 'erp.service.contract',
            'view_mode': 'form',
            'views': [(
                self.env.ref('co_erp_tally.erp_service_contract_form_view').id,
                'form',
            )],
            'target': 'new',
            'context': ctx,
        }

    def action_cpabooks_erp_view_cpt_orders(self):
        self.ensure_one()
        if not self.cpabooks_erp_cpt_order_count:
            return self.action_cpabooks_erp_create_cpt_order()
        action = self.env.ref('sale.action_orders').read()[0]
        action['domain'] = self._cpabooks_erp_cpt_order_domain()
        partner = self.commercial_partner_id or self
        action['context'] = dict(
            self.env.context,
            default_partner_id=partner.id,
        )
        action['name'] = _('CPT Orders — %s') % self.display_name
        return action

    def action_cpabooks_erp_create_cpt_order(self):
        self.ensure_one()
        partner = self.commercial_partner_id or self
        return {
            'type': 'ir.actions.act_window',
            'name': _('L4 Create Cont. Order'),
            'res_model': 'sale.order',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_partner_id': partner.id,
                'default_company_id': self.env.company.id,
            },
        }

    def action_view_sale_order(self):
        """Keep inherited partner sale stat button valid during view upgrades."""
        try:
            action = self.env['ir.actions.act_window']._for_xml_id(
                'sale.act_res_partner_2_sale_order',
            )
        except ValueError:
            action_rec = self.env.ref(
                'sale.act_res_partner_2_sale_order',
                raise_if_not_found=False,
            )
            if not action_rec:
                return {'type': 'ir.actions.act_window_close'}
            action = action_rec.read()[0]
        partners = self.with_context(active_test=False).search([
            ('id', 'child_of', self.ids),
        ])
        action['domain'] = [('partner_id', 'in', partners.ids)]
        return action

    def name_get(self):
        forecast_id = self.env.context.get("forecast_alloc_id")
        from_side = self.env.context.get("forecast_alloc_from")
        if not (forecast_id and from_side):
            return super().name_get()
        forecast = self.env["erp.forecast"].browse(forecast_id)
        amounts = forecast._alloc_month_amount_by_partner(from_side) if forecast.exists() else {}
        result = []
        for partner in self:
            label = partner.name or ""
            if partner.parent_id:
                label = "%s, %s" % (label, partner.parent_id.name or "")
            amount = amounts.get(partner.id) or 0.0
            if amount:
                label = "%s  —  %s" % (label, "{:,.0f}".format(amount))
            result.append((partner.id, label))
        return result

    @api.model
    def _name_search(self, name="", args=None, operator="ilike", limit=100, name_get_uid=None):
        forecast_id = self.env.context.get("forecast_alloc_id")
        from_side = self.env.context.get("forecast_alloc_from")
        if not (forecast_id and from_side):
            return super()._name_search(name, args, operator, limit, name_get_uid)
        forecast = self.env["erp.forecast"].browse(forecast_id)
        if not forecast.exists():
            return []
        amounts = forecast._alloc_month_amount_by_partner(from_side)
        partner_ids = list(amounts.keys())
        if not partner_ids:
            return []
        domain = [("id", "in", partner_ids)]
        if name:
            domain = AND([
                domain,
                ["|", "|", ("name", operator, name), ("ref", operator, name), ("parent_id.name", operator, name)],
            ])
        if args:
            domain = AND([domain, args])
        records = self.browse(self._search(domain, limit=None, access_rights_uid=name_get_uid))
        records = records.sorted(lambda partner: -amounts.get(partner.id, 0.0))
        if limit:
            records = records[:limit]
        return records.ids
