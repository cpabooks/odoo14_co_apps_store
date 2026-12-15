odoo.define('co_erp_tally.erp_services.erp_task_doc_log_lines', function (require) {
    "use strict";

    var relationalFields = require('web.relational_fields');
    var registry = require('web.field_registry');

    /**
     * Doc Log one2many stays editable while the unified task form is readonly.
     */
    var ErpTaskDocLogLines = relationalFields.FieldOne2Many.extend({
        className: 'o_field_one2many o_erp_task_doc_log_lines',

        init: function () {
            this._super.apply(this, arguments);
            this._unlockEditable();
        },

        reset: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                self._unlockEditable();
                self._patchRendererSafety();
            });
        },

        _isFormReadonly: function () {
            return !!(this.$el && this.$el.closest('.o_form_view.o_form_readonly').length);
        },

        _shouldAutoPersist: function () {
            return !!this.res_id && this._isFormReadonly();
        },

        _unlockEditable: function () {
            this.mode = 'edit';
            this.isReadonly = false;
            if (this.view && this.view.arch) {
                this.editable = this.view.arch.attrs.editable || 'bottom';
            } else {
                this.editable = this.editable || 'bottom';
            }
        },

        _patchRendererSafety: function () {
            var renderer = this.renderer;
            if (!renderer || renderer._cpabooksDocLogSafeSelect) {
                return;
            }
            renderer._cpabooksDocLogSafeSelect = true;
            var originalSelectCell = renderer._selectCell;
            renderer._selectCell = function (rowIndex, fieldIndex, options) {
                var recordID = this._getRecordID(rowIndex);
                if (!recordID || !this._getRecord(recordID)) {
                    this.currentRow = null;
                    this.currentFieldIndex = -1;
                    return Promise.resolve();
                }
                return originalSelectCell.call(this, rowIndex, fieldIndex, options);
            };
        },

        _clearRendererSelection: function () {
            var renderer = this.renderer;
            if (!renderer) {
                return;
            }
            renderer.currentRow = null;
            renderer.currentFieldIndex = -1;
        },

        _render: function () {
            var self = this;
            this._unlockEditable();
            return this._super.apply(this, arguments).then(function () {
                self._unlockEditable();
                self._patchRendererSafety();
            });
        },

        _setValue: function (value, options) {
            if (!this._shouldAutoPersist()) {
                return this._super.apply(this, arguments);
            }
            options = _.extend({}, options, {doNotSetDirty: true});
            var self = this;
            var originalTriggerUp = this.trigger_up;
            this.trigger_up = function (name, data) {
                if (name === 'field_changed') {
                    data = _.extend({}, data, {
                        force_save: false,
                        doNotSetDirty: true,
                    });
                }
                return originalTriggerUp.call(self, name, data);
            };
            return this._super.call(this, value, options).finally(function () {
                self.trigger_up = originalTriggerUp;
            });
        },

        _getLineVals: function (line) {
            var data = line.data || {};
            return {
                sequence: data.sequence || 10,
                name: data.name || false,
                attach_doc: data.attach_doc || false,
                attach_doc_filename: data.attach_doc_filename || false,
                screenshot_log: data.screenshot_log || false,
                note: data.note || false,
            };
        },

        _lineHasContent: function (data) {
            data = data || {};
            return !!(
                (data.name || '').trim() ||
                data.attach_doc ||
                data.screenshot_log ||
                (data.note || '').trim()
            );
        },

        _reloadDocLogLines: function () {
            var self = this;
            this._clearRendererSelection();
            return new Promise(function (resolve, reject) {
                self.trigger_up('reload', {
                    fieldNames: ['erp_document_line_ids'],
                    onSuccess: resolve,
                    onFailure: reject,
                });
            });
        },

        _saveLine: function (recordID) {
            if (!this._shouldAutoPersist()) {
                return this._super.apply(this, arguments);
            }
            var self = this;
            var line = _.find(this.value.data, function (record) {
                return record.id === recordID;
            });
            if (!line) {
                return Promise.resolve();
            }
            var isNew = !line.res_id;
            if (!this._lineHasContent(line.data) && isNew) {
                return this._setValue({
                    operation: 'DELETE',
                    ids: [recordID],
                }).then(function () {
                    return self._updateControlPanel({size: self.value.count});
                });
            }
            var vals = this._getLineVals(line);
            if (isNew) {
                vals.task_id = this.res_id;
                return this._rpc({
                    model: 'erp.service.task.document',
                    method: 'create',
                    args: [vals],
                }).then(function () {
                    return self._reloadDocLogLines();
                });
            }
            return this._rpc({
                model: 'erp.service.task.document',
                method: 'write',
                args: [[line.res_id], vals],
            });
        },

        _onRemoveRecord: function (ev) {
            if (!this._shouldAutoPersist()) {
                return this._super.apply(this, arguments);
            }
            ev.stopPropagation();
            var self = this;
            var id = ev.data.id;
            var line = _.find(this.value.data, function (record) {
                return record.id === id;
            });
            if (line && line.res_id) {
                return this._rpc({
                    model: 'erp.service.task.document',
                    method: 'unlink',
                    args: [[line.res_id]],
                }).then(function () {
                    return self._reloadDocLogLines();
                });
            }
            return this._setValue({operation: 'DELETE', ids: [id]});
        },
    });

    registry.add('erp_task_doc_log_lines', ErpTaskDocLogLines);

    return ErpTaskDocLogLines;
});
