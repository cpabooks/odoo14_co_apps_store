odoo.define("co_erp_tally.erp_services.readonly_html", function (require) {
    "use strict";

    var AbstractField = require("web.AbstractField");
    var fieldRegistry = require("web.field_registry");
    var Dialog = require("web.Dialog");

    /**
     * My Pipeline: after Done / Delete removes rows in the browser, recount
     * every due bucket ("Tomorrow - N item(s)"), renumber Sr. and update the
     * To Do / In Progress / Hold chips, so no stale counts stay on screen.
     */
    var PIPE_ROW_SELECTOR = "tr[data-activity-id], tr[data-dt-id], tr[data-ticket-id], tr[data-task-id]";

    /**
     * Done / Delete of the selected pipeline rows: an Odoo dialog (not the browser confirm)
     * with the count per type, the selected names and what will happen (Abdus 2026-12-10).
     */
    function erpBulkConfirm(parent, box, isDelete, myBox, onOk) {
        var types = {Activity: 0, Task: 0, DT: 0, Ticket: 0, Project: 0};
        var names = [];
        var picks = box.querySelectorAll(
            ".o_erp_my_task_pick:checked, .o_erp_activity_pick:checked, .o_erp_duty_pick:checked, .o_erp_task_row_pick:checked");
        var seen = [];
        Array.prototype.forEach.call(picks, function (pick) {
            var tr = pick.closest("tr");
            var kind;
            var cell;
            var text;
            if (!tr || seen.indexOf(tr) !== -1) {
                return;
            }
            seen.push(tr);
            if (myBox || tr.hasAttribute("data-task-row-id")) {
                kind = "Task";
            } else if (tr.hasAttribute("data-ticket-id")) {
                kind = "Ticket";
            } else if (tr.hasAttribute("data-dt-id")) {
                kind = "DT";
            } else if (tr.hasAttribute("data-project-id")) {
                kind = "Project";
            } else {
                kind = "Activity";
            }
            types[kind] += 1;
            cell = tr.querySelector(".o_erp_col_activity, .o_erp_col_duty, .o_erp_col_name") || tr.cells[3] || tr.cells[2];
            text = ((cell && cell.textContent) || "").replace(/\s+/g, " ").trim();
            var refCell = tr.querySelector(".o_erp_col_ref a, .o_erp_col_ref");
            var ref = ((refCell && refCell.textContent) || "").replace(/\s+/g, " ").replace(/^(ACT|TKT|DT|TASK)\s*/, "").trim();
            names.push({kind: kind, ref: ref, text: text || "-"});
        });
        var total = seen.length;
        var colours = {Activity: "#7c3aed", Task: "#1d4ed8", DT: "#0f766e", Ticket: "#b45309", Project: "#047857"};
        var $content = $("<div class='o_erp_bulk_confirm' style='text-align:left;'/>");
        var $head = $("<div style='display:flex;align-items:center;gap:12px;margin-bottom:10px;'/>");
        $head.append($("<span/>").addClass("fa " + (isDelete ? "fa-trash" : "fa-check-circle"))
            .css({"font-size": "34px", color: isDelete ? "#b91c1c" : "#15803d"}));
        $head.append($("<div/>")
            .append($("<div style='font-size:16px;font-weight:700;'/>").text(
                (isDelete ? "Delete " : "Mark as Done: ") + total + " selected item" + (total === 1 ? "" : "s")))
            .append($("<div style='color:#64748b;font-size:12px;'/>").text(isDelete
                ? "Activities, tasks and DT-Logs are deleted. Tickets are set to Cancelled."
                : "Activities, tasks and tickets ask Time Spent next. They leave the open lists, including Overdue.")));
        $content.append($head);
        var $chips = $("<div style='display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;'/>");
        Object.keys(types).forEach(function (k) {
            if (types[k]) {
                $chips.append($("<span/>").text(k + ": " + types[k]).css({
                    background: colours[k], color: "#fff", "border-radius": "10px",
                    padding: "2px 10px", "font-weight": "700", "font-size": "12px"}));
            }
        });
        $content.append($chips);
        var $list = $("<ol style='max-height:220px;overflow:auto;margin:0;padding-left:22px;border:1px solid #e2e8f0;border-radius:6px;padding-top:6px;padding-bottom:6px;background:#f8fafc;'/>");
        names.forEach(function (item) {
            $list.append($("<li style='padding:2px 0;text-align:left;'/>")
                .append($("<span/>").text(item.kind).css({
                    background: colours[item.kind], color: "#fff", "border-radius": "8px",
                    padding: "0 6px", "font-size": "10px", "font-weight": "700", "margin-right": "6px"}))
                .append(item.ref ? $("<span style='color:#475569;margin-right:6px;'/>").text(item.ref) : "")
                .append($("<span style='font-weight:600;'/>").text(item.text)));
        });
        $content.append($list);
        if (isDelete) {
            $content.append($("<div style='margin-top:8px;color:#b91c1c;font-weight:600;'/>").text("This cannot be undone."));
        }
        var dialog = new Dialog(parent, {
            title: isDelete ? "Delete selected" : "Done selected",
            size: "medium",
            $content: $content,
            buttons: [
                {
                    text: isDelete ? "Delete " + total : "Done " + total,
                    classes: isDelete ? "btn-danger" : "btn-success",
                    close: true,
                    click: function () {
                        onOk();
                    },
                },
                {text: "Cancel", close: true},
            ],
        });
        dialog.open();
    }

    // To Check / To Approve: due date (YYYY-MM-DD) of a row's checkbox, "" when none.
    function erpApproveRowDue(pick) {
        var tr = pick && pick.closest("tr");
        var cell = tr ? tr.querySelector("td.o_erp_col_date") : null;
        var text = ((cell && cell.textContent) || "").trim();
        return /^\d{4}-\d{2}-\d{2}$/.test(text) ? text : "";
    }

    function erpRefreshPipelineCounts(box) {
        if (!box) {
            return;
        }
        box.querySelectorAll("details").forEach(function (det) {
            var counter = det.querySelector(".o_erp_bucket_count");
            var tbody = det.querySelector("table > tbody");
            var rows;
            if (!counter || !tbody) {
                return;
            }
            rows = Array.prototype.filter.call(tbody.children, function (tr) {
                return tr.matches(PIPE_ROW_SELECTOR);
            });
            counter.textContent = String(rows.length);
            rows.forEach(function (tr, index) {
                var sr = tr.querySelector("td.o_erp_col_sr");
                if (sr) {
                    sr.textContent = String(index + 1);
                }
            });
            if (!tbody.children.length) {
                tbody.innerHTML = "<tr><td colspan='12'>Nothing here.</td></tr>";
            }
        });
        // Chips are recounted only on My Pipeline (its rows carry data-pipe);
        // My Task / My Projects share the strip but not the row markers.
        var chips = box.querySelectorAll(".o_erp_pipe_count[data-pipe-key]");
        if (!chips.length || !box.querySelector(".o_erp_bucket_count")) {
            return;
        }
        var counts = {};
        box.querySelectorAll("tr[data-pipe]").forEach(function (tr) {
            var key = tr.getAttribute("data-pipe");
            counts[key] = (counts[key] || 0) + 1;
        });
        chips.forEach(function (chip) {
            chip.textContent = String(counts[chip.getAttribute("data-pipe-key")] || 0);
        });
    }

    /**
     * Readonly HTML without web_editor Wysiwyg preload.
     * Binds L1 Monthly Master action buttons on the rendered HTML so they work
     * the same in full-page table and section popup.
     */
    /**
     * My Activity Dashboard: global keyword search (box next to Change User).
     * Filters the rows of every table in every tab; all words must match.
     * Tabs show how many rows match; collapsed groups with matches open.
     */
    var ERP_GS = window.__erpDashGlobalSearch = window.__erpDashGlobalSearch || {term: ""};

    function erpGsWords(term) {
        return (term || "").toLowerCase().split(/\s+/).filter(function (w) { return w; });
    }

    function erpGsIsSectionRow(tr) {
        var cells = tr.children;
        return cells.length === 1 && (parseInt(cells[0].getAttribute("colspan") || "1", 10) > 1);
    }

    function erpGsApply(form) {
        if (!form || !form.isConnected) {
            return;
        }
        var words = erpGsWords(ERP_GS.term);
        var total = 0;
        var panes = form.querySelectorAll(".o_notebook .tab-pane");
        Array.prototype.forEach.call(panes, function (pane) {
            var count = 0;
            var rows = pane.querySelectorAll(".o_field_erp_readonly_html table tbody > tr");
            Array.prototype.forEach.call(rows, function (tr) {
                if (!tr.querySelector("td") || erpGsIsSectionRow(tr)) {
                    return;
                }
                if (!words.length) {
                    tr.classList.remove("o_erp_gs_hidden");
                    return;
                }
                var text = (tr.textContent || "").toLowerCase();
                var hit = words.every(function (w) { return text.indexOf(w) !== -1; });
                tr.classList.toggle("o_erp_gs_hidden", !hit);
                if (hit) {
                    count += 1;
                    var det = tr.closest("details");
                    while (det) {
                        det.open = true;
                        det = det.parentElement && det.parentElement.closest("details");
                    }
                }
            });
            total += count;
            var link = pane.id && form.querySelector(".o_notebook .nav-link[href='#" + pane.id + "']");
            if (link) {
                var badge = link.querySelector(".o_erp_gs_badge");
                if (!words.length) {
                    if (badge) {
                        badge.remove();
                    }
                } else {
                    if (!badge) {
                        badge = document.createElement("span");
                        badge.className = "o_erp_gs_badge";
                        link.appendChild(badge);
                    }
                    badge.textContent = String(count);
                    badge.classList.toggle("o_erp_gs_zero", !count);
                }
            }
        });
        form.classList.toggle("o_erp_gs_active", !!words.length);
        Array.prototype.forEach.call(form.querySelectorAll(".o_erp_gs_info"), function (info) {
            info.textContent = words.length ? (total + " match" + (total === 1 ? "" : "es")) : "";
        });
    }

    function erpGsSchedule(form) {
        if (!form) {
            return;
        }
        window.clearTimeout(form.__erpGsTimer);
        form.__erpGsTimer = window.setTimeout(function () {
            erpGsApply(form);
        }, 150);
    }

    if (!ERP_GS.bound) {
        ERP_GS.bound = true;
        document.addEventListener("input", function (ev) {
            var box = ev.target;
            if (!box || !box.classList || !box.classList.contains("o_erp_global_search")) {
                return;
            }
            ERP_GS.term = box.value || "";
            erpGsSchedule(box.closest(".o_erp_my_activity_dashboard_form"));
        }, true);
        document.addEventListener("keydown", function (ev) {
            // Enter in the search box must not submit / switch the form to edit.
            if (ev.key === "Enter" && ev.target && ev.target.classList && ev.target.classList.contains("o_erp_global_search")) {
                ev.preventDefault();
                ev.stopPropagation();
            }
        }, true);
    }

    var FieldErpReadonlyHtml = AbstractField.extend({
        className: "o_field_erp_readonly_html",
        supportedFieldTypes: ["html"],

        _render: function () {
            this.$el.empty();
            this.$el.removeClass("o_field_text").addClass("o_field_erp_readonly_html o_readonly");
            if (this.value) {
                var html = String(this.value);
                if (html.indexOf("&lt;") !== -1 && html.indexOf("<div") === -1 && html.indexOf("<table") === -1) {
                    html = $("<textarea/>").html(html).text();
                }
                $("<div class=\"erp_readonly_html\"/>")
                    .html(html)
                    .appendTo(this.$el);
                this._mm9BindInteractions();
                this._bindForecastPlanFold();
                this._bindDashboardActions();
                this._bindToApproveActions();
                this._bindVtrReturnPath();
                this._bindVtfListFields();
                this._bindManualBudgetOpen();
                this._erpGsAfterRender();
            }
        },

        _erpGsAfterRender: function () {
            var el = this.el;
            var form = el && el.closest ? el.closest(".o_erp_my_activity_dashboard_form") : null;
            if (!form) {
                // Not attached yet: try again once the field is in the page.
                var self = this;
                window.setTimeout(function () {
                    var later = self.el && self.el.closest ? self.el.closest(".o_erp_my_activity_dashboard_form") : null;
                    if (later) {
                        self._erpGsRestore(later);
                    }
                }, 0);
                return;
            }
            this._erpGsRestore(form);
        },

        _erpGsRestore: function (form) {
            Array.prototype.forEach.call(form.querySelectorAll(".o_erp_global_search"), function (box) {
                if (box.value !== ERP_GS.term) {
                    box.value = ERP_GS.term;
                }
            });
            if (ERP_GS.term) {
                erpGsSchedule(form);
            }
        },

        /**
         * L4 Manual Budgeting (read only view): click a Task / Expense Name to open that line
         * (all months + notes) in a popup; on close the tables are drawn again.
         */
        _bindManualBudgetOpen: function () {
            var self = this;
            var root = this.el;
            if (!root || !root.querySelector(".o_mbb_root")) {
                return;
            }
            if (this._mbbOpenHandler) {
                root.removeEventListener("click", this._mbbOpenHandler, true);
            }
            this._mbbOpenHandler = function (ev) {
                var cell = ev.target && ev.target.closest ? ev.target.closest(".o_mbb_open_line") : null;
                var mb = root.querySelector(".o_mbb_root");
                var lineId;
                if (!cell || !mb || mb.classList.contains("o_mbb_editing")) {
                    return;
                }
                lineId = parseInt(cell.getAttribute("data-line") || "0", 10);
                if (!lineId) {
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
                self.do_action({
                    type: "ir.actions.act_window",
                    name: (cell.textContent || "Line").trim(),
                    res_model: "erp.service.manual.budget.line",
                    res_id: lineId,
                    views: [[false, "form"]],
                    view_mode: "form",
                    target: "new",
                }, {
                    on_close: function () {
                        if (typeof window.o_mbb_refresh === "function") {
                            window.o_mbb_refresh(false);
                        }
                    },
                });
            };
            root.addEventListener("click", this._mbbOpenHandler, true);
        },
        _renderEdit: function () {
            return this._render();
        },
        _renderReadonly: function () {
            return this._render();
        },

        _vtfListEditable: function () {
            var node = this;
            var guard = 0;
            while (node && guard < 8) {
                if (node.el && node.el.classList && node.el.classList.contains("o_form_view")) {
                    return node.mode === "edit";
                }
                node = node.getParent && node.getParent();
                guard += 1;
            }
            return this.mode === "edit";
        },

        _bindVtfListFields: function () {
            var self = this;
            var $board = this.$el.find(".o_vtf_board");
            if (!$board.length) {
                return;
            }
            var editable = this._vtfListEditable();
            $board.find(".o_vtf_field").each(function () {
                var field = this;
                field.disabled = !editable;
                if (field._erpSaved === undefined) {
                    field._erpSaved = field.value;
                }
            });
            $board.off(".oVtfList");
            function paintStatusRow($field, value) {
                var $row = $field.closest("tr.o_vtf_list_row");
                var isDone = value === "done";
                if (!$row.length) {
                    return;
                }
                $row.removeClass(function (i, cls) {
                    return (cls.match(/o_vtf_st_\S+/g) || []).join(" ");
                }).addClass("o_vtf_st_" + (value || "todo"));
                $row.attr("data-done", isDone ? "1" : "0");
                $row.toggleClass("o_vtf_row_done", isDone);
                $row.find(".o_vtf_status_cell")
                    .removeClass(function (i, cls) {
                        return (cls.match(/o_vtf_status_\S+/g) || []).join(" ");
                    })
                    .addClass("o_vtf_status_" + (value || "todo"));
                $row.find("a.o_vtf_task")
                    .toggleClass("o_vtf_done", isDone)
                    .toggleClass("o_vtf_in_progress", !isDone && value === "in_progress");
            }
            // CT Filing tab: Reset date -> tasks due on / before it move one year ahead, To Do.
            $board.on("click.oVtfList", ".o_ctf_reset", function (ev) {
                var $btn = $(this);
                var until = $btn.closest(".o_ctf_board").find(".o_ctf_reset_date").val();
                ev.preventDefault();
                ev.stopPropagation();
                if (!until) {
                    self.displayNotification({type: "warning", title: "CT Filing", message: "Set the Reset date first."});
                    return;
                }
                $btn.prop("disabled", true);
                self._rpc({
                    route: "/erp_services/dashboard/ct_filing/reset",
                    params: {until_date: until},
                }).then(function (res) {
                    $btn.prop("disabled", false);
                    self.displayNotification({
                        type: "info",
                        title: "CT Filing",
                        message: ((res && res.count) || 0) + " task(s) moved to next year (To Do).",
                    });
                    window.location.reload();
                }, function () {
                    $btn.prop("disabled", false);
                });
            });
            // Reset Status (month header): every line of that month -> To Do.
            // EDIT mode: waits for SAVE like any other change. Read mode: saved at once.
            $board.on("click.oVtfList", ".o_vtf_reset_status", function (ev) {
                var $btn = $(this);
                var $selects = $btn.closest(".o_vtf_month_fold").find("select.o_vtf_status");
                ev.preventDefault();
                ev.stopPropagation();
                if (!$selects.length) {
                    return;
                }
                if (self._vtfListEditable()) {
                    $selects.each(function () {
                        if (this.value !== "todo") {
                            $(this).val("todo").trigger("change");
                        }
                    });
                    return;
                }
                $btn.prop("disabled", true);
                Promise.all($selects.toArray().map(function (select) {
                    var taskId = parseInt(select.getAttribute("data-task-id") || "0", 10);
                    if (!taskId || select.value === "todo") {
                        return Promise.resolve(true);
                    }
                    return self._rpc({
                        route: "/erp_services/planning/task/update",
                        params: {task_id: taskId, field_name: "erp_task_status", value: "todo"},
                    }).then(function (res) {
                        if (!res || !res.ok) {
                            return false;
                        }
                        // one task can sit in both months: repaint every select of that task
                        $board.find("select.o_vtf_status[data-task-id='" + taskId + "']").each(function () {
                            this.value = "todo";
                            this._erpSaved = "todo";
                            paintStatusRow($(this), "todo");
                        });
                        return true;
                    }, function () {
                        return false;
                    });
                })).then(function (results) {
                    $btn.prop("disabled", false);
                    if (results.indexOf(false) !== -1) {
                        self.displayNotification({type: "danger", title: "Reset Status", message: "Some lines could not be reset."});
                    }
                });
            });
            $board.on("change.oVtfList input.oVtfList", ".o_vtf_field", function () {
                var field = this;
                var $field = $(field);
                var taskId = parseInt($field.attr("data-task-id") || "0", 10);
                var fieldName = $field.attr("data-field") || "";
                var value = $field.val();
                var $row;
                var isDone;
                if (!self._vtfListEditable()) {
                    return;
                }
                if (taskId && fieldName) {
                    window.__erpVtfPending = window.__erpVtfPending || {};
                    window.__erpVtfPending[taskId + ":" + fieldName] = value;
                }
                self.trigger_up("set_dirty", {dataPointID: self.dataPointID});
                if (fieldName !== "erp_task_status") {
                    return;
                }
                $row = $field.closest("tr.o_vtf_list_row");
                if (!$row.length) {
                    return;
                }
                isDone = value === "done";
                $row.removeClass(function (i, cls) {
                    return (cls.match(/o_vtf_st_\S+/g) || []).join(" ");
                }).addClass("o_vtf_st_" + (value || "todo"));
                $row.attr("data-done", isDone ? "1" : "0");
                $row.toggleClass("o_vtf_row_done", isDone);
                $row.find(".o_vtf_status_cell")
                    .removeClass(function (i, cls) {
                        return (cls.match(/o_vtf_status_\S+/g) || []).join(" ");
                    })
                    .addClass("o_vtf_status_" + (value || "todo"));
                $row.find("a.o_vtf_task")
                    .toggleClass("o_vtf_done", isDone)
                    .toggleClass("o_vtf_in_progress", !isDone && value === "in_progress");
            });
        },

        _bindVtrReturnPath: function () {
            var self = this;
            var onDashboard = this.model === "erp.service.dashboard" || this.$el.find(".o_vtr_board, .o_erp_dash_bucket_table, .o_erp_row_actions").length;
            if (!onDashboard) {
                return;
            }
            this.$el.off("click.vtrBack").on("click.vtrBack", "a[href*='model=']", function (ev) {
                var href;
                var modelMatch;
                var idMatch;
                var model;
                var title;
                var fallback;
                if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey || ev.which === 2) {
                    return;
                }
                if ((this.getAttribute("target") || "") === "_blank") {
                    return;
                }
                href = this.getAttribute("href") || "";
                modelMatch = href.match(/model=([a-z0-9_.]+)/);
                idMatch = href.match(/id=(\d+)/);
                if (!modelMatch || !idMatch) {
                    return;
                }
                model = modelMatch[1];
                if (["mail.activity", "project.task", "project.project", "document.transmission"].indexOf(model) === -1) {
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
                fallback = model === "project.task" ? "Task" : "Activity";
                title = ($(this).text() || fallback).replace(/\s+/g, " ").trim() || fallback;
                self.trigger_up("do_action", {
                    action: {
                        type: "ir.actions.act_window",
                        name: title,
                        res_model: model,
                        res_id: parseInt(idMatch[1], 10),
                        views: [[false, "form"]],
                        view_mode: "form",
                        target: "current",
                    },
                    options: {
                        clear_breadcrumbs: false,
                    },
                });
            });
        },

        _bindDashboardActions: function () {
            var self = this;
            var $root = this.$el;
            if (!$root.find(".o_erp_row_action_toggle, .o_erp_activity_done_selected, .o_erp_my_task_pick_all, .o_erp_activity_pick_all").length) {
                return;
            }
            window.__erpCloseDashboardMenus = function () {
                var floating = document.querySelectorAll(".o_erp_row_action_menu.o_erp_menu_floating");
                var i;
                var menu;
                var home;
                for (i = 0; i < floating.length; i++) {
                    menu = floating[i];
                    home = menu._erpHome;
                    menu.classList.remove("o_erp_menu_floating");
                    menu.style.display = "none";
                    if (home) {
                        home.classList.remove("is-open");
                        home.appendChild(menu);
                    }
                }
            };
            if (!window.__erpDashMenuDocBound) {
                window.__erpDashMenuDocBound = true;
                document.addEventListener("click", function (ev) {
                    if (ev.target.closest(".o_erp_row_action_toggle") || ev.target.closest(".o_erp_row_action_menu")) {
                        return;
                    }
                    if (window.__erpCloseDashboardMenus) {
                        window.__erpCloseDashboardMenus();
                    }
                });
            }
            $root.off("click.erpDashToggle").on("click.erpDashToggle", ".o_erp_row_action_toggle", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var holder = this.closest(".o_erp_row_actions");
                var menu;
                var willOpen;
                if (!holder) {
                    return;
                }
                menu = holder.querySelector(".o_erp_row_action_menu") || (holder._erpMenu || null);
                willOpen = !(menu && menu.classList.contains("o_erp_menu_floating"));
                if (window.__erpCloseDashboardMenus) {
                    window.__erpCloseDashboardMenus();
                }
                if (willOpen) {
                    self._placeDashboardMenu(holder, this.closest("tr"));
                }
            });
            $root.off("click.erpDashWrap").on("click.erpDashWrap", ".o_erp_activity_wrap_button, .o_erp_activity_unwrap_button", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var box = this.closest(".o_erp_my_task_box, .o_erp_activity_status_box");
                var table;
                if (!box) {
                    return;
                }
                table = box.querySelector(".o_erp_dashboard_my_task_table, .o_erp_dashboard_activity_table");
                if (!table) {
                    return;
                }
                table.classList.toggle("o_erp_unwrapped_activity");
                box.classList.toggle("o_erp_wrapped_mode");
            });
            $root.off("click.erpDashBulk").on("click.erpDashBulk", ".o_erp_activity_done_selected, .o_erp_activity_delete_selected", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var isDelete = this.classList.contains("o_erp_activity_delete_selected");
                var myBox = this.closest(".o_erp_my_task_box");
                var box = myBox || this.closest(".o_erp_activity_status_box");
                var pickClass;
                var nodes;
                var ids = [];
                var i;
                var id;
                if (!box) {
                    return;
                }
                pickClass = myBox ? ".o_erp_my_task_pick:checked" : ".o_erp_activity_pick:checked";
                nodes = box.querySelectorAll(pickClass);
                for (i = 0; i < nodes.length; i++) {
                    id = parseInt(nodes[i].value || "0", 10);
                    if (id) {
                        ids.push(id);
                    }
                }
                // My Pipeline: DT-Log / ticket rows carry .o_erp_duty_pick (model + id in data attributes).
                var duties = [];
                if (!myBox) {
                    var dutyNodes = box.querySelectorAll(".o_erp_duty_pick:checked");
                    for (i = 0; i < dutyNodes.length; i++) {
                        if (dutyNodes[i].dataset.dutyModel && dutyNodes[i].dataset.dutyId) {
                            duties.push({model: dutyNodes[i].dataset.dutyModel, id: parseInt(dutyNodes[i].dataset.dutyId, 10)});
                        }
                    }
                }
                // My Pipeline: TASK rows (open task without an activity) carry .o_erp_task_row_pick.
                var taskIds = [];
                if (!myBox) {
                    var taskNodes = box.querySelectorAll(".o_erp_task_row_pick:checked");
                    for (i = 0; i < taskNodes.length; i++) {
                        id = parseInt(taskNodes[i].dataset.taskId || "0", 10);
                        if (id) {
                            taskIds.push(id);
                        }
                    }
                }
                if (!ids.length && !duties.length && !taskIds.length) {
                    return;
                }
                erpBulkConfirm(self, box, isDelete, myBox, function () {
                // Done of tickets asks Time Spent like activities (popup), not the bulk route.
                var ticketIds = [];
                if (!isDelete) {
                    duties = duties.filter(function (duty) {
                        if (duty.model === "ticket") {
                            ticketIds.push(duty.id);
                            return false;
                        }
                        return true;
                    });
                }
                if (duties.length) {
                    self._erpDashboardPost("/erp_services/dashboard/duty_bulk_action",
                        {items: duties, action_key: isDelete ? "delete" : "done"},
                        function (result) {
                            var k;
                            var dutyRow;
                            if (!result || result.ok === false) {
                                return;
                            }
                            for (k = 0; k < duties.length; k++) {
                                dutyRow = box.querySelector("tr[data-" + (duties[k].model === "dt" ? "dt" : duties[k].model === "project" ? "project" : "ticket") + "-id='" + duties[k].id + "']");
                                if (dutyRow && dutyRow.parentNode) {
                                    dutyRow.parentNode.removeChild(dutyRow);
                                }
                            }
                            erpRefreshPipelineCounts(box);
                        }
                    );
                }
                if (!isDelete && (ids.length || taskIds.length || ticketIds.length)) {
                    self._erpOpenDoneTime(myBox ? [] : ids, myBox ? ids : taskIds, ticketIds);
                    return;
                }
                if (taskIds.length) {
                    self._erpDashboardPost("/erp_services/planning/task/bulk_action",
                        {task_ids: taskIds, action_key: "delete"},
                        function (result) {
                            var k;
                            var taskRow;
                            if (!result || result.ok === false) {
                                return;
                            }
                            for (k = 0; k < taskIds.length; k++) {
                                taskRow = box.querySelector("tr[data-task-row-id='" + taskIds[k] + "']");
                                if (taskRow && taskRow.parentNode) {
                                    taskRow.parentNode.removeChild(taskRow);
                                }
                            }
                            erpRefreshPipelineCounts(box);
                        }
                    );
                }
                if (!ids.length) {
                    var allBoxes = box.querySelectorAll(".o_erp_activity_pick_all");
                    for (i = 0; i < allBoxes.length; i++) {
                        allBoxes[i].checked = false;
                    }
                    return;
                }
                self._erpDashboardPost(
                    myBox ? "/erp_services/planning/task/bulk_action" : "/erp_services/planning/activity/bulk_action",
                    myBox
                        ? {task_ids: ids, action_key: isDelete ? "delete" : "done"}
                        : {activity_ids: ids, action_key: isDelete ? "delete" : "done"},
                    function (result) {
                        var rowAttr = myBox ? "data-task-id" : "data-activity-id";
                        var allClass = myBox ? ".o_erp_my_task_pick_all" : ".o_erp_activity_pick_all";
                        var all;
                        var j;
                        var row;
                        if (!result || result.ok === false) {
                            return;
                        }
                        for (j = 0; j < ids.length; j++) {
                            row = box.querySelector("tr[" + rowAttr + "='" + ids[j] + "']");
                            if (row && row.parentNode) {
                                row.parentNode.removeChild(row);
                            }
                        }
                        all = box.querySelectorAll(allClass);
                        for (j = 0; j < all.length; j++) {
                            all[j].checked = false;
                        }
                        erpRefreshPipelineCounts(box);
                    }
                );
                });
            });
            $root.off("change.erpDashPick").on("change.erpDashPick", ".o_erp_my_task_pick_all, .o_erp_activity_pick_all", function () {
                var table = this.closest("table");
                var cls;
                var boxes;
                var i;
                if (!table) {
                    return;
                }
                cls = this.classList.contains("o_erp_my_task_pick_all") ? ".o_erp_my_task_pick" : ".o_erp_activity_pick";
                boxes = table.querySelectorAll(cls);
                for (i = 0; i < boxes.length; i++) {
                    boxes[i].checked = this.checked;
                }
            });
        },

        _placeDashboardMenu: function (holder, row) {
            var self = this;
            var button = holder.querySelector(".o_erp_row_action_toggle");
            var menu = holder.querySelector(".o_erp_row_action_menu");
            var rect;
            var items;
            var i;
            if (!button || !menu) {
                return;
            }
            menu._erpHome = holder;
            menu._erpRow = row;
            holder._erpMenu = menu;
            if (!menu.dataset.erpItemBound) {
                menu.dataset.erpItemBound = "1";
                menu.addEventListener("click", function (ev) {
                    var actionButton = ev.target.closest("[data-erp-action]");
                    var actionRow;
                    var actionKey;
                    if (!actionButton) {
                        ev.stopPropagation();
                        return;
                    }
                    ev.preventDefault();
                    ev.stopPropagation();
                    actionRow = menu._erpRow;
                    actionKey = actionButton.getAttribute("data-erp-action");
                    if (window.__erpCloseDashboardMenus) {
                        window.__erpCloseDashboardMenus();
                    }
                    self._runDashboardRowAction(actionRow, actionKey);
                });
            }
            document.body.appendChild(menu);
            menu.classList.add("o_erp_menu_floating");
            holder.classList.add("is-open");
            rect = button.getBoundingClientRect();
            menu.style.display = "block";
            menu.style.position = "fixed";
            menu.style.top = (rect.bottom + 4) + "px";
            menu.style.left = Math.max(8, rect.right - 140) + "px";
            menu.style.right = "auto";
            menu.style.zIndex = "10000";
            menu.style.minWidth = "140px";
            menu.style.background = "#062433";
            menu.style.color = "#ffffff";
            menu.style.border = "1px solid #39a8d6";
            menu.style.borderRadius = "6px";
            menu.style.boxShadow = "0 10px 24px rgba(0,0,0,.34)";
            items = menu.querySelectorAll("a, button");
            for (i = 0; i < items.length; i++) {
                items[i].style.display = "block";
                items[i].style.width = "100%";
                items[i].style.textAlign = "left";
                items[i].style.padding = "7px 10px";
                items[i].style.color = "#ffffff";
                items[i].style.background = "transparent";
                items[i].style.border = "0";
                items[i].style.fontWeight = "700";
                items[i].style.textDecoration = "none";
            }
        },

        _runDashboardRowAction: function (row, actionKey) {
            var self = this;
            var taskId;
            var activityId;
            if (!row || !actionKey) {
                return;
            }
            taskId = parseInt(row.getAttribute("data-task-id") || "0", 10);
            activityId = parseInt(row.getAttribute("data-activity-id") || "0", 10);
            if (actionKey === "delete" && !window.confirm(taskId ? "Delete this task?" : "Delete this activity?")) {
                return;
            }
            if (actionKey.indexOf("progress_") === 0 && activityId) {
                // Activity row menu: Pending / In Progress.
                self._rpc({
                    model: "mail.activity",
                    method: "erp_set_progress",
                    args: [[activityId], actionKey.slice(9)],
                }).then(function () {
                    self._erpRefreshDashboard();
                });
                return;
            }
            if ((actionKey === "done" || actionKey === "close") && (taskId || activityId)) {
                // Done asks "how much time did it take?" first (timesheet).
                self._erpOpenDoneTime(activityId ? [activityId] : [], taskId ? [taskId] : []);
                return;
            }
            if (taskId) {
                self._erpDashboardPost("/erp_services/planning/task/bulk_action", {
                    task_ids: [taskId],
                    action_key: actionKey,
                }, function (result) {
                    if (result && result.ok !== false && row.parentNode) {
                        row.parentNode.removeChild(row);
                    }
                });
            } else if (activityId) {
                self._erpDashboardPost("/erp_services/planning/activity/bulk_action", {
                    activity_ids: [activityId],
                    action_key: actionKey,
                }, function (result) {
                    if (result && result.ok !== false && row.parentNode) {
                        row.parentNode.removeChild(row);
                    }
                });
            }
        },

        _bindToApproveActions: function () {
            var self = this;
            var $root = this.$el;
            if (!$root.find(".o_erp_to_approve_box").length) {
                return;
            }
            $root.off("mousedown.erpApprovePick").on("mousedown.erpApprovePick", ".o_erp_to_approve_pick, .o_erp_to_approve_pick_all", function (ev) {
                ev.stopPropagation();
            });
            $root.off("click.erpApprovePick").on("click.erpApprovePick", ".o_erp_to_approve_pick, .o_erp_to_approve_pick_all", function (ev) {
                ev.stopPropagation();
            });
            this._syncToApproveStatusFields();
            $root.off("mousedown.erpApproveStatus click.erpApproveStatus").on("mousedown.erpApproveStatus click.erpApproveStatus", ".o_erp_to_approve_status", function (ev) {
                ev.stopPropagation();
            });
            $root.off("change.erpApproveStatus").on("change.erpApproveStatus", ".o_erp_to_approve_status", function () {
                var select = this;
                var key = select.getAttribute("data-key") || "";
                var saved = select.getAttribute("data-saved") || "";
                var pending;
                var row;
                if (!key || !self._vtfListEditable()) {
                    select.value = saved;
                    return;
                }
                window.__erpApprovePending = window.__erpApprovePending || {};
                pending = window.__erpApprovePending;
                if (select.value === saved) {
                    delete pending[key];
                } else {
                    pending[key] = select.value;
                }
                row = select.closest("tr");
                if (row) {
                    row.classList.toggle("o_erp_to_approve_changed", select.value !== saved);
                }
                self.trigger_up("set_dirty", {dataPointID: self.dataPointID});
            });
            $root.off("change.erpApproveAll").on("change.erpApproveAll", ".o_erp_to_approve_pick_all", function () {
                var table = this.closest("table");
                var boxes;
                var i;
                if (!table) {
                    return;
                }
                boxes = table.querySelectorAll(".o_erp_to_approve_pick");
                var box = this.closest(".o_erp_to_approve_box");
                var dateInput = box ? box.querySelector(".o_erp_to_approve_until") : null;
                var until = dateInput ? dateInput.value : "";
                for (i = 0; i < boxes.length; i++) {
                    // Date set: Select All takes only rows due on or before that date.
                    boxes[i].checked = this.checked && (!until || erpApproveRowDue(boxes[i]) && erpApproveRowDue(boxes[i]) <= until);
                }
            });
            // Date box: tick every row due on or before the date (Approved / Checked then acts on all of them).
            $root.off("change.erpApproveUntil").on("change.erpApproveUntil", ".o_erp_to_approve_until", function () {
                var box = this.closest(".o_erp_to_approve_box");
                var until = this.value || "";
                var boxes;
                var all;
                var count = 0;
                var i;
                var due;
                if (!box) {
                    return;
                }
                boxes = box.querySelectorAll(".o_erp_to_approve_pick");
                for (i = 0; i < boxes.length; i++) {
                    due = erpApproveRowDue(boxes[i]);
                    boxes[i].checked = !!until && !!due && due <= until;
                    if (boxes[i].checked) {
                        count += 1;
                    }
                }
                all = box.querySelector(".o_erp_to_approve_pick_all");
                if (all) {
                    all.checked = !!until && count > 0 && count === boxes.length;
                }
                if (until) {
                    self.displayNotification({
                        title: box.getAttribute("data-mode") === "check" ? "To Check" : "To Approve",
                        message: count + " row(s) due on or before " + until + " selected.",
                        type: count ? "info" : "warning",
                    });
                }
            });
            $root.off("click.erpApprove").on("click.erpApprove", ".o_erp_to_approve_selected", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var box = this.closest(".o_erp_to_approve_box");
                var nodes;
                var keys = [];
                var i;
                var isCheck;
                if (!box) {
                    return;
                }
                isCheck = box.getAttribute("data-mode") === "check";
                nodes = box.querySelectorAll(".o_erp_to_approve_pick:checked");
                for (i = 0; i < nodes.length; i++) {
                    if (nodes[i].value) {
                        keys.push(nodes[i].value);
                    }
                }
                if (!keys.length) {
                    self.displayNotification({
                        title: isCheck ? "To Check" : "To Approve",
                        message: "Select one or more rows first.",
                        type: "warning",
                    });
                    return;
                }
                // To Check -> Checked (moves to To Approve); To Approve -> Approved.
                self._erpDashboardPost(isCheck ? "/erp_services/dashboard/to_check/check" : "/erp_services/dashboard/to_approve/approve", {
                    keys: keys,
                }, function (result) {
                    var rows;
                    var j;
                    if (!result || result.ok === false) {
                        return;
                    }
                    rows = box.querySelectorAll(".o_erp_to_approve_pick:checked");
                    for (j = 0; j < rows.length; j++) {
                        if (rows[j].closest("tr")) {
                            rows[j].closest("tr").parentNode.removeChild(rows[j].closest("tr"));
                        }
                    }
                });
            });
            $root.off("click.erpApproveReset").on("click.erpApproveReset", ".o_erp_to_approve_reset", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var box = this.closest(".o_erp_to_approve_box");
                var input = box ? box.querySelector(".o_erp_to_approve_until") : null;
                var until = input ? input.value : "";
                var isCheck = !!box && box.getAttribute("data-mode") === "check";
                if (!until) {
                    self.displayNotification({
                        title: isCheck ? "Reset Check" : "Reset Approval",
                        message: isCheck
                            ? "Set the date first. Checks on or before that date go back to To Check."
                            : "Set the date first. Approvals on or before that date go back to Done.",
                        type: "warning",
                    });
                    return;
                }
                self._erpDashboardPost(isCheck ? "/erp_services/dashboard/to_check/reset" : "/erp_services/dashboard/to_approve/reset", {
                    until_date: until,
                }, function (result) {
                    if (result && result.ok !== false) {
                        window.location.reload();
                    }
                });
            });
        },

        /**
         * To Approve Status column: manual save. Selects are enabled only in EDIT
         * mode; a change waits in window.__erpApprovePending until SAVE.
         */
        _syncToApproveStatusFields: function () {
            var editable = this._vtfListEditable();
            var pending = window.__erpApprovePending || {};
            this.$el.find(".o_erp_to_approve_status").each(function () {
                var select = this;
                var key = select.getAttribute("data-key") || "";
                var saved = select.getAttribute("data-saved") || "";
                var row = select.closest("tr");
                select.disabled = !editable;
                select.title = editable ? "Change Status, then press SAVE" : "Click EDIT, change Status, then SAVE";
                select.value = editable && pending[key] !== undefined ? pending[key] : saved;
                if (row) {
                    row.classList.toggle("o_erp_to_approve_changed", select.value !== saved);
                }
            });
        },

        /**
         * Done of activities / tasks: open the "Done: Time Spent" popup (time per row,
         * project when missing). It logs the timesheet and marks them done; when it
         * closes, the dashboard lists are rebuilt.
         */
        _erpOpenDoneTime: function (activityIds, taskIds, ticketIds) {
            var self = this;
            this._rpc({
                model: "erp.done.time.wizard",
                method: "action_open",
                args: [],
                kwargs: {activity_ids: activityIds || [], task_ids: taskIds || [], ticket_ids: ticketIds || []},
            }).then(function (action) {
                self.do_action(action, {
                    on_close: function () {
                        self._erpRefreshDashboard();
                    },
                });
            });
        },

        _erpRefreshDashboard: function () {
            var self = this;
            if (this.model === "erp.service.dashboard" && this.res_id) {
                this._rpc({
                    model: "erp.service.dashboard",
                    method: "action_refresh_live_activity_sections",
                    args: [[this.res_id]],
                }).then(function () {
                    self.trigger_up("reload");
                });
            } else {
                this.trigger_up("reload");
            }
        },

        _erpDashboardPost: function (route, params, onOk) {
            var self = this;
            this._rpc({
                route: route,
                params: params,
            }).then(function (result) {
                if (!result || result.ok === false) {
                    self.displayNotification({
                        title: "Not updated",
                        message: (result && result.message) || "Could not update the selection.",
                        type: "warning",
                    });
                }
                if (onOk) {
                    onOk(result || {});
                }
            }, function () {
                self.displayNotification({
                    title: "Not updated",
                    message: "The server did not accept this action.",
                    type: "danger",
                });
            });
        },

        _mm9IsMasterTable: function () {
            return !!(this.$el && this.$el.find(".o_mm9_wrap").length);
        },

        _bindForecastPlanFold: function () {
            var $root = this.$el.find(".o_erp_forecast_plan_board");
            var $wrap = this.$el.find(".o_erp_forecast_plan_board_wrap");
            if (!$root.length) {
                return;
            }
            var self = this;
            var applyGroup = function ($group) {
                var expanded = $group.attr("data-expanded") === "1";
                $group.toggleClass("o_erp_plan_group_folded", !expanded);
                $group.nextUntil("tr.o_erp_forecast_plan_group").each(function () {
                    var $row = $(this);
                    $row.toggle(expanded && !$row.hasClass("o_erp_plan_search_hidden"));
                });
                $group.find(".o_erp_plan_fold_icon").text(expanded ? "▾" : "▸");
            };
            var syncToggleLabel = function () {
                var anyOpen = $root.find("tr.o_erp_forecast_plan_group[data-expanded='1']:visible").length > 0;
                $wrap.find(".o_erp_forecast_plan_expand_toggle").text(
                    anyOpen ? "Collapse All" : "Expand Toggle"
                );
            };
            this._forecastPlanApplyGroup = applyGroup;
            this._forecastPlanSyncToggle = syncToggleLabel;
            $root.find("tr.o_erp_forecast_plan_group").each(function () {
                var $group = $(this);
                var bucket = $group.attr("data-bucket") || "";
                var isTodo = $group.closest("table").hasClass("o_erp_forecast_plan_todo");
                var keepOpen = isTodo ? bucket === "today" : bucket === "7";
                $group.attr("data-default-expanded", keepOpen ? "1" : "0");
                $group.attr("data-expanded", keepOpen ? "1" : "0");
                applyGroup($group);
            });
            syncToggleLabel();
            $wrap.off("click.planexpand").on("click.planexpand", ".o_erp_forecast_plan_expand_toggle", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var anyOpen = $root.find("tr.o_erp_forecast_plan_group[data-expanded='1']").length > 0;
                var next = anyOpen ? "0" : "1";
                $root.find("tr.o_erp_forecast_plan_group").attr("data-expanded", next).each(function () {
                    applyGroup($(this));
                });
                syncToggleLabel();
            });
            $wrap.off("change.planpick").on("change.planpick", ".o_erp_plan_pick_all", function () {
                var table = this.closest("table");
                if (!table) {
                    return;
                }
                var checked = this.checked;
                $(table).find("tr.o_erp_forecast_plan_row:visible .o_erp_plan_pick").prop("checked", checked);
            });
            $wrap.off("click.planupdate").on("click.planupdate", ".o_erp_plan_update_all", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var forecastId = parseInt($(this).closest(".o_erp_forecast_plan_board_wrap").attr("data-forecast-id") || "0", 10);
                if (!forecastId) {
                    return;
                }
                self._erpDashboardPost("/erp_services/forecast/plan_update", {
                    forecast_id: forecastId,
                }, function (result) {
                    if (result && result.ok !== false) {
                        self.trigger_up("reload");
                    }
                });
            });
            $wrap.off("click.planquick").on("click.planquick", ".o_erp_plan_quick_add", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var quickId = parseInt($(this).closest(".o_erp_forecast_plan_board_wrap").attr("data-forecast-id") || "0", 10);
                var section = $(this).closest(".o_erp_plan_col_actions").attr("data-section") || "receive";
                if (!quickId) {
                    return;
                }
                self._rpc({
                    model: "erp.forecast",
                    method: "action_open_quick_add",
                    args: [[quickId]],
                    kwargs: { section: section },
                }).then(function (action) {
                    if (!action) {
                        return;
                    }
                    self.do_action(action, {
                        on_close: function () {
                            self.trigger_up("reload");
                        },
                    });
                });
            });
            $wrap.off("click.planact").on("click.planact", ".o_erp_plan_done_selected, .o_erp_plan_delete_selected, .o_erp_plan_payment_done", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._forecastPlanSelectionAction($(this));
            });
            $wrap.off("click.planreset").on("click.planreset", ".o_erp_plan_reset_due", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._forecastPlanResetDueDate($(this));
            });
            $root.off("click.planfold").on("click.planfold", "tr.o_erp_forecast_plan_group", function (ev) {
                if ($(ev.target).closest("a, input, button, label").length) {
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
                var $group = $(this);
                $group.attr("data-expanded", $group.attr("data-expanded") === "1" ? "0" : "1");
                applyGroup($group);
                syncToggleLabel();
            });
            $root.off("click.planopen").on("click.planopen", "a.o_erp_forecast_plan_open", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var $a = $(this);
                var resId = parseInt($a.data("id"), 10);
                var model = $a.data("model");
                if (!resId || !model) {
                    return;
                }
                self._rpc({
                    model: model,
                    method: "get_formview_action",
                    args: [[resId]],
                }).then(function (action) {
                    if (!action) {
                        return;
                    }
                    action.target = "new";
                    self.do_action(action, {
                        on_close: function () {
                            self.trigger_up("reload");
                        },
                    });
                });
            });
            self._bindForecastPlanOriginSearch($wrap, $root);
        },

        _forecastPlanResetDueDate: function ($button) {
            var self = this;
            var forecastId = parseInt($button.closest(".o_erp_forecast_plan_board_wrap").attr("data-forecast-id") || "0", 10);
            var section = $button.closest(".o_erp_plan_col_actions").attr("data-section") || "receive";
            var pay = section === "pay";
            var today = new Date();
            var month = String(today.getMonth() + 1);
            var day = String(today.getDate());
            var todayIso;
            var $content;
            var $count;
            var $input;
            var dialog;
            if (!forecastId) {
                return;
            }
            if (month.length < 2) {
                month = "0" + month;
            }
            if (day.length < 2) {
                day = "0" + day;
            }
            todayIso = today.getFullYear() + "-" + month + "-" + day;
            $content = $("<div class='o_erp_plan_reset_due_dialog'/>");
            $count = $("<p class='mb-2'/>").text("Checking rows...");
            $content.append($count);
            $content.append($("<label class='mb-0'/>").text("Date"));
            $input = $("<input type='date' class='form-control o_erp_plan_reset_due_input mt-1'/>").val(todayIso);
            $content.append($input);
            function paintCount() {
                var paidDate = $input.val();
                if (!paidDate) {
                    $count.text("Choose a date.");
                    return;
                }
                self._erpDashboardPost("/erp_services/forecast/plan_reset_backlog_preview", {
                    forecast_id: forecastId,
                    paid_date: paidDate,
                    section: section,
                }, function (result) {
                    var count = (result && result.count) || 0;
                    $count.text(count + (pay
                        ? " rows due on or before this date will be marked paid. Later rows stay."
                        : " rows due on or before this date will be invoiced and paid. Later rows stay."));
                    $count.toggleClass("text-warning", !count);
                });
            }
            $input.on("change", paintCount);
            dialog = new Dialog(this, {
                title: "Reset Backlog",
                size: "small",
                $content: $content,
                buttons: [
                    {
                        text: "Close",
                        classes: "btn-secondary",
                        close: true,
                    },
                    {
                        text: "Apply",
                        classes: "btn-primary",
                        click: function () {
                            var paidDate = dialog.$el.find(".o_erp_plan_reset_due_input").val();
                            var paidTotal = 0;
                            var skipIds = [];
                            if (!paidDate || dialog._erpBacklogRunning) {
                                return;
                            }
                            dialog._erpBacklogRunning = true;
                            function finish(note) {
                                dialog._erpBacklogRunning = false;
                                if (note) {
                                    $count.text(note);
                                }
                                dialog.close();
                                self.trigger_up("reload");
                            }
                            function runBatch() {
                                self._rpc({
                                    route: "/erp_services/forecast/plan_reset_due_date",
                                    params: {
                                        forecast_id: forecastId,
                                        rows: [],
                                        paid_date: paidDate,
                                        limit: 8,
                                        skip_ids: skipIds,
                                        section: section,
                                    },
                                }).then(function (result) {
                                    var failed;
                                    if (!result || result.ok === false) {
                                        finish((result && result.message) || "Stopped. Saved batches stay.");
                                        return;
                                    }
                                    paidTotal += result.count || 0;
                                    failed = result.skip_ids || [];
                                    failed.forEach(function (lineId) {
                                        if (skipIds.indexOf(lineId) < 0) {
                                            skipIds.push(lineId);
                                        }
                                    });
                                    if ((result.remaining || 0) > 0) {
                                        $count.text("Paid " + paidTotal + ". " + result.remaining + " left.");
                                        runBatch();
                                        return;
                                    }
                                    finish("Paid " + paidTotal + ". Done.");
                                }, function () {
                                    finish("Stopped. Saved batches stay. The server did not accept the last batch.");
                                });
                            }
                            $count.text("Starting...");
                            runBatch();
                        },
                    },
                ],
            });
            dialog.open();
            dialog.opened(function () {
                var $box = dialog.$modal.find(".modal-dialog");
                $box.removeClass("modal-lg modal-xl").css({
                    width: "340px",
                    maxWidth: "340px",
                    marginLeft: "auto",
                    marginRight: "auto",
                });
                dialog.$modal.find(".modal-footer").css({
                    display: "flex",
                    flexWrap: "nowrap",
                    justifyContent: "flex-start",
                    gap: "8px",
                });
                dialog.$modal.find(".modal-footer .btn").css({
                    width: "auto",
                    flex: "0 0 auto",
                });
                paintCount();
            });
        },

        _forecastPlanSelectionAction: function ($button) {
            var self = this;
            var $col = $button.closest(".o_erp_forecast_plan_col");
            var $picks = $col.find(".o_erp_plan_pick:checked");
            var isDelete = $button.hasClass("o_erp_plan_delete_selected");
            var isPaid = $button.hasClass("o_erp_plan_payment_done");
            var forecastId;
            var rows;
            var activityIds = [];
            var taskIds = [];
            var actionKey;
            var pending = 0;
            function finish() {
                pending -= 1;
                if (pending > 0) {
                    return;
                }
                self.trigger_up("reload");
            }
            if (!$picks.length) {
                return;
            }
            if (isDelete && !window.confirm("Delete selected?")) {
                return;
            }
            if (isPaid || (isDelete && !$col.hasClass("o_erp_forecast_plan_col_todo"))) {
                forecastId = parseInt($button.closest(".o_erp_forecast_plan_board_wrap").attr("data-forecast-id") || "0", 10);
                rows = [];
                $picks.each(function () {
                    var planLine = parseInt(this.getAttribute("data-plan-line") || "0", 10);
                    var resId = parseInt(this.getAttribute("data-id") || "0", 10);
                    var due = this.getAttribute("data-date") || "";
                    if (!planLine && !resId) {
                        return;
                    }
                    rows.push({
                        model: this.getAttribute("data-model") || "",
                        res_id: resId,
                        date: due,
                        amount: parseFloat(this.getAttribute("data-amount") || "0") || 0,
                        plan_line_id: planLine,
                    });
                });
                if (!forecastId || !rows.length) {
                    return;
                }
                self._erpDashboardPost(
                    isPaid ? "/erp_services/forecast/plan_payment_done" : "/erp_services/forecast/plan_delete",
                    {
                        forecast_id: forecastId,
                        rows: rows,
                    },
                    function (result) {
                        if (result && result.ok !== false) {
                            self.trigger_up("reload");
                        }
                    }
                );
                return;
            }
            actionKey = isDelete ? "delete" : "done";
            $picks.each(function () {
                var id = parseInt(this.getAttribute("data-id") || "0", 10);
                if (!id) {
                    return;
                }
                if (this.getAttribute("data-model") === "mail.activity") {
                    activityIds.push(id);
                } else if (this.getAttribute("data-model") === "project.task") {
                    taskIds.push(id);
                }
            });
            if (activityIds.length) {
                pending += 1;
            }
            if (taskIds.length) {
                pending += 1;
            }
            if (!pending) {
                return;
            }
            if (activityIds.length) {
                self._erpDashboardPost("/erp_services/planning/activity/bulk_action", {
                    activity_ids: activityIds,
                    action_key: actionKey,
                }, function () {
                    finish();
                });
            }
            if (taskIds.length) {
                self._erpDashboardPost("/erp_services/planning/task/bulk_action", {
                    task_ids: taskIds,
                    action_key: actionKey,
                }, function () {
                    finish();
                });
            }
        },

        _forecastPlanRecordId: function () {
            if (this.record && this.record.res_id) {
                return this.record.res_id;
            }
            var w = this;
            while (w) {
                if (w.state && w.state.res_id && w.state.model === "erp.forecast") {
                    return w.state.res_id;
                }
                w = w.getParent && w.getParent();
            }
            return false;
        },

        _bindForecastPlanOriginSearch: function ($wrap, $root) {
            var self = this;
            var $action = this.$el.closest(".o_action");
            var $toolbar = $wrap.find(".o_erp_forecast_plan_toolbar");
            var $boardInput = $toolbar.find(".o_erp_forecast_plan_origin_input");
            if (!$boardInput.length) {
                $boardInput = $(
                    '<input type="search" class="o_erp_forecast_plan_origin_input" ' +
                    'placeholder="Search both tables…" autocomplete="off"/>'
                );
                $toolbar.prepend($boardInput);
            } else {
                $boardInput.removeClass("cpa_forecast_global_search_input");
                $boardInput.attr("placeholder", "Search both tables…");
            }
            var applyFrom = function (value, source) {
                var text = (value || "").toString();
                var $cpInput = $action.find(".o_control_panel .cpa_forecast_global_search_input").first();
                if ($cpInput.length) {
                    $cpInput.attr("placeholder", "Search both tables…");
                    if (!source || source !== $cpInput[0]) {
                        $cpInput.val(text);
                    }
                }
                if (!source || source !== $boardInput[0]) {
                    $boardInput.val(text);
                }
                $action.find(".o_erp_plan_task_live_list").attr("hidden", "hidden").empty();
                self._filterForecastPlanRows($root, text);
            };
            $action.off("input.cpaPlanTaskSearch")
                .on("input.cpaPlanTaskSearch", ".o_control_panel .cpa_forecast_global_search_input", function () {
                    applyFrom($(this).val(), this);
                });
            $boardInput.off("input.cpaPlanBoardSearch").on("input.cpaPlanBoardSearch", function () {
                applyFrom($(this).val(), this);
            });
            var $cpNow = $action.find(".o_control_panel .cpa_forecast_global_search_input").first();
            var seed = (($cpNow.val && $cpNow.val()) || $boardInput.val() || "").toString();
            if (seed) {
                applyFrom(seed, null);
            }
            var pullLateSearch = function () {
                if (!self.$el || !$root.closest("body").length) {
                    return;
                }
                var $late = $action.find(".o_control_panel .cpa_forecast_global_search_input").first();
                if (!$late.length) {
                    return;
                }
                $late.attr("placeholder", "Search both tables…");
                var lateVal = ($late.val() || "").toString();
                if (lateVal !== ($boardInput.val() || "").toString()) {
                    applyFrom(lateVal, null);
                }
            };
            setTimeout(pullLateSearch, 0);
            setTimeout(pullLateSearch, 300);
        },

        _planTextMatches: function (text, needle) {
            var words = (needle || "").toLowerCase().split(/\s+/).filter(function (word) {
                return !!word;
            });
            if (!words.length) {
                return true;
            }
            text = (text || "").toLowerCase();
            for (var i = 0; i < words.length; i++) {
                if (text.indexOf(words[i]) === -1) {
                    return false;
                }
            }
            return true;
        },

        _filterForecastPlanRows: function ($root, kw) {
            var needle = (kw || "").toLowerCase().trim();
            var self = this;
            var apply = this._forecastPlanApplyGroup;
            if (!$root || !$root.length || !apply) {
                return;
            }
            $root.find("tr.o_erp_forecast_plan_group").each(function () {
                var $g = $(this);
                var $rows = $g.nextUntil("tr.o_erp_forecast_plan_group").filter("tr.o_erp_forecast_plan_row");
                if (!$g.attr("data-count-original")) {
                    $g.attr("data-count-original", $g.find(".o_erp_plan_count").text());
                }
                if (!needle) {
                    $g.removeClass("o_erp_plan_search_hidden");
                    $rows.removeClass("o_erp_plan_search_hidden");
                    var restore = $g.attr("data-expanded-before-search");
                    if (restore === undefined) {
                        restore = $g.attr("data-default-expanded") || "0";
                    }
                    $g.attr("data-expanded", restore);
                    $g.removeAttr("data-expanded-before-search");
                    $g.find(".o_erp_plan_count").text($g.attr("data-count-original"));
                    apply($g);
                    return;
                }
                if ($g.attr("data-expanded-before-search") === undefined) {
                    $g.attr("data-expanded-before-search", $g.attr("data-expanded") || "0");
                }
                var labelText = $g.attr("data-search-label");
                if (!labelText) {
                    labelText = ($g.children("td").first().text() || "").replace(/\(\s*\d[\d,]*\s*\)\s*$/, " ");
                    $g.attr("data-search-label", labelText);
                }
                var labelHit = self._planTextMatches(labelText, needle);
                var visible = 0;
                $rows.each(function () {
                    var $tr = $(this);
                    var match = labelHit || self._planTextMatches($tr.text(), needle);
                    $tr.toggleClass("o_erp_plan_search_hidden", !match);
                    if (match) {
                        visible += 1;
                    }
                });
                if (visible || (labelHit && !$rows.length)) {
                    $g.removeClass("o_erp_plan_search_hidden");
                    $g.attr("data-expanded", "1");
                    apply($g);
                    $g.find(".o_erp_plan_count").text(String(visible));
                } else {
                    $g.attr("data-expanded", "0");
                    apply($g);
                    $g.addClass("o_erp_plan_search_hidden");
                }
            });
            if (this._forecastPlanSyncToggle) {
                this._forecastPlanSyncToggle();
            }
        },

        _searchForecastPlanOrigin: function ($drop, kw) {
            if (!$drop || !$drop.length) {
                return;
            }
            kw = (kw || "").trim();
            if (kw.length < 1) {
                $drop.empty().attr("hidden", "hidden");
                return;
            }
            var forecastId = this._forecastPlanRecordId() || this.res_id;
            if (!forecastId) {
                $drop.empty().removeAttr("hidden")
                    .html("<div class='o_erp_plan_task_live_hit'>Forecast not loaded</div>");
                return;
            }
            var seq = (this._cpaPlanSearchSeq = (this._cpaPlanSearchSeq || 0) + 1);
            var self = this;
            this._rpc({
                model: "erp.forecast",
                method: "search_origin_tasks_for_plan",
                args: [[forecastId], kw],
            }).then(function (rows) {
                if (seq !== self._cpaPlanSearchSeq) {
                    return;
                }
                $drop.empty();
                if (!rows || !rows.length) {
                    $drop.append($("<div class='o_erp_plan_task_live_hit'/>").text("No task matches"));
                } else {
                    _.each(rows, function (row) {
                        $drop.append(
                            $("<div class='o_erp_plan_task_live_hit'/>")
                                .attr("data-task-id", row.id)
                                .text(row.name + (row.partner ? " · " + row.partner : ""))
                        );
                    });
                }
                $drop.removeAttr("hidden");
            });
        },

        _openForecastPlanForOriginTask: function (taskId) {
            var forecastId = this._forecastPlanRecordId();
            if (!forecastId) {
                return;
            }
            var self = this;
            this._rpc({
                model: "erp.forecast",
                method: "action_open_origin_task_plan",
                args: [[forecastId], taskId],
            }).then(function (action) {
                if (!action) {
                    return;
                }
                self.do_action(action, {
                    on_close: function () {
                        self.trigger_up("reload");
                    },
                });
            });
        },

        _mm9Controller: function () {
            var w = this;
            while (w) {
                if (
                    w.modelName === "erp.service.monthly.master.wizard" &&
                    typeof w._mm9DeleteRecord === "function"
                ) {
                    return w;
                }
                w = w.getParent && w.getParent();
            }
            return null;
        },

        _mm9WizardId: function () {
            var ctrl = this._mm9Controller();
            if (ctrl && ctrl._mm9WizardId) {
                return ctrl._mm9WizardId();
            }
            if (this.record && this.record.res_id) {
                return this.record.res_id;
            }
            var w = this;
            while (w) {
                if (w.state && w.state.res_id && w.state.model === "erp.service.monthly.master.wizard") {
                    return w.state.res_id;
                }
                w = w.getParent && w.getParent();
            }
            return false;
        },

        _mm9BindInteractions: function () {
            if (!this._mm9IsMasterTable()) {
                return;
            }
            var self = this;
            var root = this.el;
            if (!root) {
                return;
            }

            if (this._mm9NativeClickHandler) {
                root.removeEventListener("click", this._mm9NativeClickHandler, true);
            }

            this._mm9NativeClickHandler = function (ev) {
                var t = ev.target;
                if (t && t.nodeType === 3) {
                    t = t.parentElement;
                }
                if (!t || !t.closest) {
                    return;
                }

                var deleteBtn = t.closest(".o_mm9_delete_btn");
                var cancelBtn = t.closest(".o_mm9_cancel_btn");
                var removeBtn = t.closest(".o_mm9_remove_btn");
                var createBtn = t.closest(".o_mm9_row_create_btn");
                var arrowBtn = t.closest(".o_mm9_arrow_btn");
                var missedBtn = t.closest(".o_mm9_missed_btn");
                var toolbarBtn = t.closest(".o_mm9_create_pending_orders_btn");
                var compactBtn = t.closest(".o_mm9_compact_view_btn");
                var fullWindowBtn = t.closest(".o_mm9_full_window_btn");
                var bulkDeleteBtn = t.closest(".o_mm9_bulk_delete_btn");
                var bulkCancelBtn = t.closest(".o_mm9_bulk_cancel_btn");
                var bulkArchiveBtn = t.closest(".o_mm9_bulk_archive_btn");
                var bulkRemoveBtn = t.closest(".o_mm9_bulk_remove_btn");
                var btn =
                    deleteBtn ||
                    cancelBtn ||
                    removeBtn ||
                    createBtn ||
                    arrowBtn ||
                    missedBtn ||
                    toolbarBtn ||
                    compactBtn ||
                    fullWindowBtn ||
                    bulkDeleteBtn ||
                    bulkCancelBtn ||
                    bulkArchiveBtn ||
                    bulkRemoveBtn;
                if (!btn || !root.contains(btn)) {
                    return;
                }

                ev.preventDefault();
                ev.stopPropagation();
                if (ev.stopImmediatePropagation) {
                    ev.stopImmediatePropagation();
                }

                var ctrl = self._mm9Controller();
                if (compactBtn) {
                    if (ctrl && ctrl._mm9ToggleCompactView) {
                        ctrl._mm9ToggleCompactView();
                    }
                    return;
                }
                if (fullWindowBtn) {
                    if (ctrl && ctrl._mm9ToggleFullWindow) {
                        ctrl._mm9ToggleFullWindow();
                    }
                    return;
                }
                if (deleteBtn) {
                    if (ctrl) {
                        ctrl._mm9DeleteRecord(deleteBtn);
                    } else {
                        self._mm9ActionDirect("delete", deleteBtn);
                    }
                    return;
                }
                if (cancelBtn) {
                    if (ctrl) {
                        ctrl._mm9CancelRecord(cancelBtn);
                    } else {
                        self._mm9ActionDirect("cancel", cancelBtn);
                    }
                    return;
                }
                if (removeBtn) {
                    if (ctrl) {
                        ctrl._mm9RemoveRecord(removeBtn);
                    } else {
                        self._mm9ActionDirect("remove", removeBtn);
                    }
                    return;
                }
                if (bulkDeleteBtn || bulkCancelBtn || bulkArchiveBtn || bulkRemoveBtn) {
                    var bulkAction = bulkDeleteBtn
                        ? "delete"
                        : bulkCancelBtn
                        ? "cancel"
                        : bulkArchiveBtn
                        ? "archive"
                        : "remove";
                    if (ctrl && ctrl._mm9BulkAction) {
                        ctrl._mm9BulkAction(bulkAction);
                    }
                    return;
                }
                if (createBtn) {
                    if (ctrl && ctrl._mm9CreateRowPendingOrders) {
                        ctrl._mm9CreateRowPendingOrders(createBtn);
                    }
                    return;
                }
                if (arrowBtn) {
                    if (ctrl && ctrl._mm9OpenCreateOrderWizard) {
                        var scopeInfo = ctrl._mm9ResolveScopeFromEl
                            ? ctrl._mm9ResolveScopeFromEl(arrowBtn)
                            : {scopeId: false, scopeName: ""};
                        ctrl._mm9OpenCreateOrderWizard({
                            contractId: arrowBtn.getAttribute("data-contract-id"),
                            dateStr: arrowBtn.getAttribute("data-date"),
                            amount: arrowBtn.getAttribute("data-amount"),
                            consecutiveEmpty: arrowBtn.getAttribute("data-consecutive-empty"),
                            scopeId: scopeInfo.scopeId || arrowBtn.getAttribute("data-scope-id"),
                            scopeName: scopeInfo.scopeName || arrowBtn.getAttribute("data-scope-name") || "",
                            sourceEl: arrowBtn,
                        });
                    }
                    return;
                }
                if (missedBtn) {
                    if (ctrl && ctrl._mm9CreateSinglePendingOrderWizard) {
                        ctrl._mm9CreateSinglePendingOrderWizard(missedBtn);
                    }
                    return;
                }
                if (toolbarBtn) {
                    if (ctrl && ctrl._mm9CreateAllPendingOrdersWizard) {
                        ctrl._mm9CreateAllPendingOrdersWizard();
                    }
                }
            };

            // Capture on the field root so full-page and popup both work,
            // even if outer FormController listeners miss the click.
            root.addEventListener("click", this._mm9NativeClickHandler, true);

            var ctrl = this._mm9Controller();
            if (ctrl && ctrl._mm9ApplyUiPrefs) {
                ctrl._mm9ApplyUiPrefs();
            }
        },

        _mm9ActionDirect: function (action, btn) {
            var self = this;
            var model = btn.getAttribute("data-model");
            var resId = parseInt(btn.getAttribute("data-res-id"), 10);
            var wizardId = this._mm9WizardId();
            if (!model || !resId || !wizardId) {
                this.displayNotification({
                    title: "Error",
                    message: "Missing record id for " + action + ".",
                    type: "danger",
                });
                return;
            }
            var method = {
                delete: "action_delete_record",
                cancel: "action_cancel_record",
                remove: "action_remove_record",
            }[action];
            var messages = {
                delete: "Are you sure you want to delete this record from the database?",
                cancel: "Are you sure you want to cancel this document?",
                remove: "Remove this record from the Master Table view? (document is kept)",
            };
            Dialog.confirm(this, messages[action], {
                confirm_callback: function () {
                    self._rpc({
                        model: "erp.service.monthly.master.wizard",
                        method: method,
                        args: [[wizardId], model, resId],
                    }).then(function (result) {
                        if (result === true) {
                            var ctrl = self._mm9Controller();
                            if (ctrl && ctrl._mm9ReloadKeepPlace) {
                                return ctrl._mm9ReloadKeepPlace();
                            }
                            self.trigger_up("reload");
                        } else {
                            self.displayNotification({
                                title: "Error",
                                message: typeof result === "string" ? result : "Action failed.",
                                type: "danger",
                            });
                        }
                    });
                },
            });
        },
    });

    if (!fieldRegistry.contains("erp_readonly_html")) {
        fieldRegistry.add("erp_readonly_html", FieldErpReadonlyHtml);
    }
});

