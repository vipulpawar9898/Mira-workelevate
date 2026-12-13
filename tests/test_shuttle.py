"""Tests for mira.py (main challenge). Run from Mira/:  python3 -m unittest discover tests -v

Three layers:
  1. one small synthetic world per trap or rule (fast, exact)
  2. golden story checks on the real data (Mira 8:43 -> 9:03, Mira vs Robin at 9:00)
  3. acceptance: the official checker at both sizes, plus shuffled and duplicated input
"""
import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import mira  # noqa: E402

DAY = "2026-12-14"
TABLES = ["staff", "aliases", "mail", "dispatch", "notes"]


def T(clock, offset="+05:30"):
    return "%sT%s%s" % (DAY, clock, offset)


# ---------- tiny synthetic world ----------

def staff(key, active=True, org="TW"):
    return {"id": "s-%s-%s" % (org, key), "org": org, "staff": key, "name": "Mira Sen", "active": active}


def alias(ident, key, email, start=T("00:00"), end=None, org="TW"):
    return {"id": ident, "org": org, "staff": key, "email": email, "start": start, "end": end}


def mail(ident, to, first_line, sent=T("08:00"), received=None, sender=mira.TICKETS, org="TW"):
    return {"id": ident, "org": org, "sender": sender, "to": to, "sent": sent,
            "received": received or sent, "subject": "Your shift bus",
            "body": first_line + "\nHave a good shift.", "thread": "t1"}


def dispatch(ident, kind, gate, rev, at=T("08:00"), status=None, ends=None, trip="trip1", day=DAY, org="TW"):
    status = status or ("approved" if kind == "sheet" else "confirmed")
    return {"id": ident, "org": org, "trip": trip, "route": "R017", "day": day, "at": at, "revision": rev,
            "kind": kind, "status": status, "gate": gate, "access_ends": ends, "departure": "09:10"}


def note(ident, owner, text, start=T("08:00"), forgot=None, org="TW"):
    return {"id": ident, "org": org, "owner": owner, "text": text, "start": start, "forgot": forgot}


def base_world():
    """One rider (U1) with one pass for trip1, an agreed Gate 7 and one live note."""
    return {
        "staff": [staff("U1")],
        "aliases": [alias("a1", "U1", "mira@x.example")],
        "mail": [mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY)],
        "dispatch": [dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 7, 1)],
        "notes": [note("n1", "U1", "Wait by the blue kiosk")],
    }


class World:
    """Writes tables to a temporary folder and builds the real index from it."""

    def __init__(self, tables):
        self.dir = tempfile.mkdtemp()
        for name in TABLES:
            with open(Path(self.dir) / (name + ".jsonl"), "w", encoding="utf-8") as handle:
                for row in tables.get(name, []):
                    handle.write(json.dumps(row) + "\n")
        self.index = mira.Index(self.dir)

    def ask(self, login="mira@x.example", at=T("09:00"), org="TW"):
        return mira.answer(self.index, {"id": "q1", "org": org, "login": login, "at": at, "text": "Which gate?"})

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Case(unittest.TestCase):
    def world(self, **changes):
        tables = base_world()
        tables.update(changes)
        w = World(tables)
        self.addCleanup(w.close)
        return w

    def assertAllNull(self, result):
        self.assertEqual([result[k] for k in ("identity", "passage", "decision", "note")], [None] * 4)


# ---------- 1. synthetic rules ----------

class TestHappyPath(Case):
    def test_all_four_groups(self):
        r = self.world().ask()
        self.assertEqual(r["identity"], {"staff": "U1", "alias": "a1"})
        self.assertEqual(r["passage"], {"mail": "m1", "alias": "a1", "trip": "trip1"})
        self.assertEqual(r["decision"], {"route": "R017", "gate": 7, "sheet": "sh1", "marshal": "ma1"})
        self.assertEqual(r["note"], {"source": "n1", "text": "Wait by the blue kiosk"})

    def test_output_has_exactly_the_five_fields(self):
        self.assertEqual(set(self.world().ask()), {"q", "identity", "passage", "decision", "note"})


