"""On-device MT. No network calls, API keys or document content on disk."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from threading import RLock

import ctranslate2
import sentencepiece
from opencc import OpenCC

from cjk_text import clean_cjk_text
from domain_profiles import CATALOG
from terminology import term_boundary, translate_terms

MODEL_ROOT = Path(__file__).resolve().parent / "models"
LANGUAGES = {"zh-TW":"繁體中文", "en":"英文", "ja":"日文", "ko":"韓文",
             "zh-CN":"簡體中文", "fr":"法文", "de":"德文", "es":"西班牙文"}
_CHINESE = {"zh-TW", "zh-CN"}
_models_lock = RLock()
_HAN = re.compile(r"[\u3400-\u9fff]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
_PROTECTED = re.compile(
    r"(https?://[^\s<>]+|[\w.+-]+@[\w.-]+\.\w+|[\w.-]+\.(?:pdf|docx|xlsx|pptx|txt|csv|json|srt|vtt)\b"
    r"|\r\n|[\r\n\t]|\{\{[^{}\n]+\}\}|\{\d+\}|\x0b| {3,})", re.I)
_LINE_BREAK = re.compile(r"\r\n|[\r\n\x0b]")
_BOUNDARY = re.compile(r'(?<=[。！？])|(?<=[.!?])(?=\s+)')
_NON_TEXT = re.compile(r"^(?:[A-Z0-9_-]{1,3}|[0-9]+(?:[.:,/-][0-9]+)*[%°a-zA-Z]*|[A-Z]+[-_][A-Z\d_-]+)$")


@lru_cache(maxsize=1)
def _glossary():
    path = Path(__file__).with_name("glossary.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return {pair: {s.casefold(): t for s, t in pairs.items() if isinstance(t, str) and t.strip()}
                for pair, pairs in data.items()}
    except (AttributeError, ValueError, OSError) as e:
        raise ValueError("請檢查 glossary.json 是否為有效的 UTF-8 詞彙表。") from e


@lru_cache(maxsize=2)
def _converter(direction):
    return OpenCC(direction)


@lru_cache(maxsize=1)
def _detector():
    from lingua import Language, LanguageDetectorBuilder
    return LanguageDetectorBuilder.from_languages(Language.ENGLISH, Language.FRENCH, Language.GERMAN,
                                                   Language.SPANISH).build()


def detect(texts):
    sample = "\n".join(t[:600] for t in texts[:100])[:6000]
    latin = len(_LATIN.findall(sample))
    # A translated affiliation or a local place name should not redirect an
    # English abstract to a different pair of language models.
    if len(_KANA.findall(sample)) > latin / 10:
        return "ja"
    if len(_HANGUL.findall(sample)) > latin / 10:
        return "ko"
    if len(_HAN.findall(sample)) * 5 > latin:
        return "zh-TW" if _converter("t2s").convert(sample) != sample else "zh-CN"
    if latin < 4:
        return "en"
    result = _detector().compute_language_confidence_values(sample[:2500])
    if result and (len(sample) >= 25 or result[0].value >= .7):
        return result[0].language.iso_code_639_1.name.lower()
    return "en"


def route(source, target):
    a, b = ["zh" if x in _CHINESE else x for x in (source, target)]
    if a == b:
        return []
    return [a + "_" + b] if "en" in (a,b) else [a + "_en", "en_" + b]


@lru_cache(maxsize=3)
def _model(pair):
    base = MODEL_ROOT / pair
    if not (base / "model/model.bin").is_file():
        raise ValueError(f"缺少 {pair} 語言包，請執行「Install.cmd」補齊。")
    if pair == "es_en":
        from sacremoses import MosesTokenizer, MosesDetokenizer, MosesPunctNormalizer
        from subword_nmt.apply_bpe import BPE
        with (base / "bpe.model").open(encoding="utf8") as codes:
            tok = MosesPunctNormalizer(lang="es"), MosesTokenizer(lang="es"), BPE(codes), MosesDetokenizer(lang="en")
    else:
        tok = sentencepiece.SentencePieceProcessor(model_proto=(base / "sentencepiece.model").read_bytes())
    engine = ctranslate2.Translator(str(base / "model"), device="cpu", compute_type="int8",
                                   inter_threads=1, intra_threads=max(1, min(6, (os.cpu_count() or 4) // 2)))
    return tok, engine


def _chunks(text, limit=240, *, keep_terms=False, scope=("refrigeration",)):
    # Split on punctuation and words. Bound length before tokenizer as well.
    for part in _BOUNDARY.split(text):
        while len(part) > limit:
            near = part[:limit]
            cut = max(near.rfind(ch) for ch in (" ", "，", "、", ",", "；", ";")) + 1
            if cut < limit // 2:
                cut = limit
            if keep_terms:
                cut = term_boundary(part, cut, scope)
            yield part[:cut]
            part = part[cut:]
        if part:
            yield part


def _step(pair, phrases, progress):
    if not phrases:
        return []
    with _models_lock:
        tok, engine = _model(pair)
    result = []
    for i in range(0, len(phrases), 10):
        block = phrases[i:i+10]
        progress(i / len(phrases))
        if pair == "es_en":
            normal, tokenizer, bpe, decoder = tok
            ids = [bpe.segment_tokens(tokenizer.tokenize(normal.normalize(s))) for s in block]
        else:
            ids = tok.encode(block, out_type=str)
        outputs = engine.translate_batch(ids, beam_size=3, max_input_length=0, max_decoding_length=512,
                                         replace_unknowns=True, no_repeat_ngram_size=4)
        for raw, output in zip(block, outputs):
            tokens = output.hypotheses[0]
            if pair == "es_en":
                line = decoder.detokenize(" ".join(tokens).replace("@@ ", "").split()).strip()
            else:
                line = "".join(tokens).replace("▁", " ").strip()
            if not line or len(tokens) >= 512:
                raise ValueError("有一段文字無法完整翻譯，請分成較短的句子再試。")
            result.append(line)
        progress(len(result) / len(phrases))
    return result


def _typography(s, target):
    if target in _CHINESE:
        s = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff，。、；：！？])", "", s)
        s = re.sub(r"(?<=[\u3400-\u9fff])\s*([,?!:;])\s*", lambda m: m[1].translate(str.maketrans(",?!:;", "，？！：；")), s)
        s = re.sub(r"(?<=[\u3400-\u9fff])\s*\.$", "。", s)
        if target == "zh-TW":
            return _converter("s2twp").convert(s)
        return _converter("t2s").convert(s)
    return s


def translate(texts, source, target, progress=lambda value: None, *, domain="auto", details=None):
    if target not in LANGUAGES or (source != "auto" and source not in LANGUAGES):
        raise ValueError("請選擇支援的語言。")
    if source == "auto":
        source = detect(texts)
    progress(0)
    use_domains = source == "en" and target in _CHINESE
    # Keep headings and paragraph boundaries even for text supplied in a
    # single request string. Split protected URLs and placeholders out of cues.
    source_lines = (_PROTECTED.sub(" | ", line) for t in texts for line in _LINE_BREAK.split(t))
    selection = CATALOG.select(source_lines, domain) if use_domains else None
    scopes = iter(selection.scopes) if selection else None
    if details is not None:
        details["domain"] = selection.primary if selection else "general"
        details["evidence"] = selection.evidence if selection else []
        details["fields"] = list(dict.fromkeys(
            code for scope in selection.scopes for code in scope if code != "general"
        )) if selection else []
    path = route(source, target)
    if not path:
        if target in _CHINESE:
            cc = _converter("s2twp" if target == "zh-TW" else "t2s")
            return source, [cc.convert(t) for t in texts]
        return source, list(texts)
    terms = _glossary().get(source + "_" + target, {})
    unique, lines = {}, []
    for text in texts:
        scope = next(scopes) if scopes else ("general",)
        line = []
        for index, part in enumerate(_PROTECTED.split(text)):
            if index % 2:
                line.append(part)
                if scopes and _LINE_BREAK.fullmatch(part):
                    scope = next(scopes)
                continue
            for piece in _chunks(part, keep_terms=scope != ("general",), scope=scope):
                raw = piece.strip()
                if raw.casefold() in terms:
                    line.append(piece.replace(raw, terms[raw.casefold()], 1))
                    continue
                if not raw or not any(ch.isalpha() for ch in raw) or _NON_TEXT.fullmatch(raw):
                    line.append(piece)
                    continue
                if source == "en" and not _LATIN.search(raw):
                    line.append(piece)
                    continue
                if source in _CHINESE and target == "en" and not _HAN.search(raw):
                    line.append(piece)
                    continue
                if source in _CHINESE:
                    raw = _converter("t2s").convert(raw)
                # The same caption can mean different things in two sections.
                key = (raw, scope)
                line.extend([piece[:len(piece)-len(piece.lstrip())], unique.setdefault(key, len(unique)), piece[len(piece.rstrip()):]])
        lines.append(line)
    phrases = [raw for raw, scope in unique]
    if selection and any(scope != ("general",) for _, scope in unique):
        def step(batch, start, stop):
            result = _step("en_zh", batch, lambda fraction: progress(start + (stop - start) * fraction))
            # Localize the model's prose before inserting the approved Taiwanese
            # terms. OpenCC otherwise rewrites e.g. load dispatch as scheduling.
            return [_typography(s, target) for s in result] if target == "zh-TW" else result

        phrases = translate_terms(phrases, step, [scope for _, scope in unique])
        if target == "zh-CN":
            phrases = [_typography(s, target) for s in phrases]
    else:
        for index, pair in enumerate(path):
            phrases = _step(pair, phrases, lambda fraction: progress((index + fraction) / len(path)))
        phrases = [_typography(s, target) for s in phrases]
    progress(1)
    output = ["".join(phrases[item] if isinstance(item, int) else item for item in line) for line in lines]
    if target in _CHINESE:
        output = [clean_cjk_text(line) for line in output]
    return source, output
