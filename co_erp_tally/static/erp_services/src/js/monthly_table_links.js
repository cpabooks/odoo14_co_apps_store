odoo.define("co_erp_tally.erp_services.monthly_table_links", function (require) {
    "use strict";

    var FormController = require("web.FormController");

    function parseWebHash(href) {
        var hash = (href || "").split("#")[1] || "";
        var params = {};
        hash.replace(/^\/?/, "").split("&").forEach(function (part) {
            if (!part) {
                return;
            }
            var kv = part.split("=");
            if (kv.length >= 2) {
                params[kv[0]] = decodeURIComponent(kv.slice(1).join("="));
            }
        });
        return params;
    }

    var STORAGE_KEY = "erp_service_master_wizard_id";

    function parseContextParam(raw) {
        if (!raw) {
            return {};
        }
        try {
            return JSON.parse(raw);
        } catch (e) {
            return {};
        }
    }

    function storeWizardId(wizardId) {
        if (!wizardId) {
            return;
        }
        try {
            window.sessionStorage.setItem(STORAGE_KEY, String(wizardId));
        } catch (e) {
            // ignore
        }
    }

    FormController.include({
        events: _.extend({}, FormController.prototype.events, {
            "click .o_mm9_wrap a[href*='/web#']": "_onMonthlyTableLinkClick",
            "click .o_qms_wrap a[href*='/web#']": "_onMonthlyTableLinkClick",
            "click .o_mts_wrap a[href*='/web#']": "_onMonthlyTableLinkClick",
            "click .o_mbt_wrap a[href*='/web#']": "_onMonthlyTableLinkClick",
            "click .o_mbc_wrap a[href*='/web#']": "_onMonthlyTableLinkClick",
        }),

        _onMonthlyTableLinkClick: function (ev) {
            var anchor = ev.currentTarget;
            var href = anchor.getAttribute("href");
            if (!href || href === "#") {
                return;
            }
            var params = parseWebHash(href);
            var model = params.model;
            var resId = params.id ? parseInt(params.id, 10) : false;
            if (!model || !resId) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();

            var context = parseContextParam(params.context);
            if (
                this.modelName === "erp.service.monthly.master.wizard" &&
                this.renderer &&
                this.renderer.state &&
                this.renderer.state.res_id
            ) {
                context.erp_service_master_wizard_id = this.renderer.state.res_id;
                storeWizardId(this.renderer.state.res_id);
            }

            var actionId = params.action ? parseInt(params.action, 10) : false;
            var actionData = {
                type: "ir.actions.act_window",
                res_model: model,
                res_id: resId,
                views: [[false, "form"]],
                view_mode: "form",
                target: "current",
                context: context,
            };
            if (actionId) {
                actionData.id = actionId;
            }
            if (context.erp_service_master_wizard_id) {
                storeWizardId(context.erp_service_master_wizard_id);
            }
            this.do_action(actionData, {clear_breadcrumbs: false});
        },
    });
});

