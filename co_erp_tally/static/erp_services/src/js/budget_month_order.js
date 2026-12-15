odoo.define('co_erp_tally.erp_services.budget_month_order', function (require) {
"use strict";

var FormController = require('web.FormController');
var FormRenderer = require('web.FormRenderer');
var ListRenderer = require('web.ListRenderer');

var MONTH_KEYS = [
    'jan', 'feb', 'mar', 'apr', 'may', 'jun',
    'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
];
var MONTH_LABELS = {
    jan: 'JAN', feb: 'FEB', mar: 'MAR', apr: 'APR',
    may: 'MAY', jun: 'JUN', jul: 'JUL', aug: 'AUG',
    sep: 'SEP', oct: 'OCT', nov: 'NOV', dec: 'DEC',
};
var MONTH_RE = /^(.*)_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/;

function monthOrderFromStart(start) {
    var idx = MONTH_KEYS.indexOf(start || 'jan');
    if (idx < 0) {
        idx = 0;
    }
    return MONTH_KEYS.slice(idx).concat(MONTH_KEYS.slice(0, idx));
}

function readStartMonthFromDom() {
    var $wrap = $('.o_form_view .o_field_widget[name="forecast_mon_cy"]').first();
    if (!$wrap.length) {
        return null;
    }
    var $sel = $wrap.find('select');
    if ($sel.length && $sel.val()) {
        return $sel.val();
    }
    // many2one-like selection readonly text
    var txt = ($wrap.text() || '').trim().toLowerCase();
    var map = {
        january: 'jan', february: 'feb', march: 'mar', april: 'apr',
        may: 'may', june: 'jun', july: 'jul', august: 'aug',
        september: 'sep', october: 'oct', november: 'nov', december: 'dec',
    };
    if (map[txt]) {
        return map[txt];
    }
    if (MONTH_KEYS.indexOf(txt.slice(0, 3)) !== -1) {
        return txt.slice(0, 3);
    }
    return null;
}

function startMonthFromPeriod(raw) {
    if (!raw) {
        return null;
    }
    if (raw instanceof Date && !isNaN(raw.getTime())) {
        return MONTH_KEYS[raw.getMonth()] || null;
    }
    if (typeof raw === 'object') {
        if (typeof raw.month === 'function') {
            return MONTH_KEYS[raw.month()] || null;
        }
        if (raw._isAMomentObject && typeof raw.toDate === 'function') {
            return startMonthFromPeriod(raw.toDate());
        }
    }
    var iso = String(raw).match(/(\d{4})-(\d{1,2})/);
    if (iso) {
        var idx = parseInt(iso[2], 10) - 1;
        return idx >= 0 && idx < 12 ? MONTH_KEYS[idx] : null;
    }
    return null;
}

function getBudgetStartMonth(widget) {
    var parent = widget;
    var guard = 0;
    while (parent && guard < 40) {
        var data = null;
        if (parent.state && parent.state.model === 'mis.budget' && parent.state.data) {
            data = parent.state.data;
        } else if (parent.record && parent.record.model === 'mis.budget' && parent.record.data) {
            data = parent.record.data;
        } else if (parent.record && parent.record.data &&
                (parent.model === 'mis.budget' ||
                 (parent.record.fields && parent.record.fields.budget_period_from))) {
            data = parent.record.data;
        }
        if (data) {
            var fromPeriod = startMonthFromPeriod(data.budget_period_from);
            if (fromPeriod) {
                return fromPeriod;
            }
            return data.forecast_mon_cy || 'jan';
        }
        parent = parent.getParent && parent.getParent();
        guard += 1;
    }
    return readStartMonthFromDom() || 'jan';
}

/**
 * Reorder ListRenderer.columns so header + body cells stay aligned.
 * Must run BEFORE _super/_renderView paints the table.
 */
function reorderColumnsArray(columns, startMonth) {
    if (!columns || !columns.length) {
        return false;
    }
    var before = [];
    var months = {};
    var after = [];
    var prefix = null;
    var seenMonth = false;

    _.each(columns, function (col) {
        var name = col && col.attrs && col.attrs.name;
        var match = name && String(name).match(MONTH_RE);
        if (match) {
            if (!prefix) {
                prefix = match[1];
            }
            if (match[1] === prefix) {
                months[match[2]] = col;
                col.attrs.string = MONTH_LABELS[match[2]] || match[2].toUpperCase();
                seenMonth = true;
                return;
            }
        }
        if (!seenMonth) {
            before.push(col);
        } else {
            after.push(col);
        }
    });

    if (Object.keys(months).length !== 12) {
        return false;
    }
    var order = monthOrderFromStart(startMonth);
    var reordered = before.concat(order.map(function (key) {
        return months[key];
    })).concat(after);
    // mutate in place so renderer keeps same array ref
    columns.length = 0;
    Array.prototype.push.apply(columns, reordered);
    return true;
}

function looksLikeBudgetMonthList(renderer) {
    var cols = renderer.columns || [];
    if (!cols.length && renderer.arch && renderer.arch.children) {
        cols = renderer.arch.children;
    }
    return _.some(cols, function (col) {
        var name = col && col.attrs && col.attrs.name;
        return name && /^(budget_cy|budget_ly|actual_cy|actual_ly|payment_cyp)_/.test(name);
    });
}

function applyBudgetMonthOrder(renderer) {
    if (!looksLikeBudgetMonthList(renderer) || !renderer.columns) {
        return;
    }
    reorderColumnsArray(renderer.columns, getBudgetStartMonth(renderer));
}

ListRenderer.include({
    /**
     * Columns are rebuilt from arch in _processColumns — reorder AFTER that
     * so header + body cells stay aligned with Start Month.
     */
    _processColumns: function () {
        this._super.apply(this, arguments);
        applyBudgetMonthOrder(this);
    },
    _renderView: function () {
        // Safety: columns may already exist from willStart/updateState
        applyBudgetMonthOrder(this);
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self.$el.closest('.table-responsive').scrollLeft(0);
            self.$el.scrollLeft(0);
        });
    },
});

