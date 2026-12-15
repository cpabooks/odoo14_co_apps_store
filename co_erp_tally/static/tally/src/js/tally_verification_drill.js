odoo.define('co_erp_tally.tally.verification_drill', function (require) {
"use strict";

var FormController = require('web.FormController');
var ListController = require('web.ListController');
var rpc = require('web.rpc');

FormController.include({
    events: _.extend({}, FormController.prototype.events, {
        'click a.cpa_verif_drill': '_onVerifDrillClick',
    }),

    _onVerifDrillClick: function (ev) {
        ev.preventDefault();
        if (this.modelName !== 'tally.ledger.verification.wizard') {
            return;
        }
        var $el = $(ev.currentTarget);
        var handle = this.model.get(this.handle);
        if (!handle || !handle.res_id) {
            return;
        }
        var self = this;
        var extra = {
            company_ids: ($el.attr('data-company-ids') || '').split(',').filter(Boolean).map(Number),
            account_ids: ($el.attr('data-account-ids') || '').split(',').filter(Boolean).map(Number),
        };
        rpc.query({
            model: 'tally.ledger.verification.wizard',
            method: 'action_drill_verification',
            args: [
                [handle.res_id],
                $el.attr('data-page-code') || '',
                parseInt($el.attr('data-month'), 10) || 0,
                $el.attr('data-side') || '',
                extra,
            ],
        }).then(function (action) {
            if (action) {
                self.do_action(action);
            }
        });
    },
});

ListController.include({
    renderButtons: function ($node) {
        this._super.apply(this, arguments);
        this._renderVerifDrillButtons($node);
    },

    _getVerifDrillContext: function () {
        var ctx = (this.initialState && this.initialState.context) || {};
        if (!ctx.cpa_verif_drill) {
            ctx = (this.renderer && this.renderer.state && this.renderer.state.context) || {};
        }
        return ctx || {};
    },

    _renderVerifDrillButtons: function ($node) {
        if (this.modelName !== 'account.move.line' || !this.$buttons) {
            return;
        }
        var ctx = this._getVerifDrillContext();
        if (!ctx.cpa_verif_drill) {
            return;
        }
        this.$buttons.find('.o_cpa_verif_drill_btn').remove();

        var current = ctx.cpa_verif_view || 'vouchers';
        if (ctx.cpa_verif_mode === 'journal_items' && current === 'vouchers') {
            current = 'journal_items';
        }

        var buttons = [
            {
                view: 'ledger',
                label: current === 'ledger' ? 'Exit Ledger Wise' : 'Show Ledger Wise',
                active: current === 'ledger',
            },
            {
                view: 'branch',
                label: current === 'branch' ? 'Exit Branch Wise' : 'Show Branch Wise',
                active: current === 'branch',
            },
            {
                view: 'journal_items',
                label: current === 'journal_items' ? 'Exit Journal Items' : 'Show Journal Items',
                active: current === 'journal_items',
            },
        ];

        // Prepend in reverse so final order is Ledger | Branch | Journal Items
        for (var i = buttons.length - 1; i >= 0; i--) {
            var spec = buttons[i];
            var $btn = $('<button type="button"/>')
                .addClass('btn btn-secondary o_cpa_verif_drill_btn')
                .toggleClass('btn-primary', !!spec.active)
                .attr('data-verif-view', spec.view)
                .text(spec.label)
                .on('click', this.proxy('_onVerifDrillViewClick'));
            this.$buttons.prepend($btn);
        }

        if ($node && $node.length && !$.contains($node[0], this.$buttons[0])) {
            this.$buttons.appendTo($node);
        }
    },

    _onVerifDrillViewClick: function (ev) {
        ev.preventDefault();
        var $btn = $(ev.currentTarget);
        var targetView = $btn.attr('data-verif-view') || 'vouchers';
        var ctx = this._getVerifDrillContext();
        var wizardId = ctx.cpa_verif_wizard_id;
        if (!wizardId) {
            return;
        }
        var current = ctx.cpa_verif_view || 'vouchers';
        if (ctx.cpa_verif_mode === 'journal_items' && (!ctx.cpa_verif_view || ctx.cpa_verif_view === 'vouchers')) {
            current = 'journal_items';
        }
        // Same button again = exit back to flat vouchers
        var nextView = (current === targetView) ? 'vouchers' : targetView;

        var self = this;
        rpc.query({
            model: 'tally.ledger.verification.wizard',
            method: 'action_verif_set_drill_view',
            args: [
                [wizardId],
                ctx.cpa_verif_page_code || '',
                parseInt(ctx.cpa_verif_month_num, 10) || 0,
                ctx.cpa_verif_side || '',
                nextView,
                ctx.cpa_verif_extra || {},
            ],
        }).then(function (action) {
            if (!action) {
                return;
            }
            // Replace current drill action (avoid breadcrumb stack growth)
            self.trigger_up('history_back');
            setTimeout(function () {
                self.do_action(action);
            }, 50);
        });
    },
});

});
