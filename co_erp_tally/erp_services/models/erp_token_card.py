# -*- coding: utf-8 -*-
"""Small designed PNG card (WhatsApp token) — header, subtitle, label/value rows, footer."""
import io
import os

_FONT_DIRS = (
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "C:/Windows/Fonts",
)


def _font(size, bold=False):
    from PIL import ImageFont
    names = ("DejaVuSans-Bold.ttf", "arialbd.ttf") if bold else ("DejaVuSans.ttf", "arial.ttf")
    for folder in _FONT_DIRS:
        for name in names:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def _round_rect(draw, box, radius, fill):
    """rounded_rectangle needs Pillow 8.2+; older Pillow gets a plain rectangle."""
    if hasattr(draw, "rounded_rectangle"):
        draw.rounded_rectangle(box, radius=radius, fill=fill)
    else:
        draw.rectangle(box, fill=fill)


def _text_len(draw, text, font):
    """textlength needs Pillow 8.0+; older Pillow uses textsize."""
    if hasattr(draw, "textlength"):
        return draw.textlength(text, font=font)
    return draw.textsize(text, font=font)[0]


def _wrap(draw, text, font, width):
    """Word-wrap to width; line breaks in the text start a new line (a blank line stays blank)."""
    lines = []
    for paragraph in (text or "").split("\n"):
        words = paragraph.split()
        if not words:
            if lines:
                lines.append("")
            continue
        cur = ""
        for word in words:
            trial = (cur + " " + word).strip()
            if _text_len(draw, trial, font) <= width or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    while lines and lines[-1] == "":
        lines.pop()
    return lines or [""]