FormRenderer.include({
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (!self.state || self.state.model !== 'mis.budget') {
                return;
            }
            // After notebook/tab paint, nudge embedded lists to re-render order if needed
            setTimeout(function () {
                self.$('.table-responsive').scrollLeft(0);
            }, 0);
        });
    },
});

FormController.include({
    _onFieldChanged: function (event) {
        var result = this._super.apply(this, arguments);
        var changes = event.data && event.data.changes;
        if (this.modelName === 'mis.budget' && changes &&
                (changes.forecast_mon_cy ||
                 changes.budget_period_from ||
                 changes.budget_period_to)) {
            var self = this;
            // Re-order month columns in-place. Do NOT full-reload from DB —
            // that discarded the unsaved Start Month and snapped back to January.
            Promise.resolve(result).then(function () {
                setTimeout(function () {
                    var d = self.renderer && self.renderer.state && self.renderer.state.data;
                    if (self.renderer && self.renderer._cpaApplyPeriodDates &&
                            d && d.budget_period_from && d.budget_period_to &&
                            (changes.budget_period_from || changes.budget_period_to)) {
                        self.renderer._cpaApplyPeriodDates(
                            d.budget_period_from, d.budget_period_to, null, false);
                        return;
                    }
                    self._cpabooksRefreshBudgetMonthColumns();
                    if (self.renderer && self.renderer._cpaBudgetApplyMonthSpan) {
                        self.renderer._cpaBudgetApplyMonthSpan();
                    }
                    if (self.renderer && self.renderer._cpaBudgetApplyRowFilters) {
                        self.renderer._cpaBudgetApplyRowFilters();
                    }
                }, 0);
            });
        }
        return result;
    },

    _cpabooksRefreshBudgetMonthColumns: function () {
        var renderer = this.renderer;
        if (!renderer) {
            return Promise.resolve();
        }
        var defs = [];
        var widgetsMap = renderer.allFieldWidgets || {};
        _.each(widgetsMap, function (widgets) {
            _.each(widgets || [], function (widget) {
                var list = widget && widget.renderer;
                if (!list || !looksLikeBudgetMonthList(list)) {
                    return;
                }
                applyBudgetMonthOrder(list);
                if (typeof list._renderView === 'function') {
                    defs.push(list._renderView());
                }
            });
        });
        return defs.length ? Promise.all(defs) : Promise.resolve();
    },
});

return {
    monthOrderFromStart: monthOrderFromStart,
    reorderColumnsArray: reorderColumnsArray,
};
});