class TestIdentity(Case):
    def test_login_is_case_insensitive(self):
        self.assertEqual(self.world().ask(login="MIRA@X.EXAMPLE")["identity"]["staff"], "U1")

    def test_other_organisation_is_ignored(self):
        w = self.world(staff=[staff("U1", org="ZZ")], aliases=[alias("a1", "U1", "mira@x.example", org="ZZ")])
        self.assertAllNull(w.ask())

    def test_question_from_other_organisation_sees_nothing(self):
        self.assertAllNull(self.world().ask(org="ZZ"))

    def test_inactive_employee_is_ignored(self):
        self.assertAllNull(self.world(staff=[staff("U1", active=False)]).ask())

    def test_shared_address_is_ambiguous(self):
        w = self.world(staff=[staff("U1"), staff("U2")],
                       aliases=[alias("a1", "U1", "mira@x.example"), alias("a2", "U2", "mira@x.example")])
        self.assertAllNull(w.ask())

    def test_shared_with_inactive_still_resolves_to_the_active_one(self):
        w = self.world(staff=[staff("U1"), staff("U2", active=False)],
                       aliases=[alias("a1", "U1", "mira@x.example"), alias("a2", "U2", "mira@x.example")])
        self.assertEqual(w.ask()["identity"], {"staff": "U1", "alias": "a1"})

    def test_unknown_login(self):
        self.assertAllNull(self.world().ask(login="nobody@x.example"))

    def test_alias_start_inclusive_end_exclusive(self):
        w = self.world(aliases=[alias("a1", "U1", "mira@x.example", start=T("08:30"), end=T("09:00"))],
                       mail=[mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY, sent=T("08:31"))])
        self.assertIsNone(w.ask(at=T("08:29"))["identity"])
        self.assertIsNotNone(w.ask(at=T("08:30"))["identity"])
        self.assertIsNone(w.ask(at=T("09:00"))["identity"])


