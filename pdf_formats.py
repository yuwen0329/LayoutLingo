"""Offline PDF extraction, replacement in the source layout, and text export."""

from __future__ import annotations

import re
from bisect import bisect_left
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from math import atan2, degrees
from threading import RLock

import pymupdf as pdf

from pdf_typography import compose_columns, fixed_notation, measure_paragraphs, wrap as _wrap, wrap_measured


# MuPDF does not support concurrent use from request-handler threads.
_LOCK = RLock()
_NO_TEXT = "PDF 沒有可替換的文字，可能是掃描檔。請先用 OCR 轉成 Word 或純文字。"
_MISMATCH = "原文與譯文的段落數不符，請重新翻譯。"
_INK = (0.09, 0.15, 0.22)
_MUTED = (0.30, 0.36, 0.44)
_RULE = (0.81, 0.86, 0.88)
_ACCENT = (0.00, 0.42, 0.39)


@contextmanager
def _open(data: bytes):
    try:
        source = pdf.open(stream=data, filetype="pdf")
    except (RuntimeError, ValueError, pdf.FileDataError) as exc:
        raise ValueError("無法讀取 PDF，請確認檔案完整且格式正確。") from exc
    with source:
        if not source.is_pdf:
            raise ValueError("無法讀取 PDF，請確認檔案格式正確。")
        if source.needs_pass:
            raise ValueError("PDF 已加密，請先移除密碼再翻譯。")
        if not source.page_count:
            raise ValueError(_NO_TEXT)
        if source.is_form_pdf:
            raise ValueError("這份 PDF 含有表單欄位或簽章，請先另存靜態 PDF 副本再翻譯。")
        if source.has_annots():
            # Make annotation appearances part of the in-memory page. Otherwise
            # extracting the original and rendering its copy can disagree.
            source.bake(annots=True, widgets=False)
        yield source


@dataclass
class _Block:
    text: str
    box: pdf.Rect
    lines: list[pdf.Rect]
    size: float
    color: tuple
    flags: int
    direction: tuple
    alignment: str = "left"


def _join(lines):
    """Join a wrapped paragraph while avoiding spaces between CJK characters."""
    value = lines[0]
    for line in lines[1:]:
        if (re.search(r"https?://\S+[-/]$", value, re.I)
                and re.match(r"[\w.~%+]+[-/]", line)):
            # Preserve hard hyphens and keep wrapped URL paths out of MT.
            value += line
        elif re.search(r"[a-zA-Z]-$", value) and line[0].islower():
            value = value[:-1] + line
        else:
            value += ("" if ord(value[-1]) >= 0x2E80 and ord(line[0]) >= 0x2E80 else " ") + line
    return value


def _rules(page):
    """Index horizontal table rules, including borders of filled rectangles."""
    rules = []
    for path in page.get_cdrawings():
        for item in path["items"]:
            if item[0] == "re":
                x0, y0, x1, y1 = item[1]
                rules.extend(((y0, x0, x1), (y1, x0, x1)))
            elif item[0] == "l":
                (x0, y0), (x1, y1) = item[1:3]
                if abs(y1 - y0) < 0.5:
                    rules.append((y0, min(x0, x1), max(x0, x1)))
    return sorted(rules)


def _separated(rules, above, below):
    start = bisect_left(rules, ((above.y0 + above.y1) / 2,))
    end = bisect_left(rules, ((below.y0 + below.y1) / 2,))
    return any(x0 < below.x1 and x1 > below.x0 for _, x0, x1 in rules[start:end])


def _group(page):
    """Keep table cells and adjacent columns separate even within a MuPDF block."""
    flags = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES & ~pdf.TEXT_PRESERVE_LIGATURES
    rules = _rules(page)
    for block in page.get_text("dict", flags=flags, sort=True)["blocks"]:
        lines = []
        for line in block.get("lines", []):
            # OCR under a scan is invisible. Replacing it with visible text
            # would put the translation over the original bitmap.
            spans = [s for s in line["spans"] if s.get("alpha", 255)]
            text = "".join(s["text"] for s in spans).strip()
            box = pdf.Rect(line["bbox"])
            if not text or box.is_empty or box.is_infinite:
                continue
            main = max(spans, key=lambda s: len(s["text"].strip()))
            if lines:
                _, prev, style, direction = lines[-1]
                size = style["size"]
                if (direction != (1, 0) or tuple(line["dir"]) != direction
                        or box.y0 < prev.y0 + 0.58 * prev.height
                        or box.y0 > prev.y1 + 0.6 * size
                        or abs(box.x0 - prev.x0) > 2.2 * size
                        or abs(main["size"] - size) > 0.15 * size
                        or main["color"] != style["color"]
                        or _separated(rules, prev, box)
                        or re.match(r"^(?:[•●▪◦]|\d+[.)]\s|[-–]\s)", text)):
                    yield lines
                    lines = []
            lines.append((text, box, main, tuple(line["dir"])))
        if lines:
            yield lines


