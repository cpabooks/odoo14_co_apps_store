odoo.define('co_erp_tally.erp_services.budget_cell_notes', function (require) {
"use strict";

/**
 * Excel-style cell comments on budget month amount cells.
 * - Red corner when a note exists
 * - Hover title shows the note
 * - Right-click cell (or click corner) → edit dialog
 * - On amount entry: default note = Description | Partner | Amount (if empty)
 * - Do not open FormViewDialog on cell/row click
 */
var SectionAndNoteListRenderer = require('account.section_and_note_backend');
var FieldFloat = require('web.basic_fields').FieldFloat;
var Dialog = require('web.Dialog');
var core = require('web.core');
var fieldUtils = require('web.field_utils');
var rpc = require('web.rpc');

var _t = core._t;
var MONTH_CELL_RE = /_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/;
var MONTH_AMOUNT_RE = /^(actual_|budget_|payment_)[a-z]+_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/;

function _isBudgetTree(renderer) {
    var cls = (renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class) || '';
    if (cls.indexOf('cpa_budget_tree') !== -1) {
        return true;
    }
    if (renderer.$el && (
            renderer.$el.hasClass('cpa_budget_tree') ||
            renderer.$el.closest('.cpa_budget_tree').length)) {
        return true;
    }
    return false;
}

function _parseNotes(raw) {
    if (!raw) {
        return {};
    }
    if (typeof raw === 'object') {
        return raw;
    }
    try {
        var parsed = JSON.parse(raw);
        return parsed && typeof parsed === 'object' ? parsed : {};
    } catch (e) {
        return {};
    }
}

function _stringifyNotes(map) {
    var clean = {};
    _.each(map || {}, function (val, key) {
        var text = (val || '').toString().trim();
        if (text) {
            clean[key] = text;
        }
    });
    return _.isEmpty(clean) ? false : JSON.stringify(clean);
}

function _partnerLabel(record) {
    if (!record || !record.data) {
        return '';
    }
    if (record.data.partner_display) {
        return (record.data.partner_display || '').toString().trim();
    }
    var partner = record.data.partner_id;
    if (!partner) {
        return '';
    }
    if (Array.isArray(partner)) {
        return (partner[1] || '').toString().trim();
    }
    if (partner.data) {
        return (partner.data.display_name || '').toString().trim();
    }
    return '';
}

function _formatAmountNote(amount) {
    if (amount === false || amount === null || amount === undefined || amount === '') {
        return '';
    }
    try {
        return fieldUtils.format.float(amount, {type: 'float'}, {digits: [69, 0]});
    } catch (e) {
        return String(amount);
    }
}

function _defaultCellNote(record, amount) {
    var desc = ((record.data.name || record.data.line_name || '') + '').trim();
    var partner = _partnerLabel(record);
    var amt = _formatAmountNote(amount);
    var parts = [];
    if (desc) {
        parts.push(desc);
    }
    if (partner) {
        parts.push(partner);
    }
    if (amt !== '') {
        parts.push(amt);
    }
    return parts.join(' | ');
}

SectionAndNoteListRenderer.include({
    events: _.extend({}, SectionAndNoteListRenderer.prototype.events || {}, {
        'contextmenu td.cpa_budget_month_cell': '_onBudgetCellNoteContextMenu',
        'click .cpa_budget_cell_note_corner': '_onBudgetCellNoteCornerClick',
    }),

    /**
     * Readonly budget trees: click data line → open L4 CPT Cont. Regi.
     * Edit mode: do not open dialog (inline edit stays).
     * Never open the Income Line form dialog.
     *
     * @override
     */
    _onRowClicked: function (event) {
        if (!_isBudgetTree(this)) {
            return this._super.apply(this, arguments);
        }
        var $row = $(event.currentTarget);
        if ($row.hasClass('cpa_budget_section_row') || $row.hasClass('o_is_line_section')) {
            return;
        }
        // Edit mode: keep inline editing; do not navigate away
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
            return;
        }
        var recordId = $row.data('id');
        var record = recordId && this._getRecord ? this._getRecord(recordId) : null;
        if (!record && this.state && this.state.data) {
            record = _.find(this.state.data, function (r) {
                return r.id === recordId || (r.res_id && String(r.res_id) === String(recordId));
            });
        }
        if (!record || !record.data || record.data.display_type) {
            return;
        }
        var lineId = record.res_id || (record.data && record.data.id);
        if (!lineId) {
            return;
        }
        event.preventDefault();
        event.stopPropagation();
        var self = this;
        var modelName = (this.state && this.state.model) || '';
        if (modelName.indexOf('income.mis.budget') === -1) {
            var task = record.data.task_id;
            var taskId = false;
            if (Array.isArray(task)) {
                taskId = task[0];
            } else if (task && typeof task === 'object') {
                taskId = task.res_id || task.data && task.data.id || task.id;
            } else if (typeof task === 'number') {
                taskId = task;
            }
            if (!taskId) {
                return;
            }
            this.do_action({
                type: 'ir.actions.act_window',
                res_model: 'project.task',
                res_id: taskId,
                views: [[false, 'form']],
                target: 'current',
                name: _t('Task'),
            });
            return;
        }
        rpc.query({
            model: modelName,
            method: 'action_open_cpt_register',
            args: [[lineId]],
        }).then(function (action) {
            if (action) {
                self.do_action(action);
            }
        });
    },

    /**
     * @override
     */
    _renderBodyCell: function (record, node, index, options) {
        var $cell = this._super.apply(this, arguments);
        if (!_isBudgetTree(this) || !node || !node.attrs) {
            return $cell;
        }
        var fname = node.attrs.name;
        if (!MONTH_CELL_RE.test(fname || '')) {
            return $cell;
        }
        if (record.data && record.data.display_type === 'line_section') {
            return $cell;
        }

        $cell.addClass('cpa_budget_month_cell');
        $cell.attr('data-cpa-note-field', fname);

        // Unset amounts must stay visually blank (False/null), not "0"
        var rawAmt = record.data ? record.data[fname] : null;
        if (rawAmt === false || rawAmt === null || rawAmt === undefined || rawAmt === '') {
            $cell.find('.o_field_widget').empty();
            // Keep structure; clear leftover formatted zero text nodes
            $cell.contents().filter(function () {
                return this.nodeType === 3 && !/\S/.test(this.nodeValue || '');
            }).remove();
            var textOnly = $cell.clone().children().remove().end().text().trim();
            if (textOnly === '0' || textOnly === '0.0' || textOnly === '') {
                $cell.contents().filter(function () {
                    return this.nodeType === 3;
                }).remove();
            }
        }

        var notes = _parseNotes(record.data && record.data.month_cell_notes);
        var note = (notes[fname] || '').toString().trim();
        $cell.find('.cpa_budget_cell_note_corner').remove();
        if (note) {
            $cell.addClass('cpa_budget_cell_has_note');
            $cell.attr('title', note);
            $cell.append($('<span/>', {
                'class': 'cpa_budget_cell_note_corner',
                'title': _t('Cell note — click to edit'),
            }));
        } else {
            $cell.removeClass('cpa_budget_cell_has_note');
            $cell.attr('title', _t('Right-click to add a note'));
        }
        return $cell;
    },

    /**
     * @private
     */
    _onBudgetCellNoteContextMenu: function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        var $td = $(ev.currentTarget);
        this._openBudgetCellNoteDialog($td);
    },

    /**
     * @private
     */
    _onBudgetCellNoteCornerClick: function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        var $td = $(ev.currentTarget).closest('td.cpa_budget_month_cell');
        this._openBudgetCellNoteDialog($td);
    },

    /**
     * @private
     * @param {jQuery} $td
     */
    _openBudgetCellNoteDialog: function ($td) {
        if (!$td || !$td.length) {
            return;
        }
        var recordID = $td.closest('tr').data('id');
        var fname = $td.attr('data-cpa-note-field') || $td.attr('data-name');
        if (!recordID || !fname || !MONTH_CELL_RE.test(fname)) {
            return;
        }
        var record = this._getRecord(recordID);
        if (!record || !record.data) {
            return;
        }
        if (record.data.display_type === 'line_section') {
            return;
        }

        var self = this;
        var notes = _parseNotes(record.data.month_cell_notes);
        var current = (notes[fname] || '').toString();
        if (!current) {
            current = _defaultCellNote(record, record.data[fname]);
        }
        var $textarea = $('<textarea/>', {
            'class': 'o_input cpa_budget_cell_note_input',
            rows: 5,
            placeholder: _t('Description | Partner | Amount'),
        }).val(current);

        var monthLabel = (fname.split('_').pop() || '').toUpperCase();
        var rowLabel = (record.data.name || record.data.line_name || '').toString().trim();
        var title = rowLabel
            ? (_t('Note') + ' — ' + rowLabel + ' / ' + monthLabel)
            : (_t('Note') + ' — ' + monthLabel);

        var dialog = new Dialog(this, {
            title: title,
            size: 'medium',
            $content: $('<div class="cpa_budget_cell_note_dialog"/>').append($textarea),
            buttons: [
                {
                    text: _t('Save'),
                    classes: 'btn-primary',
                    click: function () {
                        var text = ($textarea.val() || '').toString().trim();
                        if (text) {
                            notes[fname] = text;
                        } else {
                            delete notes[fname];
                        }
                        self._setBudgetCellNotes(recordID, notes);
                        dialog.close();
                    },
                },
                {
                    text: _t('Clear'),
                    classes: 'btn-secondary',
                    click: function () {
                        delete notes[fname];
                        self._setBudgetCellNotes(recordID, notes);
                        dialog.close();
                    },
                },
                {
                    text: _t('Cancel'),
                    close: true,
                },
            ],
        });
        dialog.open();
        dialog.opened().then(function () {
            $textarea.focus();
        });
    },

    /**
     * Auto-fill note when a month amount is set and note is still empty.
     *
     * @param {string} recordID
     * @param {string} fname
     * @param {number|boolean} amount
     */
    _maybeAutoBudgetCellNote: function (recordID, fname, amount) {
        if (!MONTH_AMOUNT_RE.test(fname || '')) {
            return;
        }
        if (amount === false || amount === null || amount === undefined || amount === '') {
            return;
        }
        var record = this._getRecord(recordID);
        if (!record || !record.data || record.data.display_type === 'line_section') {
            return;
        }
        var notes = _parseNotes(record.data.month_cell_notes);
        if ((notes[fname] || '').toString().trim()) {
            return;
        }
        var note = _defaultCellNote(record, amount);
        if (!note) {
            return;
        }
        notes[fname] = note;
        this._setBudgetCellNotes(recordID, notes);
    },

    /**
     * @private
     * @param {string} recordID
     * @param {Object} notesMap
     */
    _setBudgetCellNotes: function (recordID, notesMap) {
        var self = this;
        var value = _stringifyNotes(notesMap);
        this.trigger_up('field_changed', {
            dataPointID: recordID,
            changes: {month_cell_notes: value},
            onSuccess: function () {
                self._refreshBudgetCellNoteMarkers(recordID);
            },
        });
        this._refreshBudgetCellNoteMarkers(recordID, notesMap);
    },

    /**
     * @private
     * @param {string} recordID
     * @param {Object} [notesMap]
     */
    _refreshBudgetCellNoteMarkers: function (recordID, notesMap) {
        var record = this._getRecord(recordID);
        var notes = notesMap || _parseNotes(record && record.data && record.data.month_cell_notes);
        var $row = this._getRow(recordID);
        if (!$row || !$row.length) {
            return;
        }
        $row.find('td.cpa_budget_month_cell').each(function () {
            var $td = $(this);
            var fname = $td.attr('data-cpa-note-field') || $td.attr('data-name');
            var note = (notes[fname] || '').toString().trim();
            $td.find('.cpa_budget_cell_note_corner').remove();
            if (note) {
                $td.addClass('cpa_budget_cell_has_note');
                $td.attr('title', note);
                $td.append($('<span/>', {
                    'class': 'cpa_budget_cell_note_corner',
                    'title': _t('Cell note — click to edit'),
                }));
            } else {
                $td.removeClass('cpa_budget_cell_has_note');
                $td.attr('title', _t('Right-click to add a note'));
            }
        });
    },
});

