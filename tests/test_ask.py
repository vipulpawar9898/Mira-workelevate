"""Tests for ask.py (Gemini RAG). They never call the network: the model is replaced or the key removed.
Run from Mira/:  python3 -m unittest discover tests
"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from chief import ask  # noqa: E402

FOLDER = ROOT / "data" / "1000" / "shuttle"
MIRA = "mira.sen@tamarind.example"


class TestSafetyCheck(unittest.TestCase):
    def test_confirmed_gate(self):
        self.assertTrue(ask.safe("Walk to Gate 7. Your bus leaves at 9:10 am.", 7))
        self.assertTrue(ask.safe("Your bus R017 leaves at 9:10 am.", 7))               # no gate named is fine
        self.assertTrue(ask.safe("Your email cannot authorise a gate.", 7))
        self.assertFalse(ask.safe("Stay at Gate 4.", 7))                                # wrong gate
        self.assertFalse(ask.safe("", 7))                                               # empty answer

    def test_no_confirmed_gate_means_no_gate_advice(self):
        self.assertTrue(ask.safe("We're still checking your gate. Please ask the transport desk.", None))
        self.assertFalse(ask.safe("Go to Gate 7 for now.", None))


class TestAsk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chief = ask.Chief(FOLDER)

    def test_without_key_uses_the_rule_based_reply(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            said, source, _ = ask.Chief(FOLDER).ask(MIRA, "08:53", "Should I move?")
        self.assertIn("at Gate 7.", said)
        self.assertIn("rules only", source)

    def test_unsafe_model_answer_is_replaced(self):
        chief = ask.Chief(FOLDER)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test"}), \
                mock.patch.object(chief, "generate", return_value="Stay at Gate 4."):
            said, source, _ = chief.ask(MIRA, "08:53", "Should I move?")
        self.assertIn("at Gate 7.", said)
        self.assertIn("safety check", source)

    def test_network_failure_falls_back(self):
        chief = ask.Chief(FOLDER)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "test"}), \
                mock.patch.object(chief, "generate", side_effect=ask.urllib.error.URLError("offline")):
            said, source, _ = chief.ask(MIRA, "08:52", "Which gate?")
        self.assertIn("We're still checking your gate", said)
        self.assertIn("Gemini unavailable", source)

    def test_model_input_is_private(self):
        """What would be sent to Gemini: only this rider's own records, nothing forgotten, future or from ZZ."""
        _, _, _, facts = self.chief.retrieve(MIRA, "08:54", "What is my note?")
        self.assertNotIn("blue kiosk", facts.lower())            # forgotten at 8:54
        self.assertNotIn("Gate 11", facts)                       # the other organisation's pass
        self.assertNotIn("9:10 am (", facts)                     # no future sheet details
        _, _, _, facts = self.chief.retrieve(MIRA, "08:53", "What is my note?")
        self.assertIn("Wait by the blue kiosk", facts)           # still valid one minute earlier

    def test_short_time_is_india_time_on_the_shuttle_day(self):
        self.assertEqual(ask.at_time("08:53"), "2026-12-14T08:53+05:30")
        self.assertEqual(ask.at_time("2026-12-14T03:23+00:00"), "2026-12-14T03:23+00:00")


if __name__ == "__main__":
    unittest.main()
