odoo.define('co_erp_tally.erp_services.budget_section_movable', function (require) {
"use strict";

/**
 * Budget trees:
 * - Skip section_and_note colspan/hide so month totals stay aligned & visible
 * - Show Lines toggle (default = clubbed sections only)
 * - Partner / Description single-line ellipsis via CSS + title
 */
var SectionAndNoteListRenderer = require('account.section_and_note_backend');
var ListRenderer = require('web.ListRenderer');
var FormRenderer = require('web.FormRenderer');
var rpc = require('web.rpc');

// Global paint-generation counter: every major DOM-mutation batch bumps this.
// Deferred callbacks skip work if the generation changed (another batch started).
var _cpaBudgetPaintGen = 0;
// Global flag: true while a budget paint batch is running DOM mutations.
// _render callbacks skip their post-render DOM work when this is set,
// breaking the MutationObserver → re-render → paint → MutationObserver loop.
var _cpaBudgetPainting = false;

var AMOUNT_RE = /_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|ytd|total)$/;

function _readBudgetFlags(renderer) {
    var form = _cpaBudgetFindMisForm(renderer);
    var page = '';
    if (renderer && renderer.$el && renderer.$el.length) {
        var $pane = renderer.$el.closest('.tab-pane');
        page = ($pane.attr('data-cpa-page') || $pane.attr('name') || '').toString();
    }
    if (_isInProgressTree(renderer)) {
        page = 'budget_in_progress';
    } else if (!page && _isCustomersTree(renderer)) {
        page = 'budget_customers';
    }
    if (form && form._cpaGetPageUi) {
        var ui = form._cpaGetPageUi(page || 'budget_income');
        if (_isInProgressTree(renderer)) {
            ui = _.extend({}, ui, {
                fold: false,
                show_lines: true,
                group_by: 'scope',
            });
        }
        var formData = form.state && form.state.data;
        return {
            sections: true,
            lines: !ui.fold,
            fold: !!ui.fold,
            monthSpan: parseInt(ui.month_span || '3', 10) || 3,
            hideZero: !!ui.hide_zero,
            colWidths: _cpaBudgetParseWidths(formData && formData.budget_tree_col_widths),
            periodFrom: formData && formData.budget_period_from,
            periodTo: formData && formData.budget_period_to,
        };
    }
    var parent = renderer;
    var guard = 0;
    while (parent && guard < 40) {
        var data = null;
        if (parent.state && parent.state.model === 'mis.budget' && parent.state.data) {
            data = parent.state.data;
        } else if (parent.record && parent.record.model === 'mis.budget' && parent.record.data) {
            data = parent.record.data;
        } else if (parent.record && parent.record.data &&
                (parent.record.fields && parent.record.fields.show_budget_detail_lines)) {
            data = parent.record.data;
        }
        if (data) {
            var folded = data.budget_fold;
            if (folded === undefined || folded === null) {
                folded = !data.show_budget_detail_lines;
            }
            return {
                sections: data.show_budget_sections !== false,
                lines: !folded,
                fold: !!folded,
                monthSpan: parseInt(data.budget_month_span || '3', 10) || 3,
                hideZero: !!data.budget_hide_past,
                colWidths: _cpaBudgetParseWidths(data.budget_tree_col_widths),
                periodFrom: data.budget_period_from,
                periodTo: data.budget_period_to,
            };
        }
        parent = parent.getParent && parent.getParent();
        guard += 1;
    }
    return {sections: true, lines: true, fold: false, monthSpan: 3, hideZero: false, colWidths: {}, periodFrom: false, periodTo: false};
}

function _rowIsSection(record) {
    return !!(record && record.data && record.data.display_type === 'line_section');
}

function _rowIsNestedClient(record) {
    return !!(record && record.data && record.data.is_nested_client_section);
}

function _cpaRowIsNestedClientDom($row) {
    return $row.hasClass('cpa_budget_nested_client_section');
}

function _cpaRecordLocalId(record) {
    if (!record) {
        return '';
    }
    return String(record.id || (record.data && record.data.id) || '');
}

/**
 * Map each data-line localId → parent section localId (last section above it).
 */
function _cpaBuildSectionParentMap(records) {
    var map = {};
    var currentFreq = null;
    var currentClient = null;
    _.each(records || [], function (rec) {
        var lid = _cpaRecordLocalId(rec);
        if (!lid) {
            return;
        }
        if (_rowIsSection(rec)) {
            if (_rowIsNestedClient(rec)) {
                currentClient = lid;
                map[lid] = currentFreq;
            } else {
                currentFreq = lid;
                currentClient = null;
                map[lid] = null;
            }
        } else {
            map[lid] = currentClient || currentFreq;
        }
    });
    return map;
}

function _cpaRowIsSectionDom($row) {
    return $row.hasClass('cpa_budget_section_row') ||
        $row.hasClass('o_is_line_section') ||
        $row.hasClass('o_line_section');
}

function _cpaToggleSectionChildRows($section, open) {
    var walkNested = !_cpaRowIsNestedClientDom($section);
    var $next = $section.next();
    while ($next.length) {
        if (_cpaRowIsSectionDom($next)) {
            if (walkNested && _cpaRowIsNestedClientDom($next)) {
                $next.removeClass('o_hidden cpa_budget_row_hidden');
                $next.css('display', '');
                $next.show();
                $next.toggleClass('cpa_budget_section_expanded', !!open);
                $next.toggleClass('cpa_budget_section_collapsed', !open);
                $next = $next.next();
                continue;
            }
            break;
        }
        if ($next.hasClass('o_data_row')) {
            if (open) {
                $next.removeClass(
                    'o_hidden cpa_budget_row_hidden cpa_budget_amc_filter_hidden'
                );
                if ($next.hasClass('cpa_budget_zero_hidden') ||
                        $next.hasClass('cpa_budget_keyword_hidden')) {
                    $next.hide();
                } else {
                    $next.css('display', '');
                    $next.show();
                }
            } else {
                $next.addClass('cpa_budget_row_hidden');
                $next.hide();
            }
        }
        $next = $next.next();
    }
    $section.toggleClass('cpa_budget_section_expanded', !!open);
    $section.toggleClass('cpa_budget_section_collapsed', !open);
    $section.attr('title', open ? 'Click to collapse section' : 'Click to expand / drill down');
}

function _cpaSetNestedExpandedUnder(renderer, $freqRow, open) {
    var $next = $freqRow.next();
    renderer._cpaExpandedSections = renderer._cpaExpandedSections || {};
    while ($next.length) {
        if (_cpaRowIsSectionDom($next) && !_cpaRowIsNestedClientDom($next)) {
            break;
        }
        if (_cpaRowIsNestedClientDom($next)) {
            var nid = String($next.data('id') || $next.attr('data-id') || '');
            if (nid) {
                if (open) {
                    renderer._cpaExpandedSections[nid] = true;
                } else {
                    delete renderer._cpaExpandedSections[nid];
                }
            }
        }
        $next = $next.next();
    }
}

function _cpaFoldExpandedParent(renderer, record) {
    var flags = _readBudgetFlags(renderer);
    if (!flags.fold) {
        return false;
    }
    var parentMap = renderer._cpaSectionParentMap ||
        _cpaBuildSectionParentMap(renderer.state && renderer.state.data);
    renderer._cpaSectionParentMap = parentMap;
    var parentId = parentMap[_cpaRecordLocalId(record)];
    return !!(parentId && renderer._cpaExpandedSections && renderer._cpaExpandedSections[parentId]);
}

var BUDGET_LINE_MODELS = {
    'income.mis.budget.line': 1,
    'expense.mis.budget.line': 1,
    'budget.in.progress.line': 1,
    'forecast.line.income': 1,
    'forecast.line.expense': 1,
};

function _isBudgetTree(renderer) {
    var m = renderer && renderer.state && renderer.state.model;
    if (m && BUDGET_LINE_MODELS[m]) {
        return true;
    }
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

function _normalizeMonthKey(raw) {
    var s = (raw || '').toString().toLowerCase().trim();
    if (_.contains(CPA_MONTH_KEYS, s)) {
        return s;
    }
    var three = s.substring(0, 3);
    if (_.contains(CPA_MONTH_KEYS, three)) {
        return three;
    }
    return 'jan';
}

function _recordHasDisplayedCy(record, startKey, span, vis) {
    var data = (record && record.data) || {};
    var keys = _displayedCyMonthKeys(startKey, span, vis);
    var keySet = {};
    var i;
    var fname;
    var monthRe = /_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/;
    var foundMonthField = false;
    for (i = 0; i < keys.length; i++) {
        keySet[keys[i]] = true;
    }
    for (fname in data) {
        if (!Object.prototype.hasOwnProperty.call(data, fname)) {
            continue;
        }
        var m = fname.match(monthRe);
        if (!m || !keySet[m[1]]) {
            continue;
        }
        foundMonthField = true;
        if (Math.abs(parseFloat(data[fname]) || 0) > 0.0001) {
            return true;
        }
    }
    // No month fields on this record → do not treat as a zero line
    return !foundMonthField;
}

function _displayedCyMonthKeys(startKey, span, vis) {
    var out = [];
    if (vis) {
        _.each(CPA_MONTH_KEYS, function (m) {
            if (vis[m]) {
                out.push(m);
            }
        });
        return out;
    }
    var visSpan = _budgetMonthVisibility(startKey, parseInt(span, 10) || 3);
    _.each(CPA_MONTH_KEYS, function (m) {
        if (visSpan[m]) {
            out.push(m);
        }
    });
    return out;
}

function _treeIsBudgetCyZeroFilter($tree) {
    if (!$tree || !$tree.length) {
        return false;
    }
    if ($tree.hasClass('cpa_budget_tree_dues') ||
            $tree.hasClass('cpa_budget_tree_in_progress') ||
            $tree.hasClass('cpa_budget_tree_customers') ||
            $tree.closest('.cpa_budget_tree_dues, .cpa_budget_dues_page, ' +
                '.cpa_budget_tree_in_progress, .cpa_budget_in_progress_page, ' +
                '.cpa_budget_tree_customers, .cpa_budget_customers_page').length) {
        return false;
    }
    return $tree.hasClass('cpa_budget_tree') ||
        $tree.closest('.cpa_budget_tree').length > 0;
}

function _isBudgetCyHidePastTree($tree) {
    return _treeIsBudgetCyZeroFilter($tree);
}

function _isAmcTree(renderer) {
    var cls = (renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class) || '';
    if (cls.indexOf('cpa_budget_tree_amc') !== -1) {
        return true;
    }
    if (renderer.$el && (
            renderer.$el.hasClass('cpa_budget_tree_amc') ||
            renderer.$el.closest('.cpa_budget_tree_amc, .cpa_budget_amc_page').length)) {
        return true;
    }
    return false;
}

function _isDuesTree(renderer) {
    var cls = (renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class) || '';
    if (cls.indexOf('cpa_budget_tree_dues') !== -1) {
        return true;
    }
    if (renderer.$el && (
            renderer.$el.hasClass('cpa_budget_tree_dues') ||
            renderer.$el.closest('.cpa_budget_tree_dues').length)) {
        return true;
    }
    return false;
}

function _isCustomersTree(renderer) {
    var cls = (renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class) || '';
    if (cls.indexOf('cpa_budget_tree_customers') !== -1) {
        return true;
    }
    if (renderer.$el && (
            renderer.$el.hasClass('cpa_budget_tree_customers') ||
            renderer.$el.closest('.cpa_budget_tree_customers').length)) {
        return true;
    }
    return false;
}

function _cpaFindCellByField($row, renderer, fname) {
    if (!$row || !$row.length || !fname) {
        return $();
    }
    var $td = $row.find('td[data-name="' + fname + '"]');
    if ($td.length) {
        return $td.first();
    }
    var idx = -1;
    _.each(renderer && renderer.columns || [], function (col, i) {
        if ((col.attrs && col.attrs.name) === fname) {
            idx = i;
        }
    });
    if (idx >= 0) {
        return $row.children('td').eq(idx);
    }
    return $();
}

function _cpaSectionRecordFromRow(renderer, $row) {
    var sectionId = String($row.data('id') || $row.attr('data-id') || '');
    var rec = null;
    if (renderer.state && renderer.state.data) {
        if (sectionId) {
            rec = _.find(renderer.state.data, function (r) {
                return String(r.id) === sectionId;
            });
        }
        if (!rec) {
            var $rows = renderer.$('tbody tr.o_data_row');
            var idx = $rows.index($row);
            if (idx >= 0 && renderer.state.data[idx]) {
                rec = renderer.state.data[idx];
            }
        }
    }
    return {
        record: rec,
        sectionId: rec ? _cpaRecordLocalId(rec) : sectionId,
    };
}

function _cpaToggleBudgetSectionExpand(renderer, $row, forceOpen) {
    if (!renderer || !$row || !$row.length) {
        return;
    }
    if (!renderer._cpaExpandedSections || _.isEmpty(renderer._cpaExpandedSections)) {
        renderer._cpaExpandedSections = _cpaLoadExpandedSections(renderer);
    }
    var info = _cpaSectionRecordFromRow(renderer, $row);
    var sectionId = info.sectionId;
    renderer._cpaExpandedSections = renderer._cpaExpandedSections || {};
    var opening = forceOpen;
    if (opening === undefined || opening === null) {
        opening = sectionId ? !renderer._cpaExpandedSections[sectionId]
            : !$row.hasClass('cpa_budget_section_expanded');
    }
    if (sectionId) {
        if (opening) {
            renderer._cpaExpandedSections[sectionId] = true;
        } else {
            delete renderer._cpaExpandedSections[sectionId];
        }
    }
    if (!$row.hasClass('cpa_budget_nested_client_section')) {
        _cpaSetNestedExpandedUnder(renderer, $row, opening);
    }
    if (renderer._cpaBudgetRefreshRowVisibility) {
        renderer._cpaBudgetRefreshRowVisibility();
    }
    _cpaToggleSectionChildRows($row, opening);
    _cpaSaveExpandedSections(renderer);
    var form = _cpaBudgetFindMisForm(renderer);
    if (form && form._cpaSyncHeaderButtonsToPage) {
        form._cpaSyncHeaderButtonsToPage();
    }
    return opening;
}

function _cpaExpandAllBudgetSections(renderer) {
    if (!renderer || !renderer.state || !renderer.state.data) {
        return;
    }
    renderer._cpaExpandedSections = {};
    _.each(renderer.state.data, function (rec) {
        if (_rowIsSection(rec)) {
            renderer._cpaExpandedSections[_cpaRecordLocalId(rec)] = true;
        }
    });
    if (renderer._cpaBudgetRefreshRowVisibility) {
        renderer._cpaBudgetRefreshRowVisibility();
    }
    renderer.$('tbody tr.cpa_budget_section_row, tbody tr.o_is_line_section, tbody tr.o_line_section')
        .each(function () {
            _cpaToggleSectionChildRows($(this), true);
        });
    _cpaSaveExpandedSections(renderer);
}

function _cpaFindSectionTitleHost($row, renderer) {
    var names;
    if (_isInProgressTree(renderer) || _isDuesTree(renderer)) {
        names = ['task_id', 'scope_name'];
    } else if (_isCustomersTree(renderer)) {
        names = ['actual_cy_partner'];
    } else {
        names = [
            'ledger_name_display',
            'actual_cy_account',
            'actual_ly_account_id',
            'payment_cyp_account',
            'actual_cy_partner',
            'task_id',
            'scope_name',
        ];
    }
    var i;
    var $cell;
    for (i = 0; i < names.length; i++) {
        $cell = _cpaFindCellByField($row, renderer, names[i]);
        if ($cell.length) {
            return $cell;
        }
    }
    return $();
}

function _cpaForceShowBudgetSectionCells($row) {
    if (!$row || !$row.length) {
        return;
    }
    $row.addClass('o_is_line_section cpa_budget_section_row');
    $row.find('td.o_hidden, td.o_invisible_modifier').not('.cpa_budget_month_col_hidden').each(function () {
        var $td = $(this);
        var name = $td.attr('data-name') || '';
        if (name === 'name' || $td.hasClass('cpa_budget_section_meta_empty')) {
            return;
        }
        $td.removeClass('o_hidden d-none o_invisible_modifier');
        this.style.setProperty('display', 'table-cell', 'important');
        this.style.setProperty('visibility', 'visible', 'important');
        this.style.setProperty('opacity', '1', 'important');
    });
}

function _cpaPaintSectionTitle($cell, title) {
    if (!$cell || !$cell.length) {
        return;
    }
    $cell.removeClass('o_invisible_modifier o_hidden d-none cpa_budget_section_meta_empty')
        .css({display: '', visibility: 'visible', opacity: 1, fontWeight: '700'});
    if ($cell[0]) {
        $cell[0].style.setProperty('display', 'table-cell', 'important');
        $cell[0].style.setProperty('visibility', 'visible', 'important');
        $cell[0].style.setProperty('opacity', '1', 'important');
        $cell[0].style.setProperty('color', '#e8f5e9', 'important');
        $cell[0].style.setProperty('font-size', 'inherit', 'important');
    }
    $cell.empty();
    $cell.append($('<span/>', {
        'class': 'cpa_budget_section_title_text',
        text: title,
        title: title,
    }));
    $cell.addClass('cpa_budget_section_title_cell');
    $cell.attr('title', title);
}

var CPA_MONTH_KEYS = [
    'jan', 'feb', 'mar', 'apr', 'may', 'jun',
    'jul', 'aug', 'sep', 'oct', 'nov', 'dec',
];

function _cpaFormatBudgetAmt(value) {
    var n = Math.round(parseFloat(value) || 0);
    if (!n) {
        return '';
    }
    return n.toLocaleString('en-US');
}

function _cpaCellDisplayText($td) {
    if (!$td || !$td.length) {
        return '';
    }
    var $widget = $td.find('.o_field_widget, .o_field_float, .o_list_number').first();
    if ($widget.length) {
        return ($widget.text() || '').replace(/\s+/g, '').trim();
    }
    return ($td.text() || '').replace(/\s+/g, '').trim();
}

function _cpaSetAmountCell($td, value) {
    if (!$td || !$td.length) {
        return;
    }
    var text = _cpaFormatBudgetAmt(value);
    var normalized = text.replace(/\s+/g, '').trim();
    if (_cpaCellDisplayText($td) === normalized) {
        return;
    }
    var keepHidden = $td.hasClass('cpa_budget_month_col_hidden');
    if (!keepHidden) {
        $td.removeClass('cpa_budget_section_meta_empty o_invisible_modifier o_hidden d-none')
            .css({display: '', visibility: 'visible', opacity: 1, color: '', fontSize: '', textAlign: 'right'});
    }
    var $widget = $td.find('.o_field_widget, .o_field_float, .o_list_number').first();
    if ($widget.length) {
        $widget.text(text);
        $widget.css({background: 'transparent', color: '', visibility: 'visible'});
    } else if (!keepHidden) {
        $td.text(text);
    } else {
        $td.find('span').first().text(text);
    }
}

function _cpaPaintDuesMonthHeader(renderer) {
    if (!_isDuesTree(renderer)) {
        return;
    }
    var label = '';
    var form = _cpaBudgetFindMisForm(renderer);
    if (form && form.state && form.state.data && form.state.data.dues_month_label) {
        label = form.state.data.dues_month_label;
    }
    if (!label) {
        var months = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN',
            'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
        label = months[new Date().getMonth()] || 'AUG';
    }
    renderer.$('thead th[data-name="dues_month_amount"]')
        .text(label)
        .attr('title', label);
}

function _cpaDetectAmountPrefix(renderer) {
    var names = [];
    _.each(renderer.columns || [], function (col) {
        var n = (col.attrs && col.attrs.name) || col.name || '';
        if (n) {
            names.push(n);
        }
    });
    var prefixes = ['actual_cy', 'actual_ly', 'payment_cyp', 'budget_ly', 'budget_cy'];
    var i;
    var p;
    for (i = 0; i < prefixes.length; i++) {
        p = prefixes[i];
        if (_.some(names, function (n) {
            return n.indexOf(p + '_') === 0;
        })) {
            return p;
        }
    }
    return 'budget_cy';
}

function _cpaPaintSectionAmounts(renderer) {
    if (!_isBudgetTree(renderer) || !renderer.state || !renderer.state.data) {
        return;
    }
    var prefix = _cpaDetectAmountPrefix(renderer);
    var records = renderer.state.data;
    var i = 0;
    while (i < records.length) {
        var rec = records[i];
        if (!_rowIsSection(rec)) {
            i += 1;
            continue;
        }
        var sums = {};
        var total = 0;
        var ytdSum = 0;
        var paidSum = 0;
        var monthAmt = 0;
        var actSum = 0;
        var contSum = 0;
        _.each(CPA_MONTH_KEYS, function (m) {
            sums[m] = 0;
        });
        var j = i + 1;
        var nestedSec = _rowIsNestedClient(rec);
        while (j < records.length) {
            if (_rowIsSection(records[j])) {
                if (nestedSec || !_rowIsNestedClient(records[j])) {
                    break;
                }
                j += 1;
                continue;
            }
            var child = (records[j] && records[j].data) || {};
            var lineTotal = parseFloat(child[prefix + '_total']);
            if (!lineTotal) {
                lineTotal = 0;
                _.each(CPA_MONTH_KEYS, function (m) {
                    var v = parseFloat(child[prefix + '_' + m]) || 0;
                    sums[m] += v;
                    lineTotal += v;
                });
            } else {
                _.each(CPA_MONTH_KEYS, function (m) {
                    sums[m] += parseFloat(child[prefix + '_' + m]) || 0;
                });
            }
            total += lineTotal;
            ytdSum += parseFloat(child[prefix + '_ytd']) || 0;
            paidSum += parseFloat(child.dues_paid) || 0;
            monthAmt += parseFloat(child.dues_month_amount) || 0;
            actSum += parseInt(child.activity_count, 10) || 0;
            contSum += parseFloat(child.task_contract_amount) || 0;
            j += 1;
        }
        if (rec.data) {
            _.each(CPA_MONTH_KEYS, function (m) {
                if (!sums[m]) {
                    sums[m] = parseFloat(rec.data[prefix + '_' + m]) || 0;
                }
            });
            if (!contSum) {
                contSum = parseFloat(rec.data.task_contract_amount) || 0;
            }
            if (!total) {
                total = parseFloat(rec.data[prefix + '_total']) || 0;
            }
            if (!ytdSum) {
                ytdSum = parseFloat(rec.data[prefix + '_ytd']) || 0;
            }
        }
        var $row = renderer._getRow(rec.id);
        if ($row && $row.length) {
            _cpaForceShowBudgetSectionCells($row);
            _.each(CPA_MONTH_KEYS, function (m) {
                _cpaSetAmountCell(_cpaFindCellByField($row, renderer, prefix + '_' + m), sums[m]);
            });
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, prefix + '_total'), total);
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, prefix + '_ytd'), ytdSum);
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, 'task_contract_amount'), contSum);
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, 'dues_paid'), paidSum);
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, 'dues_month_amount'), monthAmt);
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, 'dues_balance'), monthAmt - paidSum);
            _cpaSetAmountCell(_cpaFindCellByField($row, renderer, 'activity_count'), actSum);
        }
        i = nestedSec ? j : (i + 1);
    }
}

