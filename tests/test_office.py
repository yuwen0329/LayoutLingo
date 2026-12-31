"""In-memory integration tests. No Office installation or network needed."""

import unittest
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.shared import Inches
from lxml import etree as ET

from office_formats import A, P, R, W, X, build_docx, extract_office, render_office


def _zip(parts):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        for name, xml in parts.items():
            archive.writestr(name, xml)
    return data.getvalue()


def _rels(*entries):
    return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
            "".join(f'<Relationship Id="rId{idx}" Type="{R[1:-1]}/{kind}" Target="{target}"/>'
                    for idx, (kind, target) in enumerate(entries, 1)) + "</Relationships>")


def _sheet_package():
    return _zip({
        "xl/workbook.xml": f'''<workbook xmlns="{X[1:-1]}" xmlns:r="{R[1:-1]}">
          <sheets><sheet name="A" r:id="rId1" sheetId="1"/></sheets>
          <definedNames><definedName name="_xlnm.Print_Area" localSheetId="0">'A'!$A$1:$D$2</definedName></definedNames>
        </workbook>''',
        "xl/_rels/workbook.xml.rels": _rels(("worksheet", "worksheets/sheet1.xml")),
        "xl/sharedStrings.xml": f'''<sst xmlns="{X[1:-1]}" count="2" uniqueCount="1">
          <si><r><rPr><b/></rPr><t>Hello </t></r><r><t>world</t></r></si>
        </sst>''',
        "xl/styles.xml": f'''<styleSheet xmlns="{X[1:-1]}"><cellXfs count="1">
            <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
        </cellXfs></styleSheet>''',
        "xl/worksheets/sheet1.xml": f'''<worksheet xmlns="{X[1:-1]}">
          <cols><col min="1" max="4" width="31.5" customWidth="1"/></cols>
          <sheetData>
            <row r="1" ht="24" customHeight="1">
              <c r="A1" t="s"><v>0</v></c>
              <c r="B1" t="inlineStr"><is><t>Price</t></is></c>
              <c r="C1"><v>107</v></c><c r="D1"><f>C1*2</f><v>214</v></c>
            </row>
            <row r="2"><c r="A2" t="s"><v>0</v></c></row>
          </sheetData><mergeCells count="1"><mergeCell ref="A2:B2"/></mergeCells>
        </worksheet>''',
    })


def _slide_package():
    return _zip({
        "ppt/presentation.xml": f'''<p:presentation xmlns:p="{P[1:-1]}" xmlns:r="{R[1:-1]}">
          <p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>''',
        "ppt/_rels/presentation.xml.rels": _rels(("slide", "slides/slide1.xml")),
        "ppt/slides/slide1.xml": f'''<p:sld xmlns:p="{P[1:-1]}" xmlns:a="{A[1:-1]}">
            <p:cSld><p:spTree><p:sp>
              <p:spPr><a:xfrm><a:off x="100" y="360"/><a:ext cx="2438400" cy="914400"/></a:xfrm></p:spPr>
              <p:txBody><a:bodyPr><a:noAutofit/></a:bodyPr><a:p>
                <a:r><a:rPr b="1"/><a:t>Hello </a:t></a:r><a:r><a:t>world</a:t></a:r>
              </a:p></p:txBody>
            </p:sp></p:spTree></p:cSld>
        </p:sld>''',
        "ppt/slides/_rels/slide1.xml.rels": _rels(("image", "../media/example.png"),
                                                  ("notesSlide", "../notesSlides/notesSlide1.xml")),
        "ppt/notesSlides/notesSlide1.xml": f'''<p:notes xmlns:p="{P[1:-1]}" xmlns:a="{A[1:-1]}">
            <a:p><a:r><a:t>Note</a:t></a:r></a:p></p:notes>''',
        "ppt/notesSlides/_rels/notesSlide1.xml.rels": _rels(("slide", "../slides/slide1.xml")),
        "ppt/media/example.png": b"image bytes",
    })


