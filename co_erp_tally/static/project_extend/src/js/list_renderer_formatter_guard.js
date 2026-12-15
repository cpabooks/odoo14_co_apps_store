odoo.define('co_erp_tally.project_extend.list_renderer_formatter_guard', function (require) {
'use strict';

/**
 * Grouped project lists render handle/sequence cells on rows that are not
 * full BasicModel records. Those rows have no evalModifiers and crash the list.
 */
var BasicRenderer = require('web.BasicRenderer');

function ensureEvalModifiers(record) {
    if (record && typeof record.evalModifiers !== 'function') {
        record.evalModifiers = function () {
            return {};
        };
    }
    return record;
}

if (!BasicRenderer.prototype._cpabooksEvalModifiersGuardPatched) {
    BasicRenderer.prototype._cpabooksEvalModifiersGuardPatched = true;
    BasicRenderer.include({
        _registerModifiers: function (node, record, element, options) {
            ensureEvalModifiers(record);
            return this._super.apply(this, arguments);
        },
        _updateAllModifiers: function (record) {
            ensureEvalModifiers(record);
            return this._super.apply(this, arguments);
        },
    });
}

});
