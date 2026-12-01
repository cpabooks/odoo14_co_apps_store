from odoo import api, fields, models


class ProductTemplateInherit(models.Model):
    _inherit = 'product.template'

    coa_code = fields.Char(string='COA-Code', readonly=True)

    @api.model
    def _cpabooks_ensure_default_product_category(self):
        Category = self.env['product.category'].sudo()
        categ = Category.search([('name', '=ilike', 'all')], limit=1, order='id asc')
        if not categ:
            categ = Category.search([], limit=1, order='id asc')
        if not categ:
            categ = Category.create({'name': 'All'})
        return categ

    @api.model
    def _cpabooks_ensure_default_uom(self):
        Uom = self.env['uom.uom'].sudo()
        uom = Uom.search([('name', '=ilike', 'units')], limit=1)
        if not uom:
            uom = Uom.search([('name', '=ilike', 'unit')], limit=1)
        if uom:
            return uom
        # Odoo 19 has no UoM categories: use the standard Units record.
        uom = self.env.ref('uom.product_uom_unit', raise_if_not_found=False)
        if uom:
            return uom.sudo()
        uom = Uom.search([], limit=1, order='id asc')
        if uom:
            return uom
        return Uom.create({'name': 'Units'})

    @api.model
    def _cpabooks_storable_product_type(self):
        """'product' (storable) exists only when Inventory is installed."""
        types = dict(self._fields['type']._description_selection(self.env))
        return 'product' if 'product' in types else 'consu'

    @api.model
    def _cpabooks_default_product_vals(self, name, company):
        categ = self._cpabooks_ensure_default_product_category()
        uom = self._cpabooks_ensure_default_uom()
        return {
            'name': name,
            'type': self._cpabooks_storable_product_type(),
            'sale_ok': True,
            'purchase_ok': True,
            'categ_id': categ.id,
            'uom_id': uom.id,
            'company_id': company.id,
        }