function _cpaSetRowZeroHidden($row, hide) {
    $row.toggleClass('cpa_budget_zero_hidden', !!hide);
    $row.data('cpaZeroMatch', !hide);
    if (hide) {
        $row.hide();
        return;
    }
    if (!$row.hasClass('cpa_budget_row_hidden') && !$row.hasClass('cpa_budget_keyword_hidden')) {
        $row.css('display', '');
        $row.show();
    }
}

function _cpaApplyHideZeroFromRecords(renderer) {
    if (!_isBudgetTree(renderer) || _isDuesTree(renderer)) {
        return;
    }
    var flags = _readBudgetFlags(renderer);
    var form = _cpaBudgetFindMisForm(renderer);
    var data = form && form.state && form.state.data;
    var hideZero = !!(flags.hideZero || (data && data.budget_hide_past));
    var start = _normalizeMonthKey(_readBudgetStartMonth(renderer));
    var span = parseInt(flags.monthSpan || (data && data.budget_month_span) || '3', 10) || 3;
    var vis = _cpaVisFromFlags(flags, start, span);
    _.each(renderer.state.data || [], function (record) {
        var $row = renderer._getRow(record.id);
        if (!$row || !$row.length || _rowIsSection(record)) {
            return;
        }
        var hide = hideZero && !_recordHasDisplayedCy(record, start, span, vis);
        _cpaSetRowZeroHidden($row, hide);
    });
}

function _setCellTitle($cell, full) {
    full = (full || '').toString().replace(/\s+/g, ' ').trim();
    if (!full) {
        return;
    }
    $cell.attr('title', full);
    $cell.find('a, span, .o_field_widget').attr('title', full);
}

function _parseCpaDate(raw) {
    if (!raw) {
        return null;
    }
    if (raw instanceof Date && !isNaN(raw.getTime())) {
        return new Date(raw.getFullYear(), raw.getMonth(), raw.getDate());
    }
    if (typeof raw === 'object') {
        if (typeof raw.year === 'function' && typeof raw.month === 'function') {
            var dayFn = raw.date || raw.day;
            return new Date(raw.year(), raw.month(), dayFn ? dayFn.call(raw) : 1);
        }
        if (raw._isAMomentObject && typeof raw.toDate === 'function') {
            return _parseCpaDate(raw.toDate());
        }
    }
    var s = raw.toString().trim();
    var iso = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/);
    if (iso) {
        return new Date(parseInt(iso[1], 10), parseInt(iso[2], 10) - 1, parseInt(iso[3], 10));
    }
    var dmy = s.match(/^(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{4})/);
    if (dmy) {
        return new Date(parseInt(dmy[3], 10), parseInt(dmy[2], 10) - 1, parseInt(dmy[1], 10));
    }
    return null;
}

function _cpaFmtDate(d) {
    if (!d) {
        return '';
    }
    var m = d.getMonth() + 1;
    var day = d.getDate();
    return d.getFullYear() + '-' + (m < 10 ? '0' : '') + m + '-' + (day < 10 ? '0' : '') + day;
}

function _cpaIsoFromAny(raw) {
    return _cpaFmtDate(_parseCpaDate(raw)) || '';
}

function _cpaMomentFromAny(raw) {
    if (raw && typeof raw.clone === 'function' &&
            (raw._isAMomentObject || typeof raw.format === 'function')) {
        return raw.clone();
    }
    var iso = _cpaIsoFromAny(raw);
    if (!iso || typeof moment !== 'function') {
        return false;
    }
    var m = moment(iso, 'YYYY-MM-DD', true);
    return m && m.isValid() ? m : false;
}

function _cpaShiftMonth(d, delta) {
    return new Date(d.getFullYear(), d.getMonth() + delta, 1);
}

function _cpaMonthEnd(d) {
    return new Date(d.getFullYear(), d.getMonth() + 1, 0);
}

function _cpaDefaultPeriod() {
    var today = new Date();
    var from = _cpaShiftMonth(today, -1);
    var to = _cpaMonthEnd(_cpaShiftMonth(today, 1));
    return {from: _cpaFmtDate(from), to: _cpaFmtDate(to)};
}

function _cpaPeriodForSpan(span) {
    var n = parseInt(span, 10) || 3;
    if (n !== 3 && n !== 6 && n !== 12) {
        n = 3;
    }
    var today = new Date();
    var from = _cpaShiftMonth(today, -1);
    var to = _cpaMonthEnd(_cpaShiftMonth(from, n - 1));
    return {from: _cpaFmtDate(from), to: _cpaFmtDate(to)};
}

function _visibleMonthsFromPeriod(fromRaw, toRaw) {
    var from = _parseCpaDate(fromRaw);
    var to = _parseCpaDate(toRaw);
    if (!from || !to) {
        return null;
    }
    if (to < from) {
        var tmp = from;
        from = to;
        to = tmp;
    }
    var keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun',
        'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
    var visible = {};
    _.each(keys, function (k) {
        visible[k] = false;
    });
    var y = from.getFullYear();
    var m = from.getMonth();
    var endY = to.getFullYear();
    var endM = to.getMonth();
    var guard = 0;
    while (guard < 12 && (y < endY || (y === endY && m <= endM))) {
        visible[keys[m]] = true;
        m += 1;
        if (m > 11) {
            m = 0;
            y += 1;
        }
        guard += 1;
    }
    return visible;
}

function _spanFromPeriod(fromRaw, toRaw) {
    var vis = _visibleMonthsFromPeriod(fromRaw, toRaw);
    if (!vis) {
        return '3';
    }
    var n = 0;
    _.each(vis, function (on) {
        if (on) {
            n += 1;
        }
    });
    if (n <= 3) {
        return '3';
    }
    if (n <= 6) {
        return '6';
    }
    return '12';
}

function _cpaVisFromFlags(flags, start, span) {
    flags = flags || {};
    var vis = _visibleMonthsFromPeriod(flags.periodFrom, flags.periodTo);
    if (vis) {
        return vis;
    }
    var n = parseInt(span || flags.monthSpan || 3, 10) || 3;
    return _budgetMonthVisibility(start || 'jan', n);
}

function _budgetMonthVisibility(start, span) {
    var keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun',
        'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
    var idx = keys.indexOf(start || 'jan');
    if (idx < 0) {
        idx = 0;
    }
    var n = parseInt(span, 10) || 3;
    var order = keys.slice(idx).concat(keys.slice(0, idx));
    var visible = {};
    for (var i = 0; i < order.length; i++) {
        visible[order[i]] = i < n;
    }
    return visible;
}

var MONTH_LABEL_KEY = {
    jan: 'jan', january: 'jan',
    feb: 'feb', february: 'feb',
    mar: 'mar', march: 'mar',
    apr: 'apr', april: 'apr',
    may: 'may',
    jun: 'jun', june: 'jun',
    jul: 'jul', july: 'jul',
    aug: 'aug', august: 'aug',
    sep: 'sep', september: 'sep',
    oct: 'oct', october: 'oct',
    nov: 'nov', november: 'nov',
    dec: 'dec', december: 'dec',
};

function _cpaMonthKeyFromCell($cell) {
    var name = ($cell.attr('data-name') || '').toString();
    var m = name.match(/_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/);
    if (m) {
        return m[1];
    }
    if (!$cell.is('th')) {
        return '';
    }
    var label = ($cell.text() || '').replace(/\s+/g, ' ').trim().toLowerCase();
    return MONTH_LABEL_KEY[label] || '';
}

function _cpaSetMonthCellHidden(el, hide) {
    if (!el) {
        return;
    }
    var $cell = $(el);
    var alreadyHidden = $cell.hasClass('cpa_budget_month_col_hidden') &&
        (el.style.display === 'none' || $cell.hasClass('o_hidden'));
    if (hide) {
        if (alreadyHidden) {
            return;
        }
        $cell.addClass('cpa_budget_month_col_hidden o_hidden');
        el.style.setProperty('display', 'none', 'important');
        el.style.setProperty('width', '0', 'important');
        el.style.setProperty('min-width', '0', 'important');
        el.style.setProperty('max-width', '0', 'important');
        el.style.setProperty('padding', '0', 'important');
        el.style.setProperty('border', 'none', 'important');
        el.style.setProperty('overflow', 'hidden', 'important');
    } else {
        if (!$cell.hasClass('cpa_budget_month_col_hidden') && el.style.display !== 'none') {
            return;
        }
        $cell.removeClass('cpa_budget_month_col_hidden o_hidden');
        el.style.setProperty('display', 'table-cell', 'important');
        el.style.removeProperty('width');
        el.style.removeProperty('min-width');
        el.style.removeProperty('max-width');
        el.style.removeProperty('padding');
        el.style.removeProperty('border');
        el.style.removeProperty('overflow');
    }
}

