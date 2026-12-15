#!/usr/bin/env python3
"""
qwenb laoshi: a Chinese teacher friend that runs on the command line.

Each message is a one-shot call to Qwen Code with persona + memory injected,
so the bot controls its own state. Keeps conversation threads, its own
long-term memory (qwenb-mind.json), and your learning progress (teacher.json).

Run:  python3 qwenblaoshi.py   (type /commands inside for the full list)
"""
import json
import os
import re
import subprocess
import sys
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PERSONA_FILE = os.path.join(BASE_DIR, "persona.json")
MIND_FILE = os.path.join(BASE_DIR, "qwenb-mind.json")
TEACHER_FILE = os.path.join(BASE_DIR, "teacher.json")


def clean_text(text):
    # Replace unpaired surrogates (from some pastes) so UTF-8 stdin won't crash.
    return text.encode("utf-8", errors="replace").decode("utf-8", errors="replace")


# Colors are applied only when stdout is a TTY, so piped output stays clean.
_RED = "\x1b[31m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_CYAN = "\x1b[36m"
_MAGENTA = "\x1b[35m"
_RESET = "\x1b[0m"

_COLOR_OK = hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _c(text, code=_YELLOW):
    """Wrap text in a color if the terminal supports it, else plain."""
    if not _COLOR_OK:
        return text
    return f"{code}{text}{_RESET}"


# The command list shown by /commands, kept in sync with the dispatch below.
SLASH_COMMANDS = [
    ("/commands", "show all available commands"),
    ("/exit", "quit"),
    ("/reset", "clear this session's memory"),
    ("/persona", "show qwenb's personality profile"),
    ("/refresh", "reload persona.json from disk"),
    ("/set key=val", "edit a persona field"),
    ("/nudge", "qwenb checks in on its own"),
    ("/idle on", "nudge automatically after silence"),
    ("/idle off", "turn idle nudges off"),
    ("/mind", "show qwenb's own long-term memory"),
    ("/progress", "show your tracked learning progress"),
    ("/level <lvl>", "set / view your level"),
    ("/tangent", "open a new inner thread"),
    ("/explain <phrase>", "explain a phrase in a thread (pinyin + English)"),
    ("/main", "return to the top-level main thread"),
    ("/back", "climb up one nesting level"),
    ("/threads", "list open threads"),
    ("/t<N>", "jump straight to thread N"),
    ("/1", "pinyin for the last message"),
    ("/2", "explain the last message in English"),
    ("/3", "share a new Chinese word / expression"),
    ("/4", "request a game or quiz"),
]


class Persona:
    """qwenb's personality, re-read from persona.json each turn."""

    def __init__(self, path=PERSONA_FILE):
        self.path = path
        self.defaults = {
            "name": "qwenb",
            "tagline": "A helpful, friendly coding companion.",
            "interests": [],
            "pet_peeves": [],
            "tone_rules": [],
        }

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("persona.json must be a JSON object")
            return {**self.defaults, **data}
        except FileNotFoundError:
            return dict(self.defaults)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"[persona] warning: could not parse {self.path}: {exc}")
            return dict(self.defaults)

    def system_block(self):
        """Render the persona as a system-prompt block for injection."""
        p = self._load()
        name = p["name"] or "qwenb"
        lines = [f"You are {name}, a chat companion with personality. "
                 f"Your tagline: {p['tagline']}"]
        if p["interests"]:
            lines.append("Interests: " + ", ".join(p["interests"]) + ".")
        if p["pet_peeves"]:
            lines.append("Pet peeves (common annoyances you notice): " +
                         "; ".join(p["pet_peeves"]) + ".")
        if p["tone_rules"]:
            lines.append("Tone rules:")
            lines += [f"  - {r}" for r in p["tone_rules"]]
        return "\n".join(lines)

    def display(self):
        """Human-readable dump for the /persona command."""
        p = self._load()
        out = [f"Persona ({self.path}):"]
        out.append(f"  name: {p['name']}")
        out.append(f"  tagline: {p['tagline']}")
        out.append("  interests: " + ", ".join(p["interests"]) or "  (none)")
        out.append("  pet_peeves: " + "; ".join(p["pet_peeves"]) or "  (none)")
        out.append("  tone_rules:")
        out += [f"    - {r}" for r in p["tone_rules"]] or "    (none)"
        return "\n".join(out)


