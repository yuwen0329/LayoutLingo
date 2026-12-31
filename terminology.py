"""Resolve domain-specific terms before sending a sentence to the local model."""
import re
from collections import Counter
from typing import NamedTuple

from domain_profiles import CATALOG, DOMAINS, resolve_domain


# Longer senses take priority at a shared start position. Never replace words
# in the translated Chinese by guesswork, since e.g. a real court case can occur
# in a technical paper too.
_CASE = r"(?:(?:refrigerated|refrigeration) )?(?:display )?case"
_COMMON = [
    (r"use[- ]cases?", "應用情境"),
    (r"case stud(?:y|ies)", "個案研究"),
    (r"(?:clinical|medical) case reports?", "病例報告"),
    (r"(?:medical|clinical|patient) cases?", "病例"),
    (r"(?:court|legal|criminal|civil) cases?", "案件"),
    (r"(?:phone|smartphone) cases?", "手機殼"),
    (r"test cases?", "測試案例"),
    (r"case[- ]sensitive", "區分大小寫"),
    (r"case[- ]insensitive", "不區分大小寫"),
    (r"lower case", "小寫"),
    (r"upper case", "大寫"),
    (r"in this case", "在這種情況下"),
    (r"in that case", "在那種情況下"),
    (r"in (?:most|the majority of) cases", "在大多數情況下"),
    (r"in some cases", "在某些情況下"),
    (r"in (?:such|these|those) cases", "在這些情況下"),
    (r"in (?:many|a number of) cases", "在許多情況下"),
    (r"in all cases", "在所有情況下"),
    (r"in rare cases", "在極少數情況下"),
    (r"case[- ]by[- ]case", "逐案"),
    (r"special cases?", "特例"),
    (r"(?:in )?cases? (?:where|in which)", "在下列情況下"),
    (r"in (?:either|both) cases?", "在這兩種情況下"),
    (r"in any case", "無論如何"),
    (r"just in case", "以防萬一"),
    (r"in (?:the )?case of", "若遇到"),
    (r"worst[- ]case(?: scenario)?", "最壞情況"),
    (r"best[- ]case(?: scenario)?", "最佳情況"),
    (r"base[- ]case", "基準情境"),
]
_REFRIGERATION = [
    (r"gr[ae]y[- ]box " + _CASE + r" models?", "冷藏展示櫃灰箱模型"),
    (r"gr[ae]y[- ]box models?", "灰箱模型"),
    (r"gr[ae]y[- ]box", "灰箱"),
    (r"rated sensible and latent " + _CASE + r" credits?", "展示櫃額定顯熱與潛熱抵減量"),
    (r"sensible and latent " + _CASE + r" credits?", "展示櫃顯熱與潛熱抵減量"),
    (r"rated sensible " + _CASE + r" credits?", "展示櫃額定顯熱抵減量"),
    (r"sensible " + _CASE + r" credits?", "展示櫃顯熱抵減量"),
    (r"latent " + _CASE + r" credits?", "展示櫃潛熱抵減量"),
    (r"open and closed " + _CASE + r"s?", "開放式與有門式展示櫃"),
    (r"closed and open " + _CASE + r"s?", "有門式與開放式展示櫃"),
    (r"low[- ]?temperature closed " + _CASE + r"s?", "低溫有門式展示櫃"),
    (r"open medium[- ]temperature " + _CASE + r"s?", "中溫開放式展示櫃"),
    (r"low[- ]?temperature " + _CASE + r"s?", "低溫展示櫃"),
    (r"medium[- ]temperature " + _CASE + r"s?", "中溫展示櫃"),
    (r"open " + _CASE + r"s?", "開放式展示櫃"),
    (r"closed " + _CASE + r"s?", "有門式展示櫃"),
    (_CASE + r" (?:air )?temperatures?", "櫃內溫度"),
    (_CASE + r" operating temperatures?", "展示櫃運轉溫度"),
    (_CASE + r" air", "櫃內空氣"),
    (_CASE + r" credits?", "展示櫃負荷抵減量"),
    (_CASE + r" loads?", "展示櫃冷負荷"),
    (_CASE + r" line[- ]?ups?", "展示櫃組"),
    (_CASE + r" precooling", "展示櫃預冷"),
    (_CASE + r" evaporators?", "展示櫃蒸發器"),
    (_CASE + r" models?", "冷藏展示櫃模型"),
    (r"(?:refrigerat(?:ed|ion) (?:display )?(?:cases?|cabinets?)|(?:food )?display cases?)", "冷藏展示櫃"),
    (r"refrigeration systems?", "冷凍冷藏系統"),
    (r"scroll booster systems?", "渦卷式增壓系統"),
    (r"air curtains?", "氣簾"),
    (r"supply air temperatures?", "送風溫度"),
    (r"return air temperatures?", "回風溫度"),
    (r"dew[- ]point temperatures?", "露點溫度"),
    (r"dry[- ]bulb temperatures?", "乾球溫度"),
    (r"cooling loads?", "冷負荷"),
    (r"sensible and latent heat", "顯熱與潛熱"),
    (r"sensible and latent interactions?", "顯熱與潛熱交互作用"),
    (r"sensible heat", "顯熱"),
    (r"latent heat", "潛熱"),
    (r"product temperatures?", "商品溫度"),
    (r"demand response", "需量反應"),
    (r"load flexibility", "負載調度彈性"),
    (r"fault detection and diagnostics?", "故障偵測與診斷"),
    (r"zone (?:air )?temperatures?", "空調區溫度"),
    (r"thermal zones?", "空調區"),
    (r"Python plug[- ]?ins?", "Python 外掛程式"),
    (r"EnergyPlus", "EnergyPlus"),
    (r"cases?", "展示櫃"),
]