def render_letter_card(greeting, intro, rows, closing, sign_lines, whatsapp=""):
    """PNG in the same layout as the client email: greeting, intro, label/value table, closing, regards."""
    from PIL import Image, ImageDraw

    # Compact layout: narrower card, smaller type, tight rows, zebra lines.
    s = 2
    width = 500 * s
    pad = 18 * s
    label_w = 108 * s
    f_text = _font(13 * s)
    f_label = _font(12 * s, bold=True)
    f_value = _font(13 * s)
    f_green = _font(13 * s, bold=True)
    green = (22, 163, 74)
    zebra = (246, 248, 249)

    ink = (33, 37, 41)
    label_c = (138, 147, 155)
    line_c = (226, 230, 234)
    teal = (31, 143, 134)

    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    text_w = width - 2 * pad
    # label column wide enough for the longest label (e.g. "Outstanding Amount"), within limits
    longest = max([_text_len(probe, label, f_label) for label, value in rows if value] or [0])
    label_w = max(label_w, min(int(longest) + 18 * s, 190 * s))
    value_w = text_w - label_w - 12 * s

    def para(text):
        return _wrap(probe, text, f_text, text_w) if text else []

    blocks_top = [para(greeting), para(intro)]
    table = [(label, _wrap(probe, value, f_value, value_w)) for label, value in rows if value]
    blocks_bottom = [para(closing)]
    # WhatsApp number in green bold, on the closing line when it fits, else on its own line.
    wa_text = ("WhatsApp: %s" % whatsapp) if whatsapp else ""
    wa_inline = False
    if wa_text and blocks_bottom[0]:
        last = blocks_bottom[0][-1]
        wa_inline = _text_len(probe, last + "  ", f_text) + _text_len(probe, wa_text, f_green) <= text_w
    # "Regards, Company" on one line.
    sign = para(" ".join(ln for ln in sign_lines if ln))

    text_lh = 19 * s
    para_gap = 7 * s
    row_lh = 18 * s
    row_pad = 5 * s

    height = 6 * s + pad
    for block in blocks_top:
        height += len(block) * text_lh + para_gap
    for _label, vals in table:
        height += len(vals) * row_lh + 2 * row_pad
    height += para_gap
    for block in blocks_bottom:
        height += len(block) * text_lh + para_gap
    if wa_text and not wa_inline:
        height += text_lh
    height += len(sign) * text_lh + pad

    img = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 6 * s], fill=teal)

    y = 6 * s + pad
    for block in blocks_top:
        for line in block:
            d.text((pad, y), line, font=f_text, fill=ink)
            y += text_lh
        y += para_gap
    d.line([pad, y, width - pad, y], fill=line_c, width=s)
    for index, (label, vals) in enumerate(table):
        row_h = len(vals) * row_lh + 2 * row_pad
        if index % 2 == 0:
            d.rectangle([pad, y + 1, width - pad, y + row_h], fill=zebra)
        y += row_pad
        d.text((pad + 8 * s, y + 1 * s), label, font=f_label, fill=label_c)
        for val in vals:
            d.text((pad + label_w + 8 * s, y), val, font=f_value, fill=ink)
            y += row_lh
        y += row_pad
        d.line([pad, y, width - pad, y], fill=line_c, width=s)
    y += para_gap
    for block in blocks_bottom:
        for index, line in enumerate(block):
            d.text((pad, y), line, font=f_text, fill=ink)
            if wa_inline and index == len(block) - 1:
                x = pad + _text_len(d, line + "  ", f_text)
                d.text((x, y), wa_text, font=f_green, fill=green)
            y += text_lh
        if wa_text and not wa_inline:
            d.text((pad, y), wa_text, font=f_green, fill=green)
            y += text_lh
        y += para_gap
    for line in sign:
        d.text((pad, y), line, font=f_text, fill=ink)
        y += text_lh

    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def render_token_card(title, badge="", subtitle="", rows=None, footer="", highlight=None):
    """Return PNG bytes.

    rows: list of (label, value). highlight: optional (label, value) shown as a big amount strip.
    """
    from PIL import Image, ImageDraw

    s = 2
    width = 560 * s
    pad = 24 * s
    label_w = 130 * s
    f_title = _font(24 * s, bold=True)
    f_sub = _font(16 * s, bold=True)
    f_label = _font(13 * s, bold=True)
    f_value = _font(14 * s)
    f_big = _font(22 * s, bold=True)
    f_foot = _font(12 * s)

    teal = (31, 143, 134)
    teal_dark = (22, 104, 98)
    ink = (33, 37, 41)
    muted = (108, 117, 125)
    line_c = (226, 232, 236)
    soft = (232, 245, 243)

    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    badge_w = (_text_len(probe, badge, f_label) + 20 * s) if badge else 0
    title_lines = _wrap(probe, title or "", f_title, width - 2 * pad - badge_w - 10 * s)
    sub_lines = _wrap(probe, subtitle, f_sub, width - 2 * pad) if subtitle else []
    value_w = width - 2 * pad - label_w
    body_rows = [(label, _wrap(probe, value, f_value, value_w)) for label, value in (rows or []) if value]

    title_line_h = 32 * s
    head_h = max(74 * s, 2 * 21 * s + len(title_lines) * title_line_h)
    sub_line_h = 23 * s
    row_line_h = 21 * s
    row_gap = 10 * s
    big_h = 58 * s if highlight else 0
    foot_h = 40 * s
    body_h = pad + len(sub_lines) * sub_line_h + (12 * s if sub_lines else 0) + big_h
    for _label, vals in body_rows:
        body_h += len(vals) * row_line_h + row_gap
    height = head_h + body_h + foot_h

    img = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(img)

    d.rectangle([0, 0, width, head_h], fill=teal)
    y = 21 * s
    for line in title_lines:
        d.text((pad, y), line, font=f_title, fill=(255, 255, 255))
        y += title_line_h
    if badge:
        bx = width - pad - badge_w
        _round_rect(d, [bx, 24 * s, bx + badge_w, 50 * s], 13 * s, teal_dark)
        d.text((bx + 10 * s, 29 * s), badge, font=f_label, fill=(255, 255, 255))

    y = head_h + pad
    for line in sub_lines:
        d.text((pad, y), line, font=f_sub, fill=ink)
        y += sub_line_h
    if sub_lines:
        y += 4 * s
        d.line([pad, y, width - pad, y], fill=line_c, width=s)
        y += 8 * s

    if highlight:
        _round_rect(d, [pad, y, width - pad, y + 46 * s], 8 * s, soft)
        d.text((pad + 14 * s, y + 15 * s), highlight[0], font=f_label, fill=teal_dark)
        val_w = _text_len(d, highlight[1], f_big)
        d.text((width - pad - 14 * s - val_w, y + 9 * s), highlight[1], font=f_big, fill=teal_dark)
        y += big_h

    for label, vals in body_rows:
        d.text((pad, y + 1 * s), label, font=f_label, fill=muted)
        for val in vals:
            d.text((pad + label_w, y), val, font=f_value, fill=ink)
            y += row_line_h
        y += row_gap

    fy = height - foot_h
    d.rectangle([0, fy, width, height], fill=(244, 247, 248))
    d.line([0, fy, width, fy], fill=line_c, width=s)
    d.text((pad, fy + 12 * s), footer or "", font=f_foot, fill=muted)

    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()
