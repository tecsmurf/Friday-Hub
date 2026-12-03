"""
Friday's context layer, which is also her long-term memory.

One local SQLite file (``data/context.db``) shared by every model. It keeps:

* ``conversation`` - the last turns, so follow-ups make sense
* ``fact`` - things about you ("my sister is Riya", "I'm vegetarian")
* ``preference`` - how you like things ("I prefer trains to flights")
* ``web`` - what Friday found out online, with sources
* ``correction`` - "that's wrong, it's ..." so a mistake isn't repeated

Each memory is embedded with a small local model (``nomic-embed-text`` through
Ollama) so related memories are found by meaning, in English or Hindi; with no
embedding model it falls back to matching words. :func:`build` assembles the
context for one question: relevant memories, the recent conversation and,
when it's useful, today's appointments and reminders. Nothing leaves the PC.

You can see and edit it: "what do you remember about my sister?",
"forget that my locker code is 4512", ``friday memory list``.
"""

import json
import logging
import math
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime

from friday.config import ROOT_DIR, config

log = logging.getLogger(__name__)

DB_PATH = ROOT_DIR / "data" / "context.db"
KINDS = ("conversation", "fact", "preference", "web", "correction", "learned", "lesson", "session")
_lock = threading.Lock()
_embed_ok = {"ok": None}

_cfg = (config.get("memory", {}) or {}).get("context", {}) or {}
EMBED_MODEL = str(_cfg.get("embed_model") or "nomic-embed-text")
KEEP_TURNS = int(_cfg.get("conversation_turns") or 12)


@dataclass
class Memory:
    id: int
    kind: str
    text: str
    created: str
    source: str = ""
    score: float = 0.0


def _db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL,"
                " embedding TEXT, created TEXT NOT NULL, source TEXT DEFAULT '')")
    con.execute("CREATE INDEX IF NOT EXISTS memories_kind ON memories(kind)")
    return con


# ── embeddings ─────────────────────────────────────────────────────────


def embed(text: str) -> list[float] | None:
    """A meaning vector from the local embedding model, or None when it isn't available."""
    if _embed_ok["ok"] is False:
        return None
    try:
        import httpx

        from friday.models import ollama_client

        resp = httpx.post(f"{ollama_client.get_host()}/api/embeddings",
                          json={"model": EMBED_MODEL, "prompt": text[:2000]}, timeout=20)
        resp.raise_for_status()
        vec = resp.json().get("embedding") or None
        _embed_ok["ok"] = bool(vec)
        return vec
    except Exception as exc:
        if _embed_ok["ok"] is None:
            log.info("No embedding model (%s); memory search matches words instead", exc)
        _embed_ok["ok"] = False
        return None


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


_STOP = {"what", "when", "where", "which", "about", "that", "this", "there", "their", "with", "from", "have", "your",
         "does", "did", "remember", "know", "tell", "friday", "please", "much", "many"}


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\wऀ-ॿ]+", text.lower()) if len(w) > 2 and w not in _STOP}


def _word_score(query: set[str], text: str) -> float:
    if not query:
        return 0.0
    have = words(text)
    hits = sum(1 for q in query if q in have or any(h.startswith(q[:5]) for h in have if len(q) > 5))
    return hits / len(query)


# ── writing ────────────────────────────────────────────────────────────


def add(kind: str, text: str, source: str = "", embed_it: bool = True) -> int:
    if kind not in KINDS:
        raise ValueError(f"unknown memory kind {kind!r}")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return 0
    vec = embed(text) if embed_it and kind != "conversation" else None
    with _lock, _db() as con:
        if kind != "conversation":  # the same fact twice is one memory
            row = con.execute("SELECT id FROM memories WHERE kind = ? AND lower(text) = lower(?)", (kind, text)).fetchone()
            if row:
                return row[0]
        cur = con.execute("INSERT INTO memories (kind, text, embedding, created, source) VALUES (?, ?, ?, ?, ?)",
                          (kind, text, json.dumps(vec) if vec else None,
                           datetime.now().isoformat(timespec="seconds"), source))
        if kind == "conversation":
            con.execute("DELETE FROM memories WHERE kind = 'conversation' AND id NOT IN "
                        "(SELECT id FROM memories WHERE kind = 'conversation' ORDER BY id DESC LIMIT ?)",
                        (KEEP_TURNS * 2,))
        return cur.lastrowid


