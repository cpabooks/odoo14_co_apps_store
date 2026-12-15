odoo.define("co_erp_tally.erp_services.cpt_task_select", function (require) {
    "use strict";

    var BasicFields = require("web.basic_fields");
    var Dialog = require("web.Dialog");
    var FormController = require("web.FormController");
    var ListRenderer = require("web.ListRenderer");

    function isCptTaskList(renderer) {
        return renderer.arch && renderer.arch.attrs && renderer.arch.attrs.class &&
            renderer.arch.attrs.class.indexOf("o_erp_cpt_contract_tasks_list") !== -1;
    }

    BasicFields.FieldBoolean.include({
        _onChange: function () {
            if (this.name === "cpt_zero_select") {
                return;
            }
            return this._super.apply(this, arguments);
        },
    });

    ListRenderer.include({
        _renderHeaderCell: function (node) {
            var $th = this._super.apply(this, arguments);
            if (isCptTaskList(this) && node.attrs && node.attrs.name === "cpt_zero_select") {
                var $all = $("<input>", {
                    type: "checkbox",
                    class: "o_cpt_select_all",
                    title: "Select all",
                });
                $th.prepend($all);
            }
            return $th;
        },
        _renderView: function () {
            var result = this._super.apply(this, arguments);
            var self = this;
            if (!isCptTaskList(this)) {
                return result;
            }
            return Promise.resolve(result).then(function () {
                var $header = self.$("th").filter(function () {
                    return $(this).find(".o_cpt_select_all").length;
                }).first();
                var colIndex = $header.index();
                self.$("tbody tr.o_data_row").each(function () {
                    var $td = colIndex >= 0 ? $(this).children("td").eq(colIndex) : $();
                    if (!$td.length) {
                        $td = $(this).find(".o_field_boolean").closest("td").first();
                    }
                    $td.find(".o_field_widget, .o_field_boolean").css({display: "inline-block", visibility: "visible"});
                    var $input = $td.find("input[type='checkbox']").first();
                    if (!$input.length) {
                        $input = $("<input>", {type: "checkbox", class: "o_cpt_row_select"});
                        $td.prepend($input);
                    } else {
                        $input.addClass("o_cpt_row_select").prop("disabled", false);
                    }
                });
                self.$el.off(".cptSelectAll");
                self.$el.on("mousedown.cptSelectAll click.cptSelectAll", ".o_cpt_select_all, .o_cpt_row_select", function (ev) {
                    ev.stopPropagation();
                });
                self.$el.on("click.cptSelectAll", ".o_cpt_select_all", function (ev) {
                    ev.stopPropagation();
                    self.$(".o_cpt_row_select").prop("checked", ev.currentTarget.checked);
                });
                self.$el.on("click.cptSelectAll", ".o_cpt_row_select", function () {
                    var $rows = self.$(".o_cpt_row_select");
                    self.$(".o_cpt_select_all").prop("checked", $rows.length && $rows.filter(":checked").length === $rows.length);
                });
            });
        },
    });

    FormController.include({
        _onButtonClicked: function (event) {
            var attrs = event.data && event.data.attrs;
            if (!attrs || attrs.name !== "action_cpt_zero_selected_task_values") {
                return this._super.apply(this, arguments);
            }
            event.stopPropagation();
            var record = this.model.get(this.handle);
            var lines = (record.data.task_ids && record.data.task_ids.data) || [];
            var ids = [];
            var self = this;
            _.each(lines, function (line) {
                var checked = self.$("tr[data-id='" + line.id + "'] .o_cpt_row_select").prop("checked");
                if (checked && line.res_id) {
                    ids.push(line.res_id);
                }
            });
            if (!ids.length) {
                Dialog.alert(this, "Tick Select on the tasks whose amounts should become zero.");
                return Promise.resolve();
            }
            return this._rpc({
                model: "erp.service.contract",
                method: "action_cpt_zero_selected_task_values",
                args: [[record.res_id]],
                context: _.extend({}, record.getContext(), {cpt_zero_task_ids: ids}),
            }).then(function () {
                return self.reload();
            });
        },
    });
});
