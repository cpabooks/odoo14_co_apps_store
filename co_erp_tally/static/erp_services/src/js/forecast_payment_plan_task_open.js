odoo.define('co_erp_tally.erp_services.forecast_payment_plan_task_open', function (require) {
"use strict";

require('web.EditableListRenderer');
var ListRenderer = require('web.ListRenderer');

function findListRecord(nodes, recordId) {
    var found = null;
    var want = String(recordId);
    _.each(nodes || [], function (node) {
        if (found || !node) {
            return;
        }
        if (String(node.id) === want) {
            found = node;
            return;
        }
        if (node.data && (node.type === 'list' || node.type === 'group' || _.isArray(node.data))) {
            found = findListRecord(node.data, recordId);
        }
    });
    return found;
}

function isPaymentPlanTaskCell($td) {
    if ($td.hasClass('o_erp_forecast_plan_task_name') || $td.find('.o_erp_forecast_plan_task_name').length) {
        return true;
    }
    var $widget = $td.find('.o_field_widget');
    var name = $td.attr('data-name') || $widget.attr('name') || $widget.data('name') || '';
    return name === 'project_task_id';
}

ListRenderer.include({
    _onCellClick: function (event) {
        var $td = $(event.currentTarget);
        if (this.state && this.state.model === 'erp.document.payment.plan.line' && isPaymentPlanTaskCell($td)) {
            event.preventDefault();
            event.stopPropagation();
            if (event.stopImmediatePropagation) {
                event.stopImmediatePropagation();
            }
            var $tr = $td.closest('tr');
            var record = findListRecord(this.state.data, $tr.attr('data-id') || $tr.data('id'));
            var task = record && record.data && record.data.project_task_id;
            var taskId = task && (task.res_id || (task.data && task.data.id));
            if (!taskId) {
                return;
            }
            var self = this;
            this._rpc({
                model: 'project.task',
                method: 'get_formview_action',
                args: [[taskId]],
            }).then(function (action) {
                if (action) {
                    self.do_action(action);
                }
            });
            return;
        }
        return this._super.apply(this, arguments);
    },
});
});
