# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class ErpServiceSidebar(http.Controller):

    @http.route("/erp_services/sidebar/menu_config", type="json", auth="user")
    def menu_config(self):
        request.env["erp.service.ui.configuration"].sudo().ensure_tool_columns()
        config = request.env["erp.service.sidebar.menu"].sudo().get_sidebar_menu_config()
        config["can_configure"] = request.env.user.has_group("base.group_system")
        return config

    @http.route("/erp_services/ui/set_theme", type="json", auth="user")
    def set_theme(self, dark_mode=True):
        """Persist Default (light) / Dark shell preference for ERP Services."""
        UiConfig = request.env["erp.service.ui.configuration"].sudo()
        UiConfig.ensure_tool_columns()
        config = UiConfig.get_default_config()
        config.write({"dark_mode": bool(dark_mode)})
        return {"dark_mode": bool(config.dark_mode)}
