odoo.define("co_erp_tally.activity.activity_dashboard_new", function (require) {
    "use strict";

    var AbstractAction = require("web.AbstractAction");
    var core = require("web.core");

    var ActivityDashboardNew = AbstractAction.extend({
        contentTemplate: "ActivityProjectDashboard",
        xmlDependencies: ["/co_erp_tally/static/activity/src/xml/activity_dashboard_new_view.xml"],
        events: {
            "click .apd_status_filter": "_onStatusFilter",
            "click .apd_page_tab": "_onPageTab",
            "click .apd_card_drill": "_onDrillDown",
            "click .apd_record_open": "_onOpenRecord",
        },

        init: function (parent, action) {
            this._super(parent, action);
            this.dashboardData = null;
            this.filterMode = "active";
            this.activeTab = "overview";
            this.charts = {};
        },

        start: function () {
            this.set("title", "Project Dashboards");
            return this._super.apply(this, arguments).then(this._loadDashboardData.bind(this));
        },

        _loadDashboardData: function () {
            return this._rpc({
                model: "project.project",
                method: "get_activity_dashboard_new_data",
                args: [this.filterMode],
            }).then(function (result) {
                this.dashboardData = result || {};
                this._renderDashboard();
            }.bind(this));
        },

        _renderDashboard: function () {
            if (!this.dashboardData) {
                return;
            }
            this._renderHeader();
            this._renderCards();
            this._renderTables();
            this._renderHierarchy();
            this._renderPageState();
            this._renderCharts();
        },

        _renderHeader: function () {
            var badgeText = this.filterMode === "all" ? "All Records" : (this.filterMode === "inactive" ? "Inactive Records" : "Active Records");
            this.$("#apd_period_badge").text(badgeText);
            this.$("#apd_scope_label").text("Projects: " + (this.dashboardData.summary && this.dashboardData.summary.project_count || 0) + " | Tasks: " + (this.dashboardData.summary && this.dashboardData.summary.task_count || 0) + " | Activities: " + (this.dashboardData.summary && this.dashboardData.summary.activity_count || 0));
            this.$(".apd_status_filter").removeClass("apd_button").addClass("apd_button_secondary");
            this.$(".apd_status_filter[data-mode='" + this.filterMode + "']").removeClass("apd_button_secondary").addClass("apd_button");
            this.$(".apd_page_tab").removeClass("apd_button").addClass("apd_button_secondary");
            this.$(".apd_page_tab[data-tab='" + this.activeTab + "']").removeClass("apd_button_secondary").addClass("apd_button");
        },

        _renderCards: function () {
            var summary = this.dashboardData.summary || {};
            var cards = [
                {key: "projects", label: "Projects", amount: summary.project_count || 0, type: "count"},
                {key: "tasks", label: "Tasks", amount: summary.task_count || 0, type: "count"},
                {key: "activities", label: "Activities", amount: summary.activity_count || 0, type: "count"},
                {key: "forecast", label: "Forecast Hours", amount: summary.forecast_hours || 0, type: "hours"},
                {key: "actual", label: "Actual Hours", amount: summary.actual_hours || 0, type: "hours"},
                {key: "overdue", label: "Overdue", amount: summary.overdue_count || 0, type: "count"},
                {key: "today", label: "Today", amount: summary.today_count || 0, type: "count"},
                {key: "done", label: "Done", amount: summary.done_count || 0, type: "count"}
            ];
            var html = _.map(cards, function (card) {
                return "<article class='apd_card_tile apd_card_tile_" + _.escape(card.key) + "'>" +
                    "<button type='button' class='apd_card_drill' data-drill='" + _.escape(card.key) + "'>" +
                    "<div class='apd_card_label'>" + _.escape(card.label) + "</div>" +
                    "<div class='apd_card_value'>" + _.escape(this._formatCardValue(card.amount, card.type)) + "</div>" +
                    "</button>" +
                    "</article>";
            }, this).join("");
            this.$("#apd_cards_grid").html(html);
        },

        _renderTables: function () {
            this.$("#apd_category_head").html("<tr><th>Category</th><th class='apd_numeric'>Projects</th><th class='apd_numeric'>Tasks</th><th class='apd_numeric'>Activities</th><th class='apd_numeric'>Forecast</th><th class='apd_numeric'>Actual</th></tr>");
            this.$("#apd_category_body").html(_.map(this.dashboardData.charts && this.dashboardData.charts.category_rows || [], function (row) {
                return "<tr><td>" + _.escape(row.name) + "</td><td class='apd_numeric'>" + _.escape(String(row.projects || 0)) + "</td><td class='apd_numeric'>" + _.escape(String(row.tasks || 0)) + "</td><td class='apd_numeric'>" + _.escape(String(row.activities || 0)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.forecast_hours)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.actual_hours)) + "</td></tr>";
            }, this).join("") || "<tr><td colspan='6' class='apd_empty'>No category data.</td></tr>");

            this.$("#apd_daily_head").html("<tr><th>Date</th><th class='apd_numeric'>Activities</th><th class='apd_numeric'>Forecast</th><th class='apd_numeric'>Actual</th></tr>");
            this.$("#apd_daily_body").html(_.map(this.dashboardData.daily_rows || [], function (row) {
                return "<tr><td>" + _.escape(row.date) + "</td><td class='apd_numeric'>" + _.escape(String(row.count || 0)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.forecast_hours)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.actual_hours)) + "</td></tr>";
            }, this).join("") || "<tr><td colspan='4' class='apd_empty'>No daily data.</td></tr>");

            this.$("#apd_task_head").html("<tr><th>Task</th><th>Project</th><th>Scope Group</th><th>Owner</th><th>Stage</th><th class='apd_numeric'>Activities</th><th class='apd_numeric'>Forecast</th><th class='apd_numeric'>Actual</th><th class='apd_numeric'>Variance</th><th>Open</th></tr>");
            this.$("#apd_task_body").html(_.map(this.dashboardData.task_rows || [], function (row) {
                return "<tr><td>" + _.escape(row.name) + "</td><td>" + _.escape(row.project) + "</td><td>" + _.escape(row.scope_group) + "</td><td>" + _.escape(row.user || "") + "</td><td>" + _.escape(row.stage || "") + "</td><td class='apd_numeric'>" + _.escape(String(row.activity_count || 0)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.forecast_hours)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.actual_hours)) + "</td><td class='apd_numeric'>" + _.escape(this._hours(row.variance_hours)) + "</td><td><button type='button' class='apd_record_open' data-model='project.task' data-id='" + _.escape(String(row.id)) + "'>Open</button></td></tr>";
            }, this).join("") || "<tr><td colspan='10' class='apd_empty'>No task data.</td></tr>");
        },

        _renderHierarchy: function () {
            var html = _.map(this.dashboardData.categories || [], function (category) {
                return "<details class='apd_tree_node apd_tree_node_category' open>" +
                    "<summary><span class='apd_tree_title'>" + _.escape(category.name) + "</span><span class='apd_tree_meta'>" + _.escape(String(category.project_count || 0)) + " Projects</span><span class='apd_tree_meta'>" + _.escape(String(category.activity_count || 0)) + " Activities</span></summary>" +
                    "<div class='apd_tree_children'>" + _.map(category.projects || [], function (project) {
                        return "<details class='apd_tree_node apd_tree_node_project'>" +
                            "<summary><span class='apd_tree_title'>" + _.escape(project.name) + "</span><span class='apd_tree_meta'>" + _.escape(String(project.task_count || 0)) + " Tasks</span><span class='apd_tree_meta'>" + _.escape(this._hours(project.forecast_hours)) + " F</span><span class='apd_tree_meta'>" + _.escape(this._hours(project.actual_hours)) + " A</span><button type='button' class='apd_record_open' data-model='project.project' data-id='" + _.escape(String(project.id)) + "'>Open</button></summary>" +
                            "<div class='apd_tree_children'>" + _.map(project.scope_groups || [], function (scopeGroup) {
                                return "<details class='apd_tree_node apd_tree_node_scope'>" +
                                    "<summary><span class='apd_tree_title'>" + _.escape(scopeGroup.name) + "</span><span class='apd_tree_meta'>" + _.escape(String(scopeGroup.task_count || 0)) + " Tasks</span><span class='apd_tree_meta'>" + _.escape(String(scopeGroup.activity_count || 0)) + " Activities</span></summary>" +
                                    "<div class='apd_tree_children'>" + _.map(scopeGroup.tasks || [], function (task) {
                                        return "<div class='apd_tree_leaf'><span class='apd_tree_title'>" + _.escape(task.name) + "</span><span class='apd_tree_meta'>" + _.escape(String(task.activity_count || 0)) + " Activities</span><span class='apd_tree_meta'>" + _.escape(this._hours(task.forecast_hours)) + " F</span><span class='apd_tree_meta'>" + _.escape(this._hours(task.actual_hours)) + " A</span><button type='button' class='apd_record_open' data-model='project.task' data-id='" + _.escape(String(task.id)) + "'>Open</button></div>";
                                    }, this).join("") + "</div></details>";
                            }, this).join("") + "</div></details>";
                    }, this).join("") + "</div></details>";
            }, this).join("");
            this.$("#apd_hierarchy_tree").html(html || "<div class='apd_empty_block'>No hierarchy data.</div>");
        },

        _renderPageState: function () {
            this.$(".apd_page").addClass("apd_hidden");
            this.$("#apd_page_" + this.activeTab).removeClass("apd_hidden");
        },

        _renderCharts: function () {
            this._destroyCharts();
            this._renderChart("daily", "#apd_chart_daily", {
                type: "bar",
                data: {
                    labels: _.pluck(this.dashboardData.charts && this.dashboardData.charts.daily_rows || [], "date"),
                    datasets: [{
                        label: "Forecast",
                        data: _.pluck(this.dashboardData.charts && this.dashboardData.charts.daily_rows || [], "forecast_hours"),
                        backgroundColor: "rgba(53, 95, 116, 0.72)",
                        borderRadius: 8
                    }, {
                        label: "Actual",
                        data: _.pluck(this.dashboardData.charts && this.dashboardData.charts.daily_rows || [], "actual_hours"),
                        backgroundColor: "rgba(196, 138, 47, 0.72)",
                        borderRadius: 8
                    }]
                },
                options: this._getBarOptions()
            });
            this._renderChart("status", "#apd_chart_status", {
                type: "doughnut",
                data: {
                    labels: _.pluck(this.dashboardData.charts && this.dashboardData.charts.status_rows || [], "label"),
                    datasets: [{
                        data: _.pluck(this.dashboardData.charts && this.dashboardData.charts.status_rows || [], "value"),
                        backgroundColor: ["#355f74", "#c48a2f", "#af4736", "#1f6c49", "#8d99a6"],
                        borderWidth: 0
                    }]
                },
                options: {responsive: true, maintainAspectRatio: false, legend: {position: "bottom"}}
            });
            this._renderChart("projects", "#apd_chart_projects", {
                type: "horizontalBar",
                data: {
                    labels: _.map(this.dashboardData.charts && this.dashboardData.charts.project_rows || [], function (row) { return row.name; }),
                    datasets: [{
                        label: "Activities",
                        data: _.pluck(this.dashboardData.charts && this.dashboardData.charts.project_rows || [], "activities"),
                        backgroundColor: "rgba(31, 108, 73, 0.72)"
                    }]
                },
                options: _.extend(this._getHorizontalOptions(), {
                    onClick: function (evt, item) {
                        if (!item.length) {
                            return;
                        }
                        var row = (this.dashboardData.charts && this.dashboardData.charts.project_rows || [])[item[0]._index];
                        if (row && row.id) {
                            this._openForm("project.project", row.id);
                        }
                    }.bind(this)
                })
            });
        },

        _renderChart: function (name, selector, config) {
            var canvas = this.el.querySelector(selector);
            if (!canvas || typeof Chart === "undefined") {
                return;
            }
            this.charts[name] = new Chart(canvas, config);
        },

        _destroyCharts: function () {
            _.each(_.keys(this.charts), function (name) {
                if (this.charts[name]) {
                    this.charts[name].destroy();
                }
            }, this);
            this.charts = {};
        },

        _getBarOptions: function () {
            return {
                responsive: true,
                maintainAspectRatio: false,
                legend: {position: "bottom"},
                scales: {
                    xAxes: [{gridLines: {display: false}}],
                    yAxes: [{ticks: {beginAtZero: true}}]
                }
            };
        },

        _getHorizontalOptions: function () {
            return {
                responsive: true,
                maintainAspectRatio: false,
                legend: {display: false},
                scales: {
                    xAxes: [{ticks: {beginAtZero: true}}],
                    yAxes: [{gridLines: {display: false}}]
                }
            };
        },

        _onStatusFilter: function (ev) {
            ev.preventDefault();
            this.filterMode = $(ev.currentTarget).data("mode");
            this._loadDashboardData();
        },

        _onPageTab: function (ev) {
            ev.preventDefault();
            this.activeTab = $(ev.currentTarget).data("tab");
            this._renderHeader();
            this._renderPageState();
            this._renderCharts();
        },

        _onDrillDown: function (ev) {
            ev.preventDefault();
            var drill = $(ev.currentTarget).data("drill");
            var action = null;
            if (drill === "projects") {
                action = {name: "Projects", model: "project.project", domain: []};
            } else if (drill === "tasks") {
                action = {name: "Tasks", model: "project.task", domain: []};
            } else if (drill === "activities") {
                action = {name: "Activities", model: "mail.activity", domain: []};
            } else if (drill === "overdue") {
                action = {name: "Overdue Activities", model: "mail.activity", domain: [["state", "=", "overdue"]]};
            } else if (drill === "today") {
                action = {name: "Today's Activities", model: "mail.activity", domain: [["state", "=", "today"]]};
            } else if (drill === "done") {
                action = {name: "Done Activities", model: "mail.activity", domain: [["state", "=", "done"]]};
            }
            if (action) {
                this.do_action({
                    type: "ir.actions.act_window",
                    name: action.name,
                    res_model: action.model,
                    domain: action.domain,
                    views: [[false, "tree"], [false, "form"]],
                    view_mode: "tree,form",
                    target: "current"
                });
            }
        },

        _onOpenRecord: function (ev) {
            ev.preventDefault();
            this._openForm($(ev.currentTarget).data("model"), $(ev.currentTarget).data("id"));
        },

        _openForm: function (model, id) {
            if (!model || !id) {
                return;
            }
            this.do_action({
                type: "ir.actions.act_window",
                res_model: model,
                res_id: id,
                views: [[false, "form"]],
                view_mode: "form",
                target: "current"
            });
        },

        _formatCardValue: function (amount, type) {
            if (type === "hours") {
                return this._hours(amount);
            }
            return String(amount || 0);
        },

        _hours: function (value) {
            return Number(value || 0).toFixed(1);
        },

        destroy: function () {
            this._destroyCharts();
            return this._super.apply(this, arguments);
        }
    });

    core.action_registry.add("activity_dashboard_new", ActivityDashboardNew);
    return ActivityDashboardNew;
});
