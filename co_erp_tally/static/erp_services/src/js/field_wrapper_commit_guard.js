odoo.define("co_erp_tally.erp_services.field_wrapper_commit_guard", function (require) {
    "use strict";

    /**
     * Odoo 14 FieldWrapper.commitChanges assumes OWL componentRef.comp exists.
     * After dashboard HTML refresh / tab swap / destroy, the wrapper can remain
     * in allFieldWidgets with a null component. SAVE then throws:
     * TypeError: Cannot read properties of null (reading 'commitChanges')
     */
    var FieldWrapper = require("web.FieldWrapper");
    var BasicRenderer = require("web.BasicRenderer");

    var _fwCommit = FieldWrapper.prototype.commitChanges;
    FieldWrapper.prototype.commitChanges = function () {
        if (!this.componentRef || !this.componentRef.comp) {
            return Promise.resolve();
        }
        return _fwCommit.apply(this, arguments);
    };

    BasicRenderer.include({
        commitChanges: function (recordID) {
            var widgets = (this.allFieldWidgets && this.allFieldWidgets[recordID]) || [];
            var defs = _.map(widgets, function (widget) {
                if (!widget) {
                    return;
                }
                if (widget.isDestroyed && widget.isDestroyed()) {
                    return;
                }
                if (widget.componentRef && !widget.componentRef.comp) {
                    return Promise.resolve();
                }
                return widget.commitChanges();
            });
            return Promise.all(defs);
        },
    });
});