def add_turn(user: str, friday: str) -> None:
    """Keep the conversation going: one exchange."""
    if user.strip():
        add("conversation", f"User: {user}", embed_it=False)
    if friday.strip():
        add("conversation", f"Friday: {friday}", embed_it=False)


_FACT_RES = [
    (re.compile(r"^(?:i am|i'm|im)\s+(?!going|gonna|not sure|looking|trying|done|back|here|ok|fine|good|busy)"
                r"(.{3,80})$", re.I), "fact", "The user is {0}"),
    (re.compile(r"^my\s+(.{2,40}?)\s+(?:is|are|was)\s+(.{1,80})$", re.I), "fact", "The user's {0} is {1}"),
    (re.compile(r"^i\s+(?:really\s+)?(like|love|prefer|hate|dislike|don'?t like|enjoy)\s+(.{2,80})$", re.I),
     "preference", "The user {0}s {1}"),
    (re.compile(r"^i\s+(?:live|work|study)\s+(?:in|at)\s+(.{2,60})$", re.I), "fact", "The user lives/works in {0}"),
]


def learn_from(text: str) -> Memory | None:
    """Pick up a fact or preference from something said in passing ("my sister is Riya")."""
    said = text.strip().rstrip(".!")
    if "?" in said or len(said.split()) > 18:
        return None
    for pattern, kind, template in _FACT_RES:
        m = pattern.match(said)
        if m:
            groups = [g.strip() for g in m.groups()]
            if kind == "preference":
                verb = groups[0].lower().replace("don't like", "dislike").replace("dont like", "dislike")
                fact = f"The user says: I {verb} {groups[1]}"
            else:
                fact = template.format(*groups)
            mid = add(kind, fact, source="said")
            return Memory(mid, kind, fact, datetime.now().isoformat(timespec="seconds"))
    return None


# ── reading ────────────────────────────────────────────────────────────


def _rows(kinds: tuple[str, ...]) -> list[tuple]:
    marks = ",".join("?" for _ in kinds)
    with _lock, _db() as con:
        return con.execute(f"SELECT id, kind, text, embedding, created, source FROM memories WHERE kind IN ({marks})",
                           kinds).fetchall()


def search(query: str, limit: int = 5, kinds: tuple[str, ...] = ("fact", "preference", "web", "correction", "learned"),
           min_score: float = 0.5, max_web_age_days: int = 30) -> list[Memory]:
    """The memories most related to ``query``."""
    rows = _rows(kinds)
    if not rows:
        return []
    qvec = embed(query) if any(r[3] for r in rows) else None
    qwords = words(query)
    now = datetime.now()
    found = []
    for mid, kind, text, emb, created, source in rows:
        if kind == "web":
            try:
                if (now - datetime.fromisoformat(created)).days > max_web_age_days:
                    continue
            except ValueError:
                pass
        score = _word_score(qwords, text)
        if qvec and emb:
            try:
                # Embedding similarity of related text is usually 0.55..0.85; rescale to sit with word scores.
                score = max(score, (_cosine(qvec, json.loads(emb)) - 0.45) / 0.35)
            except Exception:
                pass
        if kind == "correction":
            score += 0.1  # corrections win over what was believed before
        if score >= min_score:
            found.append(Memory(mid, kind, text, created, source, round(score, 3)))
    found.sort(key=lambda m: (m.score, m.created), reverse=True)
    return found[:limit]


def recent_conversation(turns: int = 6) -> list[str]:
    with _lock, _db() as con:
        rows = con.execute("SELECT text FROM memories WHERE kind = 'conversation' ORDER BY id DESC LIMIT ?",
                           (turns * 2,)).fetchall()
    return [r[0] for r in reversed(rows)]


