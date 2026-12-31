"""Layout regressions for split paragraphs, columns and formula fragments."""
import unittest
import pymupdf as pdf

from pdf_formats import _Block, extract_pdf, render_pdf
from pdf_typography import compose_columns, fixed_notation, wrap


def paragraph(x, y, n=4, *, indent=0, last=216, content=None):
    lines = [pdf.Rect(x+(indent if not i else 0), y+i*13, x+(last if i==n-1 else 216), y+i*13+10) for i in range(n)]
    return _Block(content or "This is an artificially split portion of a long original paragraph",
                  pdf.Rect(x,y,x+216,lines[-1].y1), lines, 10, (0,0,0), 4, (1,0))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.font = pdf.Font("cjk")

    def test_split_abstract_keeps_columns_and_indent(self):
        a = paragraph(25,50,5)
        b = paragraph(25,115,5,indent=15)
        c = paragraph(260,50,10)
        items = [(a,"本研究使用實測資料建立模型，並評估其預測能力。"*3),
                 (c,"這是另一欄的內文。"*12),
                 (b,"溫度的變化趨勢可用於評估冷藏系統的效能。"*3)]
        plan = compose_columns(items, [a,b,c], self.font, lambda *_:False)
        self.assertIsNone(plan[id(b)])
        for block, other in [(a,b), (c,c)]:
            rows, size = plan[id(block)].rows, plan[id(block)].size
            self.assertGreater(len(rows),3)
            self.assertLessEqual(rows[-1][2],other.box.y1)
            self.assertGreater(rows[-1][2],other.box.y1-25)
            for text,x,y in rows:
                self.assertGreaterEqual(x,block.box.x0)
                self.assertLessEqual(x+self.font.text_length(text,fontsize=size),block.box.x1+.01)
            self.assertTrue(all(1.2*size < r[2]-l[2] < 2*size for l,r in zip(rows,rows[1:])))
        self.assertEqual([x for s,x,_ in plan[id(a)].rows if s.startswith("溫度")][0],40)

    def test_rule_and_inline_equation_stop_reflow(self):
        a = paragraph(10,10)
        b = paragraph(10,62)
        items=[(a,"專案計畫與年度製造成本。"*4),(b,"下方儲存格的資料。"*6)]
        plan=compose_columns(items,[a,b],self.font,lambda *_:True)
        self.assertIsNotNone(plan[id(a)])
        self.assertIsNotNone(plan[id(b)])
        obstacle=paragraph(90,41,1,content="Q")
        self.assertFalse(compose_columns(items,[a,b,obstacle],self.font,lambda *_:False))

    def test_punctuation_and_english_words(self):
        sample="甲乙丙丁，接著「測試」中文與模型。"
        lines=list(wrap(sample,self.font,4))
        self.assertEqual("".join(lines),sample)
        for line in lines:
            self.assertNotIn(line[0],"，。」")
            self.assertNotEqual(line[-1],"「")
        self.assertIn("API", " ".join(wrap("使用工具API進行測試",self.font,5)))

    def test_notation_remains_a_part_of_the_source(self):
        with pdf.open() as doc:
            page=doc.new_page(width=240,height=180)
            page.insert_text((10,25),"Annual report",fontsize=12)
            page.insert_text((10,90),"Q",fontname="tiit",fontsize=11)
            page.insert_text((19,94),"walls",fontsize=5.8)
            page.insert_text((10,120),"HVAC",fontsize=10)
            original=doc.tobytes()
        self.assertEqual(extract_pdf(original),["Annual report"])
        with pdf.open(stream=render_pdf(original,["年度報告"],True)) as result:
            self.assertEqual(len(result),1)
            page=result[0]
            self.assertIn("年度報告",page.get_text())
            self.assertEqual(page.get_pixmap(clip=(0,60,240,135)).samples,
                             page.get_pixmap(clip=(240,60,480,135)).samples)
        self.assertFalse(fixed_notation(paragraph(10,10,1,content="REPORT")))

    def test_justified_words_are_not_individual_translations(self):
        with pdf.open() as doc:
            page=doc.new_page()
            x=30
            words="To view a copy of this license, visit".split()
            for word in words:
                page.insert_text((x,30),word, fontsize=10)
                x+=pdf.get_text_length(word,fontsize=10)+11
            source=doc.tobytes()
            self.assertEqual(extract_pdf(source),[" ".join(words)])
            with pdf.open(stream=render_pdf(source,["授權條款請見下方網址。"],False)) as result:
                self.assertIn("授權條款",result[0].get_text())
