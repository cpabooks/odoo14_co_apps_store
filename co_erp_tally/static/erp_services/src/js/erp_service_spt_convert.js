odoo.define("co_erp_tally.erp_services.spt_convert", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var core = require("web.core");
    var _t = core._t;

    var CONVERT_ID = "o_erp_spt_convert_dropdown";
    var CONVERT_TARGETS = [
        {label: _t("L1 SPT Register (Fixed Exp)"), target: "spt_register"},
        {label: _t("L2 SPT Cont. Order (SPO)"), target: "spt_cont_order"},
        {label: _t("L3 SPT Bills"), target: "spt_bill"},
        {label: _t("L4 SPT Payments"), target: "spt_payment"},
    ];

    FormController.include({
        _removeSptConvertDropdown: function () {
            var el = document.getElementById(CONVERT_ID);
            if (el && el.parentNode) {
                el.parentNode.removeChild(el);
            }
            this._restoreSptFormCreateButton();
        },

        _restoreSptFormCreateButton: function () {
            var controlPanel = document.querySelector(".o_control_panel");
            if (!controlPanel) {
                return;
            }
            var createBtn = controlPanel.querySelector(".o_form_button_create");
            if (createBtn) {
                createBtn.style.display = "";
            }
        },

        _getSptConvertRecordId: function () {
            var state = this.renderer && this.renderer.state;
            if (state && state.res_id) {
                return state.res_id;
            }
            var hash = window.location.hash || "";
            var match = hash.match(/(?:^|[&?])id=(\d+)/);
            return match ? parseInt(match[1], 10) : false;
        },

        _openSptConvertWizard: function (targetType) {
            var self = this;
            function runConvert() {
                var recordId = self._getSptConvertRecordId();
                if (!recordId) {
                    return $.when();
                }
                return self._rpc({
                    model: "erp.service.spt",
                    method: "action_cpabooks_spt_convert_to",
                    args: [[recordId], targetType],
                }).then(function (action) {
                    if (action) {
                        return self.do_action(action);
                    }
                });
            }
            if (this.saveRecord && this.canBeSaved && this.canBeSaved()) {
                return this.saveRecord().then(runConvert);
            }
            return runConvert();
        },

        _renderSptConvertDropdown: function () {
            if (this.modelName !== "erp.service.spt") {
                this._removeSptConvertDropdown();
                return;
            }
            var recordId = this._getSptConvertRecordId();
            if (!recordId) {
                this._removeSptConvertDropdown();
                return;
            }
            var controlPanel = document.querySelector(".o_control_panel");
            if (!controlPanel) {
                return;
            }
            var buttons = controlPanel.querySelector(".o_cp_buttons");
            if (!buttons) {
                return;
            }
            this._removeSptConvertDropdown();

            var createBtn = buttons.querySelector(".o_form_button_create");
            if (createBtn) {
                createBtn.style.display = "none";
            }

            var wrap = document.createElement("div");
            wrap.id = CONVERT_ID;
            wrap.className = "btn-group o_erp_spt_convert_dropdown";
            wrap.setAttribute("role", "group");

            var menuItems = CONVERT_TARGETS.map(function (item) {
                return (
                    "<a href='#' class='dropdown-item o_erp_spt_convert_item' data-target='" +
                    item.target +
                    "'>" +
                    item.label +
                    "</a>"
                );
            }).join("");

            wrap.innerHTML =
                "<button type='button' class='btn btn-secondary dropdown-toggle o_erp_spt_convert_toggle' " +
                "data-toggle='dropdown' aria-haspopup='true' aria-expanded='false'>" +
                _t("Convert to") +
                "</button>" +
                "<div class='dropdown-menu dropdown-menu-right o_erp_spt_convert_menu'>" +
                menuItems +
                "</div>";

            if (createBtn && createBtn.parentNode) {
                createBtn.parentNode.insertBefore(wrap, createBtn);
            } else {
                buttons.appendChild(wrap);
            }

            var self = this;
            wrap.addEventListener("click", function (event) {
                var item = event.target.closest(".o_erp_spt_convert_item");
                if (!item) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                self._openSptConvertWizard(item.getAttribute("data-target"));
            });
        },

        _updateSptConvertDropdown: function () {
            var self = this;
            window.setTimeout(function () {
                self._renderSptConvertDropdown();
            }, 0);
        },

        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._updateSptConvertDropdown();
        },

        update: function () {
            var result = this._super.apply(this, arguments);
            this._updateSptConvertDropdown();
            return result;
        },

        on_detach_callback: function () {
            this._removeSptConvertDropdown();
            this._super.apply(this, arguments);
        },
    });
});

