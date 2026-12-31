"""Conservative inline typography for machine-translated Chinese prose."""

import re


_HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
_SPACES = " \u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u200b\u202f\u205f\u3000"
_GAP = re.compile(rf"(?<=\S)[{_SPACES}]+(?=\S)")
_PROTECTED = re.compile(
    r"(?:https?://|ftp://|www\.)[^\s<>，。；！？「」『』【】]+"
    r"|\x60[^\x60\r\n]+\x60|\$[^$\r\n]+\$|\\\([^\r\n]*?\\\)|\\\[[^\r\n]*?\\\]",
    re.IGNORECASE,
)
_PAIRS = re.compile(r"\(([^()\r\n]{1,200})\)|“([^“”\r\n]{1,200})”")
_PUNCTUATION = re.compile(r"[,.;:!?]")
_FULLWIDTH = str.maketrans(",.;:!?", "，。；：！？")
_MARKS = "，。；：！？、"
_OPEN = "（【《〈「『"
_CLOSE = "）】》〉」』"
_SENTENCE_END = re.compile(
    r"(?:\d|[)\]%％]|\d[\u00a0\u202f ]*(?:[°℃℉]|°[CF]|[kMGmµμ]?(?:W|Wh|J|Pa|Hz|V|A|g|m|s|L)|K))$"
)


def _neighbor(text, index, step):
    while 0 <= index < len(text):
        if text[index] not in _SPACES:
            return text[index]
        index += step
    return ""


def _pair(match):
    """Keep formula grouping, English citations and numbered references intact."""
    body, quote = match.groups()
    if quote is not None:
        return "「" + quote + "」" if _HAN.search(quote) else match[0]
    before = _neighbor(match.string, match.start() - 1, -1)
    abbreviation = _HAN.fullmatch(before) and re.fullmatch(r" *[A-Z][A-Z0-9-]{1,12} *", body)
    if (_HAN.search(body) or abbreviation) and not re.search(r"[=+*/^<>±×÷∑∫≤≥]", body):
        return "（" + body + "）"
    return match[0]


def _punctuation(match):
    text, mark = match.string, match[0]
    left = _neighbor(text, match.start() - 1, -1)
    right = _neighbor(text, match.end(), 1)
    cjk_left = bool(left and (_HAN.fullmatch(left) or left in _CLOSE))
    cjk_right = bool(right and (_HAN.fullmatch(right) or right in _OPEN))
    if mark == ".":
        # Don't change decimal points, English abbreviations, file extensions or ellipses.
        if left == "." or right == ".":
            return mark
        if right and right.isascii() and right.isalnum() and text[match.end()] == right:
            return mark
        if cjk_left:
            return "。"
        if not right or right.isspace() or cjk_right:
            nearby = text[max(0, match.start() - 80):match.start()].rstrip(_SPACES)
            if _HAN.search(nearby) and _SENTENCE_END.search(nearby):
                return "。"
        return mark
    if not (cjk_left or cjk_right) or right == "=" or left == "=":
        return mark
    return mark.translate(_FULLWIDTH)


def _spacing(match):
    left = match.string[match.start() - 1]
    right = match.string[match.end()]
    if left in _MARKS + _OPEN or right in _MARKS + _CLOSE:
        return ""
    if (_HAN.fullmatch(left) or left in _CLOSE) and (_HAN.fullmatch(right) or right in _OPEN):
        return ""
    return match[0]


def _prose(text):
    if not _HAN.search(text):
        return text
    # Innermost brackets and quotes can overlap, as in (中文(簡體)).
    # Only ASCII parentheses and curly quotes can be replaced, never reintroduced.
    while True:
        normalized = _PAIRS.sub(_pair, text)
        if normalized == text:
            break
        text = normalized
    text = _PUNCTUATION.sub(_punctuation, text)
    return _GAP.sub(_spacing, text)


def clean_cjk_text(text: str) -> str:
    """Tidy prose without joining lines, removing indentation or rewriting technical spans."""
    if not _HAN.search(text):
        return text
    output = []
    for line in text.splitlines(keepends=True):
        start = 0
        for match in _PROTECTED.finditer(line):
            output.extend((_prose(line[start:match.start()]), match[0]))
            start = match.end()
        output.append(_prose(line[start:]))
    return "".join(output)