def _pattern(rules):
    return re.compile(r"\b(?:" + "|".join(f"({regex})" for regex, _ in rules) + r")\b", re.I)


_COMMON_PATTERN = _pattern(_COMMON)
_CASE_PATTERN = _pattern(_REFRIGERATION)
_DEFAULT = ("refrigeration",)
_CURRENT_ADJECTIVE = re.compile(
    r"\s+(?:stud(?:y|ies)|research|work|paper|article|model|method|version|approach|state|"
    r"results?|data|system|practice|understanding|analysis|design|literature|technology)\b", re.I)
_OTHER = re.compile(r"\b(?:patients?|doctors?|diagnos\w*|hospitals?|clinical|diseases?|courts?|lawsuits?|"
                    r"judges?|lawyers?|defendants?|prosecutors?|litigation|museums?|exhibits?)\b", re.I)
_AMBIGUOUS = re.compile(r"(?:(?:open|closed|display|open and closed|closed and open) )?cases?", re.I)
_MARKER = re.compile(r"\{\s*(\d{1,3})\s*\}")
_NUMBER_SUFFIX = re.compile(r"(\{\s*\d{1,3}\s*\})\s*[号號](?![码碼])")


def _matches(text, scope):
    """Prefer the longest phrase, using the local field to break ties."""
    if scope == ("general",):
        return
    candidates = []
    for start, end, translations in CATALOG.terms.find(text):
        single = text[start:end].isalpha()
        if single and text[start:end].casefold() == "current" and _CURRENT_ADJECTIVE.match(text, end):
            continue
        for domain in (scope[:1] if single else scope):
            if domain in translations:
                candidates.append((start, end, translations[domain]))
                break
    for match in _COMMON_PATTERN.finditer(text):
        candidates.append((match.start(), match.end(), _COMMON[match.lastindex-1][1]))
    if "refrigeration" in scope:
        for match in _CASE_PATTERN.finditer(text):
            if _AMBIGUOUS.fullmatch(match[0]) and (scope[0] != "refrigeration" or _OTHER.search(text)):
                continue
            if scope[0] != "refrigeration" and match[0].isalpha():
                continue
            candidates.append((match.start(), match.end(), _REFRIGERATION[match.lastindex-1][1]))
    cursor = 0
    for start, end, term in sorted(candidates, key=lambda item: (item[0], -item[1])):
        if start >= cursor:
            yield start, end, term
            cursor = end


def term_boundary(text, cut, scope=_DEFAULT):
    """Keep multiword terms intact at the model's input length limit."""
    for start, end, _ in _matches(text[:cut + 110], scope):
        if 0 < start < cut < end:
            return start
    return cut


class Plan(NamedTuple):
    # Even positions retain the source, odd positions hold the exact translation.
    parts: tuple[str, ...]

    def masked(self):
        return "".join("{" + str(71+i//2) + "}" if i % 2 else s for i, s in enumerate(self.parts))

    def restore(self, text):
        found = Counter(int(m[1]) for m in _MARKER.finditer(text))
        if found != Counter(range(71, 71+len(self.parts)//2)):
            return None
        # Some outputs read a numeric placeholder as a serial number.
        text = _NUMBER_SUFFIX.sub(r"\1", text)
        return _MARKER.sub(lambda m: self.parts[2*(int(m[1])-71)+1], text)


def plan_terms(raw, scope=_DEFAULT):
    if "refrigeration" in scope and re.fullmatch(r"case credits?", raw, re.I):
        # Use the short form for stand-alone keywords and narrow labels.
        return Plan(("", "負荷抵減量", ""))
    parts = []
    cursor = 0
    for start, end, term in _matches(raw, scope):
        parts.extend((raw[cursor:start], term))
        cursor = end
    parts.append(raw[cursor:])
    return Plan(tuple(parts))


_LINKS = {"a": "", "an": "", "the": "", "and": "與", "or": "或", "of": "的", "in": "在",
          "is": "是", "are": "是", "to": "至", "for": "用於", "with": "與", "via": "透過"}


def translate_terms(phrases, step, scopes):
    """Batch masked sentences. If a term is dropped or duplicated, translate
    only unprotected spans of that sentence and insert the terms verbatim."""
    plans = [plan_terms(raw, scope) for raw, scope in zip(phrases, scopes, strict=True)]
    result = [None] * len(plans)
    pending, fallback = {}, []
    for i, plan in enumerate(plans):
        if len(plan.parts) == 1:
            pending[i] = phrases[i]
        elif _MARKER.search(phrases[i]) or all(
            not re.search("[A-Za-z]", t) or t.strip().casefold() in {"and", "or", "a", "an", "the"}
            for t in plan.parts[::2]
        ):
            fallback.append(i)
        else:
            pending[i] = plan.masked()
    for i, text in zip(pending, step(list(pending.values()), 0, .9)):
        result[i] = text if len(plans[i].parts) == 1 else plans[i].restore(text)
        if result[i] is None:
            fallback.append(i)

    spans = {}
    for i in fallback:
        for part in plans[i].parts[::2]:
            raw = part.strip()
            if raw and re.search("[A-Za-z]", raw) and raw.casefold() not in _LINKS and not _MARKER.fullmatch(raw):
                spans[raw] = None
    spans = dict(zip(spans, step(list(spans), .9, 1), strict=True))
    for i in fallback:
        chunks = []
        for j, part in enumerate(plans[i].parts):
            raw = part.strip()
            if j % 2 == 0 and raw:
                part = part.replace(raw, spans.get(raw, _LINKS.get(raw.casefold(), raw)), 1)
            chunks.append(part)
        result[i] = "".join(chunks).strip()
    return result
