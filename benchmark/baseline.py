"""Baseline for the performance comparison: the straightforward way to answer each question.

Same rules as mira.py, written independently, with no indexes: every question scans every
record list. Timestamps are parsed once at load so the comparison measures lookups, not parsing.
Usage (from Mira/):  python3 benchmark/baseline.py data/1000/shuttle > baseline.jsonl
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
TICKETS = "tickets@tamarind.example"
PASS_LINE = re.compile(r"Pass (\d+) \| (?:Board (\S+)|Cancel) \| (\d{4}-\d{2}-\d{2})")
TABLES = ("staff", "aliases", "mail", "dispatch", "notes")


def T(value):
    return datetime.fromisoformat(value) if value else None


def at(value):
    return datetime.fromisoformat(value)


def load(folder):
    tables = {}
    for name in TABLES + ("questions",):
        rows, seen = [], set()
        with (Path(folder) / (name + ".jsonl")).open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    row = json.loads(line)
                    if row["id"] not in seen:
                        seen.add(row["id"])
                        rows.append(row)
        tables[name] = rows
    for a in tables["aliases"]:
        a["_s"], a["_e"] = T(a["start"]), T(a["end"])
    for m in tables["mail"]:
        m["_s"], m["_r"] = T(m["sent"]), T(m["received"])
    for d in tables["dispatch"]:
        d["_a"], d["_e"] = T(d["at"]), T(d["access_ends"])
    for n in tables["notes"]:
        n["_s"], n["_f"] = T(n["start"]), T(n["forgot"])
    return tables


def owners(db, org, email, t, active_only):
    email = email.lower()
    rows = [a for a in db["aliases"] if a["org"] == org and a["email"].lower() == email
            and a["_s"] <= t and (a["_e"] is None or t < a["_e"])]
    if active_only:
        rows = [a for a in rows if any(s["org"] == org and s["staff"] == a["staff"] and s["active"] is True
                                       for s in db["staff"])]
    return rows


def answer(db, q):
    t, org = at(q["at"]), q["org"]
    out = {"q": q["id"], "identity": None, "passage": None, "decision": None, "note": None}
    who = owners(db, org, q["login"], t, True)
    if len(who) != 1:
        return out
    staff = who[0]["staff"]
    out["identity"] = {"staff": staff, "alias": who[0]["id"]}

    day = t.astimezone(IST).date().isoformat()
    mine = {a["email"].lower() for a in db["aliases"] if a["org"] == org and a["staff"] == staff}
    best = None
    for m in db["mail"]:
        if m["org"] != org or m["sender"].lower() != TICKETS or m["_s"] > t or m["_r"] > t:
            continue
        if m["to"].lower() not in mine:
            continue
        match = PASS_LINE.fullmatch(m["body"].split("\n")[0])
        if not match or match.group(3) != day:
            continue
        rec = owners(db, org, m["to"], m["_s"], False)
        if len(rec) != 1 or rec[0]["staff"] != staff:
            continue
        rank = (int(match.group(1)), m["_s"])
        if best is None or rank > best[0]:
            best = (rank, m, rec[0], match.group(2))
    if best is None:
        return out
    _, m, rec, trip = best
    out["passage"] = {"mail": m["id"], "alias": rec["id"], "trip": trip}
    if trip is None:
        return out

    visible = [d for d in db["dispatch"] if d["org"] == org and d["trip"] == trip and d["day"] == day
               and d["_a"] <= t and (d["_e"] is None or t < d["_e"])]
    sheets = [d for d in visible if d["kind"] == "sheet" and d["status"] == "approved"]
    marshals = [d for d in visible if d["kind"] == "marshal" and d["status"] == "confirmed"]
    if sheets:
        sheet = max(sheets, key=lambda d: (d["revision"], d["_a"]))
        marshal = max(marshals, key=lambda d: (d["revision"], d["_a"])) if marshals else None
        agreed = marshal is not None and marshal["gate"] == sheet["gate"]
        out["decision"] = {"route": sheet["route"], "gate": sheet["gate"] if agreed else None,
                           "sheet": sheet["id"], "marshal": marshal["id"] if marshal else None}

    live = [n for n in db["notes"] if n["org"] == org and n["owner"] == staff
            and n["_s"] <= t and (n["_f"] is None or t < n["_f"])]
    if live:
        n = max(live, key=lambda n: n["_s"])
        out["note"] = {"source": n["id"], "text": n["text"]}
    return out


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    db = load(args.folder)
    for q in db["questions"]:
        sys.stdout.write(json.dumps(answer(db, q), allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
