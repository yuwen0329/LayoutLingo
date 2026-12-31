"""Exercise actual PDF streams, including page geometry and painted pixels."""

import unittest

import pymupdf as pdf

from pdf_formats import _join, build_pdf, extract_pdf, render_pdf


def _report():
    with pdf.open() as doc:
        page = doc.new_page(width=400, height=280)
        page.draw_rect((0, 0, 400, 74), color=None, fill=(0.07, 0.25, 0.31))
        page.insert_text((24, 46), "Annual Report", fontname="hebo", fontsize=22, color=(1, 1, 1))
        page.draw_rect((24, 98, 376, 178), color=(0.3, 0.5, 0.6), fill=(0.93, 0.97, 0.95))
        page.draw_line((24, 138), (376, 138), color=(0.3, 0.5, 0.6))
        page.draw_line((220, 98), (220, 178), color=(0.3, 0.5, 0.6))
        for pos, value in (((32, 123), "Category"), ((230, 123), "Quantity"),
                           ((32, 163), "Technical books"), ((230, 163), "125")):
            page.insert_text(pos, value, fontsize=13)
        page.insert_text((374, 266), "Version", fontsize=12, rotate=90)
        image = pdf.Pixmap(pdf.csRGB, (0, 0, 32, 32), False)
        image.set_rect(image.irect, (197, 123, 103))
        page.insert_image((24, 200, 80, 256), pixmap=image)
        return doc.tobytes()


_ORIGINAL = ["Annual Report", "Category", "Quantity", "Technical books", "125", "Version"]
_TRANSLATED = ["年度報告", "類別", "數量", "技術書籍", "125", "版本"]


