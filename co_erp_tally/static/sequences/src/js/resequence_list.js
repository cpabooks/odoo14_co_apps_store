odoo.define('co_erp_tally.sequences.resequence_list', function (require) {
    'use strict';

    var ListController = require('web.ListController');

    function isReSequenceAction(action) {
        return action
            && action.res_model === 'ir.sequence'
            && action.context
            && action.context.cpabooks_resequence_list;
    }

    function rowFromRecord(record) {
        return {
            id: record.res_id,
            data: record.data || {},
        };
    }

    function getSelectedRows(controller) {
        return (controller.getSelectedRecords() || []).map(rowFromRecord);
    }

    function getPageRows(controller) {
        var state = controller.model.get(controller.handle);
        return ((state && state.data) || []).map(rowFromRecord);
    }

    function hasUnlockedRows(rows) {
        return rows.some(function (row) {
            return !row.data.cpabooks_sequence_locked;
        });
    }

    function allRowsLocked(rows) {
        return rows.length > 0 && rows.every(function (row) {
            return !!row.data.cpabooks_sequence_locked;
        });
    }

    ListController.include({
        /**
         * Odoo 14 draws tree header buttons only after a row is ticked.
         * Re-Sequences keeps Lock and Reset beside Create with no selection.
         */
        _renderHeaderButtons: function () {
            if (!isReSequenceAction(this.action)) {
                return this._super.apply(this, arguments);
            }
            var selected = (this.selectedRecords || []).slice();
            if (!selected.length) {
                this.selectedRecords = ['__cpabooks_show_header__'];
            }
            var result = this._super.apply(this, arguments);
            this.selectedRecords = selected;
            this._cpabooksUpdateHeaderButtons();
            return result;
        },

        _updateSelectionBox: function () {
            this._super.apply(this, arguments);
            if (isReSequenceAction(this.action)) {
                this._cpabooksUpdateHeaderButtons();
            }
        },

        _onFieldChanged: function (event) {
            var result = this._super.apply(this, arguments);
            if (
                isReSequenceAction(this.action)
                && event.data.changes
                && Object.prototype.hasOwnProperty.call(event.data.changes, 'cpabooks_sequence_locked')
            ) {
                this._cpabooksUpdateHeaderButtons();
            }
            return result;
        },

        _cpabooksUpdateHeaderButtons: function () {
            if (!this.$buttons) {
                return;
            }
            this.$cpabooksResetBtn = this.$buttons.find('.o_cpabooks_reset_prefix_btn');
            this.$cpabooksLockBtn = this.$buttons.find('.o_cpabooks_lock_toggle_btn');
            var selected = getSelectedRows(this);
            var pageRows = getPageRows(this);
            var labelRows = selected.length ? selected : pageRows;

            if (this.$cpabooksLockBtn && this.$cpabooksLockBtn.length) {
                this.$cpabooksLockBtn.prop('disabled', false);
                this.$cpabooksLockBtn.removeClass('disabled o_hidden');
                this.$cpabooksLockBtn.text(allRowsLocked(labelRows) ? 'Unlock' : 'Lock');
            }

            if (this.$cpabooksResetBtn && this.$cpabooksResetBtn.length) {
                var enabled = selected.length ? hasUnlockedRows(selected) : hasUnlockedRows(pageRows);
                this.$cpabooksResetBtn.prop('disabled', !enabled);
                this.$cpabooksResetBtn.toggleClass('disabled', !enabled);
                this.$cpabooksResetBtn.removeClass('o_hidden');
            }
        },
    });
});
