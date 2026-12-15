odoo.define('co_erp_tally.erp_services.forecast_list_renderer', function (require) {
"use strict";

var FormController = require('web.FormController');
var FormRenderer = require('web.FormRenderer');
var ListController = require('web.ListController');
var ListRenderer = require('web.ListRenderer');
var FieldOne2Many = require('web.relational_fields').FieldOne2Many;
var fieldRegistry = require('web.field_registry');
var rpc = require('web.rpc');
var Dialog = require('web.Dialog');
var core = require('web.core');

var _t = core._t;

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

function formatForecastHours(value) {
    var parsed = parseForecastNumber(value);
    var digits = Math.abs(parsed - Math.round(parsed)) < 0.0005 ? 0 : 1;
    return parsed.toLocaleString(undefined, {
        minimumFractionDigits: digits,
        maximumFractionDigits: 1,
    });
}

function isMonthAmountField(name) {
    return !!(name && /^(amount_jul|amount_aug|amount_sep|amount_oct|amount_nov|amount_dec|amount_jan|amount_feb|amount_mar|amount_apr|amount_may|amount_jun)$/.test(name));
}

function isForecastSumField(name) {
    return name === 'contract_amount' || name === 'est_hours_freq' || (name && name.indexOf('amount_') === 0);
}

function isAmountField(name) {
    return name === 'contract_amount' || name === 'est_hours_freq' || (name && name.indexOf('amount_') === 0);
}

function isForecastSectionRow($el) {
    return $el.hasClass('cpa_forecast_section_row') || $el.hasClass('o_is_line_section');
}

function forecastFieldDisplay(value) {
    if (value === undefined || value === null || value === false) {
        return '';
    }
    if (typeof value === 'object') {
        if (value.data) {
            return (value.data.display_name || value.data.name || '').toString();
        }
        if (value.display_name) {
            return value.display_name.toString();
        }
    }
    return String(value);
}

function forecastRecordSearchHaystack(rec) {
    var d = (rec && rec.data) || {};
    return [
        forecastFieldDisplay(d.line_label),
        forecastFieldDisplay(d.name),
        forecastFieldDisplay(d.section_name),
        forecastFieldDisplay(d.partner_id),
        forecastFieldDisplay(d.task_id),
        forecastFieldDisplay(d.invoice_frequency),
        forecastFieldDisplay(d.task_status),
        forecastFieldDisplay(d.contract_amount),
    ].join(' ').replace(/\s+/g, ' ').toLowerCase();
}

function forecastKeywordTokens(kw) {
    return _.filter(((kw || '') + '').trim().toLowerCase().split(/\s+/), Boolean);
}

function forecastHaystackMatchesTokens(hay, tokens) {
    if (!tokens.length) {
        return true;
    }
    for (var i = 0; i < tokens.length; i++) {
        if (hay.indexOf(tokens[i]) === -1) {
            return false;
        }
    }
    return true;
}

var FieldFloat = require('web.basic_fields').FieldFloat;
FieldFloat.include({
    _formatValue: function (value) {
        var model = this.record && this.record.model;
        if (this.mode !== 'edit' && model === 'erp.forecast.line' && isAmountField(this.name) && !parseForecastNumber(value)) {
            return '-';
        }
        return this._super.apply(this, arguments);
    },
});

var ForecastIncomeListRenderer = ListRenderer.extend({
    events: _.extend({}, ListRenderer.prototype.events, {
        'click tbody tr.cpa_forecast_section_row': '_onForecastSectionClick',
        'click thead th[data-name="line_selected"]': '_onSelectAllForecastLines',
        'mousedown thead th[data-name="line_selected"]': '_onSelectMouseDown',
        'mousedown td[data-name="line_selected"]': '_onSelectMouseDown',
        'click td[data-name="line_selected"]': '_onToggleForecastSelect',
        'click td[data-name="alloc_partner_label"]': '_onAllocPartnerLabelClick',
        'click td[data-name="line_label"]': '_onForecastLineLabelClick',
        'mousedown td[data-name="amount_paid"]': '_onSelectMouseDown',
        'mousedown td[data-name="amount_allocated"]': '_onSelectMouseDown',
        'mousedown td[data-name="avl_time_monthly"]': '_onSelectMouseDown',
        'change .cpa_forecast_paid_input': '_onPaidAmountChange',
        'change .cpa_forecast_alloc_input': '_onAllocatedAmountChange',
        'change .cpa_forecast_avl_input': '_onAvlTimeChange',
    }),
    init: function () {
        this._super.apply(this, arguments);
        this._sectionOpen = {};
    },
    _isRecordEditable: function (recordID) {
        var record = this._getRecord ? this._getRecord(recordID) : null;
        if (!record) {
            record = _.find(this.state.data || [], function (rec) {
                return rec.id === recordID;
            });
        }
        if (record && record.data && record.data.display_type === 'line_section') {
            return false;
        }
        return this._super.apply(this, arguments);
    },
    _selectRow: function (rowIndex) {
        var recordID = this._getRecordID ? this._getRecordID(rowIndex) : null;
        var record = recordID && this._getRecord ? this._getRecord(recordID) : null;
        if (record && record.data && record.data.display_type === 'line_section') {
            return Promise.resolve();
        }
        return this._super.apply(this, arguments);
    },
    start: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self._bindForecastSectionCapture();
        });
    },
    destroy: function () {
        this._unbindForecastSectionCapture();
        return this._super.apply(this, arguments);
    },
    _bindForecastSectionCapture: function () {
        var self = this;
        this._unbindForecastSectionCapture();
        if (!this.el) {
            return;
        }
        this._forecastSectionCapture = function (ev) {
            var tr = ev.target && ev.target.closest &&
                ev.target.closest('tr.cpa_forecast_section_row, tr.o_is_line_section');
            if (!tr || !self.el.contains(tr)) {
                return;
            }
            if (ev.target.closest && ev.target.closest(
                '.o_handle_cell, .o_list_record_selector, td[data-name="line_selected"], td[data-name="avl_time_monthly"], .cpa_forecast_avl_input'
            )) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            if (ev.stopImmediatePropagation) {
                ev.stopImmediatePropagation();
            }
            self._toggleForecastSection($(tr));
        };
        this.el.addEventListener('click', this._forecastSectionCapture, true);
    },
    _unbindForecastSectionCapture: function () {
        if (this.el && this._forecastSectionCapture) {
            this.el.removeEventListener('click', this._forecastSectionCapture, true);
        }
        this._forecastSectionCapture = null;
    },
    _forecastFolded: function () {
        var $form = this.$el && this.$el.closest('.o_form_view, .o_view_controller');
        if ($form && $form.length) {
            if ($form.hasClass('cpa_forecast_groups_folded')) {
                return true;
            }
            // Unfold button (oe_highlight) visible => groups are folded
            if ($form.find('button[name="action_toggle_income_fold"].oe_highlight:visible').length) {
                return true;
            }
        }
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget.record && widget.record.data && widget.record.data.income_group_folded !== undefined) {
                return !!widget.record.data.income_group_folded;
            }
            widget = widget.getParent && widget.getParent();
        }
        return false;
    },
    _forecastResId: function () {
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget.record && widget.record.res_id && widget.record.data &&
                widget.record.data.frequency_view_mode !== undefined) {
                return widget.record.res_id;
            }
            widget = widget.getParent && widget.getParent();
        }
        return 0;
    },
    _foldStorageKey: function () {
        return 'cpa_forecast_fold_' + this._forecastResId() + '_' + this._forecastGroupMode();
    },
    _sectionLabel: function ($section) {
        var $title = $section.find('td.o_forecast_section_title');
        var raw = $title.attr('data-section-label') || $.trim($title.text()) || '';
        return String(raw).replace(/\s*\(\d+\)\s*$/, '');
    },
    _sectionKey: function ($section) {
        return this._sectionLabel($section) || String($section.attr('data-section-id') || $section.data('id') || '');
    },
    _loadSectionOpen: function () {
        var folded = this._forecastFolded();
        try {
            var payload = JSON.parse(window.sessionStorage.getItem(this._foldStorageKey()) || '{}');
            if (payload.folded !== folded) {
                this._sectionOpen = {};
                this._saveSectionOpen();
                return;
            }
            this._sectionOpen = payload.sections || {};
        } catch (e) {
            this._sectionOpen = {};
        }
    },
    _saveSectionOpen: function () {
        try {
            window.sessionStorage.setItem(this._foldStorageKey(), JSON.stringify({
                folded: this._forecastFolded(),
                sections: this._sectionOpen || {},
            }));
        } catch (e) {
            // ignore quota / private mode
        }
    },
    _toggleForecastSection: function ($section) {
        if (!$section || !$section.length) {
            return;
        }
        var key = this._sectionKey($section);
        var open = !$section.hasClass('o_forecast_section_open');
        this._sectionOpen[key] = open;
        this._saveSectionOpen();
        this._applySectionFold($section, open);
    },
    _onForecastSectionClick: function (ev) {
        if ($(ev.target).closest('.o_handle_cell, .o_list_record_selector, .o_list_record_remove, td[data-name="line_selected"], td[data-name="avl_time_monthly"], .cpa_forecast_avl_input').length) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.stopImmediatePropagation) {
            ev.stopImmediatePropagation();
        }
        this._toggleForecastSection($(ev.currentTarget).closest('tr'));
    },
    _onForecastLineLabelClick: function (ev) {
        var $row = $(ev.currentTarget).closest('tr');
        if (isForecastSectionRow($row)) {
            return;
        }
        var recordID = $row.data('id');
        var record = recordID && this._getRecord ? this._getRecord(recordID) : null;
        var lineId = record && (record.res_id || (record.data && record.data.id));
        if (!lineId) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.stopImmediatePropagation) {
            ev.stopImmediatePropagation();
        }
        var self = this;
        rpc.query({
            model: 'erp.forecast.line',
            method: 'action_open_cpt_register',
            args: [[lineId]],
        }).then(function (action) {
            if (action) {
                self.do_action(action);
            }
        });
    },
    _onRowClicked: function (event) {
        if ($(event.target).closest('td[data-name="line_selected"], td[data-name="amount_paid"], td[data-name="amount_allocated"], td[data-name="avl_time_monthly"], td[data-name="alloc_partner_label"], .cpa_forecast_paid_input, .cpa_forecast_alloc_input, .cpa_forecast_avl_input').length) {
            return;
        }
        if (isForecastSectionRow($(event.currentTarget))) {
            return;
        }
        // Readonly open → L4 CPT Cont. Regi (not Income Line dialog)
        var editable = false;
        try {
            if (typeof this.isEditable === 'function') {
                editable = !!this.isEditable();
            } else if (this.editable) {
                editable = true;
            }
        } catch (e) {
            editable = !!this.editable;
        }
        var parent = this.getParent && this.getParent();
        var formMode = parent && parent.mode;
        if (editable || formMode === 'edit') {
            return this._super.apply(this, arguments);
        }
        var $row = $(event.currentTarget);
        var recordID = $row.data('id');
        var record = recordID && this._getRecord ? this._getRecord(recordID) : null;
        var lineId = record && (record.res_id || (record.data && record.data.id));
        if (!lineId || (record.data && record.data.display_type)) {
            return this._super.apply(this, arguments);
        }
        event.preventDefault();
        event.stopPropagation();
        if (event.stopImmediatePropagation) {
            event.stopImmediatePropagation();
        }
        var self = this;
        return rpc.query({
            model: 'erp.forecast.line',
            method: 'action_open_cpt_register',
            args: [[lineId]],
        }).then(function (action) {
            if (action) {
                self.do_action(action);
            }
        });
    },
    _onCellClicked: function (event) {
        if (isForecastSectionRow($(event.currentTarget).closest('tr'))) {
            event.preventDefault();
            event.stopPropagation();
            if (event.stopImmediatePropagation) {
                event.stopImmediatePropagation();
            }
            return;
        }
        if ($(event.currentTarget).attr('data-name') === 'line_selected' ||
            $(event.currentTarget).attr('data-name') === 'amount_paid' ||
            $(event.currentTarget).attr('data-name') === 'amount_allocated' ||
            $(event.currentTarget).attr('data-name') === 'avl_time_monthly' ||
            $(event.currentTarget).attr('data-name') === 'alloc_partner_label' ||
            $(event.currentTarget).attr('data-name') === 'line_label' ||
            $(event.target).closest('td[data-name="line_selected"], td[data-name="amount_paid"], td[data-name="amount_allocated"], td[data-name="avl_time_monthly"], td[data-name="alloc_partner_label"], td[data-name="line_label"]').length) {
            if ($(event.currentTarget).attr('data-name') === 'line_label' ||
                $(event.target).closest('td[data-name="line_label"]').length) {
                return;
            }
            event.stopPropagation();
            if (event.stopImmediatePropagation) {
                event.stopImmediatePropagation();
            }
            return;
        }
        return this._super.apply(this, arguments);
    },
    _onCellClick: function (event) {
        var $section = $(event.currentTarget).closest('tr');
        if (isForecastSectionRow($section)) {
            event.preventDefault();
            event.stopPropagation();
            if (event.stopImmediatePropagation) {
                event.stopImmediatePropagation();
            }
            this._toggleForecastSection($section);
            return;
        }
        if ($(event.target).closest('td[data-name="line_label"]').length) {
            return;
        }
        if ($(event.target).closest('td[data-name="line_selected"], td[data-name="amount_paid"], td[data-name="amount_allocated"], td[data-name="avl_time_monthly"], td[data-name="alloc_partner_label"]').length) {
            event.stopPropagation();
            if (event.stopImmediatePropagation) {
                event.stopImmediatePropagation();
            }
            return;
        }
        return this._super.apply(this, arguments);
    },
    _onSelectMouseDown: function (ev) {
        ev.stopPropagation();
        if (ev.stopImmediatePropagation) {
            ev.stopImmediatePropagation();
        }
    },
    _recordFromRow: function ($row) {
        var rowId = $row.attr('data-id');
        return _.find(this.state.data || [], function (rec) {
            return String(rec.id) === String(rowId);
        });
    },
    _onToggleForecastSelect: function (ev) {
        ev.stopPropagation();
        if (ev.stopImmediatePropagation) {
            ev.stopImmediatePropagation();
        }
        var $row = $(ev.currentTarget).closest('tr.o_data_row');
        if (!$row.length || $row.hasClass('cpa_forecast_section_row')) {
            return;
        }
        var record = this._recordFromRow($row);
        if (!record || (record.data && record.data.display_type === 'line_section')) {
            return;
        }
        var selected;
        if ($(ev.target).is('input[type="checkbox"]')) {
            selected = $(ev.target).prop('checked');
        } else {
            selected = !record.data.line_selected;
        }
        this._setLineSelected(record, selected);
    },
    _rowByRecordId: function (recordId) {
        var sid = String(recordId);
        return this.$('tbody tr.o_data_row').filter(function () {
            return String($(this).attr('data-id') || $(this).data('id')) === sid;
        });
    },
    _isForecastRecordSelected: function (rec) {
        if (!rec || !rec.data || rec.data.display_type === 'line_section') {
            return false;
        }
        if (rec.data.line_selected) {
            return true;
        }
        var $row = this._rowByRecordId(rec.id);
        if ($row.hasClass('cpa_forecast_line_checked')) {
            return true;
        }
        var $cb = $row.find('td[data-name="line_selected"] input');
        return !!($cb.length && $cb.prop('checked'));
    },
    _selectableForecastRecords: function () {
        var self = this;
        return _.filter(this.state.data || [], function (rec) {
            if (!(rec.data && rec.data.display_type !== 'line_section')) {
                return false;
            }
            if (self._forecastGroupMode() === 'in_progress' && rec.data.task_status !== 'in_progress') {
                return false;
            }
            if (self._forecastHideZero() && !self._rowHasVisibleAmount(rec)) {
                return false;
            }
            return true;
        });
    },
    _applySelectStateToRecords: function (records, selected) {
        var self = this;
        var ids = [];
        _.each(records || [], function (rec) {
            if (!rec || !rec.data) {
                return;
            }
            rec.data.line_selected = !!selected;
            var resId = parseInt(rec.res_id, 10);
            if (resId) {
                ids.push(resId);
            }
            var $row = self._rowByRecordId(rec.id);
            $row.toggleClass('cpa_forecast_line_checked', !!selected);
            $row.find('td[data-name="line_selected"] input')
                .prop('disabled', false)
                .prop('checked', !!selected)
                .attr('data-res-id', resId || '');
        });
        this.$('thead th[data-name="line_selected"] input').prop('checked', !!selected);
        if (ids.length) {
            var pending = rpc.query({
                model: 'erp.forecast.line',
                method: 'write',
                args: [ids, {line_selected: !!selected}],
            });
            this._pendingSelectWrites = (this._pendingSelectWrites || []).concat([pending]);
        }
        this._syncSelectAllHeader();
        return ids;
    },
    _setLineSelected: function (record, selected) {
        this._applySelectStateToRecords([record], selected);
    },
    _flushPendingSelectWrites: function () {
        var pending = this._pendingSelectWrites || [];
        this._pendingSelectWrites = [];
        return Promise.all(pending);
    },
    _uncheckAllForecastDomAndState: function () {
        _.each(this.state.data || [], function (rec) {
            if (rec && rec.data && rec.data.display_type !== 'line_section') {
                rec.data.line_selected = false;
            }
        });
        this.$('tbody tr.o_data_row').removeClass('cpa_forecast_line_checked');
        this.$('td[data-name="line_selected"] input, th[data-name="line_selected"] input')
            .prop('checked', false);
    },
    _onAllocPartnerLabelClick: function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        var $row = $(ev.currentTarget).closest('tr.o_data_row');
        if (!$row.length || $row.hasClass('cpa_forecast_section_row')) {
            return;
        }
        var record = this._recordFromRow($row);
        if (!record || (record.data && record.data.display_type === 'line_section')) {
            return;
        }
        var label = (record.data && record.data.alloc_partner_label) || '';
        var resId = parseInt(record.res_id, 10);
        var forecastId = this._forecastResId();
        if (!label || !resId || !forecastId) {
            return;
        }
        var self = this;
        rpc.query({
            model: 'erp.forecast',
            method: 'action_open_alloc_links',
            args: [[forecastId], [resId]],
        }).then(function (action) {
            self.trigger_up('do_action', {
                action: action,
                options: {
                    on_close: function () {
                        self.trigger_up('reload');
                    },
                },
            });
        });
    },
    _applyDuesMonthHeader: function () {
        var label;
        var widget = this.getParent && this.getParent();
        while (widget && !label) {
            if (widget.record && widget.record.data && widget.record.data.dues_month_label) {
                label = widget.record.data.dues_month_label;
                break;
            }
            widget = widget.getParent && widget.getParent();
        }
        if (label) {
            this.$('thead th[data-name="amount_current"]').text(label);
        }
    },
    _isForecastEditMode: function (options) {
        if (options && options.mode === 'edit') {
            return true;
        }
        if (this.mode === 'edit') {
            return true;
        }
        var parent = this.getParent && this.getParent();
        if (parent && parent.mode === 'edit') {
            return true;
        }
        return this.$el.closest('.o_form_view').hasClass('o_form_editable');
    },
    _forecastM2oId: function (val) {
        if (!val) {
            return 0;
        }
        if (typeof val === 'number') {
            return val;
        }
        if (_.isArray(val)) {
            return val[0] || 0;
        }
        if (val.res_id) {
            return val.res_id;
        }
        if (val.data && val.data.id) {
            return val.data.id;
        }
        return 0;
    },
    _onAvlTimeChange: function (ev) {
        ev.stopPropagation();
        var $input = $(ev.currentTarget);
        var $row = $input.closest('tr.o_data_row');
        var record = this._recordFromRow($row);
        if (!record || !(record.data && record.data.display_type === 'line_section')) {
            return;
        }
        var hours = parseForecastNumber($input.val());
        record.data.avl_time_monthly = hours;
        var resId = parseInt(record.res_id, 10);
        if (!resId) {
            return;
        }
        rpc.query({
            model: 'erp.forecast.line',
            method: 'action_set_assignee_avl_time',
            args: [[resId], hours],
        });
    },
    _onPaidAmountChange: function (ev) {
        ev.stopPropagation();
        var $input = $(ev.currentTarget);
        var $row = $input.closest('tr.o_data_row');
        if (!$row.length || $row.hasClass('cpa_forecast_section_row')) {
            return;
        }
        var record = this._recordFromRow($row);
        if (!record || (record.data && record.data.display_type === 'line_section')) {
            return;
        }
        var paid = parseForecastNumber($input.val());
        record.data.amount_paid = paid;
        var current = parseForecastNumber(record.data.amount_current);
        var due = current - paid;
        record.data.amount_due = due;
        $row.find('td[data-name="amount_due"]').text(due ? formatForecastNumber(due) : '-');
        this.trigger_up('field_changed', {
            dataPointID: record.id,
            changes: {amount_paid: paid},
            viewType: this.viewType || 'list',
        });
    },
    _onAllocatedAmountChange: function (ev) {
        ev.stopPropagation();
        var $input = $(ev.currentTarget);
        var $row = $input.closest('tr.o_data_row');
        if (!$row.length || $row.hasClass('cpa_forecast_section_row')) {
            return;
        }
        var record = this._recordFromRow($row);
        if (!record || (record.data && record.data.display_type === 'line_section')) {
            return;
        }
        var allocated = parseForecastNumber($input.val());
        record.data.amount_allocated = allocated;
        var current = parseForecastNumber(record.data.amount_current);
        var due = current - allocated;
        record.data.amount_due = due;
        $row.find('td[data-name="amount_due"]').text(due ? formatForecastNumber(due) : '-');
        this.trigger_up('field_changed', {
            dataPointID: record.id,
            changes: {amount_allocated: allocated},
            viewType: this.viewType || 'list',
        });
        this._syncGrandTotalFromVisible();
        this._applySectionVisibleTotals();
    },
    _getSelectedLineResIds: function () {
        var self = this;
        var ids = [];
        this.$('tbody tr.o_data_row:not(.cpa_forecast_section_row)').each(function () {
            var $row = $(this);
            if (!$row.is(':visible') || $row.hasClass('cpa_forecast_zero_hidden')) {
                return;
            }
            var record = self._recordFromRow($row);
            var $cb = $row.find('td[data-name="line_selected"] input');
            var checked = false;
            if ($cb.length && $cb.prop('checked')) {
                checked = true;
            } else if (record && record.data && record.data.line_selected) {
                checked = true;
            } else if ($row.hasClass('cpa_forecast_line_checked')) {
                checked = true;
            }
            if (!checked) {
                return;
            }
            var resId = 0;
            if (record && record.res_id) {
                resId = parseInt(record.res_id, 10);
            }
            if (!resId && $cb.length) {
                resId = parseInt($cb.attr('data-res-id'), 10);
            }
            if (resId) {
                if ($cb.length) {
                    $cb.attr('data-res-id', resId);
                }
                ids.push(resId);
            }
        });
        if (ids.length) {
            return _.uniq(ids);
        }
        _.each(this.state.data || [], function (rec) {
            if (rec.data && !rec.data.display_type && rec.data.line_selected && rec.res_id) {
                ids.push(parseInt(rec.res_id, 10));
            }
        });
        return _.uniq(_.compact(ids));
    },
    _forecastGroupMode: function () {
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget.record && widget.record.data && widget.record.data.frequency_view_mode) {
                return widget.record.data.frequency_view_mode;
            }
            widget = widget.getParent && widget.getParent();
        }
        return 'none';
    },
    _forecastMonthHoursMode: function () {
        var mode = this._forecastGroupMode();
        return mode === 'status' || mode === 'in_progress';
    },
    _applyAvlTimeColumn: function () {
        var hide = this._forecastGroupMode() !== 'in_progress';
        this.$('th[data-name="avl_time_monthly"], td[data-name="avl_time_monthly"]').toggleClass(
            'cpa_forecast_month_col_hidden', hide
        );
    },
    _applySectionFold: function ($section, open) {
        $section.toggleClass('o_forecast_section_open', !!open);
        $section.toggleClass('o_forecast_section_folded', !open);
        var $next = $section.next();
        while ($next.length && !isForecastSectionRow($next)) {
            $next.toggleClass('cpa_forecast_fold_hidden', !open);
            $next.toggleClass('cpa_forecast_section_open_child', !!open);
            if (!open) {
                $next[0].style.setProperty('display', 'none', 'important');
            } else {
                $next[0].style.removeProperty('display');
            }
            $next = $next.next();
        }
    },
    _applyAllSectionFolds: function () {
        var self = this;
        var folded = this._forecastFolded();
        // Simple: Fold = every group closed; Unfold = every group open.
        this.$('tbody tr.cpa_forecast_section_row, tbody tr.o_is_line_section').each(function () {
            self._applySectionFold($(this), !folded);
        });
    },
    _paintSectionRow: function ($row) {
        $row.addClass('cpa_forecast_section_row o_is_line_section');
        $row.find('td').each(function () {
            this.style.setProperty('background-color', '#0f766e', 'important');
            this.style.setProperty('background', '#0f766e', 'important');
            this.style.setProperty('color', '#ffffff', 'important');
            this.style.setProperty('font-weight', '700', 'important');
        });
        $row.find('td *').each(function () {
            this.style.setProperty('color', '#ffffff', 'important');
            this.style.setProperty('font-weight', '700', 'important');
            this.style.setProperty('background', 'transparent', 'important');
            this.style.setProperty('background-color', 'transparent', 'important');
        });
    },
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self._bindForecastSectionCapture();
            self._applyForecastColumnWidths();
            self._applyContractAmountOnlyColumns();
            self._applyAvlTimeColumn();
            self._markSelectAllHeader();
            self._enableForecastSelectCells();
            self._syncSelectAllHeader();
            self._applyZeroDashes();
            self._applyNoZeroHide();
            self._applyZeroDashes();
            self._applyAllSectionFolds();
            self._applyDuesMonthHeader();
            self._syncGrandTotalHeader();
        });
    },
    _enableForecastSelectCells: function () {
        this.$('td[data-name="line_selected"] input, th[data-name="line_selected"] input')
            .prop('disabled', false)
            .removeAttr('disabled')
            .prop('special_click', true)
            .css({pointerEvents: 'auto', cursor: 'pointer', opacity: 1});
        this.$('td[data-name="line_selected"], th[data-name="line_selected"]')
            .css('pointer-events', 'auto');
    },
    _forecastKeyword: function () {
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget._forecastKeywordValue !== undefined) {
                return (widget._forecastKeywordValue || '').toString();
            }
            widget = widget.getParent && widget.getParent();
        }
        var $input = this.$el.closest('.o_action').find('.cpa_forecast_global_search_input').first();
        if ($input.length) {
            return ($input.val() || '').toString();
        }
        return '';
    },
    _forecastHideZero: function () {
        var $form = this.$el.closest('.o_form_view, .o_view_controller');
        if ($form.find('button[name="action_toggle_hide_zero"].oe_highlight').filter(':visible').length) {
            return true;
        }
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget.record && widget.record.data && widget.record.data.income_hide_zero !== undefined) {
                return !!widget.record.data.income_hide_zero;
            }
            widget = widget.getParent && widget.getParent();
        }
        return false;
    },
    _filteredForecastData: function () {
        var self = this;
        var data = this.state.data || [];
        var hideZero = this._forecastHideZero();
        var inProgressOnly = this._forecastGroupMode() === 'in_progress';
        var tokens = forecastKeywordTokens(this._forecastKeyword());
        if (!hideZero && !inProgressOnly && !tokens.length) {
            return data;
        }
        var keep = {};
        _.each(data, function (rec) {
            if (!(rec.data && rec.data.display_type !== 'line_section')) {
                return;
            }
            if (inProgressOnly && rec.data.task_status !== 'in_progress') {
                return;
            }
            if (hideZero && !self._rowHasVisibleAmount(rec)) {
                return;
            }
            if (tokens.length && !forecastHaystackMatchesTokens(forecastRecordSearchHaystack(rec), tokens)) {
                return;
            }
            keep[rec.id] = true;
        });
        var out = [];
        for (var i = 0; i < data.length; i++) {
            var rec = data[i];
            if (rec.data && rec.data.display_type === 'line_section') {
                var any = false;
                var sectionHay = forecastRecordSearchHaystack(rec);
                for (var j = i + 1; j < data.length; j++) {
                    if (data[j].data && data[j].data.display_type === 'line_section') {
                        break;
                    }
                    if (keep[data[j].id]) {
                        any = true;
                        break;
                    }
                }
                // Keep section if children match, or section title itself matches keyword
                if (any || (tokens.length && forecastHaystackMatchesTokens(sectionHay, tokens))) {
                    out.push(rec);
                }
            } else if (keep[rec.id]) {
                out.push(rec);
            }
        }
        return out;
    },
    _renderRows: function () {
        var orig = this.state.data;
        this.state.data = this._filteredForecastData();
        try {
            return this._super.apply(this, arguments);
        } finally {
            this.state.data = orig;
        }
    },
    _forecastColumnNameSet: function () {
        var names = {};
        _.each(this.columns || [], function (col) {
            if (col.attrs && col.attrs.name) {
                names[col.attrs.name] = true;
            }
        });
        return names;
    },
    _forecastMonthSpan: function () {
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget.record && widget.record.data && widget.record.data.month_span) {
                return widget.record.data.month_span;
            }
            widget = widget.getParent && widget.getParent();
        }
        var names = this._forecastColumnNameSet();
        if (names.amount_current && !names.amount_jul) {
            return names.amount_allocated ? 'income_alloc' : 'dues';
        }
        if (names.amount_jun) {
            return '12';
        }
        if (names.amount_dec && !names.amount_jan) {
            return '6';
        }
        if (names.amount_sep && !names.amount_oct) {
            return '3';
        }
        var $form = this.$el.closest('.o_form_view, .o_view_controller');
        if ($form.length) {
            var pairs = [
                ['action_span_dues', 'dues'],
                ['action_span_income_alloc', 'income_alloc'],
                ['action_span_expense_alloc', 'expense_alloc'],
                ['action_span_3', '3'],
                ['action_span_6', '6'],
                ['action_span_12', '12'],
            ];
            for (var i = 0; i < pairs.length; i++) {
                if ($form.find('button[name="' + pairs[i][0] + '"].oe_highlight').filter(':visible').length) {
                    return pairs[i][1];
                }
            }
        }
        return '12';
    },
    _visibleAmountNames: function () {
        var span = this._forecastMonthSpan();
        var keys = [
            'amount_jul', 'amount_aug', 'amount_sep', 'amount_oct', 'amount_nov', 'amount_dec',
            'amount_jan', 'amount_feb', 'amount_mar', 'amount_apr', 'amount_may', 'amount_jun',
        ];
        if (span === 'dues' || span === 'income_alloc' || span === 'expense_alloc') {
            return ['amount_current'];
        }
        if (span === '3') {
            return keys.slice(0, 3);
        }
        if (span === '6') {
            return keys.slice(0, 6);
        }
        return keys;
    },
    _rowHasVisibleAmount: function (record) {
        var names = this._visibleAmountNames();
        return _.some(names, function (name) {
            return parseForecastNumber(record.data && record.data[name]);
        });
    },
    _rowHasVisibleAmountDom: function ($row) {
        var names = this._visibleAmountNames();
        return _.some(names, function (name) {
            return parseForecastNumber($row.find('td[data-name="' + name + '"]').text());
        });
    },
    _applyZeroDashes: function () {
        this.$('tbody td[data-name]').each(function () {
            var $td = $(this);
            var name = $td.attr('data-name');
            if (!isAmountField(name) || $td.find('input').length) {
                return;
            }
            if (!parseForecastNumber($td.text())) {
                $td.find('.o_field_widget, span, div').remove();
                $td.text('-').addClass('o_list_number');
            }
        });
    },
    _applyNoZeroHide: function () {
        var self = this;
        this.$('tbody tr.o_data_row').removeClass('cpa_forecast_zero_hidden');
        var hide = this._forecastHideZero();
        this.$('tbody tr.o_data_row:not(.cpa_forecast_section_row)').each(function () {
            var $row = $(this);
            var rec = self._recordFromRow($row);
            var names = self._visibleAmountNames();
            var hasCell = false;
            var has = false;
            _.each(names, function (name) {
                var $td = $row.find('td[data-name="' + name + '"]');
                if ($td.length) {
                    hasCell = true;
                    if (parseForecastNumber($td.text())) {
                        has = true;
                    }
                }
            });
            if (!hasCell && rec && rec.data) {
                has = self._rowHasVisibleAmount(rec);
            }
            if (hide && !has) {
                $row.addClass('cpa_forecast_zero_hidden');
            }
        });
        this.$('tbody tr.cpa_forecast_section_row').each(function () {
            var $sec = $(this);
            var $title = $sec.find('td.o_forecast_section_title');
            if (!$title.attr('data-section-label')) {
                $title.attr('data-section-label', $.trim($title.text()));
            }
            var $next = $sec.next();
            var visible = 0;
            var total = 0;
            while ($next.length && !isForecastSectionRow($next)) {
                if ($next.hasClass('o_data_row')) {
                    total += 1;
                    if (!$next.hasClass('cpa_forecast_zero_hidden')) {
                        visible += 1;
                    }
                }
                $next = $next.next();
            }
            var base = String($title.attr('data-section-label') || '').replace(/\s*\(\d+\)\s*$/, '');
            var count = hide ? visible : total;
            if (base) {
                $title.text(base + ' (' + count + ')');
            }
            if (hide && visible === 0) {
                $sec.addClass('cpa_forecast_zero_hidden');
            }
        });
        this._applySectionVisibleTotals();
    },
    _applySectionVisibleTotals: function () {
        var self = this;
        this.$('tbody tr.cpa_forecast_section_row').each(function () {
            var $sec = $(this);
            var sums = {};
            var $next = $sec.next();
            while ($next.length && !isForecastSectionRow($next)) {
                if ($next.hasClass('o_data_row') && !$next.hasClass('cpa_forecast_zero_hidden') && $next.is(':visible')) {
                    var rec = self._recordFromRow($next);
                    if (rec && rec.data && rec.data.display_type !== 'line_section') {
                        _.each(self.columns || [], function (col) {
                            var name = col.attrs && col.attrs.name;
                            if (!isForecastSumField(name)) {
                                return;
                            }
                            var cellVal = self._cellAmountValue($next, rec, name);
                            sums[name] = (sums[name] || 0) + cellVal;
                        });
                    }
                }
                $next = $next.next();
            }
            $sec.children('td[data-name]').each(function () {
                var $td = $(this);
                var name = $td.attr('data-name');
                if (!isForecastSumField(name)) {
                    return;
                }
                var val = sums[name] || 0;
                if (self._forecastMonthHoursMode() && isMonthAmountField(name)) {
                    $td.text(val ? formatForecastHours(val) : '-');
                } else {
                    $td.text(val ? formatForecastNumber(val) : '-');
                }
            });
        });
    },
    _cellAmountValue: function ($row, record, name) {
        if (!name) {
            return 0;
        }
        var $td = $row && $row.length ? $row.find('td[data-name="' + name + '"]') : $();
        if ($td.length) {
            var $input = $td.find('input.cpa_forecast_alloc_input, input.cpa_forecast_paid_input, input[type="number"]');
            if ($input.length) {
                return parseForecastNumber($input.val());
            }
        }
        if (record && record.data && record.data[name] !== undefined && record.data[name] !== null) {
            return parseForecastNumber(record.data[name]);
        }
        if ($td.length) {
            return parseForecastNumber($td.text());
        }
        return 0;
    },
    _syncGrandTotalFromVisible: function () {
        var self = this;
        var sums = {};
        var hasVisible = false;
        this.$('tbody tr.o_data_row:not(.cpa_forecast_section_row):not(.cpa_forecast_zero_hidden)').each(function () {
            var $row = $(this);
            if (!$row.is(':visible')) {
                return;
            }
            hasVisible = true;
            var rec = self._recordFromRow($row);
            _.each(self.columns || [], function (col) {
                var name = col.attrs && col.attrs.name;
                if (!isForecastSumField(name)) {
                    return;
                }
                sums[name] = (sums[name] || 0) + self._cellAmountValue($row, rec, name);
            });
        });
        // Fallback: sum from state when DOM rows are not ready yet
        if (!hasVisible) {
            _.each(this._filteredForecastData() || [], function (rec) {
                if (!(rec && rec.data) || rec.data.display_type === 'line_section') {
                    return;
                }
                _.each(self.columns || [], function (col) {
                    var name = col.attrs && col.attrs.name;
                    if (!isForecastSumField(name)) {
                        return;
                    }
                    sums[name] = (sums[name] || 0) + parseForecastNumber(rec.data[name]);
                });
            });
        }
        this.$('thead tr.o_forecast_grand_total, tfoot tr.o_forecast_grand_total').each(function () {
            $(this).children('td[data-name]').each(function () {
                var $td = $(this);
                var name = $td.attr('data-name');
                if (!isForecastSumField(name)) {
                    return;
                }
                var val = sums[name] || 0;
                if (self._forecastMonthHoursMode() && isMonthAmountField(name)) {
                    $td.text(val ? formatForecastHours(val) : '-');
                } else {
                    $td.text(val ? formatForecastNumber(val) : '-');
                }
            });
        });
    },
    _markSelectAllHeader: function () {
        var $th = this.$('thead th[data-name="line_selected"]');
        if ($th.length && !$th.find('input').length) {
            $th.empty().append($('<input/>', {type: 'checkbox', title: _t('Select all'), class: 'cpa_forecast_select_input'}));
        }
        $th.find('input').prop('disabled', false).removeAttr('disabled').prop('special_click', true);
    },
    _onSelectAllForecastLines: function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        if (ev.stopImmediatePropagation) {
            ev.stopImmediatePropagation();
        }
        var self = this;
        var records = this._selectableForecastRecords();
        if (!records.length) {
            return;
        }
        // Any unchecked → select all; all checked → clear all (use DOM+state)
        var anyOff = _.some(records, function (rec) {
            return !self._isForecastRecordSelected(rec);
        });
        this._applySelectStateToRecords(records, anyOff);
    },
    _syncSelectAllHeader: function () {
        var self = this;
        var records = this._selectableForecastRecords();
        var allOn = records.length && _.every(records, function (rec) {
            return self._isForecastRecordSelected(rec);
        });
        this.$('thead th[data-name="line_selected"] input').prop('checked', !!allOn);
    },
    _forecastContractAmountOnly: function () {
        return false;
    },
    _monthAmountFieldNames: function () {
        return [
            'amount_jul', 'amount_aug', 'amount_sep', 'amount_oct', 'amount_nov', 'amount_dec',
            'amount_jan', 'amount_feb', 'amount_mar', 'amount_apr', 'amount_may', 'amount_jun',
            'amount_paid',
        ];
    },
    _applyContractAmountOnlyColumns: function () {
        var hide = this._forecastContractAmountOnly();
        var names = this._monthAmountFieldNames();
        var nameSet = {};
        _.each(names, function (name) {
            nameSet[name] = true;
        });
        this.$('th[data-name], td[data-name]').each(function () {
            var $cell = $(this);
            var name = $cell.attr('data-name');
            if (nameSet[name]) {
                $cell.toggleClass('cpa_forecast_month_col_hidden', hide);
            }
        });
    },
    _applyForecastColumnWidths: function () {
        var $table = this.$('table.o_list_table');
        if (!$table.length) {
            return;
        }
        $table.css({tableLayout: 'fixed', width: 'max-content', minWidth: '100%'});
        $table.find('th[data-name], td[data-name]').each(function () {
            var $cell = $(this);
            var name = $cell.attr('data-name');
            if (name === 'task_id' || name === 'line_label') {
                $cell.css({width: '220px', minWidth: '180px', maxWidth: '260px'});
            } else if (name === 'partner_id') {
                $cell.css({width: '160px', minWidth: '130px', maxWidth: '200px'});
            } else if (name === 'alloc_partner_id' || name === 'alloc_partner_label') {
                $cell.css({width: '160px', minWidth: '140px', maxWidth: '220px'});
            } else if (name === 'line_sr') {
                $cell.css({width: '36px', minWidth: '32px', maxWidth: '40px'});
            } else if (name === 'line_selected') {
                $cell.css({width: '28px', minWidth: '26px', maxWidth: '32px'});
            } else if (name === 'invoice_frequency') {
                $cell.css({width: '120px', minWidth: '110px', maxWidth: '140px'});
            } else if (name === 'amount_paid' || name === 'amount_due' || name === 'amount_current' || name === 'amount_allocated' || name === 'amount_span_total') {
                $cell.css({width: '84px', minWidth: '72px', maxWidth: '90px'});
            } else if (name === 'contract_amount' || name === 'est_hours_freq' || name === 'avl_time_monthly') {
                $cell.css({width: '84px', minWidth: '72px', maxWidth: '90px'});
            } else if (name && name.indexOf('amount_') === 0) {
                $cell.css({width: '56px', minWidth: '56px', maxWidth: '72px'});
            }
        });
    },
    _renderBodyCell: function (record, node, index, options) {
        var fname = node.attrs.name;
        var isSection = record.data && record.data.display_type === 'line_section';
        if (fname === 'line_selected') {
            var $select = $('<td>').attr('data-name', 'line_selected').addClass('o_forecast_select_cell');
            if (!isSection) {
                var $cb = $('<input/>', {type: 'checkbox', class: 'cpa_forecast_select_input'})
                    .prop('checked', !!record.data.line_selected)
                    .prop('disabled', false)
                    .prop('special_click', true)
                    .attr('data-res-id', record.res_id || '');
                $select.append($cb);
            }
            return $select;
        }
        if (this._forecastMonthHoursMode() && isMonthAmountField(fname)) {
            var $hrs = $('<td>').attr('data-name', fname).addClass('o_list_number cpa_forecast_month_hrs');
            var monthHours = 0;
            if (!isSection && parseForecastNumber(record.data && record.data[fname])) {
                monthHours = parseForecastNumber(record.data && record.data.est_hours_freq);
            }
            $hrs.text(monthHours ? formatForecastHours(monthHours) : '-');
            if (isSection) {
                $hrs.css({'background-color': '#0f766e', color: '#fff'});
            }
            return $hrs;
        }
        if (fname === 'avl_time_monthly') {
            var $avl = $('<td>').attr('data-name', 'avl_time_monthly').addClass('o_list_number');
            if (!isSection) {
                return $avl;
            }
            var avlVal = parseForecastNumber(record.data && record.data.avl_time_monthly);
            $avl.css({'background-color': '#0f766e', color: '#fff'});
            if (this._forecastGroupMode() === 'in_progress' && this._forecastM2oId(record.data && record.data.assigned_user_id)) {
                $avl.append($('<input/>', {
                    type: 'number',
                    step: '0.5',
                    class: 'cpa_forecast_avl_input o_input',
                    value: avlVal ? avlVal : '',
                }).attr('data-res-id', record.res_id || ''));
            } else {
                $avl.text(avlVal ? formatForecastHours(avlVal) : '-');
            }
            return $avl;
        }
        if (fname === 'amount_paid') {
            var $paid = $('<td>').attr('data-name', 'amount_paid').addClass('o_list_number');
            var paidVal = parseForecastNumber(record.data && record.data.amount_paid);
            if (isSection) {
                $paid.text(paidVal ? formatForecastNumber(paidVal) : '-');
                $paid.css({'background-color': '#0f766e', color: '#fff'});
                return $paid;
            }
            if (!this._isForecastEditMode(options)) {
                $paid.text(paidVal ? formatForecastNumber(paidVal) : '-');
                return $paid;
            }
            $paid.append($('<input/>', {
                type: 'number',
                step: '1',
                class: 'cpa_forecast_paid_input o_input',
                value: paidVal ? paidVal : '',
            }).attr('data-res-id', record.res_id || ''));
            return $paid;
        }
        if (fname === 'amount_allocated') {
            var $alloc = $('<td>').attr('data-name', 'amount_allocated').addClass('o_list_number');
            var allocVal = parseForecastNumber(record.data && record.data.amount_allocated);
            if (isSection) {
                $alloc.text(allocVal ? formatForecastNumber(allocVal) : '-');
                $alloc.css({'background-color': '#0f766e', color: '#fff'});
                return $alloc;
            }
            if (!this._isForecastEditMode(options)) {
                $alloc.text(allocVal ? formatForecastNumber(allocVal) : '-');
                return $alloc;
            }
            $alloc.append($('<input/>', {
                type: 'number',
                step: '1',
                class: 'cpa_forecast_alloc_input o_input',
                value: allocVal ? allocVal : '',
            }).attr('data-res-id', record.res_id || ''));
            return $alloc;
        }
        var $cell = ListRenderer.prototype._renderBodyCell.apply(this, arguments);
        if (fname === 'alloc_partner_label' && !isSection) {
            var label = (record.data && record.data.alloc_partner_label) || '';
            var partner = record.data && record.data.alloc_partner_id;
            var fullName = '';
            if (partner) {
                fullName = (partner.data && partner.data.display_name) || partner.display_name || '';
            }
            if (!label && fullName) {
                $cell.text(fullName);
                label = fullName;
            }
            if (fullName || label) {
                $cell.attr('title', fullName || label);
                $cell.addClass('cpa_forecast_alloc_partner_link');
            }
        }
        if (isSection) {
            $cell.css({
                'background-color': '#0f766e',
                'background': '#0f766e',
                'color': '#fff',
            });
            $cell.find('*').css({
                'background-color': 'transparent',
                'background': 'transparent',
                'color': '#fff',
            });
        }
        if (fname === 'line_sr') {
            if (isSection) {
                $cell.empty();
                return $cell;
            }
            var sr = record.data && record.data.line_sr;
            $cell.text(sr ? String(sr) : '-');
            return $cell;
        }
        if (isAmountField(fname) && fname !== 'amount_paid' && fname !== 'amount_allocated' &&
            !$cell.find('input').length &&
            !parseForecastNumber(record.data && record.data[fname])) {
            $cell.empty().text('-').addClass('o_list_number');
        }
        if (!isSection) {
            return $cell;
        }
        if (node.attrs.widget === 'handle') {
            return $cell;
        }
        if (fname === 'name' || fname === 'task_id') {
            return $cell.addClass('o_hidden');
        }
        if (fname === 'line_label') {
            var title = $.trim((record.data && (
                record.data.line_label || record.data.name || record.data.section_name
            )) || '');
            if (!title) {
                title = _t('No Scope');
            }
            $cell.empty();
            $cell.removeClass('o_hidden o_invisible_modifier');
            $cell.addClass('o_forecast_section_title');
            $cell.attr('data-section-label', String(title).replace(/\s*\(\d+\)\s*$/, ''));
            $cell.append($('<span/>', {
                'class': 'cpa_forecast_section_title_text',
                text: title,
                css: {
                    color: '#ffffff',
                    fontWeight: 700,
                    display: 'inline',
                },
            }));
            return $cell;
        }
        if (isAmountField(fname)) {
            $cell.removeClass('o_hidden o_invisible_modifier');
            return $cell;
        }
        if (fname === 'partner_id' || fname === 'alloc_partner_id' || fname === 'alloc_partner_label') {
            $cell.empty();
            return $cell;
        }
        if (fname === 'invoice_frequency') {
            if (this._forecastGroupMode() !== 'frequency') {
                $cell.empty();
            }
            return $cell;
        }
        return $cell;
    },
    _renderRow: function (record) {
        var $row = ListRenderer.prototype._renderRow.apply(this, arguments);
        if (record.data && record.data.display_type === 'line_section') {
            $row.attr('data-section-id', record.res_id || record.id);
            this._paintSectionRow($row);
        }
        return $row;
    },
    _computeAggregates: function () {
        var data = _.filter(this._filteredForecastData(), function (rec) {
            return rec.data && rec.data.display_type !== 'line_section';
        });
        _.each(this.columns, this._computeColumnAggregates.bind(this, data));
    },
    _computeColumnAggregates: function (data, column) {
        var name = column && column.attrs && column.attrs.name;
        if (!name || name === 'avl_time_monthly' || name === 'line_label' ||
            name === 'task_id' || name === 'name' || name === 'line_selected') {
            if (column) {
                delete column.aggregate;
            }
            return;
        }
        if (this._forecastMonthHoursMode() && isMonthAmountField(name)) {
            var total = 0;
            _.each(data, function (d) {
                if (!d || !d.data || d.data.display_type === 'line_section') {
                    return;
                }
                if (parseForecastNumber(d.data[name])) {
                    total += parseForecastNumber(d.data.est_hours_freq);
                }
            });
            column.aggregate = {
                help: column.attrs.sum || _t('Est. Hrs'),
                value: total,
            };
            return;
        }
        // Force footer sums for Forecast amount columns (incl. computed current/due).
        if (column.attrs && column.attrs.sum && isForecastSumField(name)) {
            var sumTotal = 0;
            _.each(data, function (d) {
                if (!d || !d.data || d.data.display_type === 'line_section') {
                    return;
                }
                sumTotal += parseForecastNumber(d.data[name]);
            });
            column.aggregate = {
                help: column.attrs.sum || _t('Total'),
                value: sumTotal,
            };
            return;
        }
        var result = this._super.apply(this, arguments);
        if (column && column.aggregate == null) {
            delete column.aggregate;
        }
        return result;
    },
    _renderAggregateCells: function (aggregateValues) {
        var cleaned = {};
        _.each(aggregateValues || {}, function (agg, name) {
            if (agg && agg.value !== undefined && agg.value !== null) {
                cleaned[name] = agg;
            }
        });
        return this._super.apply(this, [cleaned]);
    },
    _renderFooter: function () {
        _.each(this.columns || [], function (column) {
            if (column && column.aggregate == null) {
                delete column.aggregate;
            }
        });
        var $tfoot = ListRenderer.prototype._renderFooter.apply(this, arguments);
        $tfoot.find('tr').addClass('o_forecast_grand_total');
        var offset = this.hasSelectors ? 1 : 0;
        _.each(this.columns, function (column, i) {
            var name = column.attrs && column.attrs.name;
            if (name) {
                $tfoot.find('tr td').eq(i + offset).attr('data-name', name);
            }
        });
        var idx = _.findIndex(this.columns, function (col) {
            var name = col.attrs && col.attrs.name;
            return name === 'line_label' || name === 'task_id';
        });
        if (idx !== -1) {
            $tfoot.find('tr td').eq(idx + offset)
                .text('Grand Total')
                .addClass('o_forecast_grand_total_label');
        }
        $tfoot.find('td[data-name="avl_time_monthly"]').text('-');
        var hoursMode = this._forecastMonthHoursMode();
        $tfoot.find('td.o_list_number').each(function () {
            var $td = $(this);
            var name = $td.attr('data-name');
            var val = parseForecastNumber($td.text());
            if (!val) {
                $td.text('-');
                return;
            }
            if (hoursMode && isMonthAmountField(name)) {
                $td.text(formatForecastHours(val));
            }
        });
        return $tfoot;
    },
    _syncGrandTotalHeader: function () {
        var $table = this.$('table.o_list_table');
        var $thead = $table.children('thead');
        $thead.find('tr.o_forecast_grand_total').remove();
        var $src = $table.children('tfoot').find('tr.o_forecast_grand_total').first();
        if (!$src.length) {
            $src = $table.find('tfoot tr').first();
        }
        if (!$src.length || !$thead.length) {
            return;
        }
        var $clone = $src.clone();
        $clone.addClass('o_forecast_grand_total o_forecast_grand_total_top');
        $thead.append($clone);
        this._syncGrandTotalFromVisible();
    },
});

