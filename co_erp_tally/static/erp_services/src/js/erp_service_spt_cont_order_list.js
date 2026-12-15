odoo.define("co_erp_tally.erp_services.spt_cont_order_list", function (require) {
    "use strict";

    var ListController = require("web.ListController");
    var ListRenderer = require("web.ListRenderer");
    var core = require("web.core");
    var _t = core._t;

    ListRenderer.include({
        _renderGroupRow: function (group, groupLevel) {
            var $row = this._super.apply(this, arguments);
            var groupedBy = (this.state && this.state.groupedBy) || [];
            var spec = groupedBy[groupLevel] || "";
            if (spec.indexOf(":month") !== -1) {
                $row.addClass("o_erp_month_group_header");
            }
            return $row;
        },
    });

    var BUTTON_CLASS = "o_erp_spt_cont_order_create";

    ListController.include({
        _isSptContOrderList: function () {
            var ctx = (this.initialState && this.initialState.context) || {};
            return (
                this.modelName === "erp.service.spt.line" &&
                this.viewType === "list" &&
                ctx.cpabooks_spt_cont_order_list
            );
        },

        renderButtons: function ($node) {
            this._super.apply(this, arguments);
            if (!this._isSptContOrderList() || !this.$buttons || !this.$buttons.length) {
                return;
            }
            this.$buttons.find("." + BUTTON_CLASS).remove();
            var $btn = $("<button>", {
                type: "button",
                class: "btn btn-primary " + BUTTON_CLASS,
                text: _t("Create SPO"),
            });
            var self = this;
            $btn.on("click", function (event) {
                event.preventDefault();
                self._rpc({
                    model: "erp.service.spt.line",
                    method: "action_create_spt_cont_order",
                    args: [],
                }).then(function (action) {
                    if (action) {
                        self.do_action(action);
                    }
                });
            });
            this.$buttons.prepend($btn);
            if ($node && !$.contains($node[0], this.$buttons[0])) {
                this.$buttons.appendTo($node);
            }
        },
    });
});

