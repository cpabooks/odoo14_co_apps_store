odoo.define('co_erp_tally.erp_services.budget_line_actions', function (require) {
"use strict";

/**
 * Budget CY extras:
 * - Missing Record on stale income.mis.budget.line → reload form
 * - Task Name many2one: typed label renames the linked task in place
 * - After project.task save, refresh budget Task Name labels
 * - Summary customer row click → drill to Budget CY
 * - Customers tab: rebuild partner notebook from Income lines
 * - Header checkbox: select all visible task rows
 */
var core = require('web.core');
var Dialog = require('web.Dialog');
var CrashManager = require('web.CrashManager').CrashManager;
var FormController = require('web.FormController');
var FormRenderer = require('web.FormRenderer');
var ListRenderer = require('web.ListRenderer');
var SectionAndNoteListRenderer = require('account.section_and_note_backend');
var BasicModel = require('web.BasicModel');
var rpc = require('web.rpc');
var relationalFields = require('web.relational_fields');
var _t = core._t;

/**
 * Odoo _parseServerData crashes on many2one when the RPC value is missing
 * (undefined) or not [id, name] — common on related One2many onchange.
 * Normalize first so val[1] is never read from undefined.
 */
BasicModel.include({
    /**
     * x2many _sortList reads list.fields[order.name].type. If default_order
     * lists a field not in the subview (often `id`), that is undefined.
     */
    _sortList: function (list) {
        if (list && list.static && list.orderedBy && list.orderedBy.length) {
            var fields = list.fields || {};
            _.each(list.orderedBy, function (order) {
                if (order && order.name && !fields[order.name]) {
                    fields[order.name] = {type: order.name === 'id' ? 'integer' : 'char'};
                }
            });
            list.fields = fields;
        }
        return this._super.apply(this, arguments);
    },
    _parseServerData: function (fieldNames, element, data) {
        // Normalize broken many2one values for ALL models (VAT Regi, budget, etc.)
        // before Odoo core reads val[1] — undefined/partial tuples crash the form.
        var fields = (element && element.fields) || {};
        _.each(fieldNames || [], function (fieldName) {
            var field = fields[fieldName];
            if (!field || field.type !== 'many2one' || !data) {
                return;
            }
            var val = data[fieldName];
            if (val === false || val === null || val === undefined) {
                data[fieldName] = false;
                return;
            }
            if (_.isArray(val)) {
                if (!val.length) {
                    data[fieldName] = false;
                } else if (val.length < 2) {
                    data[fieldName] = [val[0], ''];
                } else if (val[1] === undefined || val[1] === null) {
                    data[fieldName] = [val[0], ''];
                }
                return;
            }
            if (typeof val === 'number') {
                data[fieldName] = [val, ''];
                return;
            }
            data[fieldName] = false;
        });
        return this._super(fieldNames, element, data);
    },
});

function _isMissingBudgetLine(error) {
    var raw = '';
    if (!error) {
        return false;
    }
    try {
        raw = JSON.stringify(error) || '';
    } catch (e) {
        raw = '';
    }
    if (error.data && error.data.message) {
        raw += ' ' + error.data.message;
    }
    if (error.data && error.data.debug) {
        raw += ' ' + error.data.debug;
    }
    if (error.message) {
        raw += ' ' + (error.message.data ? error.message.data.message : error.message);
    }
    raw = raw.toString();
    return /does not exist or has been deleted/i.test(raw) &&
        /income\.mis\.budget\.line|expense\.mis\.budget\.line|mis\.budget\.line/i.test(raw);
}

CrashManager.include({
    rpc_error: function (error) {
        if (_isMissingBudgetLine(error)) {
            core.bus.trigger('cpa_budget_missing_line');
            return;
        }
        return this._super.apply(this, arguments);
    },
    show_warning: function (error) {
        if (_isMissingBudgetLine(error)) {
            core.bus.trigger('cpa_budget_missing_line');
            return;
        }
        return this._super.apply(this, arguments);
    },
});

FormController.include({
    init: function () {
        this._super.apply(this, arguments);
        if (this.modelName === 'mis.budget') {
            core.bus.on('cpa_budget_missing_line', this, this._cpaReloadBudgetMissing);
            core.bus.on('cpa_budget_refresh_task_names', this, this._cpaReloadBudgetMissing);
        }
    },
    destroy: function () {
        core.bus.off('cpa_budget_missing_line', this, this._cpaReloadBudgetMissing);
        core.bus.off('cpa_budget_refresh_task_names', this, this._cpaReloadBudgetMissing);
        this._super.apply(this, arguments);
    },
    _getActionMenuItems: function (state) {
        var props = this._super.apply(this, arguments);
        if (this.modelName !== 'mis.budget' || !props) {
            return props;
        }
        var self = this;
        var other = ((props.items && props.items.other) || []).filter(function (item) {
            var label = (item.description || '').toString();
            return label !== _t('Delete') && label !== _t('Archive') && label !== _t('Unarchive');
        });
        var lineCtx = {cpa_drop_in_progress_o2m: 1, cpa_skip_in_progress_rebuild: 1};
        other.push({
            description: _t('Archive'),
            callback: function () {
                self._cpaRunBudgetLineAction(
                    'action_budget_lines_archive',
                    _t('Archive selected tasks and remove them from this budget?'),
                    {}
                );
            },
        });
        other.push({
            description: _t('Hold'),
            callback: function () {
                self._cpaRunBudgetLineAction(
                    'action_budget_lines_hold',
                    _t('Set selected tasks to Hold?'),
                    lineCtx
                );
            },
        });
        other.push({
            description: _t('Inactive'),
            callback: function () {
                self._cpaRunBudgetLineAction(
                    'action_budget_lines_inactive',
                    _t('Mark selected tasks Inactive (archive the task)?'),
                    lineCtx
                );
            },
        });
        other.push({
            description: _t('Delete'),
            callback: function () {
                self._cpaRunBudgetLineAction(
                    'action_budget_lines_delete',
                    _t('Delete selected budget lines? Tasks stay in Project.'),
                    {}
                );
            },
        });
        props.items = _.extend({}, props.items || {}, {other: other});
        return props;
    },
    _cpaRunBudgetLineAction: function (name, confirmMsg, extraContext) {
        var self = this;
        var run = function () {
            var record = self.model.get(self.handle);
            return self._callButtonAction({
                type: 'object',
                name: name,
                context: extraContext || {},
            }, record);
        };
        if (confirmMsg) {
            Dialog.confirm(this, confirmMsg, {confirm_callback: run});
            return;
        }
        return run();
    },
    _cpaReloadBudgetMissing: function () {
        if (this.modelName !== 'mis.budget') {
            return;
        }
        var self = this;
        if (this._cpaBudgetReloadTimer) {
            clearTimeout(this._cpaBudgetReloadTimer);
        }
        this._cpaBudgetReloadTimer = setTimeout(function () {
            self._cpaBudgetReloadTimer = null;
            self._cpaReloadBudgetFormFresh();
        }, 80);
    },
    _cpaReloadBudgetFormFresh: function () {
        if (this.modelName !== 'mis.budget') {
            return Promise.resolve();
        }
        var record = this.model && this.handle && this.model.get(this.handle);
        var resId = record && record.res_id;
        if (!resId) {
            return Promise.resolve();
        }
        var pageId = this._cpaCaptureBudgetNotebook() || 'budget_income';
        return this.do_action({
            type: 'ir.actions.act_window',
            res_model: 'mis.budget',
            res_id: resId,
            view_mode: 'form',
            views: [[false, 'form']],
            target: 'current',
            context: _.extend({}, this.userContext || {}, {
                cpa_budget_keep_notebook: 1,
                cpa_budget_force_open_page: pageId,
            }),
        });
    },
    _cpaCaptureBudgetNotebook: function () {
        if (this.modelName !== 'mis.budget' || !this.renderer) {
            return '';
        }
        var pageId = '';
        if (this.renderer._cpaGetActiveNotebookPage) {
            pageId = this.renderer._cpaGetActiveNotebookPage();
        }
        this._cpaBudgetKeepPage = pageId || this._cpaBudgetKeepPage || '';
        if (this.renderer._storeCurrentMisBudgetState) {
            this.renderer._storeCurrentMisBudgetState(false);
        }
        return this._cpaBudgetKeepPage;
    },
    _cpaRestoreBudgetNotebook: function () {
        var self = this;
        var pageId = this._cpaBudgetKeepPage;
        if (this.modelName !== 'mis.budget' || !pageId || !this.renderer) {
            return;
        }
        var apply = function () {
            if (self.renderer && self.renderer._cpaForceNotebookPage) {
                self.renderer._cpaForceNotebookPage(pageId);
            }
        };
        apply();
        setTimeout(apply, 50);
        setTimeout(apply, 200);
        setTimeout(apply, 500);
    },
    _applyChanges: function (dataPointID, changes, event) {
        var self = this;
        return this._super.apply(this, arguments).then(function (result) {
            if (self.modelName === 'mis.budget' && changes &&
                    (Object.prototype.hasOwnProperty.call(changes, 'budget_period_from') ||
                     Object.prototype.hasOwnProperty.call(changes, 'budget_period_to'))) {
                if (self.renderer && self.renderer._cpaApplyPeriodDates) {
                    var d = self.renderer.state && self.renderer.state.data;
                    if (d && d.budget_period_from && d.budget_period_to) {
                        self.renderer._cpaApplyPeriodDates(
                            d.budget_period_from, d.budget_period_to, null, false);
                    }
                } else if (self.renderer && self.renderer._cpaBudgetApplyMonthSpan) {
                    self.renderer._cpaBudgetApplyMonthSpan();
                }
            }
            return result;
        });
    },
    _onButtonClicked: function (ev) {
        if (this.modelName === 'mis.budget') {
            this._cpaCaptureBudgetNotebook();
            var name = ev.data && ev.data.attrs && ev.data.attrs.name;
            if (name === 'action_toggle_budget_fold' ||
                    name === 'action_toggle_budget_lines_view') {
                ev.stopPropagation();
                if (this.renderer && this.renderer._cpaToggleFoldClient) {
                    this.renderer._cpaToggleFoldClient();
                }
                return;
            }
            if (name === 'action_toggle_budget_month_span' ||
                    (name && name.indexOf('action_budget_month_span_') === 0)) {
                ev.stopPropagation();
                var span = '';
                if (name && name.indexOf('action_budget_month_span_') === 0) {
                    span = name.replace('action_budget_month_span_', '');
                }
                if (span && this.renderer && this.renderer._cpaSetMonthSpanClient) {
                    this.renderer._cpaSetMonthSpanClient(span);
                } else if (this.renderer && this.renderer._cpaCycleMonthSpanClient) {
                    this.renderer._cpaCycleMonthSpanClient();
                }
                return;
            }
        }
        return this._super.apply(this, arguments);
    },
    _executeButtonAction: function (actionData, recordData) {
        if (this.modelName === 'mis.budget') {
            var pageId = this._cpaBudgetKeepPage || this._cpaCaptureBudgetNotebook();
            actionData.context = _.extend({}, actionData.context || {}, {
                cpa_budget_force_open_page: pageId,
                cpa_budget_keep_notebook: 1,
            });
        }
        return this._super.apply(this, arguments);
    },
    reload: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function (res) {
            self._cpaRestoreBudgetNotebook();
            return res;
        });
    },
    saveRecord: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function (result) {
            if (self.modelName === 'project.task') {
                core.bus.trigger('cpa_budget_refresh_task_names');
            }
            return result;
        }).guardedCatch(function (error) {
            if (_isMissingBudgetLine(error)) {
                if (self.modelName === 'mis.budget') {
                    return self._cpaReloadBudgetFormFresh();
                }
                core.bus.trigger('cpa_budget_missing_line');
                return Promise.resolve(false);
            }
            return Promise.reject(error);
        });
    },
    update: function (params, options) {
        var self = this;
        return this._super.apply(this, arguments).guardedCatch(function (error) {
            if (_isMissingBudgetLine(error)) {
                if (self.modelName === 'mis.budget') {
                    return self._cpaReloadBudgetFormFresh();
                }
                core.bus.trigger('cpa_budget_missing_line');
                return Promise.resolve();
            }
            return Promise.reject(error);
        });
    },
});

