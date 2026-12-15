# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class ErpServiceOrderToken(http.Controller):

    @http.route([
        "/co_erp_tally/cont_order_token/<int:line_id>.png",
        "/co_erp_tally/cont_order_token/<int:line_id>/<int:partner_id>.png",
    ], type="http", auth="user")
    def cont_order_token_png(self, line_id, partner_id=None, **kw):
        line = request.env["erp.service.contract.line"].browse(line_id).exists()
        if not line:
            return request.not_found()
        line.check_access_rights("read")
        line.check_access_rule("read")
        partner = request.env["res.partner"].browse(partner_id).exists() if partner_id else None
        png = line._erp_share_token_png(partner or None)
        return request.make_response(png, headers=[
            ("Content-Type", "image/png"),
            ("Content-Length", str(len(png))),
            ("Cache-Control", "no-store"),
        ])
