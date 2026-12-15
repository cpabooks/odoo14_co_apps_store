odoo.define("co_erp_tally.erp_services.list_renderer_group_pager_guard", function (require) {
    "use strict";

    /**
     * Odoo 14 ListRenderer mounts OWL Pager on open groups, then binds
     * pager.el.addEventListener without a null check. Soft reload / concurrent
     * re-render can leave pager.el null after mount → TypeError and blank view.
     */
    var ListRenderer = require("web.ListRenderer");
    var Pager = require("web.Pager");
    var ComponentWrapper = require("web.OwlCompatibility").ComponentWrapper;

    ListRenderer.include({
        _renderGroupPager: function (group, target) {
            if (!target) {
                return;
            }
            var currentMinimum = group.offset + 1;
            var limit = group.limit;
            var size = group.count;
            if (!this._shouldRenderPager(currentMinimum, limit, size)) {
                return;
            }
            var self = this;
            var pager = new ComponentWrapper(this, Pager, {
                currentMinimum: currentMinimum,
                limit: limit,
                size: size,
            });
            var pagerMounting = pager.mount(target).then(function () {
                if (!pager.el) {
                    return;
                }
                pager.el.addEventListener("pager-changed", function (ev) {
                    self._onPagerChanged(ev, group);
                });
                pager.el.addEventListener("click", function (ev) {
                    ev.stopPropagation();
                });
            });
            this.defs.push(pagerMounting);
            this.pagers.push(pager);
        },
    });
});
