odoo.define('co_erp_tally.tally.forecast_list_renderer', function (require) {
"use strict";

var FormController = require('web.FormController');
var ListController = require('web.ListController');
var ListRenderer = require('web.ListRenderer');
var rpc = require('web.rpc');

function parseForecastNumber(value) {
    if (value === undefined || value === null) {
        return 0;
    }
    var normalized = String(value).replace(/,/g, '').trim();
    var parsed = parseFloat(normalized);
    return isNaN(parsed) ? 0 : parsed;
}

function formatForecastNumber(value) {
    var parsed = parseForecastNumber(value);
    return parsed.toLocaleString(undefined, {
        minimumFractionDigits: 0,
        maximumFractionDigits: 0,
    });
}

ListRenderer.include({
    _renderRow: function (record) {
        var $row = this._super.apply(this, arguments);
        var isForecastModel = this.state && ['forecast.line.income', 'forecast.line.expense'].indexOf(this.state.model) !== -1;
        if (isForecastModel && record.data && record.data.display_type === 'line_section') {
            $row.addClass('cpa_forecast_section_row');
        }
        return $row;
    },
});

ListController.include({
    _getForecastMisBudgetId: function () {
        var misId = this.initialState && this.initialState.context && this.initialState.context.default_mis_id;
        if (misId) {
            return misId;
        }
        var parent = this.getParent && this.getParent();
        while (parent) {
            if (parent.state && parent.state.model === 'mis.budget' && parent.state.res_id) {
                return parent.state.res_id;
            }
            if (parent.handle && parent.handle.model === 'mis.budget' && parent.handle.res_id) {
                return parent.handle.res_id;
            }
            parent = parent.getParent && parent.getParent();
        }
        return false;
    },

    _openForecastLedgerWizard: function (modelName) {
        var misId = this._getForecastMisBudgetId();
        if (!misId) {
            return Promise.resolve();
        }
        var method = modelName === 'forecast.line.income'
            ? 'action_open_forecast_income_ledger_wizard'
            : 'action_open_forecast_expense_ledger_wizard';
        var self = this;
        return rpc.query({
            model: 'mis.budget',
            method: method,
            args: [[misId]],
        }).then(function (action) {
            var doAction = self.do_action || function (act, opts) {
                self.trigger_up('do_action', {action: act, options: opts || {}});
            };
            return doAction.call(self, action, {
                on_close: function () {
                    if (self.trigger_up) {
                        self.trigger_up('reload');
                    }
                },
            });
        });
    },

    _onAddRecord: function (ev) {
        var modelName = this.modelName || (this.renderer && this.renderer.state && this.renderer.state.model);
        if (['forecast.line.income', 'forecast.line.expense'].indexOf(modelName) !== -1) {
            var self = this;
            if (ev && ev.stopPropagation) {
                ev.stopPropagation();
            }
            if (ev && ev.preventDefault) {
                ev.preventDefault();
            }
            return this._openForecastLedgerWizard(modelName).catch(function () {
                return self._super.apply(self, arguments);
            });
        }
        return this._super.apply(this, arguments);
    },
});

FormController.include({
    start: function () {
        var result = this._super.apply(this, arguments);
        this._bindForecastAllocationPreview();
        return result;
    },

    destroy: function () {
        if (this.$el) {
            this.$el.off('.cpabooksForecastAlloc');
        }
        return this._super.apply(this, arguments);
    },

    _bindForecastAllocationPreview: function () {
        if (this.$el) {
            this.$el.off('.cpabooksForecastAlloc');
            this.$el.on(
                'input.cpabooksForecastAlloc change.cpabooksForecastAlloc',
                'td[data-name="allocated_amount"] input',
                this._updateForecastAllocationPreview.bind(this)
            );
            this.$el.on(
                'change.cpabooksForecastAlloc',
                '.cpa_forecast_view_select',
                this._onForecastViewChange.bind(this)
            );
        }
    },

    _onForecastViewChange: function (ev) {
        var $select = $(ev.currentTarget);
        var recordId = parseInt($select.data('record-id'), 10);
        var value = $select.val();
        if (!recordId || !value) {
            return;
        }
        return rpc.query({
            model: 'mis.budget',
            method: 'write',
            args: [[recordId], { forecast_view_mode: value }],
        }).then(function() {
            this.reload();
        }.bind(this));
    },

    _updateForecastAllocationPreview: function (ev) {
        var modelName = this.modelName || (this.renderer && this.renderer.state && this.renderer.state.model);
        if (['forecast.allocation.wizard', 'forecast.allocation.add.wizard'].indexOf(modelName) === -1) {
            return;
        }
        var $input = $(ev.currentTarget);
        var $row = $input.closest('tr');
        var originalAmount = parseForecastNumber($row.find('td[data-name="target_original_amount"]').text());
        var allocation = parseForecastNumber($input.val());
        if (allocation < 0) {
            allocation = 0;
            $input.val('0');
        }
        if (originalAmount >= 0 && allocation > originalAmount) {
            allocation = originalAmount;
            $input.val(formatForecastNumber(allocation));
        }
        var netPending = Math.max(originalAmount - allocation, 0);
        $row.find('td[data-name="target_pending_amount"]').text(formatForecastNumber(netPending));

        if (modelName !== 'forecast.allocation.wizard') {
            return;
        }
        var baseAmount = parseForecastNumber(this.$('.o_field_widget[name="source_original_amount"] input').val());
        var totalAllocation = 0;
        this.$('td[data-name="allocated_amount"] input').each(function () {
            totalAllocation += parseForecastNumber($(this).val());
        });
        var sourcePending = Math.max(baseAmount - totalAllocation, 0);
        this.$('.o_field_widget[name="source_allocated_amount"] input').val(formatForecastNumber(totalAllocation));
        this.$('.o_field_widget[name="source_remaining_amount"] input').val(formatForecastNumber(sourcePending));
    },

    _onButtonClicked: function (ev) {
        var attrs = ev.data && ev.data.attrs;
        var modelName = this.modelName || (this.renderer && this.renderer.state && this.renderer.state.model);
        if (['forecast.allocation.wizard', 'forecast.allocation.add.wizard'].indexOf(modelName) !== -1 &&
            attrs && ['action_save_allocations', 'action_add_selected_lines'].indexOf(attrs.name) !== -1) {
            if (document.activeElement && typeof document.activeElement.blur === 'function') {
                document.activeElement.blur();
            }
            ev.stopPropagation();
            var self = this;
            var _super = this._super.bind(this);
            return this.saveRecord(this.handle, { stayInEdit: true }).then(function () {
                self._updateForecastAllocationPreview({ currentTarget: self.$('td[data-name="allocated_amount"] input').first() });
                return _super(ev);
            });
        }
        return this._super.apply(this, arguments);
    },
});

});
