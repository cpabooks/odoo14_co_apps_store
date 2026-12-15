odoo.define('co_erp_tally.erp_services.number_trim', function (require) {
"use strict";

/**
 * Budget list floats: whole numbers; empty/False cells stay blank.
 * Numeric 0 (user typed zero) still shows as "0".
 */
var FieldFloat = require('web.basic_fields').FieldFloat;
var fieldUtils = require('web.field_utils');

var MONTH_AMOUNT_RE = /^(actual_|budget_|payment_)[a-z]+_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/;

function isBudgetFloatContext(widget) {
    if (!widget) {
        return false;
    }
    if (widget.$el && widget.$el.closest &&
            widget.$el.closest('.cpa_budget_tree, .cpa_mis_budget_sheet, .cpa_summary_wrapper').length) {
        return true;
    }
    var name = widget.name || '';
    return /^(actual_|budget_|payment_|income_|expense_)/.test(name);
}

function isEmptyBudgetAmount(value) {
    return value === false || value === null || value === undefined || value === '';
}

FieldFloat.include({
    /**
     * @override
     * Empty input → False (blank cell), not 0.
     */
    _parseValue: function (value) {
        if (isBudgetFloatContext(this) && MONTH_AMOUNT_RE.test(this.name || '')) {
            if (value === false || value === null || value === undefined) {
                return false;
            }
            var raw = (value || '').toString().trim();
            if (!raw) {
                return false;
            }
        }
        return this._super.apply(this, arguments);
    },

    _formatValue: function (value) {
        if (isBudgetFloatContext(this)) {
            if (isEmptyBudgetAmount(value)) {
                return '';
            }
            // Keep explicit 0 visible; only unset/False stays blank.
            return fieldUtils.format.float(
                value,
                this.field,
                _.extend({}, this.nodeOptions || {}, {digits: [69, 0]})
            );
        }
        return this._super.apply(this, arguments);
    },
});

});

