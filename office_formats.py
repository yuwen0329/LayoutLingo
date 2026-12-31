"""Translate the text of an OOXML package without rebuilding its layout.

The source archive is never unpacked on disk. Bilingual output keeps the
original pages/slides/sheets and adds a translated copy, so a fixed-size
shape or cell never has to hold two languages.
"""

from __future__ import annotations

import posixpath
import re
import unicodedata
import zlib
from copy import deepcopy
from io import BytesIO
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"
TYPES = "[Content_Types].xml"
MAIN = {
    "docx": "word/document.xml",
    "pptx": "ppt/presentation.xml",
    "xlsx": "xl/workbook.xml",
}
INVALID = "無法讀取 Office 文件，請確認副檔名、檔案內容及是否已解除密碼保護。"
MISMATCH = "譯文段數與原始文件不一致，請重新翻譯。"


class _OfficeError(ValueError):
    """A validation error with a message suitable for the local UI."""


def _rels(part):
    folder, name = posixpath.split(part)
    return posixpath.join(folder, "_rels", name + ".rels")


def _target(part, rel):
    """Resolve a package relationship only, never an external URL."""
    if rel.get("TargetMode") == "External":
        return None
    path = posixpath.join(posixpath.dirname(part), rel.get("Target", ""))
    return posixpath.normpath(path).lstrip("/")


def _xml(raw):
    root = ET.fromstring(raw, ET.XMLParser(resolve_entities=False, load_dtd=False,
                                           no_network=True, collect_ids=False))
    if root.getroottree().docinfo.doctype:
        raise _OfficeError("基於安全考量，無法讀取含有 DTD 宣告的文件。")
    return root


class _Package:
    def __init__(self, archive, ext):
        self.archive = archive
        self.names = set(archive.namelist())
        self.changed = {}
        self.main = MAIN[ext]
        if len(self.names) != len(archive.infolist()) or self.main not in self.names:
            raise _OfficeError(INVALID)
        if len(self.names) > 6000 or sum(i.file_size for i in archive.infolist()) > 180 << 20:
            raise _OfficeError("Office 文件解壓縮後過大，請分割檔案後再試。")
        for info in archive.infolist():
            name = info.filename
            if (name.startswith("/") or ".." in name.split("/") or "\\" in name
                    or ":" in name or info.flag_bits & 1 or (info.external_attr >> 28) == 10):
                raise _OfficeError(INVALID)
            if name.lower().endswith("vbaproject.bin"):
                raise _OfficeError("請另存為不含巨集的 Office 文件後再試。")
        self.types = self.read(TYPES)
        if self.read(self.main).tag != {"docx": W + "document", "pptx": P + "presentation",
                                        "xlsx": X + "workbook"}[ext]:
            raise _OfficeError(INVALID)

    def read(self, name):
        if name not in self.changed:
            if self.archive.getinfo(name).file_size > 40 << 20:
                raise _OfficeError("Office 文件中的單一 XML 過大，請分割檔案後再試。")
            self.changed[name] = _xml(self.archive.read(name))
        return self.changed[name]

    def duplicate(self, part, new_name):
        """Copy a part and its relationship file without copying media blobs."""
        self.changed[new_name] = deepcopy(self.read(part))
        if _rels(part) in self.names:
            self.changed[_rels(new_name)] = deepcopy(self.read(_rels(part)))
        for item in self.types:
            if item.get("PartName") == "/" + part:
                clone = deepcopy(item)
                clone.set("PartName", "/" + new_name)
                self.types.append(clone)
                break
        self.names.add(new_name)
        return self.changed[new_name]

    def save(self):
        result = BytesIO()
        with ZipFile(result, "w", ZIP_DEFLATED, compresslevel=4) as out:
            for name in self.archive.namelist():
                if name not in self.changed:
                    out.writestr(name, self.archive.read(name))
            for name, root in self.changed.items():
                out.writestr(name, ET.tostring(root, encoding="UTF-8", xml_declaration=True,
                                               standalone=True))
        return result.getvalue()


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "FW" else 1 for c in text)


