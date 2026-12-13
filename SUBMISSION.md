# Team submission · Will Mira catch her bus?

**Team** Vipul Pawar (solo)   **Members** Vipul Pawar

## How to reproduce the result

- **Language, version, dependencies and setup command:**
  - Python 3.9 or later (measured on 3.12.1).
  - Standard library only, with no setup command and nothing to install. It works offline.
  - Run every command from the `Mira/` folder.
  - Only the optional free-text chat needs a Gemini key: `cp .env.example .env`, then put the key in `.env`. That file is git-ignored and never committed.
- **One command that accepts a directory containing `questions.jsonl` and writes JSON Lines:** `python3 mira.py FOLDER > answers.jsonl`

  ```sh
  python3 mira.py data/1000/shuttle  > pilot.jsonl   && python3 check.py shuttle 1000  pilot.jsonl
  python3 mira.py data/10000/shuttle > rollout.jsonl && python3 check.py shuttle 10000 rollout.jsonl
  ```

  - Nothing is hard-coded to these IDs. Shuffled input and input with duplicated rows give byte-identical output (tested).
  - `--explain QID...` shows the evidence behind an answer, and `--live EVENTS.jsonl --watch QID...` replays updates and duplicates.
  - `--ask LOGIN TIME "question"` and `--chat` let a rider ask anything in their own words.
  - `sh demo.sh` runs the whole demo, and `python3 -m unittest discover tests` runs the 97 tests. All 97 pass offline with no API calls, and the saved run is in `results/test-results.txt`.
- **Any external model, service or cost, if used:**
  - **Scored outputs, `--explain`, `--live` and the demo:** no model and no network, at zero cost.
  - **Optional `--ask` / `--chat`:** Gemini (`gemini-flash-lite-latest`, key from `.env`), one call per question, about 600–950 tokens.
    - Our rules engine first retrieves this rider's own records at that minute, and Gemini only words the answer from them (RAG). Other organisations, future records and forgotten notes never enter the model input.
    - If Gemini names a gate the rules did not confirm, its answer is discarded and the rule-based reply is used.
    - With no key or no network, the rule-based reply is used.
  - Every action is simulated, and nothing is sent.
- **Included outputs for both sizes and the checker results:**
  - `pilot.jsonl`: `Correct groups 4452/4452 | 20.00/20`, PASS.
  - `rollout.jsonl`: `Correct groups 44500/44500 | 20.00/20`, PASS.
  - The four page-two practice exercises are also solved, and all nine practice checker runs pass. Their outputs are in `practice/output/`, with the decision log in `docs/PRACTICE.md`.

## One decision in plain English

**What did the person ask?** Mira Sen, logged in as `mira.sen@tamarind.example`, was standing at Gate 4 and asked: "I'm at Gate 4. Where should I go?"

**Our answer, with the question ID and time:**

| Question ID | Time | Reply | Proposed next step (simulated, never sent) |
| --- | --- | --- | --- |
| `xea9e1cec7cb9` | 8:52 | "We're still checking your gate. Please ask the transport desk." | Hold, and ask the R017 boarding staff to confirm. |
| `x038050d17e3f` | 8:53 | "Walk to Gate 7. Your bus R017 leaves at 9:10 am." | Draft that message to her login. |

At 8:52 the new approved sheet already says Gate 7, but no boarding staff confirmation is valid yet. One source is not enough, so we do not guess. At 8:53 the staff confirmation arrives and both agree.

**Supporting record IDs:**

| Record | What it shows |
| --- | --- |
| `xbe4f3cfa73f6` | This login is Mira Sen, U00803, at that minute. Six other active people have the same name. |
| `x8856150b7694` | Her latest valid boarding pass, from `tickets@tamarind.example`, received at 8:40, for trip `trip26344870def3`. |
| `xbc3fdffec541` | The approved transport sheet, revision 5, posted 8:52: R017 at Gate 7. |
| `x05a9ea6c97a7` | The boarding staff confirmation, revision 5, posted 8:53: Gate 7. |

**One record we rejected, and why:** the pass email `x8856150b7694` mentions **Gate 4**. That was true when it was sent, but an email cannot authorise a gate: only the approved sheet and the boarding staff check together can. Trusting it would keep Mira at the wrong gate.

