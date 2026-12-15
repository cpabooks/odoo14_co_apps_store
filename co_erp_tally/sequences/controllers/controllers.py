# -*- coding: utf-8 -*-
# from odoo import http


# class CpabooksSequences(http.Controller):
#     @http.route('/co_erp_tally/co_erp_tally/', auth='public')
#     def index(self, **kw):
#         return "Hello, world"

#     @http.route('/co_erp_tally/co_erp_tally/objects/', auth='public')
#     def list(self, **kw):
#         return http.request.render('co_erp_tally.sequences_listing', {
#             'root': '/co_erp_tally/co_erp_tally',
#             'objects': http.request.env['co_erp_tally.co_erp_tally'].search([]),
#         })

#     @http.route('/co_erp_tally/co_erp_tally/objects/<model("co_erp_tally.co_erp_tally"):obj>/', auth='public')
#     def object(self, obj, **kw):
#         return http.request.render('co_erp_tally.sequences_object', {
#             'object': obj
#         })
