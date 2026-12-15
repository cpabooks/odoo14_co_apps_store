odoo.define("co_erp_tally.tally.fta_node_dialog", function (require) {
    "use strict";

    var relational = require("web.relational_fields");

    var FTA_MODEL = "vat.report.fta.node";

    // VAT Reports - FTA: a Children row opened from a read-only form used the
    // default read-only o2m popup (its Save only changes the parent's local
    // data). Open it instead as its own form popup in edit mode, which saves
    // straight to the database, then reload the parent so totals refresh.
    relational.FieldOne2Many.include({
        _onOpenRecord: function (ev) {
            if (this.field.relation !== FTA_MODEL || this.mode !== "readonly") {
                return this._super.apply(this, arguments);
            }
            ev.stopPropagation();
            var self = this;
            var record = _.findWhere(this.value.data, {id: ev.data.id});
            if (!record || !record.res_id) {
                return this._super.apply(this, arguments);
            }
            return this.do_action({
                type: "ir.actions.act_window",
                name: record.data.name || "VAT Reports - FTA",
                res_model: FTA_MODEL,
                res_id: record.res_id,
                views: [[false, "form"]],
                target: "new",
                context: {fta_dialog: true, form_view_initial_mode: "edit"},
            }, {
                on_close: function () {
                    self.trigger_up("reload");
                },
            });
        },
    });
});
