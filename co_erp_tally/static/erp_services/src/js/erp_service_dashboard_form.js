odoo.define("co_erp_tally.erp_services.dashboard_form", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var FormRenderer = require("web.FormRenderer");
    var framework = require("web.framework");

    var STORAGE_KEY = "cpabooks_erp_my_dashboard_section_order_v1";
    var NAV_STORAGE_KEY = "cpabooks_erp_my_dashboard_nav_v1";
    var STEP_KEY = "cpabooks_erp_dashboard_step_v1";
    var PAGE_STORAGE_KEY = "cpabooks_erp_my_dashboard_page_v1";
    var PAGE_LABELS = {
        erp_dashboard_my_registrations: "VT Regi",
        erp_dashboard_ct_regi: "CT Regi",
        erp_dashboard_amendment: "Amendment",
        erp_dashboard_dereg: "De-Registration",
        erp_dashboard_ct_filing: "CT Filing",
        erp_dashboard_my_activities: "My Pipeline",
        erp_dashboard_my_dt: "DT",
        erp_dashboard_my_task: "Task",
        erp_dashboard_projects: "Projects",
        erp_dashboard_vtf: "VTF",
        erp_dashboard_to_check: "To Check",
        erp_dashboard_to_approve: "To Approve",
    };

    // VTF list view (read only): Last / Next Action as the first 4 words + "…", full text on hover
    function erpVtfShortText(field) {
        var span = field && field.nextElementSibling;
        var words;
        if (!span || !span.classList.contains("o_vtf_short")) {
            return;
        }
        words = (field.value || "").split(/\s+/).filter(function (w) { return w; });
        span.textContent = words.slice(0, 4).join(" ") + (words.length > 4 ? " …" : "");
        span.title = field.value || "";
    }

    function erpWriteDashboardStep(step) {
        var data;
        var raw;
        if (!step || !step.label) {
            return;
        }
        try {
            sessionStorage.setItem(STEP_KEY, JSON.stringify(step));
            raw = localStorage.getItem(NAV_STORAGE_KEY);
            data = raw ? JSON.parse(raw) : {};
            if (!data || typeof data !== "object") {
                data = {};
            }
            data.page = step.page;
            if (step.vtf_mode) {
                data.vtf_mode = step.vtf_mode;
            }
            localStorage.setItem(NAV_STORAGE_KEY, JSON.stringify(data));
        } catch (e) {
            /* private mode */
        }
    }

    function erpCaptureDashboardStep(root) {
        var active;
        var item;
        var page;
        var label;
        var listOn;
        var step;
        if (!root) {
            return null;
        }
        active = root.querySelector(".o_notebook .nav-tabs > .nav-item > .nav-link.active");
        if (!active) {
            return null;
        }
        item = active.closest(".nav-item");
        page = (item && item.getAttribute("name")) || "";
        label = (active.textContent || "").replace(/\s+/g, " ").trim();
        if (PAGE_LABELS[page]) {
            label = PAGE_LABELS[page];
        }
        if (!page) {
            page = label;
        }
        if (page === "erp_dashboard_vtf" || label === "VTF") {
            page = "erp_dashboard_vtf";
            label = "VTF";
        }
        listOn = root.querySelector('input[id^="o_vtf_list_"]');
        step = {
            page: page,
            label: label,
            vtf_mode: page === "erp_dashboard_vtf" && listOn && listOn.checked ? "list" : "",
        };
        erpWriteDashboardStep(step);
        return step;
    }

    function erpPaintDashboardStepCrumb() {
        var raw;
        var step;
        var crumb;
        var items;
        var active;
        var titles = [];
        var i;
        var hasDash = false;
        var dashItem = null;
        var li;
        var link;
        try {
            raw = sessionStorage.getItem(STEP_KEY);
        } catch (e) {
            return;
        }
        if (!raw) {
            return;
        }
        try {
            step = JSON.parse(raw);
        } catch (e) {
            return;
        }
        if (!step || !step.label) {
            return;
        }
        crumb = document.querySelector(".o_control_panel .breadcrumb");
        if (!crumb || crumb.querySelector(".o_erp_dash_step")) {
            return;
        }
        items = crumb.querySelectorAll(":scope > li.breadcrumb-item");
        if (items.length < 2) {
            return;
        }
        active = items[items.length - 1];
        if (!active.classList.contains("active")) {
            return;
        }
        for (i = 0; i < items.length - 1; i++) {
            titles.push((items[i].textContent || "").replace(/\s+/g, " ").trim());
            if (/activity dashboard/i.test(titles[i])) {
                hasDash = true;
                dashItem = items[i];
            }
        }
        if (!hasDash || !dashItem || titles.indexOf(step.label) !== -1) {
            return;
        }
        dashItem.classList.remove("o_back_button");
        li = document.createElement("li");
        li.className = "breadcrumb-item o_back_button o_erp_dash_step";
        link = document.createElement("a");
        link.href = "#";
        link.textContent = step.label;
        li.appendChild(link);
        li.addEventListener("click", function (ev) {
            var dashLink;
            ev.preventDefault();
            ev.stopPropagation();
            erpWriteDashboardStep(step);
            dashLink = dashItem.querySelector("a");
            if (dashLink) {
                dashLink.click();
            }
        });
        crumb.insertBefore(li, dashItem.nextSibling || active);
    }

    FormRenderer.include({
        /**
         * Odoo 14 does not put the <page name="..."> on the rendered nav item / tab pane,
         * so the name based restore below never matched anything. Stamp it here (dashboard only).
         */
        _renderTabHeader: function (page) {
            var $header = this._super.apply(this, arguments);
            if (this.state && this.state.model === "erp.service.dashboard" && page.attrs.name) {
                $header.attr("name", page.attrs.name);
            }
            return $header;
        },

        _renderTabPage: function (page) {
            var $page = this._super.apply(this, arguments);
            if (this.state && this.state.model === "erp.service.dashboard" && page.attrs.name) {
                $page.attr("data-erp-page", page.attrs.name);
            }
            return $page;
        },

        _renderView: function () {
            var self = this;
            return Promise.resolve(this._super.apply(this, arguments)).then(function () {
                self._erpFitPaymentNotebookTab();
                self._erpInitMyDashboardSectionDnD();
                self._erpDashUserBarSetup();
                self._erpBindDashboardRecordLinks();
                self._erpBindDashboardNotebook();
                // A fresh render always has the first tab active: restore the last used tab.
                self._erpRestoreDashboardNotebook(self._erpReadDashPage());
                self._erpRestoreVtfView(self._erpVtfView);
                self._erpSyncVtfEditFields();
                self._erpSyncToApproveFields();
            });
        },

        getLocalState: function () {
            var state = this._super.apply(this, arguments) || {};
            if (this.el && this.el.classList.contains("o_erp_my_activity_dashboard_form")) {
                state.erpDashPage = this._erpCurrentDashPage();
                this._erpWriteDashPage(state.erpDashPage);
                state.erpVtfView = this._erpCurrentVtfView();
                this._erpVtfView = state.erpVtfView;
            }
            return state;
        },

        setLocalState: function (state) {
            this._super.apply(this, arguments);
            this._erpRestoreDashboardNotebook(state && state.erpDashPage);
            this._erpRestoreVtfView(state && state.erpVtfView);
        },

        /** VTF List view / Calendar view radio: keep the user's choice across EDIT / SAVE / DISCARD. */
        _erpCurrentVtfView: function () {
            var checked = this.el && this.el.querySelector('.o_vtf_board > input[type="radio"]:checked');
            if (!checked) {
                return "";
            }
            return checked.id.indexOf("o_vtf_list_") === 0 ? "list" : "weekly";
        },

        _erpRestoreVtfView: function (view) {
            var radio;
            if (!this.el || !view) {
                return;
            }
            radio = this.el.querySelector('.o_vtf_board > input[id^="o_vtf_' + view + '_"]');
            if (radio) {
                radio.checked = true;
            }
        },

        _erpCurrentDashPage: function () {
            var active;
            var item;
            if (!this.el) {
                return "";
            }
            active = this.el.querySelector(".o_erp_dashboard_notebook_wrap .nav-tabs > .nav-item > .nav-link.active");
            item = active && active.closest(".nav-item");
            if (!item || item.classList.contains("o_erp_dashboard_payment_item")) {
                return "";
            }
            return (item.getAttribute("name") || "").trim();
        },

        _erpWriteDashPage: function (page) {
            if (!page) {
                return;
            }
            try {
                localStorage.setItem(PAGE_STORAGE_KEY, page);
            } catch (e) {
                /* private mode */
            }
        },

        _erpReadDashPage: function () {
            try {
                return localStorage.getItem(PAGE_STORAGE_KEY) || "";
            } catch (e) {
                return "";
            }
        },

        _erpDashboardRealNavs: function () {
            var navs;
            var out = [];
            if (!this.el) {
                return out;
            }
            navs = this.el.querySelectorAll(".o_erp_dashboard_notebook_wrap .o_notebook_headers .nav-item");
            Array.prototype.forEach.call(navs, function (nav) {
                if (!nav.classList.contains("o_erp_dashboard_payment_item")) {
                    out.push(nav);
                }
            });
            return out;
        },

        _erpRestoreDashboardNotebook: function (pageName) {
            var page = pageName || this._erpCurrentDashPage() || this._erpReadDashPage();
            var realNavs;
            var pages;
            var target = -1;
            var targetPane = null;
            var href;
            var i;
            var link;
            if (!this.el || !page) {
                return;
            }
            realNavs = this._erpDashboardRealNavs();
            pages = this.el.querySelectorAll(".o_erp_dashboard_notebook_wrap .o_notebook > .tab-content > .tab-pane");
            for (i = 0; i < realNavs.length; i++) {
                if ((realNavs[i].getAttribute("name") || "") === page) {
                    target = i;
                    break;
                }
            }
            if (target < 0) {
                return;
            }
            link = realNavs[target].querySelector(".nav-link");
            href = (link && link.getAttribute("href")) || "";
            Array.prototype.forEach.call(pages, function (pane) {
                if (("#" + pane.id) === href || pane.getAttribute("data-erp-page") === page) {
                    targetPane = pane;
                }
            });
            if (!targetPane) {
                return;
            }
            for (i = 0; i < realNavs.length; i++) {
                link = realNavs[i].querySelector(".nav-link");
                if (link) {
                    link.classList.toggle("active", i === target);
                }
                realNavs[i].classList.toggle("active", i === target);
            }
            Array.prototype.forEach.call(pages, function (pane) {
                var on = pane === targetPane;
                pane.classList.toggle("active", on);
                pane.classList.toggle("show", on);
            });
            this._erpWriteDashPage(page);
        },

        _erpBindDashboardNotebook: function () {
            var self = this;
            if (!this.el || this.el.dataset.erpDashNotebook === "1") {
                return;
            }
            this.el.dataset.erpDashNotebook = "1";
            this.el.addEventListener("click", function (ev) {
                var link = ev.target.closest(".o_erp_dashboard_notebook_wrap .nav-tabs .nav-link");
                var item;
                var page;
                if (!link || !self.el.contains(link)) {
                    return;
                }
                item = link.closest(".nav-item");
                if (!item || item.classList.contains("o_erp_dashboard_payment_item")) {
                    return;
                }
                page = (item.getAttribute("name") || "").trim();
                if (!page) {
                    return;
                }
                self._erpWriteDashPage(page);
                window.setTimeout(function () {
                    self._erpRestoreDashboardNotebook(page);
                    erpCaptureDashboardStep(self.el);
                }, 0);
            });
        },

        _erpSyncVtfEditFields: function () {
            var pending = window.__erpVtfPending || {};
            var editable;
            if (!this.el) {
                return;
            }
            editable = this.mode === "edit";
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_vtf_field"), function (field) {
                var taskId = parseInt(field.getAttribute("data-task-id") || "0", 10);
                var fieldName = field.getAttribute("data-field") || "";
                var key = taskId + ":" + fieldName;
                field.disabled = !editable;
                if (field._erpSaved === undefined) {
                    field._erpSaved = field.value;
                }
                if (pending[key] !== undefined) {
                    field.value = pending[key];
                }
            });
        },

        _erpCollectVtfPendingFromDom: function () {
            var pending = window.__erpVtfPending || {};
            var fields = this.el ? this.el.querySelectorAll(".o_vtf_field") : [];
            window.__erpVtfPending = pending;
            Array.prototype.forEach.call(fields, function (field) {
                var taskId = parseInt(field.getAttribute("data-task-id") || "0", 10);
                var fieldName = field.getAttribute("data-field") || "";
                var value = field.value;
                var key;
                if (!taskId || !fieldName) {
                    return;
                }
                if (field._erpSaved === undefined) {
                    field._erpSaved = value;
                }
                if (field._erpSaved === value) {
                    return;
                }
                pending[taskId + ":" + fieldName] = value;
            });
            return pending;
        },

        _erpFlushVtfFields: function () {
            var self = this;
            var fields = this.el ? this.el.querySelectorAll(".o_vtf_field") : [];
            var pending = this._erpCollectVtfPendingFromDom();
            var jobs = [];
            Object.keys(pending).forEach(function (key) {
                var parts = key.split(":");
                var taskId = parseInt(parts[0] || "0", 10);
                var fieldName = parts.slice(1).join(":");
                var value = pending[key];
                if (!taskId || !fieldName) {
                    return;
                }
                jobs.push(self._rpc({
                    route: "/erp_services/planning/task/update",
                    params: {
                        task_id: taskId,
                        field_name: fieldName,
                        value: value,
                    },
                }).then(function (res) {
                    if (!res || !res.ok) {
                        return false;
                    }
                    self._erpPaintVtfField(taskId, fieldName, value, res);
                    return true;
                }, function () {
                    return false;
                }));
            });
            if (!jobs.length) {
                return Promise.resolve({ok: true, count: 0});
            }
            return Promise.all(jobs).then(function (results) {
                var index;
                for (index = 0; index < results.length; index++) {
                    if (!results[index]) {
                        return {ok: false, count: 0};
                    }
                }
                return {ok: true, count: results.length};
            });
        },

        _erpPaintVtfField: function (taskId, fieldName, value, res) {
            var isDone;
            if (!this.el || !taskId || !fieldName) {
                return;
            }
            isDone = !!(res && res.is_done) || value === "done";
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_vtf_field"), function (field) {
                var fid = parseInt(field.getAttribute("data-task-id") || "0", 10);
                var fname = field.getAttribute("data-field") || "";
                var row;
                var cell;
                var link;
                var old;
                if (fid !== taskId || fname !== fieldName) {
                    return;
                }
                field.value = value;
                field._erpSaved = value;
                if (fieldName !== "erp_task_status") {
                    erpVtfShortText(field);
                    return;
                }
                row = field.closest("tr.o_vtf_list_row");
                if (!row) {
                    return;
                }
                (row.className.match(/o_vtf_st_\S+/g) || []).forEach(function (cls) {
                    row.classList.remove(cls);
                });
                row.classList.add("o_vtf_st_" + ((res && res.status) || value || "todo"));
                row.setAttribute("data-done", isDone ? "1" : "0");
                row.classList.toggle("o_vtf_row_done", isDone);
                cell = row.querySelector(".o_vtf_status_cell");
                if (cell) {
                    old = (cell.className.match(/o_vtf_status_\S+/g) || []);
                    old.forEach(function (cls) {
                        cell.classList.remove(cls);
                    });
                    cell.classList.add("o_vtf_status_" + ((res && res.status) || value || "todo"));
                }
                link = row.querySelector("a.o_vtf_task");
                if (link) {
                    link.classList.toggle("o_vtf_done", isDone);
                    link.classList.toggle(
                        "o_vtf_in_progress",
                        !isDone && ((res && res.status) || value) === "in_progress"
                    );
                }
            });
        },

        /**
         * To Approve Status column (manual save): enabled only in EDIT mode,
         * changes wait in window.__erpApprovePending until SAVE.
         */
        _erpSyncToApproveFields: function () {
            var pending = window.__erpApprovePending || {};
            var editable;
            if (!this.el) {
                return;
            }
            editable = this.mode === "edit";
            if (!editable) {
                pending = {};
            }
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_erp_to_approve_status"), function (select) {
                var key = select.getAttribute("data-key") || "";
                var saved = select.getAttribute("data-saved") || "";
                var row = select.closest("tr");
                select.disabled = !editable;
                select.title = editable ? "Change Status, then press SAVE" : "Click EDIT, change Status, then SAVE";
                select.value = pending[key] !== undefined ? pending[key] : saved;
                if (row) {
                    row.classList.toggle("o_erp_to_approve_changed", select.value !== saved);
                }
            });
        },

        _erpFlushToApproveStatus: function () {
            var pending = window.__erpApprovePending || {};
            var changes = Object.keys(pending).map(function (key) {
                return {key: key, status: pending[key]};
            });
            if (!changes.length) {
                return Promise.resolve({ok: true, count: 0});
            }
            return this._rpc({
                route: "/erp_services/dashboard/to_approve/set_status",
                params: {changes: changes},
            }).then(function (res) {
                window.__erpApprovePending = {};
                if (!res || res.ok === false) {
                    return {ok: false, count: (res && res.count) || 0, message: res && res.message};
                }
                return {ok: true, count: res.count || changes.length};
            }, function () {
                window.__erpApprovePending = {};
                return {ok: false, count: 0};
            });
        },

        _erpRestoreToApproveFields: function () {
            window.__erpApprovePending = {};
            if (!this.el) {
                return;
            }
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_erp_to_approve_status"), function (select) {
                var row = select.closest("tr");
                select.value = select.getAttribute("data-saved") || "";
                if (row) {
                    row.classList.remove("o_erp_to_approve_changed");
                }
            });
        },

        _erpRestoreVtfFields: function () {
            window.__erpVtfPending = {};
            if (!this.el) {
                return;
            }
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_vtf_field"), function (field) {
                if (field._erpSaved !== undefined) {
                    field.value = field._erpSaved;
                    erpVtfShortText(field);
                }
            });
        },

        _erpFitPaymentNotebookTab: function () {
            if (!this.el || !this.el.classList.contains("o_erp_my_activity_dashboard_form")) {
                return;
            }
            var button = this.el.querySelector("button.o_erp_dashboard_payment_tab");
            var tabs = this.el.querySelector(".o_erp_dashboard_notebook_wrap .nav-tabs");
            if (!button || !tabs) {
                return;
            }
            var item = button.closest("li.o_erp_dashboard_payment_item");
            if (!item) {
                item = document.createElement("li");
                item.className = "nav-item o_erp_dashboard_payment_item";
                button.classList.add("nav-link");
                item.appendChild(button);
            }
            // Payment tab sits last (after To Approve)
            if (tabs.lastElementChild !== item) {
                tabs.appendChild(item);
            }
        },

        _erpBindDashboardRecordLinks: function () {
            var self = this;
            if (!this.el || this.el.dataset.erpDashLinks === "1") {
                return;
            }
            if (
                !this.el.classList.contains("o_erp_my_activity_dashboard_form") &&
                !this.el.querySelector(".o_erp_dashboard_user_bar, .o_erp_my_task_box")
            ) {
                return;
            }
            this.el.dataset.erpDashLinks = "1";
            this.el.addEventListener("click", function (ev) {
                var link = ev.target.closest("a");
                if (!link || !self.el.contains(link)) {
                    return;
                }
                var href = link.getAttribute("href") || "";
                var model = (href.match(/[?&#]model=([^&#]+)/) || [])[1];
                var recordId = parseInt((href.match(/[?&#]id=(\d+)/) || [])[1] || "0", 10);
                if (!model || !recordId || href.indexOf("/web") === -1) {
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
                erpCaptureDashboardStep(self.el);
                self.trigger_up("do_action", {
                    action: {
                        type: "ir.actions.act_window",
                        name: (link.textContent || "").trim(),
                        res_model: decodeURIComponent(model),
                        res_id: recordId,
                        views: [[false, "form"]],
                        view_mode: "form",
                        target: "current",
                    },
                });
            }, true);
        },

        /**
         * The server renders the bar as .o_erp_dashboard_user_bar / .o_erp_dashboard_user_select.
         * They are renamed here so stale browser-cached copies of this file (also loaded as a plain
         * script by webclient_bootstrap) cannot find them, move them, or bind an instant reload.
         */
        _erpDashUserBarSetup: function () {
            var self = this;
            if (!this.el) {
                return;
            }
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_erp_dashboard_user_bar"), function (node) {
                node.classList.remove("o_erp_dashboard_user_bar");
                node.classList.add("o_erp_dash_user_bar");
            });
            Array.prototype.forEach.call(this.el.querySelectorAll(".o_erp_dashboard_user_select"), function (node) {
                node.classList.remove("o_erp_dashboard_user_select");
                node.classList.add("o_erp_dash_user_select");
            });
            var action = this.el.closest(".o_action");
            if (action) {
                Array.prototype.forEach.call(action.querySelectorAll(".o_cp_top_right .o_erp_dashboard_user_bar, .o_cp_top_right .o_erp_dash_user_bar"), function (old) {
                    old.remove();
                });
            }
            var select = this.el.querySelector(".o_erp_dash_user_select");
            if (!select) {
                return;
            }
            var bar = select.closest(".o_erp_dash_user_bar");
            var chipsHost = bar && bar.querySelector(".o_erp_dash_chips");
            var onlyMe = bar && bar.querySelector(".o_erp_dash_only_me");
            var editable = this.mode === "edit";
            if (!editable) {
                this._erpDashUserPending = null;
            }
            select.disabled = !editable;
            if (onlyMe) {
                onlyMe.disabled = !editable;
            }
            if (bar) {
                bar.classList.toggle("o_erp_dash_user_bar_locked", !editable);
                bar.classList.toggle("o_erp_dash_user_bar_editing", editable);
                bar.title = editable ? "" : "Click EDIT to change user";
            }
            if (select.dataset.erpDashUserBound === "1") {
                return;
            }
            select.dataset.erpDashUserBound = "1";
            var dashboardId = parseInt(select.getAttribute("data-dashboard-id") || "0", 10);
            var me = parseInt((bar && bar.getAttribute("data-me")) || "0", 10);
            var names = {};
            Array.prototype.forEach.call(select.options, function (opt) {
                names[opt.value] = opt.textContent;
            });
            // Several users (or All) are kept: SAVE stores the choice for the next open (Abdus 2026-12-04).
            var current = function () {
                var all = chipsHost && chipsHost.querySelector('[data-user-id="all"]');
                if (all) {
                    return "all";
                }
                return Array.prototype.map.call(chipsHost ? chipsHost.querySelectorAll(".o_erp_dash_chip") : [], function (chip) {
                    return parseInt(chip.getAttribute("data-user-id") || "0", 10);
                }).filter(function (id) { return id; });
            };
            var render = function (value) {
                if (!chipsHost) {
                    return;
                }
                chipsHost.innerHTML = "";
                if (value === "all") {
                    var allChip = document.createElement("span");
                    allChip.className = "o_erp_dash_chip o_erp_dash_chip_all";
                    allChip.setAttribute("data-user-id", "all");
                    allChip.textContent = "All users";
                    chipsHost.appendChild(allChip);
                    return;
                }
                value.forEach(function (id) {
                    var chip = document.createElement("span");
                    chip.className = "o_erp_dash_chip";
                    chip.setAttribute("data-user-id", String(id));
                    chip.textContent = names[String(id)] || ("User " + id);
                    var x = document.createElement("b");
                    x.className = "o_erp_dash_chip_x";
                    x.title = "Remove";
                    x.textContent = "×";
                    chip.appendChild(x);
                    chipsHost.appendChild(chip);
                });
            };
            var setPending = function (value) {
                if (!dashboardId) {
                    return;
                }
                if (value === "all") {
                    self._erpDashUserPending = {dashboard_id: dashboardId, scope: "all", user_ids: []};
                } else {
                    self._erpDashUserPending = {dashboard_id: dashboardId, scope: "selected", user_ids: value};
                }
                render(value);
            };
            select.addEventListener("change", function () {
                if (self.mode !== "edit" || !select.value) {
                    return;
                }
                var value = current();
                if (select.value === "all") {
                    setPending("all");
                } else {
                    var id = parseInt(select.value, 10);
                    if (value === "all") {
                        value = [];
                    }
                    if (value.indexOf(id) === -1) {
                        value.push(id);
                    }
                    setPending(value);
                }
                select.value = "";
            });
            if (chipsHost) {
                chipsHost.addEventListener("click", function (ev) {
                    var x = ev.target.closest(".o_erp_dash_chip_x");
                    if (!x || self.mode !== "edit") {
                        return;
                    }
                    ev.preventDefault();
                    ev.stopPropagation();
                    var id = parseInt(x.parentNode.getAttribute("data-user-id") || "0", 10);
                    var value = current();
                    if (value === "all") {
                        value = [];
                    }
                    value = value.filter(function (v) { return v !== id; });
                    setPending(value.length ? value : [me]);
                });
            }
            if (onlyMe) {
                onlyMe.addEventListener("click", function (ev) {
                    ev.preventDefault();
                    if (self.mode !== "edit") {
                        return;
                    }
                    setPending([me]);
                });
            }
        },

        _erpInitMyDashboardSectionDnD: function () {
            var host = this.el && this.el.querySelector(".o_erp_dashboard_sections_host");
            if (!host || host.dataset.erpDndBound === "1") {
                return;
            }
            host.dataset.erpDndBound = "1";

            var sections = Array.prototype.slice.call(host.querySelectorAll(".o_erp_dashboard_section"));
            var order = this._erpReadDashboardSectionOrder();
            if (order && order.length) {
                var map = {};
                sections.forEach(function (sec) {
                    map[sec.getAttribute("data-section-key")] = sec;
                });
                order.forEach(function (key) {
                    if (map[key]) {
                        host.appendChild(map[key]);
                    }
                });
            }

            var dragKey = null;
            host.addEventListener("dragstart", function (ev) {
                var handle = ev.target.closest(".o_erp_dashboard_section_drag");
                if (!handle) {
                    return;
                }
                var section = handle.closest(".o_erp_dashboard_section");
                if (!section || !host.contains(section)) {
                    return;
                }
                dragKey = section.getAttribute("data-section-key");
                ev.dataTransfer.effectAllowed = "move";
                try {
                    ev.dataTransfer.setData("text/plain", dragKey || "");
                } catch (e) {
                    /* ignore */
                }
                section.classList.add("o_erp_dashboard_section_dragging");
            });

            host.addEventListener("dragend", function (ev) {
                var section = ev.target.closest(".o_erp_dashboard_section");
                if (section) {
                    section.classList.remove("o_erp_dashboard_section_dragging");
                }
                dragKey = null;
            });

            host.addEventListener("dragover", function (ev) {
                if (!host.contains(ev.target)) {
                    return;
                }
                var types = ev.dataTransfer.types || [];
                var ok =
                    (types.contains && types.contains("text/plain")) ||
                    (typeof types.indexOf === "function" && types.indexOf("text/plain") >= 0);
                if (!ok) {
                    return;
                }
                ev.preventDefault();
                ev.dataTransfer.dropEffect = "move";
            });

            host.addEventListener("drop", function (ev) {
                var dropSec = ev.target.closest(".o_erp_dashboard_section");
                var key = dragKey;
                try {
                    key = key || ev.dataTransfer.getData("text/plain");
                } catch (e) {
                    /* ignore */
                }
                if (!dropSec || !host.contains(dropSec) || !key) {
                    return;
                }
                ev.preventDefault();
                var dragSec = host.querySelector(
                    '.o_erp_dashboard_section[data-section-key="' + key + '"]'
                );
                if (!dragSec || dragSec === dropSec) {
                    return;
                }
                var rect = dropSec.getBoundingClientRect();
                var before = ev.clientY < rect.top + rect.height / 2;
                if (before) {
                    host.insertBefore(dragSec, dropSec);
                } else {
                    host.insertBefore(dragSec, dropSec.nextSibling);
                }
                var keys = Array.prototype.map.call(host.querySelectorAll(".o_erp_dashboard_section"), function (
                    node
                ) {
                    return node.getAttribute("data-section-key");
                });
                try {
                    localStorage.setItem(STORAGE_KEY, JSON.stringify(keys));
                } catch (e) {
                    /* private mode */
                }
            });

            sections.forEach(function (sec) {
                var h = sec.querySelector(".o_erp_dashboard_section_drag");
                if (h) {
                    h.setAttribute("draggable", "true");
                }
            });
        },

        _erpReadDashboardSectionOrder: function () {
            try {
                var raw = localStorage.getItem(STORAGE_KEY);
                if (!raw) {
                    return null;
                }
                var data = JSON.parse(raw);
                return Array.isArray(data) ? data : null;
            } catch (e) {
                return null;
            }
        },
    });

    FormController.include({
        updateControlPanel: function () {
            var result = this._super.apply(this, arguments);
            return Promise.resolve(result).then(function () {
                window.setTimeout(erpPaintDashboardStepCrumb, 0);
            });
        },
        /**
         * Breadcrumb back restores this form without reading the server again,
         * so a due-date change stayed in Overdue until a full reload.
         */
        do_show: function () {
            var shownBefore = this._erpDashShown;
            var result = this._super.apply(this, arguments);
            if (this.modelName !== "erp.service.dashboard") {
                return result;
            }
            this._erpDashShown = true;
            if (!shownBefore || this._erpDashReloading) {
                return result;
            }
            var self = this;
            this._erpDashReloading = true;
            return Promise.resolve(result).then(function () {
                return self.reload().then(function () {
                    self._erpDashReloading = false;
                }, function () {
                    self._erpDashReloading = false;
                });
            });
        },
        discardChanges: function () {
            var renderer = this.renderer;
            if (this.modelName === "erp.service.dashboard" && renderer && renderer._erpRestoreVtfFields) {
                renderer._erpRestoreVtfFields();
            }
            if (this.modelName === "erp.service.dashboard" && renderer && renderer._erpRestoreToApproveFields) {
                renderer._erpRestoreToApproveFields();
            }
            return this._super.apply(this, arguments);
        },
        saveRecord: function () {
            var self = this;
            var renderer = this.renderer;
            var flush = Promise.resolve(true);
            var approveFlush = Promise.resolve({ok: true, count: 0});
            var args = arguments;
            var _super = this._super;
            var dashPage = renderer && renderer._erpCurrentDashPage && renderer._erpCurrentDashPage();
            var record;
            var dashId = 0;
            if (this.modelName === "erp.service.dashboard" && renderer && renderer._erpFlushVtfFields) {
                flush = renderer._erpFlushVtfFields();
            }
            if (this.modelName === "erp.service.dashboard" && renderer && renderer._erpFlushToApproveStatus) {
                approveFlush = renderer._erpFlushToApproveStatus();
            }
            try {
                record = this.model.get(this.handle);
                dashId = record && record.res_id || 0;
            } catch (e) {
                dashId = 0;
            }
            return Promise.all([flush, approveFlush]).then(function (flushed) {
                var saved = flushed[0];
                var approved = flushed[1] || {};
                var userPending;
                var result;
                if (saved === false || (saved && saved.ok === false)) {
                    self.displayNotification({
                        title: "Not saved",
                        message: "Could not update Last Action or Next Action.",
                        type: "danger",
                    });
                    return Promise.reject();
                }
                if (approved.ok === false) {
                    /* Rows that did change are already saved; reload below shows the real Status. */
                    self.displayNotification({
                        title: "Status not saved",
                        message: approved.message || "Could not change Status on To Approve.",
                        type: "danger",
                    });
                }
                userPending = renderer && renderer._erpDashUserPending;
                function afterSave(changedFields) {
                    var reloadIfNeeded = Promise.resolve();
                    var vtfCount = (saved && saved.count ? saved.count : 0) +
                        (approved.count || 0) + (approved.ok === false ? 1 : 0);
                    if (self.modelName === "erp.service.dashboard" && dashId && vtfCount) {
                        reloadIfNeeded = self._rpc({
                            model: "erp.service.dashboard",
                            method: "action_refresh_live_activity_sections",
                            args: [[dashId]],
                        }).then(function () {
                            return self.reload();
                        }, function () {
                            return self.reload();
                        }).then(function () {
                            window.__erpVtfPending = {};
                            if (self.renderer && self.renderer._erpRestoreDashboardNotebook) {
                                self.renderer._erpRestoreDashboardNotebook(dashPage);
                            }
                            return changedFields;
                        });
                        return reloadIfNeeded;
                    }
                    return changedFields;
                }
                try {
                    result = _super.apply(self, args);
                } catch (err) {
                    var syncMsg = err && err.message ? String(err.message) : "";
                    if (syncMsg.indexOf("commitChanges") === -1) {
                        throw err;
                    }
                    result = self._saveRecord.apply(self, args);
                }
                result = Promise.resolve(result).then(null, function (err) {
                    var msg = err && err.message ? String(err.message) : "";
                    if (msg.indexOf("commitChanges") === -1) {
                        throw err;
                    }
                    return self._saveRecord.apply(self, args);
                });
                if (userPending) {
                    renderer._erpDashUserPending = null;
                    return Promise.resolve(result).then(function (changedFields) {
                        // Building the dashboard for another user (or All) takes a few seconds:
                        // block the screen, then reload the page so every tab shows the new user's data.
                        framework.blockUI();
                        return self._rpc({
                            route: "/erp_services/dashboard/set_user",
                            params: userPending,
                        }).then(function (res) {
                            if (res && res.ok) {
                                window.location.reload();
                                return new Promise(function () {});
                            }
                            framework.unblockUI();
                            return afterSave(changedFields);
                        }, function (err) {
                            framework.unblockUI();
                            throw err;
                        });
                    });
                }
                return Promise.resolve(result).then(afterSave);
            });
        },
    });

    FormController.include({
        _erpRestoreDashboardHeader: function () {
            var form = this.el;
            if (this.modelName !== "erp.service.dashboard" || !form || !form.isConnected) {
                return;
            }
            form.classList.remove("o_cpabooks_hide_header_buttons");
            form.querySelectorAll(".o_form_statusbar, header").forEach(function (bar) {
                bar.style.removeProperty("display");
            });
        },
        _erpScheduleDashboardHeaderRestore: function () {
            if (this.modelName !== "erp.service.dashboard") {
                return;
            }
            var self = this;
            (this._erpDashHeaderTimers || []).forEach(window.clearTimeout);
            this._erpDashHeaderTimers = [0, 150, 500, 1500].map(function (delay) {
                return window.setTimeout(function () {
                    self._erpRestoreDashboardHeader();
                }, delay);
            });
        },
        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._erpScheduleDashboardHeaderRestore();
        },
        update: function () {
            var result = this._super.apply(this, arguments);
            this._erpScheduleDashboardHeaderRestore();
            return result;
        },
        on_detach_callback: function () {
            (this._erpDashHeaderTimers || []).forEach(window.clearTimeout);
            this._erpDashHeaderTimers = [];
            this._super.apply(this, arguments);
        },
    });

    if (!window.__erpDashStepObserver) {
        var erpStepPaintTimer;
        window.__erpDashStepObserver = new MutationObserver(function () {
            if (erpStepPaintTimer) {
                return;
            }
            erpStepPaintTimer = window.setTimeout(function () {
                erpStepPaintTimer = null;
                erpPaintDashboardStepCrumb();
            }, 40);
        });
        window.__erpDashStepObserver.observe(document.body || document.documentElement, {
            childList: true,
            subtree: true,
        });
    }
});