var ForecastIncomeFieldOne2Many = FieldOne2Many.extend({
    limit: 5000,
    init: function () {
        this._super.apply(this, arguments);
        this.limit = 5000;
    },
    willStart: function () {
        this.limit = 5000;
        return this._super.apply(this, arguments);
    },
    start: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            return self._loadAllForecastLines();
        });
    },
    _loadAllForecastLines: function () {
        var self = this;
        var value = this.value;
        if (!value || !value.count || (value.data && value.data.length >= value.count)) {
            return Promise.resolve();
        }
        return new Promise(function (resolve) {
            self.trigger_up('load', {
                id: value.id,
                limit: value.count,
                offset: 0,
                on_success: function (next) {
                    self.value = next;
                    Promise.resolve(self._render()).then(resolve);
                },
            });
        });
    },
    _getRenderer: function () {
        if (this.view && this.view.arch && this.view.arch.tag === 'tree') {
            return ForecastIncomeListRenderer;
        }
        return this._super.apply(this, arguments);
    },
});

fieldRegistry.add('forecast_income_one2many', ForecastIncomeFieldOne2Many);

var AllocPickListRenderer = ListRenderer.extend({
    events: _.extend({}, ListRenderer.prototype.events, {
        'mousedown td[data-name="selected"]': '_onAllocPickMouseDown',
        'click td[data-name="selected"]': '_onAllocPickToggle',
        'click td[data-name="partner_id"]': '_onAllocPickToggle',
        'click td[data-name="task_id"]': '_onAllocPickToggle',
        'mousedown td[data-name="amount_allocated"]': '_onAllocPickMouseDown',
        'change .cpa_alloc_pick_alloc_input': '_onAllocPickAmountChange',
    }),
    _wizardMode: function () {
        var widget = this.getParent && this.getParent();
        while (widget) {
            if (widget.state && widget.state.model === 'erp.forecast.alloc.pick.wizard' && widget.state.data) {
                return widget.state.data.wizard_mode || 'pick';
            }
            if (widget.record && widget.record.data && widget.record.data.wizard_mode) {
                return widget.record.data.wizard_mode;
            }
            widget = widget.getParent && widget.getParent();
        }
        return 'pick';
    },
    _onAllocPickMouseDown: function (ev) {
        ev.stopPropagation();
    },
    _onRowClicked: function (event) {
        if ($(event.target).closest('td[data-name="selected"], td[data-name="partner_id"], td[data-name="task_id"], td[data-name="amount_allocated"]').length) {
            return;
        }
        return this._super.apply(this, arguments);
    },
    _onCellClicked: function (event) {
        if ($(event.currentTarget).attr('data-name') === 'selected' ||
            $(event.currentTarget).attr('data-name') === 'amount_allocated' ||
            $(event.target).closest('td[data-name="selected"], td[data-name="partner_id"], td[data-name="task_id"], td[data-name="amount_allocated"]').length) {
            event.stopPropagation();
            return;
        }
        return this._super.apply(this, arguments);
    },
    _recordFromAllocRow: function ($row) {
        var rowId = $row.attr('data-id');
        return _.find(this.state.data || [], function (rec) {
            return String(rec.id) === String(rowId);
        });
    },
    _onAllocPickToggle: function (ev) {
        if (this._wizardMode() === 'edit') {
            return;
        }
        if ($(ev.target).closest('td[data-name="amount_allocated"], .cpa_alloc_pick_alloc_input').length) {
            return;
        }
        ev.stopPropagation();
        var $row = $(ev.currentTarget).closest('tr.o_data_row');
        if (!$row.length) {
            return;
        }
        var record = this._recordFromAllocRow($row);
        if (!record) {
            return;
        }
        var selected;
        if ($(ev.target).is('input[type="checkbox"]')) {
            selected = $(ev.target).prop('checked');
        } else {
            selected = !record.data.selected;
        }
        this._setAllocPickSelected(record, selected);
    },
    _setAllocPickSelected: function (record, selected) {
        record.data.selected = !!selected;
        var $row = this.$('tr.o_data_row[data-id="' + record.id + '"]');
        $row.find('td[data-name="selected"] input').prop('checked', !!selected);
        var resId = parseInt(record.res_id, 10);
        $row.find('td[data-name="selected"] input').attr('data-res-id', resId || '');
        var vals = {selected: !!selected};
        // Unselect → zero allocated so Apply removes this allocation link
        if (!selected) {
            record.data.amount_allocated = 0;
            $row.find('.cpa_alloc_pick_alloc_input').val('0');
            var month = parseForecastNumber(record.data.amount_month);
            $row.find('td[data-name="amount_balance"]').text(month ? formatForecastNumber(month) : '-');
            vals.amount_allocated = 0;
        }
        if (resId) {
            rpc.query({
                model: 'erp.forecast.alloc.pick.line',
                method: 'write',
                args: [[resId], vals],
            });
        }
    },
    _onAllocPickAmountChange: function (ev) {
        ev.stopPropagation();
        var $input = $(ev.currentTarget);
        var $row = $input.closest('tr.o_data_row');
        var record = this._recordFromAllocRow($row);
        if (!record) {
            return;
        }
        var allocated = parseForecastNumber($input.val());
        var month = parseForecastNumber(record.data.amount_current) || parseForecastNumber(record.data.amount_month);
        record.data.amount_allocated = allocated;
        $row.find('td[data-name="amount_due"], td[data-name="amount_balance"]').text(formatForecastNumber(month - allocated));
        var fromLabel = (record.data.alloc_partner_label || record.data.target_partner_name || '');
        if (fromLabel) {
            $row.find('td[data-name="alloc_partner_label"]').text(fromLabel).attr('title', fromLabel);
        }
        var resId = parseInt(record.res_id, 10);
        if (resId) {
            rpc.query({
                model: 'erp.forecast.alloc.pick.line',
                method: 'write',
                args: [[resId], {amount_allocated: allocated}],
            });
        }
    },
    _renderBodyCell: function (record, node, index, options) {
        if (node.attrs.name === 'selected') {
            var $select = $('<td>').attr('data-name', 'selected').addClass('o_forecast_select_cell');
            $select.append($('<input/>', {type: 'checkbox'})
                .prop('checked', !!record.data.selected)
                .attr('data-res-id', record.res_id || ''));
            return $select;
        }
        if (node.attrs.name === 'amount_allocated') {
            // Compact: amount input only; partner name stays in Allocated from column
            var $alloc = $('<td>').attr('data-name', 'amount_allocated').addClass('o_list_number cpa_alloc_pick_amount_cell');
            var allocVal = parseForecastNumber(record.data && record.data.amount_allocated);
            $alloc.append($('<input/>', {
                type: 'number',
                step: '1',
                class: 'cpa_alloc_pick_alloc_input o_input',
                value: allocVal ? allocVal : '',
            }).attr('data-res-id', record.res_id || ''));
            return $alloc;
        }
        if (node.attrs.name === 'alloc_partner_label') {
            var lab = (record.data && (record.data.alloc_partner_label || record.data.target_partner_name)) || '';
            return $('<td>').attr('data-name', 'alloc_partner_label')
                .attr('title', lab)
                .addClass('cpa_alloc_pick_from_col')
                .text(lab || '-');
        }
        return this._super.apply(this, arguments);
    },
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self.$('th[data-name="selected"], td[data-name="selected"]').css({
                width: '28px',
                minWidth: '28px',
                maxWidth: '28px',
            });
        });
    },
});