function _cpaIsBudgetLineTaskM2O(widget) {
    if (!widget || widget.name !== 'task_id' || !widget.$input) {
        return false;
    }
    var recModel = (widget.record && widget.record.model) || '';
    return recModel.indexOf('budget.line') !== -1 ||
        recModel.indexOf('income.mis.budget') !== -1 ||
        recModel.indexOf('expense.mis.budget') !== -1;
}

function _cpaTryRenameBudgetTask(widget) {
    if (!_cpaIsBudgetLineTaskM2O(widget) || !widget.floating) {
        return false;
    }
    var typed = (widget.$input.val() || '').trim();
    if (!typed) {
        return false;
    }
    var taskId = false;
    if (widget.value) {
        taskId = widget.value.res_id || (widget.value.data && widget.value.data.id);
    }
    if (!taskId) {
        return false;
    }
    var currentName = widget.m2o_value || '';
    if (typed === currentName) {
        return false;
    }
    var recModel = widget.record.model;
    var lineId = widget.record.res_id;
    widget.floating = false;
    widget.isDirty = false;
    var payload;
    if (lineId && typeof lineId === 'number') {
        payload = {
            model: recModel,
            method: 'action_rename_linked_task',
            args: [[lineId], typed],
        };
    } else {
        payload = {
            model: 'project.task',
            method: 'write',
            args: [[taskId], {name: typed}],
        };
    }
    rpc.query(payload).then(function () {
        widget.m2o_value = typed;
        if (widget.value && widget.value.data) {
            widget.value.data.display_name = typed;
        }
        if (widget.$input) {
            widget.$input.val(typed);
        }
        widget._renderEdit();
    });
    return true;
}

