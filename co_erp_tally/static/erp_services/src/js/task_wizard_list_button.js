odoo.define("co_erp_tally.erp_services.task_wizard_list_button", function (require) {
    "use strict";

    var ListController = require("web.ListController");
    var ListRenderer = require("web.ListRenderer");
    var KanbanController = require("web.KanbanController");
    var core = require("web.core");
    var _t = core._t;

    var BTN_CLASS = "o_erp_task_wizard_btn";
    var CORRECT_BTN_CLASS = "o_erp_correct_task_name_btn";
    var RESET_TID_BTN_CLASS = "o_erp_reset_monthly_tid_btn";
    var VIEW_BTN_CLASS = "o_erp_task_list_view_btn";
    var TID_VIEW_BTN_CLASS = "o_erp_task_tid_month_view_btn";
    var TID_GROUP_FIELD = "erp_tid_month_group";
    var WIZARD_MODELS = {
        "project.task": 1,
        "project.project": 1,
        "crm.lead": 1,
    };

    var GROUP_VIEW_BTNS = [
        {field: "erp_partners_partner_group_label", label: _t("Partner's Partner")},
        {field: "project_id", label: _t("Project View")},
        {field: "partner_id", label: _t("Customer View")},
        {field: "contract_scope_id", label: _t("Scope View")},
        {field: "stage_id", label: _t("Status")},
        {field: "cpabooks_shell_invoice_frequency", label: _t("Inv. Frequency")},
    ];
    // Remember last Task List group view for this browser tab (clears on new session/login tab).
    // Empty = use action default (Status). Survives Action→Reset Due Date reload.
    var TASK_LIST_GROUP_STORAGE_KEY = "cpabooks_erp_task_list_groupby";

    function saveTaskListGroupPref(pref) {
        try {
            if (!window.sessionStorage) {
                return;
            }
            window.sessionStorage.setItem(TASK_LIST_GROUP_STORAGE_KEY, JSON.stringify(pref || {}));
        } catch (e) { /* ignore */ }
    }

    function loadTaskListGroupPref() {
        try {
            if (!window.sessionStorage) {
                return null;
            }
            var raw = window.sessionStorage.getItem(TASK_LIST_GROUP_STORAGE_KEY);
            if (!raw) {
                return null;
            }
            var parsed = JSON.parse(raw);
            if (!parsed || typeof parsed !== "object") {
                return null;
            }
            return parsed;
        } catch (e) {
            return null;
        }
    }

    function isWizardModel(controller) {
        return !!WIZARD_MODELS[controller.modelName];
    }

    function isInsideForm(controller) {
        var el = controller.el || (controller.$el && controller.$el[0]);
        return !!(el && el.closest && el.closest(".o_form_view"));
    }

    function currentGroupedBy(controller) {
        var groupedBy = [];
        try {
            if (controller.handle && controller.model) {
                var dp = controller.model.get(controller.handle);
                groupedBy = (dp && dp.groupedBy) || [];
            }
        } catch (e) { /* ignore */ }
        if (!groupedBy.length && controller.renderer && controller.renderer.state) {
            groupedBy = controller.renderer.state.groupedBy || [];
        }
        return groupedBy || [];
    }

    function formatTidMonthGroup(value) {
        if (!value || typeof value !== "string") {
            return value;
        }
        var match = value.match(/^(\d{4})-(\d{2})$/);
        if (!match) {
            return value;
        }
        var monthNames = [
            _t("Jan"), _t("Feb"), _t("Mar"), _t("Apr"), _t("May"), _t("Jun"),
            _t("Jul"), _t("Aug"), _t("Sep"), _t("Oct"), _t("Nov"), _t("Dec"),
        ];
        var monthIndex = parseInt(match[2], 10) - 1;
        if (monthIndex < 0 || monthIndex > 11) {
            return value;
        }
        return monthNames[monthIndex] + " " + match[1];
    }

    function taskListGroupDisplayName(group, renderer) {
        var name = group.value === undefined ? _t("Undefined") : group.value;
        if (name === false || name === null) {
            return _t("Undefined");
        }
        var groupedBy = (renderer && renderer.state && renderer.state.groupedBy) || [];
        if (groupedBy.length && group.fields) {
            var fieldName = groupedBy[0].split(":")[0];
            if (fieldName === TID_GROUP_FIELD) {
                return formatTidMonthGroup(String(name));
            }
            var field = group.fields[fieldName];
            if (field && field.type === "selection" && field.selection) {
                var pair = _.find(field.selection, function (item) {
                    return item[0] === name;
                });
                if (pair) {
                    return pair[1];
                }
            }
            if (field && (field.type === "many2one" || field.type === "many2many")) {
                if (group.value && group.value.length === 2) {
                    return group.value[1];
                }
            }
        }
        return String(name);
    }

    ListRenderer.include({
        _renderView: function () {
            if (this.state && this.state.model === "project.task") {
                this._erpTaskListSrCounter = 0;
            }
            return this._super.apply(this, arguments);
        },

        _renderGroupRow: function (group, groupLevel) {
            var $row = this._super.apply(this, arguments);
            if (this.state.model !== "project.task") {
                return $row;
            }
            this._erpTaskListSrCounter = 0;
            var $th = $row.find("th.o_group_name").first();
            if ($th.length) {
                var $arrow = $th.find(".fa").first().detach();
                var $buttons = $th.find(".o_group_buttons").detach();
                var label = taskListGroupDisplayName(group, this) + " (" + group.count + ")";
                $th.empty().append($arrow).append(document.createTextNode(label));
                if ($buttons.length) {
                    $th.append($buttons);
                }
                var colSpan = this.columns.length + (this.hasSelectors ? 1 : 0);
                $th.attr("colspan", colSpan);
            }
            $row.find("th:not(.o_group_name), td").remove();
            $row.addClass("o_erp_task_group_header_row o_erp_task_group_full_row");
            return $row;
        },

        _renderBodyCell: function (record, node, colIndex, options) {
            var $cell = this._super.apply(this, arguments);
            if (this.state.model === "project.task" && node.attrs.name === "task_list_serial") {
                this._erpTaskListSrCounter = (this._erpTaskListSrCounter || 0) + 1;
                $cell.addClass("o_erp_section_sr").empty().text(String(this._erpTaskListSrCounter));
            }
            return $cell;
        },
    });

    function syncViewButtons($buttons, groupedBy) {
        $buttons.each(function () {
            var $btn = $(this);
            var field = $btn.data("groupField");
            if (field === undefined || field === null || field === "") {
                var flat = !groupedBy.length;
                $btn.toggleClass("btn-primary", flat)
                    .toggleClass("btn-secondary", !flat);
                return;
            }
            var active = groupedBy.length === 1 && groupedBy[0] === field;
            $btn.toggleClass("btn-primary", active)
                .toggleClass("btn-secondary", !active);
        });
    }

    function syncTidViewButton($tidBtn, controller) {
        if (!$tidBtn || !$tidBtn.length) {
            return;
        }
        var groupedBy = currentGroupedBy(controller);
        var active = groupedBy.length === 1 && groupedBy[0] === TID_GROUP_FIELD;
        $tidBtn.toggleClass("btn-primary", active)
            .toggleClass("btn-secondary", !active);
    }

    function applyTidMonthView(controller, $viewButtons, $tidBtn) {
        var groupedBy = currentGroupedBy(controller);
        var active = groupedBy.length === 1 && groupedBy[0] === TID_GROUP_FIELD;
        var finish = function () {
            syncViewButtons($viewButtons, currentGroupedBy(controller));
            syncTidViewButton($tidBtn, controller);
        };
        if (active) {
            controller._erpTidMonthFilter = false;
            saveTaskListGroupPref({groupBy: [], tidFilter: false});
            var restoreDomain = controller._erpPrevDomain || [];
            if (controller.update) {
                return controller.update({groupBy: [], domain: restoreDomain}).then(finish);
            }
            var ctx = {};
            if (controller.renderer && controller.renderer.state && controller.renderer.state.context) {
                ctx = _.extend({}, controller.renderer.state.context);
            }
            delete ctx.group_by;
            return controller.do_action({
                type: "ir.actions.act_window",
                name: _t("Tasks"),
                res_model: "project.task",
                views: [[false, "list"], [false, "form"]],
                domain: restoreDomain,
                context: ctx,
                target: "current",
            }).then(finish);
        }
        if (controller.renderer && controller.renderer.state) {
            controller._erpPrevDomain = controller.renderer.state.domain || [];
        }
        return controller._rpc({
            model: "project.task",
            method: "get_task_list_tid_month_domain",
            args: [],
        }).then(function (domain) {
            controller._erpTidMonthFilter = true;
            saveTaskListGroupPref({groupBy: [TID_GROUP_FIELD], tidFilter: true});
            if (controller.update) {
                return controller.update({
                    groupBy: [TID_GROUP_FIELD],
                    domain: domain,
                }).then(finish);
            }
            var ctx = {};
            if (controller.renderer && controller.renderer.state && controller.renderer.state.context) {
                ctx = _.extend({}, controller.renderer.state.context);
            }
            ctx.group_by = TID_GROUP_FIELD;
            return controller.do_action({
                type: "ir.actions.act_window",
                name: _t("Tasks"),
                res_model: "project.task",
                views: [[false, "list"], [false, "form"]],
                domain: domain,
                context: ctx,
                target: "current",
            }).then(finish);
        });
    }

    function forceTaskListGrouping(controller, groupBy, $viewButtons, $tidBtn) {
        var want = groupBy || [];
        var finish = function () {
            syncViewButtons($viewButtons, currentGroupedBy(controller));
            syncTidViewButton($tidBtn, controller);
        };
        if (controller.update) {
            var params = {groupBy: want};
            if (controller._erpTidMonthFilter) {
                controller._erpTidMonthFilter = false;
                params.domain = controller._erpPrevDomain || [];
            }
            return controller.update(params).then(finish);
        }
        return finish();
    }

    function restoreTaskListGroupIfNeeded(controller, $viewButtons, $tidBtn) {
        if (controller._erpTaskListGroupRestored) {
            return;
        }
        controller._erpTaskListGroupRestored = true;
        var saved = loadTaskListGroupPref();
        if (!saved) {
            // First access this session: keep action default; seed storage from current.
            persistCurrentTaskListGroup(controller);
            return;
        }
        var want = _.isArray(saved.groupBy) ? saved.groupBy : [];
        var current = currentGroupedBy(controller);
        if (saved.tidFilter) {
            if (!(current.length === 1 && current[0] === TID_GROUP_FIELD)) {
                return applyTidMonthView(controller, $viewButtons, $tidBtn);
            }
            return;
        }
        if (JSON.stringify(current) === JSON.stringify(want)) {
            return;
        }
        return forceTaskListGrouping(controller, want, $viewButtons, $tidBtn);
    }

    function persistCurrentTaskListGroup(controller) {
        if (!controller || controller.modelName !== "project.task") {
            return;
        }
        var gb = currentGroupedBy(controller) || [];
        var tid = !!(controller._erpTidMonthFilter || (gb.length === 1 && gb[0] === TID_GROUP_FIELD));
        saveTaskListGroupPref({groupBy: gb, tidFilter: tid});
    }

    function applyTaskListGrouping(controller, groupField, $viewButtons, $tidBtn) {
        var groupedBy = currentGroupedBy(controller);
        var nextGroupBy = [];
        var restoreDomain = null;
        if (controller._erpTidMonthFilter && groupField !== TID_GROUP_FIELD) {
            controller._erpTidMonthFilter = false;
            restoreDomain = controller._erpPrevDomain || [];
        }
        if (groupField) {
            if (groupedBy.length === 1 && groupedBy[0] === groupField) {
                nextGroupBy = [];
            } else {
                nextGroupBy = [groupField];
            }
        }
        saveTaskListGroupPref({groupBy: nextGroupBy, tidFilter: false});
        var finish = function () {
            syncViewButtons($viewButtons, currentGroupedBy(controller));
            syncTidViewButton($tidBtn, controller);
        };
        if (controller.update) {
            var params = {groupBy: nextGroupBy};
            if (restoreDomain !== null) {
                params.domain = restoreDomain;
            }
            return controller.update(params).then(finish);
        }
        var domain = controller.renderer && controller.renderer.state
            ? controller.renderer.state.domain
            : [];
        var ctx = {};
        if (controller.renderer && controller.renderer.state && controller.renderer.state.context) {
            ctx = _.extend({}, controller.renderer.state.context);
        }
        if (nextGroupBy.length) {
            ctx.group_by = nextGroupBy[0];
        } else {
            delete ctx.group_by;
        }
        return controller.do_action({
            type: "ir.actions.act_window",
            name: _t("Tasks"),
            res_model: "project.task",
            views: [[false, "list"], [false, "form"]],
            domain: domain,
            context: ctx,
            target: "current",
        }).then(finish);
    }

    function injectTaskWizardButton(controller, createSelector) {
        if (!controller.$buttons || !controller.$buttons.length) {
            return;
        }
        controller.$buttons.find("." + BTN_CLASS).remove();
        controller.$buttons.find("." + CORRECT_BTN_CLASS).remove();
        controller.$buttons.find("." + RESET_TID_BTN_CLASS).remove();
        controller.$buttons.find("." + VIEW_BTN_CLASS).remove();
        controller.$buttons.find("." + TID_VIEW_BTN_CLASS).remove();

        var $btn = $("<button/>", {
            type: "button",
            class: "btn btn-primary " + BTN_CLASS,
            style: "margin-left: 8px;",
        }).text(_t("Task Wizard"));

        $btn.on("click", function (event) {
            event.preventDefault();
            event.stopPropagation();
            var selected = controller.getSelectedIds ? controller.getSelectedIds() : [];
            controller._rpc({
                model: "project.task",
                method: "action_open_task_wizard_from_list",
                args: [selected || []],
            }).then(function (action) {
                if (action) {
                    controller.do_action(action);
                }
            });
        });

        var $create = controller.$buttons.find(createSelector).first();
        if ($create.length) {
            $create.after($btn);
        } else {
            controller.$buttons.prepend($btn);
        }

        if (controller.modelName !== "project.task") {
            return;
        }

        var $correct = $("<button/>", {
            type: "button",
            class: "btn btn-secondary " + CORRECT_BTN_CLASS,
            style: "margin-left: 8px;",
        }).text(_t("Correct Task Name"));

        $correct.on("click", function (event) {
            event.preventDefault();
            event.stopPropagation();
            var selected = controller.getSelectedIds ? controller.getSelectedIds() : [];
            if (!selected || !selected.length) {
                controller.do_action({
                    type: "ir.actions.client",
                    tag: "display_notification",
                    params: {
                        title: _t("Correct Task Name"),
                        message: _t("Please select one or more tasks first."),
                        type: "warning",
                        sticky: false,
                    },
                });
                return;
            }
            controller._rpc({
                model: "project.task",
                method: "action_correct_task_name",
                args: [selected],
            }).then(function (action) {
                if (action) {
                    controller.do_action(action);
                }
            });
        });

        $btn.after($correct);

        var $resetTid = $("<button/>", {
            type: "button",
            class: "btn btn-secondary " + RESET_TID_BTN_CLASS,
            style: "margin-left: 8px;",
        }).text(_t("Reset Monthly TID"));

        $resetTid.on("click", function (event) {
            event.preventDefault();
            event.stopPropagation();
            controller._rpc({
                model: "project.task",
                method: "action_regenerate_all_monthly_task_tid",
                args: [],
            }).then(function (action) {
                if (action) {
                    controller.do_action(action);
                }
            });
        });

        $correct.after($resetTid);

        var $viewButtons = $();
        var $anchor = $resetTid;

        var $tidBtn = $("<button/>", {
            type: "button",
            class: "btn btn-secondary " + TID_VIEW_BTN_CLASS,
            style: "margin-left: 8px;",
        }).text(_t("TID"));
        $tidBtn.on("click", function (event) {
            event.preventDefault();
            event.stopPropagation();
            applyTidMonthView(controller, $viewButtons, $tidBtn);
        });

        GROUP_VIEW_BTNS.forEach(function (cfg) {
            var $viewBtn = $("<button/>", {
                type: "button",
                class: "btn btn-secondary " + VIEW_BTN_CLASS,
                style: "margin-left: 8px;",
            }).text(cfg.label).data("groupField", cfg.field);
            $viewBtn.on("click", function (event) {
                event.preventDefault();
                event.stopPropagation();
                applyTaskListGrouping(controller, cfg.field, $viewButtons, $tidBtn);
            });
            $anchor.after($viewBtn);
            $anchor = $viewBtn;
            $viewButtons = $viewButtons.add($viewBtn);
        });

        $anchor.after($tidBtn);
        $anchor = $tidBtn;

        var $taskView = $("<button/>", {
            type: "button",
            class: "btn btn-secondary " + VIEW_BTN_CLASS,
            style: "margin-left: 8px;",
        }).text(_t("Task View")).data("groupField", "");
        $taskView.on("click", function (event) {
            event.preventDefault();
            event.stopPropagation();
            applyTaskListGrouping(controller, "", $viewButtons, $tidBtn);
        });
        $anchor.after($taskView);
        $viewButtons = $viewButtons.add($taskView);

        syncViewButtons($viewButtons, currentGroupedBy(controller));
        syncTidViewButton($tidBtn, controller);
        restoreTaskListGroupIfNeeded(controller, $viewButtons, $tidBtn);
    }

    function warnSelectTasks(controller, title) {
        controller.do_action({
            type: "ir.actions.client",
            tag: "display_notification",
            params: {
                title: title,
                message: _t("Please select one or more tasks first."),
                type: "warning",
                sticky: false,
            },
        });
    }

    function selectedTaskIds(controller) {
        return controller.getSelectedIds ? (controller.getSelectedIds() || []) : [];
    }

    function runTaskMethod(controller, method, title, needSelection) {
        var selected = selectedTaskIds(controller);
        if (needSelection && !selected.length) {
            warnSelectTasks(controller, title);
            return;
        }
        controller._rpc({
            model: "project.task",
            method: method,
            args: [selected],
        }).then(function (action) {
            if (action) {
                controller.do_action(action);
            }
        });
    }

    function taskListActionItems(controller) {
        var items = [];
        function add(label, callback) {
            items.push({description: label, callback: callback});
        }
        add(_t("Task Wizard"), function () {
            controller._rpc({
                model: "project.task",
                method: "action_open_task_wizard_from_list",
                args: [selectedTaskIds(controller)],
            }).then(function (action) {
                if (action) {
                    controller.do_action(action);
                }
            });
        });
        add(_t("Correct Task Name"), function () {
            runTaskMethod(controller, "action_correct_task_name", _t("Correct Task Name"), true);
        });
        add(_t("Reset Monthly TID"), function () {
            controller._rpc({
                model: "project.task",
                method: "action_regenerate_all_monthly_task_tid",
                args: [],
            }).then(function (action) {
                if (action) {
                    controller.do_action(action);
                }
            });
        });
        GROUP_VIEW_BTNS.forEach(function (cfg) {
            add(cfg.label, function () {
                applyTaskListGrouping(controller, cfg.field, $(), $());
            });
        });
        add(_t("TID"), function () {
            applyTidMonthView(controller, $(), $());
        });
        add(_t("Task View"), function () {
            applyTaskListGrouping(controller, "", $(), $());
        });
        add(_t("Reset TID"), function () {
            runTaskMethod(controller, "action_reset_tid", _t("Reset TID"), false);
        });
        add(_t("Reset Name"), function () {
            runTaskMethod(controller, "action_reset_name", _t("Reset Name"), true);
        });
        add(_t("Change Status To"), function () {
            runTaskMethod(controller, "action_change_status", _t("Change Status To"), true);
        });
        add(_t("Change Scope"), function () {
            runTaskMethod(controller, "action_change_scope", _t("Change Scope"), true);
        });
        add(_t("See Archived"), function () {
            runTaskMethod(controller, "action_see_archived", _t("See Archived"), false);
        });
        return items;
    }

    ListController.include({
        renderButtons: function ($node) {
            this._super.apply(this, arguments);
            if (this.viewType !== "list" || !isWizardModel(this) || isInsideForm(this)) {
                return;
            }
            if (this.modelName === "project.task") {
                restoreTaskListGroupIfNeeded(this, $(), $());
                return;
            }
            injectTaskWizardButton(this, ".o_list_button_add");
        },
        _renderHeaderButtons: function () {
            if (this.modelName === "project.task" && !isInsideForm(this)) {
                if (this.$headerButtons) {
                    this.$headerButtons.remove();
                    this.$headerButtons = null;
                }
                return;
            }
            return this._super.apply(this, arguments);
        },
        _getActionMenuItems: function (state) {
            var menu = this._super.apply(this, arguments);
            if (this.modelName !== "project.task" || this.viewType !== "list" || isInsideForm(this)) {
                return menu;
            }
            if (!menu) {
                menu = {
                    activeIds: this.getSelectedIds(),
                    items: Object.assign({}, this.toolbarActions, {other: []}),
                    context: state.getContext(),
                    domain: state.getDomain(),
                    isDomainSelected: this.isDomainSelected,
                };
            }
            menu.items = menu.items || {};
            menu.items.other = taskListActionItems(this).concat(menu.items.other || []);
            return menu;
        },
        /**
         * Soft-reload Task List after Action (Reset Due Date / Reset Frequency / …).
         * Keep current groupBy + domain — no full client reload / Status rollback.
         */
        do_action: function (action, options) {
            if (this.modelName === "project.task" && !isInsideForm(this) && action) {
                var self = this;
                var softReload = function () {
                    persistCurrentTaskListGroup(self);
                    // Defer so any in-flight group-pager mounts finish before re-render
                    // (avoids pager.el null → addEventListener TypeError).
                    return new Promise(function (resolve) {
                        if (self._cpabooksSoftReloadTimer) {
                            clearTimeout(self._cpabooksSoftReloadTimer);
                        }
                        self._cpabooksSoftReloadTimer = setTimeout(function () {
                            self._cpabooksSoftReloadTimer = null;
                            if (self.isDestroyed && self.isDestroyed()) {
                                resolve();
                                return;
                            }
                            var prom;
                            if (self.reload) {
                                prom = self.reload({keepSelection: true});
                            } else {
                                prom = self.update({}, {reload: true});
                            }
                            Promise.resolve(prom).then(resolve).guardedCatch(resolve);
                        }, 75);
                    });
                };
                if (action.type === "ir.actions.client" && action.tag === "reload") {
                    return softReload();
                }
                if (action.type === "ir.actions.client" && action.tag === "display_notification") {
                    var params = _.extend({}, action.params || {});
                    var next = params.next;
                    if (next && next.type === "ir.actions.client" && next.tag === "reload") {
                        delete params.next;
                        return this._super.call(this, {
                            type: "ir.actions.client",
                            tag: "display_notification",
                            params: params,
                        }, options).then(softReload);
                    }
                }
            }
            return this._super.apply(this, arguments);
        },
        update: function (params, options) {
            var result = this._super.apply(this, arguments);
            if (this.modelName === "project.task" && this.$buttons) {
                var self = this;
                Promise.resolve(result).then(function () {
                    persistCurrentTaskListGroup(self);
                    var $viewButtons = self.$buttons.find("." + VIEW_BTN_CLASS);
                    var $tidBtn = self.$buttons.find("." + TID_VIEW_BTN_CLASS);
                    if ($viewButtons.length) {
                        syncViewButtons($viewButtons, currentGroupedBy(self));
                    }
                    syncTidViewButton($tidBtn, self);
                });
            }
            return result;
        },
    });

    KanbanController.include({
        renderButtons: function ($node) {
            this._super.apply(this, arguments);
            if (this.viewType !== "kanban" || !isWizardModel(this) || isInsideForm(this)) {
                return;
            }
            if (this.modelName === "project.task") {
                return;
            }
            injectTaskWizardButton(this, ".o-kanban-button-new, .o_button_new, .o_list_button_add");
        },
    });
});
