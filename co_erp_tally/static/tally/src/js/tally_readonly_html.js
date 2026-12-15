odoo.define('co_erp_tally.tally.readonly_html', function (require) {
"use strict";

var AbstractField = require('web.AbstractField');
var basicFields = require('web.basic_fields');
var fieldRegistry = require('web.field_registry');

/**
 * Readonly HTML without web_editor Wysiwyg.
 * Core registers widget "html" as FieldText — in form edit that becomes a
 * textarea / .text() and shows <div class="cpa_summary_wrapper"> as markup.
 */
function decodeHtmlMarkup(value) {
    value = value || '';
    if (value.indexOf('<div') !== -1 || value.indexOf('<table') !== -1) {
        return value;
    }
    if (value.indexOf('&lt;') === -1) {
        return value;
    }
    return $('<textarea/>').html(value).text();
}

function looksLikeTallyHtml(value) {
    value = value || '';
    return (
        value.indexOf('cpa_summary_wrapper') !== -1 ||
        value.indexOf('cpa_summary_table') !== -1 ||
        value.indexOf('cpa_forecast') !== -1 ||
        value.indexOf('cpa_tally_ledger') !== -1
    );
}

function paintTallyHtml($el, value) {
    if (!$el || !$el.length) {
        return $el;
    }
    var html = decodeHtmlMarkup(String(value || ''));
    if ($el.is('textarea')) {
        var $host = $('<div class="o_field_widget o_field_tally_readonly_html o_readonly"/>');
        $host.attr('name', $el.attr('name') || '');
        $('<div class="cpa_tally_readonly_html"/>').html(html).appendTo($host);
        $el.replaceWith($host);
        return $host;
    }
    $el.empty();
    $el.removeClass('o_field_text').addClass('o_field_tally_readonly_html o_readonly');
    $('<div class="cpa_tally_readonly_html"/>').html(html).appendTo($el);
    return $el;
}

var FieldTallyReadonlyHtml = AbstractField.extend({
    className: 'o_field_tally_readonly_html',
    supportedFieldTypes: ['html', 'char', 'text'],
    formatType: 'html',

    _onKeydown: function (ev) {
        var $t = $(ev.target);
        if ($t.closest('.cpa_tally_ledger_search').length) {
            return;
        }
        return this._super.apply(this, arguments);
    },
    _renderEdit: function () {
        paintTallyHtml(this.$el, this.value);
    },
    _renderReadonly: function () {
        paintTallyHtml(this.$el, this.value);
    },
});

if (fieldRegistry.contains('tally_readonly_html')) {
    fieldRegistry.map.tally_readonly_html = FieldTallyReadonlyHtml;
} else {
    fieldRegistry.add('tally_readonly_html', FieldTallyReadonlyHtml);
}

function shouldPaintTallyHtml(widget) {
    var raw = widget && widget.value;
    if (!raw) {
        return false;
    }
    var name = widget.name && String(widget.name);
    if (name === 'summary_html' || name === 'forecast_section_html' ||
        name === 'forecast_allocation_html' || name === 'forecast_view_selector_html') {
        return true;
    }
    return looksLikeTallyHtml(String(raw));
}

function patchTextLike(Widget) {
    Widget.include({
        _renderReadonly: function () {
            if (shouldPaintTallyHtml(this)) {
                paintTallyHtml(this.$el, this.value);
                return;
            }
            return this._super.apply(this, arguments);
        },
        _renderEdit: function () {
            if (shouldPaintTallyHtml(this)) {
                paintTallyHtml(this.$el, this.value);
                return;
            }
            return this._super.apply(this, arguments);
        },
    });
}

patchTextLike(basicFields.InputField);
if (basicFields.FieldText) {
    patchTextLike(basicFields.FieldText);
}

return FieldTallyReadonlyHtml;
});