def _replace(nodes, text):
    """Keep run properties, links and inline boundaries instead of flattening rich text."""
    weights = [_width(n.text or "") for n in nodes]
    total = sum(weights)
    used = start = 0
    for i, (node, weight) in enumerate(zip(nodes, weights)):
        used += weight
        end = max(start, round(len(text) * used / total))
        # Avoid cutting a word at a formatting boundary when a space is nearby.
        if i < len(nodes) - 1 and 0 < end < len(text):
            nearby = [j for j in range(max(start + 1, end - 4), min(len(text), end + 5))
                      if text[j - 1].isspace()]
            if nearby:
                end = min(nearby, key=lambda j: abs(j - end))
        node.text = text[start:end]
        if node.text != node.text.strip():
            node.set(SPACE, "preserve")
        start = end


class _Text:
    def __init__(self, translations):
        self.originals = []
        self.translations = translations

    def apply(self, nodes):
        raw = "".join(n.text or "" for n in nodes)
        source = raw.strip()
        if not any(ch.isalpha() for ch in source):
            return False
        i = len(self.originals)
        self.originals.append(source)
        if self.translations is None:
            return False
        if i >= len(self.translations):
            raise _OfficeError(MISMATCH)
        target = self.translations[i]
        if not isinstance(target, str) or not target.strip():
            raise _OfficeError("譯文包含空白段落，請重新翻譯。")
        target = target.strip()
        if source == target:
            return False
        text = raw[:len(raw) - len(raw.lstrip())] + target + raw[len(raw.rstrip()):]
        if nodes[0].tag == X + "t" and len(text.encode("utf-16-le")) > 65534:
            raise _OfficeError("譯文超出 Excel 單一儲存格的字數限制。")
        _replace(nodes, text)
        return _width(target) > _width(source)


def _paragraphs(root, ns, text):
    # Group adjacent runs so a mid-sentence style change does not break context.
    # Explicit line breaks, tabs, fields, and hyperlinks are layout boundaries.
    boundaries = {ns + s for s in ("br", "cr", "tab", "fldChar", "drawing", "instrText")}
    for p in root.iter(ns + "p"):
        group = []
        link = None
        grew = False
        for node in p.iter():
            if node.tag in boundaries:
                grew |= text.apply(group)
                group = []
            if node.tag != ns + "t" or next(node.iterancestors(ns + "p")) != p:
                continue
            if ns == A and node.getparent().tag == A + "fld":
                continue
            owner = next(node.iterancestors(W + "hyperlink"), None) if ns == W else (
                node.getparent().find(A + "rPr/" + A + "hlinkClick"))
            if owner is not link:
                grew |= text.apply(group)
                group = []
                link = owner
            group.append(node)
        grew |= text.apply(group)
        if grew and ns == A:
            props = p.getparent().find(A + "bodyPr")
            if props is not None and props.find(A + "normAutofit") is None:
                for child in list(props):
                    if child.tag in (A + "noAutofit", A + "spAutoFit"):
                        props.remove(child)
                index = int(props.find(A + "prstTxWarp") is not None)
                props.insert(index, ET.Element(A + "normAutofit"))


def _id_map(elements, key, offset=0):
    highest = max((int(e.get(key)) for e in elements if e.get(key, "").isdigit()), default=offset)
    return {e.get(key): str(highest + i) for i, e in enumerate(elements, 1) if key in e.attrib}


