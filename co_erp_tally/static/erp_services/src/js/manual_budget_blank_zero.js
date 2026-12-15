odoo.define('co_erp_tally.erp_services.manual_budget_blank_zero', function (require) {
    'use strict';

    /**
     * Manual Budgeting - Edit Lines: show an empty cell instead of 0.00 (still editable).
     */
    var basicFields = require('web.basic_fields');
    var fieldRegistry = require('web.field_registry');

    var BlankZeroFloat = basicFields.FieldFloat.extend({
        _formatValue: function (value) {
            if (!value && this.mode === 'readonly') {
                return '';
            }
            return this._super.apply(this, arguments);
        },
    });

    fieldRegistry.add('cpa_blank_zero', BlankZeroFloat);
    return BlankZeroFloat;
});
