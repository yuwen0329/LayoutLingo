"""Offline classification and translation of independent and mixed research topics."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import app
from domain_profiles import CATALOG, Catalog, resolve_domain
from engine import _chunks, detect, translate
import install_models
from terminology import plan_terms


def echo(pair, phrases, progress):
    return list(phrases)


# Each heading supplies context for a second, potentially ambiguous caption.
EXAMPLES = [
    ("ai", "Neural networks for classifying fruit", "Transformer", "Transformer 模型"),
    ("biology", "Gene expression in plant tissues", "Cell", "細胞"),
    ("chemistry", "Molecular orbitals and electrons", "Bond", "化學鍵"),
    ("civil", "Seismic design of reinforced concrete bridges", "Load", "載重"),
    ("computing", "Object-oriented programming in practice", "Class", "類別"),
    ("economics", "Central banks and monetary policy", "Bond", "債券"),
    ("education", "Formative assessment in schools", "Class", "班級"),
    ("electrical", "Temperature of integrated circuits", "Transformer", "變壓器"),
    ("energy", "Battery storage systems for remote villages", "Cell", "電池單元"),
    ("environment", "Air quality index in city centers", "Wastewater treatment", "廢水處理"),
    ("law", "The burden of proof in court", "Case", "案件"),
    ("linguistics", "Noun phrases in spoken English", "Case", "格"),
    ("materials", "Dislocation density in aluminum", "Young’s modulus", "楊氏模數"),
    ("mechanics", "Finite element analysis of turbine blades", "Stress", "應力"),
    ("medicine", "Outcomes of a randomized controlled trial", "Case", "病例"),
    ("physics", "Relativistic quantum mechanics", "Field", "場"),
    ("psychology", "Perceived stress among caregivers", "Stress", "壓力"),
    ("refrigeration", "Energy use of refrigerated display cases", "Case", "展示櫃"),
    ("statistics", "Likelihood ratio tests for matched samples", "Power", "檢定力"),
]


class TopicSelectionTests(unittest.TestCase):
    def test_literal_entries_are_reachable(self):
        folder = Path(__file__).resolve().parents[1] / "domains"
        for domain, *_ in EXAMPLES:
            data = json.loads((folder / f"{domain}.json").read_text(encoding="utf-8-sig"))
            for source, expected in data["terms"].items():
                with self.subTest(domain=domain, term=source):
                    self.assertEqual("".join(plan_terms(source, (domain,)).parts), expected)

    def test_shipped_fields_and_repeated_headings(self):
        self.assertFalse(CATALOG.errors)
        self.assertLessEqual({row[0] for row in EXAMPLES}, CATALOG.labels.keys())
        for domain, title, caption, target in EXAMPLES:
            with self.subTest(domain=domain), patch("engine._step", side_effect=echo):
                details = {}
                _, result = translate([title, caption, caption], "en", "zh-TW", details=details)
                self.assertEqual(details["domain"], domain)
                self.assertTrue(details["evidence"])
                self.assertEqual(result[1:], [target, target])

    def test_weak_cues_need_variety_and_no_unrelated_matches(self):
        self.assertEqual(resolve_domain(iter(["Patients", "Medication", "Clinical diagnosis"]), "auto"),
                         "medicine")
        for samples in (["The court"] * 20, ["Stress", "Case", "Culture"],
                        ["A study on art history", "We compared photographs in two museums."],
                        ["Deep learning", "Monetary policy"]):
            self.assertEqual(resolve_domain(samples, "auto"), "general")

    def test_headings_and_reference_list(self):
        paper = ["A study of monetary policy", "Keywords", "Interest rates",
                 "A survey of clinical trials.", "6. References", "Neural networks"] + ["Machine learning"]*10
        choice = CATALOG.select(paper)
        self.assertEqual(choice.primary, "economics")
        self.assertNotIn("ai", choice.scopes[-1])
        self.assertEqual(choice.scopes[3][0], "medicine")
        with patch("engine._step", side_effect=echo):
            details = {}
            source = "Annual report\nWe compared local power.\nReferences\nStatistical power and hypothesis testing"
            _, result = translate([source], "en", "zh-TW", details=details)
            self.assertEqual(details["domain"], "general")
            self.assertEqual(result, [source])

    def test_untrusted_document_text_is_only_evidence(self):
        # Filenames, emails, template variables and URL paths must not trigger a topic.
        text = "https://example.org/clinical-trial {{neural network}} machine-learning.txt x@power-grid.org"
        info = {}
        _, result = translate([text], "en", "zh-TW", details=info)
        self.assertEqual(info["domain"], "general")
        self.assertEqual(result, [text])

    def test_mixed_sections_keep_distinct_translations_of_same_caption(self):
        lines = ["Clinical trial", "Case", "Judicial review", "Case",
                 "Refrigerated display cases", "Case"]
        for text in (lines, ["\r\n".join(lines)]):
            with self.subTest(text=text), patch("engine._step", side_effect=echo):
                _, out = translate(text, "en", "zh-TW")
                self.assertEqual("\r\n".join(out).split("\r\n")[1::2], ["病例", "案件", "展示櫃"])

    def test_general_manual_and_non_chinese_routes(self):
        for source, target, mode, expected, sense in [
            ("en", "zh-TW", "general", "general", "Case"),
            ("en", "zh-TW", "law", "law", "案件"),
            ("en", "zh-CN", "medicine", "medicine", "病例"),
            ("en", "ja", "law", "general", "Case"),
            ("fr", "zh-TW", "medicine", "general", "Case"),
        ]:
            with self.subTest(mode=mode, language=source+target), patch("engine._step", side_effect=echo):
                info = {}
                _, out = translate(["Refrigerated cases", "Case"], source, target, domain=mode, details=info)
                self.assertEqual((info["domain"], out[1]), (expected, sense))

    def test_scientific_headings_and_local_exceptions(self):
        with patch("engine._step", side_effect=echo):
            _, lines = translate(["Machine learning and deep learning", "Transformer"], "en", "zh-TW")
            self.assertEqual(lines, ["機器學習與深度學習", "Transformer 模型"])
            _, lines = translate(["Power transformer", "Transformer model", "Current transformer"],
                                 "en", "zh-TW")
            self.assertEqual(lines, ["電力變壓器", "變壓器模型", "比流器"])
        current = plan_terms("The current study measured the current.", ("electrical",))
        self.assertEqual(current.parts[1::2], ("電流",))
        self.assertEqual(plan_terms("in this case", ("medicine",)).parts[1], "在這種情況下")
        self.assertEqual(plan_terms("case-control studies", ("medicine",)).parts[1], "病例對照研究")
        self.assertEqual(plan_terms("Neural‑networks", ("ai",)).parts[1], "神經網路")
        self.assertEqual(plan_terms("classroom", ("computing",)).parts, ("classroom",))

    def test_punctuation_and_long_terms(self):
        text = "The study of " * 17 + "randomized controlled trials in the community"
        parts = list(_chunks(text, keep_terms=True, scope=("medicine",)))
        self.assertTrue(any("randomized controlled trials" in s for s in parts))
        self.assertEqual("".join(parts), text)
        self.assertEqual(resolve_domain(["Clinical. Trial"], "auto"), "general")

    def test_script_minorities_and_primary_scripts(self):
        self.assertEqual(detect(["Power transformer design for a distribution network in Tokyo (トーキョー)"]), "en")
        self.assertEqual(detect(["これは日本語です"]), "ja")
        self.assertEqual(detect(["한국어입니다"]), "ko")

    def test_extensible_literal_files_and_invalid_files_are_isolated(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"astronomy.json").write_text(json.dumps({
                "label": "天文學", "strong": ["planetary nebula"], "cues": ["orbit"],
                "terms": {"star": "恆星"}}), encoding="utf-8")
            (root/"unsafe.json").write_text('{"label":"bad","strong":["(.*)"],"terms":{"x":"y"}}')
            (root/"broken.json").write_text("{")
            custom = Catalog(root)
            self.assertEqual(custom.errors, ["broken.json", "unsafe.json"])
            self.assertEqual(custom.select(["Planetary nebula"]).primary, "astronomy")
            with patch("engine.CATALOG", custom), patch("terminology.CATALOG", custom), \
                    patch("engine._step", side_effect=echo):
                self.assertEqual(translate(["Planetary nebula", "Stars"], "en", "zh-TW")[1][1], "恆星")

    def test_concurrent_jobs_do_not_share_context(self):
        def one(example):
            domain, title, caption, target = example
            job = app.Job()
            job.run("txt", (title + "\n" + caption).encode(), "en", "zh-TW", False)
            info = job.info()
            self.assertEqual(info["status"], "done")
            self.assertEqual((info["domain"], info["translations"][-1]), (domain, target))
            self.assertTrue(info["evidence"])
        with patch("engine._step", side_effect=echo), ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(one, EXAMPLES))

    @unittest.skipUnless(install_models.installed("en_zh"), "Install the English–Chinese language pack")
    def test_real_offline_sentences_and_no_marker_leaks(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")), \
                patch("socket.getaddrinfo", side_effect=AssertionError("DNS")):
            for title, phrase, word in [
                ("Judicial review", "The case is under review.", "案件"),
                ("Clinical trial", "The case was recorded.", "病例"),
                ("Finite element analysis", "The stress was measured.", "應力"),
                ("Cognitive behavioral therapy", "The stress was measured.", "壓力"),
                ("Power transformer", "The transformer was tested.", "變壓器"),
                ("Machine learning", "The transformer was tested.", "Transformer 模型"),
            ]:
                with self.subTest(title=title):
                    _, result = translate([title, phrase], "auto", "zh-TW")
                    self.assertIn(word, result[1])
                    self.assertNotRegex(result[1], r"\{\s*\d+\s*\}|機車|號機|韓語")


if __name__ == "__main__":
    unittest.main()