class TestPassage(Case):
    def test_fake_sender_is_ignored(self):
        w = self.world(mail=[mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY,
                                  sender="tickets@tamarind-ops.example")])
        self.assertIsNone(w.ask()["passage"])

    def test_sender_is_case_insensitive(self):
        w = self.world(mail=[mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY,
                                  sender="TICKETS@Tamarind.example")])
        self.assertEqual(w.ask()["passage"]["mail"], "m1")

    def test_quoted_forward_is_ignored(self):
        w = self.world(mail=[mail("m1", "mira@x.example", "> Pass 9 | Board trip1 | %s" % DAY)])
        self.assertIsNone(w.ask()["passage"])

    def test_malformed_first_line_is_ignored(self):
        for line in ("Pass 1 | Board trip1", "pass 1 | Board trip1 | %s" % DAY, "Pass X | Board trip1 | %s" % DAY,
                     "Pass 1 | Board trip1 | %s extra" % DAY, ""):
            with self.subTest(line=line):
                self.assertIsNone(self.world(mail=[mail("m1", "mira@x.example", line)]).ask()["passage"])

    def test_pass_only_in_second_line_is_ignored(self):
        m = mail("m1", "mira@x.example", "Hello")
        m["body"] = "Hello\nPass 1 | Board trip1 | %s" % DAY
        self.assertIsNone(self.world(mail=[m]).ask()["passage"])

    def test_yesterdays_pass_is_ignored(self):
        w = self.world(mail=[mail("m1", "mira@x.example", "Pass 9 | Board trip1 | 2026-12-13")])
        self.assertIsNone(w.ask()["passage"])

    def test_must_be_sent_and_received_by_question_time(self):
        w = self.world(mail=[mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY,
                                  sent=T("08:59"), received=T("09:04"))])
        self.assertIsNone(w.ask(at=T("09:03"))["passage"])
        self.assertEqual(w.ask(at=T("09:04"))["passage"]["mail"], "m1")

    def test_mixed_offsets_compare_as_real_times(self):
        # 03:25 UTC is 08:55 India time
        w = self.world(mail=[mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY,
                                  sent=T("03:25", "+00:00"))])
        self.assertIsNone(w.ask(at=T("08:54"))["passage"])
        self.assertEqual(w.ask(at=T("08:55"))["passage"]["mail"], "m1")

    def test_recipient_resolved_at_sent_time(self):
        # the address belonged to U2 when sent and to U1 only later: not U1's pass
        w = self.world(staff=[staff("U1"), staff("U2")],
                       aliases=[alias("a1", "U1", "mira@x.example"),
                                alias("old2", "U2", "badge@old.example", end=T("08:30")),
                                alias("old1", "U1", "badge@old.example", start=T("08:30"))],
                       mail=[mail("m1", "badge@old.example", "Pass 5 | Board trip1 | %s" % DAY,
                                  sent=T("08:00"), received=T("08:40"))])
        self.assertIsNone(w.ask()["passage"])

    def test_recipient_alias_is_the_one_used_and_case_insensitive(self):
        w = self.world(aliases=[alias("a1", "U1", "mira@x.example"), alias("b1", "U1", "BADGE@old.example")],
                       mail=[mail("m1", "badge@OLD.example", "Pass 1 | Board trip1 | %s" % DAY)])
        self.assertEqual(w.ask()["passage"], {"mail": "m1", "alias": "b1", "trip": "trip1"})

    def test_shared_recipient_is_rejected(self):
        w = self.world(staff=[staff("U1"), staff("U2")],
                       aliases=[alias("a1", "U1", "mira@x.example"), alias("s1", "U1", "shift@x.example"),
                                alias("s2", "U2", "shift@x.example")],
                       mail=[mail("m1", "shift@x.example", "Pass 1 | Board trip1 | %s" % DAY)])
        self.assertIsNone(w.ask()["passage"])

    def test_highest_pass_number_wins_numerically(self):
        w = self.world(mail=[mail("m9", "mira@x.example", "Pass 9 | Board trip1 | %s" % DAY, sent=T("08:50")),
                             mail("m10", "mira@x.example", "Pass 10 | Board trip2 | %s" % DAY, sent=T("08:10"))])
        self.assertEqual(w.ask()["passage"]["mail"], "m10")

    def test_equal_pass_number_latest_sent_wins(self):
        w = self.world(mail=[mail("early", "mira@x.example", "Pass 3 | Board trip1 | %s" % DAY, sent=T("08:10")),
                             mail("late", "mira@x.example", "Pass 3 | Board trip1 | %s" % DAY, sent=T("08:20"))])
        self.assertEqual(w.ask()["passage"]["mail"], "late")

    def test_cancel_keeps_proof_and_clears_decision_and_note(self):
        w = self.world(mail=[mail("m1", "mira@x.example", "Pass 1 | Board trip1 | %s" % DAY),
                             mail("m2", "mira@x.example", "Pass 2 | Cancel | %s" % DAY)])
        r = w.ask()
        self.assertEqual(r["passage"], {"mail": "m2", "alias": "a1", "trip": None})
        self.assertIsNone(r["decision"])
        self.assertIsNone(r["note"])

    def test_no_pass_clears_decision_and_note(self):
        r = self.world(mail=[]).ask()
        self.assertIsNotNone(r["identity"])
        self.assertEqual([r["passage"], r["decision"], r["note"]], [None, None, None])