function _applyMonthSpanOnTree($tree, start, span, vis) {
    if (!$tree || !$tree.length) {
        return;
    }
    span = parseInt(span, 10) || 3;
    if (span !== 3 && span !== 6 && span !== 12) {
        span = 3;
    }
    var visible = vis || _budgetMonthVisibility(start, span);
    $tree.find('th, td').each(function () {
        var key = _cpaMonthKeyFromCell($(this));
        if (!key) {
            return;
        }
        _cpaSetMonthCellHidden(this, !visible[key]);
    });
    _cpaHideColumnsByTheadIndex($tree);
}

function _monthFieldHiddenBySpan(fname, start, span, renderer) {
    var m = (fname || '').match(/_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/);
    if (!m) {
        return false;
    }
    var visible;
    if (renderer) {
        visible = _cpaVisFromFlags(_readBudgetFlags(renderer), start, span);
    } else {
        visible = _budgetMonthVisibility(start, span);
    }
    return !visible[m[1]];
}

function _cpaHideColumnsByTheadIndex($tree) {
    var $table = $tree.find('table.o_list_table').first();
    if (!$table.length) {
        $table = $tree.find('table').first();
    }
    if (!$table.length) {
        return;
    }
    var hideIdx = [];
    $table.find('thead tr').first().children('th').each(function (i) {
        var $th = $(this);
        if ($th.hasClass('cpa_budget_month_col_hidden') ||
                $th.hasClass('o_hidden') ||
                $th.hasClass('o_column_invisible') ||
                this.style.display === 'none') {
            hideIdx.push(i);
        }
    });
    if (!hideIdx.length) {
        return;
    }
    $table.find('tr').each(function () {
        var $cells = $(this).children('th, td');
        _.each(hideIdx, function (i) {
            var $c = $cells.eq(i);
            if ($c.length) {
                _cpaSetMonthCellHidden($c[0], true);
            }
        });
    });
}

var CPA_SKIP_EQUAL_COLS = {
    sequence: 1,
    name: 1,
    line_selected: 1,
    sr_no: 1,
    task_id: 1,
    task_inv_frequency: 1,
    partner_id: 1,
    task_contract_amount: 1,
    ledger_name_display: 1,
    actual_cy_partner: 1,
    date_start: 1,
    date_end: 1,
    date_deadline: 1,
    user_id: 1,
    task_user_id: 1,
    task_status: 1,
    scope_name: 1,
    task_scope_name: 1,
    task_status_label: 1,
    sr_no: 1,
    budget_cy_total: 1,
    dues_month_amount: 1,
    dues_paid: 1,
    dues_balance: 1,
    activity_count: 1,
    is_amc_scope: 1,
    is_duplicate_task: 1,
    month_cell_notes: 1,
    display_type: 1,
};

function _cpaBudgetParseWidths(raw) {
    if (!raw) {
        return {};
    }
    if (typeof raw === 'object') {
        return raw;
    }
    try {
        return JSON.parse(raw) || {};
    } catch (e) {
        return {};
    }
}

function _cpaBudgetFindMisForm(renderer) {
    var parent = renderer;
    var guard = 0;
    while (parent && guard < 40) {
        if (parent.state && parent.state.model === 'mis.budget') {
            return parent;
        }
        parent = parent.getParent && parent.getParent();
        guard += 1;
    }
    return null;
}

var CPA_SKIP_SAVED_WIDTH_COLS = {
    sequence: 1,
    name: 1,
    line_selected: 1,
    sr_no: 1,
    task_id: 1,
    task_user_id: 1,
    user_id: 1,
    partner_id: 1,
    ledger_name_display: 1,
    task_inv_frequency: 1,
    task_contract_amount: 1,
    display_type: 1,
    actual_cy_account: 1,
    month_cell_notes: 1,
    is_duplicate_task: 1,
};

function _cpaBudgetIsMonthColName(name) {
    return /_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|ytd|total)$/.test(name || '');
}

function _cpaBudgetSetColPx($table, name, px) {
    px = Math.max(0, Math.round(px));
    $table.find('thead th[data-name="' + name + '"]')
        .not('.cpa_budget_month_col_hidden')
        .each(function () {
            this.style.setProperty('width', px + 'px', 'important');
            this.style.setProperty('min-width', px + 'px', 'important');
            this.style.setProperty('max-width', px + 'px', 'important');
            this.style.setProperty('box-sizing', 'border-box', 'important');
        });
}

function _cpaBudgetApplySavedColWidths($table, widths) {
    if (!$table || !$table.length || !widths) {
        return;
    }
    _.each(widths, function (w, name) {
        w = parseInt(w, 10);
        if (!name || !w || w < 40 || CPA_SKIP_SAVED_WIDTH_COLS[name]) {
            return;
        }
        if (_cpaBudgetIsMonthColName(name)) {
            w = Math.min(Math.max(w, 48), 110);
        }
        $table.find('thead th[data-name="' + name + '"]')
            .not('.cpa_budget_month_col_hidden')
            .each(function () {
                this.style.setProperty('width', w + 'px', 'important');
                this.style.setProperty('min-width', w + 'px', 'important');
                this.style.setProperty('max-width', w + 'px', 'important');
            });
    });
}

function _cpaBudgetSaveColWidths(renderer, widths) {
    var json = JSON.stringify(widths || {});
    var form = _cpaBudgetFindMisForm(renderer);
    if (form && form.state && form.state.data) {
        form.state.data.budget_tree_col_widths = json;
        var $field = form.$el && form.$el.find('.o_field_widget[name="budget_tree_col_widths"]');
        if ($field && $field.length) {
            var $input = $field.find('input, textarea');
            if ($input.length) {
                $input.val(json).trigger('input').trigger('change');
            }
        }
    }
    var resId = form && form.state && (form.state.res_id || (form.state.data && form.state.data.id));
    if (resId) {
        rpc.query({
            model: 'mis.budget',
            method: 'write',
            args: [[resId], {budget_tree_col_widths: json}],
        });
    }
}

function _cpaBudgetBindColResize($tree, renderer) {
    if (!$tree || !$tree.length) {
        return;
    }
    var $table = $tree.find('table.o_list_table').first();
    if (!$table.length) {
        $table = $tree.is('table') ? $tree : $tree.find('table').first();
    }
    if (!$table.length) {
        return;
    }
    $tree.css({overflowX: 'auto'});
    $table.find('thead th').each(function () {
        var $th = $(this);
        if ($th.hasClass('o_handle_cell') || $th.hasClass('o_list_record_selector')) {
            return;
        }
        var dn = $th.attr('data-name') || '';
        if (!dn || dn === 'sequence' || dn === 'line_selected' || dn === 'sr_no' || dn === 'name') {
            return;
        }
        if ($th.hasClass('cpa_budget_month_col_hidden') || $th.hasClass('o_hidden')) {
            return;
        }
        if ($th.find('.cpa_col_resize').length) {
            return;
        }
        $th.css('position', 'relative');
        var $handle = $('<span class="cpa_col_resize" title="Drag to resize column"/>');
        $th.append($handle);
        $handle.on('mousedown.cpaColResize', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var startX = ev.pageX;
            var startW = $th.outerWidth();
            var name = dn;
            $handle.addClass('cpa_col_resizing');
            $(document).on('mousemove.cpaColResize', function (mv) {
                var w = Math.max(48, startW + (mv.pageX - startX));
                $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]').each(function () {
                    this.style.setProperty('width', w + 'px', 'important');
                    this.style.setProperty('min-width', w + 'px', 'important');
                    this.style.setProperty('max-width', 'none', 'important');
                });
                $table.css({width: 'max-content', minWidth: '100%'});
            });
            $(document).on('mouseup.cpaColResize', function () {
                $(document).off('.cpaColResize');
                $handle.removeClass('cpa_col_resizing');
                var widths = {};
                var form = _cpaBudgetFindMisForm(renderer);
                if (form && form.state && form.state.data) {
                    widths = _cpaBudgetParseWidths(form.state.data.budget_tree_col_widths);
                }
                $table.find('thead th[data-name]').each(function () {
                    var n = $(this).attr('data-name');
                    if (!n || n === 'sequence' || n === 'line_selected' || n === 'sr_no' || n === 'name') {
                        return;
                    }
                    if ($(this).hasClass('cpa_budget_month_col_hidden') || $(this).hasClass('o_hidden')) {
                        return;
                    }
                    widths[n] = Math.round($(this).outerWidth());
                });
                _cpaBudgetSaveColWidths(renderer, widths);
            });
        });
    });
}

function _layoutInProgressTree($tree) {
    var $table = $tree.find('table.o_list_table').first();
    if (!$table.length) {
        $table = $tree.is('table') ? $tree : $tree.find('table').first();
    }
    if (!$table.length) {
        return;
    }
    $tree.css({overflowX: 'auto'});
    $table.css({tableLayout: 'fixed', width: '100%', minWidth: '1100px'});
    var cols = {
        line_selected: {w: '36px', min: '36px', max: '36px'},
        sequence: {w: '28px', min: '28px', max: '28px'},
        name: {w: '0px', min: '0px', max: '0px', collapse: true},
        display_type: {w: '0px', min: '0px', max: '0px', collapse: true},
        task_id: {w: '3in', min: '3in', max: '3in'},
        scope_name: {w: '12%', min: '8rem', max: 'none'},
        task_status: {w: '8rem', min: '7rem', max: '10rem'},
        user_id: {w: '10%', min: '8rem', max: 'none'},
        activity_count: {w: '4.5rem', min: '4rem', max: '5.5rem'},
        date_start: {w: '8rem', min: '7.5rem', max: '9rem'},
        date_end: {w: '8rem', min: '7.5rem', max: '9rem'},
        date_deadline: {w: '8rem', min: '7.5rem', max: '9rem'},
        task_contract_amount: {w: '8rem', min: '7rem', max: '10rem'},
    };
    _.each(cols, function (spec, name) {
        $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]').each(function () {
            this.style.setProperty('display', 'table-cell', 'important');
            this.style.setProperty('width', spec.w, 'important');
            this.style.setProperty('min-width', spec.min, 'important');
            this.style.setProperty('max-width', spec.max, 'important');
            if (spec.collapse) {
                this.style.setProperty('padding', '0', 'important');
                this.style.setProperty('border', 'none', 'important');
                this.style.setProperty('overflow', 'hidden', 'important');
                this.style.setProperty('font-size', '0', 'important');
                this.style.setProperty('color', 'transparent', 'important');
            }
        });
    });
    $table.find('th.o_handle_cell, td.o_handle_cell').each(function () {
        this.style.setProperty('display', 'table-cell', 'important');
        this.style.setProperty('width', '28px', 'important');
        this.style.setProperty('min-width', '28px', 'important');
        this.style.setProperty('max-width', '28px', 'important');
    });
}

function _layoutDuesTree($tree) {
    var $table = $tree.find('table.o_list_table').first();
    if (!$table.length) {
        $table = $tree.is('table') ? $tree : $tree.find('table').first();
    }
    if (!$table.length) {
        return;
    }
    $tree.css({overflowX: 'visible', width: '100%'});
    $table.css({
        tableLayout: 'fixed',
        width: '100%',
        minWidth: '100%',
        maxWidth: '100%',
    });
    var collapse = {
        name: 1,
        line_name: 1,
        display_type: 1,
        sequence: 1,
    };
    _.each(collapse, function (_v, name) {
        $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]').each(function () {
            this.style.setProperty('display', 'none', 'important');
            this.style.setProperty('width', '0', 'important');
            this.style.setProperty('min-width', '0', 'important');
            this.style.setProperty('max-width', '0', 'important');
            this.style.setProperty('padding', '0', 'important');
            this.style.setProperty('border', 'none', 'important');
            this.style.setProperty('overflow', 'hidden', 'important');
        });
    });
    $table.find('th.o_handle_cell, td.o_handle_cell').each(function () {
        this.style.setProperty('display', 'none', 'important');
        this.style.setProperty('width', '0', 'important');
        this.style.setProperty('min-width', '0', 'important');
        this.style.setProperty('padding', '0', 'important');
        this.style.setProperty('border', 'none', 'important');
    });
    var cols = {
        sr_no: {w: '4%', min: '2.8rem', max: '4.5rem'},
        task_id: {w: '16%', min: '0', max: 'none'},
        task_scope_name: {w: '16%', min: '0', max: 'none'},
        task_status_label: {w: '16%', min: '0', max: 'none'},
        dues_month_amount: {w: '16%', min: '0', max: 'none'},
        dues_paid: {w: '16%', min: '0', max: 'none'},
        dues_balance: {w: '16%', min: '0', max: 'none'},
    };
    _.each(cols, function (spec, name) {
        var isAmt = name.indexOf('dues_') === 0;
        $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]').each(function () {
            this.style.setProperty('display', 'table-cell', 'important');
            this.style.setProperty('width', spec.w, 'important');
            this.style.setProperty('min-width', spec.min, 'important');
            this.style.setProperty('max-width', spec.max, 'important');
            this.style.setProperty('overflow', isAmt ? 'visible' : 'hidden', 'important');
            this.style.setProperty('text-overflow', isAmt ? 'clip' : 'ellipsis', 'important');
            this.style.setProperty('white-space', 'nowrap', 'important');
        });
    });
    $table.find('th.o_list_button, td.o_list_button').each(function () {
        this.style.setProperty('display', 'table-cell', 'important');
        this.style.setProperty('width', '3%', 'important');
        this.style.setProperty('min-width', '2.2rem', 'important');
        this.style.setProperty('max-width', '3.2rem', 'important');
    });
}

function _layoutCustomersTree($tree) {
    var $table = $tree.find('table.o_list_table').first();
    if (!$table.length) {
        $table = $tree.is('table') ? $tree : $tree.find('table').first();
    }
    if (!$table.length) {
        return;
    }
    $tree.css({overflowX: 'auto', width: '100%'});
    $table.css({
        tableLayout: 'fixed',
        width: '100%',
        minWidth: '100%',
        maxWidth: '100%',
    });
    _cpaHideColumnsByTheadIndex($tree);
    var collapse = {name: 1, display_type: 1, sequence: 1};
    _.each(collapse, function (_v, name) {
        $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]').each(function () {
            this.style.setProperty('display', 'none', 'important');
            this.style.setProperty('width', '0', 'important');
            this.style.setProperty('min-width', '0', 'important');
            this.style.setProperty('max-width', '0', 'important');
            this.style.setProperty('padding', '0', 'important');
            this.style.setProperty('border', 'none', 'important');
        });
    });
    $table.find('th[data-name="actual_cy_partner"], td[data-name="actual_cy_partner"]').each(function () {
        this.style.setProperty('display', 'table-cell', 'important');
        this.style.setProperty('width', '22%', 'important');
        this.style.setProperty('min-width', '10rem', 'important');
        this.style.setProperty('max-width', 'none', 'important');
        this.style.setProperty('overflow', 'hidden', 'important');
        this.style.setProperty('text-overflow', 'ellipsis', 'important');
        this.style.setProperty('white-space', 'nowrap', 'important');
    });
    var $monthThs = $table.find('thead th').filter(function () {
        var $th = $(this);
        if ($th.hasClass('cpa_budget_month_col_hidden') || $th.hasClass('o_hidden') ||
                $th.hasClass('o_column_invisible') || this.style.display === 'none') {
            return false;
        }
        var dn = $th.attr('data-name') || '';
        return /_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|ytd|total)$/.test(dn);
    });
    var n = $monthThs.length;
    if (!n) {
        return;
    }
    var pct = (78 / n).toFixed(4) + '%';
    $monthThs.each(function () {
        var name = $(this).attr('data-name') || '';
        $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]')
            .not('.cpa_budget_month_col_hidden')
            .each(function () {
                this.style.setProperty('display', 'table-cell', 'important');
                this.style.setProperty('width', pct, 'important');
                this.style.setProperty('min-width', '3.4rem', 'important');
                this.style.setProperty('max-width', 'none', 'important');
                this.style.setProperty('text-align', 'right', 'important');
                this.style.setProperty('white-space', 'nowrap', 'important');
                this.style.setProperty('overflow', 'hidden', 'important');
            });
    });
}