def _word_body(pkg):
    """Start a new section, retaining the original paper size, columns and margins."""
    body = pkg.read(pkg.main).find(W + "body")
    if body is None or not len(body):
        raise _OfficeError(INVALID)
    clone = deepcopy(body)
    sect = body.find(W + "sectPr")
    if sect is not None:
        body.remove(sect)
    else:
        sect = ET.Element(W + "sectPr")
    if len(body) and body[-1].tag == W + "p" and body[-1].find(W + "pPr/" + W + "sectPr") is None:
        p = body[-1]
    else:
        p = ET.SubElement(body, W + "p")
    props = p.find(W + "pPr")
    if props is None:
        props = ET.Element(W + "pPr")
        p.insert(0, props)
    props.append(sect)
    first = next(clone.iter(W + "sectPr"), None)
    if first is not None:
        mode = first.find(W + "type")
        if mode is not None:
            mode.set(W + "val", "nextPage")

    # Reusing bookmarks, drawing IDs and list counters can cause Word repairs
    # or continued numbering across the two copies.
    bookmarks = _id_map(list(clone.iter(W + "bookmarkStart")), W + "id")
    drawing = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}docPr"
    drawings = _id_map(list(clone.iter(drawing)), "id")
    for n in clone.iter():
        if n.tag in (W + "bookmarkStart", W + "bookmarkEnd") and n.get(W + "id") in bookmarks:
            n.set(W + "id", bookmarks[n.get(W + "id")])
            if W + "name" in n.attrib:
                n.set(W + "name", ("tr_" + n.get(W + "name"))[:40])
        elif n.tag == W + "hyperlink" and W + "anchor" in n.attrib:
            n.set(W + "anchor", ("tr_" + n.get(W + "anchor"))[:40])
        elif n.tag == drawing and "id" in n.attrib:
            n.set("id", drawings[n.get("id")])
        for attr in ("paraId", "textId"):
            n.attrib.pop("{http://schemas.microsoft.com/office/word/2010/wordml}" + attr, None)
    if "word/numbering.xml" in pkg.names:
        numbering = pkg.read("word/numbering.xml")
        lists = numbering.findall(W + "num")
        remap = _id_map(lists, W + "numId")
        used = set()
        for node in clone.iter(W + "numId"):
            value = node.get(W + "val")
            if value in remap and value != "0":
                used.add(value)
                node.set(W + "val", remap[value])
        for old in lists:
            key = old.get(W + "numId")
            if key in used:
                new = deepcopy(old)
                new.set(W + "numId", remap[key])
                numbering.append(new)
    return clone


def _word(pkg, text, both):
    body = pkg.read(pkg.main).find(W + "body")
    if body is None:
        raise _OfficeError(INVALID)
    target = _word_body(pkg) if both else body
    _paragraphs(target, W, text)
    # Duplicate headers/footers and point only the translated sections at them.
    relfile = _rels(pkg.main)
    if relfile in pkg.names:
        rels = pkg.read(relfile)
        for rel in list(rels):
            kind = rel.get("Type", "").rsplit("/", 1)[-1]
            if kind not in ("header", "footer", "footnotes", "endnotes"):
                continue
            name = _target(pkg.main, rel)
            if not name:
                continue
            part = pkg.read(name)
            if both and kind in ("header", "footer"):
                new_name = _new_part(pkg, name)
                part = pkg.duplicate(name, new_name)
                new_id = _add_rel(rels, rel, new_name, pkg.main)
                for ref in target.iter(W + kind + "Reference"):
                    if ref.get(R + "id") == rel.get("Id"):
                        ref.set(R + "id", new_id)
            if kind in ("footnotes", "endnotes"):
                tag = W + kind[:-1]
                notes = [n for n in part.findall(tag) if n.get(W + "type", "normal") == "normal"]
                if both:
                    ids = _id_map(notes, W + "id")
                    for node in target.iter(tag + "Reference"):
                        if node.get(W + "id") in ids:
                            node.set(W + "id", ids[node.get(W + "id")])
                    notes = [deepcopy(note) for note in notes]
                    for note in notes:
                        note.set(W + "id", ids[note.get(W + "id")])
                        part.append(note)
                for note in notes:
                    _paragraphs(note, W, text)
            else:
                _paragraphs(part, W, text)
    if both:
        body.extend(list(target))


def _new_part(pkg, old):
    stem, suffix = posixpath.splitext(old)
    base = stem.rstrip("0123456789")
    i = len(pkg.names) + 1
    while f"{base}{i}{suffix}" in pkg.names:
        i += 1
    return f"{base}{i}{suffix}"


def _add_rel(rels, source, new_part, main):
    new = deepcopy(source)
    i = len(rels) + 1
    ids = {rel.get("Id") for rel in rels}
    while f"rId{i}" in ids:
        i += 1
    new.set("Id", f"rId{i}")
    new.set("Target", posixpath.relpath(new_part, posixpath.dirname(main)))
    rels.append(new)
    return new.get("Id")


