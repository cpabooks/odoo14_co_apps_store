odoo.define("co_erp_tally.erp_services.budget_tab_tools", function (require) {
    "use strict";

    /**
     * ERP Budget form: keep common buttons in the header, move tab-specific
     * tools under the active notebook page.
     */
    var FormRenderer = require("web.FormRenderer");

    var COMMON_BUTTONS = {
        action_toggle_budget_ui_mode: 1,
        action_open_import_wizard: 1,
        action_export_excel: 1,
        action_clear_sample_data: 1,
        action_feed_erp_orders: 1,
        action_load_cpt_tasks: 1,
        action_open_add_task_wizard: 1,
        action_sync_tasks_to_budget: 1,
        action_load_default_gt_sections: 1,
        action_budget_lines_archive: 1,
        action_budget_lines_delete: 1,
        action_budget_lines_hold: 1,
        action_budget_lines_inactive: 1,
        action_open_assign_wizard: 1,
        action_open_status_wizard: 1,
        action_toggle_budget_fold: 1,
        action_toggle_budget_month_span: 1,
        action_budget_group_task: 1,
        action_budget_ungroup: 1,
        action_budget_group_scope: 1,
        action_budget_group_status: 1,
        action_budget_group_client: 1,
        action_budget_group_project: 1,
        action_budget_group_frequency: 1,
        action_budget_group_assignee: 1,
        action_toggle_budget_hide_past: 1,
        action_load_sample_data: 1,
        load_ledgers: 1,
        clean_ledgers: 1,
        action_apply_budget_cy_to_actual_cy: 1,
        action_load_forecast_line: 1,
        action_open_forecast_allocations: 1,
    };

    var PAGE_MAIN = ["budget_income", "budget_expense"];
    var BUTTON_PAGES = {
        action_toggle_budget_lines_view: PAGE_MAIN,
        action_toggle_budget_ui_mode: PAGE_MAIN,
    };
    var GRID_BUTTONS = {
        action_toggle_budget_fold: 1,
        action_toggle_budget_month_span: 1,
        action_budget_month_span_3: 1,
        action_budget_month_span_6: 1,
        action_budget_month_span_12: 1,
        action_budget_group_frequency: 1,
        action_budget_ungroup: 1,
        action_toggle_budget_hide_past: 1,
    };
    var LABEL_TO_PAGE = {
        Income: "budget_income",
        Expenses: "budget_expense",
        "In Progress": "budget_in_progress",
        Dues: "budget_dues",
        "AMC Sch": "budget_amc",
    };

    function btnLabel($btn) {
        return ($btn.text() || "").replace(/\s+/g, " ").trim();
    }

    FormRenderer.include({
        _renderView: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                if (!(self.state && self.state.model === "mis.budget")) {
                    return;
                }
                var place = function () {
                    if (!self.$el) {
                        return;
                    }
                    self.$(".o_notebook")
                        .off("shown.bs.tab.erpBudgetTools")
                        .on("shown.bs.tab.erpBudgetTools", "a[data-toggle=\"tab\"]", function () {
                            self._erpBudgetRelocateTabTools();
                        });
                    self.$el
                        .off("mousedown.erpBudgetTabTools click.erpBudgetTabTools")
                        .on(
                            "mousedown.erpBudgetTabTools click.erpBudgetTabTools",
                            ".cpa_budget_tab_tools button",
                            function () {
                                if (self._storeCurrentMisBudgetState) {
                                    self._storeCurrentMisBudgetState(true);
                                }
                            }
                        );
                    self._erpBudgetRelocateTabTools();
                };
                if (typeof _.defer === "function") {
                    _.defer(place);
                } else {
                    place();
                }
            });
        },

        _erpBudgetGetActivePage: function () {
            if (this._cpaGetActiveNotebookPage) {
                return this._cpaGetActiveNotebookPage() || "budget_income";
            }
            var $a = this.$(".o_notebook .nav-link.active").first();
            var label = ($a.text() || "").replace(/\s+/g, " ").trim();
            return LABEL_TO_PAGE[label] || "budget_income";
        },

        _erpBudgetRelocateTabTools: function () {
            if (!this.$el || !this.state || this.state.model !== "mis.budget") {
                return;
            }
            if (this.$(".cpa_budget_common_tools").length) {
                this._erpBudgetApplyToolVisibility();
                return;
            }
            var $notebook = this.$(".o_notebook").first();
            if (!$notebook.length) {
                return;
            }
            var $tools = this.$(".cpa_budget_tab_tools").first();
            if (!$tools.length) {
                $tools = $('<div class="cpa_budget_tab_tools"/>');
                $notebook.before($tools);
            }
            this.$("header button[name]").each(function () {
                var $btn = $(this);
                if ($btn.hasClass("o_form_button_edit") ||
                    $btn.hasClass("o_form_button_create") ||
                    $btn.hasClass("o_form_button_save") ||
                    $btn.hasClass("o_form_button_cancel")) {
                    return;
                }
                var name = $btn.attr("name") || "";
                if (COMMON_BUTTONS[name]) {
                    return;
                }
                $tools.append($btn);
            });
            this.$(".cpa_budget_keyword_bar button[name]").each(function () {
                $tools.append(this);
            });
            var $pane = this.$(".o_notebook .tab-pane.active");
            if ($pane.length && !$pane.children().first().is($tools)) {
                $pane.prepend($tools);
            }
            this._erpBudgetApplyToolVisibility();
        },

        _erpBudgetApplyToolVisibility: function () {
            var page = this._erpBudgetGetActivePage();
            var data = (this.state && this.state.data) || {};
            var self = this;
            this.$(".cpa_budget_tab_tools button[name], .cpa_budget_common_tools button[name], .cpa_budget_cy_tools button[name]").each(function () {
                var $btn = $(this);
                var name = $btn.attr("name") || "";
                var pages = BUTTON_PAGES[name];
                var related = !pages ||
                    pages.indexOf("*") !== -1 ||
                    pages.indexOf(page) !== -1;
                var isGrid = !!GRID_BUTTONS[name];
                $btn.toggleClass("cpa_btn_for_tab", isGrid && related);
                $btn.toggleClass("cpa_btn_idle", isGrid && !related);
                $btn.toggleClass("cpa_btn_tool", !isGrid);
                var hide = !related;
                if (related) {
                    hide = self._erpBudgetPairShouldHide($btn, name, data);
                }
                $btn.toggleClass("cpa_btn_force_hide", hide);
                $btn.toggleClass("cpa_btn_force_show", !hide);
                $btn.toggleClass("o_invisible_modifier", hide);
            });
        },

        _erpBudgetPairShouldHide: function ($btn, name, data) {
            var label = btnLabel($btn);
            var fold = !!data.budget_fold;
            var hideZero = !!data.budget_hide_past;
            var focus = data.budget_panel_focus || "both";
            var groupBy = data.budget_line_group_by || "frequency";
            if (name === "action_toggle_budget_fold") {
                var $pane = this.$(".o_notebook .tab-pane.active");
                var hasSections = $pane.find(
                    ".cpa_budget_tree tr.o_is_line_section, .cpa_budget_tree tr.cpa_budget_section_row, .cpa_budget_tree tr.o_line_section"
                ).length > 0;
                var clubbed = hasSections || (groupBy && groupBy !== "task" && groupBy !== "none");
                if (!clubbed) {
                    return true;
                }
                var expanded = false;
                $pane.find(".cpa_budget_tree tbody tr.o_data_row").each(function () {
                    var $row = $(this);
                    if ($row.hasClass("o_is_line_section") ||
                            $row.hasClass("cpa_budget_section_row") ||
                            $row.hasClass("o_line_section")) {
                        return;
                    }
                    if ($row.hasClass("cpa_budget_row_hidden") ||
                            $row.hasClass("o_hidden") ||
                            $row.hasClass("cpa_budget_zero_hidden") ||
                            $row.hasClass("cpa_budget_keyword_hidden") ||
                            $row.css("display") === "none") {
                        return;
                    }
                    expanded = true;
                    return false;
                });
                if (!hasSections) {
                    expanded = !fold;
                }
                $btn.text(expanded ? "Collapse" : "Expand");
                $btn.attr("title", expanded
                    ? "Hide tasks; keep group headers (Frequency, Scope, Client, …)"
                    : "Show tasks under clubbed groups (Frequency, Scope, Client, …)");
                return false;
            }
            if (name === "action_toggle_budget_lines_view") {
                return true;
            }
            if (name === "action_toggle_budget_month_span" ||
                    (name && name.indexOf("action_budget_month_span_") === 0)) {
                return true;
            }
            if (name === "action_reset_budget_period") {
                return true;
            }
            if (name === "action_toggle_budget_hide_past") {
                if (label === "Hide Zero") {
                    return !!hideZero;
                }
                if (label === "Show All") {
                    return !hideZero;
                }
            }
            if (name === "action_budget_focus_income") {
                return focus === "income";
            }
            if (name === "action_budget_focus_expense") {
                return focus === "expense";
            }
            if (name === "action_budget_focus_both") {
                return focus === "both";
            }
            var groupLabels = {
                task: "Task",
                scope: "Scope",
                status: "Status",
                client: "Client",
                project: "Project",
                frequency: "Frequency",
                assignee: "Assigned",
            };
            if (name.indexOf("action_budget_group_") === 0) {
                var mode = name.replace("action_budget_group_", "");
                $btn.removeClass("cpa_btn_active cpa_btn_for_tab").addClass("cpa_btn_idle");
                return groupBy === mode;
            }
            if (name === "action_budget_ungroup") {
                var key = "";
                _.each(groupLabels, function (word, mode) {
                    if (label.indexOf(word) !== -1) {
                        key = mode;
                    }
                });
                var activeGroup = groupBy === key;
                $btn.toggleClass("cpa_btn_active", activeGroup);
                $btn.toggleClass("cpa_btn_for_tab", activeGroup);
                $btn.toggleClass("cpa_btn_idle", !activeGroup);
                $btn.toggleClass("cpa_btn_tool", false);
                return !activeGroup;
            }
            return false;
        },
    });
});

