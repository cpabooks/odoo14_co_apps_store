odoo.define("co_erp_tally.erp_services.erp_token_share", function (require) {
    "use strict";

    var core = require("web.core");
    var Dialog = require("web.Dialog");
    var rpc = require("web.rpc");

    /**
     * Popup with a token image. Share (phone share sheet -> WhatsApp),
     * Copy image (paste into WhatsApp Web) or Download. Nothing is sent automatically.
     */
    function erpTokenShare(parent, action) {
        var p = action.params || {};
        if (p.close_dialog && parent && typeof parent._closeDialog === "function") {
            // Wizard finished: close it, the token popup opens instead.
            try {
                parent._closeDialog({silent: true});
            } catch (e) {
                /* keep going: the popup still opens */
            }
        }
        var url = p.url + "?t=" + Date.now();
        var filename = p.filename || "token.png";
        var blobPromise = fetch(url, {credentials: "same-origin"}).then(function (r) {
            if (!r.ok) {
                throw new Error("Image not available");
            }
            return r.blob();
        });

        var $content = $(
            '<div class="text-center">' +
                '<img alt="Token" style="max-width:100%;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.25);"/>' +
                '<div class="o_erp_token_msg text-muted mt-2" style="font-size:12px;"></div>' +
            "</div>"
        );
        $content.find("img").attr("src", url);
        var $msg = $content.find(".o_erp_token_msg");

        function say(text) {
            $msg.text(text || "");
        }

        function download(blob) {
            var a = document.createElement("a");
            a.href = URL.createObjectURL(blob);
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            setTimeout(function () {
                URL.revokeObjectURL(a.href);
                a.remove();
            }, 1000);
        }

        function copyImage(blob) {
            if (!(navigator.clipboard && window.ClipboardItem)) {
                download(blob);
                say("Copy is not supported here — image downloaded instead.");
                return;
            }
            navigator.clipboard.write([new window.ClipboardItem({"image/png": blob})]).then(function () {
                say("Image copied. Paste it in WhatsApp (Ctrl+V).");
            }, function () {
                download(blob);
                say("Copy was blocked — image downloaded instead.");
            });
        }

        // Email buttons: one per email type (invoice: Email Invoice + Email Reminder), else a single "Email".
        var emailKeys = p.email_keys && p.email_keys.length ? p.email_keys : (p.share_key ? [["Email", p.share_key]] : []);
        var emailButtons = emailKeys.map(function (pair) {
            return {
                text: pair[0],
                classes: "btn-primary",
                click: function () {
                    var dialog = this;
                    // Email popup (To / From / CC / Subject / body / attachments), sent only on Send email.
                    rpc.query({
                        model: "dt.erp.share",
                        method: "action_email_wizard",
                        args: [pair[1], p.share_id],
                    }).then(function (act) {
                        if (act) { dialog.do_action(act); }
                    }).guardedCatch(function () {
                        say("Email is not available here.");
                    });
                },
            };
        });

        new Dialog(parent, {
            title: p.title || "Token",
            size: "medium",
            $content: $content,
            buttons: [].concat([
                {
                    text: "Share / WhatsApp",
                    classes: "btn-success",
                    click: function () {
                        blobPromise.then(function (blob) {
                            var file = new File([blob], filename, {type: "image/png"});
                            if (navigator.canShare && navigator.canShare({files: [file]})) {
                                navigator.share({files: [file], title: p.title || ""}).catch(function () {});
                            } else {
                                copyImage(blob);
                            }
                        }).catch(function (err) {
                            say(err.message);
                        });
                    },
                },
            ], emailButtons, [
                {
                    text: "Copy image",
                    click: function () {
                        blobPromise.then(copyImage).catch(function (err) {
                            say(err.message);
                        });
                    },
                },
                {
                    text: "Download",
                    click: function () {
                        blobPromise.then(download).catch(function (err) {
                            say(err.message);
                        });
                    },
                },
                {text: "Close", close: true},
            ]),
        }).open();
    }

    core.action_registry.add("cpabooks_erp_token_share", erpTokenShare);
    return erpTokenShare;
});