class PdfTests(unittest.TestCase):
    def test_wrapped_path_preserves_hyphens_but_prose_still_joins(self):
        self.assertEqual(_join(["See https://example.org/papers/", "2025/11/cases-", "in-stores/. End."]),
                         "See https://example.org/papers/2025/11/cases-in-stores/. End.")
        self.assertEqual(_join(["See https://example.org/", "The next sentence."]),
                         "See https://example.org/ The next sentence.")
        self.assertEqual(_join(["Refriger-", "ation"]), "Refrigeration")

    def test_translation_only_preserves_artwork_and_cells(self):
        data = _report()
        self.assertEqual(extract_pdf(data), _ORIGINAL)
        result = render_pdf(data, _TRANSLATED, False)
        with pdf.open(stream=data) as source, pdf.open(stream=result) as doc:
            self.assertEqual(len(doc), 1)
            page = doc[0]
            self.assertEqual(page.rect, source[0].rect)
            text = page.get_text()
            for old, new in zip(_ORIGINAL, _TRANSLATED):
                if old != new:
                    self.assertNotIn(old, text)
                self.assertIn(new, text)
            self.assertIn("數量", page.get_textbox((220, 98, 376, 138)))
            self.assertIn("技術書籍", page.get_textbox((24, 138, 220, 178)))
            orig, output = source[0].get_pixmap(), page.get_pixmap()
            for point in [(15, 20), (47, 230), (220, 116), (212, 138), (355, 167)]:
                self.assertEqual(output.pixel(*point), orig.pixel(*point))

    def test_bilingual_original_at_left_translated_at_right(self):
        data = _report()
        with pdf.open(stream=render_pdf(data, _TRANSLATED, True)) as doc:
            page = doc[0]
            self.assertEqual(page.rect, pdf.Rect(0, 0, 800, 280))
            self.assertIn("Annual Report", page.get_textbox((0, 0, 400, 280)))
            self.assertIn("年度報告", page.get_textbox((400, 0, 800, 280)))
            self.assertNotIn("Annual Report", page.get_textbox((400, 0, 800, 280)))
            pixels = page.get_pixmap()
            self.assertEqual(pixels.pixel(45, 220), pixels.pixel(445, 220))

    def test_rotated_cropped_pages_and_blank_pages(self):
        with pdf.open() as source:
            for rotation in [0, 90, 180, 270]:
                page = source.new_page(width=300, height=280)
                page.insert_text((50, 65), "Annual report", fontsize=18)
                page.set_cropbox((30, 30, 280, 270))
                page.set_rotation(rotation)
            source.new_page()
            data = source.tobytes()
            with pdf.open(stream=render_pdf(data, ["年度報告"] * 4, True)) as doc:
                self.assertEqual(len(doc), len(source))
                for i, page in enumerate(doc):
                    rect = source[i].rect
                    self.assertEqual(page.rect.width, rect.width * 2)
                    self.assertEqual(page.rect.height, rect.height)
                    if i < 4:
                        self.assertIn("年度報告", page.get_text())
                        original = page.search_for("Annual report")[0]
                        translated = page.search_for("年度報告")[0]
                        # Both rotations and non-centred crop margins are preserved.
                        axis = 1 if i in (0, 2) else 0
                        offset = rect.width if axis == 0 else 0
                        self.assertAlmostEqual(translated[axis] - offset, original[axis], delta=2)

    def test_table_lines_split_adjacent_rows_but_not_wrapped_text(self):
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((20, 40), "A wrapped", fontsize=11)
            page.insert_text((20, 53), "paragraph.", fontsize=11)
            page.draw_line((10, 57), (180, 57))
            page.insert_text((20, 66), "Next row", fontsize=11)
            self.assertEqual(extract_pdf(doc.tobytes()), ["A wrapped paragraph.", "Next row"])

    def test_overflow_uses_numbered_continuation(self):
        entries = _TRANSLATED.copy()
        entries[1] = "較長的譯文需要足夠的空間，才能完整保留內容。" * 8
        with pdf.open(stream=render_pdf(_report(), entries, False)) as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn("[1]", doc[0].get_textbox((24, 98, 220, 138)))
            self.assertIn(entries[1], doc[1].get_text().replace("\n", ""))

    def test_reflow_export_paginated_in_both_modes(self):
        text = "繁體中文、日本語、한국어。" * 180
        for bilingual in (False, True):
            with self.subTest(bilingual=bilingual):
                result = build_pdf(["Original"], [text], bilingual)
                with pdf.open(stream=result) as doc:
                    self.assertGreater(len(doc), 1)
                    output = "".join(page.get_text() for page in doc)
                    self.assertEqual("Original" in output, bilingual)
                    self.assertEqual(output.count("繁"), 180)
                    self.assertEqual(output.count("한"), 180)

    def test_unusable_pdf_and_wrong_translation_count(self):
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 50), "Invisible OCR", render_mode=3)
            with self.assertRaisesRegex(ValueError, "掃描"):
                extract_pdf(doc.tobytes())
            encrypted = doc.tobytes(encryption=pdf.PDF_ENCRYPT_AES_256,
                                    owner_pw="owner", user_pw="password")
            with self.assertRaisesRegex(ValueError, "密碼"):
                extract_pdf(encrypted)
        with self.assertRaisesRegex(ValueError, "無法讀取"):
            extract_pdf(b"not a PDF")
        with self.assertRaisesRegex(ValueError, "段落數"):
            render_pdf(_report(), [], True)
        with self.assertRaisesRegex(ValueError, "段落數"):
            build_pdf(["missing"], [], False)

    def test_annotations_and_interactive_form_handling(self):
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((30, 50), "Report", fontsize=18)
            page.add_freetext_annot((40, 160, 200, 200), "Title")
            data = doc.tobytes()
            self.assertEqual(extract_pdf(data), ["Report", "Title"])
            with pdf.open(stream=render_pdf(data, ["報告", "標題"], False)) as result:
                self.assertIn("標題", result[0].get_text())
                self.assertNotIn("Title", result[0].get_text())
            widget = pdf.Widget()
            widget.field_type = pdf.PDF_WIDGET_TYPE_TEXT
            widget.field_name = "Name"
            widget.rect = pdf.Rect(30, 250, 150, 300)
            page.add_widget(widget)
            with self.assertRaisesRegex(ValueError, "表單"):
                extract_pdf(doc.tobytes())


if __name__ == "__main__":
    unittest.main()
