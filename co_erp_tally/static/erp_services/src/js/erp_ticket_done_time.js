odoo.define("co_erp_tally.erp_services.ticket_done_time", function (require) {
    "use strict";

    /**
     * Helpdesk ticket: clicking DONE on the status bar (form not in edit mode)
     * saved the ticket straight away, so no time was asked. Now it opens the
     * Done: Time Spent popup (erp.done.time.wizard) like activities and tasks;
     * Confirm logs the timesheet and sets the ticket to Done (Abdus 2026-12-14).
     * In edit mode the inline "Time Spent" box on the form still handles it.
     */
    var FormController = require("web.FormController");

    FormController.include({
        start: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                if (self.modelName === "helpdesk.ticket" && self.el && !self._erpTicketDoneHooked) {
                    self._erpTicketDoneHooked = true;
                    self.el.addEventListener("click", function (ev) { self._erpTicketDoneClick(ev); }, true);
                }
            });
        },

        _erpTicketDoneClick: function (ev) {
            var target = ev.target && ev.target.closest
                ? ev.target.closest(".o_statusbar_status button[data-value='done']") : null;
            if (!target || this.mode === "edit") {
                return;
            }
            var state = this.renderer && this.renderer.state;
            var recordId = state && state.res_id;
            if (!recordId || (state.data && state.data.ticket_state === "done")) {
                return;
            }
            ev.preventDefault();
            ev.stopPropagation();
            ev.stopImmediatePropagation();
            var self = this;
            return this._rpc({
                model: "erp.done.time.wizard",
                method: "action_open",
                args: [],
                kwargs: {activity_ids: [], task_ids: [], ticket_ids: [recordId]},
            }).then(function (action) {
                return self.do_action(action, {
                    on_close: function () { return self.reload(); },
                });
            });
        },
    });
});
