odoo.define('co_erp_tally.erp_services.scope_policy_edit', function (require) {
"use strict";

var core = require('web.core');
var ListController = require('web.ListController');
var view_dialogs = require('web.view_dialogs');
require('web._select_create_controllers_registry');
var selectCreateRegistry = require('web.select_create_controllers_registry');

var _t = core._t;
var SCOPE_MODEL = 'erp.service.contract.scope';

function saveListController(controller) {
    if (!controller) {
        return Promise.resolve();
    }
    if (controller.renderer && controller.renderer.unselectRow) {
        return controller.renderer.unselectRow();
    }
    if (controller.handle && controller.saveRecord) {
        return controller.saveRecord(controller.handle, {stayInEdit: true});
    }
    return Promise.resolve();
}

function enableListEdit(controller) {
    if (!controller) {
        return Promise.resolve();
    }
    controller.editable = 'bottom';
    controller.mode = 'edit';
    if (controller.renderer) {
        controller.renderer.editable = 'bottom';
    }
    if (controller.reload) {
        return controller.reload();
    }
    return Promise.resolve();
}

ListController.include({
    init: function () {
        this._super.apply(this, arguments);
        this._scopePolicyEditing = false;
        if (this.modelName === SCOPE_MODEL) {
            this._scopePolicyArchEditable = this.editable || 'bottom';
            this.editable = false;
        }
    },
    renderButtons: function () {
        this._super.apply(this, arguments);
        if (this.modelName !== SCOPE_MODEL || !this.$buttons) {
            return;
        }
        if (this.$buttons.find('.o_scope_policy_edit').length) {
            this._syncScopePolicyButtons();
            return;
        }
        var self = this;
        var $edit = $('<button type="button" class="btn btn-primary o_scope_policy_edit"/>')
            .text(_t('Edit'))
            .on('click', function (ev) {
                ev.preventDefault();
                self._onScopePolicyEdit();
            });
        var $save = $('<button type="button" class="btn btn-primary o_scope_policy_save"/>')
            .text(_t('Save'))
            .on('click', function (ev) {
                ev.preventDefault();
                self._onScopePolicySave();
            });
        this.$buttons.prepend($save);
        this.$buttons.prepend($edit);
        this._syncScopePolicyButtons();
    },
    _syncScopePolicyButtons: function () {
        if (!this.$buttons) {
            return;
        }
        this.$buttons.find('.o_scope_policy_edit').toggle(!this._scopePolicyEditing);
        this.$buttons.find('.o_scope_policy_save').toggle(!!this._scopePolicyEditing);
        this.$buttons.find('.o_list_button_add').toggle(!!this._scopePolicyEditing);
    },
    _onScopePolicyEdit: function () {
        var self = this;
        this._scopePolicyEditing = true;
        return enableListEdit(this).then(function () {
            self._syncScopePolicyButtons();
        });
    },
    _onScopePolicySave: function () {
        return saveListController(this);
    },
});

if (selectCreateRegistry.SelectCreateListController) {
    selectCreateRegistry.SelectCreateListController.include({
        _onOpenRecord: function (ev) {
            if (this.modelName === SCOPE_MODEL) {
                ev.stopPropagation();
                return;
            }
            return this._super.apply(this, arguments);
        },
    });
}

view_dialogs.SelectCreateDialog.include({
    init: function () {
        this._super.apply(this, arguments);
        this._scopePolicyEditing = false;
        if (this.res_model === SCOPE_MODEL) {
            this.title = _t('Scope Policy');
            this.options.title = _t('Scope Policy');
            this.options.readonly = true;
        }
    },
    setup: function (fieldsViews) {
        if (this.res_model === SCOPE_MODEL) {
            this.options.list_view_options = _.extend({}, this.options.list_view_options, {
                readonly: !this._scopePolicyEditing,
                editable: this._scopePolicyEditing ? 'bottom' : false,
            });
        }
        return this._super.apply(this, arguments);
    },
    open: function () {
        var self = this;
        var opening = this._super.apply(this, arguments);
        if (this.res_model !== SCOPE_MODEL) {
            return opening;
        }
        this.opened().then(function () {
            self._injectScopePolicyHeaderEdit();
        });
        return opening;
    },
    _injectScopePolicyHeaderEdit: function () {
        var self = this;
        var $header = this.$modal.find('.modal-header');
        if (!$header.length || $header.find('.o_scope_policy_edit').length) {
            return;
        }
        var $btn = $('<button type="button" class="btn btn-primary btn-sm o_scope_policy_edit"/>')
            .text(_t('Edit'))
            .on('click', function (ev) {
                ev.preventDefault();
                self._enableScopePolicyEdit();
            });
        $header.find('.modal-title, h4, h3').first().after($btn);
        if (!$header.find('.o_scope_policy_edit').length) {
            $header.append($btn);
        }
    },
    _enableScopePolicyEdit: function () {
        var self = this;
        this._scopePolicyEditing = true;
        this.$modal.find('.o_scope_policy_edit').hide();
        return enableListEdit(this.viewController).then(function () {
            if (self.viewController) {
                self.viewController._scopePolicyEditing = true;
            }
        });
    },
    _prepareButtons: function () {
        if (this.res_model !== SCOPE_MODEL) {
            return this._super.apply(this, arguments);
        }
        var self = this;
        this.__buttons = [{
            text: _t('Save'),
            classes: 'btn-primary o_scope_policy_save',
            click: function () {
                return saveListController(self.viewController);
            },
        }, {
            text: _t('Close'),
            classes: 'btn-secondary o_form_button_cancel',
            close: true,
        }];
        if (!this.options.disable_multiple_selection) {
            this.__buttons.unshift({
                text: _t('Select'),
                classes: 'btn-primary o_select_button',
                disabled: true,
                close: true,
                click: async function () {
                    const values = await self.viewController.getSelectedRecordsWithDomain();
                    self.on_selected(values);
                },
            });
        }
    },
});

view_dialogs.FormViewDialog.include({
    init: function (parent, options) {
        options = options || {};
        if (options.res_model === SCOPE_MODEL) {
            var self = this;
            options.title = options.title || _t('Scope Policy');
            if (options.res_id && options.buttons === undefined) {
                options.readonly = true;
                options.buttons = [{
                    text: _t('Save'),
                    classes: 'btn-primary o_scope_policy_save',
                    click: function () {
                        if (self._save) {
                            return self._save();
                        }
                    },
                }, {
                    text: _t('Close'),
                    classes: 'btn-secondary o_form_button_cancel',
                    close: true,
                }];
            }
        }
        this._super(parent, options);
    },
    open: function () {
        var opening = this._super.apply(this, arguments);
        if (this.res_model === SCOPE_MODEL) {
            var self = this;
            this.opened().then(function () {
                self._injectScopePolicyHeaderEdit();
            });
        }
        return opening;
    },
    _injectScopePolicyHeaderEdit: function () {
        var self = this;
        var $header = this.$modal.find('.modal-header');
        if (!$header.length || $header.find('.o_scope_policy_edit').length) {
            return;
        }
        var $btn = $('<button type="button" class="btn btn-primary btn-sm o_scope_policy_edit"/>')
            .text(_t('Edit'))
            .on('click', function (ev) {
                ev.preventDefault();
                self._enableScopePolicyFormEdit();
            });
        $header.find('.modal-title, h4, h3').first().after($btn);
        if (!$header.find('.o_scope_policy_edit').length) {
            $header.append($btn);
        }
    },
    _enableScopePolicyFormEdit: function () {
        this.$modal.find('.o_scope_policy_edit').hide();
        if (this.form_view && this.form_view._setMode) {
            return this.form_view._setMode('edit');
        }
        return Promise.resolve();
    },
});

return {
    SCOPE_MODEL: SCOPE_MODEL,
};

});
