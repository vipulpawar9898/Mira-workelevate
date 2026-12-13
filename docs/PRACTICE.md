# Practice exercises: decision log

All four page-two exercises are solved, at both company sizes, by one command.

```sh
cd practice
python3 solve.py people  data/1000  > people.jsonl   && python3 check.py people  1000  people.jsonl
python3 solve.py memory  data/10000 > memory.jsonl   && python3 check.py memory  10000 memory.jsonl
python3 solve.py context data/1000  > context.jsonl  && python3 check.py context 1000  context.jsonl
python3 solve.py rush    data/10000 > rush.jsonl     && python3 check.py rush    10000 rush.jsonl
python3 solve.py rush    data/10000 --workers 20 > rush20.jsonl && python3 check.py rush 10000 rush20.jsonl --workers 20
python3 solve.py people  data/1000 --show qcd2edbbb2871     # readable view of one answer (rush: a user id)
```

The command takes any folder with the same file names: `python3 solve.py TRACK FOLDER`. It runs on Python 3.9 or later with the standard library only, offline, with no model and no cost. Saved outputs are in `practice/output/`.

## Checker results

| Track | 1,000 | 10,000 |
| --- | --- | --- |
| 01 people | 100 of 100 correct, PASS | 1000 of 1000 correct, PASS |
| 02 memory | 1080 of 1080 correct, PASS | 10800 of 10800 correct, PASS |
| 03 context | 20 of 20 correct, PASS (16 guide topics, 541.6 units per query) | 200 of 200 correct, PASS (135 guide topics, 520.5 units per query) |
| 04 rush, 24 workers | 980 full (100%), 0 late, PASS | 4,793 full (48.9%), 0 late, PASS |
| 04 rush, 20 workers (live change) | — | 3,530 full (36.0%), 0 late, PASS |

## Test results

Run `python3 -m unittest discover tests` from `Mira/`: 97 tests, all OK, offline with no API calls. The saved run is `results/test-results.txt`.

The 24 practice tests in `tests/test_practice.py` cover:

| Track | What the tests cover |
| --- | --- |
| people | exact names, partial names, `me`, inactive, invitations, orphans, the other organisation, deactivation after a preview |
| memory | forget and revoke at the exact minute, an `as_of` time in the past, private notes, future facts |
| context | drafts and unreadable blocks cannot authorise, hold on disagreement, budget and one guide per topic |
| rush | no overlap, back-off of at least 2 s, deadlines, impossible schedules reported, the proven maximum reached |
| all | the official checker passes for every part and size |

## Decisions

**01 people (Which Priya Rao?)**
- Eligible people are the active members (`state=member`, `active=true`) of the query's organisation and route, with the role if one is given.
- Invitations, orphans, deactivated accounts and the other operator never qualify. Orphans can have no name at all, which is handled without error.
- Names are trimmed, spaces are collapsed and case is ignored, then compared exactly. A partial name such as "Priya R." never selects anyone. `me` matches the caller inside the same eligible set.
- One match previews that person. Two or more ask one useful question that names only the distinguishing roles, for example "marshal or rider?". No excluded person is revealed.
- Index: `(org, route, normalised name) -> members`, so a lookup inspects only the people who could match (2 rows for "Priya Rao" on R017).
- **Deactivation after a preview** (a live change): the matched person is removed from the index in place, and the query is checked again before any handoff. In the demo, "PRIYA RAO, marshal" previews U00801. After U00801 is deactivated, the same query returns `none` and the handoff is cancelled. A repeated deactivation changes nothing. Only that person's buckets in that organisation are touched.

**02 memory (I asked you to forget)**
- Two clocks: the plan is shown as of `as_of` (or the request time), but forget and revoke are applied at the **request** time.
- So at 08:58 Mira's question about 08:43 shows Gate 4 and no note: the note was forgotten at 08:54 and never comes back, not even for the past.
- Shared facts (no owner) and each person's private facts are stored separately. A query reads only its route's shared facts plus the viewer's own, never anyone else's private note.
- Every answer is recomputed against forget and revoke times on every request. A cached answer can never outlive a forget.

**03 context (Can I print the sign?)**
- Only readable blocks for the exact organisation, route and day are considered.
- The highest approved docs revision and the highest confirmed board revision are chosen independently. Drafts, pending checks and forwarded mail cannot authorise a sign.
- Print only when both exist and agree. Otherwise hold with no gate, citing whichever eligible records exist.
- On print, approved guides for the printed gate are added: the cheapest guide of each topic, cheapest first, while the 800-unit budget allows. This maximises the number of distinct topics, since every topic is worth the same, so cheapest-first fits the most. Guides are never cited as authorisation.
- R017: docs rev 3 plus board rev 2 (Gate 7), with the "contact" and "walk" guides = 796 of 800 units, the same packet as the README example.

**04 rush (The 9:00 rush)**
- A discrete simulation in integer milliseconds: 24 workers (or 20), with no overlap and no pre-emption. A failed first attempt takes 400 ms, and its retry waits at least 2,000 ms after it ends while the worker does other work.
- Priority: failed first attempts (so their back-off runs early), then everyone who opened the app (full brief, due by 120 s), then the extra full briefs, then basic briefs.
- **Upper bound**: spare worker time = workers × 300,000 ms − mandatory work, and each extra full brief costs 950 ms more than a basic one. With 24 workers that allows 4,793 full briefs, which we reach exactly. With 20 workers it allows 3,530, also reached.
- The 20-worker case is tight: the app-open briefs need 2,391,200 of the 2,400,000 ms available before 120 s. Running every failure first misses the deadline there, so the scheduler tries both orders and keeps the one that fits. The simple baseline policy misses a deadline with 20 workers.
- A hold job keeps a null gate, and a failed attempt delivers nothing and carries a null gate.

## Trade-off and scaling
- **Trade-off:** each exercise builds a small index once (about 20 to 30 ms at 10,000), so each request is a dictionary lookup. The baseline skips that and scans the whole file per request, which is 100 to 1,000 times slower per lookup at 10,000.
- **If the inputs doubled overnight:** load time and memory grow linearly, and per-request time stays flat. Rush still needs only one or two simulations, because it tries the proven maximum first.

## Measurements
See `results/benchmarks.md` (produced by `python3 benchmark/bench.py` from `Mira/`). It reports load or index time, total run time, peak memory and warm p95 lookup time (five passes, value at position ceil(0.95 × n)) for baseline and entry at both sizes. For rush it reports full share, simulated p95, last finish, real run time and memory.
