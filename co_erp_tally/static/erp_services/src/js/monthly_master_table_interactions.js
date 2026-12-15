odoo.define("co_erp_tally.erp_services.monthly_master_table_interactions", function (require) {
    "use strict";

    var FormController = require("web.FormController");
    var Dialog = require("web.Dialog");

    var L4_SECTION_ID = "l4co";
    var CLICK_DELAY_MS = 280;
    var MM9_DRAG_MIME = "application/x-mm9-order";

    function mm9NativeEvent(ev) {
        return (ev && ev.originalEvent) || ev;
    }

    function mm9DataTransfer(ev) {
        var nativeEv = mm9NativeEvent(ev);
        return nativeEv && nativeEv.dataTransfer;
    }

    function mm9EventTarget(ev) {
        var nativeEv = mm9NativeEvent(ev);
        var node = (ev && ev.target) || (nativeEv && nativeEv.target);
        // Text nodes have no closest(); walk up to an Element.
        if (node && node.nodeType === 3) {
            node = node.parentElement || node.parentNode;
        }
        return node;
    }

    function mm9Closest(ev, selector) {
        var node = mm9EventTarget(ev);
        if (!node || !node.closest) {
            return null;
        }
        return node.closest(selector);
    }

    function mm9RowFromEvent(ev) {
        var node = mm9EventTarget(ev);
        if (node && node.closest && node.closest("a, button, summary, input, label, details, .o_mm9_delete_btn, .o_mm9_cancel_btn, .o_mm9_remove_btn, .o_mm9_arrow_btn, .o_mm9_row_create_btn, .o_mm9_missed_btn")) {
            return null;
        }
        if (!node || !node.closest) {
            return null;
        }
        return node.closest("tr[data-mm9-row-type]");
    }

    function mm9ToggleSection(row) {
        var table = row.closest("table");
        if (!table) {
            return;
        }
        var sectionKey = row.getAttribute("data-mm9-section-id");
        if (!sectionKey) {
            return;
        }
        var isOpen = row.classList.toggle("o_mm9_section_open");
        var rows = table.querySelectorAll(".o_mm9_section_child_" + sectionKey);
        for (var i = 0; i < rows.length; i++) {
            if (isOpen) {
                rows[i].classList.add("o_mm9_section_child_open");
            } else {
                rows[i].classList.remove("o_mm9_section_child_open");
                if (rows[i].classList.contains("o_mm9_folded_scope")) {
                    rows[i].classList.remove("o_mm9_scope_open");
                }
                if (rows[i].classList.contains("o_mm9_customer_total")) {
                    rows[i].classList.remove("o_mm9_customer_open");
                }
                var scopeKey = rows[i].getAttribute("data-mm9-scope-key");
                if (scopeKey) {
                    table.querySelectorAll(".o_mm9_scope_child_" + scopeKey).forEach(function (child) {
                        child.classList.remove("o_mm9_scope_child_open");
                        child.classList.remove("o_mm9_customer_child_open");
                    });
                }
                var customerKey = rows[i].getAttribute("data-mm9-customer-key");
                if (customerKey) {
                    table.querySelectorAll(".o_mm9_customer_child_" + customerKey).forEach(function (child) {
                        child.classList.remove("o_mm9_customer_child_open");
                    });
                }
            }
        }
    }

    function mm9ToggleScope(row) {
        var table = row.closest("table");
        if (!table) {
            return;
        }
        var scopeKey = row.getAttribute("data-mm9-scope-key");
        if (!scopeKey) {
            return;
        }
        var isOpen = row.classList.toggle("o_mm9_scope_open");
        var rows = table.querySelectorAll(".o_mm9_scope_child_" + scopeKey);
        for (var i = 0; i < rows.length; i++) {
            if (isOpen) {
                rows[i].classList.add("o_mm9_scope_child_open");
            } else {
                rows[i].classList.remove("o_mm9_scope_child_open");
                if (rows[i].classList.contains("o_mm9_customer_total")) {
                    rows[i].classList.remove("o_mm9_customer_open");
                }
                var customerKey = rows[i].getAttribute("data-mm9-customer-key");
                if (customerKey) {
                    table.querySelectorAll(".o_mm9_customer_child_" + customerKey).forEach(function (child) {
                        child.classList.remove("o_mm9_customer_child_open");
                    });
                }
            }
        }
    }

    function mm9ToggleCustomer(row) {
        var table = row.closest("table");
        if (!table) {
            return;
        }
        var customerKey = row.getAttribute("data-mm9-customer-key");
        if (!customerKey) {
            return;
        }
        var isOpen = row.classList.toggle("o_mm9_customer_open");
        var rows = table.querySelectorAll(".o_mm9_customer_child_" + customerKey);
        for (var i = 0; i < rows.length; i++) {
            if (isOpen) {
                rows[i].classList.add("o_mm9_customer_child_open");
            } else {
                rows[i].classList.remove("o_mm9_customer_child_open");
            }
        }
    }

    FormController.include({
        events: _.extend({}, FormController.prototype.events, {
            // Backup handlers — primary binding is in erp_readonly_html field widget.
            "click .o_mm9_wrap .o_mm9_delete_btn": "_onMm9DeleteBtnClick",
            "click .o_mm9_wrap .o_mm9_cancel_btn": "_onMm9CancelBtnClick",
            "click .o_mm9_wrap .o_mm9_remove_btn": "_onMm9RemoveBtnClick",
            "click .o_mm9_wrap .o_mm9_bulk_delete_btn": "_onMm9BulkDeleteClick",
            "click .o_mm9_wrap .o_mm9_bulk_cancel_btn": "_onMm9BulkCancelClick",
            "click .o_mm9_wrap .o_mm9_bulk_archive_btn": "_onMm9BulkArchiveClick",
            "click .o_mm9_wrap .o_mm9_bulk_remove_btn": "_onMm9BulkRemoveClick",
            "change .o_mm9_wrap .o_mm9_select_all": "_onMm9SelectAllChange",
            "click .o_mm9_wrap .o_mm9_row_create_btn": "_onMm9RowCreateBtnClick",
            "click .o_mm9_wrap .o_mm9_arrow_btn": "_onMm9ArrowBtnClick",
            "click .o_mm9_wrap .o_mm9_missed_btn": "_onMm9MissedBtnClick",
            "click .o_mm9_wrap .o_mm9_create_pending_orders_btn": "_onMm9ToolbarCreateClick",
            "click .o_mm9_wrap .o_mm9_compact_view_btn": "_onMm9CompactViewClick",
            "click .o_mm9_wrap .o_mm9_full_window_btn": "_onMm9FullWindowClick",
            "click .o_mm9_wrap": "_onMm9TableClick",
            "dblclick .o_mm9_wrap": "_onMm9TableDblClick",
            "dragstart .o_mm9_draggable": "_onMm9DragStart",
            "dragend .o_mm9_draggable": "_onMm9DragEnd",
            "dragover .o_mm9_drop_target": "_onMm9DragOver",
            "dragleave .o_mm9_drop_target": "_onMm9DragLeave",
            "drop .o_mm9_drop_target": "_onMm9Drop",
            "keydown": "_onMm9Keydown",
        }),

        _mm9WizardId: function () {
            return this.renderer && this.renderer.state && this.renderer.state.res_id;
        },

        do_action: function (action, options) {
            // Never hard-reload L1 Master — soft reload keeps fold + scroll place.
            if (
                this.modelName === "erp.service.monthly.master.wizard" &&
                action &&
                action.type === "ir.actions.client" &&
                action.tag === "reload"
            ) {
                this._mm9PersistUiState();
                return this._mm9ReloadKeepPlace();
            }
            return this._super.apply(this, arguments);
        },

        update: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function (result) {
                if (self.modelName === "erp.service.monthly.master.wizard") {
                    var pending = self._mm9PendingRestoreState || self._mm9LoadPersistedUiState();
                    if (pending) {
                        self._mm9PendingRestoreState = null;
                        // Wait a tick so computed HTML is in the DOM.
                        setTimeout(function () {
                            self._mm9RestoreExpandedState(pending);
                            self._mm9ApplyUiPrefs();
                        }, 0);
                        // Second pass after layout/images settle.
                        setTimeout(function () {
                            self._mm9RestoreExpandedState(pending);
                        }, 120);
                    } else {
                        setTimeout(function () {
                            self._mm9ApplyUiPrefs();
                        }, 0);
                    }
                }
                return result;
            });
        },

        _onButtonClicked: function (event) {
            if (this.modelName === "erp.service.monthly.master.wizard") {
                var attrs = (event && event.data && event.data.attrs) || {};
                if (attrs.name === "action_mm9_compact_view") {
                    event.stopPropagation();
                    this._mm9ToggleCompactView();
                    return;
                }
                if (attrs.name === "action_mm9_full_window") {
                    event.stopPropagation();
                    this._mm9ToggleFullWindow();
                    return;
                }
            }
            return this._super.apply(this, arguments);
        },

        _mm9UiPrefs: function () {
            var prefs = {compact: false, fullWindow: false};
            try {
                prefs.compact = window.localStorage.getItem("mm9_compact_view") === "1";
                prefs.fullWindow = window.localStorage.getItem("mm9_full_window") === "1";
            } catch (e) {
                // ignore storage errors
            }
            return prefs;
        },

        _mm9SetUiPref: function (key, enabled) {
            try {
                window.localStorage.setItem(key, enabled ? "1" : "0");
            } catch (e) {
                // ignore storage errors
            }
        },

        _mm9ApplyUiPrefs: function () {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var wrap = this.el && this.el.querySelector(".o_mm9_wrap");
            if (!wrap) {
                return;
            }
            var prefs = this._mm9UiPrefs();
            wrap.classList.toggle("o_mm9_compact", !!prefs.compact);
            wrap.classList.toggle("o_mm9_full_window", !!prefs.fullWindow);
            document.body.classList.toggle("o_mm9_body_full_window", !!prefs.fullWindow);
            this._mm9SyncViewButtonLabels(wrap, prefs);
        },

        _mm9SyncViewButtonLabels: function (wrap, prefs) {
            var compactBtn = wrap.querySelector(".o_mm9_compact_view_btn");
            var fullBtn = wrap.querySelector(".o_mm9_full_window_btn");
            if (compactBtn) {
                compactBtn.innerHTML = prefs.compact
                    ? '<i class="fa fa-expand"></i> Exit Compact'
                    : '<i class="fa fa-compress"></i> Compact View';
            }
            if (fullBtn) {
                fullBtn.innerHTML = prefs.fullWindow
                    ? '<i class="fa fa-compress"></i> Exit Full Window'
                    : '<i class="fa fa-expand"></i> Full Window';
            }
            var headerCompact = this.el && this.el.querySelector('button[name="action_mm9_compact_view"]');
            var headerFull = this.el && this.el.querySelector('button[name="action_mm9_full_window"]');
            if (headerCompact) {
                headerCompact.textContent = prefs.compact ? "Exit Compact" : "Compact View";
            }
            if (headerFull) {
                headerFull.textContent = prefs.fullWindow ? "Exit Full Window" : "Full Window";
            }
        },

        _mm9ToggleCompactView: function () {
            var wrap = this.el && this.el.querySelector(".o_mm9_wrap");
            if (!wrap) {
                return;
            }
            var enabled = !wrap.classList.contains("o_mm9_compact");
            wrap.classList.toggle("o_mm9_compact", enabled);
            this._mm9SetUiPref("mm9_compact_view", enabled);
            this._mm9SyncViewButtonLabels(wrap, {
                compact: enabled,
                fullWindow: wrap.classList.contains("o_mm9_full_window"),
            });
        },

        _mm9ToggleFullWindow: function () {
            var wrap = this.el && this.el.querySelector(".o_mm9_wrap");
            if (!wrap) {
                return;
            }
            var enabled = !wrap.classList.contains("o_mm9_full_window");
            wrap.classList.toggle("o_mm9_full_window", enabled);
            document.body.classList.toggle("o_mm9_body_full_window", enabled);
            this._mm9SetUiPref("mm9_full_window", enabled);
            this._mm9SyncViewButtonLabels(wrap, {
                compact: wrap.classList.contains("o_mm9_compact"),
                fullWindow: enabled,
            });
        },

        _onMm9CompactViewClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            if (ev.isDefaultPrevented && ev.isDefaultPrevented()) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9ToggleCompactView();
        },

        _onMm9FullWindowClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            if (ev.isDefaultPrevented && ev.isDefaultPrevented()) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9ToggleFullWindow();
        },

        _onMm9Keydown: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            if (!ev || ev.key !== "Escape") {
                return;
            }
            var wrap = this.el && this.el.querySelector(".o_mm9_wrap.o_mm9_full_window");
            if (!wrap) {
                return;
            }
            this._mm9ToggleFullWindow();
        },

        destroy: function () {
            if (this.modelName === "erp.service.monthly.master.wizard") {
                document.body.classList.remove("o_mm9_body_full_window");
            }
            return this._super.apply(this, arguments);
        },

        _onMm9DeleteBtnClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            // Field widget already handled (capture + stopImmediatePropagation).
            if (ev.isDefaultPrevented && ev.isDefaultPrevented()) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9DeleteRecord(ev.currentTarget);
        },

        _onMm9CancelBtnClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            if (ev.isDefaultPrevented && ev.isDefaultPrevented()) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9CancelRecord(ev.currentTarget);
        },

        _onMm9RemoveBtnClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            if (ev.isDefaultPrevented && ev.isDefaultPrevented()) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9RemoveRecord(ev.currentTarget);
        },

        _onMm9BulkDeleteClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9BulkAction("delete");
        },

        _onMm9BulkCancelClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9BulkAction("cancel");
        },

        _onMm9BulkRemoveClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9BulkAction("remove");
        },

        _onMm9BulkArchiveClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9BulkAction("archive");
        },

        _onMm9SelectAllChange: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var checked = !!(ev.currentTarget && ev.currentTarget.checked);
            var wrap = this.el && this.el.querySelector(".o_mm9_wrap");
            if (!wrap) {
                return;
            }
            var boxes = wrap.querySelectorAll(".o_mm9_row_select");
            for (var i = 0; i < boxes.length; i++) {
                boxes[i].checked = checked;
            }
        },

        _onMm9RowCreateBtnClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9CreateRowPendingOrders(ev.currentTarget);
        },

        _onMm9ArrowBtnClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            var arrowBtn = ev.currentTarget;
            var direction = arrowBtn.getAttribute("data-direction");
            var contractId = arrowBtn.getAttribute("data-contract-id");
            var amount = parseFloat(arrowBtn.getAttribute("data-amount")) || 0.0;
            var cell = arrowBtn.closest("td");
            if (!cell || !contractId || amount <= 0) {
                return;
            }

            this._mm9RememberInteractAnchor(arrowBtn);
            this._mm9PersistUiState();

            var linesData = [];
            var scopeInfo = this._mm9ResolveScopeFromEl(arrowBtn);
            var sibling = direction === "right" ? cell.nextElementSibling : cell.previousElementSibling;
            while (sibling) {
                if (sibling.classList.contains("o_mm9_missed_cell")) {
                    var siblingDate = sibling.getAttribute("data-date");
                    var siblingContract = sibling.getAttribute("data-contract-id");
                    if (siblingDate && siblingContract) {
                        var linePayload = {
                            contract_id: parseInt(siblingContract, 10),
                            date: siblingDate,
                            amount: amount
                        };
                        var siblingScope = sibling.getAttribute("data-scope-id") || scopeInfo.scopeId;
                        if (siblingScope) {
                            linePayload.scope_id = parseInt(siblingScope, 10) || siblingScope;
                        }
                        linesData.push(linePayload);
                    }
                } else if (sibling.classList.contains("o_mm9_amount")) {
                    break;
                }
                sibling = direction === "right" ? sibling.nextElementSibling : sibling.previousElementSibling;
            }

            if (linesData.length === 0) {
                this.displayNotification({
                    title: "Info",
                    message: "No consecutive empty cells found in this direction.",
                    type: "info",
                });
                return;
            }

            var self = this;
            var wizardId = this._mm9WizardId();
            if (!wizardId) {
                return;
            }
            this._rpc({
                model: "erp.service.monthly.master.wizard",
                method: "action_create_pending_orders_batch",
                args: [[wizardId], linesData],
            }).then(function (count) {
                if (count > 0) {
                    self.displayNotification({
                        title: "Success",
                        message: _.str.sprintf("Created %s pending order(s).", count),
                        type: "success",
                    });
                    return self._mm9ReloadKeepPlace();
                } else {
                    self.displayNotification({
                        title: "Error",
                        message: "Could not create pending orders.",
                        type: "danger",
                    });
                }
            });
        },

        _onMm9MissedBtnClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9CreateSinglePendingOrderWizard(ev.currentTarget);
        },

        _onMm9ToolbarCreateClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            this._mm9CreateAllPendingOrdersWizard();
        },

        _mm9OpenSection: function (sectionId, popup, expandAll, scopeKey) {
            var wizardId = this._mm9WizardId();
            if (!wizardId || !sectionId) {
                return Promise.resolve();
            }
            var self = this;
            return this._rpc({
                model: "erp.service.monthly.master.wizard",
                method: "action_open_section_view",
                args: [[wizardId], sectionId, popup, expandAll, scopeKey || false],
            }).then(function (action) {
                if (action) {
                    return self.do_action(action, {clear_breadcrumbs: false});
                }
            });
        },

        _mm9OpenCreateOrderWizard: function (opts) {
            var self = this;
            var contractId = parseInt(opts.contractId, 10);
            var dateStr = opts.dateStr || "";
            var amount = parseFloat(opts.amount) || 0.0;
            var consecutiveEmpty = parseInt(opts.consecutiveEmpty, 10) || 1;
            var scopeId = parseInt(opts.scopeId, 10) || false;
            var scopeName = opts.scopeName || "";
            if (!contractId || !dateStr) {
                return;
            }

            // Remember fold/scroll before popup; restore after create closes.
            this._mm9RememberInteractAnchor(opts.sourceEl);
            this._mm9PersistUiState();

            var periodStartVal = false;
            if (this.renderer && this.renderer.state && this.renderer.state.data) {
                periodStartVal = this.renderer.state.data.period_start;
            }

            var context = _.extend({}, this.context || {}, {
                default_is_single_line_mode: true,
                default_contract_id: contractId,
                default_start_date: dateStr,
                default_amount: amount,
                default_repeat_count: consecutiveEmpty,
                default_period_start: periodStartVal,
            });
            if (scopeId) {
                context.default_contract_scope_id = scopeId;
            }
            if (scopeName) {
                context.default_scope_name = scopeName;
            }

            this.do_action({
                type: "ir.actions.act_window",
                name: "Create Pending Orders",
                res_model: "erp.service.create.pending.orders.wizard",
                views: [[false, "form"]],
                target: "new",
                context: context,
            }, {
                on_close: function () {
                    return self._mm9ReloadKeepPlace();
                },
            });
        },

        _mm9RememberInteractAnchor: function (el) {
            if (!el || !el.closest) {
                return;
            }
            var row = el.closest("tr");
            if (!row) {
                return;
            }
            this._mm9LastAnchor = {
                customerKey: row.getAttribute("data-mm9-customer-key") || row.getAttribute("data-customer") || "",
                scopeKey: row.getAttribute("data-mm9-scope-key") || "",
                sectionId: row.getAttribute("data-mm9-section-id") || row.getAttribute("data-section") || "",
                contractId: row.getAttribute("data-contract-id") || "",
                rowKey: "",
            };
            var cell = el.closest("td");
            if (cell) {
                this._mm9LastAnchor.rowKey = cell.getAttribute("data-row-key") || "";
                if (!this._mm9LastAnchor.contractId) {
                    this._mm9LastAnchor.contractId = cell.getAttribute("data-contract-id") || "";
                }
            }
            if (!this._mm9LastAnchor.contractId && el.getAttribute) {
                this._mm9LastAnchor.contractId = el.getAttribute("data-contract-id") || "";
            }
        },

        _mm9PersistUiState: function () {
            var state = this._mm9GetExpandedState();
            if (this._mm9LastAnchor) {
                state.anchor = this._mm9LastAnchor;
            }
            this._mm9PendingRestoreState = state;
            try {
                window.sessionStorage.setItem("mm9_ui_state", JSON.stringify(state));
            } catch (e) {
                // ignore
            }
            return state;
        },

        _mm9LoadPersistedUiState: function () {
            try {
                var raw = window.sessionStorage.getItem("mm9_ui_state");
                if (!raw) {
                    return null;
                }
                var state = JSON.parse(raw);
                // One-shot: clear so a later normal open does not force old folds.
                window.sessionStorage.removeItem("mm9_ui_state");
                return state;
            } catch (e) {
                return null;
            }
        },

        _mm9ResolveScopeFromEl: function (el) {
            if (!el) {
                return {scopeId: false, scopeName: ""};
            }
            var scopeId = el.getAttribute("data-scope-id") || "";
            var scopeName = el.getAttribute("data-scope-name") || "";
            var node = el;
            while (node && node !== this.el) {
                if (!scopeId && node.getAttribute) {
                    scopeId = node.getAttribute("data-scope-id") || scopeId;
                }
                if (!scopeName && node.getAttribute) {
                    scopeName = node.getAttribute("data-scope-name") || scopeName;
                }
                if (scopeId && scopeName) {
                    break;
                }
                node = node.parentElement;
            }
            // Fallback: nearest detail/customer row then look at sibling filled month cell.
            if ((!scopeId || !scopeName) && el.closest) {
                var row = el.closest("tr");
                if (row) {
                    if (!scopeId) {
                        scopeId = row.getAttribute("data-scope-id") || "";
                    }
                    if (!scopeName) {
                        scopeName = row.getAttribute("data-scope-name") || "";
                    }
                    if (!scopeId || !scopeName) {
                        var filled = row.querySelector(
                            ".o_mm9_filled_cell[data-scope-id], .o_mm9_draggable[data-scope-id], .o_mm9_missed_cell[data-scope-id]"
                        );
                        if (filled) {
                            if (!scopeId) {
                                scopeId = filled.getAttribute("data-scope-id") || "";
                            }
                            if (!scopeName) {
                                scopeName = filled.getAttribute("data-scope-name") || "";
                            }
                        }
                    }
                }
            }
            return {
                scopeId: parseInt(scopeId, 10) || false,
                scopeName: scopeName || "",
            };
        },

        _mm9HandleSingleClick: function (row) {
            var rowType = row.getAttribute("data-mm9-row-type");
            var sectionId = row.getAttribute("data-mm9-section-id");
            if (rowType === "section") {
                mm9ToggleSection(row);
                return;
            }
            if (rowType === "scope") {
                mm9ToggleScope(row);
                return;
            }
            if (rowType === "customer") {
                // Immediate toggle so client click feels responsive.
                mm9ToggleCustomer(row);
            }
        },

        _onMm9TableClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            // Action buttons have their own dedicated handlers above.
            if (mm9Closest(ev, ".o_mm9_delete_btn, .o_mm9_cancel_btn, .o_mm9_remove_btn, .o_mm9_row_create_btn, .o_mm9_arrow_btn, .o_mm9_missed_btn, .o_mm9_create_pending_orders_btn, .o_mm9_compact_view_btn, .o_mm9_full_window_btn, .o_mm9_bulk_delete_btn, .o_mm9_bulk_cancel_btn, .o_mm9_bulk_archive_btn, .o_mm9_bulk_remove_btn")) {
                return;
            }
            // Clicking amount cell should reliably open/close drill details.
            var details = mm9Closest(ev, ".o_mm9_amount details.o_mm9_drill");
            if (details) {
                details.open = !details.open;
                ev.preventDefault();
                ev.stopPropagation();
                return;
            }

            var row = mm9RowFromEvent(ev);
            if (!row) {
                return;
            }
            // Client rows: toggle immediately (no click delay) for compact expand UX.
            if (row.getAttribute("data-mm9-row-type") === "customer") {
                clearTimeout(this._mm9ClickTimer);
                this._mm9PendingRow = null;
                mm9ToggleCustomer(row);
                return;
            }
            var self = this;
            clearTimeout(this._mm9ClickTimer);
            this._mm9PendingRow = row;
            this._mm9ClickTimer = setTimeout(function () {
                self._mm9HandleSingleClick(self._mm9PendingRow);
                self._mm9PendingRow = null;
            }, CLICK_DELAY_MS);
        },

        _mm9CreateSinglePendingOrderWizard: function (missedBtn) {
            var scopeInfo = this._mm9ResolveScopeFromEl(missedBtn);
            this._mm9OpenCreateOrderWizard({
                contractId: missedBtn.getAttribute("data-contract-id"),
                dateStr: missedBtn.getAttribute("data-date"),
                amount: missedBtn.getAttribute("data-prefilled-amount"),
                consecutiveEmpty: missedBtn.getAttribute("data-consecutive-empty"),
                scopeId: scopeInfo.scopeId || missedBtn.getAttribute("data-scope-id"),
                scopeName: scopeInfo.scopeName || missedBtn.getAttribute("data-scope-name") || "",
                sourceEl: missedBtn,
            });
        },

        _onMm9DragStart: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var target = mm9EventTarget(ev);
            if (!target || !target.closest) {
                return;
            }
            var cell = target.closest(".o_mm9_draggable");
            if (!cell || !this.el.contains(cell)) {
                return;
            }
            // Don't start drag from interactive controls inside the cell.
            if (target.closest("a, button, .o_mm9_arrow_btn, .o_mm9_delete_btn, .o_mm9_cancel_btn, .o_mm9_remove_btn, .o_mm9_row_create_btn")) {
                ev.preventDefault();
                return;
            }
            var payload = {
                contractId: cell.getAttribute("data-contract-id") || "",
                amount: cell.getAttribute("data-amount"),
                sourceDate: cell.getAttribute("data-date"),
                rowKey: cell.getAttribute("data-row-key") || "",
                records: (cell.getAttribute("data-record-refs") || "")
                    .split(",")
                    .map(function (part) {
                        var bits = (part || "").split(":");
                        if (bits.length < 2) {
                            return null;
                        }
                        var id = parseInt(bits[bits.length - 1], 10);
                        var model = bits.slice(0, -1).join(":");
                        if (!model || !(id > 0)) {
                            return null;
                        }
                        return {model: model, id: id};
                    })
                    .filter(Boolean),
                // Back-compat Cont. Order line ids
                lineIds: (cell.getAttribute("data-line-ids") || "")
                    .split(",")
                    .map(function (x) { return parseInt(x, 10); })
                    .filter(function (x) { return x > 0; }),
            };
            if (!payload.records.length && payload.lineIds.length) {
                payload.records = payload.lineIds.map(function (id) {
                    return {model: "erp.service.contract.line", id: id};
                });
            }
            if (!payload.records.length) {
                this.displayNotification({
                    title: "Warning",
                    message: "No movable record found in this cell.",
                    type: "warning",
                });
                ev.preventDefault();
                return;
            }
            var dt = mm9DataTransfer(ev);
            if (dt) {
                try {
                    dt.setData(MM9_DRAG_MIME, JSON.stringify(payload));
                    dt.setData("text/plain", JSON.stringify(payload));
                } catch (err) {
                    try {
                        dt.setData("text/plain", JSON.stringify(payload));
                    } catch (err2) {
                        // Ignore — in-memory payload still works for same-page drop.
                    }
                }
                dt.effectAllowed = "move";
            }
            cell.classList.add("o_mm9_dragging");
            this._mm9DragPayload = payload;
        },

        _onMm9DragEnd: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var dragging = this.el.querySelectorAll(".o_mm9_dragging");
            for (var i = 0; i < dragging.length; i++) {
                dragging[i].classList.remove("o_mm9_dragging");
            }
            var hovered = this.el.querySelectorAll(".o_mm9_drop_hover");
            for (var j = 0; j < hovered.length; j++) {
                hovered[j].classList.remove("o_mm9_drop_hover");
            }
            this._mm9DragPayload = null;
        },

        _onMm9DragOver: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var target = mm9EventTarget(ev);
            if (!target || !target.closest) {
                return;
            }
            var dropTarget = target.closest(".o_mm9_drop_target");
            if (!dropTarget || !this.el.contains(dropTarget)) {
                return;
            }
            ev.preventDefault();
            var dt = mm9DataTransfer(ev);
            if (dt) {
                dt.dropEffect = "move";
            }
            if (!dropTarget.classList.contains("o_mm9_drop_hover")) {
                var prev = this.el.querySelectorAll(".o_mm9_drop_hover");
                for (var i = 0; i < prev.length; i++) {
                    prev[i].classList.remove("o_mm9_drop_hover");
                }
                dropTarget.classList.add("o_mm9_drop_hover");
            }
        },

        _onMm9DragLeave: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var target = mm9EventTarget(ev);
            if (!target || !target.closest) {
                return;
            }
            var dropTarget = target.closest(".o_mm9_drop_target");
            if (!dropTarget || !this.el.contains(dropTarget)) {
                return;
            }
            // Only clear when leaving the cell itself (not entering a child).
            var nativeEv = mm9NativeEvent(ev);
            var related = (ev && ev.relatedTarget) || (nativeEv && nativeEv.relatedTarget);
            if (related && dropTarget.contains(related)) {
                return;
            }
            dropTarget.classList.remove("o_mm9_drop_hover");
        },

        _onMm9Drop: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var target = mm9EventTarget(ev);
            if (!target || !target.closest) {
                return;
            }
            var dropTarget = target.closest(".o_mm9_drop_target");
            if (!dropTarget || !this.el.contains(dropTarget)) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            dropTarget.classList.remove("o_mm9_drop_hover");

            var payload = this._mm9DragPayload;
            if (!payload) {
                var dt = mm9DataTransfer(ev);
                var raw = "";
                if (dt) {
                    try {
                        raw = dt.getData(MM9_DRAG_MIME) || dt.getData("text/plain") || "";
                    } catch (err) {
                        try {
                            raw = dt.getData("text/plain") || "";
                        } catch (err2) {
                            raw = "";
                        }
                    }
                }
                if (raw) {
                    try {
                        payload = JSON.parse(raw);
                    } catch (parseErr) {
                        payload = null;
                    }
                }
            }
            if (!payload) {
                return;
            }

            var targetRowKey = dropTarget.getAttribute("data-row-key") || "";
            var targetContract = dropTarget.getAttribute("data-contract-id") || "";
            var sameRow =
                (payload.rowKey && targetRowKey && String(payload.rowKey) === String(targetRowKey)) ||
                (payload.contractId && targetContract && String(payload.contractId) === String(targetContract));
            if (!sameRow) {
                this.displayNotification({
                    title: "Warning",
                    message: "Drop on an empty month of the same row only.",
                    type: "warning",
                });
                return;
            }

            var targetDate = dropTarget.getAttribute("data-date");
            var records = payload.records || [];
            if (!records.length && payload.lineIds && payload.lineIds.length) {
                records = payload.lineIds.map(function (id) {
                    return {model: "erp.service.contract.line", id: id};
                });
            }
            if (!records.length) {
                if (targetContract && targetDate) {
                    var self = this;
                    var wizardId = this._mm9WizardId();
                    if (!wizardId) {
                        return;
                    }
                    this._rpc({
                        model: "erp.service.monthly.master.wizard",
                        method: "action_create_pending_orders_batch",
                        args: [[wizardId], [{
                            contract_id: parseInt(targetContract, 10),
                            date: targetDate,
                            amount: payload.amount
                        }]],
                    }).then(function (count) {
                        if (count > 0) {
                            self.displayNotification({
                                title: "Success",
                                message: "Created pending order.",
                                type: "success",
                            });
                            return self._mm9ReloadKeepPlace();
                        } else {
                            self.displayNotification({
                                title: "Error",
                                message: "Could not create pending order.",
                                type: "danger",
                            });
                        }
                    });
                }
                return;
            }
            if (!targetDate) {
                this.displayNotification({
                    title: "Warning",
                    message: "Cannot move — missing destination month.",
                    type: "warning",
                });
                return;
            }
            if (payload.sourceDate && String(payload.sourceDate) === String(targetDate)) {
                return;
            }

            var self = this;
            var wizardId = this._mm9WizardId();
            if (!wizardId) {
                return;
            }
            this._rpc({
                model: "erp.service.monthly.master.wizard",
                method: "action_move_master_records",
                args: [[wizardId], records, targetDate],
            }).then(function (result) {
                result = result || {};
                if (result.moved > 0) {
                    self.displayNotification({
                        title: "Moved",
                        message: _.str.sprintf(
                            "Moved %s record(s) to the destination month.",
                            result.moved
                        ),
                        type: "success",
                    });
                    return self._mm9ReloadKeepPlace();
                }
                self.displayNotification({
                    title: "Warning",
                    message: result.error || "Could not move record(s).",
                    type: "warning",
                });
            });
        },

        _mm9GetExpandedState: function () {
            var state = {
                sections: [],
                scopes: [],
                customers: [],
                drills: [],
                scrollTop: 0,
                scrollLeft: 0,
                contentScrollTop: 0,
                windowScrollY: 0,
                anchor: this._mm9LastAnchor || null,
            };
            if (!this.$el) return state;

            // 1. Sections
            this.$el.find(".o_mm9_folded_section.o_mm9_section_open").each(function () {
                var secId = $(this).attr("data-mm9-section-id");
                if (secId) state.sections.push(secId);
            });

            // 2. Scopes
            this.$el.find(".o_mm9_folded_scope.o_mm9_scope_open").each(function () {
                var scopeKey = $(this).attr("data-mm9-scope-key");
                var secId = $(this).attr("data-mm9-section-id");
                if (scopeKey) state.scopes.push(secId + "||" + scopeKey);
            });

            // 3. Customers (order lines under client)
            this.$el.find(".o_mm9_customer_total.o_mm9_customer_open").each(function () {
                var custKey = $(this).attr("data-mm9-customer-key");
                var scopeKey = $(this).attr("data-mm9-scope-key");
                var secId = $(this).attr("data-mm9-section-id");
                if (custKey) state.customers.push(secId + "||" + scopeKey + "||" + custKey);
            });

            // 4. Drilldowns (open details)
            var self = this;
            this.$el.find("details.o_mm9_drill[open]").each(function () {
                var $details = $(this);
                var $tr = $details.closest("tr");
                var colIndex = $tr.children("td, th").index($details.closest("td, th"));
                var custKey = $tr.attr("data-customer") || "";
                var secId = $tr.attr("data-section") || "";
                
                var $detailRows;
                if (custKey) {
                    $detailRows = self.$el.find('.o_mm9_detail_row[data-customer="' + custKey + '"]');
                } else {
                    $detailRows = self.$el.find('.o_mm9_detail_row[data-section="' + secId + '"]');
                }
                var detailIndex = $detailRows.index($tr);
                state.drills.push(secId + "||" + custKey + "||" + detailIndex + "||" + colIndex);
            });

            var scrollEl = this.el && this.el.querySelector(".o_mm9_scroll");
            if (scrollEl) {
                state.scrollTop = scrollEl.scrollTop || 0;
                state.scrollLeft = scrollEl.scrollLeft || 0;
            }
            var content = document.querySelector(".o_content");
            if (content) {
                state.contentScrollTop = content.scrollTop || 0;
            }
            state.windowScrollY = window.pageYOffset || document.documentElement.scrollTop || 0;

            return state;
        },

        _mm9RestoreExpandedState: function (state) {
            if (!this.$el || !state) return;
            var self = this;

            // 1. Restore Sections (class selector — rows use o_mm9_section_child_<id>)
            _.each(state.sections || [], function (secId) {
                var $sectionRow = self.$el.find('.o_mm9_folded_section[data-mm9-section-id="' + secId + '"]');
                if ($sectionRow.length) {
                    $sectionRow.addClass("o_mm9_section_open");
                }
                self.$el.find(".o_mm9_section_child_" + secId).addClass("o_mm9_section_child_open");
            });

            // 2. Restore Scopes
            _.each(state.scopes || [], function (keyStr) {
                var parts = keyStr.split("||");
                var secId = parts[0];
                var scopeKey = parts[1];
                var $scopeRow = self.$el.find(
                    '.o_mm9_folded_scope[data-mm9-section-id="' + secId + '"][data-mm9-scope-key="' + scopeKey + '"]'
                );
                if ($scopeRow.length) {
                    $scopeRow.addClass("o_mm9_scope_open");
                }
                self.$el.find(".o_mm9_scope_child_" + scopeKey).addClass("o_mm9_scope_child_open");
            });

            // 3. Restore Customers (keep order lines open)
            _.each(state.customers || [], function (keyStr) {
                var parts = keyStr.split("||");
                var secId = parts[0];
                var scopeKey = parts[1];
                var custKey = parts[2];
                var $custRow = self.$el.find(
                    '.o_mm9_customer_total[data-mm9-section-id="' +
                        secId +
                        '"][data-mm9-scope-key="' +
                        scopeKey +
                        '"][data-mm9-customer-key="' +
                        custKey +
                        '"]'
                );
                if (!$custRow.length) {
                    $custRow = self.$el.find('.o_mm9_customer_total[data-mm9-customer-key="' + custKey + '"]');
                }
                if ($custRow.length) {
                    $custRow.addClass("o_mm9_customer_open");
                }
                self.$el.find(".o_mm9_customer_child_" + custKey).addClass("o_mm9_customer_child_open");
            });

            // 4. Restore Drilldowns
            _.each(state.drills || [], function (keyStr) {
                var parts = keyStr.split("||");
                var secId = parts[0];
                var custKey = parts[1];
                var detailIndex = parseInt(parts[2], 10);
                var colIndex = parseInt(parts[3], 10);
                
                var $detailRows;
                if (custKey) {
                    $detailRows = self.$el.find('.o_mm9_detail_row[data-customer="' + custKey + '"]');
                } else {
                    $detailRows = self.$el.find('.o_mm9_detail_row[data-section="' + secId + '"]');
                }
                
                var $tr = $detailRows.eq(detailIndex);
                if ($tr.length) {
                    var $td = $tr.children("td, th").eq(colIndex);
                    var $details = $td.find("details.o_mm9_drill");
                    if ($details.length) {
                        $details.attr("open", "open");
                    }
                }
            });

            // 5. Restore scroll / mouse place after layout
            var applyScroll = function () {
                var scrollEl = self.el && self.el.querySelector(".o_mm9_scroll");
                if (scrollEl) {
                    scrollEl.scrollTop = state.scrollTop || 0;
                    scrollEl.scrollLeft = state.scrollLeft || 0;
                }
                var content = document.querySelector(".o_content");
                if (content && state.contentScrollTop) {
                    content.scrollTop = state.contentScrollTop;
                }
                if (state.windowScrollY) {
                    window.scrollTo(0, state.windowScrollY);
                }
                // Prefer bringing the create-anchor row back into view.
                var anchor = state.anchor || self._mm9LastAnchor;
                if (anchor && self.el) {
                    var target = null;
                    if (anchor.customerKey) {
                        target = self.el.querySelector(
                            '.o_mm9_customer_total[data-mm9-customer-key="' + anchor.customerKey + '"]'
                        ) || self.el.querySelector(
                            '.o_mm9_detail_row[data-customer="' + anchor.customerKey + '"]'
                        );
                    }
                    if (!target && anchor.rowKey) {
                        target = self.el.querySelector('[data-row-key="' + anchor.rowKey + '"]');
                    }
                    if (!target && anchor.contractId) {
                        target = self.el.querySelector(
                            '[data-contract-id="' + anchor.contractId + '"]'
                        );
                    }
                    if (target && target.scrollIntoView) {
                        target.scrollIntoView({block: "center", inline: "nearest"});
                    }
                }
            };
            setTimeout(applyScroll, 50);
            setTimeout(applyScroll, 200);
        },

        _mm9ReloadKeepPlace: function () {
            var self = this;
            var expandedState = this._mm9PersistUiState();
            return this.reload().then(function () {
                self._mm9RestoreExpandedState(expandedState);
                self._mm9PendingRestoreState = null;
                setTimeout(function () {
                    self._mm9RestoreExpandedState(expandedState);
                    self._mm9ApplyUiPrefs();
                }, 150);
            });
        },

        _mm9DeleteRecord: function (deleteBtn) {
            var self = this;
            var model = deleteBtn.getAttribute("data-model");
            var resId = parseInt(deleteBtn.getAttribute("data-res-id"), 10);
            if (!model || !resId) {
                this.displayNotification({
                    title: "Error",
                    message: "Missing record id for delete.",
                    type: "danger",
                });
                return;
            }
            Dialog.confirm(this, "Are you sure you want to delete this record from the database?", {
                confirm_callback: function () {
                    self._rpc({
                        model: "erp.service.monthly.master.wizard",
                        method: "action_delete_record",
                        args: [[self._mm9WizardId()], model, resId],
                    }).then(function (result) {
                        if (result === true) {
                            self.displayNotification({
                                title: "Deleted",
                                message: "Record deleted successfully.",
                                type: "success",
                            });
                            clearTimeout(self._mm9ClickTimer);
                            self._mm9PendingRow = null;
                            return self._mm9ReloadKeepPlace();
                        }
                        self.displayNotification({
                            title: "Error",
                            message: typeof result === "string" ? result : "Could not delete record.",
                            type: "danger",
                        });
                    });
                },
            });
        },

        _mm9CancelRecord: function (cancelBtn) {
            var self = this;
            var model = cancelBtn.getAttribute("data-model");
            var resId = parseInt(cancelBtn.getAttribute("data-res-id"), 10);
            if (!model || !resId) {
                this.displayNotification({
                    title: "Error",
                    message: "Missing record id for cancel.",
                    type: "danger",
                });
                return;
            }
            Dialog.confirm(this, "Are you sure you want to cancel this document?", {
                confirm_callback: function () {
                    self._rpc({
                        model: "erp.service.monthly.master.wizard",
                        method: "action_cancel_record",
                        args: [[self._mm9WizardId()], model, resId],
                    }).then(function (result) {
                        if (result === true) {
                            self.displayNotification({
                                title: "Cancelled",
                                message: "Document cancelled successfully.",
                                type: "success",
                            });
                            clearTimeout(self._mm9ClickTimer);
                            self._mm9PendingRow = null;
                            return self._mm9ReloadKeepPlace();
                        }
                        self.displayNotification({
                            title: "Error",
                            message: typeof result === "string" ? result : "Could not cancel document.",
                            type: "danger",
                        });
                    });
                },
            });
        },

        _mm9RemoveRecord: function (removeBtn) {
            var self = this;
            var model = removeBtn.getAttribute("data-model");
            var resId = parseInt(removeBtn.getAttribute("data-res-id"), 10);
            if (!model || !resId) {
                this.displayNotification({
                    title: "Error",
                    message: "Missing record id for remove.",
                    type: "danger",
                });
                return;
            }
            Dialog.confirm(
                this,
                "Are you sure you want to remove this record from the Master Table view? (The original document will not be deleted or cancelled)",
                {
                    confirm_callback: function () {
                        self._rpc({
                            model: "erp.service.monthly.master.wizard",
                            method: "action_remove_record",
                            args: [[self._mm9WizardId()], model, resId],
                        }).then(function (result) {
                            if (result === true) {
                                self.displayNotification({
                                    title: "Removed",
                                    message: "Record removed from view.",
                                    type: "success",
                                });
                                clearTimeout(self._mm9ClickTimer);
                                self._mm9PendingRow = null;
                                return self._mm9ReloadKeepPlace();
                            }
                            self.displayNotification({
                                title: "Error",
                                message: typeof result === "string" ? result : "Could not remove record.",
                                type: "danger",
                            });
                        });
                    },
                }
            );
        },

        _mm9SelectedRecords: function () {
            var wrap = this.el && this.el.querySelector(".o_mm9_wrap");
            if (!wrap) {
                return [];
            }
            var boxes = wrap.querySelectorAll(".o_mm9_row_select:checked");
            var seen = {};
            var records = [];
            for (var i = 0; i < boxes.length; i++) {
                var model = boxes[i].getAttribute("data-model");
                var resId = parseInt(boxes[i].getAttribute("data-res-id"), 10);
                if (!model || !resId) {
                    continue;
                }
                var key = model + "|" + resId;
                if (seen[key]) {
                    continue;
                }
                seen[key] = true;
                records.push({model: model, id: resId});
            }
            return records;
        },

        _mm9BulkAction: function (action) {
            var self = this;
            var records = this._mm9SelectedRecords();
            if (!records.length) {
                this.displayNotification({
                    title: "No selection",
                    message: "Select one or more order rows with the checkbox first.",
                    type: "warning",
                });
                return;
            }
            var labels = {
                delete: "delete",
                cancel: "cancel",
                archive: "archive",
                remove: "remove from Master Table",
            };
            var messages = {
                delete: "Delete " + records.length + " selected record(s) from the database?",
                cancel: "Cancel " + records.length + " selected document(s)?",
                archive: "Archive " + records.length + " selected row(s)?",
                remove:
                    "Remove " +
                    records.length +
                    " selected row(s) from the Master Table? (Original documents are kept)",
            };
            Dialog.confirm(this, messages[action] || ("Apply " + action + "?"), {
                confirm_callback: function () {
                    self._rpc({
                        model: "erp.service.monthly.master.wizard",
                        method: "action_bulk_records",
                        args: [[self._mm9WizardId()], action, records],
                    }).then(function (result) {
                        var ok = (result && result.ok) || 0;
                        var fail = (result && result.fail) || 0;
                        if (ok) {
                            self.displayNotification({
                                title: "Done",
                                message:
                                    "Bulk " +
                                    (labels[action] || action) +
                                    ": " +
                                    ok +
                                    " ok" +
                                    (fail ? ", " + fail + " failed" : "") +
                                    ".",
                                type: fail ? "warning" : "success",
                            });
                            return self._mm9ReloadKeepPlace();
                        }
                        self.displayNotification({
                            title: "Error",
                            message:
                                (result && result.error) ||
                                "Could not " + (labels[action] || action) + " selected rows.",
                            type: "danger",
                        });
                    });
                },
            });
        },

        _mm9CreateRowPendingOrders: function (createBtn) {
            var self = this;
            var contractId = parseInt(createBtn.getAttribute("data-contract-id"));
            if (!contractId) {
                return;
            }
            var row = createBtn.closest("tr");
            var inputs = row.querySelectorAll(".o_mm9_missed_input");
            var linesData = [];
            for (var i = 0; i < inputs.length; i++) {
                var input = inputs[i];
                var val = parseFloat(input.value);
                if (val > 0) {
                    linesData.push({
                        contract_id: contractId,
                        date: input.getAttribute("data-date"),
                        amount: val
                    });
                }
            }
            if (linesData.length === 0) {
                this.displayNotification({
                    title: "Warning",
                    message: "Please enter a value for at least one month first.",
                    type: "warning",
                });
                return;
            }
            
            var expandedState = self._mm9GetExpandedState();
            var wizardId = this._mm9WizardId();
            if (!wizardId) {
                return;
            }
            this._rpc({
                model: "erp.service.monthly.master.wizard",
                method: "action_create_pending_orders_batch",
                args: [[wizardId], linesData],
            }).then(function (count) {
                if (count > 0) {
                    self.displayNotification({
                        title: "Success",
                        message: _.str.sprintf("Created %s pending order(s).", count),
                        type: "success",
                    });
                    return self._mm9ReloadKeepPlace();
                } else {
                    self.displayNotification({
                        title: "Error",
                        message: "Could not create pending orders.",
                        type: "danger",
                    });
                }
            });
        },

        _mm9CreateAllPendingOrdersWizard: function () {
            var self = this;
            var inputs = this.$(".o_mm9_missed_input");
            var prefilledLines = [];
            inputs.each(function () {
                var val = parseFloat($(this).val());
                if (val > 0) {
                    prefilledLines.push({
                        contract_id: parseInt($(this).data("contract-id")),
                        date: $(this).data("date"),
                        amount: val
                    });
                }
            });

            this._mm9PersistUiState();

            var periodStartVal = false;
            if (this.renderer && this.renderer.state && this.renderer.state.data) {
                periodStartVal = this.renderer.state.data.period_start;
            }

            var context = _.extend({}, this.context || {}, {
                default_period_start: periodStartVal,
                prefilled_lines: prefilledLines,
            });

            this.do_action({
                type: "ir.actions.act_window",
                name: "Create Pending Orders",
                res_model: "erp.service.create.pending.orders.wizard",
                views: [[false, "form"]],
                target: "new",
                context: context,
            }, {
                on_close: function () {
                    return self._mm9ReloadKeepPlace();
                },
            });
        },

        _onMm9TableDblClick: function (ev) {
            if (this.modelName !== "erp.service.monthly.master.wizard") {
                return;
            }
            var row = mm9RowFromEvent(ev);
            if (!row) {
                return;
            }
            clearTimeout(this._mm9ClickTimer);
            this._mm9PendingRow = null;
            ev.preventDefault();
            this._mm9HandleDoubleClick(row);
        },

        _mm9HandleDoubleClick: function (row) {
            var rowType = row.getAttribute("data-mm9-row-type");
            var sectionId = row.getAttribute("data-mm9-section-id");
            var scopeKey = row.getAttribute("data-mm9-scope-key");
            if (rowType === "section" && sectionId) {
                this._mm9OpenSection(sectionId, false, true, false);
                return;
            }
            if (rowType === "scope" && sectionId && scopeKey) {
                this._mm9OpenSection(sectionId, true, true, scopeKey);
                return;
            }
            if (rowType === "customer" && sectionId && scopeKey) {
                this._mm9OpenSection(sectionId, true, true, scopeKey);
            }
        },

    });

    // Make Modals resizable, draggable, and add fullscreen toggle
    $(document).on('shown.bs.modal', '.modal', function () {
        var $modalContent = $(this).find('.modal-content');
        if ($modalContent.length) {
            // Make it draggable by header
            $modalContent.draggable({
                handle: ".modal-header"
            });
            // Make it resizable
            $modalContent.resizable({
                minHeight: 300,
                minWidth: 400
            });
            // Add fullscreen toggle button
            var $header = $(this).find('.modal-header');
            if ($header.length && !$header.find('.o_modal_fullscreen_btn').length) {
                var $btn = $('<button type="button" class="o_modal_fullscreen_btn" style="margin-left:auto; margin-right: 15px; background:none; border:none; color:#4c5564; cursor:pointer;" title="Toggle Fullscreen"><i class="fa fa-expand"></i></button>');
                $header.find('.close').before($btn);
                $btn.on('click', function () {
                    var isFullscreen = $modalContent.hasClass('o_modal_fullscreen');
                    if (isFullscreen) {
                        $modalContent.removeClass('o_modal_fullscreen').css({
                            width: '',
                            height: '',
                            top: '',
                            left: ''
                        });
                        $btn.find('i').removeClass('fa-compress').addClass('fa-expand');
                    } else {
                        $modalContent.addClass('o_modal_fullscreen').css({
                            width: '100vw',
                            height: '100vh',
                            top: '0',
                            left: '0',
                            position: 'fixed'
                        });
                        $btn.find('i').removeClass('fa-expand').addClass('fa-compress');
                    }
                });
            }
        }
    });
});

