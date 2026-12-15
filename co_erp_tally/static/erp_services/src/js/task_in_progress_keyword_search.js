odoo.define('co_erp_tally.erp_services.task_in_progress_keyword_search', function (require) {
    'use strict';

    var ListController = require('web.ListController');
    var Domain = require('web.Domain');

    var STORAGE_KEY = 'cpa_task_in_progress_kw';

    function taskProgressKeywordDomain(kw) {
        var tokens = _.filter((kw || '').trim().split(/\s+/), Boolean);
        if (!tokens.length) {
            return [];
        }
        var groups = _.map(tokens, function (token) {
            return [
                '|', '|', '|', '|',
                ['name', 'ilike', token],
                ['task_seq', 'ilike', token],
                ['partner_id', 'ilike', token],
                ['project_id', 'ilike', token],
                ['contract_scope_id', 'ilike', token],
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

    ListController.include({
        init: function () {
            this._super.apply(this, arguments);
            this._taskProgressKeyword = '';
            try {
                this._taskProgressKeyword = window.sessionStorage.getItem(STORAGE_KEY) || '';
            } catch (e) {
                this._taskProgressKeyword = '';
            }
        },

        start: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                self._ensureTaskProgressKeywordSearch();
            });
        },

        update: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function (result) {
                self._ensureTaskProgressKeywordSearch();
                return result;
            });
        },

        _isErpTaskInProgressList: function () {
            var arch = this.renderer && this.renderer.arch;
            var cls = (arch && arch.attrs && arch.attrs.class) || '';
            if (cls.indexOf('o_cpabooks_task_in_progress_tree') !== -1) {
                return true;
            }
            return !!(this.$el && this.$el.hasClass('o_cpabooks_task_in_progress_tree'));
        },

        _ensureTaskProgressKeywordSearch: function () {
            if (!this._isErpTaskInProgressList()) {
                return;
            }
            var $action = this.$el.closest('.o_action');
            if (!$action.length) {
                return;
            }
            $action.addClass('cpa_erp_task_progress_action');
            var $cp = $action.find('.o_control_panel').first();
            if (!$cp.length) {
                return;
            }
            var $box = $cp.find('.cpa_task_progress_keyword_search');
            if (!$box.length) {
                $box = $(
                    '<div class="cpa_task_progress_keyword_search">' +
                        '<input type="search" class="cpa_task_progress_keyword_input" ' +
                        'placeholder="Search task, TID, customer, scope…" autocomplete="off" ' +
                        'aria-label="Task in Progress keyword search"/>' +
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
            $box.find('input').val(this._taskProgressKeyword || '');
            var self = this;
            $action.off('input.cpaTaskProgKw change.cpaTaskProgKw')
                .on(
                    'input.cpaTaskProgKw change.cpaTaskProgKw',
                    '.cpa_task_progress_keyword_input',
                    _.debounce(function () {
                        self._taskProgressKeyword = ($(this).val() || '').toString();
                        try {
                            window.sessionStorage.setItem(STORAGE_KEY, self._taskProgressKeyword);
                        } catch (e2) {
                            /* ignore */
                        }
                        self._applyTaskProgressKeywordSearch();
                    }, 180)
                );
            if (this._taskProgressKeyword && !this._taskProgressKeywordAppliedOnce) {
                this._taskProgressKeywordAppliedOnce = true;
                this._applyTaskProgressKeywordSearch();
            }
        },

        _applyTaskProgressKeywordSearch: function () {
            if (!this.searchModel || !this._isErpTaskInProgressList()) {
                return;
            }
            var query = this.searchModel.get('query') || {};
            this._onSearch(_.extend({}, query, {offset: 0, groupsOffset: 0}));
        },

        _onSearch: function (searchQuery) {
            if (!this._isErpTaskInProgressList()) {
                return this._super.apply(this, arguments);
            }
            var kwDomain = taskProgressKeywordDomain(this._taskProgressKeyword);
            var domain = Domain.prototype.normalizeArray(
                [].concat(searchQuery.domain || [], kwDomain)
            );
            return this.reload(_.extend({}, searchQuery, {
                offset: 0,
                groupsOffset: 0,
                domain: domain,
            }));
        },
    });
});
