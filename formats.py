"""Choose native renderers and preserve the non-text structure of text/subtitle files."""
from dataclasses import dataclass
from pathlib import Path
from io import BytesIO
import re
import subprocess
import sys
import tempfile
import zipfile
from lxml import etree as ET
import office_formats
import pdf_formats

OFFICE = {"docx", "pptx", "xlsx"}
SUBTITLE = {"srt", "vtt"}
EXTENSIONS = OFFICE | SUBTITLE | {"pdf", "txt"}
TAGS = re.compile(r"(<[^>\n]+>|\{\\[^}\n]*\})")


def word_pdf(data):
    # Only enable conversion on explicit selection, with passive OOXML only.
    office_formats.extract_office(data, "docx")
    passive = set("""
        PAGE NUMPAGES SECTION SECTIONPAGES DATE TIME CREATEDATE PRINTDATE SAVEDATE
        AUTHOR TITLE SUBJECT KEYWORDS COMMENTS FILENAME FILESIZE NUMCHARS NUMWORDS
        DOCPROPERTY DOCVARIABLE LASTSAVEDBY SEQ LISTNUM STYLEREF REF PAGEREF
        NOTEREF FOOTNOTEREF TOC TOA INDEX HYPERLINK SYMBOL AUTONUM AUTONUMLGL
        AUTONUMOUT EQ IF XE TC TA
    """.split())
    field_error = "Word 含外部或不支援的欄位，請用可編輯模式或先自行另存為 PDF。"
    resource_error = "Word 含外部資源，請用可編輯模式或先自行另存為 PDF。"

    def check_field(parts):
        command = "".join(parts).strip().split(maxsplit=1)
        if not command or command[0].upper() not in passive:
            raise ValueError(field_error)
        if command[0].upper() == "HYPERLINK":
            # Accept ordinary links and local bookmarks, never linked files.
            if len(command) < 2 or not re.match(r'(?:"?(?:https?://|mailto:|#)|\\l\s)', command[1], re.I):
                raise ValueError(field_error)

    with zipfile.ZipFile(BytesIO(data)) as doc:
        for info in doc.infolist():
            name = info.filename.lower()
            if any(s in name for s in ("/embeddings/", "/activex/", "vbaproject", "attachedtoolbars")):
                raise ValueError("此文件含內嵌物件，請改用可編輯 Word，或先自行另存為 PDF。")
            if not name.endswith((".rels", ".xml", ".vml")):
                continue
            if info.file_size > 40 << 20:
                raise ValueError("Word 內容過大，請先另存為 PDF。")
            try:
                root = ET.fromstring(doc.read(info), ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
            except ET.XMLSyntaxError as exc:
                raise ValueError("Word 內容無法解析，請先自行另存為 PDF。") from exc
            if root.getroottree().docinfo.doctype:
                raise ValueError(resource_error)
            # Field instructions can span multiple runs and contain nested fields.
            # A None frame means we are reading its displayed result, not code.
            fields = []
            for elem in root.iter():
                if not isinstance(elem.tag, str):
                    continue
                tag = elem.tag.rsplit("}", 1)[-1]
                if tag == "Relationship":
                    target = elem.get("Target", "").strip()
                    external = (elem.get("TargetMode", "").strip().lower() == "external"
                                or re.match(r"^(?:[a-z][\w+.-]*:|[/\\]{2})", target, re.I))
                    if external and not (elem.get("Type", "").endswith("/hyperlink")
                                         and re.match(r"^(?:https?://|mailto:|#)", target, re.I)):
                        raise ValueError(resource_error)
                if tag in ("altChunk", "OLEObject", "control", "delInstrText") or (
                        tag in ("imagedata", "image") and elem.get("src")):
                    raise ValueError(resource_error)
                if tag == "fldSimple":
                    check_field([elem.get(office_formats.W + "instr", "")])
                elif tag == "fldChar":
                    kind = elem.get(office_formats.W + "fldCharType")
                    if kind == "begin":
                        fields.append([])
                    elif kind in ("separate", "end") and fields:
                        if fields[-1] is not None:
                            check_field(fields[-1])
                        elif kind == "separate":
                            raise ValueError(field_error)
                        if kind == "separate":
                            fields[-1] = None
                        else:
                            fields.pop()
                    else:
                        raise ValueError(field_error)
                elif tag == "instrText":
                    if not fields or fields[-1] is None:
                        raise ValueError(field_error)
                    fields[-1].append(elem.text or "")
            if fields:
                raise ValueError(field_error)
    with tempfile.TemporaryDirectory(prefix="Lumi-") as tmp:
        path = Path(tmp) / "source.docx"
        path.write_bytes(data)
        try:
            subprocess.run([sys.executable, str(Path(__file__).with_name("word_export.py")), str(path)],
                           check=True, timeout=100, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return path.with_suffix(".pdf").read_bytes()
        except (OSError, subprocess.SubprocessError) as e:
            raise ValueError("無法使用本機 Word 轉為 PDF。請確認已啟用桌面版 Word，或改用可編輯 Word 模式。") from e


@dataclass
class Document:
    ext: str
    data: bytes
    originals: list[str]
    structure: list | None = None
    encoding: str = "utf-8"

    @classmethod
    def read(cls, ext, data, fixed=False):
        if ext not in EXTENSIONS or not data:
            raise ValueError("請選擇非空白且支援的檔案。")
        if fixed and ext == "docx":
            data, ext = word_pdf(data), "pdf"
        if ext == "pdf":
            return cls(ext, data, pdf_formats.extract_pdf(data))
        if ext in OFFICE:
            return cls(ext, data, office_formats.extract_office(data, ext))
        if len(data) > 5 << 20:
            raise ValueError("文字或字幕檔請限制在 5 MB 內。")
        enc = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        try:
            body = data.decode(enc)
        except UnicodeError:
            try:
                body = data.decode("big5")
            except UnicodeError as e:
                raise ValueError("無法辨識編碼，請將文字檔另存為 UTF-8。") from e
        if "\0" in body:
            raise ValueError("無法讀取此文字檔，請確認檔案為純文字。")
        originals, structure = [], []
        cue, meta = False, False
        for line in body.splitlines(keepends=True):
            content = line.rstrip("\r\n")
            newline = line[len(content):]
            if ext in SUBTITLE:
                if not content.strip():
                    cue, meta = False, False
                elif not cue and content.startswith(("NOTE", "WEBVTT", "STYLE", "REGION")):
                    meta = True
                elif not meta and re.search(r"\d{1,2}:\d{2}[.,]\d{3}\s*-->\s*\d", content):
                    cue = True
                    structure.append(line)
                    continue
                if not cue or meta:
                    structure.append(line)
                    continue
            if not content.strip():
                structure.append(line)
                continue
            parts = TAGS.split(content) if ext in SUBTITLE else [content]
            for j in range(0, len(parts), 2):
                if parts[j].strip():
                    originals.append(parts[j])
                    parts[j] = len(originals) - 1
            structure.append((content, parts, newline))
        if not originals:
            raise ValueError("找不到可翻譯的文字。字幕檔請確認時間碼格式正確。")
        return cls(ext, data, originals, structure, "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8")

    def export(self, translations, bilingual, fmt="original"):
        if len(translations) != len(self.originals):
            raise ValueError("文字段落數有變動，請重新翻譯。")
        if fmt == "original":
            fmt = self.ext
        if fmt == self.ext:
            if fmt == "pdf":
                return pdf_formats.render_pdf(self.data, translations, bilingual)
            if fmt in OFFICE:
                return office_formats.render_office(self.data, fmt, translations, bilingual)
            pieces = []
            for item in self.structure:
                if isinstance(item, str):
                    pieces.append(item)
                    continue
                original, parts, newline = item
                translated = "".join(translations[p] if isinstance(p, int) else p for p in parts)
                if bilingual and original != translated:
                    pieces.append(original + (newline or "\n"))
                pieces.append(translated + newline)
            return "".join(pieces).encode(self.encoding)
        if self.ext != "txt":
            raise ValueError("為保留排版，請使用原檔格式。")
        if fmt == "pdf":
            return pdf_formats.build_pdf(self.originals, translations, bilingual)
        if fmt == "docx":
            return office_formats.build_docx(self.originals, translations, bilingual)
        raise ValueError("不支援的輸出格式。")