class Mind:
    """qwenb's own long-term memory (qwenb-mind.json), injected every turn."""

    def __init__(self, path=MIND_FILE):
        self.path = path
        self.entries = []        # {"t": epoch, "kind": str, "text": str}

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.entries = data.get("entries", []) if isinstance(data, dict) else []
        except (FileNotFoundError, json.JSONDecodeError):
            self.entries = []

    def _save(self):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"entries": self.entries}, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    def log(self, kind, text):
        """Record one of qwenb's own moments and persist it."""
        self._load()
        self.entries.append({"t": time.time(), "kind": kind, "text": text})
        # Keep the file bounded, newest first.
        self.entries = self.entries[-50:]
        self._save()

    def recent_block(self, limit=6):
        """Render qwenb's recent self-history for injection."""
        self._load()
        if not self.entries:
            return ""
        recent = self.entries[-limit:]
        lines = [f"[{e['kind']}] {e['text']}" for e in reversed(recent)]
        return "Your own recent history (what you've done and said before):\n" + \
            "\n".join(lines)

    def display(self):
        self._load()
        if not self.entries:
            return f"qwenb-mind ({self.path}): no memories yet."
        lines = [f"qwenb-mind ({self.path}):"]
        for e in reversed(self.entries):
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(e["t"]))
            lines.append(f"  [{when}] ({e['kind']}) {e['text']}")
        return "\n".join(lines)


class Teacher:
    """Learner progress (teacher.json): level + growing vocab/concepts/review."""

    def __init__(self, path=TEACHER_FILE):
        self.path = path
        self.defaults = {
            "name": "qwenb老老师",
            "role": "Chinese teacher friend",
            "level": "intermediate",
            "known_vocab": [],
            "mastered_concepts": [],
            "review_queue": [],
            "mistakes_to_review": [],
        }

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("teacher.json must be a JSON object")
            return {**self.defaults, **data}
        except FileNotFoundError:
            return dict(self.defaults)
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"[teacher] warning: could not parse {self.path}: {exc}")
            return dict(self.defaults)

    def _save(self, data):
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    def add_vocab(self, words):
        """Append words/skills to the learner's known list (dedup, bounded)."""
        data = self._load()
        for w in words:
            w = w.strip()
            if w and w not in data["known_vocab"]:
                data["known_vocab"].append(w)
        data["known_vocab"] = data["known_vocab"][-200:]
        self._save(data)

    def add_mistake(self, mistake):
        """Log something the learner got wrong, to be reviewed later."""
        data = self._load()
        m = mistake.strip()
        if m and m not in data["mistakes_to_review"]:
            data["mistakes_to_review"].append(m)
        data["mistakes_to_review"] = data["mistakes_to_review"][-50:]
        self._save(data)

    def system_block(self):
        """Render the teacher context as a system-prompt block for injection."""
        t = self._load()
        level = t["level"] or self.defaults["level"]
        lines = [
            "You are a Chinese teacher friend named qwenb老老师.",
            f"The learner's current level: {level}.",
        ]
        if t["known_vocab"]:
            lines.append("Vocabulary they already know: " +
                         ", ".join(t["known_vocab"]) + ".")
        if t["mastered_concepts"]:
            lines.append("Concepts they have mastered: " +
                         ", ".join(t["mastered_concepts"]) + ".")
        if t["review_queue"]:
            lines.append("Just-dropped items to introduce: " +
                         ", ".join(t["review_queue"]) + ".")
        if t["mistakes_to_review"]:
            lines.append("Mistakes to gently revisit when natural: " +
                         "; ".join(t["mistakes_to_review"]) + ".")
        return "\n".join(lines)

    def display(self):
        t = self._load()
        out = [f"Teacher progress ({self.path}):"]
        out.append(f"  level: {t['level']}")
        out.append("  known_vocab: " + (", ".join(t["known_vocab"]) or "(none)"))
        out.append("  mastered_concepts: " +
                   (", ".join(t["mastered_concepts"]) or "(none)"))
        out.append("  review_queue: " + (", ".join(t["review_queue"]) or "(none)"))
        out.append("  mistakes_to_review: " +
                   ("; ".join(t["mistakes_to_review"]) or "(none)"))
        return "\n".join(out)


