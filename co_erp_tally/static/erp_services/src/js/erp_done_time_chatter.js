odoo.define("co_erp_tally.erp_services.done_time_chatter", function (require) {
    "use strict";

    /**
     * Activity Mark Done (chatter, kanban / list activity popover) asks
     * "how much time did it take?" first: it opens the Done: Time Spent popup
     * (erp.done.time.wizard), which logs the timesheet and marks the activity done.
     * Mark Done by uploading a document keeps the standard flow.
     */
    require("mail.Activity");
    var fieldRegistry = require("web.field_registry");
    var { registerInstancePatchModel } = require("mail/static/src/model/model_core.js");

    function openAction(rpc, activityIds, feedback, scheduleNext) {
        return rpc({
            model: "erp.done.time.wizard",
            method: "action_open",
            args: [],
            kwargs: {
                activity_ids: activityIds,
                feedback: feedback || false,
                schedule_next: !!scheduleNext,
            },
        });
    }

    // Chatter (owl mail models)
    registerInstancePatchModel("mail.activity", "co_erp_tally/static/src/js/erp_done_time_chatter.js", {
        async markAsDone({ attachments = [], feedback = false }) {
            if (attachments && attachments.length) {
                return this._super(...arguments);
            }
            const thread = this.thread;
            const action = await this.async(() => openAction(this.env.services.rpc, [this.id], feedback, false));
            this.env.bus.trigger("do-action", {
                action,
                options: {
                    on_close: () => {
                        if (thread) {
                            thread.refresh();
                            thread.refreshActivities();
                        }
                    },
                },
            });
        },
        async markAsDoneAndScheduleNext({ feedback }) {
            const thread = this.thread;
            const action = await this.async(() => openAction(this.env.services.rpc, [this.id], feedback, true));
            this.env.bus.trigger("do-action", {
                action,
                options: {
                    on_close: () => {
                        if (thread) {
                            thread.refresh();
                            thread.refreshActivities();
                        }
                    },
                },
            });
        },
    });

    // Kanban / list activity popover (legacy widget)
    var legacyPatch = {
        _markActivityDone: function (params) {
            var self = this;
            if (params.attachmentIds && params.attachmentIds.length) {
                return this._super.apply(this, arguments);
            }
            return openAction(this._rpc.bind(this), [params.activityID], params.feedback, false).then(function (action) {
                return self.do_action(action, {
                    on_close: function () {
                        self.trigger_up("reload", { keepChanges: true });
                    },
                });
            });
        },
        _markActivityDoneAndScheduleNext: function (params) {
            var self = this;
            return openAction(this._rpc.bind(this), [params.activityID], params.feedback, true).then(function (action) {
                return self.do_action(action, {
                    on_close: function () {
                        self.trigger_up("reload", { keepChanges: true });
                    },
                });
            });
        },
    };
    ["kanban_activity", "list_activity"].forEach(function (name) {
        var Widget = fieldRegistry.get(name);
        if (Widget) {
            Widget.include(legacyPatch);
        }
    });
});
