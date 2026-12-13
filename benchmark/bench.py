"""Benchmark: baseline vs entry, same machine, same inputs. Writes results/benchmarks.md.

Usage (from Mira/):  python3 benchmark/bench.py            # everything (the 10,000 shuttle baseline takes ~11 min)
                     python3 benchmark/bench.py --quick    # skip the slow 10,000 shuttle baseline

How each number is measured
  total seconds   wall time of a fresh process, including reading input and writing all output
  peak memory     the process's maximum resident set size, from the operating system (os.wait4)
  after update    in-process: apply one changed record, find the affected questions, re-answer them
  p95 lookup      practice 01-03: time each request after loading, five passes, value at
                  position ceil(0.95 x samples) after sorting (as the practice README defines it)
"""
import argparse
import importlib.util
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent       # Mira/
BENCH = Path(__file__).resolve().parent             # Mira/benchmark/
PRACTICE = ROOT / "practice"
sys.path.insert(0, str(ROOT))          # Mira/: provides "mira"
sys.path.insert(0, str(BENCH))         # benchmark/ first: "baseline" means benchmark/baseline.py
sys.path.append(str(PRACTICE))         # practice/ last: provides "solve"
import baseline as shuttle_baseline  # noqa: E402  (benchmark/baseline.py)
import mira  # noqa: E402
import solve  # noqa: E402

# practice/baseline.py has the same file name as benchmark/baseline.py, so load it under its own name
_spec = importlib.util.spec_from_file_location("baseline_practice", PRACTICE / "baseline.py")
assert _spec is not None and _spec.loader is not None, "practice/baseline.py not found"
baseline_practice = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(baseline_practice)


def machine():
    chip = platform.processor() or platform.machine()
    memory = ""
    if sys.platform == "darwin":
        try:
            chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                  text=True).stdout.strip() or chip
            memory = "%d GB RAM" % (int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                                       text=True).stdout) // 2 ** 30)
        except (OSError, ValueError):
            pass
    return "%s, %s, %s %s, Python %s" % (chip, memory, platform.system(), platform.release(),
                                         platform.python_version())


def run(command, cwd=ROOT, keep=None):
    """Run a fresh process with output to a file (kept at `keep` if given). Returns (seconds, peak MiB, exit code)."""
    with (open(keep, "wb") if keep else tempfile.TemporaryFile()) as sink:
        start = time.perf_counter()
        proc = subprocess.Popen(command, cwd=cwd, stdout=sink, stderr=subprocess.DEVNULL)
        _, status, usage = os.wait4(proc.pid, 0)
        seconds = time.perf_counter() - start
    peak = usage.ru_maxrss / (2 ** 20 if sys.platform == "darwin" else 2 ** 10)   # bytes on macOS, KiB on Linux
    return seconds, peak, os.waitstatus_to_exitcode(status)


def timed(command, repeats, cwd=ROOT, keep=None):
    """Median seconds and median peak memory over several fresh runs; the last run's output is kept at `keep`."""
    runs = [run(command, cwd, keep if i == repeats - 1 else None) for i in range(repeats)]
    if any(code != 0 for _, _, code in runs):
        raise RuntimeError("command failed: %s" % " ".join(map(str, command)))
    return statistics.median(r[0] for r in runs), statistics.median(r[1] for r in runs)


# ---------- main challenge ----------

def checker_points(size, output):
    """Score an output file that a timed run already wrote (no extra run of the program)."""
    result = subprocess.run([sys.executable, "check.py", "shuttle", size, output], cwd=ROOT,
                            capture_output=True, text=True).stdout
    os.unlink(output)
    line = next((l for l in result.splitlines() if l.startswith("Correct groups")), "")
    return line.split("|")[-1].strip() or "?"


def mira_update(folder):
    """A new marshal confirmation for Mira's R017 trip at 08:59 that disagrees with the sheet."""
    trip = next(d for d in mira.read_table(folder, "dispatch")
                if d["route"] == "R017" and d["org"] == "TW" and d["day"] == "2026-12-14")
    return dict(trip, id="bench-update", kind="marshal", status="confirmed", revision=999, gate=4,
                at="2026-12-14T08:59+05:30", access_ends=None)


def update_cost(size):
    """Entry: apply the change in place and re-answer only affected questions.
    Baseline: no index, so each affected question is answered again by scanning everything."""
    folder = ROOT / "data" / size / "shuttle"
    questions = list(mira.read_table(folder, "questions"))
    index = mira.Index(folder)
    previous = {q["id"]: mira.answer(index, q) for q in questions}
    row = mira_update(folder)

    def apply(ix, record):
        start = time.perf_counter()
        touched = ix.add("dispatch", record)
        redo = mira.affected(ix, questions, previous, touched)
        fresh = {q["id"]: mira.answer(ix, q) for q in redo}
        return time.perf_counter() - start, redo, fresh

    first, redo, fresh = apply(index, row)                         # includes the one-time id map
    later = min(apply(index, dict(row, id="bench-update-%d" % i, revision=1000 + i))[0] for i in range(5))
    duplicate = time.perf_counter()
    unchanged = index.add("dispatch", dict(row, id="bench-update", revision=999))   # replay of the first update
    duplicate = time.perf_counter() - duplicate

    db = shuttle_baseline.load(folder)
    db["dispatch"].append(dict(row, _a=shuttle_baseline.T(row["at"]), _e=None))
    start = time.perf_counter()
    base = {q["id"]: shuttle_baseline.answer(db, q) for q in redo}
    base_seconds = time.perf_counter() - start
    assert base == fresh, "baseline and entry disagree after the update"
    changed = sum(previous[k] != v for k, v in fresh.items())
    return {"first": first, "later": later, "duplicate": duplicate, "duplicate_changed": len(unchanged),
            "baseline": base_seconds, "redo": len(redo), "changed": changed, "total": len(questions)}


