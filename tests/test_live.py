"""Tests for live.py: duplicates change nothing, corrections replace, only affected answers move.
Run from Mira/:  python3 -m unittest discover tests
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from chief import live  # noqa: E402


class TestLiveDemo(unittest.TestCase):
    def run_demo(self, size, watch):
        return live.run(ROOT / "data" / size / "shuttle", ROOT / "demo" / ("live-events-%s.jsonl" % size), watch)

    def test_story_1000(self):
        out = self.run_demo("1000", ["xadddaea77f48"])
        events = out.split("\nEvent ")
        self.assertIn("We're still checking your gate", events[1])      # staff now say Gate 4: disagreement
        self.assertIn("Duplicate of an event already applied: nothing re-answered, nothing changed", events[2])
        self.assertIn("Walk to Gate 7.", events[3])                      # correction restores agreement
        self.assertIn("note added", events[4])
        self.assertIn('Your saved note: "Meet Robin at the canteen"', events[4])
        self.assertIn("incremental answers match a full recomputation", out)

    def test_story_10000_and_robin_is_untouched(self):
        out = self.run_demo("10000", ["x79d029af5305", "x85af90aa8608"])
        self.assertIn("incremental answers match a full recomputation", out)
        first = out.split("\nEvent ")[1]
        self.assertIn("Now x79d029af5305 (9:00): We're still checking your gate", first)
        self.assertIn("Now x85af90aa8608 (9:00): Stay at Gate 4.", first)   # Robin's bus is a different trip
        self.assertNotIn("x85af90aa8608 (robin", first)                    # and his answer is not in the changed list


if __name__ == "__main__":
    unittest.main()