class TestDecision(Case):
    def test_draft_and_unconfirmed_cannot_authorise(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("dr", "sheet", 9, 5, status="draft"),
                                 dispatch("ma1", "marshal", 7, 1), dispatch("pe", "marshal", 9, 5, status="pending")])
        self.assertEqual(w.ask()["decision"], {"route": "R017", "gate": 7, "sheet": "sh1", "marshal": "ma1"})

    def test_future_rows_are_invisible(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 7, 1),
                                 dispatch("sh9", "sheet", 4, 9, at=T("09:10"))])
        self.assertEqual(w.ask(at=T("09:00"))["decision"]["sheet"], "sh1")

    def test_other_organisation_and_other_day_are_ignored(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 7, 1),
                                 dispatch("zz", "sheet", 11, 9, org="ZZ"),
                                 dispatch("yd", "marshal", 4, 9, day="2026-12-13")])
        self.assertEqual(w.ask()["decision"], {"route": "R017", "gate": 7, "sheet": "sh1", "marshal": "ma1"})

    def test_access_end_is_exclusive(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 7, 1, ends=T("08:52"))])
        self.assertEqual(w.ask(at=T("08:51"))["decision"]["marshal"], "ma1")
        self.assertIsNone(w.ask(at=T("08:52"))["decision"]["marshal"])

    def test_row_that_expires_when_posted_is_never_visible(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 7, 1),
                                 dispatch("ma7", "marshal", 4, 7, at=T("08:54"), ends=T("08:54"))])
        for clock in ("08:53", "08:54", "09:00"):
            with self.subTest(clock=clock):
                self.assertEqual(w.ask(at=T(clock))["decision"]["marshal"], "ma1")

    def test_sheet_and_marshal_ranked_independently(self):
        w = self.world(dispatch=[dispatch("sh2", "sheet", 7, 2), dispatch("sh1", "sheet", 4, 1),
                                 dispatch("ma5", "marshal", 7, 5), dispatch("ma1", "marshal", 4, 1)])
        self.assertEqual(w.ask()["decision"], {"route": "R017", "gate": 7, "sheet": "sh2", "marshal": "ma5"})

    def test_disagreement_gives_no_gate_but_keeps_both_sources(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 4, 1)])
        self.assertEqual(w.ask()["decision"], {"route": "R017", "gate": None, "sheet": "sh1", "marshal": "ma1"})

    def test_missing_confirmation_gives_no_gate(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1)])
        self.assertEqual(w.ask()["decision"], {"route": "R017", "gate": None, "sheet": "sh1", "marshal": None})

    def test_no_sheet_means_no_decision_but_note_still_shown(self):
        r = self.world(dispatch=[dispatch("ma1", "marshal", 7, 1)]).ask()
        self.assertIsNone(r["decision"])
        self.assertEqual(r["note"]["source"], "n1")

    def test_revision_tie_broken_by_later_posting(self):
        w = self.world(dispatch=[dispatch("early", "sheet", 4, 3, at=T("08:10")),
                                 dispatch("late", "sheet", 7, 3, at=T("08:20")), dispatch("ma1", "marshal", 7, 1)])
        self.assertEqual(w.ask()["decision"]["sheet"], "late")

    def test_newer_marshal_takes_over_when_posted(self):
        w = self.world(dispatch=[dispatch("sh1", "sheet", 7, 1), dispatch("ma1", "marshal", 7, 1),
                                 dispatch("ma2", "marshal", 4, 2, at=T("08:53"))])
        self.assertEqual(w.ask(at=T("08:52"))["decision"]["gate"], 7)
        self.assertIsNone(w.ask(at=T("08:53"))["decision"]["gate"])


class TestNote(Case):
    def test_start_inclusive_forgot_exclusive(self):
        w = self.world(notes=[note("n1", "U1", "Wait by the blue kiosk", start=T("08:41"), forgot=T("08:54"))])
        self.assertIsNone(w.ask(at=T("08:40"))["note"])
        self.assertEqual(w.ask(at=T("08:41"))["note"]["source"], "n1")
        self.assertEqual(w.ask(at=T("08:53"))["note"]["source"], "n1")
        self.assertIsNone(w.ask(at=T("08:54"))["note"])

    def test_latest_live_note_wins(self):
        w = self.world(notes=[note("old", "U1", "Old", start=T("08:10")), note("new", "U1", "New", start=T("08:20")),
                              note("gone", "U1", "Gone", start=T("08:30"), forgot=T("08:40"))])
        self.assertEqual(w.ask()["note"], {"source": "new", "text": "New"})

    def test_other_peoples_and_other_organisations_notes_are_private(self):
        w = self.world(notes=[note("x", "U2", "Not yours"), note("z", "U1", "Other org", org="ZZ")])
        self.assertIsNone(w.ask()["note"])

    def test_exact_text_is_preserved(self):
        text = "  Meet under the clock — Gate 7 “now”  "
        self.assertEqual(self.world(notes=[note("n1", "U1", text)]).ask()["note"]["text"], text)


class TestLoading(Case):
    def test_duplicate_records_are_kept_once(self):
        tables = base_world()
        tables["mail"] = tables["mail"] * 2
        tables["dispatch"] = tables["dispatch"] * 3
        w = World(tables)
        self.addCleanup(w.close)
        self.assertEqual(w.ask(), self.world().ask())

    def test_blank_lines_are_skipped(self):
        w = World(base_world())
        self.addCleanup(w.close)
        path = Path(w.dir) / "mail.jsonl"
        path.write_text("\n\n" + path.read_text() + "\n   \n")
        r = mira.answer(mira.Index(w.dir), {"id": "q1", "org": "TW", "login": "mira@x.example", "at": T("09:00")})
        self.assertEqual(r["passage"]["mail"], "m1")


# ---------- 2. golden story checks on the real data ----------

