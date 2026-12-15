odoo.define('co_erp_tally.erp_services.cpt_form_dialog_save', function (require) {
    "use strict";

    /**
     * CPT Cont. Regi popup (target=new): Save must NOT close the dialog.
     * Odoo special="save" always runs act_window_close after save — avoid that.
     * After save → readonly + Edit visible; Close (special=cancel) closes only.
     */
    var FormController = require('web.FormController');

    FormController.include({
        renderButtons: function () {
            this._super.apply(this, arguments);
            this._cpabooksEnsureDialogCloseLeft();
            this._cptBindPopupFooter();
            this._cptSyncPopupFooterMode();
            this._cpabooksEnsureDialogCloseLeft();
            this._expenseNameBindSaveClose();
        },
        updateButtons: function () {
            this._super.apply(this, arguments);
            this._cpabooksEnsureDialogCloseLeft();
            this._cptBindPopupFooter();
            this._cptSyncPopupFooterMode();
            this._cpabooksEnsureDialogCloseLeft();
            this._cpaFocusPaymentPlanTab();
            this._expenseNameBindSaveClose();
        },
        _cpabooksControllerInDialog: function () {
            var widget = this;
            while (widget) {
                if (widget.$modal && widget.$modal.length) {
                    return true;
                }
                widget = widget.getParent && widget.getParent();
            }
            return !!(this.$el && this.$el.closest(".modal").length);
        },
        _cpaFocusPaymentPlanTab: function () {
            if (this.modelName !== "project.task" || !this.$el) {
                return;
            }
            var ctx = {};
            try {
                ctx = (this.renderer && this.renderer.state && this.renderer.state.context) || {};
            } catch (e) {
                ctx = {};
            }
            if (!ctx.cpa_focus_payment_plan) {
                return;
            }
            var $tab = this.$el.find(".nav-tabs a, .nav-link").filter(function () {
                return /payment plan/i.test(($(this).text() || "").replace(/\s+/g, " "));
            }).first();
            if ($tab.length) {
                $tab.click();
            }
        },
        _cpabooksEnsureDialogCloseLeft: function () {
            if (!this.$buttons || !this.$buttons.length || !this._cpabooksControllerInDialog()) {
                return;
            }
            var self = this;
            var $btns = this.$buttons;
            var $close = $btns.find("button.o_cpt_popup_close, button.o_cpabooks_popup_close").first();
            if (!$close.length) {
                $close = $btns.find('button[special="cancel"]').filter(function () {
                    var text = ($(this).text() || "").replace(/\s+/g, " ").trim();
                    return /^(Close|Cancel)$/i.test(text);
                }).first();
            }
            if (!$close.length) {
                $close = $btns.find(".o_form_button_cancel, .o_form_button_close").filter(function () {
                    var text = ($(this).text() || "").replace(/\s+/g, " ").trim();
                    return /^(Close|Cancel)$/i.test(text);
                }).first();
            }
            if (!$close.length) {
                $close = $('<button type="button" class="btn btn-secondary o_cpabooks_popup_close"/>')
                    .text("Close");
                $btns.prepend($close);
            }
            var label = ($close.text() || "").replace(/\s+/g, " ").trim();
            if (/^Cancel$/i.test(label)) {
                $close.text("Close");
            }
            $btns.prepend($close);
            $close.addClass("o_cpabooks_popup_close");
            $close.off("click.cpabooksClose").on("click.cpabooksClose", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                if (ev.stopImmediatePropagation) {
                    ev.stopImmediatePropagation();
                }
                self._cpabooksCloseNearestDialog();
            });
        },
        _expenseNameBindSaveClose: function () {
            if (
                this.modelName !== "erp.service.expense.name" ||
                !this._cpabooksControllerInDialog() ||
                !this.$buttons
            ) {
                return;
            }
            var self = this;
            this.$buttons.off("click.expenseNameSave").on(
                "click.expenseNameSave",
                ".o_form_button_save, button.btn-primary",
                function (ev) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    self.saveRecord().then(function () {
                        self._cpabooksCloseNearestDialog();
                    });
                }
            );
        },
        _cpabooksCloseNearestDialog: function () {
            var widget = this;
            while (widget) {
                if (typeof widget.close === "function" && widget.$modal && widget.$modal.length) {
                    widget.close();
                    return;
                }
                widget = widget.getParent && widget.getParent();
            }
            var $modal = (this.$el && this.$el.closest(".modal")) || $();
            if ((!$modal || !$modal.length) && this.$buttons) {
                $modal = this.$buttons.closest(".modal");
            }
            if ($modal && $modal.length) {
                $modal.modal("hide");
            }
        },
        /**
         * Trash on Contract Tasks O2M: after RPC detach, reload CPT so Save cannot
         * re-link via stale task_ids (looked like rollback when returning to Forecast).
         */
        _onButtonClicked: function (event) {
            var self = this;
            var attrs = (event.data && event.data.attrs) || {};
            var name = attrs.name;
            if (
                this.modelName === "erp.service.expense.name" &&
                this._cpabooksControllerInDialog() &&
                (attrs.special === "save" || name === "save")
            ) {
                event.stopPropagation();
                return this.saveRecord().then(function () {
                    self._cpabooksCloseNearestDialog();
                });
            }
            var def = this._super.apply(this, arguments);
            if (this.modelName !== 'erp.service.contract' ||
                name !== 'action_cpabooks_shell_unlink_from_cpt') {
                return def;
            }
            return Promise.resolve(def).then(function () {
                return self.reload({fieldNames: ['task_ids']});
            });
        },
        _cptIsPopupFooter: function () {
            return this.modelName === 'erp.service.contract' &&
                this.$buttons &&
                this.$buttons.find('.o_cpt_popup_save').length;
        },
        _cptBindPopupFooter: function () {
            if (!this._cptIsPopupFooter()) {
                return;
            }
            var self = this;
            this.$buttons.off('click.cptPopup');
            this.$buttons.on('click.cptPopup', '.o_cpt_popup_save', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._cptOnPopupSave(ev);
            });
            this.$buttons.on('click.cptPopup', '.o_cpt_popup_edit', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._cptOnPopupEdit(ev);
            });
            this.$buttons.on('click.cptPopup', '.o_cpt_popup_discard', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._cptOnPopupDiscard(ev);
            });
            this.$buttons.on('click.cptPopup', '.o_cpt_popup_load_task', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._cptOnPopupLoadTask(ev);
            });
            this.$buttons.on('click.cptPopup', '.o_cpt_popup_load_all_tasks', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._cptOnPopupLoadAllTasks(ev);
            });
        },
        _cptSyncPopupFooterMode: function () {
            if (!this._cptIsPopupFooter()) {
                return;
            }
            var edit = this.mode === 'edit';
            this.$buttons.find('.o_cpt_popup_save, .o_cpt_popup_discard')
                .toggleClass('o_hidden', !edit);
            this.$buttons.find('.o_cpt_popup_edit')
                .toggleClass('o_hidden', edit);
            // Close + Load task info + Load all tasks always available
            this.$buttons.find(
                '.o_cpt_popup_close, .o_cpt_popup_load_task, .o_cpt_popup_load_all_tasks'
            ).removeClass('o_hidden');
        },
        _cptOnPopupSave: function () {
            var self = this;
            this._disableButtons();
            // stayInEdit false → readonly after save; do not execute special/close action
            this.saveRecord(this.handle, {stayInEdit: false})
                .then(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                })
                .guardedCatch(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                });
        },
        _cptOnPopupEdit: function () {
            var self = this;
            this._disableButtons();
            this.mutex.getUnlockedDef()
                .then(this._setMode.bind(this, 'edit'))
                .then(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                })
                .guardedCatch(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                });
        },
        _cptOnPopupDiscard: function (ev) {
            var self = this;
            this._disableButtons();
            this._discardChanges()
                .then(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                })
                .guardedCatch(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                });
        },
        _cptOnPopupLoadTask: function () {
            var self = this;
            var record = this.model.get(this.handle);
            var resId = record && record.res_id;
            if (!resId) {
                return;
            }
            this._disableButtons();
            var runLoad = function () {
                return self._rpc({
                    model: 'erp.service.contract',
                    method: 'action_load_task_info',
                    args: [[resId]],
                }).then(function () {
                    return self.reload();
                });
            };
            // Persist linked tasks first when dirty, then load sums onto CPT
            this.saveRecord(this.handle, {stayInEdit: true})
                .then(runLoad)
                .then(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                })
                .guardedCatch(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                });
        },
        _cptOnPopupLoadAllTasks: function () {
            var self = this;
            var record = this.model.get(this.handle);
            var resId = record && record.res_id;
            if (!resId) {
                return;
            }
            this._disableButtons();
            var runLoad = function () {
                return self._rpc({
                    model: 'erp.service.contract',
                    method: 'action_load_all_project_tasks',
                    args: [[resId]],
                }).then(function () {
                    return self.reload();
                });
            };
            this.saveRecord(this.handle, {stayInEdit: true})
                .then(runLoad)
                .then(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                })
                .guardedCatch(function () {
                    self._enableButtons();
                    self._cptSyncPopupFooterMode();
                });
        },
    });
});