def all_memories(kind: str | None = None, limit: int = 200) -> list[Memory]:
    with _lock, _db() as con:
        if kind:
            rows = con.execute("SELECT id, kind, text, created, source FROM memories WHERE kind = ? ORDER BY id DESC "
                               "LIMIT ?", (kind, limit)).fetchall()
        else:
            rows = con.execute("SELECT id, kind, text, created, source FROM memories WHERE kind != 'conversation' "
                               "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [Memory(*r) for r in rows]


def forget(ids: list[int]) -> int:
    if not ids:
        return 0
    with _lock, _db() as con:
        cur = con.execute(f"DELETE FROM memories WHERE id IN ({','.join('?' for _ in ids)})", ids)
        return cur.rowcount


def forget_matching(query: str) -> list[Memory]:
    """Delete memories about ``query``; returns what was forgotten."""
    gone = search(query, limit=5, kinds=("fact", "preference", "web", "correction", "learned"), min_score=0.6)
    forget([m.id for m in gone])
    return gone


def clear_conversation() -> None:
    with _lock, _db() as con:
        con.execute("DELETE FROM memories WHERE kind = 'conversation'")


_CALL_PREFIX = "Call the user "


def set_call_me(name: str) -> str:
    """How Friday addresses you ("boss", "Aditya", "sir")."""
    name = name.strip().strip(".!")
    with _lock, _db() as con:
        con.execute("DELETE FROM memories WHERE kind = 'preference' AND text LIKE ?", (_CALL_PREFIX + "%",))
    add("preference", _CALL_PREFIX + name, source="said")
    return name


def call_me() -> str:
    """The name to address the user by ("" when none was given)."""
    try:
        with _lock, _db() as con:
            row = con.execute("SELECT text FROM memories WHERE kind = 'preference' AND text LIKE ? ORDER BY id DESC "
                              "LIMIT 1", (_CALL_PREFIX + "%",)).fetchone()
        if row:
            return row[0][len(_CALL_PREFIX):]
    except Exception:
        pass
    return str((config.get("assistant", {}) or {}).get("call_me") or "")


# ── the context for one question ───────────────────────────────────────

_AGENDA_RE = re.compile(r"\b(today|tomorrow|tonight|schedule|calendar|meeting|appointment|free|busy|plan|remind|"
                        r"aaj|kal)\b", re.I)


def _agenda_lines() -> list[str]:
    try:
        from friday.assistant import cli as assistant_cli

        svc = assistant_cli._assistant()
        now = datetime.now()
        lines = []
        for ev in svc.store.events_between(now.replace(hour=0, minute=0), now.replace(hour=23, minute=59))[:6]:
            lines.append(f"Appointment: {ev.title} at {ev.start:%H:%M}")
        for rem in svc.store.list_reminders()[:4]:
            if rem.due.date() == now.date():
                lines.append(f"Reminder: {rem.text} at {rem.due:%H:%M}")
        for todo in svc.store.list_todos()[:5]:
            lines.append(f"Todo: {todo.title}")
        return lines
    except Exception as exc:
        log.debug("No agenda for context: %s", exc)
        return []


def _notes(query: str) -> list[str]:
    try:
        from friday.assistant import extras

        return [n.text for n in extras.find_notes(query)][:3]
    except Exception:
        return []


def build(question: str, turns: int = 4, limit: int = 5) -> str:
    """Everything a model should know to answer ``question`` well, as one block of text."""
    parts = []
    convo = recent_conversation(turns)
    if convo:
        parts.append("Recent conversation:\n" + "\n".join(convo))
    mems = search(question, limit=limit, min_score=0.3)  # context can be generous; the model ignores what's off
    notes = _notes(question)
    known = [f"- {m.text}" + (f" (found online {m.created[:10]})" if m.kind == "web" else "")
             + (" [correction]" if m.kind == "correction" else "") for m in mems]
    known += [f"- The user told you: {n}" for n in notes if not any(n in m.text for m in mems)]
    if known:
        parts.append("What you know about the user and from before (use only if relevant):\n" + "\n".join(known))
    lessons = search(question, limit=3, kinds=("lesson",), min_score=0.45)
    if lessons:
        parts.append("Lessons from your own past mistakes (follow them):\n" + "\n".join(f"- {m.text}" for m in lessons))
    sessions = search(question, limit=2, kinds=("session",), min_score=0.5)
    if sessions:
        parts.append("From earlier sessions with the boss:\n" + "\n".join(f"- {m.text}" for m in sessions))
    if _AGENDA_RE.search(question):
        agenda = _agenda_lines()
        if agenda:
            parts.append("Today:\n" + "\n".join(agenda))
    return "\n\n".join(parts)
