"""In-memory compatibility tests for glyph-only PDF replay."""

import unittest
from unittest.mock import patch

import pymupdf as pdf

from pdf_fallback import remove_text
from pdf_formats import _aligned_blocks, render_pdf


def _pairs(page, phrase):
    return [(b, "譯文") for b in _aligned_blocks(page) if phrase in b.text]


def _saved(document):
    return pdf.open(stream=document.tobytes(garbage=3, deflate=True), filetype="pdf")


class FallbackTests(unittest.TestCase):
    def test_dense_image_placements_skip_native_redaction(self):
        with pdf.open() as source:
            page = source.new_page()
            page.insert_text((55, 72), "Annual report", fontsize=18)
            data = source.tobytes()
        stages = []
        with patch.object(pdf.Page, "get_images", return_value=[None] * 200), \
                patch.object(pdf.Page, "read_contents", return_value=b"/Im1 Do " * 30000), \
                patch.object(pdf.Page, "apply_redactions", side_effect=AssertionError):
            result = render_pdf(data, ["年度報告"], False,
                                progress=lambda *args: stages.append(args))
        self.assertIn(("retry", 1, 1), stages)
        with pdf.open(stream=result) as output:
            self.assertEqual(output[0].get_text().strip(), "年度報告")

    def test_forced_replay_for_both_exports_with_cropped_rotated_page(self):
        with pdf.open() as source:
            page = source.new_page(width=320, height=220)
            page.draw_rect((42, 38, 294, 98), color=None, fill=(0.06, 0.3, 0.28))
            page.insert_text((55, 72), "Annual report", fontsize=18, color=(1, 1, 1))
            page.set_cropbox((22, 30, 300, 198))
            page.set_rotation(90)
            data = source.tobytes()
            width, height = page.rect.width, page.rect.height
            for bilingual in (False, True):
                with self.subTest(bilingual=bilingual):
                    with patch.object(pdf.Page, "apply_redactions", side_effect=AssertionError):
                        result = render_pdf(data, ["年度報告"], bilingual, fallback_pages={1})
                    with pdf.open(stream=result) as output:
                        self.assertEqual(len(output), 1)
                        dest = output[0]
                        self.assertEqual(dest.rect.width, width * (2 if bilingual else 1))
                        self.assertEqual(dest.rect.height, height)
                        self.assertEqual(len(dest.search_for("Annual report")), int(bilingual))
                        self.assertEqual(len(dest.search_for("年度報告")), 1)
                        if bilingual:
                            self.assertEqual(dest.get_pixmap(clip=page.rect).samples,
                                             page.get_pixmap().samples)

    def test_cropped_colored_table_image_and_live_text(self):
        with pdf.open() as doc:
            page = doc.new_page(width=440, height=330)
            page.draw_rect((42, 54, 386, 114), color=None, fill=(0.04, 0.29, 0.28))
            page.draw_line((236, 54), (236, 114), color=(1, 0.7, 0.2), width=2)
            page.insert_text((61, 94), "Original title", fontsize=22, color=(1, 1, 1))
            page.insert_text((270, 94), "123.45", fontsize=18, color=(1, 1, 1))
            image = pdf.Pixmap(pdf.csRGB, pdf.IRect(0, 0, 40, 40), False)
            image.set_rect(image.irect, (196, 94, 76))
            page.insert_image((42, 132, 132, 222), pixmap=image)
            page.insert_text((55, 183), "Remove", fontsize=15)
            page.draw_line((170, 210), (370, 165), color=(1, 0, 0), width=2)
            page.set_cropbox((22, 38, 408, 287))
            original = page.get_pixmap()
            regions = _pairs(page, "Original title") + _pairs(page, "Remove")
            self.assertEqual(len(regions), 2)
            with patch.object(pdf.Page, "apply_redactions", side_effect=AssertionError):
                remove_text(page, regions)
            page.insert_text((39, 56), "新標題", fontsize=18, fontname="china-t",
                             color=(1, 1, 1))
            with _saved(doc) as output:
                result = output[0]
                self.assertEqual(result.cropbox, page.cropbox)
                self.assertEqual(result.rect, page.rect)
                self.assertFalse(result.search_for("Original title"))
                self.assertFalse(result.search_for("Remove"))
                self.assertIn("123.45", result.get_text())
                self.assertIn("新標題", result.get_text())
                self.assertEqual(len(result.get_images()), 1)
                self.assertGreaterEqual(len(result.get_drawings()), 3)
                pix = result.get_pixmap()
                for pos in [(23, 22), (214, 42), (72, 109), (148, 171)]:
                    self.assertEqual(pix.pixel(*pos), original.pixel(*pos))
                # The removed word was drawn over an image. No opaque patch
                # should be visible anywhere in its old footprint.
                area = regions[1][0].box.irect
                for y in range(area.y0, area.y1):
                    for x in range(area.x0, area.x1):
                        self.assertEqual(pix.pixel(x, y), (196, 94, 76))

    def test_reused_form_is_only_changed_in_target_location(self):
        with pdf.open() as doc, pdf.open() as form:
            tile = form.new_page(width=120, height=80)
            tile.draw_rect((0, 0, 120, 80), color=None, fill=(0.9, 0.9, 0.9))
            tile.insert_text((12, 46), "Shared label", fontsize=12)
            for _ in range(2):
                page = doc.new_page(width=320, height=140)
                for x in (10, 175):
                    page.show_pdf_page(pdf.Rect(x, 15, x + 120, 95), form, 0)
            first = doc[0]
            matches = _pairs(first, "Shared label")
            self.assertEqual(len(matches), 2)
            remove_text(first, [min(matches, key=lambda item: item[0].box.x0)])
            with _saved(doc) as output:
                kept = output[0].search_for("Shared label")
                self.assertEqual(len(kept), 1)
                self.assertGreater(kept[0].x0, 175)
                self.assertEqual(len(output[1].search_for("Shared label")), 2)

    def test_rotated_glyphs_and_wrapped_lines(self):
        with pdf.open() as doc:
            page = doc.new_page(width=320, height=200)
            page.insert_text((40, 47), "First line\nSecond line", fontsize=12)
            page.insert_text((45, 154), "Unchanged", fontsize=15)
            page.insert_text((294, 135), "Vertical text", fontsize=11, rotate=90)
            pairs = [(b, "譯文") for b in _aligned_blocks(page) if b.text != "Unchanged"]
            remove_text(page, pairs)
            with _saved(doc) as output:
                self.assertEqual(output[0].get_text().strip(), "Unchanged")

    def test_empty_selection_and_full_text_removal(self):
        with pdf.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 70), "Only text", fontsize=18)
            old = page.read_contents()
            remove_text(page, [])
            self.assertEqual(page.read_contents(), old)
            remove_text(page, _pairs(page, "Only text"))
            self.assertFalse(page.get_text().strip())
            page.insert_text((40, 70), "Replacement", fontsize=18)
            with _saved(doc) as output:
                self.assertEqual(output[0].get_text().strip(), "Replacement")


if __name__ == "__main__":
    unittest.main()
