odoo.define('co_erp_tally.erp_services.mis_budget_form_state', function (require) {
"use strict";

/**
 * Keep notebook tab + scroll after header button reloads (Expand / Expense Full / …).
 * Odoo tab-pane DOM ids are ephemeral (notebook_page_N) — we stamp stable page
 * names from the nav label and persist those in localStorage (+ optional field).
 *
 * Priority on restore: localStorage (saved on mousedown BEFORE reload) >
 * server field > context (except explicit cpa_budget_force_open_page).
 */
var FormRenderer = require('web.FormRenderer');
var rpc = require('web.rpc');

var LABEL_TO_PAGE = {
    'Income': 'budget_income',
    'Expenses': 'budget_expense',
    'In Progress': 'budget_in_progress',
    'Dues': 'budget_dues',
    'AMC Sch': 'budget_amc',
};

var PAGE_ALIASES = {
    budget_cy: 'budget_income',
    cy: 'budget_income',
    income: 'budget_income',
    expense: 'budget_expense',
    expenses: 'budget_expense',
    in_progress: 'budget_in_progress',
    inprogress: 'budget_in_progress',
    budget_in_progress: 'budget_in_progress',
    dues: 'budget_dues',
    budget_dues: 'budget_dues',
    amc: 'budget_amc',
    amc_sch: 'budget_amc',
    budget_amc: 'budget_amc',
};

/* Header buttons for Income + Expenses notebooks share toolbar state. */
var PAGE_MAIN = ['budget_income', 'budget_expense'];
var PAGE_ALL = ['*'];
var BUTTON_PAGES = {
    action_toggle_budget_fold: PAGE_ALL,
    action_toggle_budget_lines_view: PAGE_MAIN,
    action_toggle_budget_month_span: PAGE_ALL,
    action_budget_month_span_3: PAGE_ALL,
    action_budget_month_span_6: PAGE_ALL,
    action_budget_month_span_12: PAGE_ALL,
    action_budget_group_task: PAGE_ALL,
    action_budget_ungroup: PAGE_ALL,
    action_budget_group_scope: PAGE_ALL,
    action_budget_group_status: PAGE_ALL,
    action_budget_group_client: PAGE_ALL,
    action_budget_group_project: PAGE_ALL,
    action_budget_group_frequency: PAGE_ALL,
    action_budget_group_assignee: PAGE_ALL,
    action_toggle_budget_ui_mode: PAGE_MAIN,
    action_toggle_budget_hide_past: PAGE_ALL,
    action_load_cpt_tasks: PAGE_ALL,
    action_open_add_task_wizard: PAGE_ALL,
    action_feed_erp_orders: PAGE_ALL,
    action_sync_tasks_to_budget: PAGE_ALL,
    action_load_sample_data: PAGE_ALL,
    action_clear_sample_data: PAGE_ALL,
    action_load_default_gt_sections: PAGE_ALL,
    load_ledgers: PAGE_ALL,
    clean_ledgers: PAGE_ALL,
    action_apply_budget_cy_to_actual_cy: PAGE_ALL,
    action_load_forecast_line: PAGE_ALL,
    action_open_forecast_allocations: PAGE_ALL,
    action_open_import_wizard: PAGE_ALL,
    action_export_excel: PAGE_ALL,
    action_open_assign_wizard: PAGE_ALL,
    action_open_status_wizard: PAGE_ALL,
};

var PAGE_UI_DEFAULTS = {
    fold: false,
    month_span: '3',
    group_by: 'frequency',
    hide_zero: false,
    panel_focus: 'both',
    show_lines: true,
};

function defaultPageUi(data) {
    data = data || {};
        return {
            fold: data.budget_fold === undefined ? PAGE_UI_DEFAULTS.fold : !!data.budget_fold,
            month_span: (data.budget_month_span || PAGE_UI_DEFAULTS.month_span).toString(),
            group_by: data.budget_line_group_by || PAGE_UI_DEFAULTS.group_by,
            hide_zero: !!data.budget_hide_past,
            panel_focus: data.budget_panel_focus || PAGE_UI_DEFAULTS.panel_focus,
            show_lines: data.show_budget_detail_lines === undefined
                ? PAGE_UI_DEFAULTS.show_lines
                : !!data.show_budget_detail_lines,
        };
}

function parsePageUiBlob(raw) {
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

function normalizePageId(pageId) {
    pageId = (pageId || '').toString().trim();
    if (!pageId) {
        return '';
    }
    return PAGE_ALIASES[pageId] || pageId;
}

function getStateKey(renderer) {
    if (!renderer || !renderer.state || renderer.state.model !== 'mis.budget') {
        return null;
    }
    var resId = renderer.state.res_id || (renderer.state.data && renderer.state.data.id);
    if (!resId) {
        return null;
    }
    return 'co_erp_tally.mis_budget_state_' + resId;
}

function normalizeLabel(text) {
    return (text || '').replace(/\s+/g, ' ').trim();
}

function getPageIdFromPane($pane) {
    if (!$pane || !$pane.length) {
        return '';
    }
    return normalizePageId(
        $pane.attr('data-cpa-page') ||
        $pane.attr('name') ||
        ''
    );
}

FormRenderer.include({
    _renderView: function () {
        var self = this;
        if (this.state && this.state.model === 'mis.budget') {
            this._cpaInitPageUiFromState();
        }
        return this._super.apply(this, arguments).then(function () {
            if (!self.state || self.state.model !== 'mis.budget') {
                return;
            }
            self._cpaStampNotebookPageNames();
            self._bindMisBudgetState();
            self._applyBudgetFeedOpenTab();
            // Restore AFTER stamp; do NOT store Summary over the saved page.
            self._restoreMisBudgetState();
            self._cpaApplyOpenPageChrome({skipHeavyPaint: true});
            self._cpaPaintActiveNotebookTab();
            self._cpaPaintNotebookRelatedButtons();
        });
    },

    _cpaPageUiStorageKey: function () {
        var resId = this.state && (this.state.res_id || (this.state.data && this.state.data.id));
        return resId ? 'co_erp_tally.budget_page_ui_' + resId : '';
    },

    _cpaInitPageUiFromState: function () {
        var data = (this.state && this.state.data) || {};
        var blob = parsePageUiBlob(data.budget_page_ui_state);
        var key = this._cpaPageUiStorageKey();
        if (key) {
            try {
                var local = parsePageUiBlob(window.localStorage.getItem(key));
                blob = _.extend({}, local, blob);
            } catch (e) { /* ignore */ }
        }
        this._cpaPageUi = blob || {};
        var page = normalizePageId(data.budget_ui_notebook_page) || 'budget_income';
        if (!this._cpaPageUi[page]) {
            this._cpaPageUi[page] = defaultPageUi(data);
        }
        // One-time unhide after upgrade: old default Collapse hid every task
        // under group headers. Do not repeat so Collapse can persist.
        var unhidKey = key ? key + '_unhid418' : '';
        var alreadyUnhid = false;
        try {
            alreadyUnhid = !!(unhidKey && window.localStorage.getItem(unhidKey) === '1');
        } catch (e) { /* ignore */ }
        if (!alreadyUnhid) {
            _.each(this._cpaPageUi, function (st) {
                if (!st) {
                    return;
                }
                st.fold = false;
                st.show_lines = true;
                st.hide_zero = false;
            });
            if (data) {
                data.budget_fold = false;
                data.show_budget_detail_lines = true;
                data.budget_hide_past = false;
            }
            try {
                if (unhidKey) {
                    window.localStorage.setItem(unhidKey, '1');
                }
            } catch (e) { /* ignore */ }
        }
    },

    _cpaGetPageUi: function (pageId) {
        pageId = normalizePageId(pageId) || 'budget_income';
        if (pageId === 'budget_expense' || pageId === 'budget_cy') {
            pageId = 'budget_income';
        }
        if (!this._cpaPageUi) {
            this._cpaInitPageUiFromState();
        }
        if (this._cpaPageUi.budget_cy && !this._cpaPageUi.budget_income) {
            this._cpaPageUi.budget_income = this._cpaPageUi.budget_cy;
            delete this._cpaPageUi.budget_cy;
        }
        if (!this._cpaPageUi[pageId]) {
            this._cpaPageUi[pageId] = defaultPageUi(this.state && this.state.data);
            if (pageId === 'budget_in_progress') {
                this._cpaPageUi[pageId].fold = false;
                this._cpaPageUi[pageId].show_lines = true;
                this._cpaPageUi[pageId].group_by = 'scope';
            }
        }
        return this._cpaPageUi[pageId];
    },

    _cpaPutPageUi: function (pageId, st, persist) {
        pageId = normalizePageId(pageId) || 'budget_income';
        if (pageId === 'budget_expense' || pageId === 'budget_cy') {
            pageId = 'budget_income';
        }
        if (!this._cpaPageUi) {
            this._cpaPageUi = {};
        }
        this._cpaPageUi[pageId] = _.extend({}, this._cpaGetPageUi(pageId), st || {});
        if (pageId === 'budget_income') {
            this._cpaPageUi.budget_expense = _.extend({}, this._cpaPageUi[pageId]);
        }
        var key = this._cpaPageUiStorageKey();
        if (key) {
            try {
                window.localStorage.setItem(key, JSON.stringify(this._cpaPageUi));
            } catch (e) { /* ignore */ }
        }
        if (persist && this.state && this.state.data && this.state.data.id) {
            rpc.query({
                model: 'mis.budget',
                method: 'write',
                args: [[this.state.data.id], {
                    budget_page_ui_state: JSON.stringify(this._cpaPageUi),
                }],
                kwargs: {context: {skip_income_freq_reorg: true}},
            }).guardedCatch(function () { /* ignore */ });
        }
        return this._cpaPageUi[pageId];
    },

    _cpaSnapshotHeaderIntoPage: function (pageId) {
        var data = (this.state && this.state.data) || {};
        this._cpaPutPageUi(pageId, {
            fold: !!data.budget_fold,
            month_span: (data.budget_month_span || '3').toString(),
            group_by: data.budget_line_group_by || 'frequency',
            hide_zero: !!data.budget_hide_past,
            panel_focus: data.budget_panel_focus || 'both',
            show_lines: !!data.show_budget_detail_lines,
        }, false);
    },

    _cpaApplyOpenPageChrome: function (options) {
        if (!this.$el || !this.state || this.state.model !== 'mis.budget') {
            return;
        }
        var page = (this._cpaGetActiveNotebookPage && this._cpaGetActiveNotebookPage()) || 'budget_income';
        var ui = this._cpaGetPageUi(page);
        if (this.state.data) {
            this.state.data.budget_fold = !!ui.fold;
            this.state.data.show_budget_detail_lines = !!ui.show_lines;
            this.state.data.budget_month_span = ui.month_span;
            this.state.data.budget_line_group_by = ui.group_by;
            this.state.data.budget_hide_past = !!ui.hide_zero;
            this.state.data.budget_panel_focus = ui.panel_focus;
        }
        this._cpaSyncHeaderButtonsToPage(ui);
        // During _renderView the budget_section_movable deferred handles
        // MonthSpan + RowFilters.  Only call them sync on tab-switch.
        var skipHeavy = options && options.skipHeavyPaint;
        if (!skipHeavy && this._cpaBudgetApplyMonthSpan) {
            this._cpaBudgetApplyMonthSpan();
        }
        this._cpaApplyPerPaneFold();
        if (!skipHeavy && this._cpaBudgetApplyRowFilters) {
            this._cpaBudgetApplyRowFilters();
        }
        var $form = this.$el.closest('.o_form_view').add(this.$el);
        $form.removeClass('cpa_budget_focus_income cpa_budget_focus_expense cpa_budget_focus_both');
        $form.addClass('cpa_budget_focus_both');
    },

    _cpaApplyPerPaneFold: function (pageId) {
        var self = this;
        pageId = pageId ? String(pageId) : '';
        this.$('.o_notebook .tab-pane').each(function () {
            var $pane = $(this);
            var page = ($pane.attr('data-cpa-page') || $pane.attr('name') || '').toString();
            if (pageId) {
                var isTarget = page === pageId ||
                    (PAGE_MAIN.indexOf(pageId) >= 0 && PAGE_MAIN.indexOf(page) >= 0);
                if (!isTarget) {
                    return;
                }
            }
            var st = self._cpaGetPageUi(page || 'budget_income');
            var hasSections = $pane.find(
                '.cpa_budget_tree tr.o_is_line_section, ' +
                '.cpa_budget_tree tr.cpa_budget_section_row, ' +
                '.cpa_budget_tree tr.o_line_section'
            ).length > 0;
            var isFlatNotebook = page === 'budget_customers' ||
                page === 'budget_in_progress' ||
                $pane.hasClass('cpa_budget_in_progress_page') ||
                $pane.find('.cpa_budget_tree_customers').length > 0 ||
                $pane.find('.cpa_budget_tree_in_progress').length > 0;
            if (page === 'budget_in_progress' ||
                    $pane.hasClass('cpa_budget_in_progress_page') ||
                    $pane.find('.cpa_budget_tree_in_progress').length > 0) {
                st = _.extend({}, st, {fold: false, show_lines: true});
            }
            $pane.find('.cpa_budget_tree tbody tr.o_data_row').each(function () {
                var $row = $(this);
                var isSection = $row.hasClass('o_is_line_section') ||
                    $row.hasClass('cpa_budget_section_row') ||
                    $row.hasClass('o_line_section');
                if (isSection) {
                    $row.toggleClass('cpa_budget_section_collapsed', !!st.fold && !$row.hasClass('cpa_budget_section_expanded'));
                    return;
                }
                // Customers (and any tree without club sections) has no headers to
                // collapse into — fold must not hide the only data rows.
                if (!st.fold || !hasSections || isFlatNotebook) {
                    $row.removeClass('cpa_budget_row_hidden o_hidden');
                    if (!$row.hasClass('cpa_budget_zero_hidden') && !$row.hasClass('cpa_budget_keyword_hidden')) {
                        $row.show();
                    }
                    return;
                }
                var $sec = $row.prevAll('tr.cpa_budget_section_row, tr.o_is_line_section').first();
                if ($sec.hasClass('cpa_budget_section_expanded')) {
                    $row.removeClass('cpa_budget_row_hidden o_hidden');
                    if (!$row.hasClass('cpa_budget_zero_hidden') && !$row.hasClass('cpa_budget_keyword_hidden')) {
                        $row.show();
                    }
                } else {
                    $row.addClass('cpa_budget_row_hidden');
                    $row.hide();
                }
            });
        });
    },

    _cpaSyncHeaderButtonsToPage: function (ui) {
        ui = ui || this._cpaGetPageUi();
        var self = this;
        var setPair = function (name, hideWhen) {
            self.$('header button[name="' + name + '"], .cpa_budget_cy_tools button[name="' + name + '"], .cpa_budget_common_tools button[name="' + name + '"], .cpa_budget_keyword_bar button[name="' + name + '"]').each(function () {
                var $b = $(this);
                var label = ($b.text() || '').replace(/\s+/g, ' ').trim();
                var hide = hideWhen(label, $b);
                $b.toggleClass('cpa_btn_force_hide', hide);
                $b.toggleClass('cpa_btn_force_show', !hide);
                $b.toggleClass('o_invisible_modifier', hide);
            });
        };
        var page = (self._cpaGetActiveNotebookPage && self._cpaGetActiveNotebookPage()) || '';
        var pageUi = (page && self._cpaGetPageUi) ? self._cpaGetPageUi(page) : ui;
        var fold = !!(pageUi && pageUi.fold);
        var groupBy = ((pageUi && pageUi.group_by) ||
            (self.state.data && self.state.data.budget_line_group_by) || '').toString();
        self.$('header button[name="action_toggle_budget_fold"], .cpa_budget_cy_tools button[name="action_toggle_budget_fold"], .cpa_budget_common_tools button[name="action_toggle_budget_fold"], .cpa_budget_tab_tools button[name="action_toggle_budget_fold"]').each(function () {
            var $b = $(this);
            var $pane = self.$('.o_notebook .tab-pane.active');
            var hasSections = $pane.find(
                '.cpa_budget_tree tr.o_is_line_section, .cpa_budget_tree tr.cpa_budget_section_row, .cpa_budget_tree tr.o_line_section'
            ).length > 0;
            var clubbed = hasSections || (groupBy && groupBy !== 'task' && groupBy !== 'none');
            if (!clubbed) {
                $b.addClass('cpa_btn_force_hide o_invisible_modifier').removeClass('cpa_btn_force_show');
                return;
            }
            var expanded = hasSections && self._cpaClubHasVisibleTasks
                ? self._cpaClubHasVisibleTasks($pane)
                : !fold;
            $b.text(expanded ? 'Collapse' : 'Expand');
            $b.attr('title', expanded
                ? 'Hide tasks; keep group headers (Frequency, Scope, Client, …)'
                : 'Show tasks under clubbed groups (Frequency, Scope, Client, …)');
            $b.addClass('oe_highlight cpa_btn_for_tab cpa_btn_force_show');
            $b.removeClass('cpa_btn_force_hide o_invisible_modifier cpa_btn_idle');
        });
        self.$('header button[name="action_toggle_budget_lines_view"], .cpa_budget_cy_tools button[name="action_toggle_budget_lines_view"], .cpa_budget_keyword_bar button[name="action_toggle_budget_lines_view"]').each(function () {
            $(this).addClass('cpa_btn_force_hide o_invisible_modifier').removeClass('cpa_btn_force_show');
        });
        self.$('header button[name="action_toggle_budget_month_span"], .cpa_budget_common_tools button[name^="action_budget_month_span_"]').each(function () {
            var $b = $(this);
            var m = ($b.attr('name') || '').match(/_(\d+)$/);
            var active = m && m[1] === (ui.month_span || '3').toString();
            $b.toggleClass('cpa_btn_active oe_highlight', !!active);
            $b.toggleClass('cpa_btn_idle', !active);
            $b.addClass('cpa_btn_force_show').removeClass('cpa_btn_force_hide o_invisible_modifier');
        });
        self.$('header button[name="action_reset_budget_period"], .cpa_budget_common_tools button[name="action_reset_budget_period"]').each(function () {
            $(this).addClass('cpa_btn_force_hide o_invisible_modifier').removeClass('cpa_btn_force_show');
        });
        setPair('action_toggle_budget_hide_past', function (label) {
            if (label === 'Hide Zero') {
                return !!ui.hide_zero;
            }
            if (label === 'Show All') {
                return !ui.hide_zero;
            }
            return false;
        });
        self.$('button[name="action_budget_focus_income"], button[name="action_budget_focus_expense"], button[name="action_budget_focus_both"]').each(function () {
            $(this).addClass('cpa_btn_force_hide o_invisible_modifier').removeClass('cpa_btn_force_show');
        });
        var groupLabels = {
            task: 'Task',
            scope: 'Scope',
            status: 'Status',
            client: 'Client',
            project: 'Project',
            frequency: 'Frequency',
            assignee: 'Assigned',
        };
        self.$('.cpa_budget_common_tools button[name="action_budget_group_task"], .cpa_budget_common_tools button[name="action_budget_group_scope"], .cpa_budget_common_tools button[name="action_budget_group_status"], .cpa_budget_common_tools button[name="action_budget_group_client"], .cpa_budget_common_tools button[name="action_budget_group_project"], .cpa_budget_common_tools button[name="action_budget_group_frequency"], .cpa_budget_common_tools button[name="action_budget_group_assignee"], .cpa_budget_common_tools button[name="action_budget_ungroup"], .cpa_budget_cy_tools button[name="action_budget_group_task"], .cpa_budget_cy_tools button[name="action_budget_ungroup"]').each(function () {
            var $b = $(this);
            var name = $b.attr('name') || '';
            var label = ($b.text() || '').replace(/\s+/g, ' ').trim();
            var hide = false;
            if (name === 'action_budget_ungroup') {
                var key = '';
                _.each(groupLabels, function (word, mode) {
                    if (label.indexOf(word) !== -1) {
                        key = mode;
                    }
                });
                hide = ui.group_by !== key;
                $b.toggleClass('cpa_btn_active', !hide);
                $b.toggleClass('cpa_btn_for_tab', !hide);
                $b.toggleClass('cpa_btn_idle', hide);
                $b.toggleClass('cpa_btn_tool', false);
            } else {
                var mode = (name || '').replace('action_budget_group_', '');
                hide = ui.group_by === mode;
                $b.removeClass('cpa_btn_active cpa_btn_for_tab').addClass('cpa_btn_idle');
            }
            $b.toggleClass('cpa_btn_force_hide', hide);
            $b.toggleClass('cpa_btn_force_show', !hide);
            $b.toggleClass('o_invisible_modifier', hide);
        });
    },

    _cpaPaintActiveNotebookTab: function () {
        if (!this.$el) {
            return;
        }
        var dark = this.$el.hasClass('cpa_budget_dark') ||
            this.$el.closest('.cpa_budget_dark').length;
        this.$('.o_notebook .nav-link, .o_notebook .nav-tabs > li > a').each(function () {
            var $a = $(this);
            var on = $a.hasClass('active') || $a.parent().hasClass('active');
            $a.css({
                background: on ? '#0f766e' : (dark ? '#334155' : '#e0f2f1'),
                color: on ? '#ffffff' : (dark ? '#99f6e4' : '#0f766e'),
                borderColor: on ? '#0f766e' : (dark ? '#475569' : '#99f6e4'),
                fontWeight: '700',
            });
        });
    },

    _cpaOnNotebookTabShown: function () {
        if (this._cpaOpeningPage) {
            return;
        }
        var self = this;
        var newPage = this._cpaGetActiveNotebookPage() || 'budget_income';
        if (this.state.data) {
            this.state.data.budget_ui_notebook_page = newPage;
        }
        this._storeCurrentMisBudgetState(true);
        this._cpaPaintActiveNotebookTab();
        this._cpaPaintNotebookRelatedButtons();
        if (this._cpaSyncHeaderButtonsToPage) {
            this._cpaSyncHeaderButtonsToPage(this._cpaGetPageUi(newPage));
        }
        this._cpaEnsureDuesClientGroup();
        var resId = this.state && this.state.data && this.state.data.id;
        if (!resId) {
            return;
        }
        if (newPage !== 'budget_in_progress') {
            return;
        }
        this._cpaOpeningPage = true;
        rpc.query({
            model: 'mis.budget',
            method: 'action_open_budget_notebook_page',
            args: [[resId], newPage],
        }).then(function () {
            self._cpaOpeningPage = false;
        }).guardedCatch(function () {
            self._cpaOpeningPage = false;
        });
    },

    /**
     * Teal = this button changes the open notebook. White = other notebooks.
     * Toggle state (Show Task Wise / Hide Task Wise) must not swap colours.
     */
    _cpaPaintNotebookRelatedButtons: function () {
        if (!this.$el || !this.state || this.state.model !== 'mis.budget') {
            return;
        }
        this.$('header button[name], .cpa_budget_cy_tools button[name], .cpa_budget_keyword_bar button[name]').each(function () {
            var $btn = $(this);
            if ($btn.hasClass('o_form_button_edit') || $btn.hasClass('o_form_button_create')) {
                return;
            }
            $btn.removeClass('cpa_btn_idle').addClass('cpa_btn_for_tab');
        });
    },

    /**
     * Put stable name= / data-cpa-page= on each tab-pane (from nav label).
     */
    _cpaStampNotebookPageNames: function () {
        if (!this.$el) {
            return;
        }
        var self = this;
        this.$('.o_notebook .nav-link').each(function () {
            var $a = $(this);
            var label = normalizeLabel($a.text());
            var pageKey = LABEL_TO_PAGE[label];
            if (!pageKey) {
                pageKey = label.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
            }
            pageKey = normalizePageId(pageKey);
            if (!pageKey) {
                return;
            }
            var href = $a.attr('href') || '';
            var $pane = $();
            if (href.charAt(0) === '#') {
                $pane = self.$(href);
            }
            if ($pane.length) {
                $pane.attr('data-cpa-page', pageKey).attr('name', pageKey);
            }
            $a.attr('data-cpa-page', pageKey);
        });
    },

    _cpaGetActiveNotebookPage: function () {
        this._cpaStampNotebookPageNames();
        var $page = this.$('.o_notebook .tab-pane.active');
        var pageId = getPageIdFromPane($page);
        if (!pageId) {
            var $nav = this.$('.o_notebook .nav-link.active');
            pageId = normalizePageId(
                $nav.attr('data-cpa-page') ||
                LABEL_TO_PAGE[normalizeLabel($nav.text())] ||
                ''
            );
        }
        return pageId || 'budget_income';
    },

    /**
     * After Feed Data: only force Budget CY when feed notice is present.
     * Do NOT clobber localStorage with stale server/context page on normal reloads.
     */
    _applyBudgetFeedOpenTab: function () {
        if (!this.state || this.state.model !== 'mis.budget') {
            return;
        }
        var ctx = (this.state.context) || {};
        var notice = ctx.cpa_budget_feed_notice;
        var forcePage = normalizePageId(ctx.cpa_budget_force_open_page);
        if (!notice && !forcePage) {
            return;
        }
        var openPage = forcePage || (notice ? 'budget_income' : false);
        if (!openPage) {
            return;
        }
        var key = getStateKey(this);
        if (key) {
            var raw = window.localStorage.getItem(key);
            var state = {};
            try {
                state = raw ? JSON.parse(raw) : {};
            } catch (e) {
                state = {};
            }
            state.page = openPage;
            window.localStorage.setItem(key, JSON.stringify(state));
        }
        if (notice && this.trigger_up) {
            this.trigger_up('display_notification', {
                title: 'Load Orders',
                message: notice,
                type: 'success',
                sticky: false,
            });
        }
    },

    _bindMisBudgetState: function () {
        var self = this;
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        this.$('.o_notebook')
            .off('shown.bs.tab.cpaMisBudgetState')
            .on('shown.bs.tab.cpaMisBudgetState', 'a[data-toggle="tab"]', function () {
                self._cpaOnNotebookTabShown();
            });
        // Capture tab BEFORE object-button reload replaces the form
        this.$el
            .off('mousedown.cpaMisBudgetStateButtons click.cpaMisBudgetStateButtons')
            .on(
                'mousedown.cpaMisBudgetStateButtons click.cpaMisBudgetStateButtons',
                'header button, .o_statusbar_buttons button, .cpa_budget_cy_tools button, .cpa_budget_common_tools button',
                function () {
                    self._storeCurrentMisBudgetState(true);
                }
            );
        this.$el.off('scroll.cpaMisBudgetState').on('scroll.cpaMisBudgetState', function () {
            self._storeMisBudgetScroll();
        });
        $('.o_content').off('scroll.cpaMisBudgetState').on('scroll.cpaMisBudgetState', function () {
            self._storeMisBudgetScroll();
        });
    },

    _storeCurrentMisBudgetState: function (persistServer) {
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        this._cpaStampNotebookPageNames();
        var pageId = this._cpaGetActiveNotebookPage();
        var raw = window.localStorage.getItem(key);
        var state = {};
        try {
            state = raw ? JSON.parse(raw) : {};
        } catch (e) {
            state = {};
        }
        if (pageId) {
            state.page = pageId;
        }
        state.scrollTop = this._getMisBudgetScrollTop();
        window.localStorage.setItem(key, JSON.stringify(state));

        if (persistServer && pageId && this.state && this.state.data && this.state.data.id) {
            var resId = this.state.data.id;
            var prev = this.state.data.budget_ui_notebook_page;
            if (prev !== pageId) {
                this.state.data.budget_ui_notebook_page = pageId;
                rpc.query({
                    model: 'mis.budget',
                    method: 'write',
                    args: [[resId], {budget_ui_notebook_page: pageId}],
                }).guardedCatch(function () { /* ignore */ });
            }
        }
    },

    _getMisBudgetScrollTop: function () {
        var $content = $('.o_content');
        if ($content.length) {
            return $content.scrollTop();
        }
        return this.$el.scrollTop();
    },

    _storeMisBudgetScroll: function () {
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        var raw = window.localStorage.getItem(key);
        var state = {};
        try {
            state = raw ? JSON.parse(raw) : {};
        } catch (e) {
            state = {};
        }
        state.scrollTop = this._getMisBudgetScrollTop();
        window.localStorage.setItem(key, JSON.stringify(state));
    },

    /**
     * Force nav + pane sync (fixes Budget CY selected but Summary body visible).
     */
    _cpaForceNotebookPage: function (pageId) {
        pageId = normalizePageId(pageId);
        if (!pageId || !this.$el) {
            return false;
        }
        this._cpaStampNotebookPageNames();
        var $nav = this.$('.o_notebook .nav-link').filter(function () {
            var $a = $(this);
            return (
                normalizePageId($a.attr('data-cpa-page')) === pageId ||
                LABEL_TO_PAGE[normalizeLabel($a.text())] === pageId
            );
        }).first();
        var $pane = this.$('.o_notebook .tab-pane').filter(function () {
            return getPageIdFromPane($(this)) === pageId;
        }).first();
        if (!$pane.length && $nav.length) {
            var href = $nav.attr('href') || '';
            if (href.charAt(0) === '#') {
                $pane = this.$(href);
            }
        }
        if (!$nav.length && $pane.length) {
            var pageDomId = $pane.attr('id');
            $nav = this.$('.o_notebook .nav-link[href="#' + pageDomId + '"]');
        }
        if (!$nav.length || !$pane.length) {
            return false;
        }
        this.$('.o_notebook .nav-link').removeClass('active').attr('aria-selected', 'false');
        this.$('.o_notebook .tab-pane').removeClass('active show');
        $nav.addClass('active').attr('aria-selected', 'true');
        $pane.addClass('active show');
        this._cpaApplyOpenPageChrome();
        this._cpaPaintActiveNotebookTab();
        this._cpaPaintNotebookRelatedButtons();
        return true;
    },

    _restoreMisBudgetState: function () {
        var self = this;
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        this._cpaStampNotebookPageNames();
        var pageId = false;
        var scrollTop = null;
        var raw = window.localStorage.getItem(key);
        if (raw) {
            try {
                var state = JSON.parse(raw);
                pageId = normalizePageId(state.page);
                if (state.scrollTop || state.scrollTop === 0) {
                    scrollTop = state.scrollTop;
                }
            } catch (e) { /* ignore */ }
        }
        var ctx = (this.state && this.state.context) || {};
        var parent = this.getParent && this.getParent();
        var keepPage = parent && parent._cpaBudgetKeepPage
            ? normalizePageId(parent._cpaBudgetKeepPage) : '';
        // Keep-page (current tab at button click) wins — never jump to Budget CY.
        if (keepPage) {
            pageId = keepPage;
        } else if (ctx.cpa_budget_force_open_page) {
            pageId = normalizePageId(ctx.cpa_budget_force_open_page);
        } else if (!pageId && this.state.data && this.state.data.budget_ui_notebook_page) {
            pageId = normalizePageId(this.state.data.budget_ui_notebook_page);
        } else if (!pageId && ctx.cpa_budget_open_page) {
            pageId = normalizePageId(ctx.cpa_budget_open_page);
        }
        if (!pageId) {
            pageId = 'budget_income';
        }

        var applyPage = function () {
            return self._cpaForceNotebookPage(pageId);
        };

        applyPage();
        setTimeout(applyPage, 50);
        setTimeout(applyPage, 200);
        setTimeout(applyPage, 500);
        setTimeout(function () {
            if (self._cpaBudgetClearKeywordFilter) {
                self._cpaBudgetClearKeywordFilter(true);
            }
        }, 80);
        if (scrollTop !== null) {
            setTimeout(function () {
                var $content = $('.o_content');
                if ($content.length) {
                    $content.scrollTop(scrollTop);
                }
            }, 120);
        }
        setTimeout(function () {
            self._cpaEnsureDuesClientGroup();
        }, 250);
    },

        _cpaEnsureDuesClientGroup: function () {
            // Dues clubs by customer in Python; do not rewrite Budget CY grouping.
            return;
        },
});

});