def _items(pkg, container, tag, attr, both):
    """Walk slides/sheets in their displayed order, interleaving translated copies."""
    root = pkg.read(pkg.main)
    group = root.find(container)
    if group is None:
        raise _OfficeError(INVALID)
    rels = pkg.read(_rels(pkg.main))
    by_id = {r.get("Id"): r for r in rels}
    entries = group.findall(tag)
    ids = _id_map(entries, attr)
    for entry in entries:
        rel = by_id[entry.get(R + "id")]
        name = _target(pkg.main, rel)
        if not name:
            raise _OfficeError(INVALID)
        if tag == X + "sheet" and not rel.get("Type", "").endswith("/worksheet"):
            continue
        if both:
            copy = deepcopy(entry)
            new_name = _new_part(pkg, name)
            pkg.duplicate(name, new_name)
            copy.set(attr, ids[entry.get(attr)])
            copy.set(R + "id", _add_rel(rels, rel, new_name, pkg.main))
            entry.addnext(copy)
            yield name, new_name, copy
        else:
            yield name, name, entry


def _powerpoint(pkg, text, both):
    copies = {}
    for name, new_name, _ in _items(pkg, P + "sldIdLst", P + "sldId", "id", both):
        copies[name] = new_name
        _paragraphs(pkg.read(new_name), A, text)
        if _rels(new_name) not in pkg.changed and _rels(new_name) not in pkg.names:
            continue
        for rel in pkg.read(_rels(new_name)):
            if not rel.get("Type", "").endswith("/notesSlide"):
                continue
            note = _target(new_name, rel)
            if not note:
                continue
            if both:
                new_note = _new_part(pkg, note)
                pkg.duplicate(note, new_note)
                rel.set("Target", posixpath.relpath(new_note, posixpath.dirname(new_name)))
                if _rels(new_note) in pkg.changed:
                    for back in pkg.read(_rels(new_note)):
                        if _target(new_note, back) == name:
                            back.set("Target", posixpath.relpath(new_name, posixpath.dirname(new_note)))
                note = new_note
            _paragraphs(pkg.read(note), A, text)
    if both:
        for new_name in copies.values():
            for rel in pkg.changed.get(_rels(new_name), []):
                dest = _target(new_name, rel)
                if dest in copies:
                    rel.set("Target", posixpath.relpath(copies[dest], posixpath.dirname(new_name)))


def _sheet_name(name, existing):
    suffix = "（譯文）"
    i = 1
    while (candidate := name[:31 - len(suffix)] + suffix).casefold() in existing:
        i += 1
        suffix = f"（譯文{i}）"
    existing.add(candidate.casefold())
    return candidate


def _table_headers(pkg, sheet, both, table_ids):
    """Excel requires each sheet's table to have a unique part/name/id and
    the header text to match its tableColumn name, or it repairs the file.
    """
    headers = {}
    if _rels(sheet) not in pkg.changed and _rels(sheet) not in pkg.names:
        return headers
    for rel in pkg.read(_rels(sheet)):
        kind = rel.get("Type", "").rsplit("/", 1)[-1]
        part = _target(sheet, rel)
        if not part:
            continue
        if both and kind in ("drawing", "comments", "vmlDrawing"):
            new = _new_part(pkg, part)
            pkg.duplicate(part, new)
            rel.set("Target", posixpath.relpath(new, posixpath.dirname(sheet)))
            if kind == "drawing":
                for link in pkg.changed.get(_rels(new), []):
                    chart = _target(new, link)
                    if chart and link.get("Type", "").endswith("/chart"):
                        copy = _new_part(pkg, chart)
                        pkg.duplicate(chart, copy)
                        link.set("Target", posixpath.relpath(copy, posixpath.dirname(new)))
        if kind != "table":
            continue
        table = pkg.read(part)
        if both:
            new = _new_part(pkg, part)
            table = pkg.duplicate(part, new)
            rel.set("Target", posixpath.relpath(new, posixpath.dirname(sheet)))
            new_id = max(table_ids, default=0) + 1
            table_ids.add(new_id)
            table.set("id", str(new_id))
            label = f"Translated_{new_id}_{table.get('displayName', 'Table')}"[:255]
            table.set("name", label)
            table.set("displayName", label)
        if table.get("headerRowCount") == "0":
            continue
        start = re.match(r"([A-Z]+)(\d+)", table.get("ref", "").replace("$", ""))
        if not start:
            raise _OfficeError(INVALID)
        col = 0
        for ch in start[1]:
            col = col * 26 + ord(ch) - 64
        used = set()
        for column in table.iter(X + "tableColumn"):
            letters, value = "", col
            while value:
                value, digit = divmod(value - 1, 26)
                letters = chr(65 + digit) + letters
            headers[letters + start[2]] = column, used
            col += 1
    return headers


