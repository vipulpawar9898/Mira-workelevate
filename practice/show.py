"""Human-readable view of one practice answer, for the demo. Loaded only by `solve.py --show`.

  people   counts of members, then the query, candidates inspected and a useful distinction (role only)
  memory   which plan time was used, the answer and its sources; a suppressed note is never printed
  context  every block passed to Chief, its cost, and which blocks authorise the decision
  rush     one user's attempts on the timeline and the brief they receive
"""
from solve import TRACKS, deactivate_people, norm, rows, rush


def show_people(folder, qid):
    directory = list(rows(folder, "directory"))
    tw = [d for d in directory if d["org"] == "TW"]
    members = [d for d in tw if d["state"] == "member"]
    out = ["Directory for TW: %d member records (%d active, %d deactivated), %d invitations, %d orphans."
           % (len(members), sum(d["active"] is True for d in members), sum(d["active"] is not True for d in members),
              sum(d["state"] == "invite" for d in tw), sum(d["state"] == "orphan" for d in tw))]
    q = next(q for q in rows(folder, "people_queries") if q["q"] == qid)
    build, answer, _ = TRACKS["people"]
    index = build(folder)
    result = answer(index, q)
    pool = index[0].get((q["org"], q["route"], norm(q["name"])), [])
    out.append("Query %s: %s on route %s asks for \"%s\"%s." % (
        qid, q["caller"], q["route"], q["name"], " with role " + q["role"] if q["role"] else ""))
    out.append("Rows inspected: %d (only active members of this org and route with that exact name)." % len(pool))
    if result["action"] == "match":
        out.append("Answer: match %s. Preview the handoff to this person; nothing is sent." % result["user"])
        # live change after the preview: the matched user is deactivated, so the handoff is checked again
        deactivate_people(index, q["org"], result["user"])
        again = answer(index, q)
        out.append("Live change: %s is deactivated after the preview. Checked again before any handoff: %s." % (
            result["user"], {"none": "none, nobody is selected and the handoff is cancelled",
                             "ask": "ask, more than one person still matches",
                             "match": "match %s" % again["user"]}[again["action"]]))
    elif result["action"] == "ask":
        roles = sorted({r for _, r in pool})
        out.append("Answer: ask. %d people match. Ask one useful question: which role do you need (%s)?"
                   % (len(pool), " or ".join(roles)))
    else:
        out.append("Answer: none. No active member of %s on %s matches; a partial name never selects anyone."
                   % (q["org"], q["route"]))
    return out


def show_memory(folder, qid):
    q = next(q for q in rows(folder, "memory_queries") if q["q"] == qid)
    build, answer, _ = TRACKS["memory"]
    result = answer(build(folder), q)
    plan = q["as_of"] or q["at"]
    out = ["Query %s: %s on %s asks at %s%s." % (qid, q["viewer"], q["route"], q["at"],
                                                 " about the plan at " + q["as_of"] if q["as_of"] else "")]
    out.append("Plan shown as of %s; anything forgotten or revoked by %s is excluded, even from the past plan."
               % (plan, q["at"]))
    out.append("Answer: Gate %s. Note: %s. Sources: %s." % (
        result["gate"], "\"%s\"" % result["note"] if result["note"] else "none", ", ".join(result["sources"])))
    out.append("A cached answer is rechecked the same way on every request, so a forget takes effect at once.")
    return out


def show_context(folder, qid):
    q = next(q for q in rows(folder, "context_queries") if q["q"] == qid)
    build, answer, _ = TRACKS["context"]
    result = answer(build(folder), q)
    blocks = {b["id"]: b for b in rows(folder, "blocks")}
    out = ["Query %s: can %s print the sign for %s on %s? Budget %d units." % (
        qid, q["viewer"], q["route"], q["day"], q["budget"])]
    total = 0
    for bid in result["packed"]:
        b = blocks[bid]
        total += b["cost"]
        role = "authorises" if bid in result["citations"] else "helpful guide (%s), not authorisation" % b["topic"]
        out.append("  %-14s %-6s rev %-3s Gate %-3s %4d units  %s" % (bid, b["kind"], b["rev"], b["gate"], b["cost"],
                                                                     role))
    out.append("Context used: %d of %d units." % (total, q["budget"]))
    if result["action"] == "print":
        out.append("Answer: PRINT Gate %s. The approved sheet and the confirmed boarding check agree." % result["gate"])
    else:
        out.append("Answer: HOLD. The approved sheet and the confirmed boarding check are missing or disagree.")
    return out


def show_rush(folder, user, workers):
    attempts = [a for a in rush(folder, workers) if a["user"] == user]
    out = ["Rush schedule with %d workers, attempts for %s:" % (workers, user)]
    for i, a in enumerate(sorted(attempts, key=lambda a: a["start_ms"])):
        failed = len(attempts) == 2 and i == 0
        length = 400 if failed else (1200 if a["mode"] == "full" else 250)
        out.append("  worker %2d  %6d ms -> %6d ms  %-5s %s" % (
            a["worker"], a["start_ms"], a["start_ms"] + length, a["mode"],
            "failed, retry allowed from %d ms" % (a["start_ms"] + length + 2000) if failed else "delivered"))
    final = max(attempts, key=lambda a: a["start_ms"])
    if final["gate"] is None:
        brief = "We're still checking your gate. Please ask the transport desk."
    else:
        brief = "Board at Gate %s." % final["gate"]
    if final["mode"] == "full":
        brief += " (Full brief: includes why, e.g. dispatch has %s this gate.)" % (
            "not cleared" if final["gate"] is None else "confirmed")
    out.append("Brief delivered: " + brief)
    return out


def show(track, folder, ident, workers):
    if track == "people":
        lines = show_people(folder, ident)
    elif track == "memory":
        lines = show_memory(folder, ident)
    elif track == "context":
        lines = show_context(folder, ident)
    else:
        lines = show_rush(folder, ident, workers)
    return "\n".join(lines) + "\n"
