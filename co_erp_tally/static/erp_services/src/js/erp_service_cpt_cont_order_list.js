odoo.define("co_erp_tally.erp_services.cpt_cont_order_list", function (require) {
    "use strict";

    var ListController = require("web.ListController");
    var core = require("web.core");
    var _t = core._t;

    var CREATE_BUTTON_CLASS = "o_erp_direct_cont_order_create";
    var CM_BUTTON_CLASS = "o_erp_cpt_cont_order_view_cm";

    ListController.include({
        /**
         * @returns {Object}
         */
        _cptListContext: function () {
            var ctx = {};
            if (this.initialState && this.initialState.context) {
                ctx = this.initialState.context;
            }
            // Fallback: action context on controller (some list loads omit initialState.context keys)
            if (this.controlPanelProps && this.controlPanelProps.action && this.controlPanelProps.action.context) {
                var actionCtx = this.controlPanelProps.action.context;
                Object.keys(actionCtx).forEach(function (key) {
                    if (ctx[key] === undefined) {
                        ctx[key] = actionCtx[key];
                    }
                });
            }
            return ctx;
        },

        /**
         * @returns {boolean}
         */
        _isCptContOrderList: function () {
            var ctx = this._cptListContext();
            return (
                this.modelName === "erp.service.contract.line" &&
                this.viewType === "list" &&
                !!ctx.cpabooks_cpt_cont_order_list
            );
        },

        /**
         * @returns {boolean}
         */
        _isCptCmViewActive: function () {
            return !!this._cptListContext().cpabooks_cpt_cm_view;
        },

        /**
         * @override
         */
        renderButtons: function ($node) {
            this._super.apply(this, arguments);
            if (!this._isCptContOrderList() || !this.$buttons || !this.$buttons.length) {
                return;
            }
            this.$buttons.find("." + CREATE_BUTTON_CLASS + ", ." + CM_BUTTON_CLASS).remove();

            var self = this;
            var $createBtn = $("<button/>", {
                type: "button",
                class: "btn btn-primary " + CREATE_BUTTON_CLASS,
            }).text(_t("Create Direct Cont. Order"));
            $createBtn.on("click", function (event) {
                event.preventDefault();
                self._rpc({
                    model: "erp.service.contract.line",
                    method: "action_create_direct_cont_order",
                    args: [],
                }).then(function (action) {
                    if (action) {
                        self.do_action(action);
                    }
                });
            });

            var cmActive = this._isCptCmViewActive();
            var $cmBtn = $("<button/>", {
                type: "button",
                class: "btn btn-secondary ml-1 " + CM_BUTTON_CLASS,
            }).text(cmActive ? _t("Close View") : _t("View CM"));
            $cmBtn.attr(
                "title",
                cmActive
                    ? _t("Back to last / this / next month clubbed view")
                    : _t("Show current month only and expand all scopes")
            );
            $cmBtn.on("click", function (event) {
                event.preventDefault();
                self._rpc({
                    model: "erp.service.contract.line",
                    method: "action_toggle_cpt_cont_order_cm_view",
                    args: [cmActive],
                }).then(function (action) {
                    if (action) {
                        self.do_action(action, {clear_breadcrumbs: false});
                    }
                });
            });

            // Create first, View CM immediately to its right
            this.$buttons.prepend($cmBtn);
            this.$buttons.prepend($createBtn);
            if ($node && $node.length && this.$buttons && this.$buttons.length) {
                if (!$.contains($node[0], this.$buttons[0])) {
                    this.$buttons.appendTo($node);
                }
            }
        },

        /**
         * @override
         */
        update: function (params, options) {
            var self = this;
            options = options || {};
            return this._super.apply(this, arguments).then(function (result) {
                if (
                    self._isCptContOrderList() &&
                    self._isCptCmViewActive() &&
                    !options.cpabooksSkipExpand
                ) {
                    return self._cpabooksExpandAllGroups().then(function () {
                        return result;
                    });
                }
                return result;
            });
        },

        /**
         * Unfold every closed group (and nested scope groups) so CM focus is readable.
         *
         * @private
         * @returns {Promise}
         */
        _cpabooksExpandAllGroups: function () {
            var self = this;
            if (this._cpabooksExpandingGroups || !this.handle) {
                return Promise.resolve();
            }
            var list = this.model.get(this.handle);
            if (!list || !list.groupedBy || !list.groupedBy.length) {
                return Promise.resolve();
            }

            var closedIds = [];
            var collectClosed = function (datapoint) {
                if (!datapoint || !datapoint.data) {
                    return;
                }
                datapoint.data.forEach(function (row) {
                    if (!row || row.type !== "list") {
                        return;
                    }
                    if (row.isOpen === false) {
                        closedIds.push(row.id);
                    } else if (row.groupedBy && row.groupedBy.length) {
                        collectClosed(row);
                    }
                });
            };
            collectClosed(list);
            if (!closedIds.length) {
                return Promise.resolve();
            }

            this._cpabooksExpandingGroups = true;
            return Promise.all(
                closedIds.map(function (groupId) {
                    return self.model.toggleGroup(groupId);
                })
            )
                .then(function () {
                    return self.update({}, {keepSelection: true, reload: false, cpabooksSkipExpand: true});
                })
                .then(function () {
                    self._cpabooksExpandingGroups = false;
                    return self._cpabooksExpandAllGroups();
                })
                .guardedCatch(function () {
                    self._cpabooksExpandingGroups = false;
                });
        },
    });
});

