/** @odoo-module **/
import { _, core, legacyAction, LegacyDialog, registerLegacyAction, legacyRpc as rpc, loadChartJs, chartV2ToV4, currentAppXmlid, onShellUpdate, openMenuByXmlid } from "@co_cafm/js/legacy_compat";
import { user } from "@web/core/user";
import * as cafm_cpa_shell from "@co_cafm/js/cafm_shell_sidebar";

const $ = window.jQuery;
const _t = core._t;
    var AMC_STEPS = [
        {step: 1, label: "Client / Project", xmlid: "co_cafm.action_cafm_cpa_projects", theme: "contract"},
        {step: 2, label: "Create AMC Contract", xmlid: "co_cafm.action_cafm_cpa_amc", theme: "contract"},
        {step: 3, label: "Setup SLA", xmlid: "co_cafm.action_cafm_cpa_priority", theme: "ops"},
        {step: 4, label: "PPM Setup", xmlid: "co_cafm.action_cafm_ppm_setup_wizard", theme: "ops"},
        {step: 5, label: "Generate PPM", xmlid: "co_cafm.action_cafm_ppm_generate_wizard", theme: "ops"},
        {step: 6, label: "AMC Call", xmlid: "co_cafm.action_cafm_amc_call_form", theme: "ops"},
        {step: 7, label: "Stock Issue", xmlid: "co_cafm.action_cafm_stock_issue_amc", theme: "materials"},
        {step: 8, label: "Cont. Order / Billing", xmlid: "co_cafm.action_cafm_cpa_contract_orders", theme: "billing"},
        {step: 9, label: "Invoice", xmlid: "co_cafm.action_cafm_cpa_amc_invoices", theme: "billing"},
        {step: 10, label: "Client SOA", xmlid: "co_cafm.action_cafm_client_soa_single_project", theme: "billing"},
    ];

    var VAR_STEPS = [
        {step: 1, label: "Create Quotation", xmlid: "sale.action_quotations_with_onboarding", theme: "contract"},
        {step: 2, label: "Create Project", xmlid: "co_cafm.action_cafm_cpa_projects", theme: "contract"},
        {step: 3, label: "Stock Issue", xmlid: "co_cafm.action_cafm_stock_issue_var", theme: "materials"},
        {step: 4, label: "Direct Purchase", xmlid: "purchase.purchase_rfq", theme: "materials"},
        {step: 5, label: "Invoice", xmlid: "account.action_move_out_invoice_type", theme: "billing"},
    ];

    function syncShell() {
        try {
            cafm_cpa_shell.requestSyncSidebar(true);
        } catch (e) {
            // optional
        }
    }

    function pathFromAction(action) {
        var ctx = (action && action.context) || {};
        if (ctx.cafm_path === "var" || ctx.cafm_path === "amc") {
            return ctx.cafm_path;
        }
        var tag = (action && action.tag) || "";
        return String(tag).indexOf("var") !== -1 ? "var" : "amc";
    }

    var CafmHowItWorks = legacyAction({
        contentTemplate: "CpabooksCafmHowItWorks",
        xmlDependencies: ["/co_cafm/static/src/xml/cafm_guide.xml"],
        events: {
            "click .o_cafm_flow_node": "_onNodeClick",
            "click .o_cafm_cycle_node": "_onNodeClick",
        },

        init: function (parent, action) {
            this._super(parent, action);
            this.pathKind = pathFromAction(action);
            this.steps = this.pathKind === "var" ? VAR_STEPS : AMC_STEPS;
            this.pageTitle =
                this.pathKind === "var" ? "Process Flow — VAR" : "Process Flow — AMC";
            this.centerTitle = this.pathKind === "var" ? "VAR" : "AMC";
        },

        start: function () {
            var self = this;
            this.set("title", this.pageTitle);
            syncShell();
            return this._super.apply(this, arguments).then(function () {
                self._renderFlow(self.$(".o_cafm_how_flow"));
                self._renderCycle(self.$(".o_cafm_cycle_ring"));
            });
        },

        _renderFlow: function ($tree) {
            if (!$tree || !$tree.length) {
                return;
            }
            $tree.empty();
            $tree.append(
                $('<div class="o_cafm_flow_root_node"/>').text(
                    this.pathKind === "var" ? "VAR (no AMC)" : "AMC Cycle"
                )
            );
            $tree.append($('<div class="o_cafm_flow_connector"/>'));
            var $col = $('<div class="o_cafm_flow_column"/>');
            _.each(this.steps, function (node) {
                var $n = $(
                    '<a href="#" class="o_cafm_flow_node o_cafm_theme_' + node.theme + '"/>'
                );
                $n.attr({"data-xmlid": node.xmlid, title: node.label});
                $n.text(node.step + ". " + node.label);
                $col.append($n);
                $col.append($('<div class="o_cafm_flow_connector short"/>'));
            });
            $col.children(".o_cafm_flow_connector.short").last().remove();
            $tree.append($col);
        },

        _renderCycle: function ($ring) {
            if (!$ring || !$ring.length) {
                return;
            }
            $ring.empty();
            var total = this.steps.length;
            _.each(this.steps, function (step, index) {
                var angle = (360 / total) * index - 90;
                var $node = $(
                    '<a href="#" class="o_cafm_cycle_node o_cafm_theme_' + step.theme + '"/>'
                );
                $node.attr({
                    "data-xmlid": step.xmlid,
                    "data-step": step.step,
                    title: step.label,
                    style: "--cafm-angle: " + angle + "deg;",
                });
                $node.append($('<span class="o_cafm_cycle_step"/>').text(step.step));
                $node.append($('<span class="o_cafm_cycle_label"/>').text(step.label));
                $ring.append($node);
            });
        },

        _onNodeClick: function (ev) {
            ev.preventDefault();
            var xmlid = $(ev.currentTarget).data("xmlid");
            if (xmlid) {
                this.do_action(xmlid).guardedCatch(function () {});
            }
        },
    });

    registerLegacyAction("cafm_cpa_how_amc", CafmHowItWorks);
    registerLegacyAction("cafm_cpa_how_var", CafmHowItWorks);
    // Legacy tags → AMC combined page
    registerLegacyAction("cafm_cpa_organogram", CafmHowItWorks);
    registerLegacyAction("cafm_cpa_process_cycle", CafmHowItWorks);
    registerLegacyAction("cafm_cpa_amc_flowchart", CafmHowItWorks);
    registerLegacyAction("cafm_cpa_amc_cycle", CafmHowItWorks);
    registerLegacyAction("cafm_cpa_var_flowchart", CafmHowItWorks);
    registerLegacyAction("cafm_cpa_var_cycle", CafmHowItWorks);

    export { CafmHowItWorks };