def load(size):
    folder = ROOT / "data" / size / "shuttle"
    return mira.Index(folder), {q["id"]: q for q in mira.read_table(folder, "questions")}


class TestStory(unittest.TestCase):
    def test_mira_timeline_1000(self):
        index, questions = load("1000")
        who = {"staff": "U00803", "alias": "xbe4f3cfa73f6"}
        ticket = {"mail": "x8856150b7694", "alias": "xbe4f3cfa73f6", "trip": "trip26344870def3"}
        kiosk = {"source": "xca8acd885385", "text": "Wait by the blue kiosk"}
        expected = [  # (question, clock, gate, sheet, marshal, note)
            ("x619660816597", "08:43", 4, "x818322a79ee7", "xd05aec2f7ba4", kiosk),   # sheet and marshal agree on 4
            ("xea9e1cec7cb9", "08:52", None, "xbc3fdffec541", None, kiosk),          # new sheet, marshal not yet
            ("x038050d17e3f", "08:53", 7, "xbc3fdffec541", "x05a9ea6c97a7", kiosk),  # confirmed (upper-case login)
            ("x6198492962a7", "08:54", 7, "xbc3fdffec541", "x05a9ea6c97a7", None),   # note forgotten at 08:54
            ("xadddaea77f48", "09:00", 7, "xbc3fdffec541", "x05a9ea6c97a7", None),
            ("xdc9f23825e99", "09:03", 7, "xbc3fdffec541", "x05a9ea6c97a7", None),   # pass 17 not received yet
        ]
        for qid, clock, gate, sheet, marshal, kept_note in expected:
            with self.subTest(clock=clock):
                r = mira.answer(index, questions[qid])
                self.assertTrue(questions[qid]["at"].startswith("%sT%s" % (DAY, clock)))
                self.assertEqual(r["identity"], who)
                self.assertEqual(r["passage"], ticket)
                self.assertEqual(r["decision"], {"route": "R017", "gate": gate, "sheet": sheet, "marshal": marshal})
                self.assertEqual(r["note"], kept_note)

    def test_mira_walks_and_robin_stays_10000(self):
        index, questions = load("10000")
        mira_r = mira.answer(index, questions["x79d029af5305"])
        robin_r = mira.answer(index, questions["x85af90aa8608"])
        self.assertEqual((mira_r["decision"]["route"], mira_r["decision"]["gate"]), ("R017", 7))
        self.assertEqual((robin_r["decision"]["route"], robin_r["decision"]["gate"]), ("R070", 4))

    def test_29_active_mira_sens_in_the_large_company(self):
        staff_rows = mira.read_table(ROOT / "data" / "10000" / "shuttle", "staff")
        self.assertEqual(sum(1 for s in staff_rows if s["name"] == "Mira Sen" and s["active"] and s["org"] == "TW"), 29)


# ---------- 3. acceptance: official checker, shuffled and duplicated input ----------

def run_mira(folder):
    return subprocess.run([sys.executable, str(ROOT / "mira.py"), str(folder)],
                          check=True, capture_output=True, text=True).stdout


class TestAcceptance(unittest.TestCase):
    def test_official_checker_passes_both_sizes(self):
        for size in ("1000", "10000"):
            with self.subTest(size=size):
                with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as handle:
                    handle.write(run_mira(ROOT / "data" / size / "shuttle"))
                self.addCleanup(Path(handle.name).unlink)
                result = subprocess.run([sys.executable, str(ROOT / "check.py"), "shuttle", size, handle.name],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("PASS", result.stdout)

    def test_shuffled_and_duplicated_input_gives_identical_answers(self):
        source = ROOT / "data" / "1000" / "shuttle"
        reference = sorted(run_mira(source).splitlines())
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work, True)
        rng = random.Random(7)
        for path in source.glob("*.jsonl"):
            lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            if path.stem not in ("questions", "checks"):
                lines += rng.sample(lines, max(1, len(lines) // 10))     # replay 10% of the records
            rng.shuffle(lines)
            (work / path.name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(sorted(run_mira(work).splitlines()), reference)

    def test_one_row_per_question_with_unique_ids(self):
        out = [json.loads(line) for line in run_mira(ROOT / "data" / "1000" / "shuttle").splitlines()]
        self.assertEqual(len(out), 1113)
        self.assertEqual(len({r["q"] for r in out}), 1113)


if __name__ == "__main__":
    unittest.main()