var AllocPickFieldOne2Many = FieldOne2Many.extend({
    limit: 10,
    init: function () {
        this._super.apply(this, arguments);
        this.limit = 10;
    },
    willStart: function () {
        this.limit = 10;
        return this._super.apply(this, arguments);
    },
    _getRenderer: function () {
        if (this.view && this.view.arch && this.view.arch.tag === 'tree') {
            return AllocPickListRenderer;
        }
        return this._super.apply(this, arguments);
    },
});

fieldRegistry.add('forecast_alloc_pick_one2many', AllocPickFieldOne2Many);

ListRenderer.include({
    _renderRow: function (record) {
        var $row = this._super.apply(this, arguments);
        var model = this.state && this.state.model;
        var isBudgetForecast = model && ['forecast.line.income', 'forecast.line.expense'].indexOf(model) !== -1;
        if (isBudgetForecast && record.data && record.data.display_type === 'line_section') {
            $row.addClass('cpa_forecast_section_row o_is_line_section');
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
        var self = this;
        var result = this._super.apply(this, arguments);
        this._bindForecastAllocationPreview();
        return Promise.resolve(result).then(function () {
            self._bindForecastFormLayout();
            return self._clearForecastSelectionsOnOpen();
        });
    },

    update: function () {
        var self = this;
        var result = this._super.apply(this, arguments);
        return Promise.resolve(result).then(function () {
            self._bindForecastFormLayout();
        });
    },

    _clearForecastSelectionsOnOpen: function () {
        var modelName = this.modelName || (this.renderer && this.renderer.state && this.renderer.state.model);
        if (modelName !== 'erp.forecast' || this._forecastSelectClearedOnOpen) {
            return Promise.resolve();
        }
        var record = this.model && this.handle && this.model.get(this.handle);
        if (!record || !record.res_id) {
            return Promise.resolve();
        }
        this._forecastSelectClearedOnOpen = true;
        var self = this;
        return this._rpc({
            model: 'erp.forecast',
            method: 'action_clear_line_selections',
            args: [[record.res_id]],
        }).then(function () {
            var widgets = (self.renderer && self.renderer.allFieldWidgets &&
                self.renderer.allFieldWidgets[self.handle]) || [];
            _.each(widgets, function (widget) {
                if (widget && widget.renderer && widget.renderer._uncheckAllForecastDomAndState) {
                    widget.renderer._uncheckAllForecastDomAndState();
                    if (widget.renderer._syncSelectAllHeader) {
                        widget.renderer._syncSelectAllHeader();
                    }
                }
            });
        }).guardedCatch(function () {
            self._forecastSelectClearedOnOpen = false;
        });
    },

    destroy: function () {
        if (this.el && this._onLoadAllocPartnerCapture) {
            this.el.removeEventListener('click', this._onLoadAllocPartnerCapture, true);
            this._onLoadAllocPartnerCapture = null;
        }
        if (this.el && this._onForecastFoldCapture) {
            this.el.removeEventListener('click', this._onForecastFoldCapture, true);
            this._onForecastFoldCapture = null;
        }
        if (this.$el) {
            this.$el.off('.cpabooksForecastAlloc');
            this.$el.off('.cpabooksForecastLayout');
            this.$el.off('.cpabooksLoadAlloc');
            this.$el.closest('.o_action').off('input.cpaForecastKw change.cpaForecastKw');
        }
        return this._super.apply(this, arguments);
    },

    _bindForecastFormLayout: function () {
        var modelName = this.modelName || (this.renderer && this.renderer.state && this.renderer.state.model);
        if (modelName !== 'erp.forecast' || !this.$el) {
            return;
        }
        this.$el.addClass('cpa_erp_forecast_form');
        this.$el.closest('.o_action').addClass('cpa_erp_forecast_action');
        this.$el.find('.o_form_sheet_bg').addClass('cpa_erp_forecast_sheet_bg');
        this.$el.find('.o_form_sheet').addClass('cpa_erp_forecast_sheet');
        this.$el.off('.cpabooksForecastLayout');
        this.$el.on('click.cpabooksForecastLayout', '.cpa_forecast_topbar', this._onForecastTopbarClick.bind(this));
        this._ensureForecastActionMenu();
        this._applyForecastFoldClass();
        this._bindForecastFoldButton();
        this._applyForecastNoZeroFromForm();
        this._bindForecastNotebookTab();
        this._applyForecastActiveTab();
        this._bindForecastAllocPartnerButton();
        this._bindForecastKeywordSearch();
    },

    _forecastKeywordStorageKey: function () {
        var record = this.model && this.handle && this.model.get(this.handle);
        var id = (record && record.res_id) || 'new';
        return 'cpa_forecast_global_kw_' + id;
    },

    _bindForecastKeywordSearch: function () {
        var $action = this.$el.closest('.o_action');
        var $cp = $action.find('.o_control_panel').first();
        if (!$cp.length) {
            return;
        }
        var $box = $cp.find('.cpa_forecast_global_search');
        if (!$box.length) {
            $box = $(
                '<div class="cpa_forecast_global_search">' +
                    '<input type="search" class="cpa_forecast_global_search_input" ' +
                    'placeholder="Search…" autocomplete="off" ' +
                    'aria-label="Forecast keyword search"/>' +
                '</div>'
            );
            var $top = $cp.find('.o_cp_top').first();
            var $left = $top.find('.o_cp_top_left').first();
            if ($left.length) {
                $left.after($box);
            } else if ($top.length) {
                $top.append($box);
            } else {
                var $buttons = $cp.find('.o_cp_buttons, .o_cp_left').first();
                if ($buttons.length) {
                    $buttons.after($box);
                } else {
                    $cp.prepend($box);
                }
            }
        }
        var saved = '';
        try {
            saved = window.sessionStorage.getItem(this._forecastKeywordStorageKey()) || '';
        } catch (e) {
            saved = '';
        }
        this._forecastKeywordValue = saved;
        $box.find('input').val(saved);
        var self = this;
        $action.off('input.cpaForecastKw change.cpaForecastKw')
            .on(
                'input.cpaForecastKw change.cpaForecastKw',
                '.cpa_forecast_global_search_input',
                _.debounce(function () {
                    var val = ($(this).val() || '').toString();
                    self._forecastKeywordValue = val;
                    try {
                        window.sessionStorage.setItem(self._forecastKeywordStorageKey(), val);
                    } catch (e2) {
                        /* ignore */
                    }
                    self._applyForecastKeywordFilter();
                }, 80)
            );
        if (saved) {
            this._applyForecastKeywordFilter();
        }
    },

    _applyForecastKeywordFilter: function () {
        if (this.$el && this.$el.find('.o_erp_forecast_plan_board').length) {
            return;
        }
        if (!this.renderer || !this.handle) {
            return;
        }
        var widgets = (this.renderer.allFieldWidgets && this.renderer.allFieldWidgets[this.handle]) || [];
        _.each(widgets, function (widget) {
            if (!(widget && widget.renderer && widget.$el && widget.$el.is(':visible'))) {
                return;
            }
            if (widget.renderer._filteredForecastData && widget.renderer._render) {
                widget.renderer._render();
            }
        });
    },

    _bindForecastFoldButton: function () {
        var self = this;
        if (this.el && this._onForecastFoldCapture) {
            this.el.removeEventListener('click', this._onForecastFoldCapture, true);
        }
        this._onForecastFoldCapture = function (ev) {
            var btn = ev.target && ev.target.closest &&
                ev.target.closest('button[name="action_toggle_income_fold"]');
            if (!btn || !self.el.contains(btn)) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            if (ev.stopImmediatePropagation) {
                ev.stopImmediatePropagation();
            }
            self._toggleForecastIncomeFold();
        };
        if (this.el) {
            this.el.addEventListener('click', this._onForecastFoldCapture, true);
        }
    },

    _applyForecastFoldClass: function () {
        var folded = false;
        try {
            var record = this.model && this.handle && this.model.get(this.handle);
            if (record && record.data) {
                folded = !!record.data.income_group_folded;
            }
        } catch (e) {
            folded = false;
        }
        if (this.$el) {
            this.$el.toggleClass('cpa_forecast_groups_folded', folded);
            this.$el.closest('.o_action').toggleClass('cpa_forecast_groups_folded', folded);
        }
        this._applyForecastFoldDom(folded);
    },

    _applyForecastFoldDom: function (folded) {
        var self = this;
        if (!this.$el) {
            return;
        }
        this.$('table.o_list_table tbody tr.o_data_row').each(function () {
            var $tr = $(this);
            if (isForecastSectionRow($tr)) {
                $tr.toggleClass('o_forecast_section_folded', !!folded);
                $tr.toggleClass('o_forecast_section_open', !folded);
                return;
            }
            $tr.toggleClass('cpa_forecast_fold_hidden', !!folded);
            $tr.toggleClass('cpa_forecast_section_open_child', !folded);
            if (folded) {
                this.style.setProperty('display', 'none', 'important');
            } else {
                this.style.removeProperty('display');
            }
        });
        var widgets = (this.renderer && this.renderer.allFieldWidgets && this.renderer.allFieldWidgets[this.handle]) || [];
        _.each(widgets, function (widget) {
            if (widget && widget.renderer && widget.renderer._applyAllSectionFolds) {
                widget.renderer._sectionOpen = {};
                widget.renderer._applyAllSectionFolds();
            }
        });
    },

    _toggleForecastIncomeFold: function () {
        var record = this.model && this.handle && this.model.get(this.handle);
        if (!record || !record.res_id) {
            return Promise.resolve();
        }
        var nextFolded = !record.data.income_group_folded;
        record.data.income_group_folded = nextFolded;
        if (this.$el) {
            this.$el.toggleClass('cpa_forecast_groups_folded', nextFolded);
            this.$el.closest('.o_action').toggleClass('cpa_forecast_groups_folded', nextFolded);
            this.$('button[name="action_toggle_income_fold"]').each(function () {
                var $btn = $(this);
                var isUnfoldBtn = $btn.hasClass('oe_highlight');
                var show = isUnfoldBtn ? nextFolded : !nextFolded;
                $btn.toggleClass('o_invisible_modifier', !show);
                if (show) {
                    $btn.removeClass('o_invisible_modifier');
                    $btn.css('display', '');
                    $btn.show();
                } else {
                    $btn.hide();
                }
            });
        }
        this._applyForecastFoldDom(nextFolded);
        return this._rpc({
            model: 'erp.forecast',
            method: 'write',
            args: [[record.res_id], {income_group_folded: nextFolded}],
        });
    },

    _forecastActiveTabFromUi: function () {
        var $active = this.$('.o_notebook .nav-link.active, .o_notebook .nav-tabs li.active a');
        var title = ($active.text() || '').trim();
        if (/expense/i.test(title)) {
            return 'expense';
        }
        return 'income';
    },

    _bindForecastAllocPartnerButton: function () {
        var self = this;
        this.$el.off('click.cpabooksLoadAlloc');
        if (this.el && this._onLoadAllocPartnerCapture) {
            this.el.removeEventListener('click', this._onLoadAllocPartnerCapture, true);
        }
        this._onLoadAllocPartnerCapture = function (ev) {
            var $btn = $(ev.target).closest('button[name="action_load_alloc_partner"]');
            if (!$btn.length || !self.el.contains($btn[0])) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            if (ev.stopImmediatePropagation) {
                ev.stopImmediatePropagation();
            }
            self._callForecastLineAction('action_load_alloc_partner');
        };
        if (this.el) {
            this.el.addEventListener('click', this._onLoadAllocPartnerCapture, true);
        }
        $(document).off('shown.bs.modal.cpabooksAllocPick').on('shown.bs.modal.cpabooksAllocPick', '.modal', function () {
            var $modal = $(this);
            if ($modal.find('.cpa_forecast_alloc_pick_form').length) {
                $modal.addClass('cpa_forecast_alloc_pick_modal');
                $modal.find('.modal-dialog').addClass('cpa_forecast_alloc_pick_dialog');
                var $form = $modal.find('.cpa_forecast_alloc_pick_form');
                var side = $form.find('.o_field_widget[name="source_side"] input, input[name="source_side"]').val()
                    || $form.find('.o_field_widget[name="source_side"]').text();
                var month = ($form.find('.o_field_widget[name="month_label"]').text()
                    || $form.find('.cpa_alloc_pick_toolbar .o_field_char').last().text()
                    || '').trim();
                if (!side) {
                    side = ($form.find('.o_field_widget[name="source_side"]').attr('value') || '').trim();
                }
                // Match main Forecast alloc table headers for this side
                var isExpenseList = /expense/i.test(side || '');
                $modal.find('thead th[data-name="partner_id"]').text(
                    isExpenseList ? _t('Vendor Partner') : _t('Customer Partner')
                );
                $modal.find('thead th[data-name="alloc_partner_label"]').text(
                    isExpenseList ? _t('Allocated from Customer') : _t('Allocated from Vendors')
                );
                if (month) {
                    $modal.find('thead th[data-name="amount_current"]').text(month);
                    $modal.find('thead th[data-name="amount_month"]').text(month);
                }
            }
        });
    },

    _syncForecastPartnerButton: function () {
        return;
    },

    _bindForecastNotebookTab: function () {
        var self = this;
        this.$el.off('click.cpabooksForecastTab');
        this.$el.on('click.cpabooksForecastTab', '.o_notebook .nav-link, .o_notebook .nav-tabs a', function () {
            var $link = $(this);
            var title = ($link.text() || '').trim();
            var tab = /expense/i.test(title) ? 'expense' : 'income';
            var record = self.model.get(self.handle);
            if (!record || !record.res_id) {
                return;
            }
            self._rpc({
                model: 'erp.forecast',
                method: 'action_set_forecast_tab',
                args: [[record.res_id], tab],
            }).then(function () {
                self._syncForecastPartnerButton();
            });
        });
    },

    _applyForecastActiveTab: function () {
        var record = this.model.get(this.handle);
        var tab = record && record.data && record.data.forecast_active_tab;
        if (!tab || this._forecastApplyingTab) {
            this._syncForecastPartnerButton();
            return;
        }
        this._forecastApplyingTab = true;
        var self = this;
        this.$('.o_notebook .nav-link, .o_notebook .nav-tabs a').each(function () {
            var $link = $(this);
            var title = ($link.text() || '').trim();
            var isExpense = /expense/i.test(title);
            var want = tab === 'expense' ? isExpense : (/income/i.test(title) && !isExpense);
            var already = $link.hasClass('active') || $link.parent().hasClass('active');
            if (want && !already) {
                $link.trigger('click');
            }
        });
        this._forecastApplyingTab = false;
        this._syncForecastPartnerButton();
    },

    _applyForecastNoZeroFromForm: function () {
        var widgets = (this.renderer && this.renderer.allFieldWidgets && this.renderer.allFieldWidgets[this.handle]) || [];
        _.each(widgets, function (widget) {
            if (widget && widget.renderer && widget.renderer._renderView) {
                widget.renderer._renderView();
            }
        });
    },

    _forecastActionMenuItems: function () {
        var self = this;
        return [
            {description: _t('Delete'), callback: function () { self._callForecastLineAction('action_forecast_delete'); }},
            {description: _t('Archive'), callback: function () { self._callForecastLineAction('action_forecast_archive'); }},
            {description: _t('Cancel'), callback: function () { self._callForecastLineAction('action_forecast_cancel'); }},
            {description: _t('Remove'), callback: function () { self._callForecastLineAction('action_forecast_remove'); }},
            {description: _t('Active'), callback: function () { self._callForecastLineAction('action_forecast_set_active'); }},
            {description: _t('Inactive'), callback: function () { self._callForecastLineAction('action_forecast_set_inactive'); }},
            {description: _t('Show inactive tasks'), callback: function () { self._callForecastLineAction('action_toggle_show_inactive_tasks'); }},
            {description: _t('Show inactive projects'), callback: function () { self._callForecastLineAction('action_toggle_show_inactive_projects'); }},
            {description: _t('Exclude project'), callback: function () { self._callForecastLineAction('action_forecast_exclude_project'); }},
            {description: _t('Show excluded projects'), callback: function () { self._callForecastLineAction('action_toggle_show_excluded_projects'); }},
        ];
    },

    _ensureForecastActionMenu: function () {
        var self = this;
        var $bar = this.$('.cpa_forecast_income_toolbar');
        if (!$bar.length) {
            $bar = this.$('.cpa_forecast_topbar');
        }
        if (!$bar.length) {
            return;
        }
        var $wrap = $bar.find('.cpa_forecast_action_menu');
        if ($wrap.length && !$wrap.find('[data-method="action_forecast_exclude_project"]').length) {
            $wrap.remove();
            $wrap = $();
        }
        if (!$wrap.length) {
            $wrap = $('<div class="btn-group cpa_forecast_action_menu" role="group"/>');
            var $btn = $('<button type="button" class="btn btn-secondary cpa_forecast_action_toggle"/>')
                .text(_t('Action'));
            var $menu = $('<div class="dropdown-menu cpa_forecast_action_dropdown"/>');
            var items = [
                ['action_forecast_delete', _t('Delete')],
                ['action_forecast_archive', _t('Archive')],
                ['action_forecast_cancel', _t('Cancel')],
                ['action_forecast_remove', _t('Remove')],
                ['action_forecast_set_active', _t('Active')],
                ['action_forecast_set_inactive', _t('Inactive')],
                ['action_toggle_show_inactive_tasks', _t('Show inactive tasks')],
                ['action_toggle_show_inactive_projects', _t('Show inactive projects')],
                ['action_forecast_exclude_project', _t('Exclude project')],
                ['action_toggle_show_excluded_projects', _t('Show excluded projects')],
            ];
            _.each(items, function (item) {
                $menu.append(
                    $('<button type="button" class="dropdown-item"/>').text(item[1]).attr('data-method', item[0])
                );
            });
            $wrap.append($btn).append($menu);
            var $reload = $bar.find('button[name="action_load_task"]');
            if ($reload.length) {
                $reload.after($wrap);
            } else {
                $bar.prepend($wrap);
            }
        }
        var $toggle = $wrap.find('.cpa_forecast_action_toggle');
        var $dropdown = $wrap.find('.cpa_forecast_action_dropdown');
        $toggle.off('click.forecastAction').on('click.forecastAction', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            $dropdown.toggleClass('show');
        });
        $wrap.off('click.forecastActionItem').on('click.forecastActionItem', '.dropdown-item', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            $dropdown.removeClass('show');
            self._callForecastLineAction($(ev.currentTarget).attr('data-method'));
        });
        $(document).off('click.forecastActionMenu').on('click.forecastActionMenu', function () {
            $dropdown.removeClass('show');
        });
    },

    _getForecastSelectedLineIds: function () {
        var ids = [];
        // Only the visible forecast one2many (current Income/Expense + month span)
        var widgets = (this.renderer && this.renderer.allFieldWidgets && this.renderer.allFieldWidgets[this.handle]) || [];
        _.each(widgets, function (widget) {
            if (!(widget && widget.renderer && widget.renderer._getSelectedLineResIds)) {
                return;
            }
            if (!(widget.$el && widget.$el.length)) {
                return;
            }
            if (widget.$el.hasClass('o_invisible_modifier') || !widget.$el.is(':visible')) {
                return;
            }
            ids = ids.concat(widget.renderer._getSelectedLineResIds());
        });
        return _.uniq(_.compact(ids));
    },

    _flushForecastSelectWrites: function () {
        var flushes = [];
        var widgets = (this.renderer && this.renderer.allFieldWidgets && this.renderer.allFieldWidgets[this.handle]) || [];
        _.each(widgets, function (widget) {
            if (widget && widget.renderer && widget.renderer._flushPendingSelectWrites) {
                flushes.push(widget.renderer._flushPendingSelectWrites());
            }
        });
        return Promise.all(flushes);
    },

    _getActionMenuItems: function (state) {
        var modelName = this.modelName || (this.renderer && this.renderer.state && this.renderer.state.model);
        if (modelName !== 'erp.forecast') {
            return this._super.apply(this, arguments);
        }
        var savedMode = this.mode;
        var savedHas = this.hasActionMenus;
        this.mode = 'readonly';
        this.hasActionMenus = true;
        var props;
        try {
            props = this._super.apply(this, arguments);
        } finally {
            this.mode = savedMode;
            this.hasActionMenus = savedHas;
        }
        if (!props) {
            var record = this.model && this.handle && this.model.get(this.handle);
            props = {
                activeIds: (record && record.res_id) ? [record.res_id] : [],
                context: (state && state.getContext && state.getContext()) || {},
                items: {},
            };
        }
        props.items = _.extend({}, this.toolbarActions || {}, props.items || {});
        props.items.other = this._forecastActionMenuItems();
        return props;
    },

    _callForecastLineAction: function (method) {
        var self = this;
        var toggleMethods = {
            action_toggle_show_inactive_tasks: true,
            action_toggle_show_inactive_projects: true,
            action_toggle_show_excluded_projects: true,
        };
        var run = function (lineIds) {
            var record = self.model.get(self.handle);
            if (!record || !record.res_id) {
                return;
            }
            return self._rpc({
                model: 'erp.forecast',
                method: method,
                args: [[record.res_id], lineIds],
            }).then(function (action) {
                var onClose = function () {
                    if (method === 'action_forecast_delete') {
                        try {
                            window.sessionStorage.removeItem(self._forecastKeywordStorageKey());
                        } catch (e) {
                            /* ignore */
                        }
                        self._forecastKeywordValue = '';
                        self.$el.closest('.o_action').find('.cpa_forecast_global_search_input').val('');
                    }
                    return self.reload();
                };
                if (action && typeof action === 'object' && action.type) {
                    return self.do_action(action, {
                        on_close: onClose,
                    });
                }
                return onClose();
            });
        };
        var start = function () {
            return self._flushForecastSelectWrites().then(function () {
                var lineIds = toggleMethods[method] ? [] : self._getForecastSelectedLineIds();
                if (method === 'action_forecast_delete') {
                    var rec = self.model.get(self.handle);
                    var tableMode = rec && rec.data && rec.data.income_table_mode;
                    if (tableMode === 'cpt') {
                        return run(lineIds);
                    }
                    Dialog.confirm(self, _t('Delete the selected tasks? They will not come back on Load Task. Linked CPT registers are not deleted.'), {
                        confirm_callback: function () { return run(lineIds); },
                    });
                    return;
                }
                return run(lineIds);
            });
        };
        return start();
    },

    _onForecastTopbarClick: function (ev) {
        if ($(ev.target).closest('button, input, select, a, .o_field_widget, .o_dropdown, .o_input, .cpa_forecast_action_menu').length) {
            return;
        }
        this.$el.toggleClass('cpa_forecast_table_focus');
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
        if (modelName === 'erp.forecast.alloc.pick.wizard' && attrs && attrs.name === 'action_apply') {
            ev.stopPropagation();
            var writes = [];
            this.$('tr.o_data_row .cpa_alloc_pick_alloc_input').each(function () {
                var id = parseInt($(this).attr('data-res-id'), 10);
                if (!id) {
                    return;
                }
                writes.push(rpc.query({
                    model: 'erp.forecast.alloc.pick.line',
                    method: 'write',
                    args: [[id], {amount_allocated: parseForecastNumber($(this).val())}],
                }));
            });
            // Flush checkbox state too (unselected + zero clears allocation on Apply)
            this.$('td[data-name="selected"] input').each(function () {
                var id = parseInt($(this).attr('data-res-id'), 10);
                if (!id) {
                    return;
                }
                writes.push(rpc.query({
                    model: 'erp.forecast.alloc.pick.line',
                    method: 'write',
                    args: [[id], {selected: !!$(this).prop('checked')}],
                }));
            });
            var ids = [];
            this.$('tr.o_data_row .cpa_alloc_pick_alloc_input').each(function () {
                var id = parseInt($(this).attr('data-res-id'), 10);
                if (id) {
                    ids.push(id);
                }
            });
            if (!ids.length) {
                this.$('td[data-name="selected"] input').each(function () {
                    var id = parseInt($(this).attr('data-res-id'), 10);
                    if (id) {
                        ids.push(id);
                    }
                });
            }
            var wizardId = this.renderer && this.renderer.state && this.renderer.state.res_id;
            var self = this;
            return Promise.all(writes).then(function () {
                return self._rpc({
                    model: 'erp.forecast.alloc.pick.wizard',
                    method: 'action_apply',
                    args: [[wizardId], ids],
                });
            }).then(function (action) {
                return self.do_action(action || {type: 'ir.actions.act_window_close'});
            });
        }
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
        if (modelName === 'erp.forecast' && attrs && attrs.name === 'action_toggle_income_fold') {
            // Capture-phase DOM handler owns Fold/Unfold. Do not call
            // action_toggle_income_fold / toggle again (would double-flip).
            ev.stopPropagation();
            return Promise.resolve();
        }
        return this._super.apply(this, arguments);
    },
});

