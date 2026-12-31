"""Domain selection, ambiguous senses and on-device terminology integration."""

import re
import unittest
from unittest.mock import patch

import engine
import install_models
from terminology import plan_terms, resolve_domain


def _echo(pair, phrases, progress):
    """Leave unconstrained spans visible so a term cannot pass by model luck."""
    return list(phrases)


class DomainTests(unittest.TestCase):
    def test_auto_uses_specific_phrases_or_cross_paragraph_evidence(self):
        for paragraphs in (
            ["Refrigerated display cases"],
            ["A sensible case credit was recorded."],
            ["Low-temperature closed cases were tested."],
            ["HVAC performance in supermarkets", "We measured defrost cycles."],
            ["Refrigeration", "EnergyPlus simulation"],
        ):
            with self.subTest(paragraphs=paragraphs):
                self.assertEqual(resolve_domain(iter(paragraphs), "auto"), "refrigeration")

    def test_auto_avoids_unrelated_senses_and_weak_signals(self):
        for text in (
            "A judge reviewed an open case in court.",
            "The hospital recorded two clinical cases and a new patient.",
            "This phone case protects the display.",
            "Our museum has three display cases.",
            "An EnergyPlus study of lighting controls.",
            "The refrigerator was repaired.",
            "The field is case-sensitive.",
        ):
            with self.subTest(text=text):
                self.assertEqual(resolve_domain([text], "auto"), "general")

    def test_manual_modes_override_the_evidence(self):
        self.assertEqual(resolve_domain(["Closed cases"], "refrigeration"), "refrigeration")
        self.assertEqual(resolve_domain(["Refrigerated cases"], "general"), "general")
        with self.assertRaises(ValueError):
            resolve_domain(["Refrigerated cases"], "unknown")


class PhraseTests(unittest.TestCase):
    def test_compound_terms_survive_model_length_limit(self):
        text = "We measured " * 18 + "the sensible and latent case credits in the store."
        chunks = list(engine._chunks(text, keep_terms=True))
        self.assertEqual("".join(chunks), text)
        self.assertTrue(all(len(t) <= 240 for t in chunks))
        self.assertTrue(any("sensible and latent case credits" in t for t in chunks))

    def test_markers_can_change_order_but_must_be_unique(self):
        plan = plan_terms("The open case and the closed case")
        names = re.findall(r"\{\d+\}", plan.masked())
        self.assertEqual(len(names), 2)
        self.assertIsNone(plan.restore(names[0] + names[0]))
        self.assertEqual(plan.restore(names[1] + "與" + names[0]), "有門式展示櫃與開放式展示櫃")

    def test_specific_terms_consume_whole_phrases(self):
        cases = [
            ("Grey-box refrigerated display case models", ("灰[箱盒]", "展示櫃", "模型")),
            ("sensible and latent case credits", ("顯熱", "潛熱", "抵減|抵扣")),
            ("Case air temperatures", ("櫃內|櫃中", "溫度")),
            ("Open and closed cases", ("開放|開架", "有門|封閉", "展示櫃")),
        ]
        for phrase, concepts in cases:
            with self.subTest(phrase=phrase):
                plan = plan_terms(phrase)
                self.assertFalse("".join(plan.parts[::2]).strip())
                for concept in concepts:
                    self.assertRegex("".join(plan.parts[1::2]), concept)

    def test_multiple_meanings_within_a_sentence(self):
        plan = plan_terms("A case study compared a clinical case, a legal case and a refrigerated display case.")
        terms = "".join(plan.parts[1::2])
        for concept in ("個案研究|案例研究", "病例|病案", "案件|訴訟", "冷藏展示櫃"):
            self.assertRegex(terms, concept)
        self.assertEqual(terms.count("櫃"), 1)

    def test_mixed_document_does_not_relabel_legal_or_medical_cases(self):
        sentences = [
            "A judge reviewed an open case in court.",
            "The doctor reopened a closed case at the hospital.",
            "The patient asked about the case.",
            "The court dismissed the case.",
        ]
        with patch("engine._step", side_effect=_echo):
            details = {}
            _, result = engine.translate(["Refrigerated display cases", *sentences], "en", "zh-TW",
                                         domain="auto", details=details)
        self.assertEqual(details["domain"], "refrigeration")
        self.assertIn("展示櫃", result[0])
        for sentence, translated in zip(sentences, result[1:]):
            with self.subTest(sentence=sentence):
                self.assertNotIn("展示櫃", translated)

    def test_word_boundaries_and_mask_recovery(self):
        for word in ("showcase", "briefcase", "caseload", "casement"):
            self.assertNotIn("櫃", "".join(plan_terms(word).parts))
        plan = plan_terms("The refrigerated display case affects the cooling load.")
        masked = plan.masked()
        self.assertIsNone(plan.restore("missing terms"))
        self.assertIsNone(plan.restore(masked + masked))
        restored = plan.restore(masked)
        self.assertIn("展示櫃", restored)
        self.assertRegex(restored, "冷負荷|冷卻負荷")


