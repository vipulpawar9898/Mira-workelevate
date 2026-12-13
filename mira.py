"""Will Mira catch her bus? Answers every question in a data folder as JSON Lines.

Usage:  python3 mira.py data/1000/shuttle > pilot.jsonl
        python3 mira.py data/1000/shuttle --explain QUESTION_ID [...]   (plain-English reply with evidence)
        python3 mira.py data/1000/shuttle --live EVENTS.jsonl --watch QUESTION_ID [...]   (live updates)
Python 3.9+, standard library only. Works offline on any folder with the same files.

Design for speed:
  * files are decoded in chunks with one C-level json call per chunk instead of one call per line
  * timestamps become integer epoch seconds (cached), so comparisons are cheap
  * every lookup list is pre-sorted best-first, so a question stops at the first valid record
  * only the needed fields are kept, as tuples; raw records are dropped after indexing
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


# ---------- loading ----------

def read_table(folder, name, chunk=4000):
    """Stream a JSONL file in chunks (one C-level json call per chunk, low memory).
    A record replayed with the same id is yielded once."""
    seen = set()
    with (Path(folder) / (name + ".jsonl")).open(encoding="utf-8") as handle:
        while True:
            lines = [line for line in handle.readlines(chunk * 200) if line.strip()]
            if not lines:
                return
            for row in json.loads("[" + ",".join(lines) + "]"):
                key = row.get("id")
                if key is None or key not in seen:
                    seen.add(key)
                    yield row


class Clock:
    """Converts ISO timestamps (any offset) to epoch seconds, caching repeated strings."""

    def __init__(self):
        self.cache: dict = {None: None}
        self.days: dict = {}

    def __call__(self, value):
        seconds = self.cache.get(value)
        if seconds is None and value is not None:
            seconds = int(datetime.fromisoformat(value).timestamp())
            self.cache[value] = seconds
        return seconds

    def ist_day(self, seconds):
        day = self.days.get(seconds)
        if day is None:
            day = datetime.fromtimestamp(seconds, IST).date().isoformat()
            self.days[seconds] = day
        return day


# ---------- index: built once, then every question is a short lookup ----------

def best_first(rows):
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)


class Index:
    def __init__(self, folder):
        self.folder = folder
        self.ts = Clock()
        self.active = set()     # (org, staff) of active employees; the same key exists in other organisations
        self.aliases = {}       # (org, lower-case email) -> [(start, end, staff, alias id)]
        self.tickets = {}       # (org, lower-case email) -> {mail id: (pass, sent, received, mail id, trip, day)}
        self.passes = {}        # (org, staff, day) -> [(pass, sent, received, mail id, alias id, trip)] best first
        self.dispatch = {}      # (org, trip, day) -> {"sheet": [...], "marshal": [...]} best first
        self.notes = {}         # (org, owner) -> [(start, forgot, note id, text)] latest first
        self._where: dict = {}  # (table, record id) -> (original row,), filled on the first live update
        self._mapped = False
        self._emails = None     # (org, staff) -> {(org, email)}, built on first need, kept current by updates
        self._ready = False     # False while loading (one sort at the end); True for live updates (sort one list)
        self._filed: dict = {}  # mail id -> passes key it is filed under, built on the first live update

        for s in read_table(folder, "staff"):
            self._staff(s)
        for a in read_table(folder, "aliases"):
            self.aliases.setdefault((a["org"], a["email"].lower()), []).append(self._alias_row(a))
        for m in read_table(folder, "mail"):
            self._mail(m)
        for d in read_table(folder, "dispatch"):
            self._dispatch(d)
        for n in read_table(folder, "notes"):
            self._note(n)
        for rows in self.passes.values():
            best_first(rows)
        for slot in self.dispatch.values():
            best_first(slot["sheet"])
            best_first(slot["marshal"])
        for rows in self.notes.values():
            rows.sort(key=lambda n: n[0], reverse=True)
        self._ready = True

    # ----- one record at a time (used by the initial load and by live updates) -----

    def _staff(self, s):
        key = (s["org"], s["staff"])
        if s["active"] is True:
            self.active.add(key)
        else:
            self.active.discard(key)

    def _alias_row(self, a):
        return (self.ts(a["start"]), self.ts(a["end"]), a["staff"], a["id"])

    def _mail(self, m):
        """Keep only well-formed ticket emails, then file them under the owner at SENT time."""
        if m["sender"].lower() != TICKETS:
            return None
        match = PASS_LINE.fullmatch(m["body"].partition("\n")[0])
        if not match:
            return None
        number, trip, day = match.groups()
        ticket = (int(number), self.ts(m["sent"]), self.ts(m["received"]), m["id"], trip, day)
        key = (m["org"], m["to"].lower())
        self.tickets.setdefault(key, {})[m["id"]] = ticket
        self._file_ticket(key, ticket)
        return key

    def _file_ticket(self, key, ticket):
        owner = self.owner(key[0], key[1], ticket[1])
        if owner is not None:
            number, sent, received, mail_id, trip, day = ticket
            filed = (key[0], owner[2], day)
            rows = self.passes.setdefault(filed, [])
            rows.append((number, sent, received, mail_id, owner[3], trip))
            if self._ready:
                best_first(rows)              # live update: re-sort only this person's list for this day
            if self._mapped:
                self._filed[mail_id] = filed

    def _dispatch(self, d):
        if d["kind"] == "sheet" and d["status"] == "approved":
            kind = "sheet"
        elif d["kind"] == "marshal" and d["status"] == "confirmed":
            kind = "marshal"
        else:
            return None                       # drafts and unconfirmed rows can never authorise a gate
        key = (d["org"], d["trip"], d["day"])
        slot = self.dispatch.setdefault(key, {"sheet": [], "marshal": []})
        slot[kind].append((d["revision"], self.ts(d["at"]), self.ts(d["access_ends"]), d["id"], d["gate"], d["route"]))
        return key

    def _note(self, n):
        key = (n["org"], n["owner"])
        self.notes.setdefault(key, []).append((self.ts(n["start"]), self.ts(n["forgot"]), n["id"], n["text"]))
        return key

    # ----- live updates -----

    def add(self, table, row):
        """Apply one new or changed record. Returns the set of things whose answers may change:
        ("staff", org, staff), ("login", org, email) or ("trip", org, trip, day).
        An identical replay returns an empty set."""
        if not self._mapped:
            self._build_where()
        old = self._where.get((table, row["id"]))
        if old is not None and old[0] == row:
            return set()                      # duplicate event: nothing changes
        touched = set()
        if old is not None:
            touched |= self._remove(table, old[0])
        touched |= self._insert(table, row)
        self._where[(table, row["id"])] = (row,)
        return touched

    def _build_where(self):
        """Map every record id to its original row so a changed record can be found and replaced.
        Built once, on the first live update, so normal runs pay nothing for it."""
        self._mapped = True
        self.emails_of("", "")                    # build the staff -> addresses map now, not mid-update
        for filed, rows in self.passes.items():   # where each ticket is filed, so updates never scan all passes
            for p in rows:
                self._filed[p[3]] = filed
        for table in TABLES:
            for row in read_table(self.folder, table):
                self._where[(table, row["id"])] = (row,)

    def _insert(self, table, row):
        org = row["org"]
        if table == "staff":
            self._staff(row)
            return {("staff", org, row["staff"])}
        if table == "aliases":
            key = (org, row["email"].lower())
            self.aliases.setdefault(key, []).append(self._alias_row(row))
            if self._emails is not None:
                self._emails.setdefault((org, row["staff"]), set()).add(key)
            return self._refile(key) | {("staff", org, row["staff"]), ("login",) + key}
        if table == "mail":
            before = self._staff_of_tickets((org, row["to"].lower()))
            key = self._mail(row)
            if key is None:
                return set()
            return before | self._staff_of_tickets(key)
        if table == "dispatch":
            key = self._dispatch(row)
            if key is None:
                return set()
            best_first(self.dispatch[key]["sheet"])
            best_first(self.dispatch[key]["marshal"])
            return {("trip",) + key}
        if table == "notes":
            key = self._note(row)
            self.notes[key].sort(key=lambda n: n[0], reverse=True)
            return {("staff",) + key}
        raise ValueError("unknown table %r" % table)

    def _remove(self, table, row):
        org = row["org"]
        if table == "staff":
            self.active.discard((org, row["staff"]))
            return {("staff", org, row["staff"])}
        if table == "aliases":
            key = (org, row["email"].lower())
            self.aliases[key] = [a for a in self.aliases.get(key, []) if a[3] != row["id"]]
            if self._emails is not None and not any(a[2] == row["staff"] for a in self.aliases[key]):
                self._emails.get((org, row["staff"]), set()).discard(key)
            return self._refile(key) | {("staff", org, row["staff"]), ("login",) + key}
        if table == "mail":
            key = (org, row["to"].lower())
            touched = self._staff_of_tickets(key)
            self.tickets.get(key, {}).pop(row["id"], None)
            self._drop_passes({row["id"]})
            return touched
        if table == "dispatch":
            key = (org, row["trip"], row["day"])
            slot = self.dispatch.get(key)
            if slot:
                for kind in ("sheet", "marshal"):
                    slot[kind] = [d for d in slot[kind] if d[3] != row["id"]]
            return {("trip",) + key}
        if table == "notes":
            key = (org, row["owner"])
            self.notes[key] = [n for n in self.notes.get(key, []) if n[2] != row["id"]]
            return {("staff",) + key}
        raise ValueError("unknown table %r" % table)

    def _refile(self, key):
        """An address changed hands: re-decide the owner of every ticket sent to it."""
        tickets = self.tickets.get(key, {})
        if not tickets:
            return set()
        touched = self._staff_of_tickets(key)
        self._drop_passes(set(tickets))
        for ticket in tickets.values():
            self._file_ticket(key, ticket)
        return touched | self._staff_of_tickets(key)

    def _staff_of_tickets(self, key):
        """Employees whose passes include a ticket sent to this address (direct lookup, no scan)."""
        filed = self._filed
        return {("staff", filed[m][0], filed[m][1]) for m in self.tickets.get(key, {}) if m in filed}

    def _drop_passes(self, mail_ids):
        """Remove these tickets from the one list each is filed under (direct lookup, no scan)."""
        for m in mail_ids:
            filed = self._filed.pop(m, None)
            if filed is not None:
                self.passes[filed] = [p for p in self.passes[filed] if p[3] != m]

    def emails_of(self, org, staff):
        """Every address an employee has ever used (lazy map, built once on first use)."""
        if self._emails is None:
            self._emails = {}
            for key, rows in self.aliases.items():
                for a in rows:
                    self._emails.setdefault((key[0], a[2]), set()).add(key)
        return self._emails.get((org, staff), ())

    def owner(self, org, email, t, active_only=False):
        """The single alias row owning this address at time t; None if there are zero or several."""
        found = None
        for row in self.aliases.get((org, email.lower()), ()):
            start, end = row[0], row[1]
            if start <= t and (end is None or t < end):
                if active_only and (org, row[2]) not in self.active:
                    continue
                if found is not None:
                    return None               # two owners at once: ambiguous
                found = row
        return found


def affected(index, questions, previous, touched):
    """Questions that must be re-answered after an update, given the previous answers.
    Everything else is provably unchanged, so it is not recomputed."""
    if not touched:
        return []
    staff_tags = {(t[1], t[2]) for t in touched if t[0] == "staff"}
    logins = {(t[1], t[2]) for t in touched if t[0] == "login"}
    trips = {(t[1], t[2], t[3]) for t in touched if t[0] == "trip"}
    # every address of a touched employee: their identity could appear or disappear
    for org, staff in staff_tags:
        logins.update(index.emails_of(org, staff))
    out = []
    for q in questions:
        org = q["org"]
        before = previous[q["id"]]
        who, ticket = before["identity"], before["passage"]
        if (org, q["login"].lower()) in logins or (who and (org, who["staff"]) in staff_tags) or \
                (ticket and ticket["trip"] and (org, ticket["trip"], index.ts.ist_day(index.ts(q["at"]))) in trips):
            out.append(q)
    return out


# ---------- the four answers ----------

def first_visible(rows, t):
    """First (best-ranked) dispatch row already posted and not yet withdrawn at t."""
    for row in rows:
        if row[1] <= t and (row[2] is None or t < row[2]):
            return row
    return None


def answer(index, q):
    t = index.ts(q["at"])
    org = q["org"]
    result = {"q": q["id"], "identity": None, "passage": None, "decision": None, "note": None}

    # 1. identity: exactly one active employee owns this login right now
    who = index.owner(org, q["login"], t, active_only=True)
    if who is None:
        return result
    staff = who[2]
    result["identity"] = {"staff": staff, "alias": who[3]}

    # 2. passage: highest pass number (then latest sent) already sent AND received
    day = index.ts.ist_day(t)
    ticket = None
    for p in index.passes.get((org, staff, day), ()):
        if p[1] <= t and p[2] <= t:
            ticket = p
            break
    if ticket is None:
        return result
    trip = ticket[5]
    result["passage"] = {"mail": ticket[3], "alias": ticket[4], "trip": trip}
    if trip is None:
        return result                         # cancelled: keep the proof, no gate, no note

    # 3. decision: best approved sheet and best confirmed marshal, chosen independently
    slot = index.dispatch.get((org, trip, day))
    if slot is not None:
        sheet = first_visible(slot["sheet"], t)
        if sheet is not None:
            marshal = first_visible(slot["marshal"], t)
            agreed = marshal is not None and marshal[4] == sheet[4]
            result["decision"] = {"route": sheet[5], "gate": sheet[4] if agreed else None,
                                  "sheet": sheet[3], "marshal": marshal[3] if marshal else None}

    # 4. note: latest note that has started and has not been forgotten
    for start, forgot, note_id, text in index.notes.get((org, staff), ()):
        if start <= t and (forgot is None or t < forgot):
            result["note"] = {"source": note_id, "text": text}
            break
    return result


# ---------- command line ----------

def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("folder", type=Path, help="folder containing questions.jsonl and the record files")
    cli.add_argument("--explain", nargs="+", metavar="QUESTION_ID",
                     help="print the reply, supporting records and rejected records instead of JSON Lines")
    cli.add_argument("--live", type=Path, metavar="EVENTS",
                     help="apply events one at a time and show what changes (simulation only)")
    cli.add_argument("--watch", nargs="*", default=[], metavar="QUESTION_ID",
                     help="with --live: questions whose reply is shown after every event")
    cli.add_argument("--ask", nargs=3, metavar=("LOGIN", "TIME", "QUESTION"),
                     help="answer a free-text question with Gemini, grounded in this rider's records (RAG)")
    cli.add_argument("--chat", action="store_true", help="interactive: ask Chief questions in your own words")
    args = cli.parse_args()
    if args.ask or args.chat:
        from chief import ask                             # loaded only on request; needs GEMINI_API_KEY for model wording
        if args.chat:
            ask.chat(args.folder)
        else:
            sys.stdout.write(ask.run_once(args.folder, *args.ask))
        return
    if args.live:
        from chief import live                            # loaded only on request
        sys.stdout.write(live.run(args.folder, args.live, args.watch))
        return
    if args.explain:
        from chief import explain                         # loaded only on request: normal runs stay lean
        sys.stdout.write(explain.run(args.folder, args.explain))
        return

    index = Index(args.folder)
    dumps = json.dumps
    write = sys.stdout.write
    for q in read_table(args.folder, "questions"):
        write(dumps(answer(index, q), allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
