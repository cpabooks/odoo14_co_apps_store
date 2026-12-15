odoo.define('co_erp_tally.erp_services.list_view_group_toggle', function (require) {
    'use strict';

    var ListController = require('web.ListController');
    // Side-effect: adds _freezeColumnWidths onto ListRenderer
    require('web.EditableListRenderer');
    var ListRenderer = require('web.ListRenderer');

    /**
     * Odoo freezes list columns to content width, so few-column trees
     * (e.g. Task in Progress) leave empty space on the right. Stretch the
     * table to the content pane and let Title/name absorb leftover width.
     */
    function _erpStretchListTable(renderer) {
        if (!document.body.classList.contains('o_erp_services_dark_shell')) {
            return;
        }
        if (renderer.el && renderer.el.closest('.o_cpabooks_task_list_compact')) {
            return;
        }
        if (!renderer || !renderer.el || renderer.el.closest('.o_form_view')) {
            // Do not force-stretch embedded x2many lists inside forms
            return;
        }
        var table = renderer.el.getElementsByClassName('o_list_table')[0];
        if (!table) {
            return;
        }
        table.style.width = '100%';
        table.style.minWidth = '100%';
        var flexNames = ['task_list_name', 'name', 'display_name', 'partner_id', 'project_id', 'task_id'];
        for (var i = 0; i < flexNames.length; i++) {
            var th = table.querySelector('thead th[data-name="' + flexNames[i] + '"]');
            if (th) {
                th.style.width = 'auto';
                th.style.maxWidth = '';
                // Prevent Task/Title column from collapsing after grouped renders.
                th.style.minWidth = flexNames[i] === 'name' ? '240px' : '200px';
                break;
            }
        }
    }

    ListRenderer.include({
        _freezeColumnWidths: function () {
            var result = this._super.apply(this, arguments);
            _erpStretchListTable(this);
            return result;
        },
    });

    ListController.include({
        renderButtons: function ($node) {
            this._super.apply(this, arguments);
            if (this.$buttons && this.renderer) {
                var self = this;
                var $toggleBtn = $('<button type="button" class="btn btn-secondary o_list_button_toggle_groups ml-2" style="display: none; margin-left: 8px;" title="Toggle Expand/Collapse All"><i class="fa fa-chevron-circle-down"></i> Expand All</button>');

                var $target = this.$buttons.find('.o_list_button_discard, .o_list_button_add').last();
                if ($target.length) {
                    $target.after($toggleBtn);
                } else {
                    this.$buttons.append($toggleBtn);
                }

                var expandedState = false;
                $toggleBtn.on('click', function (e) {
                    e.preventDefault();
                    expandedState = !expandedState;
                    if (expandedState) {
                        $toggleBtn.html('<i class="fa fa-chevron-circle-up"></i> Collapse All');
                        self.$('.o_group_header:not(.o_group_open)').each(function () {
                            $(this).trigger('click');
                        });
                    } else {
                        $toggleBtn.html('<i class="fa fa-chevron-circle-down"></i> Expand All');
                        self.$('.o_group_header.o_group_open').each(function () {
                            $(this).trigger('click');
                        });
                    }
                });

                this._updateToggleBtnVisibility = function () {
                    var hasGroups = self.$('.o_group_header').length > 0;
                    $toggleBtn.toggle(hasGroups);

                    var hasOpenGroups = self.$('.o_group_header.o_group_open').length > 0;
                    expandedState = hasOpenGroups;
                    if (expandedState) {
                        $toggleBtn.html('<i class="fa fa-chevron-circle-up"></i> Collapse All');
                    } else {
                        $toggleBtn.html('<i class="fa fa-chevron-circle-down"></i> Expand All');
                    }
                };

                setTimeout(function () {
                    if (self._updateToggleBtnVisibility) {
                        self._updateToggleBtnVisibility();
                    }
                    _erpStretchListTable(self.renderer);
                }, 250);
            }
        },

        update: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function (result) {
                if (self._updateToggleBtnVisibility) {
                    self._updateToggleBtnVisibility();
                }
                _erpStretchListTable(self.renderer);
                return result;
            });
        },
    });
});