function _cpaBudgetThIsHidden(el) {
    if (!el) {
        return true;
    }
    var $th = $(el);
    if ($th.hasClass('cpa_budget_month_col_hidden') ||
            $th.hasClass('o_hidden') ||
            $th.hasClass('o_column_invisible') ||
            $th.hasClass('o_invisible_modifier')) {
        return true;
    }
    if (el.style && el.style.display === 'none') {
        return true;
    }
    var name = $th.attr('data-name') || '';
    if (name === 'name' || name === 'display_type' || name === 'actual_cy_account' ||
            name === 'month_cell_notes' || name === 'is_duplicate_task') {
        return true;
    }
    return false;
}

function _cpaBudgetSetElPx(el, px) {
    if (!el) {
        return;
    }
    px = Math.max(0, Math.round(px));
    el.style.setProperty('width', px + 'px', 'important');
    el.style.setProperty('min-width', '0', 'important');
    el.style.setProperty('max-width', 'none', 'important');
    el.style.setProperty('box-sizing', 'border-box', 'important');
}

var CPA_TASK_COL_IN = '3in';
var CPA_TASK_COL_PX = 288; /* 3in at 96dpi — used only for leftover math */

function _cpaBudgetApplyTaskWidth($table) {
    if (!$table || !$table.length) {
        return;
    }
    $table.find('th[data-name="task_id"], td[data-name="task_id"]').each(function () {
        var $el = $(this);
        if ($el.hasClass('cpa_budget_month_col_hidden') ||
                $el.hasClass('o_hidden') ||
                $el.hasClass('o_column_invisible') ||
                this.style.display === 'none') {
            return;
        }
        this.style.setProperty('display', 'table-cell', 'important');
        this.style.setProperty('width', CPA_TASK_COL_IN, 'important');
        this.style.setProperty('min-width', CPA_TASK_COL_IN, 'important');
        this.style.setProperty('max-width', CPA_TASK_COL_IN, 'important');
        this.style.setProperty('box-sizing', 'border-box', 'important');
        this.style.setProperty('white-space', 'nowrap', 'important');
        this.style.setProperty('overflow', 'hidden', 'important');
        this.style.setProperty('text-overflow', 'ellipsis', 'important');
        this.style.setProperty('text-align', 'left', 'important');
    });
}

function _cpaBudgetApplyNamedWidth($table, name, px, flex) {
    if (!name || !$table || !$table.length) {
        return;
    }
    px = Math.max(0, Math.round(px));
    $table.find('th[data-name="' + name + '"], td[data-name="' + name + '"]')
        .each(function () {
            var $el = $(this);
            if ($el.hasClass('cpa_budget_month_col_hidden') ||
                    $el.hasClass('o_hidden') ||
                    $el.hasClass('o_column_invisible') ||
                    this.style.display === 'none') {
                return;
            }
            this.style.setProperty('display', 'table-cell', 'important');
            this.style.setProperty('width', px + 'px', 'important');
            this.style.setProperty('box-sizing', 'border-box', 'important');
            this.style.setProperty('white-space', 'nowrap', 'important');
            if (flex) {
                this.style.setProperty('min-width', '8rem', 'important');
                this.style.setProperty('max-width', 'none', 'important');
                this.style.setProperty('overflow', 'hidden', 'important');
                this.style.setProperty('text-overflow', 'ellipsis', 'important');
            } else {
                this.style.setProperty('min-width', px + 'px', 'important');
                this.style.setProperty('max-width', 'none', 'important');
                this.style.setProperty('overflow', 'hidden', 'important');
                this.style.setProperty('text-overflow', 'clip', 'important');
            }
        });
}

function _equalizeVisibleBudgetColumns($tree, savedWidths) {
    if (!$tree || !$tree.length) {
        return;
    }
    if ($tree.data("cpaEqualizing")) {
        return;
    }
    $tree.data("cpaEqualizing", true);
    try {
    if ($tree.hasClass('cpa_budget_tree_dues')) {
        _layoutDuesTree($tree);
        return;
    }
    if ($tree.hasClass('cpa_budget_tree_customers')) {
        _layoutCustomersTree($tree);
        return;
    }
    if ($tree.hasClass('cpa_budget_tree_in_progress')) {
        _layoutInProgressTree($tree);
        return;
    }
    var $table = $tree.find('table.o_list_table').first();
    if (!$table.length) {
        $table = $tree.is('table') ? $tree : $tree.find('table').first();
    }
    if (!$table.length) {
        return;
    }
    var avail = Math.floor(
        $tree.innerWidth() ||
        $tree.parent().innerWidth() ||
        $table.parent().innerWidth() ||
        960
    );
    if (avail < 280) {
        avail = 960;
    }
    var FIXED = {handle: 22, check: 28, sr: 26};
    var MIN = {
        ledger_name_display: 110,
        actual_cy_account: 110,
        actual_ly_account_id: 110,
        payment_cyp_account: 110,
        task_inv_frequency: 72,
        task_contract_amount: 64,
        partner_id: 68,
        partner_display: 68,
        month: 52,
        ytd: 56,
        total: 56,
    };
    var used = 4;
    var taskTh = null;
    var compact = [];
    $table.find('thead tr').first().children('th').each(function () {
        var $th = $(this);
        var name = $th.attr('data-name') || '';
        var hideAssign = name === 'task_user_id' &&
            $tree.hasClass('cpa_budget_tree_budget') &&
            !$tree.hasClass('cpa_budget_tree_amc');
        if (hideAssign || _cpaBudgetThIsHidden(this)) {
            this.style.setProperty('display', 'none', 'important');
            this.style.setProperty('width', '0', 'important');
            this.style.setProperty('min-width', '0', 'important');
            this.style.setProperty('max-width', '0', 'important');
            this.style.setProperty('padding', '0', 'important');
            this.style.setProperty('border', 'none', 'important');
            return;
        }
        if ($th.hasClass('o_handle_cell') || name === 'sequence') {
            used += FIXED.handle;
            _cpaBudgetSetElPx(this, FIXED.handle);
            this.style.setProperty('max-width', FIXED.handle + 'px', 'important');
            return;
        }
        if (name === 'line_selected' || $th.hasClass('o_list_record_selector')) {
            used += FIXED.check;
            _cpaBudgetSetElPx(this, FIXED.check);
            this.style.setProperty('max-width', FIXED.check + 'px', 'important');
            return;
        }
        if (name === 'sr_no') {
            used += FIXED.sr;
            _cpaBudgetSetElPx(this, FIXED.sr);
            this.style.setProperty('max-width', FIXED.sr + 'px', 'important');
            return;
        }
        if (name === 'task_id') {
            taskTh = this;
            used += CPA_TASK_COL_PX;
            return;
        }
        var w = MIN[name];
        if (!w && _cpaBudgetIsMonthColName(name)) {
            w = /_(ytd|total)$/.test(name) ? MIN.ytd : MIN.month;
        }
        if (!w) {
            w = 48;
        }
        used += w;
        compact.push({el: this, name: name, w: w});
    });
    _.each(compact, function (c) {
        _cpaBudgetApplyNamedWidth($table, c.name, c.w, false);
        if (_cpaBudgetIsMonthColName(c.name)) {
            $(c.el).css({textAlign: 'right', overflow: 'hidden', textOverflow: 'clip'});
        }
    });
    if (taskTh) {
        _cpaBudgetApplyTaskWidth($table);
    }
    var leftover = Math.max(0, avail - used);
    if (leftover > 0) {
        var stretchCols = _.filter(compact, function (c) {
            return _cpaBudgetIsMonthColName(c.name) || /_(ytd|total)$/.test(c.name);
        });
        if (stretchCols.length) {
            var per = Math.floor(leftover / stretchCols.length);
            var rem = leftover - per * stretchCols.length;
            _.each(stretchCols, function (c, idx) {
                c.w += per + (idx < rem ? 1 : 0);
                _cpaBudgetApplyNamedWidth($table, c.name, c.w, false);
                if (_cpaBudgetIsMonthColName(c.name)) {
                    $(c.el).css({textAlign: 'right', overflow: 'hidden', textOverflow: 'clip'});
                }
            });
            used = avail;
        }
    }
    var names = _.map(compact, function (c) { return c.name + ':' + c.w; });
    if (taskTh) {
        names.push('task_id:3in');
    }
    var fitKey = [avail, used, names.join(',')].join('|');
    if ($tree.data('cpaColFitKey') === fitKey) {
        return;
    }
    $tree.data('cpaColFitKey', fitKey);
    $table[0].style.setProperty('table-layout', 'fixed');
    if (used > avail + 8) {
        $table[0].style.setProperty('width', used + 'px');
        $table[0].style.setProperty('min-width', used + 'px');
        $tree[0].style.setProperty('overflow-x', 'auto');
    } else {
        $table[0].style.setProperty('width', '100%');
        $table[0].style.setProperty('min-width', '100%');
        $tree[0].style.setProperty('overflow-x', 'hidden');
    }
    $table[0].style.setProperty('max-width', '100%');
    $tree[0].style.setProperty('max-width', '100%');
    } finally {
        $tree.removeData("cpaEqualizing");
    }
}

function _readBudgetStartMonth(renderer) {
    var flags = _readBudgetFlags(renderer);
    var fromPeriod = _parseCpaDate(flags && flags.periodFrom);
    if (fromPeriod) {
        var keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun',
            'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
        return keys[fromPeriod.getMonth()];
    }
    var flagsParent = renderer;
    var guard = 0;
    while (flagsParent && guard < 40) {
        var data = null;
        if (flagsParent.state && flagsParent.state.model === 'mis.budget' &&
                flagsParent.state.data) {
            data = flagsParent.state.data;
        } else if (flagsParent.record && flagsParent.record.model === 'mis.budget' &&
                flagsParent.record.data) {
            data = flagsParent.record.data;
        }
        if (data) {
            var d = _parseCpaDate(data.budget_period_from);
            if (d) {
                var mkeys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun',
                    'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
                return mkeys[d.getMonth()];
            }
            if (data.forecast_mon_cy) {
                return data.forecast_mon_cy;
            }
        }
        flagsParent = flagsParent.getParent && flagsParent.getParent();
        guard += 1;
    }
    return 'jan';
}

function _notifyFormMonthSpan(renderer) {
    var parent = renderer;
    var guard = 0;
    while (parent && guard < 25) {
        if (parent._cpaBudgetApplyMonthSpan) {
            if (!parent._cpaApplyingMonthSpan) {
                var gen = _cpaBudgetPaintGen;
                var p = parent;
                _.defer(function () {
                    if (_cpaBudgetPaintGen !== gen || p._cpaApplyingMonthSpan) {
                        return;
                    }
                    p._cpaBudgetApplyMonthSpan();
                });
            }
            return;
        }
        parent = parent.getParent ? parent.getParent() : null;
        guard += 1;
    }
    if (_isBudgetTree(renderer) && renderer.$el) {
        var flags = _readBudgetFlags(renderer);
        var span = parseInt(flags.monthSpan, 10) || 3;
        if (span !== 3 && span !== 6 && span !== 12) {
            span = 3;
        }
        var start = _readBudgetStartMonth(renderer);
        var vis = _cpaVisFromFlags(flags, start, span);
        var $tree = renderer.$el.hasClass('cpa_budget_tree')
            ? renderer.$el
            : renderer.$el.closest('.cpa_budget_tree');
        if (!$tree.length) {
            $tree = renderer.$el.find('.cpa_budget_tree').first();
        }
        _applyMonthSpanOnTree($tree.length ? $tree : renderer.$el, start, span, vis);
        var $eq = $tree.length ? $tree : renderer.$el;
        _equalizeVisibleBudgetColumns($eq, flags.colWidths || {});
        _cpaBudgetBindColResize($eq, renderer);
    }
}

function _cpaSectionChildTaskCount(renderer, sectionRecord) {
    var data = renderer.state && renderer.state.data;
    if (!data || !data.length || !sectionRecord) {
        return 0;
    }
    var sid = sectionRecord.id;
    var idx = -1;
    for (var i = 0; i < data.length; i++) {
        if (data[i].id === sid) {
            idx = i;
            break;
        }
    }
    if (idx < 0) {
        return 0;
    }
    var count = 0;
    var nested = _rowIsNestedClient(sectionRecord);
    for (var j = idx + 1; j < data.length; j++) {
        if (_rowIsSection(data[j])) {
            if (nested || !_rowIsNestedClient(data[j])) {
                break;
            }
            continue;
        }
        var rd = data[j].data || {};
        if (rd.display_type) {
            continue;
        }
        count += 1;
    }
    return count;
}

function _cpaSectionTitleWithCount(renderer, record) {
    var title = (record.data && (
        record.data.name || record.data.line_name || record.data.ledger_name_display
    )) || '';
    title = (title || '').toString().replace(/\s*\(\d+\)\s*$/, '').trim();
    var n = _cpaSectionChildTaskCount(renderer, record);
    if (n > 0) {
        title = title + ' (' + n + ')';
    }
    if (_isInProgressTree(renderer)) {
        var amt = _cpaFormatBudgetAmt(
            (record.data && record.data.task_contract_amount) || 0
        );
        if (amt) {
            title = (title ? title + '   ' : '') + amt;
        }
    }
    return title;
}

function _cpaBudgetResId(renderer) {
    var parent = renderer;
    var guard = 0;
    while (parent && guard < 40) {
        if (parent.state && parent.state.model === 'mis.budget') {
            return parent.state.res_id || (parent.state.data && parent.state.data.id);
        }
        parent = parent.getParent && parent.getParent();
        guard += 1;
    }
    return null;
}

function _cpaBudgetContext(renderer) {
    var parent = renderer;
    var guard = 0;
    while (parent && guard < 40) {
        if (parent.state && parent.state.model === 'mis.budget') {
            return parent.state.context || {};
        }
        parent = parent.getParent && parent.getParent();
        guard += 1;
    }
    return {};
}

function _cpaSectionStableKey(record) {
    var data = (record && record.data) || {};
    var name = (data.name || data.line_name || '').toString();
    return name.replace(/\s*\(\d+\)\s*$/, '').trim().toLowerCase();
}

function _cpaExpandStorageKey(renderer) {
    var bid = _cpaBudgetResId(renderer);
    if (!bid) {
        return null;
    }
    var fname = '';
    var parent = renderer.getParent && renderer.getParent();
    if (parent && parent.name) {
        fname = parent.name;
    }
    return 'co_erp_tally.budget_expanded_' + bid + '_' + fname;
}

function _cpaLoadExpandedSections(renderer) {
    var map = {};
    var names = [];
    var key = _cpaExpandStorageKey(renderer);
    if (key) {
        try {
            var raw = window.localStorage.getItem(key);
            names = raw ? JSON.parse(raw) : [];
            if (!_.isArray(names)) {
                names = [];
            }
        } catch (e) {
            names = [];
        }
    }
    var ctx = _cpaBudgetContext(renderer);
    var force = (ctx.cpa_budget_expand_section || '').toString()
        .replace(/\s*\(\d+\)\s*$/, '').trim().toLowerCase();
    if (force && names.indexOf(force) === -1) {
        names.push(force);
    }
    _.each((renderer.state && renderer.state.data) || [], function (rec) {
        if (!_rowIsSection(rec)) {
            return;
        }
        var sk = _cpaSectionStableKey(rec);
        if (sk && names.indexOf(sk) !== -1) {
            map[_cpaRecordLocalId(rec)] = true;
        }
    });
    return map;
}

