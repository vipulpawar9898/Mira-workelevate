"""Tests for practice/solve.py (the four page-two exercises).
Run from Mira/:  python3 -m unittest discover tests -v
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRACTICE = ROOT / "practice"
sys.path.insert(0, str(PRACTICE))
import solve  # noqa: E402


class Folder:
    """A temporary data folder written from Python lists."""

    def __init__(self, **tables):
        self.path = Path(tempfile.mkdtemp())
        for name, rows in tables.items():
            (self.path / (name + ".jsonl")).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class Case(unittest.TestCase):
    def folder(self, **tables):
        f = Folder(**tables)
        self.addCleanup(shutil.rmtree, f.path, True)
        return f.path


# ---------- 01 people ----------

def person(uid, name, route="R017", role="rider", state="member", active=True, org="TW"):
    return {"org": org, "id": uid, "name": name, "route": route, "role": role, "state": state, "active": active}


def ask_people(q, name, caller="U9", route="R017", role=None, org="TW"):
    return {"q": q, "org": org, "caller": caller, "name": name, "route": route, "role": role}


class TestPeople(Case):
    def run_people(self, directory, queries):
        return {r["q"]: r for r in solve.people(self.folder(directory=directory, people_queries=queries))}

    def test_one_two_and_zero_matches(self):
        out = self.run_people(
            [person("U1", "Priya Rao", role="marshal"), person("U2", "Priya Rao"), person("U3", "Dev Shah")],
            [ask_people("two", "Priya Rao"), ask_people("one", "Priya Rao", role="marshal"),
             ask_people("zero", "Nobody Here")])
        self.assertEqual(out["two"], {"q": "two", "action": "ask", "user": None})
        self.assertEqual(out["one"], {"q": "one", "action": "match", "user": "U1"})
        self.assertEqual(out["zero"], {"q": "zero", "action": "none", "user": None})

    def test_name_is_trimmed_and_case_insensitive(self):
        out = self.run_people([person("U1", "Priya Rao")], [ask_people("q", "  PRIYA    rao ")])
        self.assertEqual(out["q"]["user"], "U1")

    def test_partial_name_never_matches(self):
        out = self.run_people([person("U1", "Hamid Varghese")], [ask_people("q", "Hamid Varghes."),
                                                                  ask_people("q2", "Hamid")])
        self.assertEqual(out["q"]["action"], "none")
        self.assertEqual(out["q2"]["action"], "none")

    def test_only_active_members_of_that_org_and_route_count(self):
        out = self.run_people(
            [person("U1", "Priya Rao"), person("U2", "Priya Rao", active=False),
             person("U3", "Priya Rao", state="invite", active=False), person("U4", None, state="orphan", active=False),
             person("U5", "Priya Rao", org="ZZ"), person("U6", "Priya Rao", route="R018")],
            [ask_people("q", "Priya Rao")])
        self.assertEqual(out["q"], {"q": "q", "action": "match", "user": "U1"})

    def test_missing_name_on_an_account_does_not_crash(self):
        out = self.run_people([person("U4", None), person("U1", "Priya Rao")], [ask_people("q", "Priya Rao")])
        self.assertEqual(out["q"]["user"], "U1")

    def test_me_means_the_caller(self):
        out = self.run_people(
            [person("U9", "Dev Shah", role="coordinator"), person("U1", "Priya Rao")],
            [ask_people("me", "me", caller="U9"), ask_people("me_role", "ME", caller="U9", role="marshal"),
             ask_people("me_elsewhere", "me", caller="U9", route="R018")])
        self.assertEqual(out["me"], {"q": "me", "action": "match", "user": "U9"})
        self.assertEqual(out["me_role"]["action"], "none")
        self.assertEqual(out["me_elsewhere"]["action"], "none")

    def test_deactivating_a_matched_user_after_preview(self):
        """Live change: the previewed person is deactivated, so the same query must not select them again."""
        index = solve.build_people(self.folder(directory=[
            person("U1", "Priya Rao", role="marshal"), person("U2", "Priya Rao"), person("U1", "Priya Rao", org="ZZ")]))
        marshal = ask_people("m", "Priya Rao", role="marshal")
        anyone = ask_people("a", "Priya Rao")
        self.assertEqual(solve.answer_people(index, marshal)["user"], "U1")
        self.assertEqual(solve.answer_people(index, anyone)["action"], "ask")
        self.assertEqual(solve.deactivate_people(index, "TW", "U1"), 1)
        self.assertEqual(solve.answer_people(index, marshal), {"q": "m", "action": "none", "user": None})
        self.assertEqual(solve.answer_people(index, anyone), {"q": "a", "action": "match", "user": "U2"})
        self.assertEqual(solve.answer_people(index, ask_people("z", "Priya Rao", org="ZZ"))["user"], "U1")
        self.assertEqual(solve.deactivate_people(index, "TW", "U1"), 0)     # repeated event: nothing changes

    def test_same_id_in_another_organisation_is_a_different_person(self):
        out = self.run_people([person("U1", "Priya Rao", org="ZZ"), person("U1", "Priya Rao")],
                              [ask_people("q", "Priya Rao")])
        self.assertEqual(out["q"]["user"], "U1")


# ---------- 02 memory ----------

def fact(fid, field, value, owner=None, start="08:40", end=None, forgot=None, revoked=None, route="R017", org="TW"):
    return {"id": fid, "org": org, "route": route, "owner": owner, "field": field, "value": value,
            "start": start, "end": end, "forgot_at": forgot, "revoked_at": revoked}


def ask_memory(q, at, as_of=None, viewer="U1", route="R017", org="TW"):
    return {"q": q, "org": org, "route": route, "viewer": viewer, "at": at, "as_of": as_of}


class TestMemory(Case):
    FACTS = [fact("g4", "gate", 4, start="08:20", end="08:52"), fact("g7", "gate", 7, start="08:52"),
             fact("kiosk", "note", "Wait by the blue kiosk", owner="U1", start="08:41", forgot="08:54")]

    def run_memory(self, facts, queries):
        out = {r["q"]: r for r in solve.memory(self.folder(facts=facts, memory_queries=queries))}
        for r in out.values():
            r["sources"] = sorted(r["sources"])
        return out

    def test_story_forget_then_ask_about_the_past(self):
        out = self.run_memory(self.FACTS, [
            ask_memory("before", "08:43"), ask_memory("after_move", "08:53"),
            ask_memory("forgotten", "08:54"), ask_memory("history", "08:58", as_of="08:43")])
        self.assertEqual(out["before"], {"q": "before", "gate": 4, "note": "Wait by the blue kiosk",
                                         "sources": ["g4", "kiosk"]})
        self.assertEqual(out["after_move"]["gate"], 7)
        self.assertEqual(out["forgotten"], {"q": "forgotten", "gate": 7, "note": None, "sources": ["g7"]})
        # the 8:43 plan is shown, but the note forgotten at 8:54 never comes back
        self.assertEqual(out["history"], {"q": "history", "gate": 4, "note": None, "sources": ["g4"]})

    def test_revoked_fact_is_hidden_from_that_minute(self):
        out = self.run_memory([fact("g", "gate", 7, revoked="08:55")],
                              [ask_memory("a", "08:54"), ask_memory("b", "08:55"),
                               ask_memory("c", "08:58", as_of="08:50")])
        self.assertEqual([out[k]["gate"] for k in "abc"], [7, None, None])

    def test_future_fact_has_no_effect_before_its_time(self):
        out = self.run_memory([fact("g", "gate", 7, start="09:00")], [ask_memory("q", "08:59")])
        self.assertEqual(out["q"], {"q": "q", "gate": None, "note": None, "sources": []})

    def test_other_peoples_notes_and_other_routes_are_private(self):
        out = self.run_memory([fact("n2", "note", "Not yours", owner="U2"), fact("r", "gate", 3, route="R018"),
                               fact("z", "gate", 11, org="ZZ")], [ask_memory("q", "09:00")])
        self.assertEqual(out["q"], {"q": "q", "gate": None, "note": None, "sources": []})

    def test_end_is_exclusive(self):
        out = self.run_memory(self.FACTS, [ask_memory("q", "09:00", as_of="08:52")])
        self.assertEqual(out["q"]["gate"], 7)


# ---------- 03 context ----------

def block(bid, kind, state, gate, rev=1, cost=100, topic=None, readable=True, route="R017", day="2026-12-14", org="TW"):
    return {"id": bid, "org": org, "route": route, "day": day, "kind": kind, "rev": rev, "state": state,
            "readable": readable, "gate": gate, "topic": topic, "cost": cost, "excerpt": "..."}


def ask_context(q, budget=800, route="R017"):
    return {"q": q, "org": "TW", "route": route, "day": "2026-12-14", "budget": budget, "viewer": "U1"}


class TestContext(Case):
    def run_context(self, blocks, queries):
        return {r["q"]: r for r in solve.context(self.folder(blocks=blocks, context_queries=queries))}

    def test_print_when_sheet_and_marshal_agree(self):
        out = self.run_context([block("d2", "docs", "approved", 7, rev=2), block("d1", "docs", "approved", 4, rev=1),
                                block("b5", "board", "confirmed", 7, rev=5)], [ask_context("q")])
        self.assertEqual(out["q"], {"q": "q", "action": "print", "gate": 7, "citations": ["d2", "b5"],
                                    "packed": ["d2", "b5"]})

    def test_hold_on_disagreement_or_missing_confirmation(self):
        out = self.run_context([block("d", "docs", "approved", 7), block("b", "board", "confirmed", 4),
                                block("d2", "docs", "approved", 7, route="R018")],
                               [ask_context("disagree"), ask_context("missing", route="R018")])
        self.assertEqual(out["disagree"], {"q": "disagree", "action": "hold", "gate": None,
                                           "citations": ["d", "b"], "packed": ["d", "b"]})
        self.assertEqual(out["missing"], {"q": "missing", "action": "hold", "gate": None,
                                          "citations": ["d2"], "packed": ["d2"]})

    def test_drafts_pending_forwards_and_unreadable_cannot_authorise(self):
        out = self.run_context([block("d", "docs", "approved", 7), block("b", "board", "confirmed", 7),
                                block("dd", "docs", "draft", 4, rev=9), block("bp", "board", "pending", 4, rev=9),
                                block("m", "mail", "forwarded", 4, rev=99),
                                block("hidden", "docs", "approved", 4, rev=50, readable=False)],
                               [ask_context("q")])
        self.assertEqual(out["q"]["citations"], ["d", "b"])

    def test_guides_one_per_topic_matching_gate_within_budget(self):
        out = self.run_context([block("d", "docs", "approved", 7, cost=300), block("b", "board", "confirmed", 7,
                                                                                  cost=300),
                                block("walk1", "guide", "approved", 7, cost=90, topic="walk"),
                                block("walk2", "guide", "approved", 7, cost=50, topic="walk"),
                                block("shelter", "guide", "approved", 7, cost=120, topic="shelter"),
                                block("big", "guide", "approved", 7, cost=500, topic="contact"),
                                block("wrong_gate", "guide", "approved", 4, cost=10, topic="landmark")],
                               [ask_context("q")])
        self.assertEqual(out["q"]["packed"], ["d", "b", "walk2", "shelter"])     # 300+300+50+120 = 770

    def test_no_guides_on_hold_and_budget_never_exceeded(self):
        out = self.run_context([block("d", "docs", "approved", 7), block("g", "guide", "approved", 7, topic="walk")],
                               [ask_context("q")])
        self.assertEqual(out["q"]["packed"], ["d"])

    def test_no_eligible_blocks_at_all(self):
        out = self.run_context([], [ask_context("q")])
        self.assertEqual(out["q"], {"q": "q", "action": "hold", "gate": None, "citations": [], "packed": []})


# ---------- 04 rush ----------

def validate_rush(rows, jobs, opens, workers):
    """Independent re-check of every rush rule. Returns (full deliveries, last finish)."""
    by_user, lanes, finish, full = defaultdict(list), defaultdict(list), [], 0
    for r in rows:
        assert set(r) == {"user", "worker", "start_ms", "mode", "gate"}
        assert isinstance(r["start_ms"], int) and r["start_ms"] >= 0 and 0 <= r["worker"] < workers
        by_user[r["user"]].append(r)
    assert set(by_user) == set(jobs), "every user gets exactly one schedule"
    for user, job in jobs.items():
        attempts = sorted(by_user[user], key=lambda a: a["start_ms"])
        assert len(attempts) == 1 + int(job["fail_first"]), user
        ready = 0
        for i, a in enumerate(attempts):
            assert a["start_ms"] >= ready, "retry before back-off ended"
            failed = i == 0 and job["fail_first"]
            end = a["start_ms"] + (400 if failed else (1200 if a["mode"] == "full" else 250))
            lanes[a["worker"]].append((a["start_ms"], end))
            if failed:
                assert a["gate"] is None
                ready = end + 2000
            else:
                assert a["gate"] == job["gate"]
                assert end <= 300_000
                if user in opens:
                    assert a["mode"] == "full" and end <= 120_000
                full += a["mode"] == "full"
                finish.append(end)
    for spans in lanes.values():
        spans.sort()
        for (_, end), (start, _) in zip(spans, spans[1:]):
            assert end <= start, "two attempts overlap on one worker"
    return full, max(finish)


class TestRush(Case):
    def test_small_case_all_rules_hold(self):
        jobs = [{"user": "U%02d" % i, "route": "R1", "gate": (None if i % 3 == 0 else 7), "fail_first": i % 4 == 0}
                for i in range(40)]
        events = [{"id": "e%d" % i, "user": "U%02d" % i, "trigger": "open" if i % 5 == 0 else "schedule", "at_ms": 0}
                  for i in range(40)]
        events += [dict(e, id=e["id"] + "x", trigger="schedule") for e in events[:10]]   # repeated triggers
        rows = solve.rush(self.folder(jobs=jobs, events=events), workers=2)
        full, _ = validate_rush(rows, {j["user"]: j for j in jobs}, {e["user"] for e in events
                                                                       if e["trigger"] == "open"}, 2)
        self.assertEqual(full, 40)                                     # plenty of capacity: everyone gets full

    def test_hold_message_keeps_null_gate(self):
        jobs = [{"user": "U1", "route": "R1", "gate": None, "fail_first": False}]
        rows = solve.rush(self.folder(jobs=jobs, events=[]), workers=1)
        self.assertEqual(rows, [{"user": "U1", "worker": 0, "start_ms": 0, "mode": "full", "gate": None}])

    def test_impossible_schedule_is_reported_not_faked(self):
        jobs = [{"user": "U%d" % i, "route": "R1", "gate": 1, "fail_first": False} for i in range(200)]
        events = [{"id": "e%d" % i, "user": "U%d" % i, "trigger": "open", "at_ms": 0} for i in range(200)]
        with self.assertRaises(SystemExit):
            solve.rush(self.folder(jobs=jobs, events=events), workers=1)   # 200 x 1.2 s cannot fit in 120 s

    def test_real_data_reaches_the_proven_maximum(self):
        for size, workers in (("1000", 24), ("10000", 24), ("10000", 20)):
            with self.subTest(size=size, workers=workers):
                folder = PRACTICE / "data" / size
                jobs = {j["user"]: j for j in solve.rows(folder, "jobs")}
                opens = {e["user"] for e in solve.rows(folder, "events") if e["trigger"] == "open"}
                full, last = validate_rush(solve.rush(folder, workers), jobs, opens, workers)
                others, fails = len(jobs) - len(opens), sum(j["fail_first"] for j in jobs.values())
                spare = workers * 300_000 - (len(opens) * 1200 + others * 250 + fails * 400)
                ceiling = len(opens) + min(others, spare // 950)
                self.assertEqual(full, ceiling)                              # nothing better is possible
                self.assertLessEqual(last, 300_000)


# ---------- acceptance: official practice checker, all nine runs ----------

class TestAcceptance(unittest.TestCase):
    def test_official_checker_passes_every_part_and_size(self):
        runs = [(t, s, []) for t in ("people", "memory", "context", "rush") for s in ("1000", "10000")]
        runs.append(("rush", "10000", ["--workers", "20"]))
        for track, size, extra in runs:
            with self.subTest(track=track, size=size, extra=extra):
                out = subprocess.run([sys.executable, str(PRACTICE / "solve.py"), track, str(PRACTICE / "data" / size)]
                                     + extra, check=True, capture_output=True, text=True).stdout
                with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as handle:
                    handle.write(out)
                self.addCleanup(Path(handle.name).unlink)
                result = subprocess.run([sys.executable, str(PRACTICE / "check.py"), track, size, handle.name] + extra,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("PASS", result.stdout)


if __name__ == "__main__":
    unittest.main()