FormRenderer.include({
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self._applyAllocPickColumnHeaders();
            self._bindAllocPickLiveSearch();
        });
    },
    _applyAllocPickColumnHeaders: function () {
        if (!this.state || this.state.model !== 'erp.forecast.alloc.pick.wizard') {
            return;
        }
        var data = this.state.data || {};
        var partnerLabel = data.source_side === 'expense' ? _t('Vendor Partner') : _t('Customer Partner');
        this.$('thead th[data-name="partner_id"]').text(partnerLabel);
        this.$('thead th[data-name="alloc_partner_label"]').text(
            data.source_side === 'expense' ? _t('Allocated from Customer') : _t('Allocated from Vendors')
        );
        if (data.month_label) {
            this.$('thead th[data-name="amount_current"]').text(data.month_label);
            this.$('thead th[data-name="amount_month"]').text(data.month_label);
        }
        this.$('.cpa_forecast_alloc_pick_form').toggleClass('cpa_alloc_pick_edit', data.wizard_mode === 'edit');
        this.$el.closest('.modal').toggleClass('cpa_forecast_alloc_pick_modal', true)
            .find('.modal-dialog').addClass('cpa_forecast_alloc_pick_dialog');
    },
    _bindAllocPickLiveSearch: function () {
        if (!this.state || this.state.model !== 'erp.forecast.alloc.pick.wizard') {
            return;
        }
        var self = this;
        var $input = this.$('.cpa_alloc_pick_search input, .o_field_widget[name="search_text"] input');
        $input.off('input.allocPickLive keyup.allocPickLive');
        var runLive = _.debounce(function () {
            // Force Char widget change → onchange rebuilds filtered line_ids
            $input.trigger('change');
        }, 350);
        $input.on('input.allocPickLive keyup.allocPickLive', function () {
            runLive();
        });
        // Keep modal chrome classes after re-render
        self.$el.closest('.modal').addClass('cpa_forecast_alloc_pick_modal')
            .find('.modal-dialog').addClass('cpa_forecast_alloc_pick_dialog');
    },
});

});

