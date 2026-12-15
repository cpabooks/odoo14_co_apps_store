odoo.define("co_erp_tally.erp_services.monthly_nav", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var core = require("web.core");
    var _t = core._t;

    var NAV_ID = "o_erp_monthly_nav_bar";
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

    function readStoredWizardId() {
        try {
            var raw = window.sessionStorage.getItem(STORAGE_KEY);
            return raw ? parseInt(raw, 10) : false;
        } catch (e) {
            return false;
        }
    }

    function storeWizardId(wizardId) {
        if (!wizardId) {
            return;
        }
        try {
            window.sessionStorage.setItem(STORAGE_KEY, String(wizardId));
        } catch (e) {
            // ignore private mode / quota errors
        }
    }

    FormController.include({
        do_action: function (action, options) {
            var ctx = action && action.context;
            if (typeof ctx === "string") {
                ctx = parseContextParam(ctx);
            }
            if (ctx && ctx.erp_service_master_wizard_id) {
                storeWizardId(parseInt(ctx.erp_service_master_wizard_id, 10));
            }
            return this._super.apply(this, arguments);
        },
        _getErpMonthlyWizardId: function () {
            var ctx = (this.renderer && this.renderer.state && this.renderer.state.context) ||
                (this.initialState && this.initialState.context) ||
                {};
            if (ctx.erp_service_master_wizard_id) {
                return parseInt(ctx.erp_service_master_wizard_id, 10);
            }
            var hash = window.location.hash || "";
            var match = hash.match(/(?:^|[&?])context=([^&]+)/);
            if (match) {
                var parsed = parseContextParam(decodeURIComponent(match[1]));
                if (parsed.erp_service_master_wizard_id) {
                    return parseInt(parsed.erp_service_master_wizard_id, 10);
                }
            }
            return readStoredWizardId();
        },

        _removeMonthlyNavBar: function () {
            var el = document.getElementById(NAV_ID);
            if (el && el.parentNode) {
                el.parentNode.removeChild(el);
            }
        },

        _openMonthlyMasterTable: function (wizardId) {
            var self = this;
            return this._rpc({
                model: "erp.service.monthly.master.wizard",
                method: "action_erp_service_nav_return_master",
                args: [[wizardId]],
            }).then(function (action) {
                if (action) {
                    return self.do_action(action, {clear_breadcrumbs: true});
                }
            });
        },

        _renderMonthlyNavBar: function (wizardId) {
            var controlPanel = document.querySelector(".o_control_panel");
            if (!controlPanel) {
                return;
            }
            this._removeMonthlyNavBar();
            var bar = document.createElement("div");
            bar.id = NAV_ID;
            bar.className = "o_erp_monthly_nav_bar";
            bar.innerHTML =
                "<button type='button' class='btn btn-primary btn-sm o_erp_nav_master'>" +
                "<i class='fa fa-table mr-1'></i>" + _t("L1 Monthly Master Table") +
                "</button>" +
                "<button type='button' class='btn btn-secondary btn-sm o_erp_nav_dashboard'>" +
                "<i class='fa fa-home mr-1'></i>" + _t("My Dashboard") +
                "</button>";
            var breadcrumb = controlPanel.querySelector(".breadcrumb");
            var target = controlPanel.querySelector(".o_cp_top_left") ||
                controlPanel.querySelector(".o_cp_left") ||
                breadcrumb ||
                controlPanel;
            if (breadcrumb && breadcrumb.parentNode) {
                breadcrumb.parentNode.insertBefore(bar, breadcrumb);
            } else {
                target.insertBefore(bar, target.firstChild);
            }

            var self = this;
            var masterBtn = bar.querySelector(".o_erp_nav_master");
            var dashBtn = bar.querySelector(".o_erp_nav_dashboard");
            if (masterBtn) {
                masterBtn.addEventListener("click", function (ev) {
                    ev.preventDefault();
                    self._openMonthlyMasterTable(wizardId);
                });
            }
            if (dashBtn) {
                dashBtn.addEventListener("click", function (ev) {
                    ev.preventDefault();
                    self._rpc({
                        model: "erp.service.monthly.master.wizard",
                        method: "action_erp_service_nav_return_dashboard",
                        args: [],
                    }).then(function (action) {
                        if (action) {
                            self.do_action(action, {clear_breadcrumbs: true});
                        }
                    });
                });
            }
        },

        _updateMonthlyNavBar: function () {
            if (this.modelName === "erp.service.monthly.master.wizard") {
                this._removeMonthlyNavBar();
                return;
            }
            var wizardId = this._getErpMonthlyWizardId();
            if (!wizardId) {
                this._removeMonthlyNavBar();
                return;
            }
            storeWizardId(wizardId);
            var self = this;
            window.setTimeout(function () {
                self._renderMonthlyNavBar(wizardId);
            }, 0);
        },

        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._updateMonthlyNavBar();
        },

        update: function () {
            var result = this._super.apply(this, arguments);
            this._updateMonthlyNavBar();
            return result;
        },

        on_detach_callback: function () {
            this._removeMonthlyNavBar();
            this._super.apply(this, arguments);
        },
    });
});