We also rejected:
- `xea79c7ace5b1`, "Gate 3", because it came from `dispatch-chat@works.example`, not the ticket sender;
- `xc8949dabd746`, because it was sent to an address that was not hers at the time;
- `x818322a79ee7`, the older sheet, revision 4.

**What changes when we replay a duplicate or receive an update** (`python3 mira.py data/1000/shuttle --live demo/live-events-1000.jsonl --watch xadddaea77f48`):
1. **Update:** a staff check for Gate 4 at 08:59 re-answers only the 54 questions about that trip. 47 answers change: after 08:59 the gate is unconfirmed, so riders are sent to the desk.
2. **Duplicate:** the same event again re-answers nothing and changes nothing.
3. **Correction:** the same record ID with Gate 7 replaces the earlier version, and the answers return to Gate 7.

At the end, the program checks that the step-by-step answers equal a full recomputation.

**Private material kept out:**
- Mira asked to forget her note at 8:54. From 8:54 it never appears in an answer, reply or explanation.
- The other organisation's records are never shown, including their U00803 and their "Gate 11" pass.
- Records from after the question time, and other people's addresses, are never shown.
- A scan of 2,615 explanations found no leaks.

## Performance

**Machine and method:**
- **Machine:** Apple M1, 8 GB RAM, macOS (Darwin 27.2.0), Python 3.12.1.
- **Same setup for all four runs:** the same machine, inputs and questions.
- **Baseline:** `benchmark/baseline.py` applies exactly the same rules with no index, scanning every record for every question. Its output is byte-identical to the entry's at both sizes.
- **Total seconds:** the full run, including input loading and output, timed as a separate process.
- **Peak memory:** the process's maximum resident set size, from `os.wait4` (`ru_maxrss`).
- **Repeats:** entry rows are the median of 3 runs; the slow baseline is run once at each size.
- **Time after one update:** one new boarding-staff row for R017 is applied, and only the questions it affects are re-answered.
- **Not measured:** everything in the table was measured, and nothing is estimated. The first update in a process also builds a record-ID map once (23 ms at 1,000, 291 ms at 10,000), which is shown separately in `results/benchmarks.md`. The table produced by `python3 benchmark/bench.py` is in that file too.

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Baseline | 6.58 | 35 | 0.281 s | 20.00/20 |
| 1,000 | Entry | 0.08 | 33 | 0.5 ms | 20.00/20 |
| 10,000 | Baseline | 609.33 | 204 | 3.374 s | 20.00/20 |
| 10,000 | Entry | 0.49 | 89 | 5.3 ms | 20.00/20 |

**Which records did we have to read again after a change?**
- **The first update in a process** reads the input files once more to map record IDs, so that a correction can find the version it replaces. A normal run never pays this cost.
- **After that, only the changed record's group is read again:**

  | Changed record | Group read again |
  | --- | --- |
  | Sheet or staff row | That trip and day's rows |
  | Address | That address's passes |
  | Note | That person's notes |
  | Staff | That person's addresses |

- **Only the affected questions are answered again:** 54 of 1,113 at 1,000 people, and 60 of 11,125 at 10,000.
- **A duplicate** reads nothing and changes nothing.

**What still fails or needs human judgement?**
- **Shared addresses** held by two people at once: we cannot tell who is asking, so we answer nothing and send them to the desk.
- **Sheet and staff disagree, or one is missing:** we hold and never pick a side. A person must decide the gate.
- **A correction that reuses a record ID** is treated as replacing the old version. Whether both should count is a policy decision.
- **Identity** rests only on the login and the address book. A real deployment needs proper sign-in.
- **Ties absent from this data** (equal pass numbers or revisions) follow the documented rule: later sent time, then later posted time. They are unit-tested on synthetic data only.

## System design

```
 input folder (.jsonl)
        │
        ▼
 1. READ ONCE ───── json.loads on large chunks (one call per ~800 KB, not per line); times → epoch numbers, cached
        │
        ▼
 2. DRAWERS ─────── dict: tuple key → list of tuple records, sorted best first; junk dropped while reading
        │
        ▼
 3. RULES ENGINE ── per question, at its exact minute: identity → passage → decision → note
        │
   ┌────────────────┬─────────────────────┬──────────────────────┬──────────────────────────┐
   ▼                ▼                     ▼                      ▼
 answers           --explain             --live                 --ask / --chat (optional)
 pilot/rollout     reply, evidence,      one drawer changes,    rules retrieve the rider's facts,
 → checker 20/20   rejected records,     only affected          Gemini words the answer (RAG),
 (no model, $0)    simulated next step   questions re-answered, safety check on gates
                   (no model)            duplicates skipped     (about 600–950 tokens per question)
```

