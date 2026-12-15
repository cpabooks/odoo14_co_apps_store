odoo.define('co_erp_tally.erp_services.budget_amc_search', function (require) {
"use strict";

/**
 * Odoo-like Search / Filters / Group By / Favorites above AMC Sch tables.
 */
var FormRenderer = require('web.FormRenderer');
var rpc = require('web.rpc');

var GROUP_ACTIONS = {
    task: 'action_budget_group_task',
    scope: 'action_budget_group_scope',
    status: 'action_budget_group_status',
    client: 'action_budget_group_client',
    project: 'action_budget_group_project',
    frequency: 'action_budget_group_frequency',
    assignee: 'action_budget_group_assignee',
    none: 'action_budget_ungroup',
};

var GROUP_LABELS = {
    task: 'Task Wise',
    scope: 'Scope Wise',
    status: 'Status Wise',
    client: 'Client Wise',
    project: 'Project Wise',
    frequency: 'Frequency Wise',
    assignee: 'Assigned To',
    none: 'No Grouping',
};

function _cellText($row, name) {
    return ($row.find('td[data-name="' + name + '"]').text() || '').replace(/\s+/g, ' ').trim();
}

function _isSectionRow($row) {
    return $row.hasClass('o_is_line_section') ||
        $row.hasClass('cpa_budget_section_row') ||
        $row.find('td[colspan]').length > 0;
}

FormRenderer.include({
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            if (!self.state || self.state.model !== 'mis.budget') {
                return;
            }
            self._cpaAmcBindSearch();
        });
    },

    _cpaAmcStateKey: function (kind) {
        var id = this.state && (this.state.res_id || (this.state.data && this.state.data.id));
        return 'co_erp_tally.budget_amc_' + kind + '_' + (id || 'new');
    },

    _cpaAmcReadState: function () {
        var empty = {query: '', filters: []};
        try {
            var raw = window.localStorage.getItem(this._cpaAmcStateKey('search'));
            if (!raw) {
                return empty;
            }
            var parsed = JSON.parse(raw);
            if (!parsed || typeof parsed !== 'object') {
                return empty;
            }
            return {
                query: (parsed.query || '').toString(),
                filters: _.isArray(parsed.filters) ? parsed.filters : [],
            };
        } catch (e) {
            return empty;
        }
    },

    _cpaAmcWriteState: function (state) {
        this._cpaAmcSearchState = state;
        try {
            window.localStorage.setItem(this._cpaAmcStateKey('search'), JSON.stringify({
                query: state.query || '',
                filters: state.filters || [],
            }));
        } catch (e) {
            /* ignore */
        }
    },

    _cpaAmcReadFavorites: function () {
        try {
            var raw = window.localStorage.getItem(this._cpaAmcStateKey('favorites'));
            var parsed = raw ? JSON.parse(raw) : [];
            return _.isArray(parsed) ? parsed : [];
        } catch (e) {
            return [];
        }
    },

    _cpaAmcWriteFavorites: function (items) {
        try {
            window.localStorage.setItem(this._cpaAmcStateKey('favorites'), JSON.stringify(items || []));
        } catch (e) {
            /* ignore */
        }
    },

    _cpaAmcBindSearch: function () {
        var $host = this.$('.cpa_budget_odoo_search_host').first();
        if (!$host.length) {
            return;
        }
        if (!$host.find('.cpa_budget_odoo_search').length) {
            $host.html(this._cpaAmcSearchHtml());
        }
        this._cpaAmcSearchState = this._cpaAmcReadState();
        this._cpaAmcRenderFacets();
        this._cpaAmcFillMenus();
        this._cpaAmcBindSearchEvents($host);
        this._cpaAmcApplyFacetFilters();
        if (this._cpaBudgetApplyMonthSpan) {
            this._cpaBudgetApplyMonthSpan();
        }
    },

    _cpaAmcSearchHtml: function () {
        return (
            '<div class="cpa_budget_odoo_search">' +
                '<div class="o_searchview" role="search">' +
                    '<span class="o_searchview_icon fa fa-search" role="img" aria-label="Search..."/>' +
                    '<div class="o_searchview_input_container">' +
                        '<div class="cpa_amc_facets"/>' +
                        '<input type="text" class="o_searchview_input" placeholder="Search..."/>' +
                    '</div>' +
                '</div>' +
                '<div class="o_search_options">' +
                    '<div class="btn-group o_dropdown o_filter_menu">' +
                        '<button type="button" class="o_dropdown_toggler_btn btn btn-secondary dropdown-toggle" data-toggle="dropdown">' +
                            '<span class="fa fa-filter"/> Filters' +
                        '</button>' +
                        '<ul class="dropdown-menu o_filters_menu" role="menu"/>' +
                    '</div>' +
                    '<div class="btn-group o_dropdown o_group_by_menu">' +
                        '<button type="button" class="o_dropdown_toggler_btn btn btn-secondary dropdown-toggle" data-toggle="dropdown">' +
                            '<span class="fa fa-bars"/> Group By' +
                        '</button>' +
                        '<ul class="dropdown-menu o_group_by_menu_dropdown" role="menu"/>' +
                    '</div>' +
                    '<div class="btn-group o_dropdown o_favorite_menu">' +
                        '<button type="button" class="o_dropdown_toggler_btn btn btn-secondary dropdown-toggle" data-toggle="dropdown">' +
                            '<span class="fa fa-star"/> Favorites' +
                        '</button>' +
                        '<ul class="dropdown-menu o_favorites_menu" role="menu"/>' +
                    '</div>' +
                '</div>' +
            '</div>'
        );
    },

    _cpaAmcBindSearchEvents: function ($host) {
        var self = this;
        $host.off('.cpaAmcSearch');
        $host.on('input.cpaAmcSearch', '.o_searchview_input', _.debounce(function () {
            var state = self._cpaAmcSearchState || self._cpaAmcReadState();
            state.query = ($(this).val() || '').toString();
            self._cpaAmcWriteState(state);
            self._cpaAmcRenderFacets();
            self._cpaAmcApplyFacetFilters();
        }, 80));
        $host.on('click.cpaAmcSearch', '.o_facet_remove', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $facet = $(this).closest('.o_searchview_facet');
            var kind = $facet.attr('data-kind');
            var value = $facet.attr('data-value');
            var state = self._cpaAmcSearchState || self._cpaAmcReadState();
            if (kind === 'query') {
                state.query = '';
                $host.find('.o_searchview_input').val('');
            } else {
                state.filters = _.filter(state.filters || [], function (item) {
                    return !(item.kind === kind && String(item.value) === String(value));
                });
            }
            self._cpaAmcWriteState(state);
            self._cpaAmcRenderFacets();
            self._cpaAmcFillMenus();
            self._cpaAmcApplyFacetFilters();
        });
        $host.on('click.cpaAmcSearch', '.o_filters_menu a[data-kind]', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $a = $(this);
            self._cpaAmcToggleFilter($a.attr('data-kind'), $a.attr('data-value'), $a.attr('data-label'));
        });
        $host.on('click.cpaAmcSearch', '.o_group_by_menu_dropdown a[data-group]', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaAmcApplyGroupBy($(this).attr('data-group'));
        });
        $host.on('click.cpaAmcSearch', '.o_favorites_menu a[data-fav-load]', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaAmcLoadFavorite(parseInt($(this).attr('data-fav-load'), 10));
        });
        $host.on('click.cpaAmcSearch', '.o_favorites_menu a[data-fav-remove]', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            self._cpaAmcRemoveFavorite(parseInt($(this).attr('data-fav-remove'), 10));
        });
        $host.on('click.cpaAmcSearch', '.cpa_amc_fav_save button', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var name = ($host.find('.cpa_amc_fav_save input').val() || '').trim();
            if (name) {
                self._cpaAmcSaveFavorite(name);
                $host.find('.cpa_amc_fav_save input').val('');
            }
        });
        $host.on('shown.bs.dropdown.cpaAmcSearch', '.o_filter_menu, .o_favorite_menu, .o_group_by_menu', function () {
            self._cpaAmcFillMenus();
        });
        $host.find('.o_searchview_input').val((this._cpaAmcSearchState || {}).query || '');
    },

    _cpaAmcToggleFilter: function (kind, value, label) {
        var state = this._cpaAmcSearchState || this._cpaAmcReadState();
        state.filters = state.filters || [];
        var exists = _.find(state.filters, function (item) {
            return item.kind === kind && String(item.value) === String(value);
        });
        if (exists) {
            state.filters = _.without(state.filters, exists);
        } else {
            state.filters.push({
                kind: kind,
                value: value,
                label: label || value,
            });
        }
        this._cpaAmcWriteState(state);
        this._cpaAmcRenderFacets();
        this._cpaAmcFillMenus();
        this._cpaAmcApplyFacetFilters();
    },

    _cpaAmcRenderFacets: function () {
        var state = this._cpaAmcSearchState || this._cpaAmcReadState();
        var $box = this.$('.cpa_budget_odoo_search .cpa_amc_facets');
        if (!$box.length) {
            return;
        }
        var html = [];
        if ((state.query || '').trim()) {
            html.push(this._cpaAmcFacetHtml('query', state.query, 'Search', state.query));
        }
        _.each(state.filters || [], function (item) {
            var title = item.kind === 'flag' ? 'Filters'
                : (item.kind === 'assignee' ? 'Assigned To'
                    : (item.kind === 'partner' ? 'Partner' : 'Inv. Frequency'));
            html.push(this._cpaAmcFacetHtml(item.kind, item.value, title, item.label || item.value));
        }, this);
        $box.html(html.join(''));
    },

    _cpaAmcFacetHtml: function (kind, value, title, label) {
        return (
            '<div class="o_searchview_facet" data-kind="' + _.escape(kind) +
                '" data-value="' + _.escape(String(value)) + '" tabindex="0">' +
                '<span class="o_searchview_facet_label">' + _.escape(title) + '</span>' +
                '<div class="o_facet_values"><span class="o_facet_value">' +
                    _.escape(label) + '</span></div>' +
                '<i class="fa fa-sm fa-remove o_facet_remove" role="img"/>' +
            '</div>'
        );
    },

    _cpaAmcCollectOptions: function () {
        var assignees = {};
        var partners = {};
        var freqs = {};
        this.$('.cpa_budget_amc_page .cpa_budget_tree tbody tr.o_data_row').each(function () {
            var $row = $(this);
            if (_isSectionRow($row)) {
                return;
            }
            var assignee = _cellText($row, 'task_user_id');
            var partner = _cellText($row, 'partner_id');
            var freq = _cellText($row, 'task_inv_frequency');
            if (assignee) {
                assignees[assignee] = true;
            }
            if (partner) {
                partners[partner] = true;
            }
            if (freq) {
                freqs[freq] = true;
            }
        });
        return {
            assignees: _.keys(assignees).sort(),
            partners: _.keys(partners).sort(),
            freqs: _.keys(freqs).sort(),
        };
    },

    _cpaAmcFilterSelected: function (kind, value) {
        var state = this._cpaAmcSearchState || this._cpaAmcReadState();
        return !!_.find(state.filters || [], function (item) {
            return item.kind === kind && String(item.value) === String(value);
        });
    },

    _cpaAmcMenuItem: function (kind, value, label) {
        var selected = this._cpaAmcFilterSelected(kind, value) ? ' selected' : '';
        return (
            '<li class="o_menu_item' + selected + '">' +
                '<a href="#" class="dropdown-item" data-kind="' + _.escape(kind) +
                    '" data-value="' + _.escape(String(value)) +
                    '" data-label="' + _.escape(label) + '">' + _.escape(label) + '</a>' +
            '</li>'
        );
    },

    _cpaAmcSubmenu: function (title, kind, values) {
        var self = this;
        if (!values.length) {
            return '';
        }
        var items = _.map(values, function (value) {
            return self._cpaAmcMenuItem(kind, value, value);
        }).join('');
        return (
            '<li class="dropdown-submenu">' +
                '<a href="#" class="dropdown-item dropdown-toggle" onclick="return false;">' +
                    _.escape(title) + '</a>' +
                '<ul class="dropdown-menu">' + items + '</ul>' +
            '</li>'
        );
    },

    _cpaAmcFillMenus: function () {
        var $search = this.$('.cpa_budget_odoo_search');
        if (!$search.length) {
            return;
        }
        var opts = this._cpaAmcCollectOptions();
        var filterHtml = [
            this._cpaAmcMenuItem('flag', 'unassigned', 'Unassigned'),
            this._cpaAmcMenuItem('flag', 'has_amount', 'Has Amount'),
            this._cpaAmcMenuItem('flag', 'duplicate', 'Duplicate Task'),
            '<li class="dropdown-divider"/>',
            this._cpaAmcSubmenu('Assigned To', 'assignee', opts.assignees),
            this._cpaAmcSubmenu('Partner', 'partner', opts.partners),
            this._cpaAmcSubmenu('Inv. Frequency', 'frequency', opts.freqs),
        ].join('');
        $search.find('.o_filters_menu').html(filterHtml);

        var current = ((this.state.data && this.state.data.budget_line_group_by) || 'task').toString();
        var groupHtml = _.map(GROUP_LABELS, function (label, key) {
            var selected = current === key ? ' selected' : '';
            return (
                '<li class="o_menu_item' + selected + '">' +
                    '<a href="#" class="dropdown-item" data-group="' + key + '">' +
                    _.escape(label) + '</a></li>'
            );
        }).join('');
        $search.find('.o_group_by_menu_dropdown').html(groupHtml);

        var favs = this._cpaAmcReadFavorites();
        var favHtml = [];
        _.each(favs, function (fav, idx) {
            favHtml.push(
                '<li class="o_menu_item d-flex align-items-center justify-content-between">' +
                    '<a href="#" class="dropdown-item flex-grow-1" data-fav-load="' + idx + '">' +
                    _.escape(fav.name || 'Favorite') + '</a>' +
                    '<a href="#" class="dropdown-item py-0 px-2" data-fav-remove="' + idx +
                    '" title="Remove">×</a>' +
                '</li>'
            );
        });
        if (favHtml.length) {
            favHtml.push('<li class="dropdown-divider"/>');
        }
        favHtml.push(
            '<li class="cpa_amc_fav_save">' +
                '<input type="text" class="o_input" placeholder="Save current search"/>' +
                '<button type="button" class="btn btn-primary btn-sm">Save</button>' +
            '</li>'
        );
        $search.find('.o_favorites_menu').html(favHtml.join(''));
    },

    _cpaAmcSaveFavorite: function (name) {
        var state = this._cpaAmcSearchState || this._cpaAmcReadState();
        var items = this._cpaAmcReadFavorites();
        items.push({
            name: name,
            query: state.query || '',
            filters: state.filters || [],
            groupBy: (this.state.data && this.state.data.budget_line_group_by) || '',
        });
        this._cpaAmcWriteFavorites(items);
        this._cpaAmcFillMenus();
    },

    _cpaAmcRemoveFavorite: function (idx) {
        var items = this._cpaAmcReadFavorites();
        items.splice(idx, 1);
        this._cpaAmcWriteFavorites(items);
        this._cpaAmcFillMenus();
    },

    _cpaAmcLoadFavorite: function (idx) {
        var fav = this._cpaAmcReadFavorites()[idx];
        if (!fav) {
            return;
        }
        this._cpaAmcWriteState({
            query: fav.query || '',
            filters: fav.filters || [],
        });
        this.$('.cpa_budget_odoo_search .o_searchview_input').val(fav.query || '');
        this._cpaAmcRenderFacets();
        this._cpaAmcFillMenus();
        this._cpaAmcApplyFacetFilters();
        if (fav.groupBy) {
            this._cpaAmcApplyGroupBy(fav.groupBy);
        }
    },

    _cpaAmcApplyGroupBy: function (mode) {
        var method = GROUP_ACTIONS[mode];
        var resId = this.state && (this.state.res_id || (this.state.data && this.state.data.id));
        if (!method || !resId) {
            return;
        }
        try {
            window.localStorage.setItem(
                'co_erp_tally.mis_budget_state_' + resId,
                JSON.stringify({page: 'budget_amc'})
            );
        } catch (e) {
            /* ignore */
        }
        rpc.query({
            model: 'mis.budget',
            method: method,
            args: [[resId]],
            context: {
                cpa_budget_force_open_page: 'budget_amc',
                cpa_budget_keep_notebook: true,
                cpa_budget_open_page: 'budget_amc',
            },
        }).then(function (action) {
            if (action && action.type === 'ir.actions.act_window') {
                this.do_action(action);
            } else {
                this.trigger_up('reload');
            }
        }.bind(this));
    },

    _cpaBudgetApplyRowFilters: function () {
        var result = this._super.apply(this, arguments);
        this._cpaAmcApplyFacetFilters();
        return result;
    },

    _cpaAmcApplyFacetFilters: function () {
        if (this._cpaAmcApplying) {
            return;
        }
        if (!this.$el || !this.state || this.state.model !== 'mis.budget') {
            return;
        }
        this._cpaAmcApplying = true;
        try {
            this._cpaAmcApplyFacetFiltersBody();
        } finally {
            this._cpaAmcApplying = false;
        }
    },

    _cpaAmcApplyFacetFiltersBody: function () {
        var $pane = this.$('.tab-pane.cpa_budget_amc_page');
        if (!$pane.length) {
            return;
        }
        var paneActive = $pane.hasClass('active') || $pane.hasClass('show');
        if (!paneActive) {
            this.$('.cpa_budget_tree tr').removeClass('cpa_budget_amc_filter_hidden');
            return;
        }
        var state = this._cpaAmcSearchState || this._cpaAmcReadState();
        var query = (state.query || '').trim().toLowerCase();
        var filters = state.filters || [];
        var grouped = _.groupBy(filters, 'kind');
        var self = this;

        $pane.find('.cpa_budget_tree').each(function () {
            var $tree = $(this);
            var $rows = $tree.find('tbody tr.o_data_row');
            $rows.each(function () {
                var $row = $(this);
                var hide = false;
                if (_isSectionRow($row)) {
                    $row.removeClass('cpa_budget_amc_filter_hidden');
                    return;
                }
                if (query) {
                    var text = ($row.text() || '').replace(/\s+/g, ' ').toLowerCase();
                    if (text.indexOf(query) === -1) {
                        hide = true;
                    }
                }
                if (!hide && grouped.flag) {
                    hide = !self._cpaAmcRowMatchesFlags($row, grouped.flag);
                }
                if (!hide && grouped.assignee) {
                    hide = !self._cpaAmcRowMatchesAny($row, 'task_user_id', grouped.assignee);
                }
                if (!hide && grouped.partner) {
                    hide = !self._cpaAmcRowMatchesAny($row, 'partner_id', grouped.partner);
                }
                if (!hide && grouped.frequency) {
                    hide = !self._cpaAmcRowMatchesAny($row, 'task_inv_frequency', grouped.frequency);
                }
                $row.toggleClass('cpa_budget_amc_filter_hidden', hide);
            });
            self._cpaAmcFlushSections($rows);
            self._cpaAmcRefreshVisibleAmounts($tree);
        });
        if (this._cpaBudgetApplyMonthSpan) {
            this._cpaBudgetApplyMonthSpan();
        }
    },

    _cpaAmcFormatAmt: function (value) {
        var n = Math.round(parseFloat(value) || 0);
        if (!n) {
            return '';
        }
        return n.toLocaleString('en-US');
    },

    _cpaAmcSetCellAmt: function ($td, value) {
        if (!$td || !$td.length) {
            return;
        }
        var text = this._cpaAmcFormatAmt(value);
        $td.css({textAlign: 'right'});
        var $widget = $td.find('.o_field_widget, .o_field_float, .o_list_number').first();
        if ($widget.length) {
            $widget.text(text);
            $widget.css({textAlign: 'right'});
        } else {
            $td.text(text);
        }
    },

    _cpaAmcRefreshVisibleAmounts: function ($tree) {
        var self = this;
        var amountRe = /(_jan|_feb|_mar|_apr|_may|_jun|_jul|_aug|_sep|_oct|_nov|_dec|_ytd|_total|task_contract_amount)$/;
        var $rows = $tree.find('tbody tr.o_data_row');
        var $section = null;
        var sums = {};
        var flush = function () {
            if (!$section || !$section.length) {
                return;
            }
            _.each(sums, function (val, name) {
                self._cpaAmcSetCellAmt($section.find('td[data-name="' + name + '"]'), val);
            });
        };
        $rows.each(function () {
            var $row = $(this);
            if (_isSectionRow($row)) {
                flush();
                $section = $row;
                sums = {};
                return;
            }
            var hidden = $row.hasClass('cpa_budget_amc_filter_hidden') ||
                $row.hasClass('cpa_budget_keyword_hidden') ||
                $row.hasClass('cpa_budget_zero_hidden') ||
                $row.hasClass('cpa_budget_row_hidden');
            if (hidden || !$section) {
                return;
            }
            $row.find('td[data-name]').each(function () {
                var name = $(this).attr('data-name') || '';
                if (!amountRe.test(name)) {
                    return;
                }
                var n = parseFloat(($(this).text() || '0').replace(/,/g, '')) || 0;
                sums[name] = (sums[name] || 0) + n;
            });
        });
        flush();

        var footerSums = {};
        $rows.each(function () {
            var $row = $(this);
            if (_isSectionRow($row)) {
                return;
            }
            if ($row.hasClass('cpa_budget_amc_filter_hidden') ||
                    $row.hasClass('cpa_budget_keyword_hidden') ||
                    $row.hasClass('cpa_budget_zero_hidden') ||
                    $row.hasClass('cpa_budget_row_hidden')) {
                return;
            }
            $row.find('td[data-name]').each(function () {
                var name = $(this).attr('data-name') || '';
                if (!amountRe.test(name)) {
                    return;
                }
                var n = parseFloat(($(this).text() || '0').replace(/,/g, '')) || 0;
                footerSums[name] = (footerSums[name] || 0) + n;
            });
        });
        $tree.find('tfoot td[data-name], tr.o_list_footer td[data-name]').each(function () {
            var name = $(this).attr('data-name') || '';
            if (!amountRe.test(name)) {
                return;
            }
            self._cpaAmcSetCellAmt($(this), footerSums[name] || 0);
        });
    },

    _cpaAmcRowMatchesFlags: function ($row, flags) {
        var ok = true;
        _.each(flags, function (item) {
            if (item.value === 'unassigned') {
                ok = ok && !_cellText($row, 'task_user_id');
            } else if (item.value === 'has_amount') {
                var total = parseFloat(
                    (_cellText($row, 'budget_cy_total') || '0').replace(/,/g, '')
                ) || 0;
                ok = ok && Math.abs(total) > 0.0001;
            } else if (item.value === 'duplicate') {
                ok = ok && ($row.hasClass('text-danger') || $row.hasClass('o_decoration_danger'));
            }
        });
        return ok;
    },

    _cpaAmcRowMatchesAny: function ($row, field, items) {
        var text = _cellText($row, field);
        return _.some(items, function (item) {
            return text === String(item.value || '');
        });
    },

    _cpaAmcFlushSections: function ($rows) {
        var $section = null;
        var childVisible = false;
        var flush = function () {
            if (!$section || !$section.length) {
                return;
            }
            $section.toggleClass('cpa_budget_amc_filter_hidden', !childVisible);
        };
        $rows.each(function () {
            var $row = $(this);
            if (_isSectionRow($row)) {
                flush();
                $section = $row;
                childVisible = false;
                return;
            }
            if ($section && $section.length) {
                if ($row.hasClass('cpa_budget_row_hidden')) {
                    childVisible = true;
                } else if (!$row.hasClass('cpa_budget_amc_filter_hidden') &&
                        !$row.hasClass('cpa_budget_keyword_hidden') &&
                        !$row.hasClass('cpa_budget_zero_hidden')) {
                    childVisible = true;
                }
            }
        });
        flush();
    },
});

return {};
});