relationalFields.ListFieldMany2One.include({
    _onInputFocusout: function () {
        if (_cpaTryRenameBudgetTask(this)) {
            return;
        }
        return this._super.apply(this, arguments);
    },
});

FormRenderer.include({
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (!self.state || self.state.model !== 'mis.budget') {
                return;
            }
            self._cpaBindSummaryDrill();
            self._cpaBindInProgressTabRefresh();
            self._cpaEnsureInProgressNow();
        });
    },

    _cpaBindSummaryDrill: function () {
        if (this._cpaSummaryDrillBound) {
            return;
        }
        this._cpaSummaryDrillBound = true;
        var self = this;
        this.$el.off('click.cpaSummaryDrill')
            .on('click.cpaSummaryDrill', 'tr.cpa_summary_drill', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var $row = $(this);
                var partnerId = parseInt($row.attr('data-cpa-partner-id') || '0', 10) || 0;
                var kind = $row.attr('data-cpa-kind') || 'income';
                var resId = self.state.res_id || (self.state.data && self.state.data.id);
                if (!resId) {
                    return;
                }
                rpc.query({
                    model: 'mis.budget',
                    method: 'action_summary_drill_to_client',
                    args: [[resId], partnerId, kind],
                }).then(function (action) {
                    if (action) {
                        self.trigger_up('do_action', {action: action});
                    }
                });
            });
    },

    _cpaBindCustomersTabRefresh: function () {
        if (this._cpaCustomersTabBound) {
            return;
        }
        this._cpaCustomersTabBound = true;
        var self = this;
        this.$el.off('shown.bs.tab.cpaCustomers click.cpaCustomersNav')
            .on('shown.bs.tab.cpaCustomers click.cpaCustomersNav', '.o_notebook .nav-link', function () {
                var label = ($(this).text() || '').replace(/\s+/g, ' ').trim();
                var page = $(this).attr('data-cpa-page') || '';
                if (label !== 'Customers' && page !== 'budget_customers') {
                    return;
                }
                var resId = self.state.res_id || (self.state.data && self.state.data.id);
                if (!resId) {
                    return;
                }
                var $pane = self.$('.o_notebook .tab-pane').filter(function () {
                    return $(this).attr('name') === 'budget_customers' ||
                        $(this).attr('data-cpa-page') === 'budget_customers' ||
                        $(this).hasClass('cpa_budget_customers_page');
                });
                if (self._cpaCustomersEnsureBusy) {
                    return;
                }
                self._cpaCustomersEnsureBusy = true;
                rpc.query({
                    model: 'mis.budget',
                    method: 'action_ensure_customer_notebook',
                    args: [[resId]],
                    kwargs: {context: {cpa_budget_force_open_page: 'budget_customers', cpa_budget_keep_notebook: 1}},
                }).then(function (action) {
                    if (action && action.type === 'ir.actions.act_window') {
                        self.trigger_up('do_action', {action: action});
                    } else if (action) {
                        var ctrl = self.getParent && self.getParent();
                        if (ctrl) {
                            ctrl._cpaBudgetKeepPage = 'budget_customers';
                            if (ctrl.reload) {
                                ctrl.reload();
                            }
                        }
                    }
                }).guardedCatch(function () {
                    /* ignore */
                }).then(function () {
                    self._cpaCustomersEnsureBusy = false;
                });
            });
    },

    _cpaEnsureInProgressNow: function () {
        var resId = this.state.res_id || (this.state.data && this.state.data.id);
        if (!resId || this._cpaInProgressEnsureBusy) {
            return;
        }
        this._cpaInProgressEnsureBusy = true;
        var self = this;
        rpc.query({
            model: 'mis.budget',
            method: 'action_ensure_in_progress_notebook',
            args: [[resId]],
            kwargs: {context: {cpa_budget_force_open_page: 'budget_in_progress', cpa_budget_keep_notebook: 1}},
        }).then(function (action) {
            if (action && action.type === 'ir.actions.act_window') {
                self.trigger_up('do_action', {action: action});
            } else if (action) {
                var ctrl = self.getParent && self.getParent();
                if (ctrl) {
                    ctrl._cpaBudgetKeepPage = 'budget_in_progress';
                    if (ctrl.reload) {
                        ctrl.reload();
                    }
                }
            }
        }).guardedCatch(function () {
            /* ignore */
        }).then(function () {
            self._cpaInProgressEnsureBusy = false;
        });
    },

    _cpaUnfoldInProgressTab: function () {
        if (this._cpaPutPageUi) {
            this._cpaPutPageUi('budget_in_progress', {
                fold: false,
                show_lines: true,
                group_by: 'scope',
            }, false);
        }
        if (this._cpaSetAllClubSectionsExpanded) {
            this._cpaSetAllClubSectionsExpanded(true, 'budget_in_progress');
        }
        if (this._cpaExpandAllInProgressSections) {
            this._cpaExpandAllInProgressSections();
        }
        if (this._cpaApplyPerPaneFold) {
            this._cpaApplyPerPaneFold('budget_in_progress');
        }
        if (this._cpaBudgetApplyRowFilters) {
            this._cpaBudgetApplyRowFilters();
        }
    },

    _cpaBindInProgressTabRefresh: function () {
        if (this._cpaInProgressTabBound) {
            return;
        }
        this._cpaInProgressTabBound = true;
        var self = this;
        this.$el.off('shown.bs.tab.cpaInProgress click.cpaInProgressNav')
            .on('shown.bs.tab.cpaInProgress click.cpaInProgressNav', '.o_notebook .nav-link', function () {
                var label = ($(this).text() || '').replace(/\s+/g, ' ').trim();
                var page = $(this).attr('data-cpa-page') || '';
                if (label !== 'In Progress' && page !== 'budget_in_progress') {
                    return;
                }
                self._cpaEnsureInProgressNow();
                _.defer(function () {
                    if (self._cpaUnfoldInProgressTab) {
                        self._cpaUnfoldInProgressTab();
                    }
                });
            });
    },
});

