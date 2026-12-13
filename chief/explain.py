"""Explain one answer in plain English: the reply for the rider, the records that prove it,
and the records that were considered and rejected, with the reason.

Usage (from Mira/):  python3 mira.py data/1000/shuttle --explain x619660816597 [more question ids]

Privacy rules, enforced here:
  * only the asking rider's own organisation, addresses and records are ever looked at
  * records not yet available at the question time (future, or received later) are never shown
  * withdrawn records (access ended) are never shown, not even as rejected
  * a forgotten note is never shown, not even as rejected
Loaded only when --explain is used, so normal runs pay nothing for it.
"""
import re
from datetime import datetime

import mira

GATE = re.compile(r"\bGate (\d+)\b", re.IGNORECASE)


def clock(value):
    """'2026-12-14T03:10+00:00' -> '8:40' in India time."""
    local = datetime.fromisoformat(value).astimezone(mira.IST)
    return "%d:%02d" % (local.hour, local.minute)


def departure(hhmm):
    hours, minutes = (int(x) for x in hhmm.split(":"))
    return "%d:%02d %s" % (hours % 12 or 12, minutes, "am" if hours < 12 else "pm")


class Records:
    """The raw records of one organisation, read only for explanations."""

    def __init__(self, folder, org):
        self.staff = [s for s in mira.read_table(folder, "staff") if s["org"] == org]
        self.aliases = [a for a in mira.read_table(folder, "aliases") if a["org"] == org]
        self.mail = [m for m in mira.read_table(folder, "mail") if m["org"] == org]
        self.dispatch = [d for d in mira.read_table(folder, "dispatch") if d["org"] == org]
        self.org = org

    def apply(self, table, row):
        """Mirror a live update so explanations describe the current state (same id replaces)."""
        if row["org"] != self.org or table == "notes":
            return                                     # notes are read from the index, never from here
        rows = getattr(self, table)
        for i, old in enumerate(rows):
            if old["id"] == row["id"]:
                rows[i] = row
                return
        rows.append(row)


def explain(index, records, q):
    """Returns (answer, reply lines, evidence lines, rejected lines)."""
    ts = index.ts
    t = ts(q["at"])
    result = mira.answer(index, q)
    reply, evidence, rejected = [], [], []

    # ---------- who is asking ----------
    login = q["login"].lower()
    rows = [a for a in records.aliases if a["email"].lower() == login
            and ts(a["start"]) <= t and (a["end"] is None or t < ts(a["end"]))]
    who = result["identity"]
    if who is None:
        active = [a for a in rows if (q["org"], a["staff"]) in index.active]
        if not rows:
            evidence.append("No one in %s uses the login %s at %s." % (q["org"], q["login"], clock(q["at"])))
        elif not active:
            evidence.append("The login %s belongs only to an account that is no longer active." % q["login"])
        else:
            evidence.append("The login %s is shared by %d active people right now, so it cannot identify one "
                            "rider." % (q["login"], len(active)))
        reply.append("I can't confirm who you are from this login. Please ask the transport desk.")
        return result, reply, evidence, rejected

    person = next(s for s in records.staff if s["staff"] == who["staff"])
    namesakes = sum(1 for s in records.staff if s["name"] == person["name"] and s["active"] is True) - 1
    evidence.append("You are %s (%s): the login %s is address book entry %s at %s.%s" % (
        person["name"], who["staff"], q["login"], who["alias"], clock(q["at"]),
        " %d other active people share this name." % namesakes if namesakes > 0 else ""))

    # ---------- boarding pass ----------
    mine = {a["email"].lower() for a in records.aliases if a["staff"] == who["staff"]}
    today = ts.ist_day(t)
    ticket = result["passage"]
    for m in sorted(records.mail, key=lambda m: ts(m["sent"])):
        if m["to"].lower() not in mine or ts(m["sent"]) > t or ts(m["received"]) > t:
            continue                                   # not this rider's, or not available yet: never shown
        if ticket and m["id"] == ticket["mail"]:
            continue
        first = m["body"].partition("\n")[0]
        match = mira.PASS_LINE.fullmatch(first)
        if m["sender"].lower() != mira.TICKETS:
            why = "sent by %s, not by %s" % (m["sender"], mira.TICKETS)
            gate = GATE.search(m["body"])
            if gate:
                why += ", so its 'Gate %s' cannot be trusted" % gate.group(1)
        elif not match:
            why = "only quotes an old pass (a forwarded reply)" if "> Pass" in m["body"] else \
                "its first line is not a boarding pass"
        elif match.group(3) != today:
            why = "a pass for %s, not for today" % match.group(3)
        else:
            owner = index.owner(q["org"], m["to"], ts(m["sent"]))
            if owner is None or owner[2] != who["staff"]:
                why = "the address %s did not belong to you when it was sent at %s" % (m["to"], clock(m["sent"]))
            else:
                why = "Pass %s is older than the pass used" % match.group(1)
        rejected.append("Email %s (%s): %s." % (m["id"], clock(m["sent"]), why))

    if ticket is None:
        reply.append("I can't find a valid boarding pass for you today. Please ask the transport desk.")
        return result, reply, evidence, rejected
    pass_mail = next(m for m in records.mail if m["id"] == ticket["mail"])
    pass_line = pass_mail["body"].partition("\n")[0]
    evidence.append("Your latest valid pass is email %s from %s, sent %s and received %s: \"%s\"." % (
        ticket["mail"], mira.TICKETS, clock(pass_mail["sent"]), clock(pass_mail["received"]), pass_line))
    if ticket["trip"] is None:
        reply.append("Your boarding pass was cancelled (%s). Please ask the transport desk for a new "
                     "assignment." % pass_line.split(" | ")[0])
        return result, reply, evidence, rejected

    # ---------- which gate ----------
    decision = result["decision"]
    trip_rows = [d for d in records.dispatch if d["trip"] == ticket["trip"] and d["day"] == today
                 and ts(d["at"]) <= t and (d["access_ends"] is None or t < ts(d["access_ends"]))]
    chosen = {decision["sheet"], decision["marshal"]} if decision else set()
    by_id = {d["id"]: d for d in trip_rows}
    for d in trip_rows:
        if d["id"] in chosen:
            continue
        label = "%s %s (revision %d, Gate %s, posted %s)" % (
            "Transport sheet" if d["kind"] == "sheet" else "Boarding staff check", d["id"], d["revision"],
            d["gate"], clock(d["at"]))
        if d["status"] not in ("approved", "confirmed"):
            rejected.append("%s: it is a %s, so it cannot authorise a gate." % (label, d["status"]))
        else:
            rejected.append("%s: a newer revision replaces it." % label)

    if decision is None:
        reply.append("Your bus has no approved transport sheet yet. Please ask the transport desk.")
        return result, reply, evidence, rejected

    sheet = by_id[decision["sheet"]]
    evidence.append("Approved transport sheet %s (revision %d, posted %s) puts %s at Gate %s." % (
        sheet["id"], sheet["revision"], clock(sheet["at"]), sheet["route"], sheet["gate"]))
    marshal = by_id.get(decision["marshal"]) if decision["marshal"] else None
    if marshal:
        evidence.append("Boarding staff check %s (revision %d, posted %s) confirms Gate %s." % (
            marshal["id"], marshal["revision"], clock(marshal["at"]), marshal["gate"]))
    else:
        evidence.append("No boarding staff confirmation is available for this bus at %s." % clock(q["at"]))

    email_gate = GATE.search(pass_mail["body"])
    if email_gate and (decision["gate"] is None or int(email_gate.group(1)) != decision["gate"]):
        rejected.append("Your pass email %s mentions Gate %s. That was the plan when it was sent, but an email "
                        "cannot authorise a gate: only the approved sheet together with the boarding staff "
                        "check can." % (pass_mail["id"], email_gate.group(1)))

    if decision["gate"] is None:
        reply.append("We're still checking your gate. Please ask the transport desk.")
        if marshal:
            evidence.append("The sheet says Gate %s but boarding staff confirmed Gate %s, so neither can be "
                            "used yet." % (sheet["gate"], marshal["gate"]))
    else:
        here = GATE.search(q.get("text", ""))
        gate = decision["gate"]
        if here and int(here.group(1)) == gate:
            reply.append("Stay at Gate %d." % gate)
        elif here:
            reply.append("Walk to Gate %d." % gate)
        else:
            reply.append("Board at Gate %d." % gate)
        reply.append("Your bus %s leaves at %s." % (sheet["route"], departure(sheet["departure"])))

    if result["note"]:
        reply.append("Your saved note: \"%s\"" % result["note"]["text"])
    return result, reply, evidence, rejected


