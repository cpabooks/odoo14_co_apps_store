odoo.define("co_erp_tally.erp_services.cpt_convert", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var core = require("web.core");
    var _t = core._t;

    var CONVERT_ID = "o_erp_cpt_convert_dropdown";
    var CONVERT_TARGETS = [
        {label: _t("L1 CPT Cont. Regi (AMC)"), target: "cpt_register"},
        {label: _t("L2 CPT Cont. Order"), target: "cpt_cont_order"},
        {label: _t("L3 CPT Invoice"), target: "cpt_invoice"},
        {label: _t("L4 CPT Receipt"), target: "cpt_payment"},
    ];

    FormController.include({
        _removeCptConvertDropdown: function () {
            var el = document.getElementById(CONVERT_ID);
            if (el && el.parentNode) {
                el.parentNode.removeChild(el);
            }
            this._restoreCptFormCreateButton();
        },

        _restoreCptFormCreateButton: function () {
            var controlPanel = document.querySelector(".o_control_panel");
            if (!controlPanel) {
                return;
            }
            var createBtn = controlPanel.querySelector(".o_form_button_create");
            if (createBtn) {
                createBtn.style.display = "";
            }
        },

        _getCptConvertRecordId: function () {
            var state = this.renderer && this.renderer.state;
            if (state && state.res_id) {
                return state.res_id;
            }
            var hash = window.location.hash || "";
            var match = hash.match(/(?:^|[&?])id=(\d+)/);
            return match ? parseInt(match[1], 10) : false;
        },

        _openCptConvertWizard: function (targetType) {
            var self = this;
            function runConvert() {
                var recordId = self._getCptConvertRecordId();
                if (!recordId) {
                    return $.when();
                }
                return self._rpc({
                    model: "erp.service.contract",
                    method: "action_cpabooks_cpt_convert_to",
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

        _renderCptConvertDropdown: function () {
            if (this.modelName !== "erp.service.contract") {
                this._removeCptConvertDropdown();
                return;
            }
            var recordId = this._getCptConvertRecordId();
            if (!recordId) {
                this._removeCptConvertDropdown();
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
            this._removeCptConvertDropdown();

            var createBtn = buttons.querySelector(".o_form_button_create");
            if (createBtn) {
                createBtn.style.display = "none";
            }

            var wrap = document.createElement("div");
            wrap.id = CONVERT_ID;
            wrap.className = "btn-group o_erp_cpt_convert_dropdown";
            wrap.setAttribute("role", "group");

            var menuItems = CONVERT_TARGETS.map(function (item) {
                return (
                    "<a href='#' class='dropdown-item o_erp_cpt_convert_item' data-target='" +
                    item.target +
                    "'>" +
                    item.label +
                    "</a>"
                );
            }).join("");

            wrap.innerHTML =
                "<button type='button' class='btn btn-secondary dropdown-toggle o_erp_cpt_convert_toggle' " +
                "data-toggle='dropdown' aria-haspopup='true' aria-expanded='false'>" +
                _t("Convert to") +
                "</button>" +
                "<div class='dropdown-menu dropdown-menu-right o_erp_cpt_convert_menu'>" +
                menuItems +
                "</div>";

            if (createBtn && createBtn.parentNode) {
                createBtn.parentNode.insertBefore(wrap, createBtn);
            } else {
                buttons.appendChild(wrap);
            }

            var self = this;
            wrap.addEventListener("click", function (event) {
                var item = event.target.closest(".o_erp_cpt_convert_item");
                if (!item) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                self._openCptConvertWizard(item.getAttribute("data-target"));
            });
        },

        _updateCptConvertDropdown: function () {
            var self = this;
            window.setTimeout(function () {
                self._renderCptConvertDropdown();
            }, 0);
        },

        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._updateCptConvertDropdown();
        },

        update: function () {
            var result = this._super.apply(this, arguments);
            this._updateCptConvertDropdown();
            return result;
        },

        on_detach_callback: function () {
            this._removeCptConvertDropdown();
            this._super.apply(this, arguments);
        },
    });
});

