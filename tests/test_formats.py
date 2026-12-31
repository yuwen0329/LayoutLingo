"""Check the Word conversion gate using real DOCX packages and a fake converter."""

import subprocess
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement

from formats import word_pdf
from office_formats import R, W


def _document(*parts, simple=None, link=None, external_image=False, header=False):
    doc = Document()
    p = doc.add_paragraph("Annual report")
    if header:
        p = doc.sections[0].header.paragraphs[0]
    if link:
        rel = p.part.relate_to(link, RT.IMAGE if external_image else RT.HYPERLINK, is_external=True)
        if not external_image:
            anchor = OxmlElement("w:hyperlink")
            anchor.set(R + "id", rel)
            anchor.append(p.add_run("Details")._r)
            p._p.append(anchor)
    if simple is not None:
        field = OxmlElement("w:fldSimple")
        field.set(W + "instr", simple)
        p._p.append(field)
    for part in parts:
        if part in ("begin", "separate", "end"):
            node = OxmlElement("w:fldChar")
            node.set(W + "fldCharType", part)
        else:
            node = OxmlElement("w:instrText")
            node.text = part
        p.add_run()._r.append(node)
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


class WordPreflightTests(unittest.TestCase):
    def test_passive_fields_and_links_reach_converter_unchanged(self):
        cases = {
            "web link": _document(link="https://example.com/report?a=1&b=2"),
            "page": _document(simple=r" PAGE \* MERGEFORMAT ", header=True),
            "page count": _document(simple=" NUMPAGES "),
            "split field": _document("begin", "NUM", "PAGES", "separate", "end"),
            "nested field": _document("begin", "IF ", "begin", "PAGE", "end", " = 1 x y", "separate", "end"),
            "link field": _document("begin", " HYPER", 'LINK "https://example.com/" ', "separate", "end"),
            "bookmark": _document("begin", r' HYPERLINK \l "section1" ', "end"),
            "contents": _document("begin", r'TOC \o "1-3" ', "separate", "begin",
                                  "PAGEREF section1", "separate", "end", "end"),
        }
        for name, data in cases.items():
            def convert(command, **kwargs):
                path = Path(command[-1])
                self.assertEqual(path.read_bytes(), data)
                path.with_suffix(".pdf").write_bytes(b"%PDF-mock")

            with self.subTest(name=name), patch("formats.subprocess.run", side_effect=convert) as run:
                self.assertEqual(word_pdf(data), b"%PDF-mock")
                run.assert_called_once()
                self.assertFalse(Path(run.call_args.args[0][-1]).exists())

    def test_external_and_unsupported_fields_never_launch_word(self):
        cases = {
            "network path": _document(link=r"\\server\dir\report"),
            "remote image": _document(link="https://example.com/image.png", external_image=True),
            "unknown field": _document("begin", "UNSUPPORTED", "end"),
            "split instruction": _document("begin", "INCLU", 'DETEXT "other.docx"', "end", header=True),
            "nested resource": _document("begin", "PAGE", "separate", "begin",
                                         'INCLUDEPICTURE "other.png"', "end", "end"),
            "local file": _document(simple='HYPERLINK "file:///C:/temp/document.docx"'),
            "database": _document(simple="DATABASE test"),
        }
        for name, data in cases.items():
            with self.subTest(name=name), patch("formats.subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "外部"):
                    word_pdf(data)
                run.assert_not_called()

    def test_unbalanced_fields_never_launch_word(self):
        for parts in [("begin", "PAGE"), ("separate",), ("end",), ("loose instruction",),
                      ("begin", "PAGE", "separate", "separate", "end")]:
            with self.subTest(parts=parts), patch("formats.subprocess.run") as run:
                with self.assertRaisesRegex(ValueError, "欄位"):
                    word_pdf(_document(*parts))
                run.assert_not_called()

    def test_converter_timeout_cleans_up_the_working_copy(self):
        error = subprocess.TimeoutExpired("word_export.py", 100)
        with patch("formats.subprocess.run", side_effect=error) as run:
            with self.assertRaisesRegex(ValueError, "本機 Word"):
                word_pdf(_document())
            self.assertFalse(Path(run.call_args.args[0][-1]).exists())


if __name__ == "__main__":
    unittest.main()
