/**
 * Phone layout of My Activity Dashboard: only on a small screen, for a browser tab that opened /my-activity or
 * the dashboard itself. It puts the class o_erp_m on <html>, and every rule of erp_service_mobile.css starts
 * with that class. Presentation only: rows, buttons and handlers stay the ones of the normal dashboard.
 */
(function () {
    "use strict";

    var KEY = "cpabooks_erp_mobile";
    var query;
    var wanted = false;
    if (window.erpMobile || !window.matchMedia) {
        return;
    }
    try {
        wanted = window.sessionStorage.getItem(KEY) === "1";
    } catch (e) {
        /* private mode: enter() is called when the dashboard opens */
    }
    query = window.matchMedia("(max-width: 767.98px), (max-width: 991.98px) and (pointer: coarse)");

    function isOn() {
        return wanted && query.matches;
    }
    function text(node) {
        return ((node && node.textContent) || "").replace(/\s+/g, " ").trim();
    }
    /** Plain list tables become cards: each cell gets its column title. Calendars / matrices keep their grid. */
    function markTable(table) {
        var heads = table.tHead && table.tHead.rows.length === 1 ? table.tHead.rows[0].cells : [];
        var labels = Array.prototype.map.call(heads, text);
        if (table.closest(".o_vtf_weekly_pane") || labels.length < 4 || labels.length > 14 || table.tHead.querySelector("[colspan]:not([colspan='1'])")) {
            return;
        }
        table.classList.add("o_erp_m_cards");
        Array.prototype.forEach.call(table.tBodies, function (body) {
            Array.prototype.forEach.call(body.rows, function (row) {
                if (row.cells.length !== labels.length) {
                    row.classList.add("o_erp_m_full");
                    return;
                }
                Array.prototype.forEach.call(row.cells, function (cell, index) {
                    var value = text(cell);
                    var control = cell.querySelector("input, select, button, a, img, textarea");
                    if (cell.getAttribute("data-m-label") !== labels[index]) {
                        cell.setAttribute("data-m-label", labels[index]);
                    }
                    if (labels[index] === "Sr." || labels[index] === "Sr" || labels[index] === "#") {
                        cell.classList.add("o_erp_m_sr");
                    }
                    if (!labels[index] && cell.querySelector("input[type='checkbox']")) {
                        cell.classList.add("o_erp_m_check");
                        row.classList.add("o_erp_m_pick");
                    }
                    if (cell.matches(".o_erp_col_activity, .o_erp_col_name")) {
                        cell.classList.add("o_erp_m_title");
                    }
                    cell.classList.toggle("o_erp_m_blank", !control && (!value || value === "-" || value === "—"));
                });
            });
        });
    }
    function decorate(form) {
        if (!isOn()) {
            return;
        }
        Array.prototype.forEach.call(form.querySelectorAll(".o_notebook .tab-pane table"), markTable);
        if (form.closest(".o_action")) {
            form.closest(".o_action").classList.add("o_erp_m_dash");
        }
        if (!form._erpMobileTabs) {
            form._erpMobileTabs = true;
            form.addEventListener("click", function (ev) {
                var link = ev.target.closest(".o_notebook_headers .nav-link");
                if (link) {
                    // The chosen tab stays in view, and a long list starts from its top.
                    window.setTimeout(function () {
                        var strip = link.closest(".o_notebook_headers");
                        strip.scrollLeft += link.getBoundingClientRect().left - (strip.clientWidth - link.offsetWidth) / 2;
                        if (strip.getBoundingClientRect().top < 4) {
                            strip.parentNode.scrollIntoView();
                        }
                    }, 60);
                }
            });
        }
    }
    function refresh() {
        document.documentElement.classList.toggle("o_erp_m", isOn());
        Array.prototype.forEach.call(document.querySelectorAll(".o_erp_my_activity_dashboard_form"), decorate);
    }

    /** The dashboard was opened in this tab (from the link or from a menu). */
    function enter() {
        if (wanted) {
            return;
        }
        wanted = true;
        try {
            window.sessionStorage.setItem(KEY, "1");
        } catch (e) {
            /* private mode: kept for this page only */
        }
        refresh();
    }

    window.erpMobile = {isOn: isOn, enter: enter, decorate: decorate};
    if (query.addEventListener) {
        query.addEventListener("change", refresh);
    } else {
        query.addListener(refresh);
    }
    refresh();
})();
