"""Ask Chief anything in your own words: retrieval from our rules engine, wording from Gemini (RAG).

  python3 mira.py FOLDER --ask LOGIN TIME "question"       one question, e.g. --ask mira.sen@tamarind.example 08:53 "Should I move?"
  python3 mira.py FOLDER --chat                            interactive: type login, time and questions

How it stays correct, private and cheap:
  1. Retrieve: the rules engine (mira.py + explain.py) finds this rider's own records at that minute: identity, pass,
     gate decision, note and rejected records. Other organisations, future records and forgotten notes are never in it.
  2. Generate: Gemini answers the question using ONLY those facts (temperature 0, short answer, one call).
  3. Check: if the model names a gate other than the confirmed one, or sends the rider to a gate when none is
     confirmed, its answer is discarded and the rule-based reply is used.
  4. Fallback: with no GEMINI_API_KEY or no network, the rule-based reply is returned. Nothing is ever sent to riders.

The key is read from Mira/.env (GEMINI_API_KEY=...) or the shell environment; GEMINI_MODEL picks the model.
"""
import json
import os
import re
import urllib.error
import urllib.request

from pathlib import Path

from chief import explain
import mira


def load_env(path=Path(__file__).resolve().parent.parent / ".env"):
    """Read KEY=VALUE lines from Mira/.env (standard library only). A variable already set in the shell wins."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and name and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("'\""))


load_env()
MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
GATE_WORDS = re.compile(r"\b(?:go|walk|move|head|board|stay|wait)\b[^.]*?\bgate\s*(\d+)", re.I)

RULES = """You are Chief, the shuttle assistant at Tamarind Works. Answer the rider's question in 1-3 short sentences.
Use ONLY the FACTS below. They are already checked and are the only truth. Never invent gates, times, routes or names.
Only the approved transport sheet together with the boarding staff check can decide a gate.
If the facts say the gate is not confirmed, tell the rider to ask the transport desk and do not suggest any gate.
If the facts show no saved note, say the rider has no saved note.
If the question is about someone else or is not in the facts, say you can only answer about the rider's own bus, pass,
gate and note.
Never mention other people, other companies or anything not in the FACTS. Do not mention record IDs unless asked."""


class Chief:
    def __init__(self, folder):
        self.folder = folder
        self.index = mira.Index(folder)
        self.records = {}
        self.cache = {}
        self.calls = 0
        self.tokens = 0

    # ----- 1. retrieve -----
    def retrieve(self, login, at, text, org="TW"):
        q = {"id": "ask", "org": org, "login": login, "at": at_time(at), "text": text}
        if org not in self.records:
            self.records[org] = explain.Records(self.folder, org)
        result, reply, evidence, rejected = explain.explain(self.index, self.records[org], q)
        facts = ["Question time: %s" % explain.clock(q["at"]),
                 "Rule-based reply: " + " ".join(reply)] + \
                ["Evidence: " + line for line in evidence] + ["Rejected: " + line for line in rejected]
        return q, result, " ".join(reply), "\n".join(facts)

    # ----- 2. generate (+ 3. check, 4. fallback) -----
    def ask(self, login, at, text, org="TW"):
        q, result, reply, facts = self.retrieve(login, at, text, org)
        decision = result["decision"]
        gate = decision["gate"] if decision else None
        key = (login.lower(), q["at"], text.strip().lower(), org)
        if key in self.cache:
            return self.cache[key]
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            answer = (reply, "rules only (no GEMINI_API_KEY set)")
        else:
            try:
                said = self.generate(api_key, facts, text)
                answer = (said, "Gemini " + MODEL) if safe(said, gate) else \
                    (reply, "Gemini answer rejected by the safety check; rule-based reply used")
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as error:
                answer = (reply, "rules only (Gemini unavailable: %s)" % type(error).__name__)
        self.cache[key] = answer + (facts,)
        return self.cache[key]

    def generate(self, api_key, facts, text):
        body = {"systemInstruction": {"parts": [{"text": RULES}]},
                "contents": [{"role": "user", "parts": [{"text": "FACTS:\n%s\n\nRIDER ASKS: %s" % (facts, text)}]}],
                "generationConfig": {"temperature": 0, "maxOutputTokens": 160}}
        req = urllib.request.Request(URL % MODEL, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
        with urllib.request.urlopen(req, timeout=30) as response:
            data = json.load(response)
        self.calls += 1
        self.tokens += data.get("usageMetadata", {}).get("totalTokenCount", 0)
        return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()


def at_time(value):
    """'08:53' -> '2026-12-14T08:53+05:30'; full ISO timestamps pass through."""
    return "2026-12-14T%s+05:30" % value if re.fullmatch(r"\d{2}:\d{2}", value) else value


def safe(said, gate):
    """The model may explain, but it may never send the rider to a gate the rules did not confirm."""
    if not said:
        return False
    named = {int(g) for g in GATE_WORDS.findall(said)}     # gates the answer tells the rider to go to or stay at
    return not named if gate is None else named <= {gate}


def show(chief, login, at, text, org="TW"):
    said, source, _ = chief.ask(login, at, text, org)
    return "\n".join(["Q (%s at %s): %s" % (login, at, text), "Chief: " + said, "  [source: %s]" % source])


def run_once(folder, login, at, text):
    chief = Chief(folder)
    out = show(chief, login, at, text)
    return out + "\n  [Gemini calls: %d, tokens: %d]\n" % (chief.calls, chief.tokens)


def chat(folder):
    chief = Chief(folder)
    print("Chief is ready. Everything is simulated: nothing is sent. Empty question to change rider, Ctrl+D to quit.")
    try:
        while True:
            login = input("\nYour login (e.g. mira.sen@tamarind.example): ").strip()
            at = input("Time (HH:MM, e.g. 08:53): ").strip()
            while True:
                text = input("Question: ").strip()
                if not text:
                    break
                print(show(chief, login, at, text))
    except (EOFError, KeyboardInterrupt):
        print("\n[Gemini calls: %d, tokens: %d]" % (chief.calls, chief.tokens))
