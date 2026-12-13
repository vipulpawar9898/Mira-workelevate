"""Live changes: feed events into the running index one at a time and show what changes.

Usage (from Mira/):
  python3 mira.py data/1000/shuttle --live demo/live-events-1000.jsonl --watch xadddaea77f48

Each event line is {"table": "dispatch" | "mail" | "aliases" | "staff" | "notes", "record": {...}}.
  * an identical replay of an earlier event changes nothing and re-answers nothing
  * a record with an existing id replaces it (a correction)
  * only questions that depend on the changed record are re-answered; every other answer is
    provably unchanged and is reused
Everything is simulated in memory: no file is written, nothing is sent.
Loaded only when --live is used, so normal runs pay nothing for it.
"""
import json
import time

from chief import explain
import mira


def describe(table, row):
    if table == "dispatch":
        return "%s %s for %s: revision %s, %s Gate %s, posted %s" % (
            "transport sheet" if row["kind"] == "sheet" else "boarding staff check", row["id"], row["route"],
            row["revision"], row["status"], row["gate"], explain.clock(row["at"]))
    if table == "notes":
        return "personal note %s for %s, from %s" % (row["id"], row["owner"], explain.clock(row["start"]))
    if table == "mail":
        return "email %s from %s to %s, sent %s" % (row["id"], row["sender"], row["to"], explain.clock(row["sent"]))
    if table == "aliases":
        return "address book entry %s: %s -> %s" % (row["id"], row["email"], row["staff"])
    return "%s record %s" % (table, row["id"])


def gate_of(result):
    d = result["decision"]
    return "no gate yet" if d is None or d["gate"] is None else "Gate %s" % d["gate"]


def what_changed(before, after):
    """Short description of which part of an answer changed."""
    parts = []
    if before["identity"] != after["identity"]:
        parts.append("rider %s -> %s" % ((before["identity"] or {}).get("staff", "unknown"),
                                         (after["identity"] or {}).get("staff", "unknown")))
    if before["passage"] != after["passage"]:
        parts.append("pass %s -> %s" % ((before["passage"] or {}).get("mail", "none"),
                                        (after["passage"] or {}).get("mail", "none")))
    if before["decision"] != after["decision"]:
        parts.append("%s -> %s" % (gate_of(before), gate_of(after)))
    if before["note"] != after["note"]:
        parts.append("note %s" % ("added" if after["note"] and not before["note"] else
                                  "removed" if before["note"] and not after["note"] else "replaced"))
    return "; ".join(parts)


def run(folder, events_path, watch_ids):
    out = []
    index = mira.Index(folder)
    questions = list(mira.read_table(folder, "questions"))
    by_id = {q["id"]: q for q in questions}
    watched = [by_id[w] for w in watch_ids if w in by_id]
    previous = {q["id"]: mira.answer(index, q) for q in questions}
    records = {}

    def reply(q):
        if q["org"] not in records:
            records[q["org"]] = explain.Records(folder, q["org"])
        return " ".join(explain.explain(index, records[q["org"]], q)[1])

    out.append("Loaded %d questions from %s. Watching %d of them." % (len(questions), folder, len(watched)))
    for q in watched:
        out.append("  %s (%s at %s): %s" % (q["id"], q["login"], explain.clock(q["at"]), reply(q)))

    start = time.perf_counter()
    index._build_where()                               # one-time record-id map, so changed records can be found
    out.append("\nOne-time setup for live updates: re-read the input once to map record ids (%.0f ms)."
               % ((time.perf_counter() - start) * 1000))

    with open(events_path, encoding="utf-8") as handle:
        events = [json.loads(line) for line in handle if line.strip()]
    for number, event in enumerate(events, 1):
        table, row = event["table"], event["record"]
        out.append("\nEvent %d: %s" % (number, describe(table, row)))
        start = time.perf_counter()
        touched = index.add(table, row)
        redo = mira.affected(index, questions, previous, touched)
        fresh = {q["id"]: mira.answer(index, q) for q in redo}
        elapsed = (time.perf_counter() - start) * 1000
        for org_records in records.values():
            org_records.apply(table, row)
        if not touched:
            out.append("  Duplicate of an event already applied: nothing re-answered, nothing changed (%.2f ms)."
                       % elapsed)
            continue
        changed = [k for k, v in fresh.items() if v != previous[k]]
        out.append("  Re-answered %d of %d questions in %.1f ms; %d answers changed; the other %d were reused."
                   % (len(redo), len(questions), elapsed, len(changed), len(questions) - len(redo)))
        for k in changed[:5]:
            q = by_id[k]
            out.append("    %s (%s at %s): %s" % (k, q["login"], explain.clock(q["at"]),
                                                what_changed(previous[k], fresh[k])))
        if len(changed) > 5:
            out.append("    ... and %d more" % (len(changed) - 5))
        previous.update(fresh)
        for q in watched:
            out.append("  Now %s (%s): %s" % (q["id"], explain.clock(q["at"]), reply(q)))

    # proof: the incrementally updated answers equal a full recomputation
    full = {q["id"]: mira.answer(index, q) for q in questions}
    out.append("\nCheck: incremental answers %s a full recomputation of all %d questions."
               % ("match" if full == previous else "DO NOT match", len(questions)))
    out.append("Nothing was written to the input files and no message was sent.")
    return "\n".join(out) + "\n"
