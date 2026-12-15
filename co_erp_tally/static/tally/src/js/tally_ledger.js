odoo.define('co_erp_tally.tally.ledger', function (require) {
'use strict';

var FormController = require('web.FormController');
var FormRenderer = require('web.FormRenderer');
var ListController = require('web.ListController');

var MODEL = 'tally.ledger.report';

function esc(text) {
    return String(text || '').replace(/[&<>"']/g, function (c) {
        return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
}

function rowSearchText(row) {
    return [
        row.name,
        row.label,
        row.company_short,
        row.tag,
    ].join(' ').toLowerCase();
}

function fitTextToWidth($el, maxWidth, maxSize, minSize) {
    maxSize = maxSize || 13;
    minSize = minSize || 9;
    var text = $el.text();
    $el.css('font-size', maxSize + 'px');
    if (!text || maxWidth <= 0) {
        return;
    }
    var probe = document.createElement('span');
    probe.style.visibility = 'hidden';
    probe.style.position = 'absolute';
    probe.style.whiteSpace = 'nowrap';
    probe.style.font = window.getComputedStyle($el[0]).font;
    document.body.appendChild(probe);
    var size;
    for (size = maxSize; size >= minSize; size--) {
        probe.style.fontSize = size + 'px';
        probe.textContent = text;
        if (probe.offsetWidth <= maxWidth) {
            break;
        }
    }
    document.body.removeChild(probe);
    $el.css('font-size', size + 'px');
}

function filterItems(items, term) {
    term = String(term || '').trim().toLowerCase();
    if (!term) {
        return items.slice();
    }
    var tokens = term.split(/\s+/).filter(Boolean);
    return items.filter(function (row) {
        var hay = rowSearchText(row);
        return tokens.every(function (tok) {
            return hay.indexOf(tok) !== -1;
        });
    });
}

function m2oValue(field) {
    if (!field) {
        return null;
    }
    if (Array.isArray(field)) {
        return {id: field[0], name: field[1] || ''};
    }
    if (field.id) {
        return {
            id: field.id,
            name: field.display_name || field.name || '',
        };
    }
    return null;
}

var TALLY_LEDGER_LAST_KEY = 'cpabooks_tally_last_ledger';

FormRenderer.include({
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self._cpaTallyLedgerSetup();
        });
    },

    _cpaTallyLedgerSetup: function () {
        if (!this.state || this.state.model !== MODEL) {
            return;
        }
        var $form = this.$el;
        $form.addClass('o_tally_ledger_form');
        this.$el.off('.tallyLedger');
        this._cpaTallyLedgerRememberCurrent();
        this._cpaTallyLedgerBindSearch();
        this._cpaTallyLedgerBindVouchers();
        this._cpaTallyCaExpBind();
        this._cpaTallyComboBind();
        if (this.$el.find('.cpa_tally_period_fold_toggle').length) {
            this._cpaTallyPeriodFoldAll(false);
        }
    },

    _cpaTallyTableSyncSelAll: function (key) {
        var $checks = this.$el.find(
            'tr.cpa_tally_table_vch[data-expand="' + key + '"] input.cpa_tally_vch_check'
        );
        var $all = this.$el.find('.cpa_tally_table_sel_all[data-expand="' + key + '"]');
        var allChecked = $checks.length > 0 &&
            $checks.filter(':checked').length === $checks.length;
        $all.toggleClass('is-all-selected', allChecked);
    },

    _cpaTallyUncheckOtherTables: function ($table) {
        if (!$table || !$table.length) {
            return;
        }
        this.$el.find('table.cpa_tally_matrix_table').not($table).find(
            'input.cpa_tally_vch_check'
        ).prop('checked', false);
    },

    _cpaTallyVisibleVchChecks: function ($root) {
        return ($root || this.$el).find('input.cpa_tally_vch_check:checked').filter(function () {
            return !$(this).closest('tr.cpa_tally_table_vch').hasClass('o-tally-fold-collapsed');
        });
    },

    _cpaTallyCollectDeleteMoveIds: function () {
        var ids = [];
        var seen = {};
        var $el = this.$el;
        function addId(raw) {
            var moveId = parseInt(raw, 10);
            if (!moveId || seen[moveId]) {
                return;
            }
            seen[moveId] = true;
            ids.push(moveId);
        }
        $el.find('input.cpa_tally_parent_del_check:checked').each(function () {
            var key = $(this).attr('data-expand') ||
                $(this).closest('tr.cpa_tally_table_parent').attr('data-expand');
            if (!key) {
                return;
            }
            $el.find('tr.cpa_tally_table_vch[data-expand="' + key + '"] input.cpa_tally_vch_check')
                .each(function () {
                    addId($(this).attr('data-move-id'));
                });
        });
        this._cpaTallyVisibleVchChecks().each(function () {
            addId($(this).attr('data-move-id'));
        });
        return ids;
    },

    _cpaTallyTableExpandAll: function ($table) {
        $table.find('tr.cpa_tally_table_parent').addClass('is-expanded');
        $table.find('tr.cpa_tally_table_vch').removeClass('o-tally-fold-collapsed');
    },

    _cpaTallyPeriodFoldSyncButton: function () {
        var $btn = this.$el.find('.cpa_tally_period_fold_toggle');
        if (!$btn.length) {
            return;
        }
        var $table = this.$el.find('table.cpa_tally_ledger_vch_table');
        var expanded = $table.find('tr.o-tally-fold-month.is-expanded').length > 0;
        $btn.text(expanded ? 'Fold' : 'Expand');
        $btn.attr('data-state', expanded ? 'expanded' : 'collapsed');
    },

    _cpaTallyPeriodFoldAll: function (expand) {
        var $table = this.$el.find('table.cpa_tally_ledger_vch_table');
        if (!$table.length) {
            return;
        }
        $table.find('tr.o-tally-fold-month').toggleClass('is-expanded', !!expand);
        $table.find('tr.o-tally-fold-detail').toggleClass('o-tally-fold-collapsed', !expand);
        this._cpaTallyPeriodFoldSyncButton();
    },

    _cpaTallyComboBind: function () {
        var self = this;
        var $wrap = this.$el.find('.cpa_tally_combo_inline');
        if (!$wrap.length) {
            return;
        }
        var $input = $wrap.find('.cpa_tally_combo_search_input');
        var $suggest = $wrap.find('.cpa_tally_combo_suggest');
        var load = Promise.resolve(this._tallyComboItems);
        if (!this._tallyComboItems) {
            load = this._rpc({
                model: MODEL,
                method: 'get_ledger_list',
                args: [],
            }).then(function (items) {
                self._tallyComboItems = (items || []).filter(function (row) {
                    return row.kind === 'account';
                });
                return self._tallyComboItems;
            });
        }
        load.then(function () {
            $input.off('.tallyCombo');
            $suggest.off('.tallyCombo');
            $input.on('input.tallyCombo', function () {
                var term = String($input.val() || '').trim().toLowerCase();
                if (!term) {
                    $suggest.empty().hide();
                    return;
                }
                var picked = {};
                $wrap.find('.cpa_tally_combo_tag').each(function () {
                    picked[$(this).attr('data-id')] = true;
                });
                var matches = filterItems(self._tallyComboItems || [], term).filter(function (row) {
                    return !picked[String(row.id)];
                }).slice(0, 12);
                if (!matches.length) {
                    $suggest.html(
                        '<div class="cpa_tally_combo_suggest_empty">' + esc(_t('No ledger')) + '</div>'
                    ).show();
                    return;
                }
                var html = matches.map(function (row) {
                    return '<button type="button" class="cpa_tally_combo_suggest_item" '
                        + 'data-id="' + row.id + '" data-name="' + esc(row.label || row.name) + '">'
                        + esc(row.label || row.name) + '</button>';
                }).join('');
                $suggest.html(html).show();
            });
            $input.on('keydown.tallyCombo', function (ev) {
                if (ev.keyCode === 27) {
                    $suggest.empty().hide();
                }
            });
        });
        this.$el.off('click.tallyComboPick', '.cpa_tally_combo_suggest_item');
        this.$el.on('click.tallyComboPick', '.cpa_tally_combo_suggest_item', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var accountId = parseInt($(this).attr('data-id'), 10);
            var recId = self.state && self.state.res_id;
            if (!recId || !accountId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_combo_add_account',
                args: [[recId], accountId],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.off('click.tallyComboRemove', '.cpa_tally_combo_tag_remove');
        this.$el.on('click.tallyComboRemove', '.cpa_tally_combo_tag_remove', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var accountId = parseInt($(this).closest('.cpa_tally_combo_tag').attr('data-id'), 10);
            var recId = self.state && self.state.res_id;
            if (!recId || !accountId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_combo_remove_account',
                args: [[recId], accountId],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.off('click.tallyComboClear', '.cpa_tally_combo_clear');
        this.$el.on('click.tallyComboClear', '.cpa_tally_combo_clear', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_combo_clear',
                args: [[recId]],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
    },

    _cpaTallyTableSyncHeaderSelAll: function ($table) {
        var $mergeAll = $table.find('.cpa_tally_table_merge_sel_all');
        var $mergeChecks = $table.find('input.cpa_tally_merge_check');
        $mergeAll.toggleClass(
            'is-all-selected',
            $mergeChecks.length > 0 &&
                $mergeChecks.filter(':checked').length === $mergeChecks.length
        );
        var $cvnAll = $table.find('.cpa_tally_table_cvn_sel_all');
        var $cvnChecks = $table.find('input.cpa_tally_cvn_check');
        $cvnAll.toggleClass(
            'is-all-selected',
            $cvnChecks.length > 0 &&
                $cvnChecks.filter(':checked').length === $cvnChecks.length
        );
        var $delAll = $table.find('.cpa_tally_table_del_sel_all');
        var $delChecks = $table.find('input.cpa_tally_vch_check');
        $delAll.toggleClass(
            'is-all-selected',
            $delChecks.length > 0 &&
                $delChecks.filter(':checked').length === $delChecks.length
        );
        $table.find('.cpa_tally_table_sel_all[data-expand]').each(function () {
            var key = $(this).attr('data-expand');
            if (key) {
                this._cpaTallyTableSyncSelAll(key);
            }
        }.bind(this));
    },

    _cpaTallyJiVisibleChecks: function ($table) {
        return $table.find('input.cpa_tally_ji_line_check, input.cpa_tally_doc_check').filter(
            function () {
                return !$(this).closest('tr').hasClass('cpa_tally_ji_hidden');
            }
        );
    },

    _cpaTallyDocFoldAll: function ($table, expand) {
        $table.find('tr.cpa_tally_doc_parent:not(.cpa_tally_ji_hidden)').each(function () {
            var $parent = $(this);
            var docKey = $parent.attr('data-doc-key');
            $parent.toggleClass('is-expanded', expand);
            $table.find('tr.cpa_tally_doc_line[data-doc-key="' + docKey + '"]')
                .not('.cpa_tally_ji_hidden')
                .toggleClass('o-tally-fold-collapsed', !expand);
        });
    },

    _cpaTallyJiRowPassesDrCr: function ($row, filter) {
        if (!filter || filter === 'all') {
            return true;
        }
        var dr = parseFloat($row.attr('data-line-debit') || '0') || 0;
        var cr = parseFloat($row.attr('data-line-credit') || '0') || 0;
        if (filter === 'credit') {
            return cr > 0.00001;
        }
        if (filter === 'debit') {
            return dr > 0.00001;
        }
        return true;
    },

    _cpaTallyJiGetDrCrFilter: function ($toolbar) {
        if (!$toolbar || !$toolbar.length) {
            return 'all';
        }
        var $active = $toolbar.find('.cpa_tally_ji_dr_cr_btn.is-active').not('.cpa_tally_ji_dr_cr_exit');
        if (!$active.length) {
            return 'all';
        }
        return $active.attr('data-dr-cr-filter') || 'all';
    },

    _cpaTallyJiSyncDrCrButtons: function ($toolbar) {
        if (!$toolbar || !$toolbar.length) {
            return;
        }
        var filter = this._cpaTallyJiGetDrCrFilter($toolbar);
        $toolbar.find('.cpa_tally_ji_dr_cr_exit').toggle(filter !== 'all');
    },

    _cpaTallyJiResolveTable: function ($from) {
        var $toolbar = $from.closest('.cpa_tally_ji_toolbar');
        if (!$toolbar.length && $from.hasClass('cpa_tally_ji_toolbar')) {
            $toolbar = $from;
        }
        var $table = $toolbar.next('table.cpa_tally_ji_table, table.cpa_tally_doc_table');
        if (!$table.length) {
            $table = this.$el.find('table.cpa_tally_ji_table, table.cpa_tally_doc_table').first();
        }
        if (!$toolbar.length && $table.length) {
            $toolbar = $table.prev('.cpa_tally_ji_toolbar');
        }
        return {$toolbar: $toolbar, $table: $table};
    },

    _cpaTallyJiApplyFilters: function ($table, $toolbar) {
        if (!$table || !$table.length) {
            return;
        }
        var term = '';
        var drCr = 'all';
        if ($toolbar && $toolbar.length) {
            term = String($toolbar.find('.cpa_tally_ji_search_input').val() || '').trim().toLowerCase();
            drCr = this._cpaTallyJiGetDrCrFilter($toolbar);
        }
        var isDoc = $table.hasClass('cpa_tally_doc_table');
        var self = this;
        if (!isDoc) {
            $table.find('tr.cpa_tally_ji_row').each(function () {
                var $row = $(this);
                var hay = ($row.attr('data-search-text') || '').toLowerCase();
                var searchOk = !term || hay.indexOf(term) !== -1;
                var drCrOk = self._cpaTallyJiRowPassesDrCr($row, drCr);
                $row.toggleClass('cpa_tally_ji_hidden', !(searchOk && drCrOk));
            });
            this._cpaTallyJiSyncDrCrButtons($toolbar);
            return;
        }
        if (!term && drCr === 'all') {
            $table.find('.cpa_tally_ji_hidden').removeClass('cpa_tally_ji_hidden');
            $table.find('tr.cpa_tally_doc_parent').each(function () {
                var $parent = $(this);
                var docKey = $parent.attr('data-doc-key');
                var expanded = $parent.hasClass('is-expanded');
                $table.find('tr.cpa_tally_doc_line[data-doc-key="' + docKey + '"]')
                    .toggleClass('o-tally-fold-collapsed', !expanded);
            });
            this._cpaTallyJiSyncDrCrButtons($toolbar);
            return;
        }
        $table.find('tr.cpa_tally_doc_parent').each(function () {
            var $parent = $(this);
            var docKey = $parent.attr('data-doc-key');
            var parentHay = ($parent.attr('data-search-text') || '').toLowerCase();
            var parentSearch = !term || parentHay.indexOf(term) !== -1;
            var parentDrCr = self._cpaTallyJiRowPassesDrCr($parent, drCr);
            var $lines = $table.find('tr.cpa_tally_doc_line[data-doc-key="' + docKey + '"]');
            var anyLine = false;
            $lines.each(function () {
                var $line = $(this);
                var hay = ($line.attr('data-search-text') || '').toLowerCase();
                var lineSearch = !term || hay.indexOf(term) !== -1;
                var lineDrCr = self._cpaTallyJiRowPassesDrCr($line, drCr);
                var showLine = lineSearch && lineDrCr;
                if (showLine) {
                    anyLine = true;
                    $line.removeClass('cpa_tally_ji_hidden o-tally-fold-collapsed');
                } else {
                    $line.addClass('cpa_tally_ji_hidden o-tally-fold-collapsed');
                }
            });
            var showDoc = (parentSearch && parentDrCr) || anyLine;
            $parent.toggleClass('cpa_tally_ji_hidden', !showDoc);
            if (showDoc) {
                $parent.addClass('is-expanded');
                if (parentSearch && parentDrCr) {
                    $lines.removeClass('cpa_tally_ji_hidden o-tally-fold-collapsed');
                }
            }
        });
        this._cpaTallyJiSyncDrCrButtons($toolbar);
    },

    _cpaTallyJiApplySearch: function ($table, term) {
        var $toolbar = $table.prev('.cpa_tally_ji_toolbar');
        if ($toolbar.length && term !== undefined) {
            $toolbar.find('.cpa_tally_ji_search_input').val(term);
        }
        this._cpaTallyJiApplyFilters($table, $toolbar);
    },

    _cpaTallyOpenMove: function (moveId) {
        var recId = this.state && this.state.res_id;
        if (!moveId || !recId) {
            return;
        }
        this._rpc({
            model: MODEL,
            method: 'action_open_move',
            args: [[recId], moveId],
        }).then(function (act) {
            if (act && act.cpabooks_stale) {
                this.trigger_up('reload', {keepChanges: false});
                return;
            }
            if (act) {
                this.trigger_up('do_action', {action: act});
            }
        }.bind(this));
    },

    _cpaTallyCaExpBind: function () {
        var self = this;

        function accountIds($target) {
            return String($target.attr('data-account-ids') || '')
                .split(',')
                .map(function (value) { return parseInt(value, 10); })
                .filter(function (value) { return !!value; });
        }

        this.$el.on(
            'click.tallyLedger',
            '.cpa_tally_ca_exp_ledger_link',
            function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var recId = self.state && self.state.res_id;
                var ids = accountIds($(this));
                var metric = $(this).attr('data-metric') || 'ca_balance';
                var dateFrom = $(this).attr('data-date-from') || false;
                var dateTo = $(this).attr('data-date-to') || false;
                if (!recId || !ids.length) {
                    return;
                }
                self._rpc({
                    model: MODEL,
                    method: 'action_open_ca_exp_ledger',
                    args: [[recId], ids, metric, dateFrom, dateTo],
                }).then(function (action) {
                    if (action) {
                        self.trigger_up('do_action', {action: action});
                    }
                });
            }
        );

        this.$el.on(
            'click.tallyLedger',
            '.cpa_tally_ca_exp_amount_link',
            function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var recId = self.state && self.state.res_id;
                var ids = accountIds($(this));
                var metric = $(this).attr('data-metric');
                var dateFrom = $(this).attr('data-date-from') || false;
                var dateTo = $(this).attr('data-date-to') || false;
                if (!recId || !ids.length || !metric) {
                    return;
                }
                self._rpc({
                    model: MODEL,
                    method: 'action_open_ca_exp_amount',
                    args: [[recId], ids, metric, dateFrom, dateTo],
                }).then(function (action) {
                    if (action) {
                        self.trigger_up('do_action', {action: action});
                    }
                });
            }
        );
        this.$el.on(
            'click.tallyLedger',
            '.cpa_tally_ca_pass_monthly_jv',
            function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                self._cpaTallyOpenJvWizard('action_open_ca_pass_monthly_jv');
            }
        );
        this.$el.on(
            'click.tallyLedger',
            '.cpa_tally_ca_exp_journal_items, .cpa_tally_ca_pass_missing_jv',
            function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                var recId = self.state && self.state.res_id;
                var context = (self.state && self.state.context) || {};
                var ids = context.cpabooks_ca_exp_account_ids || [];
                var metric = context.cpabooks_ca_exp_metric || 'ca_balance';
                var dateFrom = context.cpabooks_ca_exp_date_from || false;
                var dateTo = context.cpabooks_ca_exp_date_to || false;
                if (!recId || !ids.length) {
                    return;
                }
                var method = $(this).hasClass('cpa_tally_ca_pass_missing_jv')
                    ? 'action_open_ca_pass_missing_jv'
                    : 'action_open_ca_exp_journal_items';
                self._rpc({
                    model: MODEL,
                    method: method,
                    args: [[recId], ids, metric, dateFrom, dateTo],
                }).then(function (action) {
                    if (action) {
                        self.trigger_up('do_action', {action: action});
                    }
                });
            }
        );
    },

    _cpaTallyOpenJvWizard: function (method) {
        var self = this;
        var recId = this.state && this.state.res_id;
        if (!recId) {
            return;
        }
        this._rpc({
            model: MODEL,
            method: method,
            args: [[recId]],
        }).then(function (act) {
            if (act) {
                this.do_action(act, {
                    on_close: function () {
                        self._rpc({
                            model: MODEL,
                            method: 'action_refresh',
                            args: [[recId]],
                        }).then(function () {
                            self.trigger_up('reload', {keepChanges: false});
                        }).guardedCatch(function () {
                            self.trigger_up('reload', {keepChanges: false});
                        });
                    },
                });
            }
        }.bind(this));
    },

    _cpaTallyLedgerScopeKey: function () {
        var data = this.state && this.state.data;
        return (data && data.companies_label) || '';
    },

    _cpaTallyLedgerSaveLast: function (kind, itemId, name) {
        if (!kind || !itemId) {
            return;
        }
        try {
            localStorage.setItem(TALLY_LEDGER_LAST_KEY, JSON.stringify({
                kind: kind,
                id: String(itemId),
                name: name || '',
                scope: this._cpaTallyLedgerScopeKey(),
            }));
        } catch (e) {
            // ignore storage errors
        }
    },

    _cpaTallyLedgerGetLast: function () {
        try {
            var raw = localStorage.getItem(TALLY_LEDGER_LAST_KEY);
            if (!raw) {
                return null;
            }
            return JSON.parse(raw);
        } catch (e) {
            return null;
        }
    },

    _cpaTallyLedgerRememberCurrent: function () {
        var data = this.state && this.state.data;
        if (!data || data.view_mode === 'search') {
            return;
        }
        var partner = m2oValue(data.partner_id);
        if (partner && partner.id) {
            this._cpaTallyLedgerSaveLast('partner', partner.id, partner.name);
            return;
        }
        var account = m2oValue(data.account_id);
        if (account && account.id) {
            this._cpaTallyLedgerSaveLast('account', account.id, account.name);
        }
    },

    _cpaTallyLedgerFindItem: function (items, kind, itemId) {
        items = items || [];
        kind = String(kind || '');
        itemId = String(itemId || '');
        for (var i = 0; i < items.length; i++) {
            var row = items[i];
            if (String(row.kind) === kind && String(row.id) === itemId) {
                return {row: row, index: i};
            }
        }
        return null;
    },

    _cpaTallyLedgerResolveLast: function (items) {
        var last = this._cpaTallyLedgerGetLast();
        if (!last) {
            return null;
        }
        var found = this._cpaTallyLedgerFindItem(items, last.kind, last.id);
        if (found) {
            return {
                kind: found.row.kind,
                id: found.row.id,
                name: found.row.name || found.row.label || last.name || '',
                index: found.index,
            };
        }
        if (last.name) {
            return {
                kind: last.kind,
                id: last.id,
                name: last.name,
                index: -1,
            };
        }
        return null;
    },

    _cpaTallyLedgerBindSearch: function () {
        var self = this;
        var $list = this.$el.find('.cpa_tally_ledger_list');
        if (!$list.length) {
            return;
        }
        var $input = this.$el.find('.cpa_tally_ledger_search_input');
        var scopeKey = this._cpaTallyLedgerScopeKey();
        var load = Promise.resolve(this._tallyLedgerItems);
        if (!this._tallyLedgerItems || this._tallyLedgerScopeKey !== scopeKey) {
            load = this._rpc({
                model: MODEL,
                method: 'get_ledger_list',
                args: [],
            }).then(function (items) {
                self._tallyLedgerItems = items || [];
                self._tallyLedgerScopeKey = scopeKey;
                return self._tallyLedgerItems;
            });
        }
        load.then(function (items) {
            items = items || [];
            var last = self._cpaTallyLedgerResolveLast(items);
            var filtered = items;
            var activeIdx = items.length ? 0 : -1;
            if (last) {
                self._cpaTallyLedgerSyncInputName($input, last.name);
                if (last.index >= 0) {
                    activeIdx = last.index;
                } else {
                    filtered = filterItems(items, last.name);
                    activeIdx = filtered.length ? 0 : -1;
                }
            }
            self._cpaTallyLedgerRenderList($list, filtered, activeIdx);
            setTimeout(function () {
                $input.trigger('focus');
            }, 50);
        });

        this.$el.on('input.tallyLedger', '.cpa_tally_ledger_search_input', function () {
            if (self._tallyLedgerSkipInputFilter) {
                return;
            }
            var filtered = filterItems(self._tallyLedgerItems || [], this.value);
            self._cpaTallyLedgerRenderList($list, filtered, filtered.length ? 0 : -1);
        });
        this.$el.on('keydown.tallyLedger', '.cpa_tally_ledger_search_input, .cpa_tally_ledger_list', function (ev) {
            var $items = $list.find('.cpa_tally_ledger_item');
            var $cur = $list.find('.cpa_tally_ledger_item.is-active');
            var idx = $cur.length ? $cur.index() : 0;
            if (ev.keyCode === 40) {
                ev.preventDefault();
                ev.stopPropagation();
                if (ev.stopImmediatePropagation) {
                    ev.stopImmediatePropagation();
                }
                self._cpaTallyLedgerHighlight($list, Math.min(idx + 1, $items.length - 1), $input);
            } else if (ev.keyCode === 38) {
                ev.preventDefault();
                ev.stopPropagation();
                if (ev.stopImmediatePropagation) {
                    ev.stopImmediatePropagation();
                }
                self._cpaTallyLedgerHighlight($list, Math.max(idx - 1, 0), $input);
            } else if (ev.keyCode === 13) {
                ev.preventDefault();
                ev.stopPropagation();
                if (ev.stopImmediatePropagation) {
                    ev.stopImmediatePropagation();
                }
                var lastOpen = self._cpaTallyLedgerResolveLast(self._tallyLedgerItems || []);
                var inputVal = String($input.val() || '').trim();
                if (
                    lastOpen && lastOpen.index >= 0 &&
                    inputVal.toLowerCase() === String(lastOpen.name || '').trim().toLowerCase()
                ) {
                    self._cpaTallyLedgerOpenLedger(
                        lastOpen.kind, lastOpen.id, lastOpen.name
                    );
                    return;
                }
                self._cpaTallyLedgerSelect(
                    $cur.length ? $cur : $list.find('.cpa_tally_ledger_item').first()
                );
            }
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ledger_arrow_up', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $cur = $list.find('.cpa_tally_ledger_item.is-active');
            var idx = $cur.length ? $cur.index() : 0;
            self._cpaTallyLedgerHighlight($list, Math.max(idx - 1, 0), $input);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ledger_arrow_down', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $items = $list.find('.cpa_tally_ledger_item');
            var $cur = $list.find('.cpa_tally_ledger_item.is-active');
            var idx = $cur.length ? $cur.index() : 0;
            self._cpaTallyLedgerHighlight($list, Math.min(idx + 1, $items.length - 1), $input);
        });
        this.$el.on('mousedown.tallyLedger', '.cpa_tally_ledger_item', function (ev) {
            ev.preventDefault();
            self._cpaTallyLedgerSelect($(this), true);
        });
        this.$el.on('dblclick.tallyLedger', '.cpa_tally_ledger_search_input', function (ev) {
            ev.preventDefault();
            var lastOpen = self._cpaTallyLedgerResolveLast(self._tallyLedgerItems || []);
            var inputVal = String($input.val() || '').trim();
            if (
                lastOpen && lastOpen.index >= 0 &&
                inputVal.toLowerCase() === String(lastOpen.name || '').trim().toLowerCase()
            ) {
                self._cpaTallyLedgerOpenLedger(lastOpen.kind, lastOpen.id, lastOpen.name);
                return;
            }
            self._cpaTallyLedgerSelect($list.find('.cpa_tally_ledger_item.is-active'));
        });
    },

    _cpaTallyLedgerRenderList: function ($list, items, activeIdx) {
        var html = [];
        var i;
        for (i = 0; i < items.length; i++) {
            var row = items[i];
            var displayName = row.name || row.label || '';
            html.push(
                '<div class="cpa_tally_ledger_item' + (i === activeIdx ? ' is-active' : '') + '"' +
                ' data-kind="' + esc(row.kind) + '" data-id="' + esc(row.id) + '"' +
                ' data-name="' + esc(displayName) + '">' +
                '<span class="cpa_tally_ledger_item_name" title="' + esc(displayName) + '">' +
                esc(displayName) + '</span>' +
                '<span class="cpa_tally_ledger_item_company">' + esc(row.company_short) + '</span>' +
                '<span class="cpa_tally_ledger_item_tag">' + esc(row.tag) + '</span>' +
                '</div>'
            );
        }
        $list.html(html.join(''));
        this._cpaTallyLedgerFitListNames($list);
        this._cpaTallyLedgerHighlight($list, activeIdx);
    },

    _cpaTallyLedgerFitListNames: function ($list) {
        $list.find('.cpa_tally_ledger_item').each(function () {
            var $row = $(this);
            var $name = $row.find('.cpa_tally_ledger_item_name');
            var reserved = 0;
            $row.find('.cpa_tally_ledger_item_company, .cpa_tally_ledger_item_tag').each(function () {
                reserved += $(this).outerWidth(true);
            });
            var maxWidth = $row.innerWidth() - reserved - 12;
            fitTextToWidth($name, maxWidth, 13, 9);
        });
    },

    _cpaTallyLedgerSyncInputName: function ($input, fullName) {
        if (!$input || !$input.length) {
            return;
        }
        fullName = String(fullName || '');
        this._tallyLedgerSkipInputFilter = true;
        $input.val(fullName);
        this._cpaTallyLedgerFitInputText($input, fullName);
        this._tallyLedgerSkipInputFilter = false;
    },

    _cpaTallyLedgerFitInputText: function ($input, text) {
        text = String(text || '');
        $input.css('font-size', '');
        if (!text.length) {
            return;
        }
        var maxWidth = $input.innerWidth() - 8;
        fitTextToWidth($input, maxWidth, 14, 10);
        if ($input[0].setSelectionRange) {
            $input[0].setSelectionRange(text.length, text.length);
        }
        $input[0].scrollLeft = $input[0].scrollWidth;
    },

    _cpaTallyLedgerHighlight: function ($list, idx, $input) {
        var $items = $list.find('.cpa_tally_ledger_item');
        if (!$items.length) {
            return;
        }
        if (idx < 0) {
            return;
        }
        $items.removeClass('is-active');
        var $el = $items.eq(idx);
        $el.addClass('is-active');
        if ($input && $input.length) {
            this._cpaTallyLedgerSyncInputName($input, $el.attr('data-name'));
        }
        if ($el.length && $el[0].scrollIntoView) {
            $el[0].scrollIntoView({block: 'nearest'});
        }
    },

    _cpaTallyLedgerOpenLedger: function (kind, itemId, name) {
        var recId = this.state && this.state.res_id;
        if (!recId || !itemId) {
            return;
        }
        var self = this;
        this._cpaTallyLedgerSaveLast(kind, itemId, name);
        this._rpc({
            model: MODEL,
            method: 'action_select_ledger',
            args: [[recId], kind, itemId],
            kwargs: {reset_master: false},
        }).then(function () {
            self.trigger_up('reload', {keepChanges: false});
        });
    },

    _cpaTallyLedgerSelect: function ($item, resetMaster) {
        if (!$item || !$item.length) {
            return;
        }
        var kind = $item.attr('data-kind');
        var itemId = $item.attr('data-id');
        var name = $item.attr('data-name');
        if (!itemId) {
            return;
        }
        this._cpaTallyLedgerSaveLast(kind, itemId, name);
        var self = this;
        var recId = this.state && this.state.res_id;
        if (!recId) {
            return;
        }
        this._rpc({
            model: MODEL,
            method: 'action_select_ledger',
            args: [[recId], kind, itemId],
            kwargs: {reset_master: !!resetMaster},
        }).then(function () {
            self.trigger_up('reload', {keepChanges: false});
        });
    },

    _cpaTallyVchPmtSyncSelAll: function () {
        var $checks = this.$el.find('input.cpa_tally_vch_pmt_check');
        var $all = this.$el.find('input.cpa_tally_vch_pmt_sel_all_cb');
        if (!$checks.length) {
            $all.prop('checked', false);
            return;
        }
        $all.prop(
            'checked',
            $checks.filter(':checked').length === $checks.length
        );
    },

    _cpaTallyLedgerBindVouchers: function () {
        var self = this;
        this.$el.on('click.tallyLedger', '.cpa_tally_ledger_change', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyLedgerRememberCurrent();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_change_ledger',
                args: [[recId]],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_related_ledger', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyLedgerSelect($(this), false);
        });
        this.$el.on('mousedown.tallyLedger', 'td.cpa_tally_table_sel, td.cpa_tally_table_merge,'
            + ' td.cpa_tally_table_cvn, .cpa_tally_table_sel_all, .cpa_tally_table_toolbar_btn',
            function (ev) {
                ev.stopPropagation();
            });
        this.$el.on('click.tallyLedger', 'td.cpa_tally_table_merge', function (ev) {
            ev.stopPropagation();
            var $check = $(this).find('input.cpa_tally_merge_check');
            if (!$check.length) {
                return;
            }
            if (!$(ev.target).is('input.cpa_tally_merge_check')) {
                ev.preventDefault();
                $check.prop('checked', !$check.prop('checked'));
            }
            self._cpaTallyTableSyncHeaderSelAll($(this).closest('table.cpa_tally_matrix_table'));
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_merge_selected', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            var selections = [];
            self.$el.find('input.cpa_tally_merge_check:checked').each(function () {
                var $el = $(this);
                selections.push({
                    kind: $el.attr('data-kind') || 'account',
                    id: parseInt($el.attr('data-id'), 10) || 0,
                    name: $el.attr('data-name') || '',
                });
            });
            if (!selections.length) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_open_table_merge_wizard',
                args: [[recId], selections],
            }).then(function (act) {
                if (act) {
                    self.do_action(act, {
                        on_close: function () {
                            self.trigger_up('reload', {keepChanges: false});
                        },
                    });
                }
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_sel_all', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var key = $(this).attr('data-expand');
            if (!key) {
                return;
            }
            var $table = $(this).closest('table.cpa_tally_matrix_table');
            self._cpaTallyUncheckOtherTables($table);
            $table.find('tr.cpa_tally_table_parent[data-expand="' + key + '"]')
                .addClass('is-expanded');
            var $details = $table.find('tr.cpa_tally_table_vch[data-expand="' + key + '"]');
            $details.removeClass('o-tally-fold-collapsed');
            var $checks = $details.find('input.cpa_tally_vch_check');
            var allChecked = $checks.length > 0 &&
                $checks.filter(':checked').length === $checks.length;
            $checks.prop('checked', !allChecked);
            self._cpaTallyTableSyncSelAll(key);
            self._cpaTallyTableSyncHeaderSelAll($table);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_merge_sel_all', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $table = $(this).closest('table.cpa_tally_matrix_table');
            var $checks = $table.find('input.cpa_tally_merge_check');
            var allChecked = $checks.length > 0 &&
                $checks.filter(':checked').length === $checks.length;
            $checks.prop('checked', !allChecked);
            self._cpaTallyTableSyncHeaderSelAll($table);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_cvn_sel_all', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $table = $(this).closest('table.cpa_tally_matrix_table');
            self._cpaTallyTableExpandAll($table);
            var $checks = $table.find('input.cpa_tally_cvn_check');
            var allChecked = $checks.length > 0 &&
                $checks.filter(':checked').length === $checks.length;
            $checks.prop('checked', !allChecked);
            self._cpaTallyTableSyncHeaderSelAll($table);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_del_sel_all', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $table = $(this).closest('table.cpa_tally_matrix_table');
            self._cpaTallyUncheckOtherTables($table);
            var $checks = $table.find(
                'tr.cpa_tally_table_vch:not(.o-tally-fold-collapsed) input.cpa_tally_vch_check'
            );
            if (!$checks.length) {
                return;
            }
            var allChecked = $checks.filter(':checked').length === $checks.length;
            $checks.prop('checked', !allChecked);
            self._cpaTallyTableSyncHeaderSelAll($table);
        });
        this.$el.on('click.tallyLedger', 'td.cpa_tally_table_sel', function (ev) {
            ev.stopPropagation();
            var $parentDel = $(this).find('input.cpa_tally_parent_del_check');
            if ($parentDel.length) {
                if (!$(ev.target).is('input.cpa_tally_parent_del_check')) {
                    ev.preventDefault();
                    $parentDel.prop('checked', !$parentDel.prop('checked'));
                }
                self._cpaTallyTableSyncHeaderSelAll(
                    $(this).closest('table.cpa_tally_matrix_table')
                );
                return;
            }
            var $check = $(this).find('input.cpa_tally_vch_check');
            if (!$check.length) {
                return;
            }
            var $table = $(this).closest('table.cpa_tally_matrix_table');
            self._cpaTallyUncheckOtherTables($table);
            if (!$(ev.target).is('input.cpa_tally_vch_check')) {
                ev.preventDefault();
                $check.prop('checked', !$check.prop('checked'));
            }
            var key = $(this).closest('tr.cpa_tally_table_vch').attr('data-expand');
            if (key) {
                self._cpaTallyTableSyncSelAll(key);
            }
            self._cpaTallyTableSyncHeaderSelAll($table);
        });
        this.$el.on('click.tallyLedger', 'td.cpa_tally_table_cvn', function (ev) {
            ev.stopPropagation();
            var $check = $(this).find('input.cpa_tally_cvn_check');
            if (!$check.length) {
                return;
            }
            if (!$(ev.target).is('input.cpa_tally_cvn_check')) {
                ev.preventDefault();
                $check.prop('checked', !$check.prop('checked'));
            }
            self._cpaTallyTableSyncHeaderSelAll($(this).closest('table.cpa_tally_matrix_table'));
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_change_vendor', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            var ids = [];
            self.$el.find('input.cpa_tally_cvn_check:checked').each(function () {
                var moveId = parseInt($(this).attr('data-move-id'), 10);
                if (moveId) {
                    ids.push(moveId);
                }
            });
            if (!recId || !ids.length) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_open_table_change_vendor_wizard',
                args: [[recId], ids],
            }).then(function (act) {
                if (act) {
                    self.do_action(act, {
                        on_close: function () {
                            self.trigger_up('reload', {keepChanges: false});
                        },
                    });
                }
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_delete_selected', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            var ids = self._cpaTallyCollectDeleteMoveIds();
            var journalCount = 0;
            var billCount = 0;
            ids.forEach(function (moveId) {
                var $chk = self.$el.find(
                    'input.cpa_tally_vch_check[data-move-id="' + moveId + '"]'
                ).first();
                var moveType = $chk.attr('data-move-type') || 'entry';
                if (moveType === 'in_invoice' || moveType === 'in_refund' ||
                    moveType === 'out_invoice' || moveType === 'out_refund') {
                    billCount += 1;
                } else {
                    journalCount += 1;
                }
            });
            if (!recId || !ids.length) {
                return;
            }
            var msg;
            if (journalCount && billCount) {
                msg = 'Delete ' + journalCount + ' journal(s)? Vendor bills (' +
                    billCount + ') will be kept.';
            } else if (journalCount) {
                msg = 'Delete ' + journalCount + ' selected journal(s)? Vendor bills stay.';
            } else {
                msg = 'Delete ' + billCount + ' selected bill(s)?';
            }
            if (!window.confirm(msg)) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_delete_table_moves',
                args: [[recId], ids],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            }).guardedCatch(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_undo_last', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            if (!window.confirm('Undo last Delete selected on this ledger?')) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_undo_last_table_delete',
                args: [[recId]],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            }).guardedCatch(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_create_jv', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyOpenJvWizard('action_open_bill_jv_wizard');
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_year_closing_jv', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyOpenJvWizard('action_open_year_closing_jv_wizard');
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_pass_monthly_jv', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyOpenJvWizard('action_open_pass_monthly_jv_wizard');
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_no_bill_jv', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyOpenJvWizard('action_open_no_bill_jv_wizard');
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_table_mej_adj_jv', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaTallyOpenJvWizard('action_open_mej_adj_jv_wizard');
        });
        this.$el.on('click.tallyLedger', 'a.cpa_tally_open_move', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var moveId = $(this).attr('data-move-id') ||
                $(this).closest('tr').attr('data-move-id');
            if (moveId) {
                self._cpaTallyOpenMove(moveId);
            }
        });
        this.$el.on('click.tallyLedger', 'tr.cpa_tally_table_parent', function (ev) {
            if ($(ev.target).closest(
                'td.cpa_tally_table_sel, td.cpa_tally_table_merge, td.cpa_tally_table_cvn'
            ).length) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            var $row = $(this);
            var key = $row.attr('data-expand');
            var $table = $row.closest('table.cpa_tally_matrix_table');
            if (!key || !$table.length) {
                return;
            }
            var $details = $table.find('tr.cpa_tally_table_vch[data-expand="' + key + '"]');
            if (!$details.length) {
                return;
            }
            var expand = !$row.hasClass('is-expanded');
            $row.toggleClass('is-expanded', expand);
            $details.toggleClass('o-tally-fold-collapsed', !expand);
            if (expand) {
                return;
            }
            $details.find('input.cpa_tally_vch_check').prop('checked', false);
            self._cpaTallyTableSyncSelAll(key);
            self._cpaTallyTableSyncHeaderSelAll($table);
        });
        this.$el.on('click.tallyLedger', 'tr.cpa_tally_table_vch', function (ev) {
            if ($(ev.target).closest('td.cpa_tally_table_sel, td.cpa_tally_table_cvn').length) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            var moveId = $(this).attr('data-move-id');
            if (!moveId) {
                return;
            }
            self._cpaTallyOpenMove(moveId);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_period_fold_toggle', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var expand = $(this).attr('data-state') !== 'expanded';
            self._cpaTallyPeriodFoldAll(expand);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_vch_fold_btn', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $btn = $(this);
            var fold = $btn.attr('data-fold');
            var exitFold = $btn.attr('data-toggle-exit');
            if ($btn.hasClass('is-active') && exitFold) {
                fold = exitFold;
            }
            var recId = self.state && self.state.res_id;
            if (!recId || !fold) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_set_voucher_fold',
                args: [[recId], fold],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_branch_wise_btn', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_toggle_show_branch_wise',
                args: [[recId]],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_few_ledgers_btn', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_toggle_show_all_ledgers',
                args: [[recId]],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', 'tr.o-tally-branch-fold', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var key = $(this).attr('data-fold-branch');
            if (!key) {
                return;
            }
            var $row = $(this);
            var $details = self.$el.find(
                'tr.o-tally-branch-detail[data-fold-branch="' + key + '"]'
            );
            $row.toggleClass('is-expanded');
            $details.toggleClass('o-tally-branch-collapsed');
        });
        this.$el.on('click.tallyLedger', 'tr.cpa_tally_gl_branch_fold', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var key = $(this).attr('data-fold-branch');
            if (!key) {
                return;
            }
            var $row = $(this);
            var $details = self.$el.find(
                'tr.cpa_tally_gl_branch_detail[data-fold-branch="' + key + '"]'
            );
            $row.toggleClass('is-expanded');
            $details.toggleClass('o-tally-branch-collapsed');
        });
        this.$el.on('click.tallyLedger', 'tr.o-tally-fold-month', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var key = $(this).attr('data-fold-month');
            if (!key) {
                return;
            }
            var branchKey = $(this).attr('data-fold-branch') || '';
            var $row = $(this);
            var selector = 'tr.o-tally-fold-detail[data-fold-month="' + key + '"]';
            if (branchKey) {
                selector += '[data-fold-branch="' + branchKey + '"]';
            }
            var $details = self.$el.find(selector);
            $row.toggleClass('is-expanded');
            $details.toggleClass('o-tally-fold-collapsed');
            self._cpaTallyPeriodFoldSyncButton();
        });
        this.$el.on('mousedown.tallyLedger', 'td.cpa_tally_vch_pmt_sel, th.cpa_tally_vch_pmt_sel_all',
            function (ev) {
                ev.stopPropagation();
            });
        this.$el.on('click.tallyLedger', 'td.cpa_tally_vch_pmt_sel', function (ev) {
            ev.stopPropagation();
            var $check = $(this).find('input.cpa_tally_vch_pmt_check');
            if (!$check.length) {
                return;
            }
            if (!$(ev.target).is('input.cpa_tally_vch_pmt_check')) {
                ev.preventDefault();
                $check.prop('checked', !$check.prop('checked'));
            }
            self._cpaTallyVchPmtSyncSelAll();
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_vch_pmt_sel_all_cb', function (ev) {
            ev.stopPropagation();
        });
        this.$el.on('click.tallyLedger', 'th.cpa_tally_vch_pmt_sel_all', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            if ($(ev.target).is('input.cpa_tally_vch_pmt_sel_all_cb')) {
                return;
            }
            var $cb = $(this).find('input.cpa_tally_vch_pmt_sel_all_cb');
            $cb.prop('checked', !$cb.prop('checked')).trigger('change');
        });
        this.$el.on('change.tallyLedger', '.cpa_tally_vch_pmt_sel_all_cb', function () {
            var checked = $(this).prop('checked');
            self.$el.find('input.cpa_tally_vch_pmt_check').prop('checked', checked);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_vch_make_payment', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            var moveIds = [];
            self.$el.find('input.cpa_tally_vch_pmt_check:checked').each(function () {
                var mid = parseInt($(this).attr('data-move-id'), 10);
                if (mid) {
                    moveIds.push(mid);
                }
            });
            if (!moveIds.length) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_open_voucher_payment_wizard',
                args: [[recId], moveIds],
            }).then(function (act) {
                if (act) {
                    self.do_action(act, {
                        on_close: function () {
                            self.trigger_up('reload', {keepChanges: false});
                        },
                    });
                }
            });
        });
        this.$el.on('click.tallyLedger', 'tr.o-tally-vch', function (ev) {
            if ($(ev.target).closest(
                'td.cpa_tally_vch_pmt_sel, .cpa_tally_vch_pmt_sel_all'
            ).length) {
                return;
            }
            if ($(ev.target).closest('.cpa_tally_related_ledger').length) {
                return;
            }
            if ($(this).hasClass('o-tally-fold') || $(this).hasClass('o-tally-fold-detail')) {
                return;
            }
            if ($(this).hasClass('o-tally-fold-month')) {
                return;
            }
            if ($(this).hasClass('o-tally-branch-fold')) {
                return;
            }
            var moveId = $(this).attr('data-move-id');
            if (!moveId) {
                return;
            }
            self._cpaTallyOpenMove(moveId);
        });
        this.$el.on('click.tallyLedger', 'tr.o-tally-fold-detail', function (ev) {
            ev.stopPropagation();
            var moveId = $(this).attr('data-move-id');
            if (!moveId) {
                return;
            }
            self._cpaTallyOpenMove(moveId);
        });
        this.$el.on('mousedown.tallyLedger', 'td.cpa_tally_ji_sel', function (ev) {
            ev.stopPropagation();
        });
        this.$el.on('click.tallyLedger', 'td.cpa_tally_ji_sel', function (ev) {
            ev.stopPropagation();
            var $check = $(this).find('input[type=checkbox]');
            if (!$check.length || $(ev.target).is('input[type=checkbox]')) {
                return;
            }
            ev.preventDefault();
            $check.prop('checked', !$check.prop('checked')).trigger('change');
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ji_sel_all', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $table = $(this).closest('table');
            var $checks = self._cpaTallyJiVisibleChecks($table);
            var allChecked = $checks.length > 0 &&
                $checks.filter(':checked').length === $checks.length;
            $checks.prop('checked', !allChecked);
        });
        this.$el.on('input.tallyLedger change.tallyLedger', '.cpa_tally_ji_search_input', function () {
            var resolved = self._cpaTallyJiResolveTable($(this));
            self._cpaTallyJiApplyFilters(resolved.$table, resolved.$toolbar);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ji_dr_cr_btn', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $btn = $(this);
            var resolved = self._cpaTallyJiResolveTable($btn);
            var filter = $btn.attr('data-dr-cr-filter') || 'all';
            if (filter === 'all') {
                resolved.$toolbar.find('.cpa_tally_ji_dr_cr_btn').removeClass('is-active');
            } else {
                resolved.$toolbar.find('.cpa_tally_ji_dr_cr_btn')
                    .not('.cpa_tally_ji_dr_cr_exit')
                    .removeClass('is-active');
                $btn.addClass('is-active');
            }
            self._cpaTallyJiApplyFilters(resolved.$table, resolved.$toolbar);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ji_select_filtered', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $toolbar = $(this).closest('.cpa_tally_ji_toolbar');
            var $table = $toolbar.next('table.cpa_tally_ji_table, table.cpa_tally_doc_table');
            if (!$table.length) {
                $table = self.$el.find('table.cpa_tally_ji_table, table.cpa_tally_doc_table').first();
            }
            $table.find(
                'tr.cpa_tally_ji_row:not(.cpa_tally_ji_hidden) input.cpa_tally_ji_line_check,'
                + 'tr.cpa_tally_doc_line:not(.cpa_tally_ji_hidden) input.cpa_tally_ji_line_check'
            ).prop('checked', true);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_doc_fold_toggle', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $btn = $(this);
            var expand = !$btn.hasClass('is-expanded');
            var $table = $btn.closest('.cpa_tally_ji_toolbar')
                .next('table.cpa_tally_doc_table');
            if (!$table.length) {
                $table = self.$el.find('table.cpa_tally_doc_table').first();
            }
            self._cpaTallyDocFoldAll($table, expand);
            $btn.toggleClass('is-expanded', expand);
            $btn.text(expand ? 'Collapse all documents' : 'Expand all documents');
        });
        this.$el.on('change.tallyLedger', '.cpa_tally_doc_check', function () {
            var docKey = $(this).attr('data-doc-key');
            var checked = $(this).prop('checked');
            if (!docKey) {
                return;
            }
            self.$el.find(
                'tr.cpa_tally_doc_line[data-doc-key="' + docKey
                + '"]:not(.cpa_tally_ji_hidden) input.cpa_tally_ji_line_check'
            ).prop('checked', checked);
        });
        this.$el.on('click.tallyLedger', 'tr.cpa_tally_doc_parent', function (ev) {
            if ($(ev.target).closest('td.cpa_tally_ji_sel').length) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            var docKey = $(this).attr('data-doc-key');
            if (!docKey) {
                return;
            }
            var $parent = $(this);
            var $table = $parent.closest('table.cpa_tally_doc_table');
            var expand = !$parent.hasClass('is-expanded');
            $parent.toggleClass('is-expanded', expand);
            $table.find('tr.cpa_tally_doc_line[data-doc-key="' + docKey + '"]')
                .not('.cpa_tally_ji_hidden')
                .toggleClass('o-tally-fold-collapsed', !expand);
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ji_merge_selected', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            var lineIds = [];
            self.$el.find('input.cpa_tally_ji_line_check:checked').each(function () {
                var lid = parseInt($(this).attr('data-line-id'), 10);
                if (lid) {
                    lineIds.push(lid);
                }
            });
            if (!lineIds.length) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_open_journal_line_merge_wizard',
                args: [[recId], lineIds],
            }).then(function (act) {
                if (act) {
                    self.do_action(act, {
                        on_close: function () {
                            self.trigger_up('reload', {keepChanges: false});
                        },
                    });
                }
            });
        });
        this.$el.on('click.tallyLedger', '.cpa_tally_ji_delete_selected', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var recId = self.state && self.state.res_id;
            if (!recId) {
                return;
            }
            var $toolbar = $(this).closest('.cpa_tally_ji_toolbar');
            var $table = $toolbar.next('table.cpa_tally_ji_table, table.cpa_tally_doc_table');
            if (!$table.length) {
                $table = self.$el.find('table.cpa_tally_ji_table, table.cpa_tally_doc_table').first();
            }
            var ids = [];
            var seen = {};
            $table.find(
                'input.cpa_tally_doc_check:checked, input.cpa_tally_ji_line_check:checked'
            ).each(function () {
                var $row = $(this).closest('tr');
                if ($row.hasClass('cpa_tally_ji_hidden') ||
                    $row.hasClass('o-tally-fold-collapsed')) {
                    return;
                }
                var moveId = parseInt(
                    $(this).attr('data-move-id') || $row.attr('data-move-id'),
                    10
                );
                if (moveId && !seen[moveId]) {
                    seen[moveId] = true;
                    ids.push(moveId);
                }
            });
            if (!ids.length) {
                return;
            }
            if (!window.confirm('Delete ' + ids.length + ' selected journal(s)?')) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_delete_table_moves',
                args: [[recId], ids],
            }).then(function () {
                self.trigger_up('reload', {keepChanges: false});
            }).guardedCatch(function () {
                self.trigger_up('reload', {keepChanges: false});
            });
        });
        this.$el.on('click.tallyLedger', 'tr.cpa_tally_ji_row', function (ev) {
            if ($(ev.target).closest('td.cpa_tally_ji_sel').length) {
                return;
            }
            var moveId = $(this).attr('data-move-id');
            if (moveId) {
                self._cpaTallyOpenMove(moveId);
            }
        });
        this.$el.on('click.tallyLedger', 'tr.cpa_tally_doc_line', function (ev) {
            if ($(ev.target).closest('td.cpa_tally_ji_sel').length) {
                return;
            }
            var moveId = $(this).attr('data-move-id');
            if (moveId) {
                self._cpaTallyOpenMove(moveId);
            }
        });
    },
});