def _blocks(page):
    for lines in _group(page):
        boxes = [line[1] for line in lines]
        box = pdf.Rect(boxes[0])
        for item in boxes[1:]:
            box |= item
        _, _, style, direction = lines[0]
        color = tuple(value / 255 for value in pdf.sRGB_to_rgb(style["color"]))
        yield _Block(_join([line[0] for line in lines]), box, boxes,
                     style["size"], color, style["flags"], direction)


def _reading_blocks(page):
    """Rejoin a justified line split into individual words by a PDF extractor."""
    blocks = list(_blocks(page))
    index = 0
    while index < len(blocks):
        first = blocks[index]
        end = index
        gap = None
        while end < len(blocks):
            word = blocks[end]
            if (word.direction != (1, 0) or len(word.lines) != 1 or word.flags != first.flags
                    or word.color != first.color or abs(word.size - first.size) > .1
                    or abs(word.box.y0 - first.box.y0) > .45
                    or not re.fullmatch(r"[A-Za-z]+[,.:;]?", word.text)):
                break
            if end > index:
                space = word.box.x0 - blocks[end - 1].box.x1
                if not .25 * first.size < space < 1.3 * first.size:
                    break
                if gap is not None and abs(space - gap) > .13 * first.size:
                    break
                gap = space
            end += 1
        if end - index >= 5:
            group = blocks[index:end]
            # Function words and regular spacing separate a sentence from
            # an arbitrary sequence of adjacent table cells.
            if sum(b.text in {"the", "an", "a", "this", "of", "in", "to", "and", "on", "for"}
                   for b in group) >= 2:
                region = first.box | group[-1].box
                yield _Block(" ".join(b.text for b in group), region, [region],
                             first.size, first.color, first.flags, first.direction)
                index = end
                continue
        yield first
        index += 1


def _aligned_blocks(page):
    # PDF text has coordinates rather than an alignment property. Repeated
    # edges reveal right-aligned numeric columns and centred table headings.
    blocks = list(_reading_blocks(page))
    left = Counter(round(b.box.x0) for b in blocks)
    right = Counter(round(b.box.x1) for b in blocks)
    middle = Counter(round((b.box.x0 + b.box.x1) / 2) for b in blocks)
    for block in blocks:
        box = block.box
        l_count, r_count = left[round(box.x0)], right[round(box.x1)]
        middle_count = middle[round((box.x0 + box.x1) / 2)]
        if r_count >= 3 and r_count > max(l_count, middle_count):
            block.alignment = "right"
        elif middle_count >= 3 and middle_count > max(l_count, r_count):
            block.alignment = "center"
    return blocks


def extract_pdf(data: bytes) -> list[str]:
    with _LOCK, _open(data) as source:
        text = [block.text for page in source for block in _reading_blocks(page)
                if not fixed_notation(block)]
        if not text or not any(s.replace("\ufffd", "").strip() for s in text):
            raise ValueError(_NO_TEXT)
        return text


def _fit(text, font, width, height, preferred):
    """Use the source size if possible and stop shrinking before text is illegible."""
    if ("\n" not in text and preferred <= height + .01
            and font.text_length(text, fontsize=preferred) <= width + .01):
        return [text], preferred
    minimum = min(6, preferred * 0.75)
    largest = min(preferred, height / 1.1)
    if largest <= 0 or largest < minimum - 0.001:
        return None
    paragraphs = tuple(measure_paragraphs(text, font))
    for index in range(13):
        size = largest - (largest - minimum) * index / 12
        if size <= 0 or size < minimum - 0.001:
            break
        lines = []
        for line in wrap_measured(paragraphs, width / size):
            lines.append(line)
            if (len(lines) * 1.18 - 0.08) * size > height + 0.01:
                break
            if font.text_length(line, fontsize=size) > width + 0.01:
                break
        else:
            return lines, size
    return None


def _redact(page, pairs):
    for block, _ in pairs:
        for box in block.lines:
            # Redaction deletes any intersecting glyph. Inset each strip to avoid
            # hitting ascenders and descenders on neighbouring lines.
            dx, dy = 0.02, box.height * 0.32
            if block.direction[0] == 0:
                dx, dy = box.width * 0.32, 0.02
            page.add_redact_annot(box + (dx, dy, -dx, -dy), fill=False, cross_out=False)
    page.apply_redactions(images=pdf.PDF_REDACT_IMAGE_NONE,
                          graphics=pdf.PDF_REDACT_LINE_ART_NONE)