function _cpaSaveExpandedSections(renderer) {
    var key = _cpaExpandStorageKey(renderer);
    if (!key) {
        return;
    }
    var expanded = renderer._cpaExpandedSections || {};
    var names = [];
    _.each((renderer.state && renderer.state.data) || [], function (rec) {
        if (!_rowIsSection(rec)) {
            return;
        }
        if (expanded[_cpaRecordLocalId(rec)]) {
            names.push(_cpaSectionStableKey(rec));
        }
    });
    try {
        window.localStorage.setItem(key, JSON.stringify(names));
    } catch (e) { /* ignore quota */ }
}

SectionAndNoteListRenderer.include({
    /**
     * Footer totals must not double-count section (clubbed) rows.
     */
    _computeColumnAggregates: function (data, column) {
        if (_isBudgetTree(this) && data && data.length) {
            data = _.filter(data, function (d) {
                return !(d && d.data && d.data.display_type);
            });
        }
        return this._super(data, column);
    },
    /**
     * Budget section rows must NOT use invoice-style name colspan.
     * That colspan hid months and left a ghost unlabeled amount column.
     */
    _renderBodyCell: function (record, node, index, options) {
        var isBudget = _isBudgetTree(this);
        var isSection = _rowIsSection(record);
        var $cell;
        if (isBudget && isSection) {
            // Skip SectionAndNote colspan/hide — use plain ListRenderer cell
            $cell = ListRenderer.prototype._renderBodyCell.apply(this, arguments);
        } else {
            $cell = this._super.apply(this, arguments);
        }

        var fname = node.attrs && node.attrs.name;
        if (fname && $cell && $cell.length && !$cell.attr('data-name')) {
            $cell.attr('data-name', fname);
        }

        if (isSection && node.attrs && node.attrs.widget === 'handle') {
            $cell.removeClass('o_hidden d-none');
            $cell.css({display: '', visibility: 'visible', opacity: 1});
            $cell.find('.o_row_handle').removeClass('o_hidden d-none')
                .css({display: 'inline-block', visibility: 'visible', opacity: 1});
        }

        if (isBudget && isSection) {
            $cell.removeClass('o_hidden d-none o_invisible_modifier');
            if ($cell[0]) {
                $cell[0].style.setProperty('display', 'table-cell', 'important');
                $cell[0].style.setProperty('visibility', 'visible', 'important');
            }
        }

        if (isBudget && isSection && node.attrs) {
            $cell.removeAttr('colspan');
            var sectionTitle = _cpaSectionTitleWithCount(this, record);
            var titleInTask = (_isInProgressTree(this) || _isDuesTree(this)) && fname === 'task_id';
            var titleInCustomer = _isCustomersTree(this) && fname === 'actual_cy_partner';
            if (titleInTask || titleInCustomer) {
                // In Progress has no Ledger column — Task holds the group label + counts
                _cpaPaintSectionTitle($cell, sectionTitle);
            } else if (fname === 'partner_id' || fname === 'partner_display' ||
                    fname === 'task_id' || fname === 'task_name' ||
                    fname === 'task_inv_frequency') {
                // Keep column width (no display:none) but never show values on sections
                $cell.empty();
                $cell.removeClass('o_invisible_modifier o_hidden d-none');
                $cell.css({display: '', visibility: 'visible', opacity: 1, fontWeight: ''});
                $cell.addClass('cpa_budget_section_meta_empty');
            } else if (fname === 'ledger_name_display' || fname === 'actual_cy_account' ||
                    fname === 'actual_ly_account_id' || fname === 'payment_cyp_account') {
                // Budget CY: section title lives in Ledger cell
                _cpaPaintSectionTitle($cell, sectionTitle);
            } else if (AMOUNT_RE.test(fname || '') || fname === 'task_contract_amount' ||
                       fname === 'name' || node.attrs.widget === 'handle') {
                var flags = _readBudgetFlags(this);
                var start = _readBudgetStartMonth(this);
                var span = parseInt(flags.monthSpan, 10) || 6;
                if (AMOUNT_RE.test(fname || '')) {
                    _cpaSetMonthCellHidden($cell[0], _monthFieldHiddenBySpan(fname, start, span, this));
                }
                if (!_monthFieldHiddenBySpan(fname, start, span, this)) {
                    $cell.css({visibility: 'visible', opacity: 1});
                }
            }
        }

        // Data rows: keep out-of-span months hidden after list cell render
        if (isBudget && !isSection && fname && AMOUNT_RE.test(fname)) {
            var flags2 = _readBudgetFlags(this);
            var start2 = _readBudgetStartMonth(this);
            var span2 = parseInt(flags2.monthSpan, 10) || 6;
            _cpaSetMonthCellHidden($cell[0], _monthFieldHiddenBySpan(fname, start2, span2, this));
        }

        if (!isSection && node.attrs && record.data && isBudget) {
            if (fname === 'name') {
                _setCellTitle($cell, record.data.name || record.data.line_name || '');
            } else if (fname === 'partner_display') {
                _setCellTitle($cell, record.data.partner_display || '');
            } else if (fname === 'partner_id' && record.data.partner_id) {
                var partnerLabel = Array.isArray(record.data.partner_id)
                    ? (record.data.partner_id[1] || '')
                    : (record.data.partner_id.data
                        ? (record.data.partner_id.data.display_name || '')
                        : '');
                _setCellTitle($cell, partnerLabel);
            } else if (fname === 'ledger_name_display') {
                _setCellTitle($cell, record.data.ledger_name_display || '');
            }
        }
        return $cell;
    },

    _applyBudgetRowVisibility: function ($row, record) {
        if (!_isBudgetTree(this)) {
            return;
        }
        var isSection = _rowIsSection(record);
        var flags = _readBudgetFlags(this);
        var show = (isSection && flags.sections) || (!isSection && flags.lines);
        if (!show && !isSection && flags.fold && flags.sections) {
            var parentMap = this._cpaSectionParentMap || _cpaBuildSectionParentMap(this.state && this.state.data);
            this._cpaSectionParentMap = parentMap;
            var lid = _cpaRecordLocalId(record);
            var parentId = parentMap[lid];
            var expanded = this._cpaExpandedSections || {};
            if (parentId && expanded[parentId]) {
                show = true;
            } else if (parentId) {
                var gp = parentMap[parentId];
                if (gp && expanded[gp]) {
                    show = true;
                }
            }
        }
        // Trees without section rows (Customers / flat In Progress): keep data visible
        if (!show && !isSection) {
            var hasSections = _.some(this.state.data || [], _rowIsSection);
            if (!hasSections) {
                show = true;
            }
        }
        if (!show) {
            $row.addClass('o_hidden cpa_budget_row_hidden');
            $row.hide();
        } else {
            $row.removeClass('o_hidden cpa_budget_row_hidden');
            if ($row.hasClass('cpa_budget_zero_hidden') || $row.hasClass('cpa_budget_keyword_hidden')) {
                $row.hide();
            } else {
                $row.show();
            }
        }
        if (isSection) {
            var secId = _cpaRecordLocalId(record);
            var isOpen = !!(this._cpaExpandedSections && this._cpaExpandedSections[secId]);
            if (_isInProgressTree(this) && !flags.fold) {
                isOpen = true;
            }
            $row.toggleClass('cpa_budget_section_expanded', isOpen);
            $row.toggleClass('cpa_budget_section_collapsed', !isOpen && !!flags.fold);
            $row.attr('title', isOpen
                ? 'Click to collapse section'
                : 'Click to expand / drill down');
            $row.find('td.cpa_budget_section_title_cell, td[data-name="task_id"], td[data-name="ledger_name_display"]')
                .css('cursor', 'pointer');
            $row.find('td.o_handle_cell, .o_row_handle').css('cursor', 'move');
            return;
        }
    },

    _cpaBudgetRefreshRowVisibility: function () {
        var self = this;
        if (!_isBudgetTree(this) || !this.state || !this.state.data) {
            return;
        }
        this._cpaSectionParentMap = _cpaBuildSectionParentMap(this.state.data);
        _.each(this.state.data, function (record) {
            var $row = self._getRow(record.id);
            if ($row && $row.length) {
                self._applyBudgetRowVisibility($row, record);
            }
        });
    },

    _cpaBudgetBindSectionDrillDown: function () {
        if (!_isBudgetTree(this)) {
            return;
        }
        if (!this._cpaExpandedSections || _.isEmpty(this._cpaExpandedSections)) {
            this._cpaExpandedSections = _cpaLoadExpandedSections(this);
        }
        var self = this;
        this.$el.off('click.cpaBudgetDrill')
            .on('click.cpaBudgetDrill', 'tr.cpa_budget_section_row, tr.o_is_line_section, tr.o_line_section', function (ev) {
                var $t = $(ev.target);
                if ($t.closest('input, select, textarea, button, .custom-control').length) {
                    return;
                }
                ev.preventDefault();
                ev.stopPropagation();
                var $row = $(this);
                _cpaToggleBudgetSectionExpand(self, $row);
            });
    },

    _renderRow: function (record, index) {
        var $row = this._super.apply(this, arguments);
        if (_rowIsSection(record)) {
            $row.addClass('o_is_line_section cpa_budget_section_row');
            if (_rowIsNestedClient(record)) {
                $row.addClass('cpa_budget_nested_client_section');
            }
            $row.find('td.o_handle_cell').removeClass('o_hidden d-none')
                .css({display: 'table-cell', visibility: 'visible', opacity: 1});
            $row.find('.o_row_handle').removeClass('o_hidden d-none')
                .css({display: 'inline-block', visibility: 'visible', opacity: 1});
            if (_isBudgetTree(this)) {
                _cpaForceShowBudgetSectionCells($row);
                $row.find('td[data-name="name"]').removeAttr('colspan');
                // Description column is hidden — show section title (+ task count) in Ledger
                var sectionTitle = _cpaSectionTitleWithCount(this, record);
                var $titleHost = _cpaFindSectionTitleHost($row, this);
                if ($titleHost.length) {
                    _cpaPaintSectionTitle($titleHost, sectionTitle);
                }
                var inProgress = _isInProgressTree(this) || _isDuesTree(this);
                var clearSel = inProgress
                    ? ('td[data-name="partner_id"], td[data-name="partner_display"], ' +
                       'td[data-name="task_name"], td[data-name="task_inv_frequency"], ' +
                       'td[data-name="name"], td[data-name="sr_no"]')
                    : ('td[data-name="partner_id"], td[data-name="partner_display"], ' +
                       'td[data-name="task_id"], td[data-name="task_name"], td[data-name="task_inv_frequency"], ' +
                       'td[data-name="name"], ' +
                       'td[data-name="sr_no"], td[data-name="task_scope_name"], td[data-name="task_status_label"], ' +
                       'td[data-name="date_start"], td[data-name="date_end"], td[data-name="date_deadline"], ' +
                       'td[data-name="user_id"], td[data-name="task_user_id"]');
                $row.find(clearSel).not($titleHost).not('.cpa_budget_section_title_cell').each(function () {
                    $(this).empty()
                        .removeClass('o_invisible_modifier o_hidden d-none')
                        .css({display: '', visibility: 'visible', opacity: 1, fontWeight: ''})
                        .addClass('cpa_budget_section_meta_empty');
                });
                var flagsR = _readBudgetFlags(this);
                var startR = _readBudgetStartMonth(this);
                var spanR = parseInt(flagsR.monthSpan, 10) || 6;
                $row.find('td').each(function () {
                    var name = $(this).attr('data-name') || '';
                    if (_monthFieldHiddenBySpan(name, startR, spanR, this)) {
                        $(this).addClass('o_hidden cpa_budget_month_col_hidden').css({
                            display: 'none', width: 0, maxWidth: 0, padding: 0, border: 'none',
                        });
                        return;
                    }
                    if (AMOUNT_RE.test(name) || name === 'name' ||
                            name === 'task_contract_amount' ||
                            name === 'ledger_name_display' || name === 'actual_cy_account' ||
                            name === 'actual_ly_account_id' || name === 'payment_cyp_account') {
                        $(this).removeClass('o_hidden d-none').css({
                            display: '',
                            visibility: 'visible',
                            opacity: 1,
                        });
                    }
                });
                // Keep name column collapsed (Description removed)
                $row.find('td[data-name="name"]').addClass('o_hidden cpa_budget_month_col_hidden').css({
                    display: 'none', width: 0, maxWidth: 0, padding: 0, border: 'none',
                });
            }
        }
        this._applyBudgetRowVisibility($row, record);
        if (_isBudgetTree(this) && _rowIsSection(record)) {
            $row.find('td[data-name="sr_no"] .o_field_widget, td[data-name="sr_no"] span, td[data-name="sr_no"]')
                .filter('td[data-name="sr_no"]').each(function () {
                    var $td = $(this);
                    $td.find('.o_field_widget, span').text('');
                });
        }
        return $row;
    },

    _render: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (!_isBudgetTree(self) || !self.state || !self.state.data) {
                return;
            }
            if (_cpaBudgetPainting) {
                return;
            }
            _cpaBudgetPainting = true;
            try {
            self._cpaSectionParentMap = _cpaBuildSectionParentMap(self.state.data);
            self._cpaBudgetBindSectionDrillDown();
            if (!self._cpaExpandedSections || _.isEmpty(self._cpaExpandedSections)) {
                self._cpaExpandedSections = _cpaLoadExpandedSections(self);
            }
            _.each(self.state.data, function (record) {
                var $row = self._getRow(record.id);
                if ($row && $row.length) {
                    self._applyBudgetRowVisibility($row, record);
                }
            });
            _cpaPaintSectionAmounts(self);
            _.each(self.state.data, function (record) {
                if (!_rowIsSection(record)) {
                    return;
                }
                var $sec = self._getRow(record.id);
                if ($sec && $sec.length) {
                    _cpaForceShowBudgetSectionCells($sec);
                    var title = _cpaSectionTitleWithCount(self, record);
                    var $host = _cpaFindSectionTitleHost($sec, self);
                    if ($host.length && title) {
                        _cpaPaintSectionTitle($host, title);
                    }
                }
            });
            if (_isInProgressTree(self)) {
                _cpaExpandAllBudgetSections(self);
            }
            _cpaPaintDuesMonthHeader(self);
            _cpaApplyHideZeroFromRecords(self);
            var form = _cpaBudgetFindMisForm(self);
            if (form && !form._cpaBudgetRenderViewDone) {
                _notifyFormMonthSpan(self);
            }
            } finally {
                _cpaBudgetPainting = false;
            }
        });
    },
});

/* Customers / Vendor trees use plain ListRenderer (no section_and_note). */
ListRenderer.include({
    _renderHeaderCell: function (node) {
        var $th = this._super.apply(this, arguments);
        if (_isBudgetTree(this) && node && node.attrs && node.attrs.name) {
            var fname = node.attrs.name;
            if (!$th.attr('data-name')) {
                $th.attr('data-name', fname);
            }
            var flags = _readBudgetFlags(this);
            var start = _readBudgetStartMonth(this);
            var span = parseInt(flags.monthSpan, 10) || 6;
            if (_monthFieldHiddenBySpan(fname, start, span, this)) {
                _cpaSetMonthCellHidden($th[0], true);
            }
        }
        return $th;
    },
    _renderAggregateCells: function (aggregateValues) {
        var $cells = this._super.apply(this, arguments);
        if (_isBudgetTree(this) && this.columns && $cells && $cells.length) {
            _.each(this.columns, function (column, i) {
                if ($cells[i] && column && column.attrs && column.attrs.name) {
                    $cells[i].attr('data-name', column.attrs.name);
                }
            });
        }
        return $cells;
    },
    _render: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (!_isBudgetTree(self) || _cpaBudgetPainting) {
                return;
            }
            var form = _cpaBudgetFindMisForm(self);
            if (form && form._cpaBudgetRenderViewDone) {
                return;
            }
            _notifyFormMonthSpan(self);
        });
    },
});

