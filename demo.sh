#!/bin/sh
# Three-minute terminal demo for the Mira track. Everything is simulated: nothing is sent or written to the inputs.
# Run from Mira/:   sh demo.sh            (straight through)
#                   PAUSE=1 sh demo.sh    (press Enter between sections)
set -e
cd "$(dirname "$0")"

section() {
    printf '\n\033[1m==== %s ====\033[0m\n' "$1"
    if [ "${PAUSE:-0}" = "1" ]; then printf '(press Enter) '; read -r _; fi
}

section "1. Correct answers at both sizes (official checker)"
python3 mira.py data/1000/shuttle > pilot.jsonl
python3 check.py shuttle 1000 pilot.jsonl
python3 mira.py data/10000/shuttle > rollout.jsonl
python3 check.py shuttle 10000 rollout.jsonl

section "2. Mira at 8:52 vs 8:53: the new sheet arrives, then boarding staff confirm it"
python3 mira.py data/1000/shuttle --explain xea9e1cec7cb9 x038050d17e3f | grep -v '^Answer row'

section "3. 9:00 at Gate 4: same question, Mira walks, Robin stays (10,000-person company)"
python3 mira.py data/10000/shuttle --explain x79d029af5305 x85af90aa8608 | sed -n '/^Question/,/^Why/{/^Why/d;p;}'

section "4. Mira asked to forget her note at 8:54: it is gone everywhere"
python3 mira.py data/1000/shuttle --explain x6198492962a7 | sed -n '/^Reply/,/^Why/{/^Why/d;p;}'

section "5. Live changes: a new record, the same event twice, a correction, a new note"
python3 mira.py data/1000/shuttle --live demo/live-events-1000.jsonl --watch xadddaea77f48

section "6. Practice 01: Which Priya Rao?"
(cd practice && python3 solve.py people data/1000 --show qcd2edbbb2871 && echo && \
 python3 solve.py people data/1000 --show q03bf792a3d31)

section "7. Practice 02: at 8:58 Mira asks what the plan said at 8:43"
(cd practice && python3 solve.py memory data/1000 --show q27f2c7a9660a)

section "8. Practice 03: can Dev print the sign? (evidence packet within budget)"
(cd practice && python3 solve.py context data/1000 --show q3cab0b320ca3)

section "9. Practice 04: the 9:00 rush, 24 workers and the live change to 20"
(cd practice && \
 python3 solve.py rush data/10000 > /tmp/mira-rush-24.jsonl && python3 check.py rush 10000 /tmp/mira-rush-24.jsonl && \
 python3 solve.py rush data/10000 --workers 20 > /tmp/mira-rush-20.jsonl && \
 python3 check.py rush 10000 /tmp/mira-rush-20.jsonl --workers 20 && \
 python3 solve.py rush data/10000 --workers 20 --show U03214 && rm -f /tmp/mira-rush-24.jsonl /tmp/mira-rush-20.jsonl)

section "10. Measured performance (results/benchmarks.md, from: python3 benchmark/bench.py)"
if [ -f results/benchmarks.md ]; then sed -n '/^## Main/,/^## Practice 01/p' results/benchmarks.md | sed '$d'
else echo "Run: python3 benchmark/bench.py"; fi

section "11. Tests"
python3 -m unittest discover tests 2>&1 | tail -3

section "Trade-off and next step"
echo "Trade-off: we index everything once at load (about 0.5 s and about 90 MiB for 10,000 people) so each"
echo "question is a short lookup and an update re-answers only the affected questions. The baseline"
echo "needs no setup but rescans every record for every question: about 10 minutes (609 s) at 10,000 people."
echo "If the inputs doubled overnight: load time and memory grow linearly (about 1 s, under 200 MiB);"
echo "per-question time stays flat because every lookup is keyed by person or trip."