def _dense_graphics(page):
    # A single plot can draw the same image tiles tens of thousands of times.
    # MuPDF's redaction filter may then spend minutes rewriting one page.
    return len(page.get_images()) >= 100 and page.read_contents().count(b" Do") >= 5000


def _replace(page, pairs, fonts, notes, overlays, all_blocks, fallback, report):
    """Remove just the changed glyphs; do not white out pictures, fills or rules."""
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    rules = _rules(page)
    planned = compose_columns(pairs, all_blocks, fonts["normal"],
                              lambda a, b: _separated(rules, a, b))
    if fallback or _dense_graphics(page):
        from pdf_fallback import remove_text
        report("retry")
        remove_text(page, pairs)
    else:
        report("redact")
        _redact(page, pairs)
    report("page")
    # TextWriter assumes symmetric crop margins. A fresh transparent layer
    # avoids baseline offsets for cropped pages and shifted media boxes.
    layer = page
    if page.cropbox != page.rect or page.mediabox != page.rect:
        layer = overlays.new_page(width=page.rect.width, height=page.rect.height)

    writers = {}
    for block, text in pairs:
        if id(block) in planned:
            layout = planned[id(block)]
            if layout is not None:
                key = (block.color, 0)
                if key not in writers:
                    writers[key] = pdf.TextWriter(page.rect, color=block.color)
                for value, x, y in layout.rows:
                    if value:
                        writers[key].append((x, y), value, font=fonts["normal"], fontsize=layout.size)
            continue
        box = block.box & page.rect
        if box.is_empty:
            continue
        angle = -degrees(atan2(block.direction[1], block.direction[0]))
        pivot = (box.tl + box.br) / 2
        if angle:
            rect = box * pdf.Matrix(angle)
            box = pdf.Rect(0, 0, rect.width, rect.height)
            box += (pivot.x - rect.width / 2, pivot.y - rect.height / 2) * 2
        is_bold = bool(block.flags & pdf.TEXT_FONT_BOLD)
        font = fonts["bold"] if is_bold and text.isascii() else fonts["normal"]
        # The embedded CJK face only has one weight. Stroke bold glyphs as well.
        mode = 2 if is_bold and not text.isascii() else 0
        layout = _fit(text, font, box.width, box.height, block.size)
        if layout is None:
            # Extremely long translations must never spill over adjacent cells.
            number = len(notes) + 1
            notes.append(f"[{number}]  {text}")
            label = f"[{number}]"
            lines = [label]
            size = min(block.size, box.height / 1.1, box.width / font.text_length(label, fontsize=1))
        else:
            lines, size = layout
        if angle:
            writer = pdf.TextWriter(page.rect, color=block.color)
        else:
            key = (block.color, mode)
            if key not in writers:
                writers[key] = pdf.TextWriter(page.rect, color=block.color)
            writer = writers[key]
        padding = (box.height - (len(lines) * 1.18 - 0.08) * size) / 2
        top = box.y0 + (padding if len(block.lines) == 1 else min(padding, 0.1 * size))
        for row, line in enumerate(lines):
            x = box.x0
            if not angle and block.alignment == "right" and len(block.lines) == 1:
                x = box.x1 - font.text_length(line, fontsize=size)
            elif not angle and len(block.lines) == 1 and (block.alignment == "center" or abs(pivot.x - page.rect.width / 2) < 3):
                x = pivot.x - font.text_length(line, fontsize=size) / 2
            writer.append((x, top + (0.88 + row * 1.18) * size), line, font=font, fontsize=size)
        if angle:
            writer.write_text(layer, morph=(pivot, pdf.Matrix(angle)), render_mode=mode)
    for (_, mode), writer in writers.items():
        writer.write_text(layer, render_mode=mode)
    if rotation:
        page.set_rotation(rotation)
    return layer is not page


def _apply_overlays(doc, overlays, page_numbers):
    # MuPDF caches a source-object map on the first import. Finish creating
    # every layer before importing any of them, so the map remains valid.
    for index, page_number in enumerate(page_numbers):
        page = doc[page_number]
        rotation = page.rotation
        page.set_rotation(0)
        if overlays[index].get_contents():
            page.show_pdf_page(page.rect, overlays, index)
        page.set_rotation(rotation)


def _pair_pages(source, translated, result):
    for index, page in enumerate(translated):
        original = source[index]
        width, height = page.rect.width, page.rect.height
        rotation = page.rotation
        if rotation:
            original.set_rotation(0)
            page.set_rotation(0)
        sheet = result.new_page(width=2 * width, height=height)
        for side, doc in enumerate((source, translated)):
            if doc[index].get_contents():
                area = pdf.Rect(side * width, 0, (side + 1) * width, height)
                sheet.show_pdf_page(area, doc, index, rotate=-rotation)


