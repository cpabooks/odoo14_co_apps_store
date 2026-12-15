from odoo import fields, models, api
from odoo.tools.float_utils import float_compare


class SaleOrder(models.Model):
    _inherit= "sale.order"

    project_id = fields.Many2one('project.project', string='Job Order', readonly=False)
    is_project_create= fields.Boolean(string="Create Project?", default=True)
    show_project = fields.Boolean(default=True, string="Show Project")

    @api.onchange('company_id')
    def get_default_show_project(self):
        get_highest_qt = self.env['sale.order'].sudo().search(
            [('company_id', '=', self.company_id.id), ('state', '!=', 'cancel')],
            limit=1,
            order='id desc')
        if get_highest_qt:
            self.show_project = get_highest_qt.show_project

    def default_get(self, vals):
        res = super(SaleOrder, self).default_get(vals)
        get_top_sale=self.env['sale.order'].sudo().search([],order='id desc', limit=1)


        if get_top_sale:
            res.update({
                'is_project_create': get_top_sale.is_project_create
            })
        return res

    def action_confirm(self):
        res = super(SaleOrder, self).action_confirm()
        if self.is_project_create and not self.project_id:
            project_val = {
                'name': self.name,
                'label_tasks': "Task",
                'user_id': self.env.user.id,
                'partner_id': self.partner_id.id,
                'privacy_visibility': 'portal',

            }
            project = self.env['project.project'].sudo().create(project_val)

            analytic_acc_val = {
                'name': project.name,
                'partner_id': project.partner_id.id
            }
            analytic_acc = self.env['account.analytic.account'].sudo().create(analytic_acc_val)

            project.analytic_account_id = analytic_acc.id

            # self.project_name = project.name
            self.project_id = project.id
            self.analytic_account_id = project.analytic_account_id.id

    # def confirm_sale_order(self):
    #     res = super(SaleOrder, self).confirm_sale_order()
    #     if self.is_project_create and not self.project_id:
    #         project_val = {
    #             'name': self.name,
    #             'label_tasks': "Task",
    #             'user_id': self.env.user.id,
    #             'partner_id': self.partner_id.id,
    #             'privacy_visibility': 'portal',
    #
    #         }
    #         project = self.env['project.project'].sudo().create(project_val)
    #
    #         analytic_acc_val = {
    #             'name': project.name,
    #             'partner_id': project.partner_id.id
    #         }
    #         analytic_acc = self.env['account.analytic.account'].sudo().create(analytic_acc_val)
    #
    #         project.analytic_account_id = analytic_acc.id
    #
    #
    #         # self.project_name = project.name
    #         self.project_id = project.id
    #         self.analytic_account_id = project.analytic_account_id.id



    def _prepare_invoice(self):
        invoice_vals=super(SaleOrder, self)._prepare_invoice()
        invoice_vals['project_id']=self.project_id.id
        return invoice_vals

class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _action_launch_stock_rule(self, previous_product_uom_qty=False):
        """Same as sale_stock, but warehouse partners must not deliver to transit.

        Odoo sets warehouse address partners' property_stock_customer to
        Inter-warehouse transit. Confirming a SO for that partner otherwise
        raises: No rule has been found to replenish ... Inter-warehouse transit.
        """
        precision = self.env['decimal.precision'].precision_get('Product Unit of Measure')
        customers_loc = self.env.ref('stock.stock_location_customers')
        procurements = []
        for line in self:
            line = line.with_company(line.company_id)
            if line.state != 'sale' or line.product_id.type not in ('consu', 'product'):
                continue
            qty = line._get_qty_procurement(previous_product_uom_qty)
            if float_compare(qty, line.product_uom_qty, precision_digits=precision) >= 0:
                continue

            group_id = line._get_procurement_group()
            if not group_id:
                group_id = self.env['procurement.group'].create(line._prepare_procurement_group_vals())
                line.order_id.procurement_group_id = group_id
            else:
                updated_vals = {}
                if group_id.partner_id != line.order_id.partner_shipping_id:
                    updated_vals['partner_id'] = line.order_id.partner_shipping_id.id
                if group_id.move_type != line.order_id.picking_policy:
                    updated_vals['move_type'] = line.order_id.picking_policy
                if updated_vals:
                    group_id.write(updated_vals)

            values = line._prepare_procurement_values(group_id=group_id)
            product_qty = line.product_uom_qty - qty
            product_qty, procurement_uom = line.product_uom._adjust_uom_quantities(
                product_qty, line.product_id.uom_id
            )
            delivery_location = line.order_id.partner_shipping_id.with_company(
                line.company_id
            ).property_stock_customer
            if delivery_location and delivery_location.usage == 'transit':
                delivery_location = customers_loc
            procurements.append(self.env['procurement.group'].Procurement(
                line.product_id, product_qty, procurement_uom,
                delivery_location,
                line.product_id.display_name, line.order_id.name, line.order_id.company_id, values,
            ))
        if procurements:
            self.env['procurement.group'].run(procurements)

        # Same as procurement_jit: assign pickings right after confirm
        for order in self.mapped('order_id'):
            reassign = order.picking_ids.filtered(
                lambda x: x.state == 'confirmed' or (x.state in ['waiting', 'assigned'] and not x.printed)
            )
            if reassign:
                reassign.action_confirm()
                reassign.action_assign()
        return True


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _get_new_picking_values(self):
        res = super(StockMove, self)._get_new_picking_values()
        # Pass value of note field from Sales Order to Picking
        res.update({'project_id': self.group_id.sale_id.project_id.id})
        return res