class OfficeTests(unittest.TestCase):
    def test_docx_plain(self):
        for both in (False, True):
            output = build_docx(["Hello", "News"], ["你好", "新聞"], both)
            expected = ["Hello", "你好", "News", "新聞"] if both else ["你好", "新聞"]
            self.assertEqual(extract_office(output, "docx"), expected)

    def test_docx_preserves_sections_table_and_run_styles(self):
        doc = Document()
        doc.sections[0].left_margin = Inches(0.8)
        doc.sections[0].header.paragraphs[0].text = "Header"
        p = doc.add_paragraph("Hello ")
        p.add_run("world").bold = True
        doc.add_table(rows=1, cols=1).cell(0, 0).text = "Price"
        stream = BytesIO()
        doc.save(stream)
        data = stream.getvalue()
        self.assertEqual(extract_office(data, "docx"), ["Hello world", "Price", "Header"])
        for both in (False, True):
            out = render_office(data, "docx", ["世界你好", "價格", "頁首"], both)
            result = Document(BytesIO(out))
            self.assertEqual(len(result.sections), 2 if both else 1)
            self.assertEqual(result.sections[-1].header.paragraphs[0].text, "頁首")
            self.assertEqual(result.tables[-1].cell(0, 0).text, "價格")
            self.assertEqual(result.paragraphs[-1].text, "世界你好")
            self.assertTrue(result.paragraphs[-1].runs[-1].bold)
            for section in result.sections:
                self.assertEqual(section.left_margin, Inches(0.8))
            if both:
                self.assertEqual(result.tables[0].cell(0, 0).text, "Price")
                self.assertEqual(result.sections[0].header.paragraphs[0].text, "Header")

    def test_word_tabs_and_breaks_remain_boundaries(self):
        doc = Document()
        doc.add_paragraph("Price\tTotal\nNext row")
        stream = BytesIO()
        doc.save(stream)
        data = stream.getvalue()
        self.assertEqual(extract_office(data, "docx"), ["Price", "Total", "Next row"])
        out = render_office(data, "docx", ["價格", "合計", "下一行"], False)
        self.assertEqual(Document(BytesIO(out)).paragraphs[0].text, "價格\t合計\n下一行")

    def test_shared_and_inline_strings_preserve_formula_merge_and_dimensions(self):
        data = _sheet_package()
        src = extract_office(data, "xlsx")
        self.assertEqual(src, ["Hello world", "Price"])
        targets = ["大家好", "包含稅金的價格"]
        for both in (False, True):
            output = render_office(data, "xlsx", targets, both)
            self.assertEqual(extract_office(output, "xlsx"), src + targets if both else targets)
            with ZipFile(BytesIO(output)) as archive:
                book = ET.fromstring(archive.read("xl/workbook.xml"))
                sheets = list(book.iter(X + "sheet"))
                self.assertEqual(len(sheets), 2 if both else 1)
                self.assertEqual(len(list(book.iter(X + "definedName"))), len(sheets))
                for name in archive.namelist():
                    if name.startswith("xl/worksheets/"):
                        sheet = ET.fromstring(archive.read(name))
                        self.assertEqual(sheet.find(".//" + X + "f").text, "C1*2")
                        self.assertEqual(sheet.find(".//" + X + "col").get("width"), "31.5")
                        self.assertEqual(sheet.find(".//" + X + "row").get("ht"), "24")
                        self.assertEqual(sheet.find(".//" + X + "mergeCell").get("ref"), "A2:B2")
                strings = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                self.assertEqual(len(list(strings.iter(X + "b"))), len(sheets))
                self.assertEqual(int(strings.get("count")), 2 * len(sheets))

    def test_bilingual_excel_table_has_unique_id_and_matching_column_labels(self):
        with ZipFile(BytesIO(_sheet_package())) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()
                     if name != "[Content_Types].xml"}
        parts["xl/worksheets/_rels/sheet1.xml.rels"] = _rels(("table", "../tables/table1.xml"))
        parts["xl/tables/table1.xml"] = f'''<table xmlns="{X[1:-1]}" name="Prices" id="1"
            displayName="Prices" ref="A1:B2"><tableColumns count="2">
            <tableColumn name="Hello world" id="1"/><tableColumn name="Price" id="2"/>
            </tableColumns></table>'''
        data = _zip(parts)
        for both in (False, True):
            output = render_office(data, "xlsx", ["商品", "單價"], both)
            with ZipFile(BytesIO(output)) as archive:
                tables = [ET.fromstring(archive.read(name)) for name in archive.namelist()
                          if name.startswith("xl/tables/")]
                self.assertEqual(len(tables), 2 if both else 1)
                for attr in ("name", "id", "displayName"):
                    self.assertEqual(len({t.get(attr) for t in tables}), len(tables))
                labels = [[c.get("name") for c in t.iter(X + "tableColumn")] for t in tables]
                self.assertIn(["商品", "單價"], labels)
                if both:
                    self.assertIn(["Hello world", "Price"], labels)
        # Referenced column names double as formula identifiers and must stay stable.
        name = "xl/worksheets/sheet1.xml"
        parts[name] = parts[name].replace(b"C1*2", b"SUM(Prices[Price])")
        data = _zip(parts)
        self.assertEqual(extract_office(data, "xlsx"), ["Hello world"])
        for both in (False, True):
            output = render_office(data, "xlsx", ["你好"], both)
            with ZipFile(BytesIO(output)) as archive:
                for path in archive.namelist():
                    if path.startswith("xl/worksheets/sheet"):
                        self.assertIn(b"SUM(Prices[Price])", archive.read(path))

    def test_slide_shapes_notes_and_media_are_preserved(self):
        data = _slide_package()
        src = extract_office(data, "pptx")
        self.assertEqual(src, ["Hello world", "Note"])
        targets = ["歡迎各位參加今天的年會", "筆記"]
        for both in (False, True):
            output = render_office(data, "pptx", targets, both)
            self.assertEqual(extract_office(output, "pptx"), src + targets if both else targets)
            with ZipFile(BytesIO(output)) as archive:
                self.assertEqual(archive.read("ppt/media/example.png"), b"image bytes")
                for name in archive.namelist():
                    if name.startswith("ppt/slides/slide"):
                        slide = ET.fromstring(archive.read(name))
                        self.assertEqual(slide.find(".//" + A + "off").get("y"), "360")
                        self.assertEqual(slide.find(".//" + A + "ext").get("cx"), "2438400")
                        self.assertEqual(slide.find(".//" + A + "rPr").get("b"), "1")
                        if not both or name != "ppt/slides/slide1.xml":
                            self.assertIsNotNone(slide.find(".//" + A + "normAutofit"))

    def test_reject_bad_file_unsafe_zip_and_missing_translations(self):
        for data in (b"not zip", _zip({"word/document.xml": "<invalid>"}),
                     _zip({"../outside": b"file", "word/document.xml": "<ignored/>"}),
                     _zip({"word/document.xml": f'<!DOCTYPE doc><w:document xmlns:w="{W[1:-1]}"/>'})):
            with self.assertRaises(ValueError):
                extract_office(data, "docx")
        with self.assertRaises(ValueError):
            render_office(_sheet_package(), "xlsx", ["One"], False)
        with self.assertRaises(ValueError):
            extract_office(build_docx(["123"], ["123"], False), "docx")


if __name__ == "__main__":
    unittest.main()