FormController.include({
    willStart: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (self.modelName !== MODEL) {
                return;
            }
            var recId = (self.initialState && self.initialState.res_id)
                || (self.handle && self.handle.res_id);
            if (!recId) {
                return;
            }
            self._rpc({
                model: MODEL,
                method: 'action_sync_company_report',
                args: [[recId]],
            }).then(function (changed) {
                if (changed && !self.isDestroyed) {
                    return self.reload({keepChanges: false});
                }
            }).guardedCatch(function () {
                return undefined;
            });
        });
    },

    update: function (state, params) {
        var self = this;
        var result = this._super.apply(this, arguments);
        if (!state || state.model !== MODEL || !state.res_id) {
            return result;
        }
        if (self._tallyLedgerReloadBusy) {
            return result;
        }
        return Promise.resolve(result).then(function () {
            if (!self.renderer || !self.renderer.state) {
                return;
            }
            var rec = self.renderer.state;
            if (!rec.isDirty()) {
                return;
            }
            self._tallyLedgerReloadBusy = true;
            return self.saveRecord(rec.id, {stayInEdit: true, reload: true}).finally(function () {
                self._tallyLedgerReloadBusy = false;
            });
        });
    },
});

ListController.include({
    renderButtons: function ($node) {
        this._super.apply(this, arguments);
        this._cpaRenderCaExpDrillButtons();
    },

    _cpaCaExpDrillContext: function () {
        var context = (this.initialState && this.initialState.context) || {};
        if (!context.cpabooks_ca_exp_drill) {
            context = (
                this.renderer && this.renderer.state
                && this.renderer.state.context
            ) || {};
        }
        return context;
    },

    _cpaRenderCaExpDrillButtons: function () {
        var self = this;
        var context = this._cpaCaExpDrillContext();
        var reportId = parseInt(context.cpabooks_tally_report_id, 10);
        if (!this.$buttons || !context.cpabooks_ca_exp_drill || !reportId) {
            return;
        }
        this.$buttons.find('.cpa_tally_ca_exp_list_tools').remove();
        var current = context.cpabooks_ca_exp_drill_fold || 'vouchers';
        var accountIds = context.cpabooks_ca_exp_account_ids || [];
        var metric = context.cpabooks_ca_exp_metric || 'ca_balance';
        var dateFrom = context.cpabooks_ca_exp_date_from || false;
        var dateTo = context.cpabooks_ca_exp_date_to || false;
        var $tools = $('<span/>').addClass('cpa_tally_ca_exp_list_tools');
        [
            {fold: 'monthly', label: 'Show Monthly'},
            {fold: 'vouchers', label: 'Show Vouchers'},
            {fold: 'yearly', label: 'Show Yearly'},
            {fold: 'branch', label: 'Show Branch Wise'},
            {fold: 'journal', label: 'Journal Items'},
            {fold: 'jv', label: 'Pass Monthly JV'},
            {fold: 'missing_jv', label: 'Pass Missing JV'},
        ].forEach(function (spec) {
            var $button = $('<button type="button"/>')
                .addClass('btn btn-secondary cpa_tally_ca_exp_list_btn')
                .attr('data-fold', spec.fold)
                .text(spec.label);
            if (spec.fold === current) {
                $button.addClass('btn-primary is-active');
            }
            $tools.append($button);
        });
        this.$buttons.prepend($tools);
        $tools.on('click', '.cpa_tally_ca_exp_list_btn', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var fold = $(this).attr('data-fold');
            var method = 'action_open_ca_exp_drill_mode';
            var args = [
                [reportId], accountIds, metric, dateFrom, dateTo, fold,
            ];
            if (fold === 'jv') {
                method = 'action_open_ca_pass_monthly_jv';
                args = [[reportId]];
            } else if (fold === 'missing_jv') {
                method = 'action_open_ca_pass_missing_jv';
                args = [[reportId], accountIds, metric, dateFrom, dateTo];
            } else if (fold === 'journal') {
                method = 'action_open_ca_exp_journal_items';
                args = [[reportId], accountIds, metric, dateFrom, dateTo];
            } else if (fold === current && fold !== 'vouchers') {
                args = [
                    [reportId], accountIds, metric, dateFrom, dateTo, 'vouchers',
                ];
            }
            self._rpc({
                model: MODEL,
                method: method,
                args: args,
            }).then(function (action) {
                if (action) {
                    self.do_action(action);
                }
            });
        });
    },
});

});