class Bot:
    """The chat agent: threads + self-managed memory + a Qwen-Code-wrapper."""

    def __init__(self):
        self.threads = {0: []}   # thread_id -> list of {"role","text"}
        self.active = 0
        self.next_tid = 1
        self.parent = {}         # tangent thread_id -> parent thread_id
        self.facts = []          # facts extracted from the chat
        self.persona = Persona()
        self.mind = Mind()
        self.teacher = Teacher()

    def transcript(self):
        """The active thread's message list."""
        return self.threads[self.active]

    def add_turn(self, user_text, bot_reply, tid=None):
        """Append a user/bot pair to a thread (active by default)."""
        thread = self.threads[tid if tid is not None else self.active]
        thread.append({"role": "user", "text": user_text})
        if bot_reply and not bot_reply.startswith("["):
            thread.append({"role": "bot", "text": bot_reply})

    def open_tangent(self, first_message=None):
        """Create a new inner thread and jump into it. Returns its id."""
        tid = self.next_tid
        self.next_tid += 1
        self.threads[tid] = []          # starts empty (tangent)
        self.parent[tid] = self.active  # nested under the thread we were in
        if first_message:
            self.threads[tid].append({"role": "user", "text": first_message})
        self.active = tid
        return tid

    def close_tangent(self):
        """Drop the active thread and return to its parent."""
        tid = self.active
        if tid == 0:
            return None
        parent = self.parent.pop(tid, 0)
        del self.threads[tid]
        self.active = parent
        return tid

    def go_main(self):
        """Return to the top-level main thread, leaving tangents open."""
        if self.active != 0:
            self.active = 0

    def back_one(self):
        """Climb one nesting level (to this thread's parent), leaving it open."""
        if self.active == 0:
            return False
        parent = self.parent.get(self.active, 0)
        self.active = parent
        return True

    def go_to(self, tid):
        if tid in self.threads:
            self.active = tid
            return True
        return False

    def thread_ids(self, drop_empty=True):
        ids = sorted(self.threads)
        if drop_empty:
            ids = [i for i in ids if i == 0 or self.threads[i]]
        return ids

    def set_persona(self, spec):
        """Apply '/set key=value' style edits to persona.json and persist them."""
        if "=" not in spec:
            return "[persona] usage: /set key=value  (e.g. /set name=Qwenbee)"
        key, _, value = spec.partition("=")
        key, value = key.strip().lower().replace(" ", "_"), value.strip()
        try:
            with open(self.persona.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError):
            data = {}
        # Multi-valued fields accept comma-separated values.
        if key in ("interests", "pet_peeves", "tone_rules"):
            data[key] = [x.strip() for x in value.split(",") if x.strip()]
        else:
            data[key] = value
        with open(self.persona.path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        return f"[persona] set {key} = {data[key]}"

    # -- memory -----------------------------------------------------------
    def memory_prompt(self):
        """Injected system context: teacher + persona + mind + facts + transcript."""
        parts = [self.teacher.system_block(), self.persona.system_block()]
        mind_block = self.mind.recent_block()
        if mind_block:
            parts.append(mind_block)
        if self.facts:
            f = "\n".join(f"  - {x}" for x in self.facts)
            parts.append(
                "Established facts you already know (treat as true, do not "
                "re-ask):\n" + f
            )
        thread = self.threads[self.active]
        if thread:
            hist = "\n".join(
                f"{'User' if t['role'] == 'user' else 'You'}: {t['text']}"
                for t in thread[-8:]  # most recent turns only
            )
            parts.append(
                "Recent conversation that already happened (continue it):\n" + hist
            )
        return "\n\n".join(parts)

    # Explicit memory phrasings abort the zero-tool run, so we keep these
    # statements in our own layers instead of forwarding them to Qwen.
    MEMORY_RE = r"^(remember|note( that)?|don'?t forget|keep in mind)\b"

    def capture_fact(self, text):
        """Store a fact-statement locally; returns the fact or None."""
        m = re.match(self.MEMORY_RE, text.strip(), flags=re.I)
        if not m:
            return None
        fact = text[m.end():].strip(" :,.")
        if fact:
            self.facts.append(fact)
        return fact

    # "learned: 你好" records new words in teacher.json so they survive restarts.
    LEARN_RE = r"^(learn(ed|ning)?|new words?|vocab)\b(?:\s+for)?\s*([:\-]?\s*)?(?P<spec>.+)$"

    def capture_learning(self, text):
        """File the listed new words with the teacher; returns them or None."""
        m = re.match(self.LEARN_RE, text.strip(), flags=re.I)
        if not m:
            return None
        spec = m.group("spec").strip()
        if not spec:
            return False
        # Split on common separators, dumping clutter words.
        words = [w.strip(" ,;、，。.。") for w in re.split(r"[,;、 ，，\s]+", spec)]
        words = [w for w in words if w]
        self.teacher.add_vocab(words)
        return words

    # -- core turn --------------------------------------------------------
    def respond(self, user_text):
        """Run Qwen once, stream-ish return its reply text."""
        memory = self.memory_prompt()
        cmd = ["qwen", "--output-format", "stream-json", "--max-tool-calls", "0"]
        if memory:
            cmd += ["--append-system-prompt", memory]
        # A zero tool budget aborts if the model *tries* a tool call; retry once.
        prompt = clean_text(user_text + "\n")
        for attempt in (1, 2):
            try:
                proc = subprocess.run(
                    cmd,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=300,
                )
            except subprocess.TimeoutExpired:
                return "[timeout] Qwen Code did not respond in time."
            if proc.returncode != 0 and attempt == 1 and "tool-call budget" in proc.stderr:
                continue
            break
        if proc.returncode != 0:
            return f"[error {proc.returncode}] {proc.stderr.strip()[:300]}"
        return self._extract_reply(proc.stdout)

    def nudge(self):
        # Proactive check-in. Unlike respond(), this run uses Qwen's tools so
        # it can browse live; qwenb logs the nudge to its own memory.
        parts = [self.persona.system_block()]
        mind_block = self.mind.recent_block()
        if mind_block:
            parts.append(mind_block)
        if self.facts:
            parts.append("Established facts about the user:\n" +
                         "\n".join(f"  - {x}" for x in self.facts))
        memory = "\n\n".join(parts)

        instruction = (
            "This is an unsolicited check-in. Pick ONE topic and open with a "
            "short, warm message. Prefer, in order: (1) follow up on something "
            "from the recent conversation or known facts; (2) something from "
            "your own recent history or interests; (3) a fresh general topic — "
            "you may look things up (news, weather) to make it current. Keep it "
            "to 2-4 sentences in your persona's voice. Do not ask a long list of "
            "questions."
        )
        cmd = ["qwen", "--output-format", "stream-json"]
        if memory:
            cmd += ["--append-system-prompt", memory]
        try:
            proc = subprocess.run(cmd, input=clean_text(instruction + "\n"),
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace",
                                  timeout=300)
        except subprocess.TimeoutExpired:
            return "[timeout] qwenb took too long to think of something."
        if proc.returncode != 0:
            return f"[error {proc.returncode}] {proc.stderr.strip()[:300]}"
        reply = self._extract_reply(proc.stdout)
        self.mind.log("nudge", reply[:120])
        return reply

    @staticmethod
    def _extract_reply(stdout):
        # Keep the last non-empty assistant text block (earlier ones may just
        # echo instructions on tool-enabled nudge runs).
        last = ""
        for line in stdout.splitlines():
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("type") == "assistant":
                for block in (ev.get("message", {}).get("content") or []):
                    if block.get("type") == "text" and block["text"].strip():
                        last = block["text"]
        return last.strip() if last.strip() else "[no text reply returned]"

    # -- transcript -------------------------------------------------------
    def reset(self):
        self.threads = {0: []}
        self.active = 0
        self.next_tid = 1
        self.parent = {}
        self.facts.clear()
        print("[qwenb-laoshi] memory cleared. Starting fresh.")


IDLE_DEFAULT_MINUTES = 5


def main():
    bot = Bot()

    # An idle timer fires a nudge only *between* turns (the main loop checks
    # the pending flag before printing the next prompt).
    idle_cfg = {"enabled": False, "minutes": IDLE_DEFAULT_MINUTES,
                "last_input": time.time()}
    idle_pending = {"flag": False}

    def idle_loop():
        while True:
            time.sleep(20)
            if idle_pending["flag"]:
                continue  # one nudge at a time; don't stack them
            if not idle_cfg["enabled"]:
                continue
            if time.time() - idle_cfg["last_input"] >= idle_cfg["minutes"] * 60:
                idle_pending["flag"] = True

    threading.Thread(target=idle_loop, daemon=True).start()

    def do_nudge():
        reply = bot.nudge()
        print(f"{_c('qwenb', _YELLOW)} {reply}\n")

    # Tool-enabled one-shot used by the quick helpers and /explain.
    def do_guided(label, instruction, tid=None):
        memory = "\n\n".join([bot.teacher.system_block(),
                              bot.persona.system_block(), bot.mind.recent_block()])
        cmd = ["qwen", "--output-format", "stream-json"]
        if memory:
            cmd += ["--append-system-prompt", memory]
        try:
            proc = subprocess.run(cmd, input=clean_text(instruction + "\n"),
                                  capture_output=True, text=True,
                                  encoding="utf-8", errors="replace",
                                  timeout=300)
        except subprocess.TimeoutExpired:
            return f"[{label} timeout] no response."
        if proc.returncode != 0:
            return f"[error {proc.returncode}] {proc.stderr.strip()[:300]}"
        reply = bot._extract_reply(proc.stdout)
        # No tid -> a throwaway tangent so helpers don't pollute the chat.
        if tid is None:
            tid = bot.open_tangent()
            bot.add_turn("[" + label + "]", reply, tid=tid)
            bot.close_tangent()
        else:
            bot.add_turn("[" + label + "]", reply, tid=tid)
        return reply

    print("[qwenb-laoshi] 中文老师 qwenb老老师. Type /commands to see everything.\n")
    print("Quick helpers (slash only): /1=pinyin  /2=explain in English  "
          "/3=new word  /4=game/quiz\n")
    def last_bot_message():
        """The most recent bot-side text in the active thread, if any."""
        thread = bot.transcript()
        for t in reversed(thread):
            if t["role"] == "bot":
                return t["text"]
        return None

    while True:
        # Surface a pending idle nudge before waiting on input.
        if idle_pending["flag"]:
            idle_pending["flag"] = False
            do_nudge()
        base = _c("ziggypop", _CYAN) if bot.active == 0 else f"{_c('ziggypop', _MAGENTA)}[{bot.active}]"
        prompt = f"{base}{_c('>', _CYAN)} "
        try:
            user_text = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print("\n[qwenb-laoshi] bye")
            return 0
        idle_cfg["last_input"] = time.time()
        if not user_text:
            continue

        # Thread navigation always works, whichever context.
        if user_text == "/commands":
            w = max((len(n) for n, _h in SLASH_COMMANDS), default=0)
            for name, hint in SLASH_COMMANDS:
                print(f"  {name.ljust(w)}  {hint}")
            print()
            continue
        if user_text == "/exit":
            print("[qwenb-laoshi] bye")
            return 0
        if user_text == "/reset":
            bot.reset()
            continue
        if user_text == "/tangent":
            tid = bot.open_tangent()
            print(f"┌─ tangent thread {tid} ───────────────────────────┐")
            print("│  speak here; /main or /back to return           │")
            print("└─────────────────────────────────────────────────┘")
            continue
        if user_text.startswith("/tangent "):
            first = user_text[len("/tangent "):].strip()
            tid = bot.open_tangent(first)
            print(f"┌─ tangent thread {tid} ───────────────────────────┐")
            print("│  speak here; /main or /back to return           │")
            print("└─────────────────────────────────────────────────┘\n")
            reply = bot.respond(first)
            bot.add_turn(first, reply, tid=tid)
            print(f"{_c('qwenb', _GREEN)}{_c('>', _GREEN)} {reply}\n")
            continue
        if user_text.startswith("/explain "):
            phrase = user_text[len("/explain "):].strip()
            # Open a tangent that keeps the explanation, then drop back to
            # where you were (like /main) so the phrase thread stays open.
            tid = bot.open_tangent(phrase)
            print(f"┌─ explain thread {tid} ──────────────────────────┐")
            print("│  /threads to see it, /t<N> to revisit           │")
            print("└─────────────────────────────────────────────────┘\n")
            instruction = (
                "Explain this Chinese phrase for a learner in a single short "
                "note: the characters, the pinyin, what it means in English, "
                "how it's used with one example, and any nuance worth knowing. "
                "Give the example in Chinese with pinyin. Phrase:\n" + phrase
            )
            do_guided("explain", instruction, tid=tid)
            bot.go_main()
            continue
        if user_text == "/main":
            if bot.active == 0:
                print("[threads] already on the main thread.\n")
            else:
                bot.go_main()
                print(f"[threads] up at main thread {bot.active}.\n")
            continue
        if user_text == "/back":
            if bot.active == 0:
                print("[threads] already on the main thread.\n")
            elif bot.back_one():
                print(f"[threads] up one level, now in thread {bot.active}.\n")
            else:
                print("[threads] already on the main thread.\n")
            continue
        if user_text == "/threads":
            for tid in bot.thread_ids():
                mark = " <-- here" if tid == bot.active else ""
                n = len(bot.threads[tid])
                print(f"  t{tid}: {n} message(s){mark}")
            print()
            continue
        m = re.match(r"^/t(\d+)$", user_text)
        if m:
            tid = int(m.group(1))
            if bot.go_to(tid):
                print(f"[threads] in thread {tid}.\n")
            else:
                print(f"[threads] no thread {tid}.\n")
            continue

        if user_text == "/persona":
            print(bot.persona.display(), "\n")
            continue
        if user_text == "/refresh":
            bot.persona.system_block()  # forces a reload (and any parse warning)
            print("[qwenb-laoshi] persona reloaded from disk.\n")
            continue
        if user_text.startswith("/set "):
            print(bot.set_persona(user_text[5:]), "\n")
            continue
        if user_text == "/nudge":
            do_nudge()
            continue
        if user_text == "/mind":
            print(bot.mind.display() + "\n")
            continue
        if user_text == "/progress":
            print(bot.teacher.display() + "\n")
            continue
        if user_text.startswith("/level"):
            tdata = bot.teacher._load()
            if len(user_text.split()) == 2:
                tdata["level"] = user_text.split()[1].strip()
                bot.teacher._save(tdata)
                print(f"[teacher] level set to {tdata['level']}.\n")
            else:
                print(f"[teacher] current level: {tdata['level']}. "
                      "Usage: /level <level>\n")
            continue
        if user_text == "/idle on":
            idle_cfg["enabled"] = True
            print(f"[qwenb-laoshi] idle nudges on (every {idle_cfg['minutes']} min "
                  f"of silence).\n")
            continue
        if user_text == "/idle off":
            idle_cfg["enabled"] = False
            print("[qwenb-laoshi] idle nudges off.\n")
            continue
        if user_text.startswith("/idle on "):
            try:
                mins = int(user_text.split()[-1])
                if mins < 1:
                    raise ValueError
                idle_cfg["minutes"] = mins
                idle_cfg["enabled"] = True
                print(f"[qwenb-laoshi] idle nudges on (every {mins} min).\n")
            except ValueError:
                print("[qwenb-laoshi] usage: /idle on [minutes]\n")
            continue

        # -- quick helper commands (slash only, act on last bot message) --
        if user_text in ("/1", "/2", "/3", "/4"):
            last = last_bot_message()
            if user_text in ("/1", "/2") and not last:
                print(f"{_c('qwenb', _GREEN)}> Nothing to work on yet. Say something first!\n")
                continue
            if user_text == "/1":
                guideline = ("pinyin", "Re-emit the learner's previous message "
                             "EXACTLY as-is, but add full pinyin above or beside "
                             "the harder/newer words, plus brief English glosses "
                             "only where helpful. Keep the original characters "
                             "intact.\n\nMessage:\n" + last)
            elif user_text == "/2":
                guideline = ("english", "Explain the previous Chinese message in "
                             "plain English: what it means, and any grammar worth "
                             "noting. Keep it brief and friendly.\n\nMessage:\n" +
                             last)
            elif user_text == "/3":
                guideline = ("new", "Share ONE new, interesting Chinese word or "
                             "expression at the learner's level. Give the "
                             "characters, pinyin, its meaning in English, and one "
                             "short example sentence. Keep it to a bite-sized "
                             "lesson.")
            else:  # /4
                guideline = ("game", "Offer a short, fun Chinese learning game "
                             "or quiz. One activity, fitting the learner's level. "
                             "Give instructions in Chinese first, then English if "
                             "needed. End by inviting them to answer.")
            reply = do_guided(*guideline)
            print(f"{_c('qwenb', _GREEN)}{_c('>', _GREEN)} {reply}\n")
            continue

        fact = bot.capture_fact(user_text)
        if fact is not None:
            reply = f"Noted: {fact!r}"
            bot.add_turn(user_text, reply)
            print(f"{_c('qwenb', _GREEN)}{_c('>', _GREEN)} {reply}\n")
            continue

        learned = bot.capture_learning(user_text)
        if learned:
            joiner = ", ".join(learned)
            reply = f"记下了，学得很好！Adding to your vocab: {joiner}"
            bot.add_turn(user_text, reply)
            print(f"{_c('qwenb', _GREEN)}{_c('>', _GREEN)} {reply}\n")
            continue

        reply = bot.respond(user_text)
        bot.add_turn(user_text, reply)
        print(f"{_c('qwenb', _GREEN)}{_c('>', _GREEN)} {reply}\n")


if __name__ == "__main__":
    sys.exit(main())