class EngineTerminologyTests(unittest.TestCase):
    @patch("engine._step", side_effect=_echo)
    def test_domain_controls_and_target_script(self, _step):
        for domain, source, target, expected, term in [
            ("general", "Refrigerated display cases", "zh-TW", "general", None),
            ("auto", "Open cases", "zh-TW", "general", None),
            ("refrigeration", "Open cases", "zh-TW", "refrigeration", "展示櫃"),
            ("auto", "Refrigerated display cases", "zh-CN", "refrigeration", "展示柜"),
            ("auto", "Refrigerated display cases", "zh-TW", "refrigeration", "展示櫃"),
        ]:
            with self.subTest(mode=domain, source=source, target=target):
                details = {}
                lang, result = engine.translate([source], "en", target, domain=domain, details=details)
                self.assertEqual(lang, "en")
                self.assertEqual(details["domain"], expected)
                if term is None:
                    self.assertEqual(result, [source])
                else:
                    self.assertIn(term, result[0])

    @patch("engine._step", side_effect=_echo)
    def test_urls_are_not_domain_signals_or_translation_targets(self, _step):
        url = "https://example.org/HVAC/refrigeration/case?case=Open&x=X71#case"
        for label, expected in [("Read more", "general"), ("Refrigerated display case", "refrigeration")]:
            with self.subTest(label=label):
                details = {}
                _, result = engine.translate([label + " " + url], "en", "zh-TW", details=details)
                self.assertEqual(details["domain"], expected)
                self.assertEqual(result[0].count(url), 1)
        for call in _step.call_args_list:
            self.assertNotIn("example.org", " ".join(call.args[1]))

    def test_full_glossary_entry_takes_precedence(self):
        sentence = "The refrigerated display case is cold."
        preferred = "客戶指定的整句譯文。"
        custom = {"en_zh-TW": {sentence.casefold(): preferred}}
        with patch("engine._glossary", return_value=custom), patch("engine._step", side_effect=_echo):
            details = {}
            _, result = engine.translate([sentence.upper()], "en", "zh-TW", details=details)
        self.assertEqual(details["domain"], "refrigeration")
        self.assertEqual(result, [preferred])

    def test_filename_and_template_are_not_equipment(self):
        with patch("engine._step", side_effect=_echo):
            _, lines = engine.translate(["Refrigerated case: case.csv {{case}} {71} case.pdf"], "en", "zh-TW")
        self.assertIn("冷藏展示櫃", lines[0])
        self.assertIn("case.csv {{case}} {71} case.pdf", lines[0])

    def test_taiwanese_terms_survive_general_language_conversion(self):
        with patch("engine._step", side_effect=_echo):
            _, lines = engine.translate(["Load flexibility", "Estimate load flexibility."],
                                        "en", "zh-TW", domain="refrigeration")
        for line in lines:
            self.assertIn("負載調度彈性", line)

    def test_bad_model_markers_fall_back_without_losing_terms(self):
        def missing_markers(pair, phrases, progress):
            return ["測試" for _ in phrases]

        with patch("engine._step", side_effect=missing_markers):
            _, lines = engine.translate(["The refrigerated case reduces the cooling load."], "en", "zh-TW")
        self.assertEqual(lines[0].count("展示櫃"), 1)
        self.assertRegex(lines[0], "冷負荷|冷卻負荷")

    @patch("engine._step", side_effect=_echo)
    def test_user_supplied_codes_are_not_replaced_by_internal_markers(self, _step):
        for code in ("X71", "{71}"):
            with self.subTest(code=code):
                _, result = engine.translate([f"Sensor {code} monitors the case temperature."],
                                             "en", "zh-TW", domain="refrigeration")
                self.assertEqual(result[0].count(code), 1)
                self.assertRegex(result[0], "櫃內溫度|櫃中溫度")

    @unittest.skipUnless(install_models.installed("en_zh"), "Install the offline English–Chinese pack")
    def test_refrigeration_model_offline_without_marker_artifacts(self):
        url = "https://example.org/refrigeration/case?mode=HVAC&n=19"
        inputs = ["The refrigerated display case is cold.",
                  "The refrigerated case reduces the cooling load.",
                  "In this case, the grey-box model calculates sensible and latent case credits.",
                  "The model predicts case temperatures. " + url]
        details = {}
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network connection")), \
                patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS lookup")), \
                patch("engine._step", wraps=engine._step) as inference:
            source, results = engine.translate(inputs, "auto", "zh-TW", details=details)
        self.assertTrue(any(call.args[1] for call in inference.call_args_list))
        self.assertEqual((source, details["domain"]), ("en", "refrigeration"))
        self.assertEqual(len(results), len(inputs))
        self.assertIn("展示櫃", results[0])
        self.assertRegex(results[1], "冷負荷|冷卻負荷")
        self.assertRegex(results[2], "灰[箱盒]模型")
        self.assertIn("顯熱", results[2])
        self.assertIn("潛熱", results[2])
        self.assertIn(url, results[3])
        for source_text, translated in zip(inputs, results):
            with self.subTest(source=source_text):
                self.assertNotRegex(translated, re.compile(r"機車|飛機|號機|列車|X\s*7\d|\{\s*\d+\s*\}", re.I))


if __name__ == "__main__":
    unittest.main()