def _excel(pkg, text, both):
    book = pkg.read(pkg.main)
    names = {s.get("name", "").casefold() for s in book.iter(X + "sheet")}
    sst = pkg.read("xl/sharedStrings.xml") if "xl/sharedStrings.xml" in pkg.names else None
    strings = sst.findall(X + "si") if sst is not None else []
    remap, grown, styles = {}, set(), {}
    style_part = pkg.read("xl/styles.xml") if "xl/styles.xml" in pkg.names else None
    xfs = style_part.find(X + "cellXfs") if style_part is not None else None
    added = 0
    originals = list(book.iter(X + "sheet"))
    sheet_positions = {}
    tables = [pkg.read(name) for name in pkg.names if re.fullmatch(r"xl/tables/[^/]+\.xml", name)]
    table_ids = {int(t.get("id")) for t in tables}
    # Structured formula references depend on column names. In this case
    # preserve the identifiers and formulas together, including shared strings.
    keep_headers = bool(tables) and (
        any("[" in (n.text or "") for t in tables for n in t.iter(X + "calculatedColumnFormula", X + "totalsRowFormula"))
        or any("[" in (n.text or "") for name in pkg.names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", name)
               for n in pkg.read(name).iter(X + "f")))
    source_strings = deepcopy(strings) if keep_headers and not both and text.translations is not None else strings
    for _, new, entry in _items(pkg, X + "sheets", X + "sheet", "sheetId", both):
        if both:
            entry.set("name", _sheet_name(entry.get("name"), names))
            sheet_positions[entry.getprevious()] = entry
            # Clear tab selection on the duplicate to avoid grouped edits.
            for view in pkg.read(new).iter(X + "sheetView"):
                view.attrib.pop("tabSelected", None)
        headers = _table_headers(pkg, new, both, table_ids)
        for cell in pkg.read(new).iter(X + "c"):
            if cell.find(X + "f") is not None:
                continue
            kind = cell.get("t")
            header = headers.get(cell.get("r"))
            if header and keep_headers:
                if kind == "s" and not both and text.translations is not None:
                    index = int(cell.findtext(X + "v"))
                    item = deepcopy(source_strings[index])
                    item.tag = X + "is"
                    cell.replace(cell.find(X + "v"), item)
                    cell.set("t", "inlineStr")
                    if "count" in sst.attrib:
                        sst.set("count", str(int(sst.get("count")) - 1))
                elif kind == "s" and both:
                    added += 1
                continue
            if kind == "s":
                v = cell.find(X + "v")
                if v is None or not v.text or not v.text.isdecimal() or int(v.text) >= len(strings):
                    raise _OfficeError(INVALID)
                index = int(v.text)
                if index not in remap:
                    item = deepcopy(strings[index]) if both else strings[index]
                    if text.apply(_string_nodes(item)):
                        grown.add(index)
                    remap[index] = index
                    if both:
                        remap[index] = len(strings) + len(remap) - 1
                        sst.insert(remap[index], item)
                if both:
                    v.text = str(remap[index])
                    added += 1
                longer = index in grown
                if header:
                    item = sst[remap[index]]
            elif kind == "inlineStr" and (item := cell.find(X + "is")) is not None:
                longer = text.apply(_string_nodes(item))
            else:
                continue
            if header and text.translations is not None:
                column, used = header
                label = "".join(n.text or "" for n in _string_nodes(item))[:255]
                unique, i = label, 1
                while unique.casefold() in used:
                    i += 1
                    unique = label[:250] + str(i)
                used.add(unique.casefold())
                column.set("name", unique)
                if unique != "".join(n.text or "" for n in _string_nodes(item)):
                    # A truncated or duplicate name must only change this cell.
                    if kind == "s":
                        cell.remove(v)
                        cell.set("t", "inlineStr")
                        item = ET.SubElement(cell, X + "is")
                        ET.SubElement(item, X + "t").text = unique
                        if "count" in sst.attrib:
                            sst.set("count", str(int(sst.get("count")) - 1))
                    else:
                        _replace(_string_nodes(item), unique)
            if longer and xfs is not None:
                key = cell.get("s", "0")
                if key not in styles:
                    xf = deepcopy(xfs[int(key)])
                    alignment = xf.find(X + "alignment")
                    if alignment is None:
                        alignment = ET.Element(X + "alignment")
                        xf.insert(0, alignment)
                    if alignment.get("wrapText") in ("1", "true"):
                        continue
                    alignment.set("shrinkToFit", "1")
                    xf.set("applyAlignment", "1")
                    styles[key] = str(len(xfs))
                    xfs.append(xf)
                    xfs.set("count", str(len(xfs)))
                cell.set("s", styles[key])
    if both:
        if sst is not None and added:
            sst.set("uniqueCount", str(len(strings) + len(remap)))
            if "count" in sst.attrib:
                sst.set("count", str(int(sst.get("count")) + added))
        # Excel stores print areas, titles and filters by zero-based sheet *position*.
        positions = {node: str(i) for i, node in enumerate(book.iter(X + "sheet"))}
        for view in book.iter(X + "workbookView"):
            for key in ("activeTab", "firstSheet"):
                if key in view.attrib and int(view.get(key)) < len(originals):
                    view.set(key, positions[originals[int(view.get(key))]])
        for item in list(book.iter(X + "definedName")):
            if "localSheetId" in item.attrib:
                original = originals[int(item.get("localSheetId"))]
                item.set("localSheetId", positions[original])
                if original in sheet_positions and item.text:
                    translated = sheet_positions[original]
                    duplicate = deepcopy(item)
                    duplicate.set("localSheetId", positions[translated])
                    old = original.get("name").replace("'", "''")
                    new = translated.get("name").replace("'", "''")
                    duplicate.text = re.sub(rf"(?:'{re.escape(old)}'|{re.escape(old)})!",
                                            lambda _: f"'{new}'!", item.text)
                    item.addnext(duplicate)


