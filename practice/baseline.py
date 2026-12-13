"""Baseline for the practice benchmark: the straightforward approach, same rules as solve.py.

build_*(folder) only loads the rows; answer_*(rows, q) scans every row for each question.
For rush the baseline is the simple policy: people who open the app get a full brief, everyone
else a basic one, with no search for extra full briefs.
Usage:  python3 baseline.py people data/1000 > baseline.jsonl
"""
import argparse

from solve import emit, norm, plan_rush, rows


def build_people(folder):
    return list(rows(folder, "directory"))


def answer_people(directory, q):
    me = norm(q["name"]) == "me"
    matches = []
    for d in directory:
        if d["org"] != q["org"] or d["route"] != q["route"] or d["state"] != "member" or d["active"] is not True:
            continue
        if q["role"] is not None and d["role"] != q["role"]:
            continue
        if (me and d["id"] == q["caller"]) or (not me and norm(d["name"]) == norm(q["name"])):
            matches.append(d["id"])
    if len(matches) == 1:
        return {"q": q["q"], "action": "match", "user": matches[0]}
    return {"q": q["q"], "action": "ask" if matches else "none", "user": None}


def build_memory(folder):
    return list(rows(folder, "facts"))


def answer_memory(facts, q):
    asked, plan = q["at"], q["as_of"] or q["at"]
    gate = note = None
    sources = []
    for f in facts:
        if f["org"] != q["org"] or f["route"] != q["route"]:
            continue
        if f["owner"] is not None and f["owner"] != q["viewer"]:
            continue
        if f["start"] > plan or (f["end"] is not None and plan >= f["end"]):
            continue
        if (f["forgot_at"] and f["forgot_at"] <= asked) or (f["revoked_at"] and f["revoked_at"] <= asked):
            continue
        if f["field"] == "gate":
            gate = f["value"]
        else:
            note = f["value"]
        sources.append(f["id"])
    return {"q": q["q"], "gate": gate, "note": note, "sources": sources}


def build_context(folder):
    return list(rows(folder, "blocks"))


def answer_context(blocks, q):
    mine = [b for b in blocks if b["readable"] is True and b["org"] == q["org"] and b["route"] == q["route"]
            and b["day"] == q["day"]]
    docs = [b for b in mine if b["kind"] == "docs" and b["state"] == "approved"]
    boards = [b for b in mine if b["kind"] == "board" and b["state"] == "confirmed"]
    doc = max(docs, key=lambda b: b["rev"]) if docs else None
    board = max(boards, key=lambda b: b["rev"]) if boards else None
    cited = [b for b in (doc, board) if b is not None]
    packed = [b["id"] for b in cited]
    cost = sum(b["cost"] for b in cited)
    gate = doc["gate"] if doc is not None and board is not None and doc["gate"] == board["gate"] else None
    printable = gate is not None
    if printable:
        cheapest = {}
        for g in mine:
            if g["kind"] == "guide" and g["state"] == "approved" and g["gate"] == gate and g["topic"]:
                if g["topic"] not in cheapest or g["cost"] < cheapest[g["topic"]]["cost"]:
                    cheapest[g["topic"]] = g
        for g in sorted(cheapest.values(), key=lambda g: g["cost"]):
            if cost + g["cost"] <= q["budget"]:
                packed.append(g["id"])
                cost += g["cost"]
    return {"q": q["q"], "action": "print" if printable else "hold", "gate": gate,
            "citations": [b["id"] for b in cited], "packed": packed}


TRACKS = {
    "people": (build_people, answer_people, "people_queries"),
    "memory": (build_memory, answer_memory, "memory_queries"),
    "context": (build_context, answer_context, "context_queries"),
}


def rush(folder, workers):
    jobs = {j["user"]: j for j in rows(folder, "jobs")}
    opens = {e["user"] for e in rows(folder, "events") if e["trigger"] == "open" and e["user"] in jobs}
    attempt, ok = plan_rush(jobs, opens, set(), workers, True)
    if not ok:
        raise SystemExit("baseline schedule misses a deadline with %d workers" % workers)
    return attempt


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("track", choices=["people", "memory", "context", "rush"])
    cli.add_argument("folder")
    cli.add_argument("--workers", type=int, default=24)
    args = cli.parse_args()
    if args.track == "rush":
        emit(rush(args.folder, args.workers))
    else:
        build, answer, queries = TRACKS[args.track]
        data = build(args.folder)
        emit(answer(data, q) for q in rows(args.folder, queries))


if __name__ == "__main__":
    main()
