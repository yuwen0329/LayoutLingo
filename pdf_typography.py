"""Column-local layout of translated CJK prose in a fixed PDF canvas."""
from dataclasses import dataclass
from statistics import median
import re

import pymupdf as pdf

HAN = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7a3]")
NO_START = frozenset("，、。！？：；）］｝〉》」』】〕〗…％,.!?;:)]}%”’")
NO_END = frozenset("（［｛〈《「『【〔〖([{“‘")


def fixed_notation(block):
    """Identify isolated identifiers and equation fragments, not running prose."""
    s = block.text.strip()
    if re.fullmatch(r"[A-Za-z]+\d*\s*\([°][CF]\)", s) or re.fullmatch(r"\((?:hrs?|min|sec|kg|mm|cm|kWh|°[CF])\)", s):
        return True
    if len(block.lines) > 1:
        return False
    if len(s) == 1 and s.isalpha() and not HAN.search(s):
        return True
    if len(s) > 42 or HAN.search(s):
        return False
    if block.size < 6.5 and len(s) <= 20:
        return True
    if any(0xE000 <= ord(c) <= 0xF8FF for c in s):
        return True
    if s.startswith(("http://", "https://")) or re.fullmatch(r"\{[^{}]+\}", s):
        return True
    if block.flags & pdf.TEXT_FONT_ITALIC and re.fullmatch(r"[^\W\d_]{1,2}(?:\s+[^\W\d_]{1,2})*", s):
        return True
    # Uppercase or mixed-case variable names with an optional unit suffix.
    if not block.flags & pdf.TEXT_FONT_BOLD and re.fullmatch(r"[A-Z][A-Z0-9.]{1,5}", s) and (
            len(s) < 4 or re.search(r"(?:[BCDFGHJKLMNPQRSTVWXYZ]{3}|[.0-9])", s)
            or s in {"HVAC", "ASHRAE", "IEEE", "ASME"}):
        return True
    if re.fullmatch(r"(?:[A-Za-z]+[a-z][A-Z][A-Za-z]*|[A-Z]{2,}[a-z]+)(?:\s*\([°\w/%]+\))?", s):
        return True
    if re.fullmatch(r"[A-Za-z]+\s+(?:API|SDK|CPU|GPU)", s):
        return True
    # Fragments of a formula may arrive as e.g. '(RTF', ')(SCH )(LatentRatio)'.
    return bool(re.fullmatch(r"[(),\s]*[A-Z](?:[A-Z.,()=\s]|[a-z](?=[a-zA-Z]*\)))*", s)
                and any(c in s for c in "()=,"))


def wrap(text, font, width, indent=0):
    """Widths in em units. Keep closing marks off the next line and opening marks off its end."""
    yield from wrap_measured(measure_paragraphs(text, font), width, indent)


def measure_paragraphs(text, font):
    for paragraph in text.expandtabs(4).split("\n"):
        yield paragraph, font.char_lengths(paragraph, fontsize=1) if paragraph else ()


def wrap_measured(paragraphs, width, indent=0):
    for paragraph, widths in paragraphs:
        yield from _wrap_paragraph(paragraph, widths, width, indent)


def _wrap_paragraph(paragraph, widths, width, indent):
    if not paragraph:
        yield ""
        return
    start = 0
    while start < len(paragraph):
        available = width - (indent if start == 0 else 0)
        end, last, used = start, start, 0
        while end < len(paragraph) and used + widths[end] <= available + 1e-5:
            char = paragraph[end]
            used += widths[end]
            end += 1
            following = paragraph[end:end + 1]
            if (char not in NO_END and following not in NO_START and
                    (char.isspace() or char in "-/" or ord(char) >= 0x2E80 or
                     (following and ord(following) >= 0x2E80))):
                last = end
        if end < len(paragraph):
            if last > start:
                end = last
            elif end > start + 1 and (paragraph[end] in NO_START or paragraph[end-1] in NO_END):
                end -= 1
        end = max(start + 1, end)
        yield paragraph[start:end].rstrip()
        start = end
        while start < len(paragraph) and paragraph[start].isspace():
            start += 1


@dataclass
class Composition:
    rows: list  # (text, x, baseline), in page coordinates
    size: float


def _body(block, text):
    return (block.direction == (1, 0) and block.size >= 6.5 and
            not block.flags & pdf.TEXT_FONT_BOLD and block.box.width >= 14 * block.size
            and len(block.text) >= 30 and HAN.search(text)
            and (len(block.lines) >= 4 or not re.match(r"^(?:Fig(?:ure)?\.?|Table)\s*\d", block.text, re.I)))