function _isBudgetTree(renderer) {
    var cls = (renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class) || '';
    return cls.indexOf('cpa_budget_tree') !== -1;
}

function _isInProgressTree(renderer) {
    var cls = (renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class) || '';
    if (cls.indexOf('cpa_budget_tree_in_progress') !== -1) {
        return true;
    }
    if (renderer.$el && (
            renderer.$el.hasClass('cpa_budget_tree_in_progress') ||
            renderer.$el.closest('.cpa_budget_tree_in_progress').length)) {
        return true;
    }
    return false;
}

function _cpaRecordIsSection(record) {
    return !!(record && record.data && record.data.display_type);
}

var BudgetCheckboxMixin = {
    /**
     * First click on an editable list cell selects the row (Odoo _onCellClick).
     * Skip that for the checkbox column so one click toggles immediately.
     */
    _onCellClick: function (event) {
        if (_isBudgetTree(this) && $(event.currentTarget).attr('data-name') === 'line_selected') {
            this._cpaHandleCheckboxCellClick(event);
            return;
        }
        if (_isInProgressTree(this) && $(event.currentTarget).attr('data-name') === 'activity_count') {
            this._cpaOpenTaskActivities(event);
            return;
        }
        if (this._super) {
            return this._super.apply(this, arguments);
        }
    },

    _renderRow: function (record) {
        var $row = this._super.apply(this, arguments);
        if (_isBudgetTree(this)) {
            this._cpaPaintRowCheckbox($row, record);
        }
        return $row;
    },

    _cpaHandleCheckboxCellClick: function (ev) {
        ev.stopPropagation();
        var $td = $(ev.currentTarget).closest('td[data-name="line_selected"]');
        if (!$td.length) {
            $td = $(ev.target).closest('td[data-name="line_selected"]');
        }
        var $row = $td.closest('tr.o_data_row');
        var dataId = $row.data('id') || $row.attr('data-id');
        var record = _.find(this.state.data || [], function (rec) {
            return rec.id === dataId;
        });
        if (!record) {
            return;
        }
        if ($row.hasClass('cpa_budget_section_row') || $row.hasClass('o_is_line_section') ||
                _cpaRecordIsSection(record)) {
            var children = this._cpaSectionChildren(record);
            var allOn = children.length && _.every(children, function (ch) {
                return ch.data && ch.data.line_selected;
            });
            var sectionChecked;
            if ($(ev.target).is('input.cpa_budget_row_check')) {
                sectionChecked = !!$(ev.target).prop('checked');
            } else {
                sectionChecked = !allOn;
                ev.preventDefault();
            }
            this._cpaSetRecordsChecked(children, sectionChecked);
            return;
        }
        var $input = $td.find('input.cpa_budget_row_check');
        if (!$input.length) {
            this._cpaPaintRowCheckbox($row, record);
            $td = $row.find('td[data-name="line_selected"]');
            $input = $td.find('input.cpa_budget_row_check');
        }
        var checked;
        if ($(ev.target).is('input.cpa_budget_row_check')) {
            checked = !!$(ev.target).prop('checked');
            $input.prop('checked', checked);
        } else {
            checked = !$input.prop('checked');
            $input.prop('checked', checked);
            ev.preventDefault();
        }
        this._cpaWriteLineSelected(record, checked);
        this._cpaPaintBudgetCheckboxes();
    },

    _cpaBindSelectAll: function () {
        var self = this;
        var $th = this.$('thead th[data-name="line_selected"]');
        if (!$th.length) {
            return;
        }
        var allTitle = _isInProgressTree(this)
            ? 'Select all tasks'
            : 'Select all visible tasks';
        $th.addClass('cpa_budget_select_all').attr('title', allTitle);
        if (!$th.find('input.cpa_budget_row_check').length) {
            $th.empty().append($('<input/>', {
                type: 'checkbox',
                'class': 'cpa_budget_row_check cpa_budget_check_all',
                title: allTitle,
            }));
        }
        this._cpaPaintBudgetCheckboxes();
        $th.off('click.cpaSelectAll change.cpaSelectAll mousedown.cpaSelectAll')
            .on('mousedown.cpaSelectAll click.cpaSelectAll', function (ev) {
                ev.stopPropagation();
            })
            .on('change.cpaSelectAll', 'input.cpa_budget_row_check', function (ev) {
                ev.stopPropagation();
                self._cpaSetVisibleBudgetChecks(!!$(this).prop('checked'));
            });
    },

    _cpaPaintRowCheckbox: function ($row, record) {
        if (!$row || !$row.length) {
            return;
        }
        var $td = $row.find('td[data-name="line_selected"]');
        if (!$td.length) {
            return;
        }
        if (record && record.data && record.data.display_type) {
            var children = this._cpaSectionChildren(record);
            var selected = 0;
            _.each(children, function (ch) {
                if (ch.data && ch.data.line_selected) {
                    selected += 1;
                }
            });
            var $sectionBox = $td.find('input.cpa_budget_row_check');
            if (!$sectionBox.length) {
                $td.empty().append($('<input/>', {
                    type: 'checkbox',
                    'class': 'cpa_budget_row_check cpa_budget_section_check',
                    title: 'Select all tasks in this group',
                }));
                $sectionBox = $td.find('input.cpa_budget_row_check');
            }
            $sectionBox.prop('checked', !!(children.length && selected === children.length));
            $sectionBox.prop('indeterminate', selected > 0 && selected < children.length);
            $sectionBox.prop('disabled', !children.length);
            return;
        }
        var $box = $td.find('input.cpa_budget_row_check');
        if (!$box.length) {
            $td.empty().append($('<input/>', {
                type: 'checkbox',
                'class': 'cpa_budget_row_check',
            }));
            $box = $td.find('input.cpa_budget_row_check');
        }
        $box.prop('checked', !!(record && record.data && record.data.line_selected));
        $box.prop('disabled', false);
        $box.prop('indeterminate', false);
    },

    _cpaPaintBudgetCheckboxes: function () {
        var self = this;
        _.each(this.state.data || [], function (record) {
            var $row = self.$('.o_data_row[data-id="' + record.id + '"]');
            if (typeof self._getRow === 'function') {
                var $fromGet = self._getRow(record.id);
                if ($fromGet && $fromGet.length) {
                    $row = $fromGet;
                }
            }
            self._cpaPaintRowCheckbox($row, record);
        });
    },

    _cpaWriteLineSelected: function (record, checked) {
        var resId = record.res_id || (record.data && record.data.id);
        if (!resId) {
            record.data.line_selected = checked;
            return;
        }
        record.data.line_selected = checked;
        rpc.query({
            model: this.state.model,
            method: 'write',
            args: [[resId], {line_selected: checked}],
        }).guardedCatch(function () { /* ignore */ });
    },

    _cpaSectionChildren: function (sectionRecord) {
        var records = this.state.data || [];
        var idx = -1;
        var i;
        for (i = 0; i < records.length; i++) {
            if (records[i].id === sectionRecord.id) {
                idx = i;
                break;
            }
        }
        var children = [];
        if (idx < 0) {
            return children;
        }
        for (i = idx + 1; i < records.length; i++) {
            if (_cpaRecordIsSection(records[i])) {
                break;
            }
            children.push(records[i]);
        }
        return children;
    },

    _cpaSetRecordsChecked: function (records, checked) {
        var ids = [];
        _.each(records, function (rec) {
            if (!rec.data || rec.data.display_type) {
                return;
            }
            rec.data.line_selected = checked;
            var resId = rec.res_id || rec.data.id;
            if (resId) {
                ids.push(resId);
            }
        });
        this._cpaPaintBudgetCheckboxes();
        if (!ids.length) {
            return;
        }
        rpc.query({
            model: this.state.model,
            method: 'write',
            args: [ids, {line_selected: checked}],
        }).guardedCatch(function () { /* ignore */ });
    },

    _cpaSetVisibleBudgetChecks: function (checked) {
        var self = this;
        var includeHidden = _isInProgressTree(this);
        var records = [];
        _.each(this.state.data || [], function (rec) {
            if (!rec.data || rec.data.display_type) {
                return;
            }
            if (!includeHidden) {
                var $row = self.$('.o_data_row[data-id="' + rec.id + '"]');
                if (typeof self._getRow === 'function') {
                    var $fromGet = self._getRow(rec.id);
                    if ($fromGet && $fromGet.length) {
                        $row = $fromGet;
                    }
                }
                if (!$row.length || $row.hasClass('o_hidden') || $row.hasClass('cpa_budget_row_hidden')) {
                    return;
                }
            }
            records.push(rec);
        });
        this._cpaSetRecordsChecked(records, checked);
    },

    _cpaBindActivityCountDrill: function () {
        if (!_isInProgressTree(this)) {
            return;
        }
        var self = this;
        this.$el.off('click.cpaActs mousedown.cpaActs')
            .on('mousedown.cpaActs click.cpaActs', 'td[data-name="activity_count"]', function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                if (ev.type === 'mousedown') {
                    return;
                }
                self._cpaOpenTaskActivities(ev);
            });
    },

    _cpaOpenTaskActivities: function (ev) {
        var $td = $(ev.currentTarget).closest('td[data-name="activity_count"]');
        var $row = $td.closest('tr.o_data_row');
        var dataId = $row.data('id') || $row.attr('data-id');
        var record = _.find(this.state.data || [], function (rec) {
            return rec.id === dataId;
        });
        var resId = record && (record.res_id || (record.data && record.data.id));
        if (!resId) {
            return;
        }
        var self = this;
        rpc.query({
            model: 'budget.in.progress.line',
            method: 'action_open_task_activities',
            args: [[resId]],
        }).then(function (action) {
            if (action && action.type) {
                self.trigger_up('do_action', {action: action});
            }
        });
    },
};

if (typeof SectionAndNoteListRenderer.prototype._getRow !== 'function') {
    SectionAndNoteListRenderer.include({
        _getRow: function (recordId) {
            return this.$('.o_data_row[data-id="' + recordId + '"]');
        },
    });
}

function _cpaAfterBudgetTreeRender(renderer) {
    if (!_isBudgetTree(renderer)) {
        return;
    }
    renderer._cpaBindSelectAll();
    renderer._cpaBindActivityCountDrill();
    _.defer(function () {
        if (renderer.$el && renderer.$el.length) {
            renderer._cpaBindSelectAll();
            renderer._cpaBindActivityCountDrill();
        }
    });
}

ListRenderer.include(_.extend({}, BudgetCheckboxMixin, {
    _render: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            _cpaAfterBudgetTreeRender(self);
        });
    },
}));

SectionAndNoteListRenderer.include(_.extend({}, BudgetCheckboxMixin, {
    _render: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            _cpaAfterBudgetTreeRender(self);
        });
    },
}));

});