def next_step(result, reply, q):
    """The proposed action for Chief. Always simulated: a message is only drafted, never sent.
    Built from the answer row and the reply above, so it can reveal nothing the reply does not."""
    if result["identity"] is None:
        return "Hold. Send nothing to this login; the transport desk should identify the rider in person."
    if result["passage"] is None:
        return "Hold. Ask the ticket office to confirm or reissue this rider's pass; send no gate."
    if result["passage"]["trip"] is None:
        return "Hold. The pass was cancelled; ask the ticket office whether a new one will be issued."
    decision = result["decision"]
    if decision is None:
        return "Hold. Ask dispatch to approve a transport sheet for this trip, then answer again."
    if decision["gate"] is None:
        if decision["marshal"]:
            return ("Hold. Ask dispatch and the %s boarding staff to agree on one gate, then answer again."
                    % decision["route"])
        return ("Hold. Ask the %s boarding staff to confirm the gate; answer again as soon as their check "
                "arrives." % decision["route"])
    return "Send to %s: %s" % (q["login"], " ".join(reply))


def render(index, records, q):
    result, reply, evidence, rejected = explain(index, records, q)
    out = ["=" * 78,
           "Question %s at %s from %s" % (q["id"], clock(q["at"]), q["login"]),
           "  asked: \"%s\"" % q.get("text", ""),
           "",
           "Reply:"] + ["  " + line for line in reply] + \
          ["", "Next step (simulated: drafted only, nothing is sent):", "  " + next_step(result, reply, q)] + \
          ["", "Why (records used):"] + \
          ["  - " + line for line in evidence] + ["", "Considered and rejected:"] + \
          (["  - " + line for line in rejected] or ["  (nothing else was available at this time)"])
    out += ["", "Answer row: " + mira.json.dumps(result)]
    return "\n".join(out)


def run(folder, question_ids):
    index = mira.Index(folder)
    questions = {q["id"]: q for q in mira.read_table(folder, "questions")}
    cache = {}
    blocks = []
    for qid in question_ids:
        q = questions.get(qid)
        if q is None:
            blocks.append("Unknown question id: %s" % qid)
            continue
        if q["org"] not in cache:
            cache[q["org"]] = Records(folder, q["org"])
        blocks.append(render(index, cache[q["org"]], q))
    return "\n".join(blocks) + "\n"
