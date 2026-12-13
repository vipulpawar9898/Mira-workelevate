"""The four practice exercises for the 9:10 shuttle, as JSON Lines on stdout.

Usage:  python3 solve.py people  data/1000
        python3 solve.py memory  data/1000
        python3 solve.py context data/10000
        python3 solve.py rush    data/10000 [--workers 20]
        python3 solve.py people  data/1000 --show QUERY_ID     (readable view; for rush give a user id)
Python 3.9+, standard library only. Works offline on any folder with the same files.

Design for speed: each file is decoded in chunks, every lookup is a dict keyed by what the
question supplies, and nothing is scanned per question.
"""
import argparse
import heapq
import json
import sys
from collections import deque
from pathlib import Path


def rows(folder, name, dedupe=None, chunk=4000):
    """Stream a JSONL file in chunks. dedupe(row) -> key; a record replayed with the same key is yielded once."""
    seen = set()
    with (Path(folder) / (name + ".jsonl")).open(encoding="utf-8") as handle:
        while True:
            lines = [line for line in handle.readlines(chunk * 200) if line.strip()]
            if not lines:
                return
            for row in json.loads("[" + ",".join(lines) + "]"):
                if dedupe is not None:
                    key = dedupe(row)
                    if key in seen:
                        continue
                    seen.add(key)
                yield row


def emit(results):
    encode = json.JSONEncoder(allow_nan=False).encode
    sys.stdout.write("".join(encode(row) + "\n" for row in results))


# Each exercise is split into build_*(folder) -> index, built once, and answer_*(index, q) -> row,
# a short lookup per question. The benchmark times answer_* per request.

# ---------- 01 people: which Priya Rao? ----------

def norm(name):
    """Trim, collapse spaces, ignore case. Missing names (orphan accounts) become ''."""
    return " ".join(name.split()).casefold() if name else ""


def build_people(folder):
    by_name = {}      # (org, route, name) -> [(user id, role)]
    by_user = {}      # (org, route, user id) -> role
    # a directory id can repeat in another organisation, so identity is (org, id)
    for d in rows(folder, "directory", dedupe=lambda r: (r["org"], r["id"], r["route"])):
        if d["state"] != "member" or d["active"] is not True:
            continue                          # invites, orphans and deactivated accounts never qualify
        by_name.setdefault((d["org"], d["route"], norm(d["name"])), []).append((d["id"], d["role"]))
        by_user[(d["org"], d["route"], d["id"])] = d["role"]
    return by_name, by_user, {}   # third: (org, user id) -> name buckets, filled only on the first deactivation


def answer_people(index, q):
    by_name, by_user = index[0], index[1]
    org, route, role = q["org"], q["route"], q["role"]
    if norm(q["name"]) == "me":
        mine = by_user.get((org, route, q["caller"]), False)
        matches = [q["caller"]] if mine is not False and (role is None or mine == role) else []
    else:
        matches = [uid for uid, r in by_name.get((org, route, norm(q["name"])), ()) if role is None or r == role]
    if len(matches) == 1:
        return {"q": q["q"], "action": "match", "user": matches[0]}
    return {"q": q["q"], "action": "ask" if matches else "none", "user": None}


def deactivate_people(index, org, uid):
    """A live change: user `uid` of `org` is deactivated. Removes them from every bucket in place, so the next
    answer (including one re-checked after a preview) can never select them. Returns how many buckets changed.
    The first call maps each person to their name buckets once (normal runs never pay for it); after that a
    deactivation touches only that person's own buckets."""
    by_name, by_user, owned = index
    if not owned:
        for key, bucket in by_name.items():
            for u, _ in bucket:
                owned.setdefault((key[0], u), []).append(key)
    keys = owned.pop((org, uid), ())
    for key in keys:
        by_name[key] = [(u, r) for u, r in by_name[key] if u != uid]
        by_user.pop((org, key[1], uid), None)
    return len(keys)


# ---------- 02 memory: I asked you to forget ----------