def _continues(a, b):
    size = a.size
    return (abs(a.size - b.size) < .05 * size and a.color == b.color
            and abs(a.box.x0 - b.box.x0) < .55 * size
            and abs(a.box.x1 - b.box.x1) < 1.55 * size
            and -.35 * size <= b.box.y0 - a.box.y1 <= .75 * size)


def _paragraphs(run):
    """Preserve actual indents and paragraph endings, join artificial PDF block boundaries."""
    paragraphs = []
    previous = None
    for block, text in run:
        indent = max(0, block.lines[0].x0 - block.box.x0)
        new = previous is None or indent > .65 * block.size
        if previous is not None and not new:
            short = previous.box.x1 - previous.lines[-1].x1 > 1.7 * block.size
            new = short or bool(re.search(r"[.!?。！？][”’\])]*$", previous.text))
        for n, line in enumerate(text.split("\n")):
            if new or n:
                paragraphs.append((line, min(indent, 1.8 * block.size) if not n else 0))
            else:
                old, offset = paragraphs[-1]
                glue = " " if old and line and old[-1].isascii() and line[0].isascii() else ""
                paragraphs[-1] = (old + glue + line, offset)
        previous = block
    return paragraphs


def _compose(run, font):
    """Fit each column section as a unit. Do not stretch individual words to fill it."""
    first = run[0][0]
    boxes = [line for block, _ in run for line in block.lines]
    if len(boxes) < 3:
        return None
    x0 = min(b.x0 for b in boxes)
    # Ignore occasional glyph runs that include excess trailing space or spill into a gutter.
    full = [b.x1 for b in boxes if b.width >= .82 * first.box.width]
    if not full:
        return None
    width = median(full) - x0
    top, bottom = first.box.y0, run[-1][0].box.y1
    height = bottom - top
    paragraphs = [(tuple(measure_paragraphs(text, font)), indent)
                  for text, indent in _paragraphs(run)]
    best = None
    # Limit variation in type size. Shorter Chinese can use the space lost to
    # the removed English line breaks, while retaining normal leading.
    for step in range(20, -17, -2):
        size = first.size * (1 + step / 100)
        if size < 6:
            continue
        rows = []
        for i, (para, indent) in enumerate(paragraphs):
            for j, value in enumerate(wrap_measured(para, width / size, indent / size)):
                rows.append((value, indent if j == 0 else 0, i))
        if not rows:
            return None
        lines = len(rows)
        gap = .32 * size if len(paragraphs) > 1 else 0
        available = height - 1.07 * size - gap * (len(paragraphs) - 1)
        advance = min(1.60 * size, available / max(1, lines - 1))
        if advance < 1.24 * size:
            continue
        used = 1.07 * size + advance * (lines - 1) + gap * (len(paragraphs) - 1)
        # Balance consistent rhythm, type size and how close the last line
        # sits to its source baseline. Avoid a stranded single-character line.
        cost = (abs(advance / size - 1.415) * 1.5 + abs(step - 10) * .019
                + max(0, (height - used) / height - .024) * 5)
        cost += sum(.14 for j, (s, _, num) in enumerate(rows) if j and num == rows[j-1][2] and len(s.strip()) == 1)
        if best is None or cost < best[0]:
            output = [(s, x0 + dx, top + .88 * size + j * advance + n * gap)
                      for j, (s, dx, n) in enumerate(rows)]
            best = cost, Composition(output, size)
    return best[1] if best else None


def compose_columns(pairs, all_blocks, font, separated):
    """Plan before redaction. Never expand a paragraph through another object or table rule."""
    runs = []
    candidates = sorted(((b,t) for b,t in pairs if _body(b,t)), key=lambda pair: pair[0].box.y0)
    for block, text in candidates:
        for run in reversed(runs):
            prev = run[-1][0]
            if _continues(prev, block) and not separated(prev.lines[-1], block.lines[0]):
                run.append((block, text))
                break
        else:
            runs.append([(block, text)])
    planned = {}
    for run in runs:
        region = pdf.Rect(run[0][0].box)
        ids = {id(b) for b, _ in run}
        for block, _ in run[1:]:
            region |= block.box
        inset = region + (1, 1.5, -1, -1.5)
        # Irregular last lines often wrap around an inline equation. Stay in
        # their original footprints rather than reflowing across the equation.
        if any(id(b) not in ids and inset.intersects(b.box) for b in all_blocks):
            continue
        layout = _compose(run, font)
        if layout:
            planned.update({id(b): None for b, _ in run})
            planned[id(run[0][0])] = layout
    return planned