**1. Reading.**
- `read_table` decodes many lines with one `json.loads` call: about 40 calls for 127,000 records.
- Record IDs already seen are skipped.
- Every timestamp, at `+05:30` or `+00:00`, becomes one epoch number. Each distinct string is converted once and cached.

**2. Drawers: dictionaries with tuple keys and tuple records.**

| Drawer | Key | Value (tuples, best first) |
| --- | --- | --- |
| `active` | set of `(org, staff)` | — |
| `aliases` | `(org, email)` | `(start, end, staff, alias id)` |
| `passes` | `(org, staff, day)` | `(pass no, sent, received, mail id, alias id, trip)`, highest pass first |
| `dispatch` | `(org, trip, day)` | `{"sheet": [...], "marshal": [...]}` of `(revision, at, access_ends, id, gate, route)`, newest first |
| `notes` | `(org, owner)` | `(start, forgot, note id, text)`, latest first |

- **Dictionaries** give direct lookup instead of a scan.
- **Tuple keys** keep organisations and days apart by construction, so ZZ data can never mix in.
- **Sorted lists** let each lookup take the first record valid at that minute.
- **Tuples** keep memory low.

Rejected while loading, so a question never sees them:
- mail not from `tickets@tamarind.example`, or whose first line is not exactly a pass, which covers forwards and lookalike senders;
- sheets that are not approved, and marshal checks that are not confirmed.

Each pass is filed under the owner of the address at its **sent** time.

**3. Rules engine** (`answer` in `mira.py`). Validity is `start ≤ t < end`.

| Step | Rule | If it fails |
| --- | --- | --- |
| Identity | Exactly one active owner of the login in this organisation | All four groups are null |
| Passage | Best pass sent and received by `t` | Passage, decision and note are null; a Cancel keeps the passage with a null trip |
| Decision | Best visible approved sheet and best confirmed marshal, chosen independently; the gate only if both agree | A null gate means "ask the transport desk" |
| Note | Latest note started and not forgotten | — |

**4. Explain** (`chief/explain.py`). Gives the rider's reply, the records used, the records rejected with reasons, and a simulated next step: a drafted message, or a hold naming who must act. It reads only the asker's own organisation and addresses.

**5. Live updates** (`Index.add` + `chief/live.py`).
- **Lazy maps:** the first update builds a record-ID map (a normal run never pays for it).
- **Duplicates:** an identical record is skipped.
- **Corrections:** a record with the same ID replaces the old version.
- **New records:** only that record's drawer is changed, and only the questions touching that rider or trip are re-answered (about 0.5–5 ms).
- **Check:** every live run ends by comparing against a full recomputation.

**6. Optional Gemini chat** (`chief/ask.py`, RAG).
1. **Retrieve:** the rules engine retrieves this rider's facts at that minute. They are already privacy-filtered.
2. **Generate:** Gemini (`gemini-flash-lite-latest`, temperature 0) answers the free-text question from those facts only.
3. **Safety check:** an answer that sends the rider to an unconfirmed gate is replaced by the rule-based reply.
4. **Fallback:** with no key or no network, the rule-based reply is used.

The key is read from the git-ignored `.env`.

**7. Practice** (`practice/solve.py`). The same pattern: build once, then look up.

| Track | Index | Answer |
| --- | --- | --- |
| People | `(org, route, normalised name)` → active members | 1 match gives match, 2 or more give ask, 0 gives none; deactivation removes a person from their own buckets only |
| Memory | Shared and owned facts by route | Plan at `as_of`; forget and revoke applied at request time |
| Context | `(org, route, day)` → readable blocks | Print only if the docs and the board agree; guides added cheapest first, one per topic, within budget |
| Rush | Jobs in priority tiers (deques) | Simulation that tries the proven upper bound first: 4,793 full at 24 workers, 3,530 at 20 |

**8. Scaling path.** The drawers map onto Redis sorted sets keyed the same way, record changes arrive through an event stream (with deduplication by record ID), and `answer` is served behind an API. The rules and the tests stay the same.
