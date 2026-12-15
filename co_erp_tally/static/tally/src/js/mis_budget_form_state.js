odoo.define('co_erp_tally.tally.mis_budget_form_state', function (require) {
"use strict";

var FormRenderer = require('web.FormRenderer');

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

function getPageId($tab) {
    return $tab.attr('name') || $tab.attr('id') || $tab.data('page') || '';
}

function getCurrentPage($root) {
    return $root.find('.o_notebook .tab-pane.active');
}

FormRenderer.include({
    _renderView: function () {
        var self = this;
        return this._super.apply(this, arguments).then(function () {
            self._bindMisBudgetState();
            self._storeCurrentMisBudgetState();
            self._restoreMisBudgetState();
        });
    },

    _bindMisBudgetState: function () {
        var self = this;
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        var $tabs = this.$('.o_notebook .nav-link');
        $tabs.off('.cpaMisBudgetState').on('click.cpaMisBudgetState', function () {
            setTimeout(function () {
                self._storeCurrentMisBudgetState();
            }, 0);
        });
        this.$el.off('click.cpaMisBudgetStateButtons').on('click.cpaMisBudgetStateButtons', 'button, a', function () {
            self._storeCurrentMisBudgetState();
        });
        this.$el.off('.cpaMisBudgetState').on('scroll.cpaMisBudgetState', function () {
            self._storeMisBudgetScroll();
        });
        $('.o_content').off('.cpaMisBudgetState').on('scroll.cpaMisBudgetState', function () {
            self._storeMisBudgetScroll();
        });
    },

    _storeCurrentMisBudgetState: function () {
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        var $page = getCurrentPage(this.$el);
        var raw = window.localStorage.getItem(key);
        var state = raw ? JSON.parse(raw) : {};
        if ($page.length) {
            state.page = getPageId($page);
        }
        state.scrollTop = this._getMisBudgetScrollTop();
        window.localStorage.setItem(key, JSON.stringify(state));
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
        var state = raw ? JSON.parse(raw) : {};
        state.scrollTop = this._getMisBudgetScrollTop();
        window.localStorage.setItem(key, JSON.stringify(state));
    },

    _restoreMisBudgetState: function () {
        var key = getStateKey(this);
        if (!key) {
            return;
        }
        var raw = window.localStorage.getItem(key);
        if (!raw) {
            return;
        }
        var state = JSON.parse(raw);
        var pageId = state.page;
        if (pageId) {
            var $page = this.$('.o_notebook .tab-pane').filter(function () {
                return getPageId($(this)) === pageId;
            }).first();
            if ($page.length) {
                var pageDomId = $page.attr('id');
                var $nav = this.$('.o_notebook .nav-link[href="#' + pageDomId + '"]');
                if ($nav.length) {
                    $nav.trigger('click');
                }
            }
        }
        if (state.scrollTop || state.scrollTop === 0) {
            var scrollTop = state.scrollTop;
            setTimeout(function () {
                var $content = $('.o_content');
                if ($content.length) {
                    $content.scrollTop(scrollTop);
                }
            }, 100);
        }
    },
});

});
