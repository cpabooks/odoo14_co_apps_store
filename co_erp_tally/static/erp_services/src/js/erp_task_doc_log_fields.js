odoo.define('co_erp_tally.erp_services.erp_task_doc_log_fields', function (require) {
    "use strict";

    var AbstractField = require('web.AbstractField');
    var basicFields = require('web.basic_fields');
    var core = require('web.core');
    var Dialog = require('web.Dialog');
    var registry = require('web.field_registry');

    var _t = core._t;

    /**
     * Paperclip-only document upload (no camera / image preview).
     */
    var ErpTaskDocClipAttach = AbstractField.extend({
        className: 'o_erp_task_doc_clip_attach',
        supportedFieldTypes: ['binary'],
        events: {
            'click .o_erp_task_doc_clip_btn': '_onClipClick',
            'click .o_erp_task_doc_download_btn': '_onDownloadClick',
            'change .o_erp_task_doc_clip_input': '_onFileSelected',
        },

        init: function () {
            this._super.apply(this, arguments);
            this._pasteBound = this._onPasteFile.bind(this);
        },

        start: function () {
            document.addEventListener('paste', this._pasteBound);
            return this._super.apply(this, arguments);
        },

        destroy: function () {
            document.removeEventListener('paste', this._pasteBound);
            this._super.apply(this, arguments);
        },

        _render: function () {
            this.$el.empty();
            var clipTitle = _t('Attach document');
            var $actions = $('<div class="o_erp_task_doc_clip_actions"/>');
            var $clip = $('<button/>', {
                type: 'button',
                class: 'btn btn-sm btn-secondary o_erp_task_doc_clip_btn',
                title: clipTitle,
                'aria-label': clipTitle,
            }).append($('<i/>', {class: 'fa fa-paperclip'}));
            var $file = $('<input type="file" class="d-none o_erp_task_doc_clip_input"/>');
            $actions.append($clip, $file);
            // Small download icon once the file is saved (file name has its own column now).
            if (this.value && this.res_id && typeof this.res_id === 'number') {
                var dlTitle = _t('Download');
                $actions.append($('<button/>', {
                    type: 'button',
                    class: 'btn btn-sm btn-link o_erp_task_doc_download_btn',
                    title: dlTitle,
                    'aria-label': dlTitle,
                }).append($('<i/>', {class: 'fa fa-download'})));
            }
            this.$el.append($actions);
        },

        _onDownloadClick: function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var url = '/web/content?' + $.param({
                model: this.model,
                id: this.res_id,
                field: this.name,
                filename_field: (this.attrs && this.attrs.filename) || '',
                download: true,
            });
            window.location.href = url;
        },

        _getFilename: function () {
            if (this.attrs && this.attrs.filename && this.recordData) {
                return this.recordData[this.attrs.filename] || '';
            }
            return '';
        },

        _renderFilenameHint: function () {
            var filename = this._getFilename();
            this.$('.o_erp_task_doc_filename').remove();
            if (filename && this.value) {
                this.$el.append(
                    $('<span class="o_erp_task_doc_filename text-truncate"/>').text(filename)
                );
            }
        },

        _onClipClick: function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            this.$('.o_erp_task_doc_clip_input').trigger('click');
        },

        _onFileSelected: function (ev) {
            var file = ev.target.files && ev.target.files[0];
            if (!file) {
                return;
            }
            this._loadFile(file);
            ev.target.value = '';
        },

        _onPasteFile: function (ev) {
            if (!this._isActivePasteTarget()) {
                return;
            }
            var clipboard = ev.originalEvent && ev.originalEvent.clipboardData;
            if (!clipboard || !clipboard.files || !clipboard.files.length) {
                return;
            }
            var file = clipboard.files[0];
            if (file) {
                ev.preventDefault();
                this._loadFile(file);
            }
        },

        _isActivePasteTarget: function () {
            if (!this.getParent() || !this.getParent().renderer) {
                return false;
            }
            var activeCell = this.$el.closest('td.o_data_cell');
            return activeCell.length && activeCell.hasClass('o_selected_cell');
        },

        _loadFile: function (file) {
            var self = this;
            var reader = new FileReader();
            reader.onload = function (e) {
                var result = e.target.result || '';
                var base64 = result.split(',')[1] || result;
                var changes = {};
                changes[self.name] = base64;
                if (self.attrs && self.attrs.filename) {
                    changes[self.attrs.filename] = file.name || 'document';
                }
                self.trigger_up('field_changed', {
                    dataPointID: self.dataPointID,
                    changes: changes,
                    viewType: self.viewType,
                    onSuccess: function () {
                        self._render();
                    },
                });
            };
            reader.readAsDataURL(file);
        },
    });

    registry.add('erp_task_doc_clip_attach', ErpTaskDocClipAttach);

    /**
     * Screenshot column: paste images or type notes (helpdesk Before Scr. pattern).
     */
    var ErpTaskDocScreenshot = basicFields.DebouncedField.extend({
        className: 'o_erp_task_doc_screenshot',
        supportedFieldTypes: ['html'],
        tagName: 'div',
        DEBOUNCE: 300,
        events: {
            input: '_onInput',
            blur: '_onBlur',
            paste: '_onPaste',
            keydown: '_onKeydown',
            'click img': '_onImageClick',
            'click .o_erp_task_doc_img_remove': '_onRemoveImage',
        },

        start: function () {
            this.$el.attr({
                contenteditable: this.mode === 'edit' ? 'true' : 'false',
                role: 'textbox',
                'aria-multiline': 'true',
            });
            if (this.attrs.placeholder && !this.value) {
                this.$el.attr('data-placeholder', this.attrs.placeholder);
            }
            return this._super.apply(this, arguments);
        },

        _render: function () {
            this.$el.html(this.value || '');
            this._decorateImages();
        },

        getFocusableElement: function () {
            return this.$el;
        },

        _getCleanHtml: function () {
            var $clone = this.$el.clone();
            $clone.find('.o_erp_task_doc_img_remove').remove();
            $clone.find('.o_erp_task_doc_img_wrap').each(function () {
                var $wrap = $(this);
                var $img = $wrap.children('img').first();
                if ($img.length) {
                    $wrap.replaceWith($img);
                } else {
                    $wrap.remove();
                }
            });
            var html = ($clone.html() || '').trim();
            return html || false;
        },

        _getValue: function () {
            return this._getCleanHtml();
        },

        _decorateImages: function () {
            this.$el.find('img').each(function () {
                var $img = $(this);
                if ($img.parent().hasClass('o_erp_task_doc_img_wrap')) {
                    return;
                }
                var $wrap = $('<span class="o_erp_task_doc_img_wrap" contenteditable="false"/>');
                $img.replaceWith($wrap);
                $wrap.append($img);
                var removeTitle = _t('Remove screenshot');
                var $btn = $('<button/>', {
                    type: 'button',
                    class: 'o_erp_task_doc_img_remove',
                    title: removeTitle,
                    'aria-label': removeTitle,
                    contenteditable: 'false',
                }).append($('<i/>', {class: 'fa fa-times'}));
                $wrap.append($btn);
            });
            this.$el.toggleClass('o_erp_task_doc_has_image', !!this.$el.find('img').length);
        },

        _persistLineIfNeeded: function () {
            var parent = this.getParent();
            while (parent && typeof parent._saveLine !== 'function') {
                parent = parent.getParent && parent.getParent();
            }
            if (parent && parent._shouldAutoPersist && parent._shouldAutoPersist()) {
                return parent._saveLine(this.dataPointID);
            }
            return Promise.resolve();
        },

        _onInput: function () {
            this._doDebouncedAction();
        },

        _onBlur: function () {
            this._doAction();
        },

        _onKeydown: function (ev) {
            ev.stopPropagation();
        },

        _onRemoveImage: function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var $wrap = $(ev.currentTarget).closest('.o_erp_task_doc_img_wrap');
            $wrap.remove();
            this.$el.toggleClass('o_erp_task_doc_has_image', !!this.$el.find('img').length);
            var value = this._getCleanHtml();
            var self = this;
            var changes = {};
            changes[this.name] = value;
            this.trigger_up('field_changed', {
                dataPointID: this.dataPointID,
                changes: changes,
                viewType: this.viewType,
                onSuccess: function () {
                    self._persistLineIfNeeded();
                },
            });
        },

        _onImageClick: function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            var source = $(ev.currentTarget).attr('src');
            if (!source) {
                return;
            }
            new Dialog(this, {
                title: _t('Image Preview'),
                size: 'large',
                $content: $('<div class="o_erp_task_doc_image_preview"/>').append(
                    $('<img/>', {src: source, alt: _t('Screenshot preview')})
                ),
            }).open();
        },

        _onPaste: function (ev) {
            var clipboard = ev.originalEvent && ev.originalEvent.clipboardData;
            if (!clipboard || !clipboard.items) {
                return;
            }
            for (var i = 0; i < clipboard.items.length; i++) {
                var item = clipboard.items[i];
                if (item.type && item.type.indexOf('image/') === 0) {
                    var file = item.getAsFile();
                    if (file) {
                        ev.preventDefault();
                        this._insertImage(file);
                    }
                    return;
                }
            }
        },

        _insertImage: function (file) {
            var self = this;
            var reader = new FileReader();
            reader.onload = function (event) {
                $('<img/>', {
                    src: event.target.result,
                    alt: file.name || 'Pasted image',
                }).appendTo(self.$el);
                self._decorateImages();
                self._doAction();
            };
            reader.readAsDataURL(file);
        },
    });

    registry.add('erp_task_doc_screenshot', ErpTaskDocScreenshot);

    return {
        ErpTaskDocClipAttach: ErpTaskDocClipAttach,
        ErpTaskDocScreenshot: ErpTaskDocScreenshot,
    };
});
