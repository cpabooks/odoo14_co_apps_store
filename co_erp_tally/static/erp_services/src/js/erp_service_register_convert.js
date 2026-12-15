odoo.define("co_erp_tally.erp_services.register_convert", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var core = require("web.core");
    var _t = core._t;

    var SHELL_HIERARCHY_CONVERT_ITEMS = [
        {label: _t("L1 — CRM"), target: "crm"},
        {label: _t("L2 — Project"), target: "project"},
        {label: _t("L3 — Task"), target: "task"},
        {label: _t("L4 — CPT Cont. AMC"), target: "cpt_register"},
        {label: _t("L5 — CPT Cont. Order"), target: "cpt_cont_order"},
        {label: _t("L6 — Activity"), target: "activity"},
    ];
    var CPT_CONVERT_ITEMS = SHELL_HIERARCHY_CONVERT_ITEMS;
    var SPT_CONVERT_ITEMS = [
        {label: _t("L1 — SPT Register (Expense)"), target: "spt_register"},
        {label: _t("L2 — SPT Cont. Order (SPO)"), target: "spt_cont_order"},
        {label: _t("L3 SPT Bills"), target: "spt_bill"},
        {label: _t("L4 SPT Payments"), target: "spt_payment"},
    ];

    var SHELL_VIEW_DROPDOWN_ITEMS = [
        {label: _t("L1 — CRM"), method: "action_cpabooks_shell_open_l1_crm"},
        {label: _t("L2 — Project"), method: "action_cpabooks_shell_open_l3_project"},
        {label: _t("L3 — Task"), method: "action_cpabooks_shell_open_l4_task"},
        {label: _t("L4 — CPT Cont. AMC"), method: "action_cpabooks_shell_open_l2_register"},
        {label: _t("L5 — CPT Cont. Order"), method: "action_cpabooks_shell_open_cont_orders"},
        {label: _t("L6 — Activity"), method: "action_cpabooks_shell_open_l5_activity"},
    ];
    var TASK_HEADER_CONVERT_ITEMS = [
        {label: _t("Start"), method: "action_cpabooks_header_start"},
        {label: _t("Create Sales Order"), method: "action_cpabooks_header_create_sale_order"},
        {label: _t("Correct Task Name"), method: "action_correct_task_name"},
        {label: _t("CPT - Create"), method: "action_cpt_create_contract_step"},
        {label: _t("Cancel All & Archive"), method: "action_cpabooks_cancel_all_archive"},
        {label: _t("Cancel All & Delete"), method: "action_cpabooks_cancel_all_delete"},
        {label: _t("Payment Follow Up"), method: "action_payment_followup"},
    ];
    var CPT_HEADER_CONVERT_ITEMS = [
        {label: _t("Auto Create from Tasks"), method: "action_sync_contracts_from_tasks"},
        {label: _t("Generate Billing Schedule"), method: "action_generate_schedule"},
        {label: _t("Regenerate Billing Schedule"), method: "action_regenerate_schedule"},
        {label: _t("Create-Cont.Order"), method: "action_create_contract_orders"},
        {label: _t("L6- Create Invoice"), method: "action_create_invoice"},
        {label: _t("CPT-Create Payment"), method: "action_create_payment"},
        {label: _t("Open Invoices"), method: "action_open_invoices"},
        {label: _t("L6- Create Activity"), method: "action_create_activity"},
        {label: _t("L3- Create Task"), method: "action_create_task_from_cpt"},
        {label: _t("Cancel All & Archive"), method: "action_cpabooks_cancel_all_archive"},
        {label: _t("Cancel All & Delete"), method: "action_cpabooks_cancel_all_delete"},
        {label: _t("Payment Follow Up"), method: "action_payment_followup"},
    ];
    var ACTIVITY_HEADER_CONVERT_ITEMS = [
        {label: _t("Cancel All & Archive"), method: "action_cpabooks_cancel_all_archive"},
        {label: _t("Cancel All & Delete"), method: "action_cpabooks_cancel_all_delete"},
    ];
    var HEADER_CONVERT_BY_MODEL = {
        "project.task": TASK_HEADER_CONVERT_ITEMS,
        "erp.service.contract": CPT_HEADER_CONVERT_ITEMS,
        "mail.activity": ACTIVITY_HEADER_CONVERT_ITEMS,
    };

    var REGISTER_CONVERT = {
        "erp.service.spt": {
            dropdownId: "o_erp_spt_convert_dropdown",
            rpcMethod: "action_cpabooks_spt_convert_to",
            naTargets: ["spt_register", "spt_bill", "spt_payment"],
            items: SPT_CONVERT_ITEMS,
        },
        "erp.service.contract": {
            dropdownId: "o_erp_cpt_convert_dropdown",
            rpcMethod: "action_cpabooks_convert_to",
            naTargets: ["cpt_register"],
            items: SHELL_HIERARCHY_CONVERT_ITEMS,
        },
        "erp.service.spt.line": {
            dropdownId: "o_erp_spt_cont_order_convert_dropdown",
            rpcMethod: "action_cpabooks_spt_line_convert_to",
            naTargets: ["spt_register", "spt_cont_order"],
            items: SPT_CONVERT_ITEMS,
        },
        "erp.service.contract.line": {
            dropdownId: "o_erp_cpt_cont_order_convert_dropdown",
            rpcMethod: "action_cpabooks_convert_to",
            naTargets: ["cpt_register", "cpt_cont_order"],
            items: SHELL_HIERARCHY_CONVERT_ITEMS,
        },
        "project.task": {
            dropdownId: "o_erp_task_convert_dropdown",
            rpcMethod: "action_cpabooks_convert_to",
            naTargets: ["task"],
            items: SHELL_HIERARCHY_CONVERT_ITEMS,
        },
        "project.project": {
            dropdownId: "o_erp_project_convert_dropdown",
            rpcMethod: "action_cpabooks_convert_to",
            naTargets: ["project"],
            items: SHELL_HIERARCHY_CONVERT_ITEMS,
        },
        "mail.activity": {
            dropdownId: "o_erp_activity_convert_dropdown",
            rpcMethod: "action_cpabooks_convert_to",
            naTargets: ["activity"],
            items: SHELL_HIERARCHY_CONVERT_ITEMS,
        },
    };

    var SPT_RESET_BUTTON_ID = "o_erp_spt_reset_button";
    var TASK_STATE_BAR_ID = "o_erp_task_state_bar";
    // Same short list as everywhere else: Pending / In Progress / Done / Cancelled (Hold counts as In Progress).
    var TASK_STATE_LABELS = [
        ["todo", "Pending"],
        ["in_progress", "In Progress"],
        ["done", "Done"],
        ["cancelled", "Cancelled"],
    ];
    var TASK_STATE_STAGE_NAMES = {
        todo: ["To Do", "1. To Do", "Todo", "Pending"],
        in_progress: ["In Progress"],
        done: ["Done", "Completed", "Complete"],
        cancelled: ["Cancelled", "Canceled"],
    };

    function getConvertConfig(modelName) {
        return REGISTER_CONVERT[modelName] || null;
    }

    FormController.include({
        start: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                if (self.modelName === "mail.activity" && self.el && !self._erpDoneHooked) {
                    self._erpDoneHooked = true;
                    self.el.addEventListener("click", function (ev) { self._erpActivityDoneClick(ev); }, true);
                }
            });
        },

        // Done from inside the activity form (Mark as Done, Done & Schedule / Launch Next, status bar Done)
        // opens Done: Time Spent first, like the dashboard (Abdus 2026-12-12).
        _erpActivityDoneClick: function (ev) {
            var target = ev.target.closest(
                "button[name='action_launch_feedback_wizard'], button[name='action_done_schedule_next'], " +
                ".o_statusbar_status button[data-value='done'], .o_statusbar_status [data-value='done']");
            if (!target || !this.el.contains(target)) {
                return;
            }
            var recordId = this._getRegisterConvertRecordId();
            if (!recordId) {
                return;
            }
            var state = this.renderer && this.renderer.state && this.renderer.state.data;
            if (state && (state.state === "done" || state.cpabooks_step === "done")) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            ev.stopImmediatePropagation();
            var self = this;
            var scheduleNext = target.getAttribute("name") === "action_done_schedule_next";
            var open = function () {
                return self._rpc({
                    model: "erp.done.time.wizard",
                    method: "action_open",
                    args: [],
                    kwargs: {activity_ids: [recordId], task_ids: [], schedule_next: scheduleNext},
                }).then(function (action) {
                    return self.do_action(action, {
                        on_close: function () { return self.reload(); },
                    });
                });
            };
            var dirty = this.model && this.model.isDirty && this.model.isDirty(this.handle) && this.saveRecord;
            return dirty ? this.saveRecord().then(open) : open();
        },

        do_action: function (action, options) {
            options = options || {};
            if (action && action.flags && action.flags.clear_breadcrumbs) {
                options.clear_breadcrumbs = true;
            }
            return this._super.apply(this, arguments);
        },

        _getRegisterConvertRecordId: function () {
            var state = this.renderer && this.renderer.state;
            if (state && state.res_id) {
                return state.res_id;
            }
            var hash = window.location.hash || "";
            var match = hash.match(/(?:^|[&?])id=(\d+)/);
            return match ? parseInt(match[1], 10) : false;
        },

        _findRegisterConvertButtonBar: function () {
            var panels = document.querySelectorAll(".o_action_manager .o_control_panel, .o_control_panel");
            var panel = panels.length ? panels[panels.length - 1] : null;
            if (!panel) {
                return null;
            }
            return panel.querySelector(".o_cp_buttons") || panel.querySelector(".o_cp_left") || panel;
        },

        _removeRegisterConvertDropdown: function (dropdownId) {
            var el = document.getElementById(dropdownId);
            if (el && el.parentNode) {
                el.parentNode.removeChild(el);
            }
        },

        _removeRegisterResetButton: function () {
            var el = document.getElementById(SPT_RESET_BUTTON_ID);
            if (el && el.parentNode) {
                el.parentNode.removeChild(el);
            }
        },

        _openRegisterReset: function () {
            var self = this;
            var recordId = this._getRegisterConvertRecordId();
            if (!recordId) {
                return $.when();
            }
            var message = _t(
                "Reset clears amounts and dates and removes cont orders from this register. L2 cont order list is unchanged. Continue?"
            );
            if (!window.confirm(message)) {
                return $.when();
            }
            function runReset() {
                return self._rpc({
                    model: self.modelName,
                    method: "action_reset_spt_register",
                    args: [[recordId]],
                }).then(function (action) {
                    if (action && action.tag === "reload") {
                        return self.reload();
                    }
                    if (action) {
                        return self.do_action(action);
                    }
                    return self.reload();
                });
            }
            if (this.saveRecord && this.canBeSaved && this.canBeSaved()) {
                return this.saveRecord().then(runReset);
            }
            return runReset();
        },

        _renderRegisterResetButton: function (insertAfter) {
            if (this.modelName !== "erp.service.spt" || !insertAfter || !insertAfter.parentNode) {
                this._removeRegisterResetButton();
                return;
            }
            if (!this._getRegisterConvertRecordId()) {
                this._removeRegisterResetButton();
                return;
            }
            this._removeRegisterResetButton();
            var btn = document.createElement("button");
            btn.id = SPT_RESET_BUTTON_ID;
            btn.type = "button";
            btn.className = "btn btn-secondary o_erp_spt_reset_button";
            btn.textContent = _t("Reset");
            var self = this;
            btn.addEventListener("click", function (event) {
                event.preventDefault();
                self._openRegisterReset();
            });
            if (insertAfter.nextSibling) {
                insertAfter.parentNode.insertBefore(btn, insertAfter.nextSibling);
            } else {
                insertAfter.parentNode.appendChild(btn);
            }
        },

        _openRegisterConvertAction: function (config, targetType) {
            var self = this;
            function runConvert() {
                var recordId = self._getRegisterConvertRecordId();
                if (!recordId) {
                    return $.when();
                }
                var rpcArgs = [[recordId], targetType];
                var rpcMethod = config.rpcMethod;
                if (
                    targetType === "task" &&
                    (self.modelName === "project.project" || self.modelName === "project.task")
                ) {
                    rpcMethod = "action_cpabooks_shell_create_task";
                    rpcArgs = [[recordId]];
                }
                return self._rpc({
                    model: self.modelName,
                    method: rpcMethod,
                    args: rpcArgs,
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

        _hideTaskFormChrome: function () {
            var hideHeaderButtons = this.modelName === "project.task" || this.modelName === "erp.service.contract";
            if (!hideHeaderButtons) {
                return;
            }
            // Only touch this controller's own form; a delayed call must never hide another view's header.
            var form = this.el;
            if (!form || !form.isConnected || !form.classList.contains("o_form_view")) {
                return;
            }
            form.classList.add("o_cpabooks_hide_header_buttons");
            form.querySelectorAll(".o_form_statusbar, header").forEach(function (bar) {
                bar.style.setProperty("display", "none", "important");
            });
            form.querySelectorAll(".o_cpabooks_process_rail, .o_cpabooks_unified_smart_nav").forEach(function (el) {
                el.style.display = "none";
            });
        },

        _erpTaskStageName: function () {
            var data = this.renderer && this.renderer.state && this.renderer.state.data;
            var stage = data && data.stage_id;
            if (stage && stage.data) {
                return stage.data.display_name || stage.data.name || "";
            }
            var form = this.el;
            if (!form) {
                return "";
            }
            var nodes = form.querySelectorAll('.o_field_widget[name="stage_id"]');
            var text = "";
            for (var i = 0; i < nodes.length; i++) {
                var value = (nodes[i].textContent || "").replace(/\s+/g, " ").trim();
                if (value) {
                    text = value;
                }
            }
            return text;
        },

        _erpTaskHeaderStateKey: function () {
            var name = (this._erpTaskStageName() || "").toLowerCase();
            if (name.indexOf("cancel") >= 0) {
                return "cancelled";
            }
            if (name.indexOf("done") >= 0 || name.indexOf("complete") >= 0) {
                return "done";
            }
            if (name.indexOf("progress") >= 0 || name.indexOf("hold") >= 0 || name.indexOf("follow") >= 0) {
                return "in_progress";
            }
            return "todo";
        },

        _removeTaskStateBar: function () {
            var self = this;
            document.querySelectorAll(".o_erp_task_state_bar").forEach(function (bar) {
                if (bar._erpTaskOwner === self && bar.parentNode) {
                    bar.parentNode.removeChild(bar);
                }
            });
            this._erpTaskStateBar = null;
        },

        _loadErpTaskStages: function () {
            var self = this;
            if (self._erpTaskStages) {
                return Promise.resolve(self._erpTaskStages);
            }
            if (self._erpTaskStagesDef) {
                return self._erpTaskStagesDef;
            }
            var names = [];
            Object.keys(TASK_STATE_STAGE_NAMES).forEach(function (key) {
                TASK_STATE_STAGE_NAMES[key].forEach(function (name) {
                    names.push(name);
                });
            });
            self._erpTaskStagesDef = self._rpc({
                model: "project.task.type",
                method: "search_read",
                domain: [["name", "in", names]],
                fields: ["name"],
                limit: 40,
                orderBy: [{name: "sequence", asc: true}, {name: "id", asc: true}],
            }).then(function (rows) {
                self._erpTaskStages = rows || [];
                return self._erpTaskStages;
            });
            return self._erpTaskStagesDef;
        },

        _erpTaskStateStageId: function (key) {
            var wanted = TASK_STATE_STAGE_NAMES[key] || [];
            var rows = this._erpTaskStages || [];
            for (var i = 0; i < wanted.length; i++) {
                var name = wanted[i].toLowerCase();
                for (var j = 0; j < rows.length; j++) {
                    if ((rows[j].name || "").toLowerCase() === name) {
                        return rows[j].id;
                    }
                }
            }
            return false;
        },

        _erpSetTaskHeaderState: function (key) {
            var self = this;
            var recordId = this._getRegisterConvertRecordId();
            var bar = this._erpTaskStateBar;
            if (!recordId || !TASK_STATE_STAGE_NAMES[key]) {
                return;
            }
            if (bar) {
                bar.setAttribute("data-busy", "1");
            }
            if (key === "done") {
                // Done asks Time Spent first (timesheet), like the dashboard and the chatter.
                var openDone = function () {
                    return self._rpc({
                        model: "erp.done.time.wizard",
                        method: "action_open",
                        args: [],
                        kwargs: {activity_ids: [], task_ids: [recordId]},
                    }).then(function (action) {
                        if (bar) {
                            bar.removeAttribute("data-busy");
                        }
                        return self.do_action(action, {
                            on_close: function () {
                                return self.reload();
                            },
                        });
                    });
                };
                var dirty = self.model && self.model.isDirty && self.model.isDirty(self.handle) && self.saveRecord;
                (dirty ? self.saveRecord().then(openDone) : openDone()).then(undefined, function () {
                    if (bar) {
                        bar.removeAttribute("data-busy");
                    }
                });
                return;
            }
            this._loadErpTaskStages().then(function () {
                var vals = {state: key};
                var stageId = self._erpTaskStateStageId(key);
                if (stageId) {
                    vals.stage_id = stageId;
                }
                function writeState() {
                    return self._rpc({
                        model: "project.task",
                        method: "write",
                        args: [[recordId], vals],
                    }).then(function () {
                        return self.reload();
                    });
                }
                if (self.model && self.model.isDirty && self.model.isDirty(self.handle) && self.saveRecord) {
                    return self.saveRecord().then(writeState);
                }
                return writeState();
            }).then(function () {
                if (bar) {
                    bar.removeAttribute("data-busy");
                }
            }, function () {
                if (bar) {
                    bar.removeAttribute("data-busy");
                }
            });
        },

        _renderTaskStateBar: function () {
            var form = this.el;
            var isTask = this.modelName === "project.task" && form && form.isConnected &&
                form.querySelector(".o_cpabooks_task_form_mock");
            if (!isTask) {
                this._removeTaskStateBar();
                return;
            }
            var action = form.closest(".o_action") || document;
            var panel = action.querySelector(".o_control_panel");
            var right = panel && panel.querySelector(".o_cp_bottom_right");
            if (!right) {
                return;
            }
            var current = this._erpTaskHeaderStateKey();
            var bars = right.querySelectorAll(".o_erp_task_state_bar");
            var bar = bars[0];
            for (var i = 1; i < bars.length; i++) {
                bars[i].remove();
            }
            if (!bar) {
                bar = document.createElement("div");
                bar.id = TASK_STATE_BAR_ID;
                bar.className = "o_erp_task_state_bar";
                bar.setAttribute("role", "radiogroup");
                bar.setAttribute("aria-label", "Task state");
            }
            this._erpTaskStateBar = bar;
            var pager = right.querySelector(".o_cp_pager");
            if (bar.parentNode !== right) {
                if (pager) {
                    right.insertBefore(bar, pager);
                } else {
                    right.appendChild(bar);
                }
            }
            this._renderTaskSendBack(panel, current);
            if (bar._erpTaskOwner === this && bar.getAttribute("data-current") === current && bar.childElementCount) {
                return;
            }
            bar._erpTaskOwner = this;
            var self = this;
            bar.innerHTML = TASK_STATE_LABELS.map(function (pair) {
                var active = pair[0] === current ? " o_erp_task_state_active" : "";
                var pressed = pair[0] === current ? "true" : "false";
                return "<button type='button' class='o_erp_task_state_btn" + active + "' data-state='" +
                    pair[0] + "' role='radio' aria-checked='" + pressed + "'>" + pair[1] + "</button>";
            }).join("");
            bar.setAttribute("data-current", current);
            bar.querySelectorAll(".o_erp_task_state_btn").forEach(function (btn) {
                btn.addEventListener("click", function (event) {
                    event.preventDefault();
                    event.stopPropagation();
                    var next = btn.getAttribute("data-state");
                    if (!next || next === bar.getAttribute("data-current") || bar.getAttribute("data-busy") === "1") {
                        return;
                    }
                    self._erpSetTaskHeaderState(next);
                });
            });
        },

        // Send Back (Abdus 2026-12-12): left of Print; task back to To Do, logged in the chatter with the user.
        _renderTaskSendBack: function (panel, current) {
            var old = panel.querySelector(".o_erp_task_send_back");
            if (old) {
                old.remove();
            }
            var recordId = this._getRegisterConvertRecordId();
            if (!recordId || current === "todo") {
                return;
            }
            var menus = panel.querySelector(".o_cp_action_menus");
            if (!menus || !menus.parentNode) {
                return;
            }
            var self = this;
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn btn-sm o_erp_task_send_back";
            btn.style.cssText = "background:#b45309;border:1px solid #b45309;color:#fff;font-weight:600;" +
                "padding:3px 12px;border-radius:4px;margin-right:8px;";
            btn.innerHTML = "<i class='fa fa-undo'></i> " + _t("Send Back");
            btn.addEventListener("click", function (ev) {
                ev.preventDefault();
                if (!window.confirm(_t("Send this task back to To Do?"))) {
                    return;
                }
                var run = function () {
                    return self._rpc({model: "project.task", method: "action_cpabooks_send_back", args: [[recordId]]})
                        .then(function () { return self.reload(); });
                };
                var dirty = self.model && self.model.isDirty && self.model.isDirty(self.handle) && self.saveRecord;
                return dirty ? self.saveRecord().then(run) : run();
            });
            menus.parentNode.insertBefore(btn, menus);
        },

        _renderRegisterConvertDropdown: function () {
            this._renderTaskStateBar();
            var config = getConvertConfig(this.modelName);
            if (!config) {
                Object.keys(REGISTER_CONVERT).forEach(function (modelName) {
                    this._removeRegisterConvertDropdown(REGISTER_CONVERT[modelName].dropdownId);
                }, this);
                this._removeRegisterResetButton();
                return;
            }
            Object.keys(REGISTER_CONVERT).forEach(function (modelName) {
                if (modelName !== this.modelName) {
                    this._removeRegisterConvertDropdown(REGISTER_CONVERT[modelName].dropdownId);
                }
            }, this);

            if (!this._getRegisterConvertRecordId()) {
                this._removeRegisterConvertDropdown(config.dropdownId);
                this._removeRegisterResetButton();
                return;
            }

            var buttons = this._findRegisterConvertButtonBar();
            if (!buttons) {
                return;
            }
            this._hideTaskFormChrome();
            this._removeRegisterConvertDropdown(config.dropdownId);

            var wrap = document.createElement("div");
            wrap.id = config.dropdownId;
            wrap.className = "btn-group o_erp_register_convert_dropdown";
            wrap.setAttribute("role", "group");

            var menuItems = config.items.map(function (item) {
                var isNa = config.naTargets && config.naTargets.indexOf(item.target) >= 0;
                var naClass = isNa ? " o_erp_register_convert_item_na" : "";
                var naTitle = isNa ? " title='" + _t("Not applicable at this level") + "'" : "";
                return (
                    "<a href='#' class='dropdown-item o_erp_register_convert_item" + naClass + "' data-target='" +
                    item.target +
                    "'" +
                    naTitle +
                    ">" +
                    item.label +
                    "</a>"
                );
            }).join("");

            var extraItems = "";
            var headerExtras = HEADER_CONVERT_BY_MODEL[this.modelName];
            if (headerExtras && headerExtras.length) {
                extraItems =
                    "<div class='dropdown-divider'></div>" +
                    headerExtras.map(function (item) {
                        return (
                            "<a href='#' class='dropdown-item o_erp_register_convert_item o_erp_task_header_convert_item' data-method='" +
                            item.method +
                            "'>" +
                            item.label +
                            "</a>"
                        );
                    }).join("");
            }

            wrap.innerHTML =
                "<button type='button' class='btn btn-secondary dropdown-toggle o_erp_register_convert_toggle' " +
                "data-toggle='dropdown' aria-haspopup='true' aria-expanded='false'>" +
                _t("Convert to") +
                "</button>" +
                "<div class='dropdown-menu o_erp_register_convert_menu'>" +
                menuItems +
                extraItems +
                "</div>";

            var editBtn = buttons.querySelector(".o_form_button_edit");
            var createBtn = buttons.querySelector(".o_form_button_create");
            if (createBtn && createBtn.parentNode) {
                if (createBtn.nextSibling) {
                    createBtn.parentNode.insertBefore(wrap, createBtn.nextSibling);
                } else {
                    createBtn.parentNode.appendChild(wrap);
                }
            } else if (editBtn && editBtn.parentNode) {
                if (editBtn.nextSibling) {
                    editBtn.parentNode.insertBefore(wrap, editBtn.nextSibling);
                } else {
                    editBtn.parentNode.appendChild(wrap);
                }
            } else {
                buttons.insertBefore(wrap, buttons.firstChild);
            }

            var self = this;
            wrap.addEventListener("click", function (event) {
                var item = event.target.closest(".o_erp_register_convert_item");
                if (!item) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                var headerMethod = item.getAttribute("data-method");
                if (headerMethod) {
                    self._openProjectHubAction(headerMethod);
                    return;
                }
                if (item.classList.contains("o_erp_register_convert_item_na")) {
                    return;
                }
                self._openRegisterConvertAction(config, item.getAttribute("data-target"));
            });
            this._renderRegisterResetButton(wrap);
            this._renderProjectHeaderHubs(wrap);
        },

        _erpHeaderDropdownItemsHtml: function (items) {
            return items.map(function (item) {
                return (
                    "<a href='#' class='dropdown-item o_erp_project_hub_item' data-method='" +
                    item.method +
                    "'>" +
                    item.label +
                    "</a>"
                );
            }).join("");
        },

        _insertErpHeaderDropdown: function (insertAfter, dropdownId, label, items) {
            this._removeRegisterConvertDropdown(dropdownId);
            if (!insertAfter || !insertAfter.parentNode) {
                return;
            }
            var wrap = document.createElement("div");
            wrap.id = dropdownId;
            wrap.className = "btn-group o_erp_register_convert_dropdown";
            wrap.setAttribute("role", "group");
            wrap.innerHTML =
                "<button type='button' class='btn btn-secondary dropdown-toggle o_erp_register_convert_toggle' " +
                "data-toggle='dropdown' aria-haspopup='true' aria-expanded='false'>" +
                label +
                "</button>" +
                "<div class='dropdown-menu o_erp_register_convert_menu'>" +
                this._erpHeaderDropdownItemsHtml(items) +
                "</div>";
            if (insertAfter.nextSibling) {
                insertAfter.parentNode.insertBefore(wrap, insertAfter.nextSibling);
            } else {
                insertAfter.parentNode.appendChild(wrap);
            }
            var self = this;
            wrap.addEventListener("click", function (event) {
                var item = event.target.closest(".o_erp_project_hub_item");
                if (!item) {
                    return;
                }
                event.preventDefault();
                event.stopPropagation();
                self._openProjectHubAction(item.getAttribute("data-method"));
            });
            return wrap;
        },

        _openProjectHubAction: function (methodName) {
            var self = this;
            var recordId = this._getRegisterConvertRecordId();
            if (!recordId || !methodName) {
                return $.when();
            }
            function runAction() {
                return self._rpc({
                    model: self.modelName,
                    method: methodName,
                    args: [[recordId]],
                }).then(function (action) {
                    if (action) {
                        return self.do_action(action);
                    }
                    return self.reload();
                });
            }
            if (this.saveRecord && this.canBeSaved && this.canBeSaved()) {
                return this.saveRecord().then(runAction);
            }
            return runAction();
        },

        _renderProjectHeaderHubs: function (insertAfter) {
            this._removeRegisterConvertDropdown("o_erp_task_view_dropdown");
            this._removeRegisterConvertDropdown("o_erp_cpt_view_dropdown");
            this._removeRegisterConvertDropdown("o_erp_activity_view_dropdown");
            var viewItems = SHELL_VIEW_DROPDOWN_ITEMS;
            if (this.modelName === "project.task" || this.modelName === "erp.service.contract" || this.modelName === "mail.activity") {
                if (!this._getRegisterConvertRecordId()) {
                    return;
                }
                var after = insertAfter;
                if (!after) {
                    var bar = this._findRegisterConvertButtonBar();
                    var convertId = "o_erp_task_convert_dropdown";
                    if (this.modelName === "erp.service.contract") {
                        convertId = "o_erp_cpt_convert_dropdown";
                    } else if (this.modelName === "mail.activity") {
                        convertId = "o_erp_activity_convert_dropdown";
                    }
                    after = bar && (
                        bar.querySelector("#" + convertId) ||
                        bar.querySelector(".o_form_button_create") ||
                        bar.querySelector(".o_form_button_edit")
                    );
                }
                if (!after) {
                    return;
                }
                var viewId = "o_erp_task_view_dropdown";
                if (this.modelName === "erp.service.contract") {
                    viewId = "o_erp_cpt_view_dropdown";
                } else if (this.modelName === "mail.activity") {
                    viewId = "o_erp_activity_view_dropdown";
                }
                this._insertErpHeaderDropdown(after, viewId, _t("View"), viewItems);
                return;
            }
            if (this.modelName !== "project.project") {
                this._removeRegisterConvertDropdown("o_erp_project_view_docs_dropdown");
                this._removeRegisterConvertDropdown("o_erp_project_statements_dropdown");
                return;
            }
            if (!this._getRegisterConvertRecordId()) {
                this._removeRegisterConvertDropdown("o_erp_project_view_docs_dropdown");
                this._removeRegisterConvertDropdown("o_erp_project_statements_dropdown");
                return;
            }
            var buttons = this._findRegisterConvertButtonBar();
            var after = insertAfter || (buttons && buttons.querySelector("#o_erp_project_convert_dropdown"));
            if (!after && buttons) {
                after = buttons.querySelector(".o_form_button_create") || buttons.querySelector(".o_form_button_edit");
            }
            if (!after) {
                return;
            }
            var viewDocs = this._insertErpHeaderDropdown(after, "o_erp_project_view_docs_dropdown", _t("View Docs"), [
                {label: _t("L1 CRM"), method: "action_cpabooks_shell_open_l1_crm"},
                {label: _t("L2 Project"), method: "action_cpabooks_shell_open_l3_project"},
                {label: _t("L3 Task"), method: "action_cpabooks_shell_open_l4_task"},
                {label: _t("L1 CPT Cont. Regi (AMC)"), method: "action_cpabooks_shell_open_l2_register"},
                {label: _t("L2 CPT Cont. Order"), method: "action_cpabooks_shell_open_cont_orders"},
                {label: _t("L6 Activity"), method: "action_cpabooks_shell_open_l5_activity"},
            ]);
            this._insertErpHeaderDropdown(viewDocs || after, "o_erp_project_statements_dropdown", _t("STATEMENTS"), [
                {label: _t("Create Group Invoice"), method: "action_cpabooks_create_group_invoice"},
                {label: _t("Open Invoices"), method: "action_cpabooks_open_group_invoices"},
                {label: _t("Reset Statement"), method: "action_cpabooks_reset_contractual_statement"},
                {label: _t("Full Statement PDF"), method: "action_cpabooks_print_full_statement"},
                {label: _t("Due Statement PDF"), method: "action_cpabooks_print_due_statement"},
                {label: _t("In Progress Statement PDF"), method: "action_cpabooks_print_in_progress_statement"},
                {label: _t("Partner Customer Statement PDF"), method: "action_cpabooks_print_partner_customer_statement"},
                {label: _t("Partner's Partner Statement PDF"), method: "action_cpabooks_print_partners_partner_statement"},
                {label: _t("Full Statement Excel"), method: "action_cpabooks_export_full_statement_excel"},
                {label: _t("Due Statement Excel"), method: "action_cpabooks_export_due_statement_excel"},
                {label: _t("In Progress Statement Excel"), method: "action_cpabooks_export_in_progress_statement_excel"},
                {label: _t("Partner Customer Statement Excel"), method: "action_cpabooks_export_partner_customer_statement_excel"},
                {label: _t("Partner's Partner Statement Excel"), method: "action_cpabooks_export_partners_partner_statement_excel"},
            ]);
        },

        _updateRegisterConvertDropdown: function () {
            var self = this;
            (this._erpRegisterTimers || []).forEach(window.clearTimeout);
            this._erpRegisterTimers = [0, 120, 400].map(function (delay) {
                return window.setTimeout(function () {
                    if (self.el && self.el.isConnected) {
                        self._renderRegisterConvertDropdown();
                    }
                }, delay);
            });
        },

        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._updateRegisterConvertDropdown();
        },

        update: function () {
            var result = this._super.apply(this, arguments);
            this._updateRegisterConvertDropdown();
            return result;
        },

        on_detach_callback: function () {
            var self = this;
            (this._erpRegisterTimers || []).forEach(window.clearTimeout);
            this._erpRegisterTimers = [];
            Object.keys(REGISTER_CONVERT).forEach(function (modelName) {
                self._removeRegisterConvertDropdown(REGISTER_CONVERT[modelName].dropdownId);
            });
            this._removeRegisterResetButton();
            this._removeRegisterConvertDropdown("o_erp_project_view_docs_dropdown");
            this._removeRegisterConvertDropdown("o_erp_project_statements_dropdown");
            this._removeRegisterConvertDropdown("o_erp_task_view_dropdown");
            this._removeRegisterConvertDropdown("o_erp_cpt_view_dropdown");
            this._removeRegisterConvertDropdown("o_erp_activity_view_dropdown");
            this._removeTaskStateBar();
            this._super.apply(this, arguments);
        },
    });
});