def build_memory(folder):
    # clocks are same-day zero-padded HH:MM, so text comparison is time order
    shared = {}       # (org, route) -> facts visible to everyone on the route
    owned = {}        # (org, route, owner) -> that person's private facts
    for f in rows(folder, "facts", dedupe=lambda r: r["id"]):
        fact = (f["start"], f["end"], f["forgot_at"], f["revoked_at"], f["field"] == "gate", f["value"], f["id"])
        if f["owner"] is None:
            shared.setdefault((f["org"], f["route"]), []).append(fact)
        else:
            owned.setdefault((f["org"], f["route"], f["owner"]), []).append(fact)
    return shared, owned


def answer_memory(index, q):
    shared, owned = index
    asked = q["at"]                                   # when the request is made
    plan = q["as_of"] or asked                        # which version of the plan to show
    route = (q["org"], q["route"])
    gate = note = None
    sources = []
    for facts in (shared.get(route, ()), owned.get(route + (q["viewer"],), ())):
        for start, end, forgot, revoked, is_gate, value, fact_id in facts:
            if start > plan or (end is not None and plan >= end):
                continue                              # not part of the plan at that time
            if (forgot and forgot <= asked) or (revoked and revoked <= asked):
                continue                              # forgotten or revoked by request time, even for old plans
            if is_gate:
                gate = value
            else:
                note = value
            sources.append(fact_id)
    return {"q": q["q"], "gate": gate, "note": note, "sources": sources}


# ---------- 03 context: can I print the sign? ----------

def build_context(folder):
    best = {}         # (org, route, day) -> {"docs": block, "board": block}
    guides = {}       # (org, route, day, gate) -> {topic: cheapest approved guide}
    for b in rows(folder, "blocks", dedupe=lambda r: r["id"]):
        if b["readable"] is not True:
            continue                                  # unreadable blocks never enter the context
        key = (b["org"], b["route"], b["day"])
        kind, state = b["kind"], b["state"]
        if (kind == "docs" and state == "approved") or (kind == "board" and state == "confirmed"):
            slot = best.setdefault(key, {})
            if kind not in slot or b["rev"] > slot[kind]["rev"]:
                slot[kind] = b
        elif kind == "guide" and state == "approved" and b["topic"] is not None:
            topics = guides.setdefault(key + (b["gate"],), {})
            if b["topic"] not in topics or b["cost"] < topics[b["topic"]]["cost"]:
                topics[b["topic"]] = b
    # one guide per topic, cheapest first, so packing is a single pass per question
    ranked = {k: sorted(t.values(), key=lambda g: g["cost"]) for k, t in guides.items()}
    return best, ranked


def answer_context(index, q):
    best, guides = index
    key = (q["org"], q["route"], q["day"])
    slot = best.get(key, {})
    doc, board = slot.get("docs"), slot.get("board")
    cited = [b for b in (doc, board) if b is not None]
    packed = [b["id"] for b in cited]
    cost = sum(b["cost"] for b in cited)
    printable = doc is not None and board is not None and doc["gate"] == board["gate"]
    if printable:
        for g in guides.get(key + (doc["gate"],), ()):   # add each topic's cheapest guide while it fits
            if cost + g["cost"] <= q["budget"]:
                packed.append(g["id"])
                cost += g["cost"]
    return {"q": q["q"], "action": "print" if printable else "hold", "gate": doc["gate"] if printable else None,
            "citations": [b["id"] for b in cited], "packed": packed}


TRACKS = {  # track -> (build, answer, query file)
    "people": (build_people, answer_people, "people_queries"),
    "memory": (build_memory, answer_memory, "memory_queries"),
    "context": (build_context, answer_context, "context_queries"),
}


def solve(track, folder):
    build, answer, queries = TRACKS[track]
    index = build(folder)
    return (answer(index, q) for q in rows(folder, queries))


def people(folder):
    return solve("people", folder)


def memory(folder):
    return solve("memory", folder)


def context(folder):
    return solve("context", folder)


# ---------- 04 rush: the 9:00 rush ----------

FULL, BASIC, FAIL, BACKOFF = 1200, 250, 400, 2000
OPEN_DEADLINE, FINAL_DEADLINE = 120_000, 300_000


