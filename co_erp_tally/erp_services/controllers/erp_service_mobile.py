# -*- coding: utf-8 -*-
import json

from odoo import http
from odoo.http import request

# A page, not a redirect: /web drops unknown parameters (cpabooks_settings_extend keeps only ?cids=), so the
# phone layout is remembered in the browser tab before the web client opens.
PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"/><title>My Activity Dashboard</title>
<meta name="viewport" content="width=device-width, initial-scale=1"/></head>
<body style="font-family:Roboto,Arial,sans-serif;padding:24px;">
<a id="go" href="%(url)s">Opening My Activity Dashboard</a>
<script>
try { window.sessionStorage.setItem("cpabooks_erp_mobile", "1"); } catch (e) { /* private mode */ }
window.location.replace(%(js)s);
</script></body></html>"""


class ErpServiceMobile(http.Controller):

    @http.route("/my-activity", type="http", auth="user")
    def my_activity_mobile(self, **kwargs):
        """Link for phones: My Activity Dashboard, opened with the phone layout (erp_service_mobile.js / .css).

        On a wide screen the same link opens the normal dashboard.
        """
        xmlid = request.env["ir.model.data"].sudo().xmlid_to_res_id
        url = "/web#action=%d" % xmlid("co_erp_tally.erp_service_dashboard_server_action")
        menu_id = xmlid("co_erp_tally.erp_service_root_menu")
        if menu_id:
            url += "&menu_id=%d" % menu_id
        return request.make_response(
            PAGE % {"url": url.replace("&", "&amp;"), "js": json.dumps(url)},
            headers=[("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])
