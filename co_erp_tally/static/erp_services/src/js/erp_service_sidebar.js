odoo.define("co_erp_tally.erp_services.sidebar", function (require) {
    "use strict";

    var ajax = require("web.ajax");
    var SIDEBAR_ID = "o_erp_services_sidebar";
    var RIGHTBAR_ID = "o_erp_services_rightbar";
    var TOPBAR_ID = "o_erp_services_top_quickbar";
    var THEME_TOGGLE_ID = "o_erp_theme_toggle";
    var CHROME_TOGGLE_ID = "o_erp_chrome_toggle";
    var TOP_NAV_ID = "o_erp_top_nav_menus";
    var NAV_LAYOUT_KEY = "co_erp_tally.nav_layout";
    var CHROME_TOPBAR_KEY = "co_erp_tally.show_topbar";
    var CHROME_SIDEBAR_KEY = "co_erp_tally.show_sidebar";
    var VAT_CREATE_BUTTON_ID = "o_erp_vat_create_activity_button";
    var ERP_APP_NAME = "ERP Services";
    var ICONS = {
        dashboard: "fa-dashboard",
        activity: "fa-calendar-check-o",
        task: "fa-tasks",
        project: "fa-folder-open-o",
        contract: "fa-file-text-o",
        budget: "fa-calculator",
        crm: "fa-bullseye",
        sales_quotation: "fa-shopping-cart",
        monthly_tables: "fa-table",
        service: "fa-briefcase",
        customer: "fa-user-o",
        reports: "fa-bar-chart",
        configuration: "fa-cog",
        custom: "fa-circle-o",
        create: "fa-plus",
    };
    var defaultMenuGroups = [
        {
            key: "create",
            title: "Create",
            icon: "fa-plus",
            items: [
                ["L1 Create CRM", "co_erp_tally.erp_service_top_create_crm_menu"],
                ["L2 Create Project", "co_erp_tally.erp_service_top_create_project_menu"],
                ["L3 Create Task", "co_erp_tally.erp_service_top_create_task_menu"],
                ["Task Wizard", "co_erp_tally.erp_service_top_task_wizard_menu"],
                ["L4 Create Cont. Regi (AMC)", "co_erp_tally.erp_service_top_create_cpt_register_menu"],
                ["L5 Create Cont. Order", "co_erp_tally.erp_service_top_create_cont_order_menu"],
                ["L6 Create Activity", "co_erp_tally.erp_service_top_create_activity_menu"],
                ["Create Invoice", "co_erp_tally.erp_service_top_create_invoice_menu"],
            ],
        },
        {
            key: "activity",
            title: "Activity",
            icon: "fa-calendar-check-o",
            items: [
                ["My Activity", "co_erp_tally.erp_service_workspace_activity_my_menu"],
                ["All Activity", "co_erp_tally.erp_service_workspace_activity_all_menu"],
                ["Task Activities", "co_erp_tally.erp_service_activity_menu"],
                ["Done Activity", "co_erp_tally.erp_service_workspace_activity_done_menu"],
                ["Activity Logs", "co_erp_tally.erp_service_activity_log_menu"],
                ["Generate Bulk Activities", "co_erp_tally.erp_service_bulk_activity_menu"],
            ],
        },
        {
            key: "task",
            title: "Task",
            icon: "fa-tasks",
            items: [
                ["Task List", "co_erp_tally.erp_service_tasks_menu"],
                ["Backlog - Correct Scope", "co_erp_tally.erp_service_backlog_correct_scope_menu"],
            ],
        },
        {
            key: "project",
            title: "Project",
            icon: "fa-folder-open-o",
            items: [
                ["Projects", "co_erp_tally.erp_service_workspace_projects_all_menu"],
                ["Project Overview", "co_erp_tally.erp_service_projects_menu"],
                ["Project Register", "co_erp_tally.erp_service_contracts_menu"],
                ["Active Projects", "co_erp_tally.erp_service_all_contracts_menu"],
                ["Closed Projects", "co_erp_tally.erp_service_active_contracts_menu"],
                ["Inactive Projects", "co_erp_tally.erp_service_inactive_contracts_menu"],
            ],
        },
        {
            key: "customer",
            title: "Customer",
            icon: "fa-user-o",
            items: [["Customers", "co_erp_tally.erp_service_customers_menu"]],
        },
        {
            key: "budget",
            title: "Budget",
            icon: "fa-calculator",
            items: [
                ["Forecast", "co_erp_tally.erp_service_forecast_menu"],
                ["Payment", "co_erp_tally.erp_service_payment_plan_menu"],
            ],
        },
        {
            key: "contract",
            title: "Contract",
            icon: "fa-file-text-o",
            items: [
                ["Create CPT", "co_erp_tally.erp_service_create_cpt_menu"],
                ["Generate CPT from Tasks", "co_erp_tally.erp_service_generate_cpt_menu"],
                ["CPT Register", "co_erp_tally.erp_service_cpt_register_menu"],
                ["CPT - Cont Order", "co_erp_tally.erp_service_cpt_cont_order_menu"],
                ["CPT Register - Group", "co_erp_tally.erp_service_cpt_group_register_menu"],
                ["CPT - Global Billing", "co_erp_tally.erp_service_cpt_global_billing_menu"],
                ["Billing Schedule", "co_erp_tally.erp_service_contract_register_open_menu"],
            ],
        },
        {
            key: "service",
            title: "Service / SPT",
            icon: "fa-briefcase",
            items: [
                ["SPT Register", "co_erp_tally.erp_service_spt_register_menu"],
                ["SPT Cont Order (Service)", "co_erp_tally.erp_service_spt_cont_order_menu"],
                ["SPT - Generate Services", "co_erp_tally.erp_service_spt_generate_menu"],
                ["SPT Forecast", "co_erp_tally.erp_service_spt_forecast_menu"],
            ],
        },
        {
            key: "monthly_tables",
            title: "Reports - Monthly Tables",
            icon: "fa-table",
            items: [
                ["L1 Monthly Master Table", "co_erp_tally.erp_invoicing_monthly_master_menu"],
                ["L2 Monthly Expenses Table", "co_erp_tally.erp_invoicing_monthly_expenses_menu"],
                ["L3 Monthly Allocations", "co_erp_tally.erp_invoicing_monthly_allocations_menu"],
            ],
        },
        {
            key: "reports",
            title: "Reports",
            icon: "fa-bar-chart",
            items: [
                ["Create Schedule Activity", "co_erp_tally.erp_service_create_vat_activity_menu"],
                ["VAT Returns", "co_erp_tally.erp_service_vat_returns_menu"],
                ["CT Filing", "co_erp_tally.erp_service_ct_filing_menu"],
                ["Schedule for AMC Billing", "co_erp_tally.erp_service_amc_schedule_menu"],
                ["Activities - Other Scopes", "co_erp_tally.erp_service_other_scopes_activities_menu"],
                ["CPT Summary", "co_erp_tally.erp_service_report_summary_menu"],
                ["Billing Schedule", "co_erp_tally.erp_service_report_billing_menu"],
                ["Renewal / Expiry Report", "co_erp_tally.erp_service_report_renewal_menu"],
                ["Activity Summary", "co_erp_tally.erp_service_report_activity_menu"],
            ],
        },
    ];
    var activeMenuGroups = defaultMenuGroups;
    var configLoaded = false;
    var configLoading = false;
    var THEME_MODE_KEY = "o_erp_services_ui_dark";

    function readStoredDarkMode() {
        try {
            return window.localStorage.getItem(THEME_MODE_KEY) === "1";
        } catch (error) {
            return false;
        }
    }

    function rememberDarkMode(isDark) {
        try {
            window.localStorage.setItem(THEME_MODE_KEY, isDark ? "1" : "0");
        } catch (error) {
            // ignore storage failures
        }
    }

    var activeUiTheme = {dark_mode: readStoredDarkMode()};
    var rightQuickXmlids = [
        "co_erp_tally.erp_service_all_activity_dashboard_menu",
        "co_erp_tally.erp_service_workspace_activity_my_menu",
        "co_erp_tally.erp_service_tasks_menu",
        "co_erp_tally.erp_service_cpt_register_menu",
        "co_erp_tally.erp_service_spt_register_menu",
        "co_erp_tally.erp_service_ui_configuration_menu",
    ];
    var topQuickItems = [
        {
            label: "L1- Create CRM",
            icon: "fa-bullseye",
            menuXmlid: "co_erp_tally.erp_service_top_create_crm_menu",
        },
        {
            label: "L2- Create Project",
            icon: "fa-folder-open-o",
            menuXmlid: "co_erp_tally.erp_service_top_create_project_menu",
        },
        {
            label: "L3- Create Task",
            icon: "fa-tasks",
            menuXmlid: "co_erp_tally.erp_service_top_create_task_menu",
        },
        {
            label: "L4- Create Cont. Regi (AMC)",
            icon: "fa-file-text-o",
            menuXmlid: "co_erp_tally.erp_service_top_create_cpt_register_menu",
        },
        {
            label: "L5- Create Cont. Order",
            icon: "fa-list-alt",
            menuXmlid: "co_erp_tally.erp_service_top_create_cont_order_menu",
        },
        {
            label: "L6- Create Activity",
            icon: "fa-calendar-plus-o",
            menuXmlid: "co_erp_tally.erp_service_top_create_activity_menu",
        },
    ];

    function getWebUiMode() {
        try {
            return require("web.session").app_web_ui_mode || "switchgear";
        } catch (error) {
            return "switchgear";
        }
    }

    function isTaxServicesSidebarMode() {
        return getWebUiMode() === "tax_services";
    }

    function shouldShowErpSidebar() {
        // Show the ERP sidebar whenever the ERP Services app is open.
        // Do not require global "Tax Services Dashboard" mode — users often stay
        // on Switchgear/default while working inside ERP Services.
        return isErpServicesActive();
    }

    function isErpServicesActive() {
        var hash = window.location.hash || "";
        if (hash.indexOf("model=ir.module.module") !== -1) {
            return false;
        }
        // DT-Log / VAT Regi live in cpabooks_navbar — never paint ERP Services chrome there
        if (
            hash.indexOf("model=document.transmission") !== -1 ||
            hash.indexOf("model=dt.vat.registration") !== -1 ||
            hash.indexOf("model=document.transmission.") !== -1
        ) {
            return false;
        }
        if (
            hash.indexOf("model=erp.service") !== -1 ||
            hash.indexOf("erp_service") !== -1
        ) {
            return true;
        }
        var brand = document.querySelector(".o_main_navbar .o_menu_brand");
        var brandText = brand ? (brand.textContent || "").trim() : "";
        if (!brandText) {
            return false;
        }
        // Only the real ERP Services app brand — NOT "CPAi ERP" / company titles with "ERP"
        if (brandText === ERP_APP_NAME || brandText.indexOf(ERP_APP_NAME) === 0) {
            return true;
        }
        if (brandText === "ERP") {
            return true;
        }
        return false;
    }

    function cloneDefaultMenuGroups() {
        return defaultMenuGroups.map(function (group) {
            return {
                key: group.key,
                title: group.title,
                icon: group.icon,
                items: group.items.map(function (item) {
                    return item.slice();
                }),
            };
        });
    }

    function isAppsLauncherVisible() {
        var launcher = document.querySelector(".o_apps, #oe_applications");
        return !!(launcher && launcher.offsetParent !== null);
    }

    function removeErpShell() {
        document.body.classList.remove("o_erp_services_dark_shell");
        document.body.classList.remove("o_erp_services_light_shell");
        document.body.classList.remove("o_erp_app_active");
        document.body.classList.remove("o_erp_show_main_menu");
        document.body.classList.remove("o_erp_nav_topbar");
        document.body.classList.remove("o_erp_nav_sidebar");
        document.body.classList.remove("o_erp_hide_topbar");
        document.body.classList.remove("o_erp_hide_sidebar");
        removeClassPrefix(document.body, "o_erp_header_theme_");
        removeClassPrefix(document.body, "o_erp_accent_theme_");
        var sidebar = document.getElementById(SIDEBAR_ID);
        var rightbar = document.getElementById(RIGHTBAR_ID);
        var topbar = document.getElementById(TOPBAR_ID);
        var themeToggle = document.getElementById(THEME_TOGGLE_ID);
        var chromeToggle = document.getElementById(CHROME_TOGGLE_ID);
        var topNav = document.getElementById(TOP_NAV_ID);
        if (sidebar) {
            sidebar.parentNode.removeChild(sidebar);
        }
        if (rightbar) {
            rightbar.parentNode.removeChild(rightbar);
        }
        if (topbar) {
            topbar.parentNode.removeChild(topbar);
        }
        if (themeToggle) {
            themeToggle.parentNode.removeChild(themeToggle);
        }
        if (chromeToggle) {
            chromeToggle.parentNode.removeChild(chromeToggle);
        }
        if (topNav) {
            topNav.parentNode.removeChild(topNav);
        }
    }

    function isInjectedErpChrome(node) {
        return !!(node && node.closest && node.closest(
            "#" + TOP_NAV_ID + ", #" + SIDEBAR_ID + ", #" + RIGHTBAR_ID + ", #" + TOPBAR_ID
        ));
    }

    function dismissOpenDialogs() {
        var $ = window.$ || window.jQuery;
        if ($) {
            $(".modal.show, .modal.in").modal("hide");
            $(".modal-backdrop").remove();
            $("body").removeClass("modal-open").css("padding-right", "");
        }
    }

    function findOriginalMenu(xmlid, label) {
        var selector = ".o_main_navbar [data-menu-xmlid='" + xmlid + "']";
        var candidates = document.querySelectorAll(selector);
        for (var i = 0; i < candidates.length; i++) {
            if (!isInjectedErpChrome(candidates[i])) {
                return candidates[i];
            }
        }
        var links = document.querySelectorAll(".o_main_navbar .o_menu_sections a, .o_main_navbar .dropdown-menu a");
        for (var j = 0; j < links.length; j++) {
            if (isInjectedErpChrome(links[j])) {
                continue;
            }
            if (links[j].textContent.trim() === label) {
                return links[j];
            }
        }
        return null;
    }

    function makeItem(item) {
        var label = item[0];
        var xmlid = item[1];
        var link = document.createElement("a");
        link.href = "#";
        link.className = "o_erp_sidebar_item";
        link.setAttribute("data-menu-xmlid", xmlid);
        link.setAttribute("data-menu-label", label);
        link.innerHTML = "<i class='fa fa-circle-o'></i><span></span>";
        link.querySelector("span").textContent = label;
        return link;
    }

    function escapeHtml(value) {
        return String(value || "").replace(/[&<>"']/g, function (char) {
            return {
                "&": "&amp;",
                "<": "&lt;",
                ">": "&gt;",
                '"': "&quot;",
                "'": "&#39;",
            }[char];
        });
    }

    function labelMatchesKeyword(label, keyword) {
        var tokens = (keyword || "").trim().split(/\s+/).filter(function (token) {
            return token.length >= 2;
        });
        if (!tokens.length) {
            return false;
        }
        var haystack = String(label || "").toLowerCase();
        return tokens.every(function (token) {
            return haystack.indexOf(token.toLowerCase()) !== -1;
        });
    }

    function plainSearchLabel(text) {
        return escapeHtml(String(text || "").replace(/<[^>]+>/g, ""));
    }

    function openGlobalSearchResult(result) {
        if (!result || !result.model || !result.res_id) {
            return;
        }
        ajax.jsonRpc("/erp_services/global_search/open", "call", {
            model: result.model,
            res_id: result.res_id,
        }).then(function (payload) {
            if (payload && payload.url) {
                window.location.assign(payload.url);
                return;
            }
            window.location.hash = [
                "id=" + result.res_id,
                "model=" + encodeURIComponent(result.model),
                "view_type=form",
            ].join("&");
        });
    }

    var GLOBAL_SEARCH_TYPE_ORDER = [
        "L1-CRM",
        "L2-Project",
        "L3-Task",
        "L4-CPT Cont. Regi (AMC)",
        "L5-CPT Cont. Order",
        "L6-Activity",
        "Invoice",
    ];

    function bindGlobalSearch(quickbar) {
        var wrap = quickbar.querySelector(".o_erp_global_search");
        if (!wrap || wrap.getAttribute("data-bound") === "1") {
            return;
        }
        wrap.setAttribute("data-bound", "1");
        var input = wrap.querySelector(".o_erp_global_search_input");
        var dropdown = wrap.querySelector(".o_erp_global_search_dropdown");
        var timer = null;
        var lastQuery = "";

        function hideDropdown() {
            dropdown.innerHTML = "";
            dropdown.classList.remove("o_erp_global_search_open");
        }

        function renderResults(results, keyword) {
            var query = (keyword || input.value || "").trim();
            var filtered = (results || []).filter(function (row) {
                return labelMatchesKeyword(row.label, query);
            });
            if (!filtered.length) {
                dropdown.innerHTML = "<li class='o_erp_global_search_empty'>No matches for <strong>" +
                    escapeHtml(query) + "</strong></li>";
                dropdown.classList.add("o_erp_global_search_open");
                return;
            }
            var grouped = {};
            filtered.forEach(function (row) {
                var type = row.type || "";
                if (!grouped[type]) {
                    grouped[type] = [];
                }
                grouped[type].push(row);
            });
            var parts = [];
            function appendGroup(type) {
                var rows = grouped[type];
                if (!rows || !rows.length) {
                    return;
                }
                parts.push("<li class='o_erp_global_search_group'>" + escapeHtml(type) + "</li>");
                rows.forEach(function (row) {
                    parts.push(
                        "<li><button type='button' class='o_erp_global_search_hit' data-model='" + escapeHtml(row.model) +
                        "' data-res-id='" + escapeHtml(String(row.res_id)) + "'>" +
                        "<span class='o_erp_global_search_label'>" + plainSearchLabel(row.label) + "</span></button></li>"
                    );
                });
            }
            GLOBAL_SEARCH_TYPE_ORDER.forEach(appendGroup);
            Object.keys(grouped).forEach(function (type) {
                if (GLOBAL_SEARCH_TYPE_ORDER.indexOf(type) === -1) {
                    appendGroup(type);
                }
            });
            dropdown.innerHTML = parts.join("");
            dropdown.classList.add("o_erp_global_search_open");
        }

        function runSearch() {
            var keyword = (input.value || "").trim();
            if (keyword.length < 2) {
                hideDropdown();
                return;
            }
            if (keyword === lastQuery && dropdown.classList.contains("o_erp_global_search_open")) {
                return;
            }
            lastQuery = keyword;
            ajax.jsonRpc("/erp_services/global_search", "call", {keyword: keyword, limit: 20}).then(function (payload) {
                if ((input.value || "").trim() !== keyword) {
                    return;
                }
                renderResults((payload && payload.results) || [], keyword);
            });
        }

        wrap.addEventListener("click", function (event) {
            event.stopPropagation();
        });

        input.addEventListener("input", function () {
            window.clearTimeout(timer);
            timer = window.setTimeout(runSearch, 280);
        });
        input.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                event.preventDefault();
                var first = dropdown.querySelector(".o_erp_global_search_hit");
                if (first) {
                    openGlobalSearchResult({
                        model: first.getAttribute("data-model"),
                        res_id: parseInt(first.getAttribute("data-res-id"), 10),
                    });
                    hideDropdown();
                } else {
                    runSearch();
                }
            } else if (event.key === "Escape") {
                hideDropdown();
            }
        });
        dropdown.addEventListener("click", function (event) {
            var hit = event.target.closest(".o_erp_global_search_hit");
            if (!hit) {
                return;
            }
            event.preventDefault();
            openGlobalSearchResult({
                model: hit.getAttribute("data-model"),
                res_id: parseInt(hit.getAttribute("data-res-id"), 10),
            });
            hideDropdown();
        });
        document.addEventListener("click", function (event) {
            if (!wrap.contains(event.target)) {
                hideDropdown();
            }
        });
    }

    function renderTopCreateDropdown() {
        var menuItems = topQuickItems.map(function (item) {
            return (
                "<a href='#' class='dropdown-item o_erp_top_create_item' data-menu-xmlid='" + escapeHtml(item.menuXmlid) +
                "' data-menu-label='" + escapeHtml(item.label) + "'>" +
                "<i class='fa " + escapeHtml(item.icon) + " mr-1'></i>" + escapeHtml(item.label) +
                "</a>"
            );
        }).join("");
        return (
            "<div class='btn-group o_erp_top_create_dropdown' role='group'>" +
            "<button type='button' class='btn o_erp_top_create_btn o_erp_top_create_toggle dropdown-toggle' " +
            "data-toggle='dropdown' aria-haspopup='true' aria-expanded='false'>" +
            "<i class='fa fa-plus'></i><span>Create</span></button>" +
            "<div class='dropdown-menu dropdown-menu-left o_erp_top_create_menu'>" + menuItems + "</div>" +
            "</div>"
        );
    }

    function buildSidebar() {
        var old = document.getElementById(SIDEBAR_ID);
        if (old) {
            return old;
        }
        var sidebar = document.createElement("aside");
        sidebar.id = SIDEBAR_ID;
        sidebar.className = "o_erp_services_sidebar";
        var html = [
            "<div class='o_erp_sidebar_header'>",
            "<div class='o_erp_sidebar_logo'><i class='fa fa-th-large'></i></div>",
            "<strong>" + escapeHtml(ERP_APP_NAME) + "</strong>",
            "<button type='button' class='o_erp_sidebar_main_menu_btn' title='Main Menu'>",
            "<i class='fa fa-th'></i><span>Main Menu</span>",
            "</button>",
            "<button type='button' class='o_erp_sidebar_fold_btn' title='Hide / show the menu'><i class='fa fa-angle-double-left'></i></button>",
            "</div>",
        ];
        activeMenuGroups.forEach(function (group, index) {
            html.push("<details class='o_erp_sidebar_group'" + (index !== 1 ? " open='open'" : "") + ">");
            html.push("<summary><span><i class='fa " + escapeHtml(group.icon) + "'></i></span><strong>" + escapeHtml(group.title) + "</strong><i class='fa fa-angle-down o_erp_group_arrow'></i></summary>");
            html.push("<nav class='o_erp_sidebar_group_items'>");
            group.items.forEach(function (item) {
                html.push(
                    "<a href='#' class='o_erp_sidebar_item' data-menu-xmlid='" + escapeHtml(item[1]) + "' data-menu-label='" + escapeHtml(item[0]) + "'>" +
                    "<i class='fa fa-circle-o'></i><span>" + escapeHtml(item[0]) + "</span></a>"
                );
            });
            html.push("</nav></details>");
        });
        sidebar.innerHTML = html.join("");

        // Drawer: the fold button slides the menu in / out; remembered per browser.
        try {
            document.body.classList.toggle("o_erp_sidebar_folded", window.localStorage.getItem("o_erp_sidebar_folded") === "1");
        } catch (e) { /* storage blocked */ }
        sidebar.addEventListener("click", function (event) {
            var foldBtn = event.target.closest(".o_erp_sidebar_fold_btn");
            if (foldBtn) {
                event.preventDefault();
                var folded = document.body.classList.toggle("o_erp_sidebar_folded");
                try { window.localStorage.setItem("o_erp_sidebar_folded", folded ? "1" : "0"); } catch (e) { /* storage blocked */ }
                window.dispatchEvent(new Event("resize"));
                return;
            }
            if (document.body.classList.contains("o_erp_sidebar_folded")) {
                // a click on the folded strip opens the drawer again
                document.body.classList.remove("o_erp_sidebar_folded");
                try { window.localStorage.setItem("o_erp_sidebar_folded", "0"); } catch (e) { /* storage blocked */ }
                window.dispatchEvent(new Event("resize"));
                event.preventDefault();
                return;
            }
            var mainMenuBtn = event.target.closest(".o_erp_sidebar_main_menu_btn");
            if (mainMenuBtn) {
                event.preventDefault();
                document.body.classList.toggle("o_erp_show_main_menu");
                var toggle = document.querySelector(".o_menu_toggle, .o_main_navbar .dropdown-toggle");
                if (toggle) {
                    toggle.click();
                }
                return;
            }
            var link = event.target.closest(".o_erp_sidebar_item");
            if (!link) {
                return;
            }
            event.preventDefault();
            dismissOpenDialogs();
            var original = findOriginalMenu(link.getAttribute("data-menu-xmlid"), link.getAttribute("data-menu-label"));
            if (original) {
                original.click();
                setActiveItem(link.getAttribute("data-menu-xmlid"));
            }
        });

        document.body.insertBefore(sidebar, document.body.firstChild);
        return sidebar;
    }

    function getFlatMenuItems() {
        var items = [];
        activeMenuGroups.forEach(function (group) {
            group.items.forEach(function (item) {
                items.push({
                    label: item[0],
                    xmlid: item[1],
                    icon: group.icon || ICONS.custom,
                });
            });
        });
        return items;
    }

    function clickMenuItem(xmlid, label) {
        dismissOpenDialogs();
        var original = findOriginalMenu(xmlid, label);
        if (original) {
            original.click();
            setActiveItem(xmlid);
            return true;
        }
        return false;
    }

    function buildRightbar() {
        // Closed with the X: stays hidden until the page is reloaded (in memory only).
        if (window.__erpRightbarClosed) {
            return null;
        }
        var old = document.getElementById(RIGHTBAR_ID);
        if (old) {
            return old;
        }
        var flatItems = getFlatMenuItems();
        var rightItems = rightQuickXmlids.map(function (xmlid) {
            for (var i = 0; i < flatItems.length; i++) {
                if (flatItems[i].xmlid === xmlid) {
                    return flatItems[i];
                }
            }
            return null;
        }).filter(Boolean);
        if (!rightItems.length) {
            return null;
        }
        var rightbar = document.createElement("aside");
        rightbar.id = RIGHTBAR_ID;
        rightbar.className = "o_erp_services_rightbar";
        rightbar.innerHTML = "<button type='button' class='o_erp_rightbar_close' title='Hide (comes back after reload)' aria-label='Hide'>&times;</button>" + rightItems.map(function (item) {
            return "<a href='#' class='o_erp_rightbar_item' title='" + escapeHtml(item.label) + "' data-menu-xmlid='" + escapeHtml(item.xmlid) + "' data-menu-label='" + escapeHtml(item.label) + "'>" +
                "<i class='fa " + escapeHtml(item.icon) + "'></i><span>" + escapeHtml(item.label) + "</span></a>";
        }).join("");
        rightbar.addEventListener("click", function (event) {
            if (event.target.closest(".o_erp_rightbar_close")) {
                event.preventDefault();
                window.__erpRightbarClosed = true;
                if (rightbar.parentNode) {
                    rightbar.parentNode.removeChild(rightbar);
                }
                return;
            }
            var link = event.target.closest(".o_erp_rightbar_item");
            if (!link) {
                return;
            }
            event.preventDefault();
            clickMenuItem(link.getAttribute("data-menu-xmlid"), link.getAttribute("data-menu-label"));
        });
        document.body.appendChild(rightbar);
        return rightbar;
    }

    function buildTopQuickbar() {
        return null;
        var old = document.getElementById(TOPBAR_ID);
        if (old) {
            if (!old.querySelector(".o_erp_global_search") || !old.querySelector(".o_erp_top_create_dropdown")) {
                old.parentNode.removeChild(old);
                old = null;
            } else {
                bindGlobalSearch(old);
                return old;
            }
        }
        var navbar = document.querySelector(".o_main_navbar");
        var menuSections = document.querySelector(".o_main_navbar .o_menu_sections");
        if (!navbar || !menuSections) {
            return null;
        }
        if (!topQuickItems.length) {
            return null;
        }
        var quickbar = document.createElement("div");
        quickbar.id = TOPBAR_ID;
        quickbar.className = "o_erp_top_quickbar o_erp_top_quickbar_create";
        quickbar.innerHTML = renderTopCreateDropdown() +
            "<div class='o_erp_global_search' title='Global search'>" +
            "<i class='fa fa-search o_erp_global_search_icon' aria-hidden='true'></i>" +
            "<input type='search' class='o_erp_global_search_input' placeholder='Global search: L1 CRM, L2 Cont. Regi, L3 Cont. Order…' autocomplete='off' aria-label='Global search'/>" +
            "<ul class='o_erp_global_search_dropdown'></ul>" +
            "</div>";
        quickbar.addEventListener("click", function (event) {
            var link = event.target.closest(".o_erp_top_create_item");
            if (!link) {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            clickMenuItem(link.getAttribute("data-menu-xmlid"), link.getAttribute("data-menu-label"));
        });
        bindGlobalSearch(quickbar);
        if (menuSections.nextSibling) {
            menuSections.parentNode.insertBefore(quickbar, menuSections.nextSibling);
        } else {
            menuSections.parentNode.appendChild(quickbar);
        }
        return quickbar;
    }

    function isVatReturnsViewActive() {
        var controlPanel = document.querySelector(".o_control_panel");
        if (!controlPanel) {
            return false;
        }
        var titleText = controlPanel.textContent || "";
        return titleText.indexOf("VAT Returns") !== -1;
    }

    function syncVatCreateButton() {
        var oldButton = document.getElementById(VAT_CREATE_BUTTON_ID);
        if (!isErpServicesActive() || !isVatReturnsViewActive()) {
            if (oldButton) {
                oldButton.parentNode.removeChild(oldButton);
            }
            return;
        }
        if (oldButton) {
            return;
        }
        var controlPanel = document.querySelector(".o_control_panel");
        var target = controlPanel && (
            controlPanel.querySelector(".o_cp_left") ||
            controlPanel.querySelector(".breadcrumb") ||
            controlPanel
        );
        if (!target) {
            return;
        }
        var button = document.createElement("button");
        button.id = VAT_CREATE_BUTTON_ID;
        button.type = "button";
        button.className = "btn btn-primary o_erp_vat_create_activity_button";
        button.innerHTML = "<i class='fa fa-plus'></i><span>Create Schedule Activity</span>";
        button.addEventListener("click", function (event) {
            event.preventDefault();
            clickMenuItem("co_erp_tally.erp_service_create_vat_activity_menu", "Create Schedule Activity");
        });
        target.appendChild(button);
    }

    function rebuildSidebar() {
        var old = document.getElementById(SIDEBAR_ID);
        if (old) {
            old.parentNode.removeChild(old);
        }
        var oldRightbar = document.getElementById(RIGHTBAR_ID);
        if (oldRightbar) {
            oldRightbar.parentNode.removeChild(oldRightbar);
        }
        var oldTopbar = document.getElementById(TOPBAR_ID);
        if (oldTopbar) {
            oldTopbar.parentNode.removeChild(oldTopbar);
        }
        var oldTopNav = document.getElementById(TOP_NAV_ID);
        if (oldTopNav) {
            oldTopNav.parentNode.removeChild(oldTopNav);
        }
        if (isErpServicesActive()) {
            buildSidebar();
            buildRightbar();
            applyChromeVisibility();
        }
    }

    function applyServerConfig(config) {
        activeUiTheme = (config && config.theme) || {};
        if (!config || !config.groups || !config.groups.length) {
            activeMenuGroups = cloneDefaultMenuGroups();
            configLoaded = true;
            rebuildSidebar();
            applyUiConfiguration();
            return;
        }
        activeMenuGroups = config.groups.map(function (group) {
            return {
                key: group.key || "custom",
                title: group.label || "Custom",
                icon: ICONS[group.key] || ICONS.custom,
                items: (group.items || []).map(function (item) {
                    return [item.label, item.xmlid];
                }).filter(function (item) {
                    return item[1];
                }),
            };
        }).filter(function (group) {
            return group.items.length;
        });
        var hasMonthly = activeMenuGroups.some(function (group) {
            return group.key === "monthly_tables" && group.items && group.items.length;
        });
        if (!hasMonthly) {
            var monthlyDefault = cloneDefaultMenuGroups().filter(function (group) {
                return group.key === "monthly_tables";
            })[0];
            if (monthlyDefault) {
                var serviceIdx = -1;
                activeMenuGroups.forEach(function (group, idx) {
                    if (group.key === "service") {
                        serviceIdx = idx;
                    }
                });
                if (serviceIdx >= 0) {
                    activeMenuGroups.splice(serviceIdx + 1, 0, monthlyDefault);
                } else {
                    activeMenuGroups.push(monthlyDefault);
                }
            }
        }
        if (!activeMenuGroups.length) {
            activeMenuGroups = cloneDefaultMenuGroups();
        }
        if (config.can_configure && config.configure_xmlid) {
            var hasConfigLink = false;
            activeMenuGroups.forEach(function (group) {
                group.items.forEach(function (item) {
                    if (item[1] === config.configure_xmlid) {
                        hasConfigLink = true;
                    }
                });
            });
            if (!hasConfigLink) {
                activeMenuGroups.push({
                    key: "configuration",
                    title: "Settings",
                    icon: ICONS.configuration,
                    items: [[config.configure_label || "UI Configuration", config.configure_xmlid]],
                });
            }
        }
        configLoaded = true;
                rebuildSidebar();
                applyUiConfiguration();
    }

    function removeClassPrefix(element, prefix) {
        Array.prototype.slice.call(element.classList).forEach(function (className) {
            if (className.indexOf(prefix) === 0) {
                element.classList.remove(className);
            }
        });
    }

    function getCurrentModel() {
        var hash = window.location.hash || "";
        var match = hash.match(/(?:^|&)model=([^&]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    function getCurrentViewType() {
        var hash = window.location.hash || "";
        var match = hash.match(/(?:^|&)view_type=([^&]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    function findCurrentTableSetting() {
        var model = getCurrentModel();
        var settings = activeUiTheme.table_settings || [];
        for (var i = 0; i < settings.length; i++) {
            if (settings[i].model_name === model) {
                return settings[i];
            }
        }
        return null;
    }

    function applyUiConfiguration() {
        var body = document.body;
        if (!body) {
            return;
        }
        removeClassPrefix(body, "o_erp_header_theme_");
        removeClassPrefix(body, "o_erp_accent_theme_");
        var isDark = activeUiTheme.dark_mode === true;
        rememberDarkMode(isDark);
        body.classList.toggle("o_erp_services_light_shell", !isDark);
        body.classList.add("o_erp_header_theme_" + (activeUiTheme.header_theme || "purple"));
        body.classList.add("o_erp_accent_theme_" + (activeUiTheme.accent_theme || "purple"));
        fillFormThemeToggles();
        syncThemeToggleActive();
        applyChromeVisibility();

        removeClassPrefix(body, "o_erp_table_theme_");
        body.classList.remove("o_erp_table_wrap", "o_erp_table_nowrap", "o_erp_table_hide_actions");
        var setting = findCurrentTableSetting();
        var oldHeader = document.querySelector(".o_erp_table_config_header");
        var isFormView = getCurrentViewType() === "form" ||
            !!document.querySelector(".o_action_manager .o_form_view");
        if (!setting || isFormView) {
            if (oldHeader) {
                oldHeader.parentNode.removeChild(oldHeader);
            }
            if (!setting) {
                return;
            }
            // Keep wrap/theme classes off forms; only list/tree use table chrome.
            return;
        }
        body.classList.add("o_erp_table_theme_" + (setting.header_theme || "default"));
        body.classList.add(setting.text_wrap === "nowrap" ? "o_erp_table_nowrap" : "o_erp_table_wrap");
        body.classList.toggle("o_erp_table_hide_actions", setting.show_action_column === false);
        if (setting.header_text) {
            var headerKey = [setting.model_name, setting.header_text, setting.header_theme].join("|");
            if (oldHeader && oldHeader.getAttribute("data-erp-header-key") === headerKey) {
                return;
            }
            if (oldHeader) {
                oldHeader.parentNode.removeChild(oldHeader);
            }
            var target = document.querySelector(".o_action_manager .o_content") || document.querySelector(".o_action_manager");
            if (target) {
                var header = document.createElement("div");
                header.className = "o_erp_table_config_header";
                header.setAttribute("data-erp-header-key", headerKey);
                header.textContent = setting.header_text;
                target.insertBefore(header, target.firstChild);
            }
        } else if (oldHeader) {
            oldHeader.parentNode.removeChild(oldHeader);
        }
    }

    function syncThemeToggleActive() {
        var dark = activeUiTheme.dark_mode === true;
        Array.prototype.forEach.call(document.querySelectorAll(".o_erp_theme_btn"), function (btn) {
            var isDarkBtn = btn.getAttribute("data-theme") === "dark";
            btn.classList.toggle("active", dark ? isDarkBtn : !isDarkBtn);
        });
    }

    function fillFormThemeToggles() {
        Array.prototype.forEach.call(document.querySelectorAll(".o_cpabooks_form_theme_toggle, .o_cpabooks_budget_theme_toggle"), function (wrap) {
            wrap.style.display = "none";
        });
        syncThemeToggleActive();
        var dark = activeUiTheme.dark_mode === true;
        Array.prototype.forEach.call(document.querySelectorAll(".cpa_mis_budget_form, .o_form_view.cpa_mis_budget_form"), function (el) {
            el.classList.toggle("cpa_budget_dark", dark);
            el.classList.toggle("cpa_budget_default", !dark);
        });
    }

    function setThemeMode(darkMode) {
        activeUiTheme.dark_mode = !!darkMode;
        applyUiConfiguration();
        syncThemeToggleActive();
        ajax.jsonRpc("/erp_services/ui/set_theme", "call", {dark_mode: !!darkMode}).then(function () {
            // keep local state; server is source of truth on next reload
        }, function () {
            // ignore save errors; UI already toggled
        });
    }

    function buildThemeToggle() {
        var old = document.getElementById(THEME_TOGGLE_ID);
        if (old) {
            syncThemeToggleActive();
            return old;
        }
        var navbar = document.querySelector(".o_main_navbar");
        if (!navbar) {
            return null;
        }
        var wrap = document.createElement("div");
        wrap.id = THEME_TOGGLE_ID;
        wrap.className = "o_erp_theme_toggle";
        wrap.setAttribute("role", "group");
        wrap.setAttribute("aria-label", "ERP theme");
        wrap.innerHTML =
            "<button type='button' class='btn o_erp_theme_btn' data-theme='default'>Default</button>" +
            "<button type='button' class='btn o_erp_theme_btn' data-theme='dark'>Dark</button>";
        wrap.addEventListener("click", function (event) {
            var btn = event.target.closest(".o_erp_theme_btn");
            if (!btn) {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            setThemeMode(btn.getAttribute("data-theme") === "dark");
        });
        // Top-left of navbar (after Apps / menu toggle), as marked in UI.
        var menuToggle = navbar.querySelector(".o_menu_toggle");
        var brand = navbar.querySelector(".o_menu_brand, .o_main_navbar > a");
        var insertBefore = null;
        if (menuToggle && menuToggle.nextSibling) {
            insertBefore = menuToggle.nextSibling;
        } else if (brand) {
            insertBefore = brand;
        }
        if (insertBefore) {
            navbar.insertBefore(wrap, insertBefore);
        } else {
            navbar.insertBefore(wrap, navbar.firstChild);
        }
        syncThemeToggleActive();
        return wrap;
    }

    function getNavLayout() {
        return "sidebar";
    }

    function setNavLayout(layout) {
        layout = "sidebar";
        try {
            window.localStorage.setItem(NAV_LAYOUT_KEY, layout);
        } catch (error) {
            // ignore quota / private mode
        }
        applyChromeVisibility();
    }

    function renderTopNavMenusHtml() {
        var html = [
            "<button type='button' class='btn o_erp_top_nav_main_menu' title='Main Menu'>",
            "<i class='fa fa-th'></i><span>Main Menu</span></button>",
        ];
        activeMenuGroups.forEach(function (group) {
            html.push("<div class='dropdown o_erp_top_nav_group'>");
            html.push("<a href='#' class='dropdown-toggle o_erp_top_nav_toggle' data-toggle='dropdown' role='button' aria-haspopup='true' aria-expanded='false'>");
            html.push("<i class='fa " + escapeHtml(group.icon) + "'></i><span>" + escapeHtml(group.title) + "</span>");
            html.push("</a>");
            html.push("<div class='dropdown-menu o_erp_top_nav_dropdown'>");
            group.items.forEach(function (item) {
                html.push(
                    "<a href='#' class='dropdown-item o_erp_top_nav_item' data-menu-xmlid='" +
                    escapeHtml(item[1]) + "' data-menu-label='" + escapeHtml(item[0]) + "'>" +
                    "<i class='fa fa-circle-o'></i><span>" + escapeHtml(item[0]) + "</span></a>"
                );
            });
            html.push("</div></div>");
        });
        return html.join("");
    }

    function bindTopNavMenus(wrap) {
        if (!wrap || wrap.getAttribute("data-erp-bound") === "1") {
            return;
        }
        wrap.setAttribute("data-erp-bound", "1");
        wrap.addEventListener("click", function (event) {
            var mainMenuBtn = event.target.closest(".o_erp_top_nav_main_menu");
            if (mainMenuBtn) {
                event.preventDefault();
                document.body.classList.toggle("o_erp_show_main_menu");
                var toggle = document.querySelector(".o_main_navbar .o_menu_toggle") ||
                    document.querySelector(".o_main_navbar .o_menu_sections .dropdown-toggle");
                if (toggle) {
                    toggle.click();
                }
                return;
            }
            var link = event.target.closest(".o_erp_top_nav_item");
            if (!link) {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            clickMenuItem(link.getAttribute("data-menu-xmlid"), link.getAttribute("data-menu-label"));
            var group = link.closest(".o_erp_top_nav_group");
            if (group) {
                group.classList.remove("show");
                var menu = group.querySelector(".dropdown-menu");
                if (menu) {
                    menu.classList.remove("show");
                }
                var dropToggle = group.querySelector("[data-toggle='dropdown']");
                if (dropToggle) {
                    dropToggle.setAttribute("aria-expanded", "false");
                }
            }
        });
    }

    function buildTopNavMenus() {
        return null;
        var navbar = document.querySelector(".o_main_navbar");
        if (!navbar) {
            return null;
        }
        var wrap = document.getElementById(TOP_NAV_ID);
        if (!wrap) {
            wrap = document.createElement("nav");
            wrap.id = TOP_NAV_ID;
            wrap.className = "o_erp_top_nav_menus";
            wrap.setAttribute("aria-label", "ERP menus");
            var chrome = document.getElementById(CHROME_TOGGLE_ID);
            var quickbar = document.getElementById(TOPBAR_ID);
            if (quickbar && quickbar.parentNode) {
                quickbar.parentNode.insertBefore(wrap, quickbar);
            } else if (chrome && chrome.parentNode) {
                chrome.parentNode.insertBefore(wrap, chrome.nextSibling);
            } else {
                navbar.appendChild(wrap);
            }
        }
        var sig = activeMenuGroups.map(function (group) {
            return group.title + ":" + group.items.length;
        }).join("|");
        if (wrap.getAttribute("data-erp-sig") === sig && wrap.children.length) {
            return wrap;
        }
        wrap.setAttribute("data-erp-sig", sig);
        wrap.innerHTML = renderTopNavMenusHtml();
        wrap.removeAttribute("data-erp-bound");
        bindTopNavMenus(wrap);
        return wrap;
    }

    function applyChromeVisibility() {
        var body = document.body;
        if (!body) {
            return;
        }
        var layout = getNavLayout();
        body.classList.toggle("o_erp_nav_topbar", layout === "topbar");
        body.classList.toggle("o_erp_nav_sidebar", layout !== "topbar");
        body.classList.remove("o_erp_hide_topbar");
        body.classList.remove("o_erp_hide_sidebar");
        var topNav = document.getElementById(TOP_NAV_ID);
        if (topNav && topNav.parentNode) {
            topNav.parentNode.removeChild(topNav);
        }
        var chrome = document.getElementById(CHROME_TOGGLE_ID);
        if (chrome && chrome.parentNode) {
            chrome.parentNode.removeChild(chrome);
        }
        var quickbar = document.getElementById(TOPBAR_ID);
        if (quickbar && quickbar.parentNode) {
            quickbar.parentNode.removeChild(quickbar);
        }
        syncChromeToggleActive();
    }

    function syncChromeToggleActive() {
        var wrap = document.getElementById(CHROME_TOGGLE_ID);
        if (!wrap) {
            return;
        }
        var layout = getNavLayout();
        Array.prototype.forEach.call(wrap.querySelectorAll(".o_erp_chrome_btn"), function (btn) {
            var on = btn.getAttribute("data-chrome") === layout;
            btn.classList.toggle("active", on);
            btn.setAttribute("aria-pressed", on ? "true" : "false");
        });
    }

    function buildChromeToggle() {
        return null;
        var old = document.getElementById(CHROME_TOGGLE_ID);
        if (old) {
            applyChromeVisibility();
            return old;
        }
        var navbar = document.querySelector(".o_main_navbar");
        var themeToggle = document.getElementById(THEME_TOGGLE_ID);
        if (!navbar) {
            return null;
        }
        var wrap = document.createElement("div");
        wrap.id = CHROME_TOGGLE_ID;
        wrap.className = "o_erp_chrome_toggle";
        wrap.setAttribute("role", "group");
        wrap.setAttribute("aria-label", "Topbar or sidebar menus");
        wrap.innerHTML =
            "<button type='button' class='btn o_erp_chrome_btn' data-chrome='topbar' title='Move left menus into the top bar'>Topbar</button>" +
            "<button type='button' class='btn o_erp_chrome_btn' data-chrome='sidebar' title='Move menus back to the left sidebar'>Sidebar</button>";
        wrap.addEventListener("click", function (event) {
            var btn = event.target.closest(".o_erp_chrome_btn");
            if (!btn) {
                return;
            }
            event.preventDefault();
            event.stopPropagation();
            setNavLayout(btn.getAttribute("data-chrome"));
        });
        if (themeToggle && themeToggle.parentNode) {
            themeToggle.parentNode.insertBefore(wrap, themeToggle.nextSibling);
        } else {
            navbar.appendChild(wrap);
        }
        applyChromeVisibility();
        return wrap;
    }

    function loadServerConfig() {
        if (configLoaded || configLoading) {
            return;
        }
        configLoading = true;
        ajax.jsonRpc("/erp_services/sidebar/menu_config", "call", {}).then(function (config) {
            configLoading = false;
            applyServerConfig(config);
        }, function () {
            configLoading = false;
        });
    }

    function setActiveItem(xmlid) {
        Array.prototype.forEach.call(
            document.querySelectorAll(".o_erp_sidebar_item, .o_erp_top_nav_item"),
            function (item) {
                item.classList.toggle("active", item.getAttribute("data-menu-xmlid") === xmlid);
            }
        );
    }

    function syncSidebar() {
        if (isAppsLauncherVisible()) {
            document.body.classList.add("o_erp_apps_launcher_open");
            removeErpShell();
            return;
        }
        document.body.classList.remove("o_erp_apps_launcher_open");
        if (!shouldShowErpSidebar()) {
            document.body.classList.remove("o_erp_show_main_menu");
            removeErpShell();
            return;
        }
        if (isErpServicesActive()) {
            try {
                buildSidebar();
                buildRightbar();
                buildThemeToggle();
                fillFormThemeToggles();
                document.body.classList.add("o_erp_services_dark_shell");
                document.body.classList.add("o_erp_app_active");
                loadServerConfig();
                applyUiConfiguration();
                syncVatCreateButton();
            } catch (error) {
                window.console && window.console.error && window.console.error("ERP Services sidebar failed", error);
            }
        } else {
            removeErpShell();
        }
    }

    function scheduleInitialSync() {
        syncSidebar();
        window.setTimeout(syncSidebar, 300);
        window.setTimeout(syncSidebar, 1200);
    }

    function scheduleShellSync(delay) {
        window.clearTimeout(scheduleShellSync._timer);
        scheduleShellSync._timer = window.setTimeout(function () {
            if (!isErpServicesActive()) {
                document.body.classList.remove("o_erp_show_main_menu");
                removeErpShell();
                return;
            }
            syncSidebar();
            applyUiConfiguration();
            syncVatCreateButton();
        }, typeof delay === "number" ? delay : 80);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", scheduleInitialSync);
    } else {
        scheduleInitialSync();
    }
    document.addEventListener("click", function (event) {
        if (event.target.closest(".o_menu_toggle, #oe_main_menu_navbar .dropdown-toggle, #oe_applications .dropdown-toggle, .o_app, .o_menuitem, .o_menu_brand")) {
            scheduleShellSync(0);
            scheduleShellSync(150);
        }
    }, true);
    // Brand / app switches update inside .o_main_navbar — must re-sync or ERP chrome
    // (Topbar menus, theme toggles) leaks onto Accounting and overlaps Dashboard.
    window.addEventListener("hashchange", function () {
        scheduleShellSync(0);
        scheduleShellSync(200);
    });
    var observerBusy = false;
    var observer = new MutationObserver(function (mutations) {
        if (observerBusy) {
            return;
        }
        var relevant = false;
        var brandChanged = false;
        if (
            document.querySelector(".o_erp_table_config_header") &&
            document.querySelector(".o_action_manager .o_form_view")
        ) {
            relevant = true;
        }
        for (var i = 0; i < mutations.length; i++) {
            if (relevant) {
                break;
            }
            var target = mutations[i].target;
            if (!target || !target.closest) {
                relevant = true;
                break;
            }
            if (target.closest(".o_menu_brand") || (target.classList && target.classList.contains("o_menu_brand"))) {
                brandChanged = true;
                relevant = true;
                break;
            }
            if (target.closest(
                "#o_erp_top_nav_menus, #o_erp_services_sidebar, #o_erp_services_rightbar, " +
                "#o_erp_services_top_quickbar, #o_erp_chrome_toggle, #o_erp_theme_toggle, " +
                ".dropdown-menu, .modal, " +
                ".cpa_col_resize, .cpa_budget_tree, .cpa_mis_budget_form, .o_form_view, " +
                ".o_list_view, .o_content, .o_field_widget, .select2-container, .select2-drop"
            )) {
                continue;
            }
            // Ignore routine systray/clock ticks inside navbar, but allow section swaps.
            if (target.closest(".o_main_navbar")) {
                if (target.closest(".o_menu_sections, .o_menu_systray, .o_menu_toggle")) {
                    relevant = true;
                    break;
                }
                continue;
            }
            relevant = true;
            break;
        }
        if (!relevant) {
            return;
        }
        window.clearTimeout(observer._erpTimer);
        observer._erpTimer = window.setTimeout(function () {
            observerBusy = true;
            try {
                if (!isErpServicesActive()) {
                    document.body.classList.remove("o_erp_show_main_menu");
                    removeErpShell();
                    return;
                }
                syncSidebar();
                applyUiConfiguration();
                syncVatCreateButton();
            } finally {
                observerBusy = false;
            }
        }, brandChanged ? 50 : 200);
    });
    observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true });
});

odoo.define("co_erp_tally.erp_services.stay_on_reload", function (require) {
    "use strict";

    var session = require("web.session");
    var WebClient = require("web.WebClient");
    var PLACE_KEY = "cpabooks_last_web_hash";
    var SESSION_KEY = "cpabooks_last_web_session";

    function hashHasPlace(hash) {
        hash = hash || "";
        if (!hash || hash === "#" || hash.indexOf("home=1") !== -1) {
            return false;
        }
        return hash.indexOf("action=") !== -1 || hash.indexOf("model=") !== -1 || hash.indexOf("id=") !== -1 || hash.indexOf("menu_id=") !== -1 || hash.indexOf("view_type=") !== -1;
    }

    function rememberPlace() {
        var hash = window.location.hash || "";
        if (!hashHasPlace(hash)) {
            return;
        }
        try {
            window.sessionStorage.setItem(PLACE_KEY, hash);
            if (session.session_id) {
                window.sessionStorage.setItem(SESSION_KEY, String(session.session_id));
            }
        } catch (error) {
            // ignore storage failures
        }
    }

    function isFreshLogin() {
        // A reload keeps the same session id. Only a real new login may open the default page.
        if (!session.session_id) {
            return false;
        }
        var sid = String(session.session_id);
        try {
            var stored = window.sessionStorage.getItem(SESSION_KEY) || "";
            if (!stored) {
                window.sessionStorage.setItem(SESSION_KEY, sid);
                return false;
            }
            if (stored !== sid) {
                window.sessionStorage.setItem(SESSION_KEY, sid);
                window.sessionStorage.removeItem(PLACE_KEY);
                return true;
            }
        } catch (error) {
            return false;
        }
        return false;
    }

    window.cpabooksStayOnReload = function () {
        var hash = window.location.hash || "";
        if (hashHasPlace(hash)) {
            rememberPlace();
            return true;
        }
        if (isFreshLogin()) {
            return false;
        }
        var saved = "";
        try {
            saved = window.sessionStorage.getItem(PLACE_KEY) || "";
        } catch (error) {
            saved = "";
        }
        if (!saved || !hashHasPlace(saved)) {
            return false;
        }
        var next = saved.charAt(0) === "#" ? saved.slice(1) : saved;
        if ((window.location.hash || "").replace(/^#/, "") === next) {
            return true;
        }
        window.location.hash = next;
        return true;
    };

    window.addEventListener("hashchange", rememberPlace);

    WebClient.include({
        show_application: function () {
            // Only restore the hash here: menus must be built by _super before
            // on_hashchange runs, otherwise this.menu is undefined.
            if (window.cpabooksStayOnReload) {
                window.cpabooksStayOnReload();
            }
            return this._super.apply(this, arguments);
        },
    });
});

odoo.define("co_erp_tally.erp_services.notebook_tab_guard", function (require) {
    "use strict";

    var FormRenderer = require("web.FormRenderer");

    FormRenderer.include({
        setLocalState: function (state) {
            if (!this.el || !state) {
                return;
            }
            var notebooks = this.el.querySelectorAll(":scope div.o_notebook");
            for (var n = 0; n < notebooks.length; n++) {
                var notebook = notebooks[n];
                if (notebook.closest(".o_field_widget")) {
                    continue;
                }
                var name = notebook.dataset.name;
                if (!(name in state)) {
                    continue;
                }
                var navs = notebook.querySelectorAll(":scope .o_notebook_headers .nav-item");
                var pages = notebook.querySelectorAll(":scope > .tab-content > .tab-pane");
                if (!pages.length || !navs.length) {
                    continue;
                }
                var activeIndex = state[name];
                if (!navs[activeIndex]) {
                    activeIndex = 0;
                }
                if (navs[activeIndex] && navs[activeIndex].classList.contains("o_invisible_modifier")) {
                    activeIndex = -1;
                    for (var v = 0; v < navs.length; v++) {
                        if (!navs[v].classList.contains("o_invisible_modifier")) {
                            activeIndex = v;
                            break;
                        }
                    }
                }
                if (activeIndex <= 0) {
                    continue;
                }
                // Match nav -> page by the link href (#notebook_page_N), not by index:
                // pageless nav items (e.g. the dashboard Payment button) shift the index,
                // which showed the next tab's page (VTF tab -> To Approve page) after EDIT.
                var activeLink = navs[activeIndex] && navs[activeIndex].querySelector(".nav-link");
                var activeHref = (activeLink && activeLink.getAttribute("href")) || "";
                var activePage = null;
                for (var p = 0; p < pages.length; p++) {
                    if (activeHref && "#" + pages[p].id === activeHref) {
                        activePage = pages[p];
                        break;
                    }
                }
                if (!activePage) {
                    continue;
                }
                for (var i = 0; i < navs.length; i++) {
                    var link = navs[i].querySelector(".nav-link");
                    if (link) {
                        link.classList.toggle("active", link === activeLink);
                    }
                }
                for (var j = 0; j < pages.length; j++) {
                    pages[j].classList.toggle("active", pages[j] === activePage);
                }
            }
        },
    });
});