FormRenderer.include({
    _cpaExpandAllInProgressSections: function () {
        if (!this.state || this.state.model !== 'mis.budget') {
            return;
        }
        var widgets = (this.allFieldWidgets && this.allFieldWidgets[this.state.id]) || [];
        _.each(widgets, function (w) {
            if (!w || !w.renderer || !w.renderer.$el ||
                    !w.renderer.$el.closest('.cpa_budget_tree_in_progress, .cpa_budget_in_progress_page').length) {
                return;
            }
            _cpaExpandAllBudgetSections(w.renderer);
        });
    },

    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (!self.state || self.state.model !== 'mis.budget') {
                return;
            }
            self.$el.addClass('cpa_mis_budget_form');
            self.$('.o_form_sheet_bg').addClass('cpa_mis_budget_sheet_bg');
            self.$('.o_form_sheet').addClass('cpa_mis_budget_sheet');
            self.$el.closest('.o_content').addClass('cpa_mis_budget_content');
            self.$el.closest('.o_action').addClass('cpa_mis_budget_action');
            self.$el.closest('.o_action_manager').addClass('cpa_mis_budget_action_manager');
            self._cpaBudgetBindPanelFill();
            self._cpaBudgetBindKeywordSearch();
            self._cpaBudgetBindGlobalSearch();
            self._cpaBudgetBindTextSize();
            self._cpaBudgetApplyTextSize();
            self._cpaBudgetBindThemeToggle();
            self._cpaBudgetApplyTheme();
            self._cpaBudgetBindFormSectionDrill();
            self._cpaBudgetBindPeriod();
            self._cpaEnsureDefaultPeriod();
            self._cpaApplyPeriodLockState();
            // Single deferred pass for all DOM-heavy work.
            // Capture the paint generation so stale defers are skipped.
            var gen = ++_cpaBudgetPaintGen;
            self._cpaBudgetRenderViewDone = true;
            _.defer(function () {
                if (_cpaBudgetPaintGen !== gen) {
                    return;
                }
                self._cpaBudgetApplyPanelFill();
                self._cpaBudgetApplyTextSize();
                self._cpaBudgetApplyMonthSpan();
                self._cpaBudgetApplyRowFilters();
                self.$('.cpa_budget_tree tbody tr.o_is_line_section, .cpa_budget_tree tbody tr.cpa_budget_section_row')
                    .each(function () {
                        _cpaForceShowBudgetSectionCells($(this));
                    });
                if (self._cpaSyncHeaderButtonsToPage) {
                    self._cpaSyncHeaderButtonsToPage();
                }
                self._cpaBudgetRenderViewDone = false;
            });
        });
    },

    _cpaBudgetThemeKey: function () {
        var id = this.state && (this.state.res_id || (this.state.data && this.state.data.id));
        return 'co_erp_tally.budget_theme_' + (id || 'global');
    },

    _cpaBudgetReadTheme: function () {
        if (document.body.classList.contains('o_erp_services_light_shell')) {
            return 'default';
        }
        if (document.body.classList.contains('o_erp_services_dark_shell')) {
            return 'dark';
        }
        var stored = '';
        try {
            stored = window.localStorage.getItem(this._cpaBudgetThemeKey()) || '';
        } catch (e) {
            stored = '';
        }
        var field = this.state && this.state.data && this.state.data.budget_ui_theme;
        var raw = stored || field || 'default';
        return raw === 'dark' ? 'dark' : 'default';
    },

    _cpaBudgetThemeTargets: function () {
        return this.$el
            .add(this.$el.closest('.o_form_view'))
            .add(this.$el.closest('.o_content'))
            .add(this.$el.closest('.o_action'))
            .add(this.$el.closest('.o_action_manager'));
    },

    _cpaBudgetApplyTheme: function (theme) {
        theme = theme === 'dark' || theme === 'default' ? theme : this._cpaBudgetReadTheme();
        var dark = theme === 'dark';
        this._cpaBudgetThemeTargets()
            .toggleClass('cpa_budget_dark', dark)
            .toggleClass('cpa_budget_default', !dark);
        this.$el.add(this.$el.closest('.o_action'))
            .find('.o_cpabooks_budget_theme_toggle .o_erp_theme_btn')
            .each(function () {
                var isDarkBtn = $(this).attr('data-theme') === 'dark';
                $(this).toggleClass('active', dark ? isDarkBtn : !isDarkBtn);
            });
    },

    _cpaBudgetBindFormSectionDrill: function () {
        var self = this;
        this.$el.off('click.cpaBudgetDrillForm')
            .on('click.cpaBudgetDrillForm',
                '.cpa_budget_tree tr.cpa_budget_section_row, .cpa_budget_tree tr.o_is_line_section',
                function (ev) {
                    var page = '';
                    var $pane = $(this).closest('.tab-pane');
                    if ($pane.length) {
                        page = $pane.attr('data-cpa-page') || $pane.attr('name') || '';
                    }
                    if ($(ev.target).closest('input, select, textarea, button, .custom-control').length) {
                        return;
                    }
                    if (ev.isDefaultPrevented()) {
                        return;
                    }
                    ev.preventDefault();
                    ev.stopPropagation();
                    var $row = $(this);
                    var renderer = null;
                    var widgets = self.allFieldWidgets && self.state && self.allFieldWidgets[self.state.id];
                    _.each(widgets || [], function (w) {
                        if (renderer || !w || !w.renderer || !w.renderer.$el) {
                            return;
                        }
                        if (w.renderer.$el.find($row).length) {
                            renderer = w.renderer;
                        }
                    });
                    if (renderer) {
                        _cpaToggleBudgetSectionExpand(renderer, $row);
                        return;
                    }
                    var opening = !$row.hasClass('cpa_budget_section_expanded');
                    _cpaToggleSectionChildRows($row, opening);
                    if (self._cpaSyncHeaderButtonsToPage) {
                        self._cpaSyncHeaderButtonsToPage();
                    }
                });
    },

    _cpaBudgetBindThemeToggle: function () {
        var $action = this.$el.closest('.o_action');
        $action.find('.o_cpabooks_budget_theme_toggle').remove();
        this.$el.find('.o_cpabooks_budget_theme_toggle').remove();
        this._cpaBudgetApplyTheme();
    },

    _cpaBudgetSearchStorageKey: function () {
        var id = (this.state && this.state.res_id) || 'new';
        return 'cpa_budget_global_kw_' + id;
    },

    _cpaBudgetBindGlobalSearch: function () {
        var $action = this.$el.closest('.o_action');
        var $cp = $action.find('.o_control_panel').first();
        if (!$cp.length) {
            return;
        }
        var $box = $cp.find('.cpa_budget_global_search');
        if (!$box.length) {
            $box = $(
                '<div class="cpa_budget_global_search">' +
                    '<input type="search" class="cpa_budget_global_search_input" ' +
                    'placeholder="Search open tab (task, partner, amount…)" autocomplete="off"/>' +
                '</div>'
            );
            var $top = $cp.find('.o_cp_top').first();
            var $left = $top.find('.o_cp_top_left').first();
            if ($left.length) {
                $left.after($box);
            } else if ($top.length) {
                $top.append($box);
            } else {
                var $buttons = $cp.find('.o_cp_buttons').first();
                if ($buttons.length) {
                    $buttons.before($box);
                } else {
                    $cp.prepend($box);
                }
            }
        }
        var saved = '';
        try {
            saved = window.sessionStorage.getItem(this._cpaBudgetSearchStorageKey()) || '';
        } catch (e) {
            saved = '';
        }
        $box.find('input').val(saved);
        var self = this;
        $action.off('input.cpaBudgetGlobalSearch change.cpaBudgetGlobalSearch')
            .on(
                'input.cpaBudgetGlobalSearch change.cpaBudgetGlobalSearch',
                '.cpa_budget_global_search_input',
                _.debounce(function () {
                    var val = ($(this).val() || '').toString();
                    try {
                        window.sessionStorage.setItem(self._cpaBudgetSearchStorageKey(), val);
                    } catch (e2) {
                        /* ignore */
                    }
                    self._cpaBudgetApplyRowFilters();
                }, 120)
            );
    },

    _cpaBudgetBindTextSize: function () {
        if (this._cpaBudgetTextSizeBound) {
            return;
        }
        this._cpaBudgetTextSizeBound = true;
        var self = this;
        this.$el.off('change.cpaBudgetTextSize')
            .on(
                'change.cpaBudgetTextSize',
                '.cpa_budget_text_size select, .o_field_widget[name="budget_text_size"] select',
                function () {
                    self._cpaBudgetApplyTextSize($(this).val());
                }
            );
    },

    _cpaBudgetApplyTextSize: function (overridePx) {
        if (!this.$el || !this.$el.length) {
            return;
        }
        var span = parseInt(
            (this.state && this.state.data && this.state.data.budget_month_span) || '6',
            10
        ) || 6;
        if (span !== 3 && span !== 6 && span !== 12) {
            span = 6;
        }
        var size = overridePx;
        if (size === undefined || size === null || size === '') {
            size = (this.state && this.state.data && this.state.data.budget_text_size) || '';
        }
        size = String(size).replace(/px$/i, '');
        if (!/^\d+$/.test(size)) {
            size = '8';
        }
        var n = parseInt(size, 10) || 8;
        if (n < 5) {
            n = 5;
        }
        if (n > 20) {
            n = 20;
        }
        size = String(n);
        var px = size + 'px';
        var targets = [
            this.$el,
            this.$el.closest('.o_form_view'),
            this.$el.find('form.cpa_mis_budget_form'),
        ];
        _.each(targets, function ($t) {
            if ($t && $t.length) {
                $t.css({
                    '--cpa-budget-text-size': px,
                    '--cpa-budget-month-header-size': px,
                    '--cpa-budget-amount-size': px,
                });
            }
        });
    },

    _cpaReadPeriodIso: function (name) {
        var found = '';
        var widgets = (this.allFieldWidgets && this.state && this.allFieldWidgets[this.state.id]) || [];
        _.each(widgets, function (w) {
            if (!w || w.name !== name) {
                return;
            }
            found = _cpaIsoFromAny(w.value) || found;
            if (!found && w.$el) {
                found = _cpaIsoFromAny(w.$el.data('value')) ||
                    _cpaIsoFromAny(w.$el.find('input').first().val()) || found;
            }
        });
        if (!found && this.$el) {
            var $w = this.$('.cpa_budget_period_box .o_field_widget[name="' + name + '"]');
            found = _cpaIsoFromAny($w.data('value')) ||
                _cpaIsoFromAny($w.find('input').first().val());
        }
        if (!found && this.state && this.state.data) {
            found = _cpaIsoFromAny(this.state.data[name]);
        }
        return found;
    },

    _cpaBudgetApplyMonthSpan: function () {
        if (!this.state || this.state.model !== 'mis.budget' || !this.$el) {
            return;
        }
        if (this._cpaApplyingMonthSpan) {
            return;
        }
        this._cpaApplyingMonthSpan = true;
        _cpaBudgetPainting = true;
        try {
        var ui = this._cpaGetPageUi ? this._cpaGetPageUi('budget_income') : null;
        var periodFrom = this._cpaReadPeriodIso
            ? this._cpaReadPeriodIso('budget_period_from')
            : (this.state.data && this.state.data.budget_period_from);
        var periodTo = this._cpaReadPeriodIso
            ? this._cpaReadPeriodIso('budget_period_to')
            : (this.state.data && this.state.data.budget_period_to);
        var vis = _visibleMonthsFromPeriod(periodFrom, periodTo);
        var span = parseInt(
            (vis ? _spanFromPeriod(periodFrom, periodTo) : null) ||
            (ui && ui.month_span) ||
            (this.state.data && this.state.data.budget_month_span) ||
            '3',
            10
        ) || 3;
        if (span !== 3 && span !== 6 && span !== 12) {
            span = 3;
        }
        if (vis && this.state.data) {
            this.state.data.budget_month_span = String(span);
            if (this._cpaPutPageUi) {
                this._cpaPutPageUi('budget_income', {month_span: String(span)}, false);
            }
        }
        this.$el.toggleClass('cpa_budget_months_3', span === 3);
        this.$el.toggleClass('cpa_budget_months_6', span === 6);
        this.$el.toggleClass('cpa_budget_months_12', span === 12);
        var folded = ui ? !!ui.fold : !!(this.state.data && this.state.data.budget_fold);
        var groupBy = (ui && ui.group_by) || (this.state.data && this.state.data.budget_line_group_by) || '';
        this.$el.toggleClass('cpa_budget_is_folded', folded);
        this.$el.attr('data-cpa-group-by', groupBy);
        var $form = this.$el.closest('.o_form_view');
        $form.toggleClass('cpa_budget_months_3', span === 3);
        $form.toggleClass('cpa_budget_months_6', span === 6);
        $form.toggleClass('cpa_budget_months_12', span === 12);
        $form.toggleClass('cpa_budget_is_folded', folded);
        $form.attr('data-cpa-group-by', groupBy);
        $form.attr('data-cpa-month-span', String(span));
        this.$el.attr('data-cpa-month-span', String(span));
        var start = this._cpaBudgetReadStartMonth();
        $form.attr('data-cpa-start-month', start);
        this.$el.attr('data-cpa-start-month', start);
        var widths = _cpaBudgetParseWidths(
            this.state.data && this.state.data.budget_tree_col_widths
        );
        var self = this;
        var applyToTree = function ($t) {
            _applyMonthSpanOnTree($t, start, span, vis);
            _equalizeVisibleBudgetColumns($t, widths);
            _cpaBudgetBindColResize($t, self);
        };
        var $trees = this.$('.cpa_budget_tree').filter(function () {
            var $pane = $(this).closest('.tab-pane');
            if ($pane.length && !$pane.hasClass('active')) {
                return false;
            }
            return true;
        });
        $trees.each(function () {
            applyToTree($(this));
        });
        this._cpaBudgetApplyTextSize();
        } finally {
            this._cpaApplyingMonthSpan = false;
            _cpaBudgetPainting = false;
        }
    },

    _cpaSyncPeriodInputs: function (fromStr, toStr) {
        var map = {
            budget_period_from: _cpaMomentFromAny(fromStr),
            budget_period_to: _cpaMomentFromAny(toStr),
        };
        var widgets = (this.allFieldWidgets && this.state && this.allFieldWidgets[this.state.id]) || [];
        _.each(widgets, function (w) {
            if (!w || !map.hasOwnProperty(w.name) || !map[w.name]) {
                return;
            }
            try {
                // DateWidget.getValue() does value.clone() — must stay a Moment.
                w.value = map[w.name];
                if (w.datewidget && typeof w.datewidget.setValue === 'function') {
                    w.datewidget.setValue(map[w.name]);
                }
            } catch (e) { /* keep applying columns even if widget refresh fails */ }
        });
    },

    _cpaApplyPeriodDates: function (fromStr, toStr, span, persist, syncWidgets) {
        if (!this.state || this.state.model !== 'mis.budget') {
            return;
        }
        if (this._cpaApplyingPeriod) {
            return;
        }
        this._cpaApplyingPeriod = true;
        var selfPeriod = this;
        _.defer(function () {
            selfPeriod._cpaApplyingPeriod = false;
        });
        var fromMom = _cpaMomentFromAny(fromStr);
        var toMom = _cpaMomentFromAny(toStr);
        fromStr = _cpaIsoFromAny(fromStr) || fromStr;
        toStr = _cpaIsoFromAny(toStr) || toStr;
        if (span === false || span === undefined || span === null || span === '') {
            span = _spanFromPeriod(fromStr, toStr);
        } else {
            span = String(span);
            if (span !== '3' && span !== '6' && span !== '12') {
                span = _spanFromPeriod(fromStr, toStr);
            }
        }
        if (this.state.data) {
            this.state.data.budget_period_from = fromMom || fromStr;
            this.state.data.budget_period_to = toMom || toStr;
            if (span) {
                this.state.data.budget_month_span = span;
            }
        }
        if (span && this._cpaPutPageUi) {
            this._cpaPutPageUi('budget_income', {month_span: span}, false);
        }
        if (syncWidgets) {
            this._cpaSyncPeriodInputs(fromStr, toStr);
        }
        if (this._cpaSyncHeaderButtonsToPage) {
            this._cpaSyncHeaderButtonsToPage(this._cpaGetPageUi
                ? this._cpaGetPageUi('budget_income') : {month_span: span || '3'});
        }
        var self = this;
        var afterCols = function () {
            self._cpaBudgetApplyMonthSpan();
            if (self._cpaPaintNotebookRelatedButtons) {
                self._cpaPaintNotebookRelatedButtons();
            }
        };
        var refresh = this._cpaRefreshMonthColumnOrder
            ? this._cpaRefreshMonthColumnOrder()
            : Promise.resolve();
        Promise.resolve(refresh).then(afterCols, afterCols);
        if (!persist) {
            return;
        }
        var resId = this.state.res_id || (this.state.data && this.state.data.id);
        if (!resId) {
            return;
        }
        var payload = {
            budget_period_from: fromStr,
            budget_period_to: toStr,
        };
        if (span) {
            payload.budget_month_span = span;
        }
        if (this._cpaPageUi) {
            payload.budget_page_ui_state = JSON.stringify(this._cpaPageUi);
        }
        rpc.query({
            model: 'mis.budget',
            method: 'write',
            args: [[resId], payload],
            kwargs: {context: {skip_income_freq_reorg: true}},
        }).guardedCatch(function () { /* keep UI even if write fails */ });
    },

    _cpaResetPeriodClient: function () {
        this._cpaUnlockPeriodDates();
        var range = _cpaDefaultPeriod();
        this._cpaApplyPeriodDates(range.from, range.to, '3', true, true);
        this._cpaFocusPeriodFrom();
    },

    _cpaUnlockPeriodDates: function () {
        if (!this.$el) {
            return;
        }
        this._cpaPeriodUnlocked = true;
        this._cpaSetPeriodWidgetsEditable(true);
    },

    _cpaApplyPeriodLockState: function () {
        if (!this.$el) {
            return;
        }
        this._cpaPeriodUnlocked = this.mode === 'edit';
        this._cpaSetPeriodWidgetsEditable(this.mode === 'edit');
    },

    _cpaSetPeriodWidgetsEditable: function (editable) {
        var $box = this.$('.cpa_budget_period_box');
        $box.toggleClass('cpa_budget_period_unlocked', !!editable);
    },

    _cpaFocusPeriodFrom: function () {
        var $box = this.$('.cpa_budget_period_box');
        _.defer(function () {
            var $input = $box.find('.o_field_widget[name="budget_period_from"] input').first();
            if ($input.length) {
                $input.focus();
            }
        });
    },

    _cpaRefreshMonthColumnOrder: function () {
        var parent = this.getParent && this.getParent();
        var guard = 0;
        while (parent && guard < 8) {
            if (parent._cpabooksRefreshBudgetMonthColumns) {
                return parent._cpabooksRefreshBudgetMonthColumns() || Promise.resolve();
            }
            parent = parent.getParent && parent.getParent();
            guard += 1;
        }
        return Promise.resolve();
    },

    _cpaBudgetBindPeriod: function () {
        // Date widgets already notify via field_changed. Do not bind
        // changeDate/hide/blur — that races DateWidget.getValue().clone().
        this.$('.cpa_budget_period_box')
            .off('change.cpaPeriod changeDate.cpaPeriod blur.cpaPeriod');
    },

    _cpaEnsureDefaultPeriod: function () {
        if (!this.state || !this.state.data) {
            return;
        }
        if (this.state.data.budget_period_from && this.state.data.budget_period_to) {
            return;
        }
        var range = _cpaDefaultPeriod();
        this._cpaApplyPeriodDates(range.from, range.to, '3', true, true);
    },

    _cpaSetMonthSpanClient: function (span) {
        if (!this.state || this.state.model !== 'mis.budget') {
            return;
        }
        span = String(span || '');
        if (span !== '3' && span !== '6' && span !== '12') {
            return this._cpaCycleMonthSpanClient();
        }
        var range = _cpaPeriodForSpan(span);
        this._cpaApplyPeriodDates(range.from, range.to, span, true, true);
    },

    _cpaCycleMonthSpanClient: function () {
        if (!this.state || this.state.model !== 'mis.budget') {
            return;
        }
        var ui = this._cpaGetPageUi ? this._cpaGetPageUi('budget_income') : {};
        var cur = String((ui && ui.month_span) ||
            (this.state.data && this.state.data.budget_month_span) || '3');
        var cycle = {'3': '6', '6': '12', '12': '3'};
        if (!cycle[cur]) {
            cur = '3';
        }
        this._cpaSetMonthSpanClient(cycle[cur]);
    },

    _cpaClubHasVisibleTasks: function ($pane) {
        $pane = $pane && $pane.length ? $pane : this.$('.o_notebook .tab-pane.active');
        if (!$pane || !$pane.length) {
            return false;
        }
        var visible = false;
        $pane.find('.cpa_budget_tree tbody tr.o_data_row').each(function () {
            var $row = $(this);
            if ($row.hasClass('o_is_line_section') ||
                    $row.hasClass('cpa_budget_section_row') ||
                    $row.hasClass('o_line_section')) {
                return;
            }
            if ($row.hasClass('cpa_budget_row_hidden') ||
                    $row.hasClass('o_hidden') ||
                    $row.hasClass('cpa_budget_zero_hidden') ||
                    $row.hasClass('cpa_budget_keyword_hidden')) {
                return;
            }
            if ($row.css('display') === 'none') {
                return;
            }
            visible = true;
            return false;
        });
        return visible;
    },
    _cpaSetAllClubSectionsExpanded: function (open, page) {
        page = page || (this._cpaGetActiveNotebookPage && this._cpaGetActiveNotebookPage()) || 'budget_income';
        var $pane = this.$(
            '.tab-pane[name="' + page + '"], .tab-pane[data-cpa-page="' + page + '"]'
        ).first();
        if (!$pane.length) {
            $pane = this.$('.o_notebook .tab-pane.active');
        }
        $pane.find(
            '.cpa_budget_tree tbody tr.cpa_budget_section_row, ' +
            '.cpa_budget_tree tbody tr.o_is_line_section, ' +
            '.cpa_budget_tree tbody tr.o_line_section'
        ).each(function () {
            _cpaToggleSectionChildRows($(this), open);
        });
        var paneEl = $pane[0];
        var widgets = (this.allFieldWidgets && this.state && this.allFieldWidgets[this.state.id]) || [];
        _.each(widgets, function (w) {
            var r = w && w.renderer;
            if (!r || !r.$el || !r.$el.length) {
                return;
            }
            var $host = r.$el.closest('.tab-pane');
            if (!$host.length || $host[0] !== paneEl) {
                return;
            }
            r._cpaExpandedSections = {};
            if (open && r.state && r.state.data) {
                _.each(r.state.data, function (rec) {
                    if (rec && rec.data && rec.data.display_type === 'line_section') {
                        r._cpaExpandedSections[String(rec.id || rec.data.id || '')] = true;
                    }
                });
            }
            if (r._cpaBudgetRefreshRowVisibility) {
                r._cpaBudgetRefreshRowVisibility();
            }
            _cpaSaveExpandedSections(r);
        });
    },
    _cpaToggleFoldClient: function () {
        if (!this.state || this.state.model !== 'mis.budget') {
            return;
        }
        var page = (this._cpaGetActiveNotebookPage && this._cpaGetActiveNotebookPage()) || 'budget_income';
        var $pane = this.$('.o_notebook .tab-pane.active');
        var currentlyExpanded = this._cpaClubHasVisibleTasks($pane);
        var folded = currentlyExpanded;
        if (this._cpaPutPageUi) {
            this._cpaPutPageUi(page, {
                fold: folded,
                show_lines: !folded,
            }, false);
        }
        if (this.state.data && (page === 'budget_income' || page === 'budget_expense')) {
            this.state.data.budget_fold = folded;
            this.state.data.show_budget_detail_lines = !folded;
        }
        this.$el.toggleClass('cpa_budget_is_folded', folded);
        this.$el.closest('.o_form_view').toggleClass('cpa_budget_is_folded', folded);
        this._cpaSetAllClubSectionsExpanded(!folded, page);
        if (this._cpaApplyPerPaneFold) {
            this._cpaApplyPerPaneFold(page);
        }
        var widgets = (this.allFieldWidgets && this.state && this.allFieldWidgets[this.state.id]) || [];
        _.each(widgets, function (w) {
            if (!w || !w.renderer || !w.renderer._cpaBudgetRefreshRowVisibility || !w.renderer.$el) {
                return;
            }
            if (!w.renderer.$el.closest(
                    '.tab-pane[name="' + page + '"], .tab-pane[data-cpa-page="' + page + '"]'
                    ).length) {
                return;
            }
            w.renderer._cpaBudgetRefreshRowVisibility();
        });
        if (this._cpaBudgetApplyRowFilters) {
            this._cpaBudgetApplyRowFilters();
        }
        if (this._cpaSyncHeaderButtonsToPage) {
            this._cpaSyncHeaderButtonsToPage(this._cpaGetPageUi
                ? this._cpaGetPageUi(page) : {fold: folded, show_lines: !folded});
        }
        var resId = this.state.res_id || (this.state.data && this.state.data.id);
        if (resId) {
            var payload = {};
            if (page === 'budget_income' || page === 'budget_expense') {
                payload.budget_fold = folded;
                payload.show_budget_detail_lines = !folded;
            }
            if (this._cpaPageUi) {
                payload.budget_page_ui_state = JSON.stringify(this._cpaPageUi);
            }
            if (!_.isEmpty(payload)) {
                rpc.query({
                    model: 'mis.budget',
                    method: 'write',
                    args: [[resId], payload],
                    kwargs: {context: {skip_income_freq_reorg: true}},
                }).guardedCatch(function () { /* keep UI even if write fails */ });
            }
        }
    },

    _cpaBudgetBindKeywordSearch: function () {
        if (this._cpaBudgetKeywordBound) {
            return;
        }
        this._cpaBudgetKeywordBound = true;
        var self = this;
        this.$el.off('input.cpaBudgetKw change.cpaBudgetKw')
            .on(
                'input.cpaBudgetKw change.cpaBudgetKw',
                '.cpa_budget_keyword_search input, .cpa_budget_keyword_bar input, .cpa_budget_global_search_input',
                _.debounce(function () {
                    self._cpaBudgetApplyRowFilters();
                }, 120)
            );
        this.$el.off('shown.bs.tab.cpaBudgetKw')
            .on('shown.bs.tab.cpaBudgetKw', 'a[data-toggle="tab"]', function () {
                _.defer(function () {
                    self._cpaBudgetApplyMonthSpan();
                    self._cpaBudgetApplyRowFilters();
                    if (self._cpaSyncHeaderButtonsToPage) {
                        self._cpaSyncHeaderButtonsToPage();
                    }
                });
            });
        this.$el.off('change.cpaBudgetHidePast')
            .on('change.cpaBudgetHidePast', '.o_field_widget[name="forecast_mon_cy"] select', function () {
                _.defer(function () {
                    self._cpaBudgetApplyMonthSpan();
                    self._cpaBudgetApplyRowFilters();
                });
            });
    },

    _cpaBudgetMonthKeysFromStart: function (start) {
        var keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun',
            'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
        var idx = keys.indexOf(start || 'jan');
        if (idx < 0) {
            idx = 0;
        }
        // Current + future = Start Month through December (calendar).
        // Past = January through month before Start Month.
        return {
            currentFuture: keys.slice(idx),
            past: keys.slice(0, idx),
        };
    },

    _cpaBudgetReadStartMonth: function () {
        var from = this.state && this.state.data && this.state.data.budget_period_from;
        var d = _parseCpaDate(from);
        if (d) {
            var keys = ['jan', 'feb', 'mar', 'apr', 'may', 'jun',
                'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
            return keys[d.getMonth()];
        }
        var raw = '';
        if (this.state && this.state.data && this.state.data.forecast_mon_cy) {
            raw = this.state.data.forecast_mon_cy;
        } else {
            var $wrap = this.$('.o_field_widget[name="forecast_mon_cy"]').first();
            var $sel = $wrap.find('select');
            if ($sel.length && $sel.val()) {
                raw = $sel.val();
            }
        }
        return _normalizeMonthKey(raw || 'jan');
    },

    _cpaBudgetCellAmount: function ($td) {
        if (!$td || !$td.length) {
            return 0;
        }
        var $input = $td.find('input');
        var raw = $input.length ? $input.val() : $td.text();
        raw = (raw || '').toString().replace(/,/g, '').replace(/[^\d.\-]/g, '').trim();
        if (!raw) {
            return 0;
        }
        var n = parseFloat(raw);
        return isNaN(n) ? 0 : n;
    },

    _cpaBudgetRowMonthAmounts: function ($row, $tree) {
        var amounts = {};
        var re = /_(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)$/;
        var self = this;
        $row.find('td[data-name], td[data-cpa-note-field]').each(function () {
            var name = $(this).attr('data-name') || $(this).attr('data-cpa-note-field') || '';
            var m = name.match(re);
            if (!m) {
                return;
            }
            amounts[m[1]] = self._cpaBudgetCellAmount($(this));
        });
        if (!$tree || !$tree.length) {
            return amounts;
        }
        var $ths = $tree.find('thead th');
        var $tds = $row.children('td');
        $ths.each(function (idx) {
            var $th = $(this);
            var $td = $tds.eq(idx);
            var name = ($th.attr('data-name') || $td.attr('data-name') || $td.attr('data-cpa-note-field') || '');
            var m = name.match(re);
            if (!m) {
                return;
            }
            if ($th.hasClass('cpa_budget_month_col_hidden') || $td.hasClass('cpa_budget_month_col_hidden')) {
                return;
            }
            if (amounts[m[1]] === undefined) {
                amounts[m[1]] = self._cpaBudgetCellAmount($td);
            }
        });
        return amounts;
    },

    _cpaBudgetRowHasKeysAmount: function (amounts, keys) {
        for (var i = 0; i < keys.length; i++) {
            if (Math.abs(amounts[keys[i]] || 0) > 0.0000001) {
                return true;
            }
        }
        return false;
    },

    _cpaBudgetReadKeyword: function () {
        var $g = this.$el.closest('.o_action').find('.cpa_budget_global_search_input').first();
        if ($g.length) {
            return ($g.val() || '').toString();
        }
        var $input = this.$('.cpa_budget_keyword_bar input, .cpa_budget_keyword_search input').first();
        if ($input.length) {
            return ($input.val() || '').toString();
        }
        if (this.state && this.state.data) {
            return (this.state.data.budget_keyword_search || '').toString();
        }
        return '';
    },

    _cpaBudgetClearKeywordFilter: function (applyNow) {
        if (!this.$el) {
            return;
        }
        this.$el.closest('.o_action').find('.cpa_budget_global_search_input').val('');
        this.$('.cpa_budget_keyword_bar input, .cpa_budget_keyword_search input').val('');
        if (this.state && this.state.data) {
            this.state.data.budget_keyword_search = '';
        }
        if (applyNow && this._cpaBudgetApplyRowFilters) {
            this._cpaBudgetApplyRowFilters();
        }
    },

    _cpaBudgetTextMatchesKw: function (text, tokens) {
        if (!tokens.length) {
            return true;
        }
        var hay = (text || '').replace(/\s+/g, ' ').toLowerCase();
        for (var i = 0; i < tokens.length; i++) {
            if (hay.indexOf(tokens[i]) === -1) {
                return false;
            }
        }
        return true;
    },

    _cpaBudgetApplyRowFilters: function () {
        if (!this.state || this.state.model !== 'mis.budget' || !this.$el) {
            return;
        }
        if (this._cpaApplyingRowFilters) {
            return;
        }
        this._cpaApplyingRowFilters = true;
        _cpaBudgetPainting = true;
        try {
        var kw = this._cpaBudgetReadKeyword().trim().toLowerCase();
        var tokens = _.filter(kw.split(/\s+/), Boolean);

        var hideZero = !!(this.state.data && this.state.data.budget_hide_past);
        var startKey = this._cpaBudgetReadStartMonth();
        var span = parseInt(
            (this.state.data && this.state.data.budget_month_span) || '3', 10
        ) || 3;
        var vis = _visibleMonthsFromPeriod(
            this.state.data && this.state.data.budget_period_from,
            this.state.data && this.state.data.budget_period_to
        );
        var displayedKeys = _displayedCyMonthKeys(startKey, span, vis);
        var self = this;

        this.$('.o_notebook .tab-pane').each(function () {
            var $pane = $(this);
            var page = ($pane.attr('data-cpa-page') || $pane.attr('name') || '').toString();
            var ui = self._cpaGetPageUi ? self._cpaGetPageUi(page) : null;
            var paneHideZero = !!(hideZero || (ui && ui.hide_zero));
            var paneSpan = ui ? (parseInt(ui.month_span, 10) || span) : span;
            var paneKeys = _displayedCyMonthKeys(startKey, paneSpan, vis);
            var paneKw = $pane.hasClass('active') ? tokens : [];
            self._cpaBudgetFilterPaneRows($pane, paneKw, paneHideZero, paneKeys);
        });

        var hideZeroHint = 'Lines with no amount in the visible month columns are hidden (Cont. Amount / Total ignored).';
        this.$('.cpa_budget_hide_past_btn').attr('title', hideZeroHint);
        var $activePane = this.$('.o_notebook .tab-pane.active');
        $activePane.find('.cpa_section_title').attr('title', hideZero ? hideZeroHint : null);
        $activePane.find('tr.cpa_summary_drill, tr.cpa_summary_short_excess').each(function () {
            var $row = $(this);
            $row.toggleClass(
                'cpa_budget_keyword_hidden',
                !!(tokens.length && !self._cpaBudgetTextMatchesKw($row.text(), tokens))
            );
        });
        $activePane.find('details.cpa_fd_group').each(function () {
            var $row = $(this);
            $row.toggleClass(
                'cpa_budget_keyword_hidden',
                !!(tokens.length && !self._cpaBudgetTextMatchesKw($row.text(), tokens))
            );
        });
        if (!tokens.length) {
            $activePane.find('tr.cpa_summary_drill, tr.cpa_summary_short_excess, details.cpa_fd_group')
                .removeClass('cpa_budget_keyword_hidden');
        }
        if (this._cpaSyncHeaderButtonsToPage) {
            this._cpaSyncHeaderButtonsToPage();
        }
        } finally {
            this._cpaApplyingRowFilters = false;
            _cpaBudgetPainting = false;
        }
    },

    _cpaBudgetRendererForTree: function ($tree) {
        var widgets = (this.allFieldWidgets && this.state && this.allFieldWidgets[this.state.id]) || [];
        var found = null;
        var node = $tree && $tree[0];
        _.each(widgets, function (w) {
            if (found || !w || !w.renderer || !w.renderer.$el || !w.renderer.$el.length) {
                return;
            }
            var el = w.renderer.$el[0];
            if (el === node || $.contains(el, node) || $.contains(node, el)) {
                found = w.renderer;
            }
        });
        return found;
    },

    _cpaBudgetRestoreSectionTitles: function ($tree) {
        var renderer = this._cpaBudgetRendererForTree($tree);
        if (!renderer || !renderer.state || !renderer.state.data) {
            return;
        }
        _cpaPaintSectionAmounts(renderer);
        _.each(renderer.state.data, function (record) {
            if (!_rowIsSection(record)) {
                return;
            }
            var $sec = renderer._getRow(record.id);
            if (!$sec || !$sec.length) {
                return;
            }
            var title = _cpaSectionTitleWithCount(renderer, record);
            var $host = _cpaFindSectionTitleHost($sec, renderer);
            if ($host.length && title) {
                _cpaPaintSectionTitle($host, title);
            }
        });
    },

    _cpaBudgetRefreshTreeAmounts: function ($tree, onlyVisible) {
        if (!$tree || !$tree.length || $tree.data('cpaRefreshingAmounts')) {
            return;
        }
        $tree.data('cpaRefreshingAmounts', true);
        try {
        var self = this;
        var amtRe = /(_jan|_feb|_mar|_apr|_may|_jun|_jul|_aug|_sep|_oct|_nov|_dec|_ytd|_total|task_contract_amount)$/;
        var $rows = $tree.find('tbody tr.o_data_row');
        var $section = null;
        var sums = {};
        var childCount = 0;
        var footerSums = {};
        var includeRow = function ($row) {
            if (_cpaRowIsSectionDom($row)) {
                return false;
            }
            if (!onlyVisible) {
                return true;
            }
            return $row.data('cpaKwMatch') !== false &&
                $row.data('cpaZeroMatch') !== false &&
                !$row.hasClass('cpa_budget_keyword_hidden') &&
                !$row.hasClass('cpa_budget_zero_hidden');
        };
        var addRow = function ($row, bucket) {
            $row.find('td[data-name]').each(function () {
                var name = $(this).attr('data-name') || '';
                if (!amtRe.test(name)) {
                    return;
                }
                bucket[name] = (bucket[name] || 0) + self._cpaBudgetCellAmount($(this));
            });
        };
        var paint = function ($sec, bucket, n) {
            if (!$sec || !$sec.length) {
                return;
            }
            $sec.find('td[data-name]').each(function () {
                var name = $(this).attr('data-name') || '';
                if (!amtRe.test(name)) {
                    return;
                }
                _cpaSetAmountCell($(this), bucket[name] || 0);
            });
            if (onlyVisible) {
                var $text = $sec.find('.cpa_budget_section_title_text').first();
                if ($text.length) {
                    var raw = ($text.text() || '').replace(/\s*\(\d+\)\s*$/, '').trim();
                    if (n > 0) {
                        raw = raw + ' (' + n + ')';
                    }
                    $text.text(raw);
                    $text.attr('title', raw);
                }
            }
        };
        $rows.each(function () {
            var $row = $(this);
            if (_cpaRowIsSectionDom($row)) {
                paint($section, sums, childCount);
                $section = $row;
                sums = {};
                childCount = 0;
                return;
            }
            if (!includeRow($row)) {
                return;
            }
            addRow($row, sums);
            addRow($row, footerSums);
            childCount += 1;
        });
        paint($section, sums, childCount);
        var $ths = $tree.find('thead tr').first().children('th');
        var $ftds = $tree.find('tfoot tr').first().children('td');
        var offset = $ftds.length - $ths.length;
        if (offset < 0) {
            offset = 0;
        }
        $ths.each(function (i) {
            var name = $(this).attr('data-name') || '';
            if (!amtRe.test(name)) {
                return;
            }
            var $td = $ftds.eq(i + offset);
            if (!$td.length) {
                $td = $tree.find('tfoot td[data-name="' + name + '"]');
            } else if ($td.attr('data-name') !== name) {
                $td.attr('data-name', name);
            }
            if ($td.length) {
                _cpaSetAmountCell($td, footerSums[name] || 0);
            }
        });
        } finally {
            $tree.removeData('cpaRefreshingAmounts');
        }
    },

    _cpaBudgetRevealFilterHits: function ($tree, tokens, renderer) {
        var $rows = $tree.find('tbody tr.o_data_row');
        var $section = null;
        var hits = 0;
        var flush = function () {
            if (!$section || !$section.length) {
                return;
            }
            if (hits > 0) {
                $section.removeClass('cpa_budget_keyword_hidden cpa_budget_zero_hidden');
                $section.css('display', '');
                $section.show();
                // Search must open the group so matching tasks are actually visible.
                if (tokens.length) {
                    if (renderer) {
                        var info = _cpaSectionRecordFromRow(renderer, $section);
                        renderer._cpaExpandedSections = renderer._cpaExpandedSections || {};
                        if (info.sectionId) {
                            renderer._cpaExpandedSections[info.sectionId] = true;
                        }
                    }
                    _cpaToggleSectionChildRows($section, true);
                }
            } else if (tokens.length) {
                $section.addClass('cpa_budget_keyword_hidden');
                $section.hide();
            } else {
                $section.addClass('cpa_budget_zero_hidden');
                $section.hide();
            }
        };
        $rows.each(function () {
            var $row = $(this);
            if (_cpaRowIsSectionDom($row)) {
                flush();
                $section = $row;
                hits = 0;
                return;
            }
            if ($row.data('cpaKwMatch') && $row.data('cpaZeroMatch')) {
                hits += 1;
            }
        });
        flush();
    },

    _cpaBudgetFilterPaneRows: function ($pane, tokens, hideZero, displayedKeys) {
        var self = this;
        tokens = tokens || [];
        displayedKeys = displayedKeys || [];
        $pane.find('.cpa_budget_tree').each(function () {
            var $tree = $(this);
            var applyHideZero = hideZero && _treeIsBudgetCyZeroFilter($tree);
            var $rows = $tree.find('tbody tr.o_data_row');

            $rows.each(function () {
                var $row = $(this);
                var hideKw = false;
                var hideZeroLine = false;

                if (tokens.length) {
                    if (!self._cpaBudgetTextMatchesKw($row.text(), tokens)) {
                        hideKw = true;
                    }
                }

                var isSection = $row.hasClass('o_is_line_section') ||
                    $row.hasClass('cpa_budget_section_row') ||
                    $row.hasClass('o_line_section');
                if (!hideKw && applyHideZero && !isSection) {
                    var amounts = self._cpaBudgetRowMonthAmounts($row, $tree);
                    var hasDisplayed = false;
                    var m;
                    var key;
                    var $td;
                    for (m = 0; m < displayedKeys.length; m++) {
                        key = displayedKeys[m];
                        $td = $row.find(
                            'td[data-name$="_' + key + '"], td[data-cpa-note-field$="_' + key + '"]'
                        ).filter(function () {
                            return !$(this).hasClass('cpa_budget_month_col_hidden');
                        }).first();
                        if ($td.length) {
                            if (Math.abs(self._cpaBudgetCellAmount($td)) > 0.0001) {
                                hasDisplayed = true;
                                break;
                            }
                        } else if (Math.abs(amounts[key] || 0) > 0.0001) {
                            hasDisplayed = true;
                            break;
                        }
                    }
                    hideZeroLine = !hasDisplayed;
                }

                $row.toggleClass('cpa_budget_keyword_hidden', hideKw);
                if (applyHideZero) {
                    _cpaSetRowZeroHidden($row, hideZeroLine);
                } else {
                    _cpaSetRowZeroHidden($row, false);
                }
                $row.data('cpaKwMatch', !hideKw);
            });

            if (!tokens.length && !hideZero) {
                $rows.removeClass('cpa_budget_keyword_hidden cpa_budget_zero_hidden');
                $rows.each(function () {
                    var $row = $(this);
                    if (!$row.hasClass('cpa_budget_row_hidden')) {
                        $row.css('display', '');
                        $row.show();
                    }
                });
                self._cpaBudgetRestoreSectionTitles($tree);
                self._cpaBudgetRefreshTreeAmounts($tree, false);
                return;
            }

            var renderer = self._cpaBudgetRendererForTree($tree);
            self._cpaBudgetRevealFilterHits($tree, tokens, renderer);
            self._cpaBudgetRefreshTreeAmounts($tree, true);
        });
    },

    // Backwards-compatible alias
    _cpaBudgetApplyKeywordFilter: function () {
        return this._cpaBudgetApplyRowFilters();
    },

    _cpaBudgetBindPanelFill: function () {
        if (this._cpaBudgetPanelFillBound) {
            return;
        }
        this._cpaBudgetPanelFillBound = true;
        var self = this;
        $(window).off('resize.cpaBudgetPanelFill').on(
            'resize.cpaBudgetPanelFill',
            _.debounce(function () {
                self._cpaBudgetApplyPanelFill();
            }, 80)
        );
        this.$el.off('shown.bs.tab.cpaBudgetPanelFill')
            .on('shown.bs.tab.cpaBudgetPanelFill', 'a[data-toggle="tab"]', function () {
                _.defer(function () {
                    self._cpaBudgetApplyPanelFill();
                    self._cpaBudgetApplyMonthSpan();
                    self._cpaBudgetApplyRowFilters();
                });
            });
    },

    _cpaBudgetClearPanelFillStyles: function () {
        this.$('.cpa_budget_o2m_income, .cpa_budget_o2m_expense').each(function () {
            var $panel = $(this);
            $panel.removeClass('cpa_budget_panel_fill');
            $panel.find('.o_list_view, .table-responsive, .cpa_budget_tree').each(function () {
                this.style.removeProperty('max-height');
                this.style.removeProperty('min-height');
                this.style.removeProperty('height');
                this.style.removeProperty('overflow');
                this.style.removeProperty('overflow-x');
                this.style.removeProperty('overflow-y');
            });
        });
        this.$el.removeClass(
            'cpa_budget_focus_income cpa_budget_focus_expense cpa_budget_focus_both'
        );
    },

    _cpaBudgetApplyPanelFill: function () {
        if (!this.state || this.state.model !== 'mis.budget' || !this.$el || !this.$el.length) {
            return;
        }
        var focus = this.state.data && this.state.data.budget_panel_focus;
        this._cpaBudgetClearPanelFillStyles();
        if (focus === 'income') {
            this.$el.addClass('cpa_budget_focus_income');
        } else if (focus === 'expense') {
            this.$el.addClass('cpa_budget_focus_expense');
        } else {
            this.$el.addClass('cpa_budget_focus_both');
            return;
        }

        var sel = focus === 'income' ? '.cpa_budget_o2m_income' : '.cpa_budget_o2m_expense';
        var $pane = this.$('.o_notebook .tab-pane.active');
        var $panel = $pane.find(sel).not('.o_invisible_modifier').filter(':visible').first();
        if (!$panel.length) {
            $panel = this.$(sel).not('.o_invisible_modifier').filter(':visible').first();
        }
        if (!$panel.length) {
            return;
        }

        $panel.addClass('cpa_budget_panel_fill');

        // No INNER scrollbars at all: grow with rows; fit width (CSS shrinks columns).
        // Outer page (.o_content) may still scroll — that is OK.
        var $nodes = $panel.add(
            $panel.find('.o_field_one2many, .o_list_view, .table-responsive, .cpa_budget_tree, .o_list_table')
        );
        $nodes.each(function () {
            var el = this;
            el.style.setProperty('max-height', 'none', 'important');
            el.style.setProperty('min-height', '0', 'important');
            el.style.setProperty('height', 'auto', 'important');
            el.style.setProperty('max-width', '100%', 'important');
            el.style.setProperty('overflow', 'visible', 'important');
            el.style.setProperty('overflow-x', 'visible', 'important');
            el.style.setProperty('overflow-y', 'visible', 'important');
        });

        // Nudge content up slightly so more lines start near the top
        var $content = this.$el.closest('.o_content');
        if ($content.length && $panel.offset() && $content.offset()) {
            var delta = $panel.offset().top - $content.offset().top - 4;
            if (delta > 8) {
                $content.scrollTop(Math.max(0, $content.scrollTop() + delta));
            }
        }
    },
});

});

