/**
 * My Activity Dashboard: screen designs (Previous / A / B / C). B is the default (approved 2026-12-12).
 *
 * Presentation only. Nothing here writes a record: Done and Delete still go through the existing
 * buttons of the tab, links through the existing handlers, search through the existing search box.
 * The choice is kept per browser; "Previous" removes every change made here.
 */
(function () {
    "use strict";

    // Loaded by the backend bundle and again by webclient_bootstrap (the bundle can stop early when
    // Highcharts is included twice): run only once.
    if (window.__erpDashSkinLoaded) {
        return;
    }
    window.__erpDashSkinLoaded = true;

    var KEY = "cpabooks_erp_dash_skin_v2";
    var DEFAULT = "b";
    var PREF_KEY = "cpabooks_erp_dash_skin_prefs_v1";
    var SKINS = [
        {key: "classic", name: "Previous design", hint: "The screen as it was before"},
        {key: "a", name: "A. Modern Professional", hint: "White, teal accent, tabs on top"},
        {key: "b", name: "B. Productivity Workspace", hint: "Default. Grouped menu on the left, can be folded"},
        {key: "c", name: "C. Compact Dark", hint: "Dark, dense rows"},
    ];
    var PRINTS = [
        ["pending_print", "p1", "Pending 1. Compact portrait"],
        ["pending_print", "p2", "Pending 2. Detailed landscape"],
        ["monthly_print", "m1", "Monthly 1. Management summary"],
        ["monthly_print", "m2", "Monthly 2. Detailed list"],
        ["pending_print", "", "Pending. Previous layout"],
        ["monthly_print", "", "Monthly. Previous layout"],
    ];
    var ROW = "tr[data-pipe]";
    var BOXES = ".o_erp_activity_status_box, .o_erp_my_task_box";
    var PICKS = ".o_erp_my_task_pick, .o_erp_activity_pick, .o_erp_duty_pick, .o_erp_task_row_pick";

    function load(key, fallback) {
        try {
            return JSON.parse(localStorage.getItem(key)) || fallback;
        } catch (e) {
            return fallback;
        }
    }
    function save(key, value) {
        try {
            localStorage.setItem(key, JSON.stringify(value));
        } catch (e) {
            /* private mode */
        }
    }
    function isPhone() {
        return !!(window.erpMobile && window.erpMobile.isOn());
    }
    function currentSkin() {
        if (isPhone()) {
            return DEFAULT;  // the phone layout (/my-activity) is drawn on top of design B
        }
        var key = load(KEY, DEFAULT);
        return SKINS.some(function (s) { return s.key === key; }) ? key : DEFAULT;
    }
    function each(root, selector, fn) {
        Array.prototype.forEach.call(root.querySelectorAll(selector), fn);
    }
    function el(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) {
            node.className = cls;
        }
        if (text !== undefined) {
            node.textContent = text;
        }
        if (tag === "button") {
            node.type = "button";
        }
        return node;
    }
    function setText(node, text) {
        if (node && node.textContent !== String(text)) {
            node.textContent = String(text);
        }
    }
    function clean(node) {
        return ((node && node.textContent) || "").replace(/\s+/g, " ").trim();
    }
    function pipelinePane(form) {
        return form.querySelector(".tab-pane[data-erp-page='erp_dashboard_my_activities']");
    }

    // ------------------------------------------------------------------ URL button: copies the link for phones
    function urlButton() {
        var link = window.location.origin + "/my-activity";
        var button = el("button", "o_erp_sk_picker_btn o_erp_sk_url_btn");
        var label = el("span", "", "URL");
        var done = function (ok) {
            if (!ok) {
                window.prompt("Copy this link", link);
                return;
            }
            setText(label, "Copied");
            window.setTimeout(function () { setText(label, "URL"); }, 1800);
        };
        var fallback = function () {
            var area = el("textarea");
            var ok = false;
            area.value = link;
            area.style.cssText = "position:fixed;top:0;left:0;opacity:0;";
            document.body.appendChild(area);
            area.select();
            try {
                ok = document.execCommand("copy");
            } catch (e) {
                /* shown in the prompt instead */
            }
            area.remove();
            done(ok);
        };
        button.title = "Copy the mobile link: " + link;
        button.appendChild(el("i", "fa fa-link"));
        button.appendChild(label);
        button.addEventListener("click", function () {
            if (navigator.clipboard && window.isSecureContext) {
                navigator.clipboard.writeText(link).then(function () { done(true); }, fallback);
            } else {
                fallback();
            }
        });
        return button;
    }

    // ------------------------------------------------------------------ design picker
    function buildPicker(form) {
        var bar = form.querySelector(".o_form_statusbar");
        var wrap;
        var button;
        var menu;
        if (!bar || bar.querySelector(".o_erp_sk_picker")) {
            return;
        }
        wrap = el("div", "o_erp_sk_picker");
        button = el("button", "o_erp_sk_picker_btn");
        button.appendChild(el("i", "fa fa-paint-brush"));
        button.appendChild(el("span", "", "Design"));
        button.setAttribute("aria-haspopup", "true");
        button.setAttribute("aria-expanded", "false");
        menu = el("div", "o_erp_sk_menu");
        menu.hidden = true;
        menu.appendChild(el("div", "o_erp_sk_menu_head", "Screen"));
        SKINS.forEach(function (skin) {
            var item = el("button", "o_erp_sk_item");
            item.dataset.skin = skin.key;
            item.appendChild(el("b", "", skin.name));
            item.appendChild(el("small", "", skin.hint));
            item.addEventListener("click", function () {
                save(KEY, skin.key);
                menu.hidden = true;
                button.setAttribute("aria-expanded", "false");
                apply(form);
            });
            menu.appendChild(item);
        });
        if (form._erpSkin && form._erpSkin.dashboardId) {
            menu.appendChild(el("div", "o_erp_sk_menu_head", "Print layouts (opens the PDF)"));
            PRINTS.forEach(function (print) {
                var link = el("a", "o_erp_sk_item", print[2]);
                link.href = "/erp_services/dashboard/" + form._erpSkin.dashboardId + "/" + print[0] + (print[1] ? "?design=" + print[1] : "");
                link.target = "_blank";
                link.rel = "noopener";
                menu.appendChild(link);
            });
        }
        button.addEventListener("click", function (ev) {
            ev.stopPropagation();
            menu.hidden = !menu.hidden;
            button.setAttribute("aria-expanded", String(!menu.hidden));
        });
        menu.addEventListener("click", function (ev) { ev.stopPropagation(); });
        wrap.appendChild(button);
        wrap.appendChild(menu);
        wrap.appendChild(urlButton());  // drawn left of Design (CSS order)
        bar.appendChild(wrap);
    }

    // ------------------------------------------------------------------ inline colours of the server HTML
    // Section bars and status badges carry inline "!important" colours, which no stylesheet can override.
    function stripInline(form) {
        each(form, "summary.o_erp_due_bucket_summary, summary.o_erp_due_bucket_summary span, .o_erp_pipe_badge", function (node) {
            if (node.dataset.skStyle === undefined) {
                node.dataset.skStyle = node.getAttribute("style") || "";
                node.removeAttribute("style");
            }
        });
    }
    function restoreInline(form) {
        each(form, "[data-sk-style]", function (node) {
            node.setAttribute("style", node.dataset.skStyle);
            delete node.dataset.skStyle;
        });
    }

    // ------------------------------------------------------------------ summary cards
    var CARDS = [
        ["todo", "Pending"], ["in_progress", "In Progress"], ["overdue", "Overdue"],
        ["today", "Due Today"], ["done", "Completed"],
    ];
    function buildCards(form) {
        var wrap = form.querySelector(".o_erp_dashboard_notebook_wrap");
        var host;
        if (!wrap || form.querySelector(".o_erp_sk_cards")) {
            return;
        }
        host = el("div", "o_erp_sk_cards");
        CARDS.forEach(function (card) {
            var button = el("button", "o_erp_sk_card o_erp_sk_card_" + card[0]);
            button.dataset.filter = card[0];
            button.appendChild(el("span", "o_erp_sk_card_l", card[1]));
            button.appendChild(el("strong", "o_erp_sk_card_n", card[0] === "done" ? "…" : "0"));
            button.appendChild(el("span", "o_erp_sk_card_s",
                card[0] === "done" ? "activities this month" : "in My Pipeline"));
            button.addEventListener("click", function () {
                if (card[0] === "done") {
                    openCompleted(form);
                    return;
                }
                form._erpSkin.filter = form._erpSkin.filter === card[0] ? "" : card[0];
                showPipeline(form);
                applyFilter(form);
            });
            host.appendChild(button);
        });
        wrap.parentNode.insertBefore(host, wrap);
        countCompleted(form);
    }
    function completedDomain(form) {
        var users = form._erpSkin.userIds;
        var now = new Date();
        var start = new Date(now.getFullYear(), now.getMonth(), 1);
        var domain = [["state", "=", "done"],
            ["erp_done_on", ">=", start.toISOString().slice(0, 19).replace("T", " ")]];
        if (users && users.length) {
            domain.push(["user_id", "in", users]);
        }
        return domain;
    }
    function countCompleted(form) {
        var rpc = form._erpSkin.rpc;
        var target = function () { return form.querySelector(".o_erp_sk_card_done .o_erp_sk_card_n"); };
        if (!rpc) {
            setText(target(), "–");
            return;
        }
        rpc({
            model: "mail.activity", method: "search_count", args: [completedDomain(form)],
            kwargs: {context: {active_test: false}},
        }).then(function (count) {
            setText(target(), count);
        }, function () {
            setText(target(), "–");
        });
    }
    function openCompleted(form) {
        if (form._erpSkin.doAction) {
            form._erpSkin.doAction({
                type: "ir.actions.act_window", name: "Completed activities this month",
                res_model: "mail.activity", views: [[false, "list"], [false, "form"]], view_mode: "list,form",
                domain: completedDomain(form), context: {active_test: false}, target: "current",
            });
        }
    }
    function showPipeline(form) {
        var link = form.querySelector(".nav-item[name='erp_dashboard_my_activities'] > .nav-link");
        if (link && !link.classList.contains("active")) {
            link.click();
        }
    }
    function sectionKey(details) {
        return clean(details.querySelector("summary span")).toLowerCase();
    }
    function refreshCounts(form) {
        var pane = pipelinePane(form);
        var counts = {todo: 0, in_progress: 0, overdue: 0, today: 0};
        if (pane) {
            each(pane, ROW, function (tr) {
                var details = tr.closest("details");
                var section = details ? sectionKey(details) : "";
                counts[tr.dataset.pipe === "todo" ? "todo" : "in_progress"] += 1;
                if (section === "overdue" || section === "today") {
                    counts[section] += 1;
                }
            });
        }
        Object.keys(counts).forEach(function (key) {
            setText(form.querySelector(".o_erp_sk_card_" + key + " .o_erp_sk_card_n"), counts[key]);
        });
        // Tab numbers are drawn by CSS from this attribute, so the tab text (used by the breadcrumb) stays clean.
        each(form, ".o_notebook > .tab-content > .tab-pane", function (tab) {
            var link = form.querySelector(".nav-tabs .nav-link[href='#" + tab.id + "']");
            var chips = tab.querySelectorAll(".o_erp_pipe_count");
            var picks = tab.querySelectorAll(".o_erp_to_approve_pick");
            var total = 0;
            if (!link || (!chips.length && !tab.querySelector(".o_erp_to_approve_box"))) {
                return;
            }
            Array.prototype.forEach.call(chips, function (chip) {
                total += parseInt(chip.textContent || "0", 10) || 0;
            });
            total += picks.length;
            if (link.getAttribute("data-sk-count") !== String(total)) {
                link.setAttribute("data-sk-count", total);
            }
        });
    }

    // ------------------------------------------------------------------ card filter
    function applyFilter(form) {
        var filter = form._erpSkin.filter || "";
        var pane = pipelinePane(form);
        var label = "";
        CARDS.forEach(function (card) {
            var node = form.querySelector(".o_erp_sk_card_" + card[0]);
            if (node) {
                node.classList.toggle("is-on", card[0] === filter);
                node.setAttribute("aria-pressed", String(card[0] === filter));
            }
            if (card[0] === filter) {
                label = card[1];
            }
        });
        if (pane) {
            each(pane, "details", function (details) {
                var section = sectionKey(details);
                var bySection = filter === "overdue" || filter === "today";
                var shown = 0;
                each(details, ROW, function (tr) {
                    var pipe = tr.dataset.pipe === "todo" ? "todo" : "in_progress";
                    var hide = !!filter && (bySection ? section !== filter : pipe !== filter);
                    tr.classList.toggle("o_erp_sk_hidden", hide);
                    if (hide) {
                        // A row that cannot be seen must never be part of Done / Delete.
                        uncheck(tr);
                    } else {
                        shown += 1;
                    }
                });
                details.classList.toggle("o_erp_sk_off", !!filter && !shown);
                if (filter && shown) {
                    details.open = true;
                }
            });
        }
        each(form, ".o_erp_sk_chip", function (chip) {
            chip.hidden = !filter;
            setText(chip.querySelector("span"), label);
        });
        refreshSelection(form);
    }
    function uncheck(root) {
        each(root, PICKS, function (pick) { pick.checked = false; });
    }

    // ------------------------------------------------------------------ tools above the pipeline sections
    function tool(label, icon, title, fn) {
        var button = el("button", "o_erp_sk_tool");
        button.appendChild(el("i", "fa " + icon));
        button.appendChild(el("span", "", label));
        button.title = title;
        button.addEventListener("click", function (ev) {
            ev.preventDefault();
            fn(button);
        });
        return button;
    }
    function buildTools(form) {
        each(form, BOXES, function (box) {
            var row;
            var chip;
            var x;
            var strip = box.querySelector(".o_erp_pipeline_strip");
            if (!strip || box.querySelector(".o_erp_sk_tools")) {
                return;
            }
            row = el("div", "o_erp_sk_tools");
            if (box.closest(".tab-pane") === pipelinePane(form)) {
                chip = el("span", "o_erp_sk_chip");
                chip.hidden = true;
                chip.appendChild(el("span", ""));
                x = el("button", "", "×");
                x.setAttribute("aria-label", "Clear filter");
                x.addEventListener("click", function () {
                    form._erpSkin.filter = "";
                    applyFilter(form);
                });
                chip.appendChild(x);
                row.appendChild(chip);
            }
            row.appendChild(tool("Expand all", "fa-angle-double-down", "Open every section", function () {
                each(box, "details", function (d) { d.open = true; });
            }));
            row.appendChild(tool("Collapse all", "fa-angle-double-up", "Close every section", function () {
                each(box, "details", function (d) { d.open = false; });
            }));
            row.appendChild(tool("Hide empty", "fa-eye-slash", "Hide the sections with no item", function () {
                togglePref(form, "hideEmpty");
            }));
            row.lastChild.dataset.pref = "hideEmpty";
            row.appendChild(tool("Comfortable", "fa-bars", "More space between rows", function () {
                togglePref(form, "comfortable");
            }));
            row.lastChild.dataset.pref = "comfortable";
            strip.parentNode.insertBefore(row, strip.nextSibling);
        });
    }
    function togglePref(form, name) {
        var prefs = load(PREF_KEY, {});
        prefs[name] = !prefs[name];
        save(PREF_KEY, prefs);
        applyPrefs(form);
    }
    function applyPrefs(form) {
        var prefs = load(PREF_KEY, {});
        form.classList.toggle("o_erp_sk_hide_empty", !!prefs.hideEmpty);
        form.classList.toggle("o_erp_sk_comfortable", !!prefs.comfortable);
        form.classList.toggle("o_erp_sk_nav_folded", !!prefs.navFolded);
        each(form, ".o_erp_sk_tool[data-pref]", function (button) {
            var on = !!prefs[button.dataset.pref];
            button.classList.toggle("is-on", on);
            button.setAttribute("aria-pressed", String(on));
        });
        each(form, ".o_erp_sk_fold", function (button) {
            button.title = prefs.navFolded ? "Show the menu" : "Fold the menu";
            button.setAttribute("aria-label", button.title);
            button.setAttribute("aria-expanded", String(!prefs.navFolded));
        });
    }
    // Up to This Week shown; This Month and later hidden until "Show all after this week" (Abdus 2026-12-12).
    var LATER_LABELS = ["this month", "january", "february", "march", "april", "may", "june", "july", "august", "september",
        "october", "november", "december", "later", "no due date", "after this month"];
    function markLater(form) {
        each(form, "details", function (details) {
            var summary = details.querySelector("summary");
            var text = summary ? (summary.textContent || "").trim().toLowerCase() : "";
            var label = text.split(" - ")[0].split("(")[0].trim();
            var later = LATER_LABELS.indexOf(label) !== -1;
            var wrap = details.parentNode && details.parentNode.tagName === "TD" ? details.closest("tr") : null;
            details.classList.toggle("o_erp_sk_later", later);
            if (wrap) {
                wrap.classList.toggle("o_erp_sk_later", later);
            }
        });
        each(form, BOXES, function (box) {
            var bar;
            var button;
            if (!box.querySelector("details.o_erp_sk_later") || box.querySelector(".o_erp_sk_later_btn")) {
                return;
            }
            button = el("button", "o_erp_sk_later_btn");
            button.type = "button";
            button.appendChild(el("i", "fa fa-calendar-plus-o"));
            button.appendChild(el("span", "", "Show all after this week"));
            button.addEventListener("click", function (ev) {
                ev.preventDefault();
                form.classList.toggle("o_erp_sk_show_later");
                syncLaterButtons(form);
            });
            bar = box.querySelector(".o_erp_sk_tools");
            if (bar) {
                bar.appendChild(button);
            } else {
                bar = el("div", "o_erp_sk_later_bar");
                bar.appendChild(button);
                var first = box.querySelector("details");
                var anchor = first && first.closest("table") ? first.closest("table") : first;
                if (anchor && anchor.parentNode) {
                    anchor.parentNode.insertBefore(bar, anchor);
                } else {
                    box.appendChild(bar);
                }
            }
        });
        syncLaterButtons(form);
    }
    function syncLaterButtons(form) {
        var on = form.classList.contains("o_erp_sk_show_later");
        each(form, ".o_erp_sk_later_btn", function (button) {
            button.classList.toggle("is-on", on);
            button.setAttribute("aria-pressed", String(on));
            var span = button.querySelector("span");
            if (span) {
                span.textContent = on ? "Hide after this week" : "Show all after this week";
            }
        });
    }
    function markEmpty(form) {
        each(form, BOXES, function (box) {
            each(box, "details", function (details) {
                var empty = !details.querySelector(PICKS) && !details.querySelector("tbody a");
                details.classList.toggle("o_erp_sk_empty", empty);
            });
        });
    }
    function buildFold(form) {
        var headers = form.querySelector(".o_erp_dashboard_notebook_wrap .o_notebook_headers");
        var button;
        if (!headers || headers.querySelector(".o_erp_sk_fold")) {
            return;
        }
        button = el("button", "o_erp_sk_fold");
        button.appendChild(el("i", "fa fa-chevron-left"));
        button.addEventListener("click", function () { togglePref(form, "navFolded"); });
        headers.insertBefore(button, headers.firstChild);
    }

    // ------------------------------------------------------------------ selection bar
    function activeBox(form) {
        return form.querySelector(".o_notebook > .tab-content > .tab-pane.active .o_erp_activity_status_box," +
            ".o_notebook > .tab-content > .tab-pane.active .o_erp_my_task_box");
    }
    function selectedRows(box) {
        var rows = [];
        each(box, PICKS, function (pick) {
            var tr = pick.closest("tr");
            if (pick.checked && tr && rows.indexOf(tr) === -1) {
                rows.push(tr);
            }
        });
        return rows;
    }
    function buildBulk(form) {
        var bar;
        var add;
        if (form.querySelector(".o_erp_sk_bulk")) {
            return;
        }
        bar = el("div", "o_erp_sk_bulk");
        bar.hidden = true;
        bar.setAttribute("role", "toolbar");
        bar.setAttribute("aria-label", "Selected items");
        bar.appendChild(el("strong", "o_erp_sk_bulk_n"));
        add = function (label, cls, target) {
            var button = el("button", cls, label);
            button.addEventListener("click", function () {
                var box = activeBox(form);
                // The tab's own button: same confirmation, Time Spent popup and server checks.
                var real = box && box.querySelector(target);
                if (real) {
                    real.click();
                }
            });
            bar.appendChild(button);
        };
        add("Mark as Done", "o_erp_sk_bulk_done", ".o_erp_activity_done_selected");
        add("Delete", "o_erp_sk_bulk_delete", ".o_erp_activity_delete_selected");
        bar.appendChild(el("button", "o_erp_sk_bulk_clear", "Clear selection"));
        bar.lastChild.addEventListener("click", function () {
            var box = activeBox(form);
            if (box) {
                uncheck(box);
                each(box, ".o_erp_activity_pick_all, .o_erp_my_task_pick_all", function (all) { all.checked = false; });
            }
            refreshSelection(form);
        });
        form.appendChild(bar);
    }
    function refreshSelection(form) {
        var bar = form.querySelector(".o_erp_sk_bulk");
        var box = activeBox(form);
        var rows = box ? selectedRows(box) : [];
        each(form, BOXES, function (other) {
            each(other, "tr.o_erp_sk_picked", function (tr) {
                if (rows.indexOf(tr) === -1) {
                    tr.classList.remove("o_erp_sk_picked");
                }
            });
            other.classList.toggle("o_erp_sk_none_picked", !selectedRows(other).length);
        });
        rows.forEach(function (tr) { tr.classList.add("o_erp_sk_picked"); });
        if (!bar) {
            return;
        }
        if (bar.hidden !== !rows.length) {
            bar.hidden = !rows.length;
        }
        setText(bar.querySelector(".o_erp_sk_bulk_n"), rows.length + " selected");
    }

    // ------------------------------------------------------------------ quick preview
    var MODELS = [
        ["data-ticket-id", "helpdesk.ticket", "Ticket"], ["data-dt-id", "document.transmission", "DT-Log"],
        ["data-task-row-id", "project.task", "Task"], ["data-activity-id", "mail.activity", "Activity"],
    ];
    function rowRecord(tr) {
        var found = null;
        MODELS.forEach(function (item) {
            var id = parseInt(tr.getAttribute(item[0]) || "0", 10);
            if (id && !found) {
                found = {model: item[1], label: item[2], id: id};
            }
        });
        return found;
    }
    function buildEyes(form) {
        var pane = pipelinePane(form);
        if (!pane) {
            return;
        }
        each(pane, ROW, function (tr) {
            var cell = tr.querySelector(".o_erp_col_activity");
            var eye;
            if (!cell || cell.querySelector(".o_erp_sk_eye")) {
                return;
            }
            eye = el("button", "o_erp_sk_eye");
            eye.appendChild(el("i", "fa fa-eye"));
            eye.title = "Quick preview";
            eye.setAttribute("aria-label", "Quick preview");
            eye.addEventListener("click", function (ev) {
                ev.preventDefault();
                ev.stopPropagation();
                openDrawer(form, tr, eye);
            });
            cell.insertBefore(eye, cell.firstChild);
        });
    }
    function closeDrawer(form) {
        var drawer = form.querySelector(".o_erp_sk_drawer");
        if (drawer) {
            if (drawer._opener && drawer._opener.isConnected) {
                drawer._opener.focus();
            }
            drawer.remove();
        }
        each(form, "tr.o_erp_sk_previewed", function (tr) { tr.classList.remove("o_erp_sk_previewed"); });
    }
    function cellText(tr, cls) {
        var cell = tr.querySelector("." + cls);
        var link = cell && cell.querySelector("a[title]");
        return (link && link.getAttribute("title")) || clean(cell) || "-";
    }
    function openDrawer(form, tr, opener) {
        var record = rowRecord(tr);
        var drawer;
        var head;
        var body;
        var list;
        var facts;
        var history;
        var screens = null;
        var close;
        var open;
        closeDrawer(form);
        tr.classList.add("o_erp_sk_previewed");
        drawer = el("aside", "o_erp_sk_drawer");
        drawer._opener = opener;
        drawer.setAttribute("role", "dialog");
        drawer.setAttribute("aria-label", "Quick preview");
        head = el("div", "o_erp_sk_drawer_head");
        head.appendChild(el("span", "", (record ? record.label : "Item") + " preview"));
        close = el("button", "o_erp_sk_drawer_x", "×");
        close.setAttribute("aria-label", "Close preview");
        close.addEventListener("click", function () { closeDrawer(form); });
        head.appendChild(close);
        body = el("div", "o_erp_sk_drawer_body");
        body.appendChild(el("h3", "", cellText(tr, "o_erp_col_activity")));
        list = el("dl", "");
        facts = function (label, value) {
            if (value) {
                list.appendChild(el("dt", "", label));
                list.appendChild(el("dd", "", value));
            }
        };
        facts("Reference", clean(tr.querySelector(".o_erp_col_ref")).replace(/^(ACT|TKT|DT|TASK)\s*(?=\S)/, ""));
        facts("Status", clean(tr.querySelector(".o_erp_col_status")));
        facts("Due date", clean(tr.querySelector(".o_erp_col_due")));
        facts("Age (days)", clean(tr.querySelector(".o_erp_col_age")));
        facts("Task", cellText(tr, "o_erp_col_task"));
        facts("Next action", clean(tr.querySelector(".o_erp_col_next_action")));
        body.appendChild(list);
        // Ticket only: Before Scr. / After Scr. of the ticket's Check List lines (read and paste here).
        if (record && record.model === "helpdesk.ticket") {
            screens = el("div", "o_erp_sk_scr");
            body.appendChild(screens);
        }
        history = el("div", "o_erp_sk_history");
        body.appendChild(history);
        open = el("button", "o_erp_sk_drawer_open", "Open original record");
        open.addEventListener("click", function () {
            var link = tr.querySelector(".o_erp_col_ref a, .o_erp_col_activity a");
            if (link) {
                link.click();
            }
        });
        drawer.appendChild(head);
        drawer.appendChild(body);
        drawer.appendChild(open);
        form.appendChild(drawer);
        close.focus();
        if (record && form._erpSkin.rpc) {
            loadDetails(form, record, facts, history);
            if (screens) {
                loadScreens(form, record, screens, cellText(tr, "o_erp_col_activity"));
            }
        }
    }

    // ------------------------------------------------------------------ ticket screenshots
    var SCR_FIELDS = [["screenshot_log", "Before Scr."], ["after_screenshot_log", "After Scr."]];
    /** Stored HTML shown in the drawer: text, line breaks and data/odoo images only; nothing else runs or loads. */
    function safeHtml(html) {
        var doc = new DOMParser().parseFromString(html || "", "text/html");
        var out = document.createDocumentFragment();
        function copy(node, target) {
            Array.prototype.forEach.call(node.childNodes, function (child) {
                var tag = child.nodeName.toLowerCase();
                var src;
                var img;
                if (child.nodeType === 3) {
                    target.appendChild(document.createTextNode(child.nodeValue));
                } else if (child.nodeType !== 1 || tag === "script" || tag === "style") {
                    return;
                } else if (tag === "img") {
                    src = child.getAttribute("src") || "";
                    if (/^data:image\//i.test(src) || /^\/web\//.test(src)) {
                        img = document.createElement("img");
                        img.src = src;
                        target.appendChild(img);
                    }
                } else if (tag === "br") {
                    target.appendChild(document.createElement("br"));
                } else if (tag === "div" || tag === "p" || tag === "span") {
                    var box = document.createElement(tag === "span" ? "span" : "div");
                    copy(child, box);
                    target.appendChild(box);
                } else {
                    copy(child, target);
                }
            });
        }
        copy(doc.body, out);
        return out;
    }
    function loadScreens(form, record, box, ticketName) {
        var rpc = form._erpSkin.rpc;
        var Line = "helpdesk.description.line";
        rpc({
            model: Line, method: "search_read",
            args: [[["description_id", "=", record.id]], ["sr_no", "description_line", "screenshot_log", "after_screenshot_log"]],
            // Odoo 14 _rpc drops kwargs.order (sent as 'undefined'): sort with orderBy. sr_no is not stored.
            orderBy: [{name: "id", asc: true}],
            kwargs: {limit: 20},
        }).then(function (lines) {
            if (!box.isConnected) {
                return;
            }
            lines = lines && lines.length ? lines : [{id: 0, sr_no: 1, description_line: ticketName}];
            box.appendChild(el("h4", "", "Screenshots"));
            lines.forEach(function (line) {
                var grid = el("div", "o_erp_sk_scr_grid");
                if (lines.length > 1) {
                    box.appendChild(el("div", "o_erp_sk_scr_line", (line.sr_no || "") + ". " + (line.description_line || "")));
                }
                SCR_FIELDS.forEach(function (pair) {
                    grid.appendChild(screenBox(rpc, record, line, pair[0], pair[1], ticketName));
                });
                box.appendChild(grid);
            });
        }, function () {
            if (box.isConnected) {
                box.appendChild(el("h4", "", "Screenshots"));
                box.appendChild(el("small", "o_erp_sk_scr_note o_erp_sk_scr_err", "Could not load Before / After Scr. Open the ticket."));
            }
        });
    }
    function screenBox(rpc, record, line, field, label, ticketName) {
        var col = el("div", "o_erp_sk_scr_col");
        var edit = el("div", "o_erp_sk_scr_box");
        var note = el("small", "o_erp_sk_scr_note", "");
        var saved;
        edit.setAttribute("data-placeholder", "Click here, then Ctrl+V a screenshot or text");
        edit.appendChild(safeHtml(line[field]));
        // Content the preview cannot show (PDF, table, outside image): read only, so a save never drops it.
        var raw = line[field] || "";
        var lossy = /<(embed|object|iframe|table|video|audio)\b/i.test(raw) ||
            (raw.match(/<img\b/gi) || []).length !== edit.querySelectorAll("img").length;
        if (lossy) {
            note.textContent = "Has a PDF/table: edit it on the ticket";
            col.appendChild(el("div", "o_erp_sk_scr_label", label));
            col.appendChild(edit);
            col.appendChild(note);
            edit.classList.add("o_erp_sk_scr_ro");
            return col;
        }
        edit.setAttribute("contenteditable", "true");
        function current() {
            var copy = edit.cloneNode(true);
            Array.prototype.forEach.call(copy.querySelectorAll("img"), function (img) { img.removeAttribute("class"); });
            return copy.innerHTML;
        }
        saved = current();
        function mark() {
            edit.classList.toggle("o_erp_sk_scr_empty", !edit.textContent.trim() && !edit.querySelector("img"));
        }
        function save() {
            var html = current();
            var vals = {};
            if (html === saved) {
                return;
            }
            vals[field] = html;
            note.textContent = "Saving...";
            note.className = "o_erp_sk_scr_note";
            var done = function () {
                saved = html;
                note.textContent = "Saved to the ticket";
            };
            var fail = function () {
                note.textContent = "Not saved (no access or server error)";
                note.className = "o_erp_sk_scr_note o_erp_sk_scr_err";
            };
            if (line.id) {
                rpc({model: "helpdesk.description.line", method: "write", args: [[line.id], vals]}).then(done, fail);
            } else {
                // Ticket without a Check List line: add its subject line, as the ticket form does.
                vals.description_id = record.id;
                vals.description_line = ticketName || "Ticket";
                vals.is_subject_line = true;
                rpc({model: "helpdesk.description.line", method: "create", args: [vals]}).then(function (id) {
                    line.id = id;
                    done();
                }, fail);
            }
        }
        edit.addEventListener("paste", function (ev) {
            var items = (ev.clipboardData && ev.clipboardData.items) || [];
            var text;
            for (var i = 0; i < items.length; i++) {
                if (items[i].type && items[i].type.indexOf("image/") === 0 && items[i].getAsFile()) {
                    ev.preventDefault();
                    var reader = new FileReader();
                    reader.onload = function (event) {
                        var img = document.createElement("img");
                        img.src = event.target.result;
                        edit.appendChild(img);
                        mark();
                        save();
                    };
                    reader.readAsDataURL(items[i].getAsFile());
                    return;
                }
            }
            // Text only: never paste outside HTML into the ticket.
            ev.preventDefault();
            text = (ev.clipboardData && ev.clipboardData.getData("text/plain")) || "";
            document.execCommand("insertText", false, text);
        });
        edit.addEventListener("input", mark);
        edit.addEventListener("blur", save);
        edit.addEventListener("click", function (ev) {
            if (ev.target && ev.target.tagName === "IMG") {
                ev.target.classList.toggle("o_erp_sk_scr_big");
            }
        });
        mark();
        col.appendChild(el("div", "o_erp_sk_scr_label", label));
        col.appendChild(edit);
        col.appendChild(note);
        return col;
    }
    /** Read only, with the user's own access rights; the drawer stays usable when a read is refused. */
    function loadDetails(form, record, facts, history) {
        var rpc = form._erpSkin.rpc;
        var fields = record.model === "mail.activity" ? ["user_id", "res_name"] : ["user_id", "project_id", "partner_id"];
        rpc({model: record.model, method: "read", args: [[record.id], fields]}).then(function (rows) {
            var row = (rows && rows[0]) || {};
            facts("Assigned to", row.user_id && row.user_id[1]);
            facts("Project", row.project_id && row.project_id[1]);
            facts("Client", row.partner_id && row.partner_id[1]);
            facts("Linked record", row.res_name);
        }, function () { /* no access: keep what the row already shows */ });
        if (record.model === "mail.activity") {
            return;
        }
        rpc({
            model: "mail.message", method: "search_read",
            args: [[["model", "=", record.model], ["res_id", "=", record.id], ["message_type", "=", "comment"]],
                ["date", "author_id", "body"]],
            orderBy: [{name: "date", asc: false}],
            kwargs: {limit: 5},
        }).then(function (messages) {
            if (!messages || !messages.length) {
                return;
            }
            history.appendChild(el("h4", "", "Latest messages"));
            messages.forEach(function (message) {
                var item = el("div", "o_erp_sk_msg");
                // DOMParser builds an inert document: nothing in the message body runs or loads.
                var text = clean(new DOMParser().parseFromString(message.body || "", "text/html").body);
                item.appendChild(el("small", "", ((message.author_id && message.author_id[1]) || "") + " · " +
                    (message.date || "").slice(0, 10)));
                item.appendChild(el("p", "", text.length > 280 ? text.slice(0, 279) + "…" : text || "(attachment)"));
                history.appendChild(item);
            });
        }, function () { /* no access */ });
    }

    // ------------------------------------------------------------------ apply / remove
    function removeAll(form) {
        closeDrawer(form);
        each(form, ".o_erp_sk_cards, .o_erp_sk_tools, .o_erp_sk_bulk, .o_erp_sk_eye, .o_erp_sk_fold", function (node) {
            node.remove();
        });
        each(form, ".o_erp_sk_hidden, .o_erp_sk_off, .o_erp_sk_empty, .o_erp_sk_picked, .o_erp_sk_none_picked", function (node) {
            node.classList.remove("o_erp_sk_hidden", "o_erp_sk_off", "o_erp_sk_empty", "o_erp_sk_picked", "o_erp_sk_none_picked");
        });
        each(form, "[data-sk-count]", function (node) { node.removeAttribute("data-sk-count"); });
        restoreInline(form);
        form._erpSkin.filter = "";
    }
    function decorate(form) {
        stripInline(form);
        buildCards(form);
        buildFold(form);
        buildTools(form);
        buildBulk(form);
        buildEyes(form);
        markEmpty(form);
        markLater(form);
        refreshCounts(form);
        applyPrefs(form);
        applyFilter(form);
        if (isPhone()) {
            window.erpMobile.decorate(form);
        }
    }
    function observe(form) {
        var state = form._erpSkin;
        if (!state.observer) {
            // Rows leave the table after Done / Delete and tabs are redrawn after a save: follow them.
            state.observer = new MutationObserver(function () {
                window.clearTimeout(state.timer);
                state.timer = window.setTimeout(function () {
                    if (form.isConnected && currentSkin() !== "classic") {
                        quietly(form, decorate);
                    }
                }, 120);
            });
        }
        state.observer.observe(form, {childList: true, subtree: true});
    }
    function quietly(form, fn) {
        if (form._erpSkin.observer) {
            form._erpSkin.observer.disconnect();
        }
        fn(form);
        observe(form);
    }
    function bind(form) {
        if (form._erpSkin.bound) {
            return;
        }
        form._erpSkin.bound = true;
        form.addEventListener("change", function (ev) {
            var table;
            if (currentSkin() === "classic" || !ev.target.matches || !ev.target.matches("input[type='checkbox']")) {
                return;
            }
            if (ev.target.matches(".o_erp_activity_pick_all, .o_erp_my_task_pick_all")) {
                table = ev.target.closest("table");
                // "Select all" takes the visible rows only (card filter or search active).
                each(table, "tr.o_erp_sk_hidden, tr.o_erp_gs_hidden", uncheck);
            }
            refreshSelection(form);
        });
        form.addEventListener("click", function (ev) {
            if (ev.target.closest(".nav-tabs .nav-link")) {
                window.setTimeout(function () {
                    if (currentSkin() !== "classic") {
                        closeDrawer(form);
                        refreshSelection(form);
                    }
                }, 30);
            }
        });
    }
    function apply(form, context) {
        var skin = currentSkin();
        if (!form || !form.classList.contains("o_erp_my_activity_dashboard_form")) {
            return;
        }
        if (window.erpMobile) {
            window.erpMobile.enter();
        }
        form._erpSkin = form._erpSkin || {};
        Object.keys(context || {}).forEach(function (key) { form._erpSkin[key] = context[key]; });
        if (form._erpSkin.observer) {
            form._erpSkin.observer.disconnect();
        }
        bind(form);
        buildPicker(form);
        SKINS.forEach(function (item) {
            form.classList.toggle("o_erp_skin_" + item.key, item.key === skin && skin !== "classic");
        });
        form.classList.toggle("o_erp_skin", skin !== "classic");
        each(form, ".o_erp_sk_item[data-skin]", function (item) {
            item.classList.toggle("is-on", item.dataset.skin === skin);
        });
        if (skin === "classic") {
            removeAll(form);
            return;
        }
        quietly(form, decorate);
    }

    if (!window.__erpDashSkinDoc) {
        window.__erpDashSkinDoc = true;
        document.addEventListener("click", function () {
            each(document, ".o_erp_sk_menu", function (menu) {
                menu.hidden = true;
                menu.parentNode.querySelector(".o_erp_sk_picker_btn").setAttribute("aria-expanded", "false");
            });
        });
        document.addEventListener("keydown", function (ev) {
            var form;
            if (ev.key === "Escape" && !document.querySelector(".modal.show")) {
                form = document.querySelector(".o_erp_my_activity_dashboard_form.o_erp_skin");
                if (form) {
                    closeDrawer(form);
                }
            }
        });
    }

    if (window.odoo && window.odoo.define) {
        window.odoo.define("co_erp_tally.erp_services.dashboard_skin", function (require) {
            var FormRenderer = require("web.FormRenderer");
            var session = require("web.session");
            FormRenderer.include({
                _renderView: function () {
                    var self = this;
                    return Promise.resolve(this._super.apply(this, arguments)).then(function (result) {
                        if (self.state && self.state.model === "erp.service.dashboard" && self.el) {
                            try {
                                apply(self.el, self._erpSkinContext());
                            } catch (e) {
                                // A drawing problem must never stop the dashboard from opening.
                                console.error("Dashboard design", e);
                            }
                        }
                        return result;
                    });
                },
                _erpSkinContext: function () {
                    var self = this;
                    var data = this.state.data || {};
                    var users = data.assigned_user_ids;
                    return {
                        dashboardId: this.state.res_id,
                        // [] = all users; no user picked = the dashboard falls back to the current user.
                        userIds: data.assigned_scope === "all" ? [] :
                            (users && users.res_ids && users.res_ids.length ? users.res_ids : [session.uid]),
                        rpc: function (params) {
                            return new Promise(function (resolve, reject) {
                                self._rpc(params, {shadow: true}).then(resolve, function (error, event) {
                                    var ev = event || (error && error.event);
                                    if (ev && ev.preventDefault) {
                                        ev.preventDefault();
                                    }
                                    reject(error);
                                });
                            });
                        },
                        doAction: function (action) {
                            self.trigger_up("do_action", {action: action});
                        },
                    };
                },
            });
            return {apply: apply};
        });
    } else {
        // Plain page (design tests outside Odoo).
        window.erpDashSkinApply = apply;
    }
})();