def _string_nodes(item):
    # Exclude rPh phonetic guides from the actual displayed string.
    return [n for n in item.iter(X + "t") if n.getparent().tag in (X + "si", X + "is", X + "r")]


def _process(data, ext, translations, bilingual):
    if ext not in MAIN:
        raise _OfficeError("請使用 DOCX、PPTX 或 XLSX 格式。")
    if len(data) > 50 << 20:
        raise _OfficeError("Office 文件不可超過 50 MB。")
    text = _Text(translations)
    try:
        with ZipFile(BytesIO(data)) as archive:
            package = _Package(archive, ext)
            {"docx": _word, "pptx": _powerpoint, "xlsx": _excel}[ext](package, text, bilingual)
            if not text.originals:
                raise _OfficeError("文件中找不到可翻譯的文字，圖片內的文字無法直接翻譯。")
            if translations is None:
                return text.originals
            if len(translations) != len(text.originals):
                raise _OfficeError(MISMATCH)
            return package.save()
    except _OfficeError:
        raise
    except (BadZipFile, ET.XMLSyntaxError, zlib.error, KeyError, IndexError, TypeError, ValueError,
            RuntimeError, EOFError, OverflowError, AttributeError, ZeroDivisionError) as exc:
        raise _OfficeError(INVALID) from exc


def extract_office(data: bytes, ext: str) -> list[str]:
    return _process(data, ext, None, False)


def render_office(data: bytes, ext: str, translations: list[str], bilingual: bool) -> bytes:
    return _process(data, ext, translations, bilingual)


def build_docx(originals: list[str], translations: list[str], bilingual: bool) -> bytes:
    """Reflow plain text as editable paragraphs, pairing each source with its translation."""
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    if len(originals) != len(translations):
        raise _OfficeError(MISMATCH)
    doc = Document()
    section = doc.sections[0]
    section.left_margin = section.right_margin = Inches(1)
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    style.element.rPr.rFonts.set(W + "eastAsia", "Microsoft JhengHei")
    style.paragraph_format.line_spacing = 1.3
    style.paragraph_format.space_after = Pt(10)
    for original, translated in zip(originals, translations):
        if bilingual:
            p = doc.add_paragraph()
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.space_after = Pt(3)
            run = p.add_run(original)
            run.font.color.rgb = RGBColor.from_string("536271")
            run.font.size = Pt(10.5)
        doc.add_paragraph(translated)
    result = BytesIO()
    doc.save(result)
    return result.getvalue()
