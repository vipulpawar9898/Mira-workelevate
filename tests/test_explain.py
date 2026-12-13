"""Tests for explain.py: the plain-English reply, its evidence, and privacy.
Run from Mira/:  python3 -m unittest discover tests
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from chief import explain  # noqa: E402
import mira  # noqa: E402
from test_shuttle import T, World, alias, base_world, dispatch, mail, note  # noqa: E402


def text_for(index, folder, q):
    return explain.render(index, explain.Records(folder, q["org"]), q)


class TestStoryReplies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = ROOT / "data" / "1000" / "shuttle"
        cls.index = mira.Index(cls.folder)
        cls.q = {q["id"]: q for q in mira.read_table(cls.folder, "questions")}

    def say(self, qid):
        return text_for(self.index, self.folder, self.q[qid])

    def test_843_stay_at_gate_4(self):
        self.assertIn("Stay at Gate 4.", self.say("x619660816597"))

    def test_852_still_checking(self):
        out = self.say("xea9e1cec7cb9")
        self.assertIn("We're still checking your gate. Please ask the transport desk.", out)
        self.assertIn("No boarding staff confirmation is available", out)

    def test_853_walk_to_gate_7_and_names_the_tempting_mistake(self):
        out = self.say("x038050d17e3f")
        self.assertIn("Walk to Gate 7.", out)
        self.assertIn("Your bus R017 leaves at 9:10 am.", out)
        self.assertIn("mentions Gate 4", out)                       # the email's old gate is rejected, with reason
        self.assertIn("x05a9ea6c97a7", out)                         # cites the confirming record

    def test_854_forgotten_note_is_never_shown(self):
        out = self.say("x6198492962a7")
        self.assertNotIn("blue kiosk", out)
        self.assertNotIn("xca8acd885385", out)

    def test_withdrawn_and_future_records_are_never_shown(self):
        out = self.say("x6198492962a7")                            # 8:54
        self.assertNotIn("xd05aec2f7ba4", out)                      # marshal rev 4: access ended 8:52
        self.assertNotIn("x48ad3e255b7f", out)                      # marshal rev 7: expires as it is posted
        self.assertNotIn("xfe35abba3ce1", out)                      # sheet posted at 9:10
        self.assertNotIn("x1deff55f7fe9", out)                      # pass received at 9:04

    def test_other_organisation_is_never_shown(self):
        out = self.say("xadddaea77f48")
        for zz in ("xd715469cb0f3", "xcba7d14d3b56", "xf92f9e2d44e4", "Gate 11"):
            self.assertNotIn(zz, out)


class TestRobinVsMira(unittest.TestCase):
    def test_same_question_different_answers(self):
        folder = ROOT / "data" / "10000" / "shuttle"
        index = mira.Index(folder)
        q = {q["id"]: q for q in mira.read_table(folder, "questions")}
        self.assertIn("Walk to Gate 7.", text_for(index, folder, q["x79d029af5305"]))
        self.assertIn("Stay at Gate 4.", text_for(index, folder, q["x85af90aa8608"]))


class TestRepliesForEveryOutcome(unittest.TestCase):
    def ask(self, tables, login="mira@x.example", text="I'm at Gate 4. Where should I go?"):
        w = World(tables)
        self.addCleanup(w.close)
        q = {"id": "q1", "org": "TW", "login": login, "at": T("09:00"), "text": text}
        return text_for(w.index, w.dir, q)

    def test_unknown_login(self):
        self.assertIn("I can't confirm who you are", self.ask(base_world(), login="nobody@x.example"))

    def test_shared_login(self):
        tables = base_world()
        tables["staff"].append(dict(tables["staff"][0], id="s2", staff="U2"))
        tables["aliases"].append(alias("a2", "U2", "mira@x.example"))
        self.assertIn("shared by 2 active people", self.ask(tables))

    def test_no_pass(self):
        tables = dict(base_world(), mail=[])
        self.assertIn("I can't find a valid boarding pass", self.ask(tables))

    def test_cancelled_pass(self):
        tables = dict(base_world(), mail=[mail("m1", "mira@x.example", "Pass 2 | Cancel | 2026-12-14")])
        self.assertIn("Your boarding pass was cancelled (Pass 2)", self.ask(tables))

    def test_no_sheet(self):
        tables = dict(base_world(), dispatch=[dispatch("ma1", "marshal", 7, 1)])
        self.assertIn("no approved transport sheet", self.ask(tables))

    def test_disagreement(self):
        tables = dict(base_world(), dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 4, 1)])
        out = self.ask(tables)
        self.assertIn("We're still checking your gate", out)
        self.assertIn("The sheet says Gate 7 but boarding staff confirmed Gate 4", out)

    def test_board_when_no_current_gate_given(self):
        tables = dict(base_world(), notes=[note("n1", "U1", "Hi", forgot=T("08:30"))])
        out = self.ask(tables, text="Which gate for my shift bus?")
        self.assertIn("Board at Gate 7.", out)
        self.assertNotIn('"Hi"', out)

    def next_step(self, out):
        lines = out.splitlines()
        return lines[lines.index("Next step (simulated: drafted only, nothing is sent):") + 1].strip()

    def test_next_step_for_every_outcome(self):
        """A confirmed gate drafts the reply (never sent); anything else is a hold naming who must act."""
        shared = base_world()
        shared["staff"].append(dict(shared["staff"][0], id="s2", staff="U2"))
        shared["aliases"].append(alias("a2", "U2", "mira@x.example"))
        cases = [
            (self.ask(base_world()), "Send to mira@x.example: Walk to Gate 7."),
            (self.ask(base_world(), login="nobody@x.example"), "Hold. Send nothing to this login"),
            (self.ask(shared), "Hold. Send nothing to this login"),
            (self.ask(dict(base_world(), mail=[])), "Hold. Ask the ticket office to confirm or reissue"),
            (self.ask(dict(base_world(), mail=[mail("m1", "mira@x.example", "Pass 2 | Cancel | 2026-12-14")])),
             "Hold. The pass was cancelled"),
            (self.ask(dict(base_world(), dispatch=[dispatch("ma1", "marshal", 7, 1)])),
             "Hold. Ask dispatch to approve a transport sheet"),
            (self.ask(dict(base_world(), dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 4, 1)])),
             "Hold. Ask dispatch and the R017 boarding staff to agree"),
            (self.ask(dict(base_world(), dispatch=[dispatch("sh1", "sheet", 7, 1)])),
             "Hold. Ask the R017 boarding staff to confirm the gate"),
        ]
        for out, expected in cases:
            self.assertTrue(self.next_step(out).startswith(expected), (expected, self.next_step(out)))

    def test_next_step_on_real_data_never_drafts_without_a_confirmed_gate(self):
        folder = ROOT / "data" / "1000" / "shuttle"
        index = mira.Index(folder)
        records = explain.Records(folder, "TW")
        for q in mira.read_table(folder, "questions"):
            if q["org"] != "TW":
                continue
            result, reply, _, _ = explain.explain(index, records, q)
            step = explain.next_step(result, reply, q)
            confirmed = result["decision"] is not None and result["decision"]["gate"] is not None
            self.assertEqual(step.startswith("Send to "), confirmed, q["id"])


if __name__ == "__main__":
    unittest.main()
