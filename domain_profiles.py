"""Local document classification and literal phrase indexes. No model downloads."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re

_SOURCE = Path(__file__).with_name("domains")
_WORD = re.compile(r"\w+")
_JOIN = re.compile(r"[\s'’‐‑‒–—-]+")
_REFERENCES = re.compile(
    r"(?im)^\s*(?:(?:\d+|[IVX]+)\.?\s+)?(?:references|bibliography|literature cited|works cited)\s*[:.]?\s*$")
_FRONT = re.compile(r"^\s*(?:abstract|key\s*words|index terms)\b", re.I)


def _variants(phrase):
    """Match English headword inflections without stemming related words."""
    words = tuple(_JOIN.split(phrase.strip().casefold()))
    yield words
    last = words[-1]
    if len(last) < 2 or last.endswith(("is", "ics", "us", "ies")):
        return
    if re.search("[^aeiou]y$", last):
        plural = last[:-1] + "ies"
    elif last.endswith(("ss", "sh", "ch", "x", "z")):
        plural = last + "es"
    elif not last.endswith("s"):
        plural = last + "s"
    else:
        return
    yield words[:-1] + (plural,)


class PhraseIndex:
    """Index by first word. Emit offsets in the original text, longest first."""

    def __init__(self):
        self.entries = defaultdict(dict)
        self.lengths = defaultdict(set)

    def add(self, phrase, key, value):
        for words in _variants(phrase):
            self.entries[words][key] = value
            self.lengths[words[0]].add(len(words))

    def find(self, text):
        tokens = list(_WORD.finditer(text))
        words = [m[0].casefold() for m in tokens]
        for start, word in enumerate(words):
            if word not in self.lengths:
                continue
            for length in sorted(self.lengths[word], reverse=True):
                end = start + length
                if end > len(words):
                    continue
                entries = self.entries.get(tuple(words[start:end]))
                if entries and all(_JOIN.fullmatch(text[tokens[i-1].end():tokens[i].start()])
                                   for i in range(start+1, end)):
                    yield tokens[start].start(), tokens[end-1].end(), entries


def _read(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", path.stem)
            or path.stem in ("auto", "general") or not isinstance(data, dict)
            or not isinstance(data.get("label"), str) or not data["label"].strip()
            or not isinstance(data.get("terms"), dict) or not data["terms"]
            or not all(isinstance(val, str) and val.strip() for val in data["terms"].values())):
        raise ValueError("Invalid domain")
    for field in ("strong", "cues", "support"):
        if not isinstance(data.get(field, []), list):
            raise ValueError("Invalid evidence")
    if not data.get("strong") and not data.get("cues"):
        raise ValueError("Missing evidence")
    for field in ("strong", "cues", "support", "terms"):
        for phrase in data.get(field, []):
            if (not isinstance(phrase, str) or not 0 < len(phrase) <= 100
                    or not all(_WORD.fullmatch(w) for w in _JOIN.split(phrase.strip()))):
                raise ValueError(f"Invalid phrase {phrase!r}")
    return data


@dataclass(frozen=True)
class Selection:
    primary: str
    # A paragraph's first field controls ambiguous single words. Other fields
    # only contribute longer, unambiguous expressions in interdisciplinary text.
    scopes: list[tuple[str, ...]]
    evidence: list[str]


def _rank(groups):
    scores = {}
    for domain, matches in groups.items():
        kinds = {kind for kind, _ in matches}
        if "strong" in kinds or len(matches) >= 3 or {"support", "cues"} <= kinds:
            scores[domain] = sum((5 if kind == "strong" else 1) * weight
                                 for (kind, _), weight in matches.items())
    return sorted(scores, key=scores.get, reverse=True), scores


def _winner(ranked, scores):
    if not ranked or (len(ranked) > 1 and scores[ranked[0]] == scores[ranked[1]]):
        return "general"
    return ranked[0]


class Catalog:
    def __init__(self, folder):
        self.labels = {}
        self.errors = []
        self.signals, self.terms = PhraseIndex(), PhraseIndex()
        for path in sorted(folder.glob("*.json")):
            try:
                data = _read(path)
            except (OSError, ValueError, RecursionError):
                self.errors.append(path.name)
                continue
            key = path.stem
            self.labels[key] = data["label"]
            for kind in ("support", "cues", "strong"):
                for phrase in data.get(kind, []):
                    self.signals.add(phrase, key, (kind, phrase))
            for phrase, target in data["terms"].items():
                self.terms.add(phrase, key, target)

    def select(self, texts, mode="auto"):
        if mode != "auto":
            if mode != "general" and mode not in self.labels:
                raise ValueError("請選擇支援的專業領域。")
            return Selection(mode, [(mode,) for _ in texts], [])

        total = defaultdict(Counter)
        local = []
        offset = 0
        references = False
        front = 0
        for text in texts:
            if references:
                local.append(None)
                continue
            heading = _REFERENCES.search(text)
            if heading:
                references = True
                text = text[:heading.start()]
            if _FRONT.match(text):
                front = 2
            line = defaultdict(Counter)
            for start, _, hits in self.signals.find(text):
                for domain, entry in hits.items():
                    # Count a spelling and its plural once per paragraph. Cap
                    # recurring cues so a repeated running head cannot dominate.
                    if entry in line[domain]:
                        continue
                    line[domain][entry] = 1
                    weight = 2 if offset + start < 400 or front else 1
                    total[domain][entry] = min(4, total[domain][entry] + weight)
            offset += len(text) + 1
            front = max(0, front-1)
            local.append(None if references and not text.strip() else (*_rank(line), len(text) <= 90))

        ranked, scores = _rank(total)
        primary = _winner(ranked, scores)
        scopes = []
        previous = "general"
        for entry in local:
            if entry is None:
                # Do not infer the paper's topic from its bibliography or apply
                # one field's ambiguous single words to unrelated citations.
                scopes.append(("general",) if primary == "general" else ("general", primary))
                continue
            options, weights, short = entry
            lead = _winner(options, weights)
            if lead == "general":
                if short and not options and previous != "general":
                    lead = previous
                elif not options or primary in options:
                    lead = primary
            fields = [lead, *options]
            if primary != "general":
                fields.append(primary)
            scopes.append(tuple(dict.fromkeys(fields)))
            # Share a strong local cue with the next caption or short paragraph.
            previous = _winner(options, weights)
        evidence = []
        if primary != "general":
            evidence = [phrase for kind, phrase in sorted(
                total[primary], key=lambda item: (item[0] == "strong", total[primary][item]),
                reverse=True)[:3]]
        return Selection(primary, scopes, evidence)


CATALOG = Catalog(_SOURCE)
DOMAINS = ("auto", "general", *CATALOG.labels)


def resolve_domain(texts, mode):
    return CATALOG.select(texts, mode).primary
