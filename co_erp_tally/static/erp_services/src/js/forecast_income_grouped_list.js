odoo.define('co_erp_tally.erp_services.forecast_income_grouped_list', function (require) {
"use strict";

var AbstractField = require('web.AbstractField');
var fieldRegistry = require('web.field_registry');
var viewRegistry = require('web.view_registry');

var VIEW_XMLIDS = {
    '3': 'co_erp_tally.view_erp_forecast_line_tree_3',
    '6': 'co_erp_tally.view_erp_forecast_line_tree_6',
    '12': 'co_erp_tally.view_erp_forecast_line_tree_12',
};

function forecastKeywordDomain(kw) {
    var tokens = _.filter((kw || '').trim().split(/\s+/), Boolean);
    if (!tokens.length) {
        return [];
    }
    var groups = _.map(tokens, function (token) {
        return [
            '|', '|', '|',
            ['task_id.name', 'ilike', token],
            ['task_id.task_seq', 'ilike', token],
            ['partner_id.name', 'ilike', token],
            ['invoice_frequency', 'ilike', token],
        ];
    });
    if (groups.length === 1) {
        return groups[0];
    }
    var domain = [];
    var i;
    for (i = 0; i < groups.length - 1; i++) {
        domain.push('&');
    }
    _.each(groups, function (group) {
        domain = domain.concat(group);
    });
    return domain;
}

var ForecastIncomeGroupedList = AbstractField.extend({
    className: 'o_forecast_income_grouped_list',
    supportedFieldTypes: ['char'],
    resetOnAnyFieldChange: true,

    init: function () {
        this._super.apply(this, arguments);
        this.controller = null;
        this._keyword = '';
        this._fieldsViews = null;
        this._listHost = null;
    },

    _getForecastId: function () {
        return this.res_id || (this.record && this.record.res_id);
    },

    _getMonthSpan: function () {
        var data = this.record && this.record.data;
        return (data && data.month_span) || '12';
    },

    _incomeDomain: function () {
        var forecastId = this._getForecastId();
        return [['forecast_id', '=', forecastId], ['display_type', '=', false)].concat(
            forecastKeywordDomain(this._keyword)
        );
    },

    _destroyController: function () {
        if (this.controller) {
            try {
                this.controller.destroy();
            } catch (e) {
                /* ignore nested list teardown */
            }
            this.controller = null;
        }
    },

    destroy: function () {
        this._destroyController();
        this._super.apply(this, arguments);
    },

    _renderSearchBar: function () {
        var self = this;
        if (this.$el.find('.cpa_forecast_income_search').length) {
            this.$el.find('.cpa_forecast_global_search_input').val(this._keyword);
            return;
        }
        var $bar = $(
            '<div class="cpa_forecast_income_search">' +
                '<input type="search" class="cpa_forecast_global_search_input" ' +
                'placeholder="Search task, partner, frequency…" autocomplete="off"/>' +
            '</div>' +
            '<div class="cpa_forecast_income_list_host"/>'
        );
        this.$el.prepend($bar);
        this._listHost = this.$el.find('.cpa_forecast_income_list_host');
        this.$el.find('.cpa_forecast_global_search_input').val(this._keyword);
        this.$el.off('input.cpaForecastKw').on('input.cpaForecastKw', '.cpa_forecast_global_search_input',
            _.debounce(function () {
                self._keyword = ($(this).val() || '').toString();
                self._reloadIncomeDomain();
            }, 200)
        );
    },

    _reloadIncomeDomain: function () {
        if (!this.controller || !this.controller.reload) {
            return this._mountIncomeList();
        }
        return this.controller.reload({domain: this._incomeDomain()}).then(function () {
            return true;
        }).catch(function () {
            return true;
        });
    },

    _mountIncomeList: function () {
        var self = this;
        var forecastId = this._getForecastId();
        var $host = this.$el.find('.cpa_forecast_income_list_host');
        if (!$host.length) {
            this._renderSearchBar();
            $host = this.$el.find('.cpa_forecast_income_list_host');
        }
        this._destroyController();
        $host.empty();
        if (!forecastId || !this._fieldsViews || !this._fieldsViews.list) {
            return Promise.resolve();
        }
        var ListView = viewRegistry.get('list');
        var listView = new ListView(this._fieldsViews.list, {
            action: {
                name: 'Income',
                res_model: 'erp.forecast.line',
                controlPanelFieldsView: this._fieldsViews.search,
                views: [[false, 'list']],
            },
            modelName: 'erp.forecast.line',
            context: {
                search_default_group_invoice_frequency: 1,
                default_forecast_id: forecastId,
            },
            domain: this._incomeDomain(),
            withSearchPanel: false,
            withBreadcrumbs: false,
            hasSelectors: true,
            isEmbedded: true,
            displayName: 'Income',
        });
        return listView.getController(this).then(function (controller) {
            self.controller = controller;
            return controller.appendTo($host);
        }).catch(function () {
            $host.text('Income list failed to load. Refresh the page.');
        });
    },

    _render: function () {
        var self = this;
        var forecastId = this._getForecastId();
        this._renderSearchBar();
        if (!forecastId) {
            this.$el.find('.cpa_forecast_income_list_host').text('Save the forecast, then press Load Task.');
            return Promise.resolve();
        }
        var xmlid = VIEW_XMLIDS[this._getMonthSpan()] || VIEW_XMLIDS['12'];
        return this._rpc({
            model: 'ir.model.data',
            method: 'xmlid_to_res_id',
            args: [xmlid],
        }).then(function (viewId) {
            return self.loadViews('erp.forecast.line', {
                search_default_group_invoice_frequency: 1,
                default_forecast_id: forecastId,
            }, [[viewId, 'list'], [false, 'search']], {load_filters: true});
        }).then(function (fieldsViews) {
            self._fieldsViews = fieldsViews || null;
            return self._mountIncomeList();
        }).catch(function () {
            self.$el.find('.cpa_forecast_income_list_host').text('Income list failed to load. Refresh the page.');
        });
    },
});

fieldRegistry.add('forecast_income_grouped_list', ForecastIncomeGroupedList);
return ForecastIncomeGroupedList;

});
