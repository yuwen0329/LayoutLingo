"""Check Chinese prose cleanup independently of the translation engine and PDF layout."""
import unittest

from cjk_text import clean_cjk_text


class ChineseTypographyTests(unittest.TestCase):
    def check(self, source, expected):
        actual = clean_cjk_text(source)
        self.assertEqual(actual, expected)
        self.assertEqual(clean_cjk_text(actual), actual, "cleanup must be idempotent")

    def test_academic_paragraph(self):
        self.check(
            "冷 藏 櫃的熱 負荷 , 來自空 氣滲透。 然而, 這些 計 算 可 能 失 準 . 因 此, 採用灰盒模型.",
            "冷藏櫃的熱負荷，來自空氣滲透。然而，這些計算可能失準。因此，採用灰盒模型。",
        )
        self.check("系統 ( 低 溫冷 藏 櫃 ) , “ 氣 幕 ” 是關 鍵 .", "系統（低溫冷藏櫃），「氣幕」是關鍵。")
        self.check("模 型 (稱 為“個 案” ) , 另 見 (中文(簡 體) ).", "模型（稱為「個案」），另見（中文（簡體））。")
        self.check("變 數 : 測試 ; 是否達 標 ? 已 達 標 !", "變數：測試；是否達標？已達標！")
        self.check("第 一 段 。   第 二 段 ；  如 下 ：  1.2 kW。", "第一段。第二段；如下：1.2 kW。")

    def test_scientific_notation_and_foreign_words(self):
        self.check("用 Python API 及 EnergyPlus 模 擬， 採 用應用程式介面 (API) .",
                   "用 Python API 及 EnergyPlus 模擬，採用應用程式介面（API）。")
        self.check("圖 3.1 的 溫 度為 −12.5 °C 至 23.0 °C, 濕度為 70–80%, 結果 見 表 1.",
                   "圖 3.1 的溫度為 −12.5 °C 至 23.0 °C，濕度為 70–80%，結果見表 1。")
        self.check("冷 凍 櫃為 −12.5 °C. 負 荷 為 200 W.\n", "冷凍櫃為 −12.5 °C。負荷為 200 W。\n")
        self.check("假 設 Q = m × cₚ (T₂ − T₁), 其 中 m = 2.1 × 10⁻³ kg/s。",
                   "假設 Q = m × cₚ (T₂ − T₁)，其中 m = 2.1 × 10⁻³ kg/s。")
        self.check("使 用 f(x, y) = (x + y) / 2， 變 數 x != y； 另 外 0 ≤ α ≤ 1。",
                   "使用 f(x, y) = (x + y) / 2，變數 x != y；另外 0 ≤ α ≤ 1。")
        for sample in [
            "觀測值 1,234.56 W/(m²·K) 與 12\u202f500 J，時間 08:30、比例 1:2。",
            "誤差 0.001 ± 3.5% (n = 24)；模型名稱 Air Conditioning and Refrigeration。",
            "請參考 Bonnema et al. (2024) 和 Smith, J. (2010) 的研究。",
            "EnergyPlus: an example. This is valid English, e.g. Section 3.1 (a).",
            "請保留檔案「模型.csv」以及模型 v2.3.4。",
            "電郵 research.team+report@example.org 或 team@lab.edu.tw。",
        ]:
            with self.subTest(sample=sample):
                self.check(sample, sample)

    def test_protected_syntax(self):
        url = "https://example.org/中文/專案?選項=1,高度=2.0&next=a:b#圖1"
        self.check("請 見 " + url + "。  另 見 附 錄。", "請見 " + url + "。另見附錄。")
        math = r"$T_{空 氣} + T_{食 物}$、\(Q = 熱 量 / t\)、\[k = 1.23\]"
        self.check("依 據 " + math + " 的 結 果。", "依據 " + math + " 的結果。")

    def test_preserve_line_boundaries_and_indent(self):
        self.check("  模 型 。   \r\n\t  另 外 ，  這 裡\n\n　　圖 表\t測 量 值\r最後 一 行   ",
                   "  模型。   \r\n\t  另外，這裡\n\n　　圖表\t測量值\r最後一行   ")
        self.check("冷\u00a0凍\u2009櫃\u200b模　型。　新 段。", "冷凍櫃模型。新段。")
        self.check("甲 乙\v  丙 丁\f戊 己\u2028一 二\u2029 三 四", "甲乙\v  丙丁\f戊己\u2028一二\u2029 三四")
        for sample in ["", "   ", "\n\t", "\t\t\n", "  ABC  123  ", "(1)\t(A)\n\n"]:
            with self.subTest(sample=sample):
                self.check(sample, sample)


if __name__ == "__main__":
    unittest.main()