FieldFloat.include({
    /**
     * After committing a budget month amount, seed the Excel-style note.
     *
     * @override
     */
    _setValue: function (value, options) {
        var self = this;
        var result = this._super.apply(this, arguments);
        if (!MONTH_AMOUNT_RE.test(this.name || '')) {
            return result;
        }
        if (!(this.$el && this.$el.closest('.cpa_budget_tree').length)) {
            return result;
        }
        var applyNote = function () {
            var renderer = self.getParent && self.getParent();
            // Walk up to list renderer
            var guard = 0;
            while (renderer && guard < 12) {
                if (renderer._maybeAutoBudgetCellNote) {
                    renderer._maybeAutoBudgetCellNote(
                        self.dataPointID || (self.record && self.record.id),
                        self.name,
                        self.value
                    );
                    break;
                }
                renderer = renderer.getParent && renderer.getParent();
                guard += 1;
            }
        };
        if (result && typeof result.then === 'function') {
            return result.then(function () {
                applyNote();
            });
        }
        applyNote();
        return result;
    },
});

/**
 * x2many "Open" uses FormViewDialog (ignores get_formview_action).
 * Redirect Income Line / Forecast Line dialog → L4 CPT Cont. Regi (AMC).
 */
var view_dialogs = require('web.view_dialogs');
view_dialogs.FormViewDialog.include({
    open: function () {
        var self = this;
        var cptOpenModels = {
            'income.mis.budget.line': true,
            'erp.forecast.line': true,
        };
        if (cptOpenModels[this.res_model] && this.res_id) {
            return rpc.query({
                model: this.res_model,
                method: 'action_open_cpt_register',
                args: [[this.res_id]],
            }).then(function (action) {
                if (action) {
                    self.trigger_up('do_action', {action: action});
                }
                return self;
            }).guardedCatch(function () {
                // If CPT open fails, do not fall back to Income Line form
                return self;
            });
        }
        return this._super.apply(this, arguments);
    },
});

});