def _save(doc):
    return doc.tobytes(garbage=3, deflate=True)


def preview_page(data, index, original=None):
    """Rasterize the final saved PDF so preview never depends on browser PDF plug-ins."""
    with _LOCK, _open(data) as doc:
        if not 0 <= index < len(doc):
            raise ValueError("找不到此頁面。")
        page = doc[index]
        scale = min(3.0, 1800 / max(page.rect.width, page.rect.height, 1))
        pixels = page.get_pixmap(matrix=pdf.Matrix(scale, scale), alpha=False)
        extra = 0
        if original is not None:
            with _open(original) as source:
                extra = max(0, len(doc) - len(source))
        return pixels.tobytes("png"), len(doc), extra


def render_pdf(data: bytes, translations: list[str], bilingual: bool, *,
               fallback_pages=(), progress=None) -> bytes:
    """Keep page geometry. In bilingual mode place the untouched page on the left."""
    with _LOCK, _open(data) as source, pdf.open() as translated, pdf.open() as overlays:
        # Copy page content without document actions, file attachments, or forms.
        translated.insert_pdf(source, links=False, annots=False, widgets=False)
        fonts = {"normal": pdf.Font("cjk"), "bold": pdf.Font("hebo")}
        index, notes, overlay_pages = 0, [], []
        total = len(translated)

        def report(stage):
            if progress:
                progress(stage, number, total)

        for number, page in enumerate(translated, 1):
            report("page")
            pairs = []
            blocks = _aligned_blocks(page)
            for block in blocks:
                if fixed_notation(block):
                    continue
                if index >= len(translations):
                    raise ValueError(_MISMATCH)
                text = translations[index].strip()
                index += 1
                if text != block.text:
                    pairs.append((block, text))
            if pairs and _replace(page, pairs, fonts, notes, overlays, blocks,
                                  number in fallback_pages, report):
                overlay_pages.append(page.number)
        if not index:
            raise ValueError(_NO_TEXT)
        if index != len(translations):
            raise ValueError(_MISMATCH)
        report("save")
        _apply_overlays(translated, overlays, overlay_pages)
        with pdf.open() as paired:
            if bilingual:
                _pair_pages(source, translated, paired)
            result = paired if bilingual else translated
            if notes:
                _flow(result, [], notes, False, "延伸譯文")
            return _save(result)


def _flow(doc, originals, translations, bilingual, title=""):
    """Paginate plain text in one column, or aligned rows across two columns."""
    font = pdf.Font("cjk")
    margin, size, leading = 43, 11, 18
    width, height = pdf.paper_size("a4")
    column = width / 2 - margin - 14 if bilingual else width - 2 * margin
    left = [margin, width / 2 + 14] if bilingual else [margin]
    top, bottom = 74 if bilingual or title else 50, height - 48
    y, writers, page = bottom + 1, [], None

    def finish():
        for writer in writers:
            if not writer.text_rect.is_empty:
                writer.write_text(page)

    for index, text in enumerate(translations):
        cells = [originals[index], text] if bilingual else [text]
        lines = [list(_wrap(cell, font, column / size)) for cell in cells]
        rows = max(map(len, lines))
        if rows * leading <= bottom - top and y + (rows - 1) * leading > bottom:
            y = bottom + 1
        for row in range(rows):
            if y > bottom:
                finish()
                page = doc.new_page(width=width, height=height)
                writers = [pdf.TextWriter(page.rect, color=c)
                           for c in ([_MUTED, _INK] if bilingual else [_INK])]
                if bilingual or title:
                    header = pdf.TextWriter(page.rect, color=_ACCENT)
                    for x, label in zip(left, ["原文", "譯文"] if bilingual else [title]):
                        header.append((x, 40), label, font=font, fontsize=11)
                    header.write_text(page)
                    page.draw_line((margin, 51), (width - margin, 51), color=_RULE, width=0.65)
                if bilingual:
                    page.draw_line((width / 2, 62), (width / 2, bottom + 6), color=_RULE, width=0.45)
                page.insert_text((width - margin - 12, height - 22), str(page.number + 1),
                                 fontsize=9, color=_MUTED)
                y = top
            for cell, writer, x in zip(lines, writers, left):
                if row < len(cell) and cell[row]:
                    writer.append((x, y), cell[row], font=font, fontsize=size)
            y += leading
        y += 9
    finish()


def build_pdf(originals: list[str], translations: list[str], bilingual: bool) -> bytes:
    if len(originals) != len(translations):
        raise ValueError(_MISMATCH)
    if not translations:
        raise ValueError("沒有可匯出的譯文。")
    with _LOCK, pdf.open() as doc:
        _flow(doc, originals, translations, bilingual)
        doc.subset_fonts()
        return _save(doc)