def simulate(order, retry_tier, is_full, gate, opens, workers):
    """Event simulation in integer ms. order = five FIFO tiers of (user, failed) in priority order.
    Returns (attempt rows, whether every deadline held). Retries rejoin their tier once allowed."""
    tiers = [deque(t) for t in order]
    free = [(0, w) for w in range(workers)]           # (time the worker is free, worker number)
    waiting = deque()                                 # retries in release order (failures end in time order)
    out, on_time = [], True
    pop, push = heapq.heappop, heapq.heappush
    pending = sum(len(t) for t in tiers)
    while pending:
        now, worker = pop(free)
        while waiting and waiting[0][0] <= now:
            user = waiting.popleft()[1]
            tiers[retry_tier[user]].append((user, False))
        tier = next((t for t in tiers if t), None)
        if tier is None:                              # idle until the next retry is allowed
            push(free, (waiting[0][0], worker))
            continue
        user, failed = tier.popleft()
        full = is_full(user)
        mode = "full" if full else "basic"
        if failed:
            out.append({"user": user, "worker": worker, "start_ms": now, "mode": mode, "gate": None})
            end = now + FAIL
            waiting.append((end + BACKOFF, user))
        else:
            pending -= 1
            out.append({"user": user, "worker": worker, "start_ms": now, "mode": mode, "gate": gate[user]})
            end = now + (FULL if full else BASIC)
            if end > FINAL_DEADLINE or (user in opens and end > OPEN_DEADLINE):
                on_time = False
        push(free, (end, worker))
    return out, on_time


def plan_rush(jobs, opens, upgraded, workers, fails_first):
    """Priority: failed first attempts (all, or only app-openers) -> app-openers -> upgraded -> basic."""
    order = [[], [], [], [], []]
    retry_tier = {}
    for user in sorted(jobs):
        tier = 1 if user in opens else (3 if user in upgraded else 4)
        retry_tier[user] = tier
        if jobs[user]["fail_first"]:
            order[0 if (fails_first or user in opens) else 2].append((user, True))
        else:
            order[tier].append((user, False))
    full = opens | upgraded
    gate = {u: j["gate"] for u, j in jobs.items()}
    return simulate(order, retry_tier, full.__contains__, gate, opens, workers)


def rush(folder, workers):
    jobs = {j["user"]: j for j in rows(folder, "jobs", dedupe=lambda r: r["user"])}
    opens = {e["user"] for e in rows(folder, "events") if e["trigger"] == "open" and e["user"] in jobs}
    others = sorted(u for u in jobs if u not in opens)

    # proven ceiling: spare worker time after the mandatory work, divided by the extra cost of a full brief
    fails = sum(1 for j in jobs.values() if j["fail_first"])
    mandatory = len(opens) * FULL + len(others) * BASIC + fails * FAIL
    ceiling = max(0, min(len(others), (workers * FINAL_DEADLINE - mandatory) // (FULL - BASIC)))

    # 1) the ceiling itself fits with either order: nothing can beat it, one or two simulations total
    for fails_first in (True, False):
        attempt, ok = plan_rush(jobs, opens, set(others[:ceiling]), workers, fails_first)
        if ok:
            return attempt

    # 2) otherwise binary search below the ceiling for each order and keep the best
    best = None
    for fails_first in (True, False):
        low, high = 0 if best is None else best[0] + 1, ceiling - 1
        while low <= high:
            mid = (low + high) // 2
            attempt, ok = plan_rush(jobs, opens, set(others[:mid]), workers, fails_first)
            if ok:
                best, low = (mid, attempt), mid + 1
            else:
                high = mid - 1
    if best is None:
        raise SystemExit("no on-time schedule exists with %d workers" % workers)
    return best[1]


# ---------- command line ----------

def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("track", choices=["people", "memory", "context", "rush"])
    cli.add_argument("folder", type=Path, help="data/1000 or data/10000 (or any folder with the same files)")
    cli.add_argument("--workers", type=int, default=24, help="rush only; 20 for the live change")
    cli.add_argument("--show", metavar="ID", help="print one answer in readable form (rush: a user id)")
    args = cli.parse_args()
    if args.show:
        import show                            # loaded only on request
        sys.stdout.write(show.show(args.track, args.folder, args.show, args.workers))
        return
    if args.track == "rush":
        emit(rush(args.folder, args.workers))
    else:
        emit(solve(args.track, args.folder))


if __name__ == "__main__":
    main()