def bench_shuttle(quick, repeats):
    lines = ["## Main challenge: Will Mira catch her bus?", "",
             "| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |",
             "| ---: | --- | ---: | ---: | ---: | ---: |"]
    notes = []
    for size in ("1000", "10000"):
        folder = "data/%s/shuttle" % size
        upd = update_cost(size)
        for name, script in (("Baseline", "benchmark/baseline.py"), ("Entry", "mira.py")):
            command = [sys.executable, script, folder]
            if name == "Baseline" and quick and size == "10000":
                lines.append("| %s | Baseline | not measured (--quick) | not measured | %.3f s | not measured |"
                             % (format(int(size), ","), upd["baseline"]))
                continue
            output = tempfile.mkstemp(suffix=".jsonl")
            os.close(output[0])
            seconds, peak = timed(command, 1 if name == "Baseline" else repeats, keep=output[1])
            after = "%.3f s" % upd["baseline"] if name == "Baseline" else \
                "%.1f ms (first: %.0f ms)" % (upd["later"] * 1000, upd["first"] * 1000)
            lines.append("| %s | %s | %.2f | %.0f | %s | %s |" % (format(int(size), ","), name, seconds, peak, after,
                                                                  checker_points(size, output[1])))
        notes.append("- %s people: one new marshal row for R017 changes %d of %d answers. The entry re-answers "
                     "only %d affected questions; replaying the same row changes %d answers (%.2f ms)."
                     % (format(int(size), ","), upd["changed"], upd["total"], upd["redo"],
                        upd["duplicate_changed"], upd["duplicate"] * 1000))
    return lines + [""] + notes + [
        "- Entry update cost: the first update builds a record-id map once by re-reading the input files, "
        "so normal runs pay nothing for it; every later update touches only the changed trip.",
        "- Baseline update cost: it keeps no index, so each affected question is answered again by scanning "
        "every record list.", ""]


# ---------- practice ----------

def p95_lookup(build, answer, folder, queries):
    index = build(folder)
    samples = []
    for _ in range(5):
        for q in queries:
            start = time.perf_counter_ns()
            answer(index, q)
            samples.append(time.perf_counter_ns() - start)
    samples.sort()
    return samples[math.ceil(0.95 * len(samples)) - 1] / 1000.0    # microseconds


def bench_practice(repeats):
    lines = ["## Practice 01-03", "",
             "| Track | People | Approach | Load or index ms | Total seconds | Peak memory MiB | Warm p95 lookup µs |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: |"]
    for track in ("people", "memory", "context"):
        for size in ("1000", "10000"):
            folder = PRACTICE / "data" / size
            queries = list(solve.rows(folder, solve.TRACKS[track][2]))
            for name, module, script in (("Baseline", baseline_practice, "baseline.py"), ("Entry", solve, "solve.py")):
                build, answer, _ = module.TRACKS[track]
                start = time.perf_counter()
                build(folder)
                load_ms = (time.perf_counter() - start) * 1000
                seconds, peak = timed([sys.executable, script, track, "data/" + size], repeats, cwd=PRACTICE)
                lines.append("| %s | %s | %s | %.1f | %.2f | %.0f | %.1f |" % (
                    track, format(int(size), ","), name, load_ms, seconds, peak,
                    p95_lookup(build, answer, folder, queries)))
    lines += ["", "## Practice 04 rush", "",
              "| People | Workers | Approach | Full briefs | Simulated p95 ms | Last finish ms | Real seconds | "
              "Peak memory MiB |", "| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |"]
    for size, workers in (("1000", 24), ("10000", 24), ("10000", 20)):
        folder = PRACTICE / "data" / size
        for name, module, script in (("Baseline", baseline_practice, "baseline.py"), ("Entry", solve, "solve.py")):
            try:
                attempts = module.rush(folder, workers)
            except SystemExit:
                lines.append("| %s | %d | %s | misses a deadline | - | - | - | - |"
                             % (format(int(size), ","), workers, name))
                continue
            full = sum(1 for a in _successes(attempts) if a["mode"] == "full")
            ends = sorted(a["start_ms"] + (1200 if a["mode"] == "full" else 250) for a in _successes(attempts))
            seconds, peak = timed([sys.executable, script, "rush", "data/" + size, "--workers", str(workers)],
                                  repeats, cwd=PRACTICE)
            lines.append("| %s | %d | %s | %d (%.1f%%) | %d | %d | %.2f | %.0f |" % (
                format(int(size), ","), workers, name, full, 100.0 * full / len(ends),
                ends[math.ceil(0.95 * len(ends)) - 1], ends[-1], seconds, peak))
    return lines + [""]


def _successes(attempts):
    """The last attempt per user is the successful one (a failed first attempt always comes earlier)."""
    last = {}
    for a in attempts:
        if a["user"] not in last or a["start_ms"] > last[a["user"]]["start_ms"]:
            last[a["user"]] = a
    return list(last.values())


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--quick", action="store_true", help="skip the slow 10,000-person shuttle baseline")
    cli.add_argument("--repeats", type=int, default=3, help="fresh runs per entry measurement (median)")
    args = cli.parse_args()
    report = ["# Benchmarks", "", "Machine: " + machine(), "",
              "Same machine, same inputs and same questions for every row. Entry rows are the median of %d fresh "
              "runs; the slow shuttle baseline is run once." % args.repeats, ""]
    report += bench_shuttle(args.quick, args.repeats)
    report += bench_practice(args.repeats)
    text = "\n".join(report) + "\n"
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "benchmarks.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
