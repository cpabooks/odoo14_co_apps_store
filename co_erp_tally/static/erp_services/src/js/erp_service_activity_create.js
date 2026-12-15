odoo.define("co_erp_tally.erp_services.activity_create", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var core = require("web.core");
    var _t = core._t;

    var CREATE_ID = "o_erp_activity_create_dropdown";
    var CREATE_TARGETS = [
        {label: _t("L1 Create CRM"), target: "crm"},
        {label: _t("Create Project"), target: "project"},
        {label: _t("L2 Create Task"), target: "task"},
        {label: _t("L3 Create Contract"), target: "cpt_register"},
        {label: _t("L4 Create Cont. Order"), target: "cpt_cont_order"},
        {label: _t("Create Invoice"), target: "invoice"},
        {label: _t("L5 Create Activity"), target: "activity"},
    ];

    FormController.include({
        _removeActivityCreateDropdown: function () {
            var el = document.getElementById(CREATE_ID);
            if (el && el.parentNode) {
                el.parentNode.removeChild(el);
            }
        },

        _getActivityCreateRecordId: function () {
            var state = this.renderer && this.renderer.state;
            if (state && state.res_id) {
                return state.res_id;
            }
            var hash = window.location.hash || "";
            var match = hash.match(/(?:^|[&?])id=(\d+)/);
            return match ? parseInt(match[1], 10) : false;
        },

        _openActivityCreateWizard: function (targetType) {
            var self = this;
            var recordId = this._getActivityCreateRecordId();
            if (!recordId) {
                return;
            }
            return this._rpc({
                model: "mail.activity",
                method: "action_cpabooks_convert_to",
                args: [[recordId], targetType],
            }).then(function (action) {
                if (action) {
                    return self.do_action(action);
                }
            });
        },

        _renderActivityCreateDropdown: function () {
            if (this.modelName !== "mail.activity") {
                this._removeActivityCreateDropdown();
                return;
            }
            var shell = document.querySelector(".o_cpabooks_unified_shell.o_cpabooks_unified_level_l7 .o_cpabooks_unified_titles");
            if (!shell) {
                this._removeActivityCreateDropdown();
                return;
            }
            if (document.getElementById(CREATE_ID)) {
                return;
            }
            var wrap = document.createElement("div");
            wrap.id = CREATE_ID;
            wrap.className = "btn-group o_erp_activity_create_dropdown";
            wrap.setAttribute("role", "group");

            var menuItems = CREATE_TARGETS.map(function (item) {
                return (
                    "<a href='#' class='dropdown-item o_erp_activity_create_item' data-target='" +
                    item.target +
                    "'>" +
                    item.label +
                    "</a>"
                );
            }).join("");

            wrap.innerHTML =
                "<button type='button' class='btn btn-secondary dropdown-toggle o_erp_activity_create_toggle' " +
                "data-toggle='dropdown' aria-haspopup='true' aria-expanded='false'>" +
                _t("Create") +
                "</button>" +
                "<div class='dropdown-menu dropdown-menu-left o_erp_activity_create_menu'>" +
                menuItems +
                "</div>";

            shell.appendChild(wrap);

            var self = this;
            wrap.addEventListener("click", function (event) {
                var item = event.target.closest(".o_erp_activity_create_item");
                if (!item) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                self._openActivityCreateWizard(item.getAttribute("data-target"));
            });
        },

        _updateActivityCreateDropdown: function () {
            var self = this;
            window.setTimeout(function () {
                self._removeActivityCreateDropdown();
                self._renderActivityCreateDropdown();
            }, 0);
        },

        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._updateActivityCreateDropdown();
        },

        update: function () {
            var result = this._super.apply(this, arguments);
            this._updateActivityCreateDropdown();
            return result;
        },

        on_detach_callback: function () {
            this._removeActivityCreateDropdown();
            this._super.apply(this, arguments);
        },
    });
});

