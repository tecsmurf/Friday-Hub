"""
Friday's smart answers: two local models, the internet, and a memory that grows.

Routing (models in friday.yaml):

* English question -> the brain model (Qwen3 4B).
* Hindi question, easy -> the Hindi model (Gemma 3 4B) answers in Hindi directly.
* Hindi question, hard (explain, compare, plan, maths, code, long) -> the
  Hindi model translates it to English, the brain model solves it, and the
  Hindi model translates the answer back.

Internet: when a question needs fresh facts (news, prices, scores, "latest",
"today", anything after the model's training), Friday searches the web
(read-only), reads the top pages and answers from them. A question the model
can't answer on its own also triggers a search.

Learning (no retraining): every web-backed answer is saved in the shared
memory (:mod:`friday.brain.context`) and offered as context for similar
questions later, a correction ("that's wrong, it's ...") is remembered too,
and "that's wrong" / "good answer" feedback is kept per route in
``data/brain_stats.json``; a route that keeps getting marked wrong hands its
questions to the other path.
"""

import asyncio
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

from friday.config import ROOT_DIR, config

log = logging.getLogger(__name__)

STATS_PATH = ROOT_DIR / "data" / "brain_stats.json"
_lock = threading.Lock()
_last = {"route": "", "question": "", "answer": ""}

_FRESH_RE = re.compile(
    r"\b(latest|today'?s?|tonight|yesterday|this (?:week|month|year)|right now|currently|current|now|live|"
    r"news|headlines?|price|rate|stock|share|score|match|won|winner|result|election|released?|launch(?:ed)?|"
    r"update|trending|weather|forecast|20[2-3]\d|who is the (?:ceo|president|prime minister|pm|captain)|"
    r"abhi|aaj|kal)\b", re.I)
_HARD_RE = re.compile(
    r"\b(explain|why|how (?:does|do|to|can|would)|compare|difference|versus|vs\.?|pros and cons|plan|strategy|"
    r"analy[sz]e|calculate|solve|prove|code|program|script|debug|algorithm|step by step|essay|summari[sz]e|"
    r"write (?:a|an|me)|design|optimi[sz]e)\b", re.I)
_DONT_KNOW_RE = re.compile(
    r"(don'?t have (?:access|real-?time|live|current)|can'?t (?:browse|access|check)|as of my (?:last|knowledge)|"
    r"knowledge cutoff|i'?m not sure|i do not know|i don'?t know|no information|unable to provide|"
    r"real-?time information|मुझे नहीं पता|जानकारी नहीं)", re.I)

_SYSTEM = (
    "You are Friday, a capable personal assistant like J.A.R.V.I.S., and a woman. Answer exactly what was asked, "
    "directly and correctly, in at most three short sentences that sound natural when read aloud: no markdown, "
    "lists, links, emoji or code. Be warm but plain: no flattery, no poetic flourishes, no compliments, and never "
    "bring up things you remember about the user (favourite colours, likes) unless the question is about them. "
    "A fact question gets the fact and at most one useful extra detail. Only write longer when asked for a poem, "
    "story, email or explanation. Use English letters only: when asked to translate into Hindi or another "
    "language, write the translation in Roman letters (for example, good morning in Hindi is Suprabhat). "
    "Today is {today}."
)
_SYSTEM_HI = (
    "आप फ्राइडे हैं, एक मददगार और मिलनसार निजी सहायिका (महिला)। सरल, बोलचाल की हिंदी (देवनागरी) में अधिकतम तीन छोटे "
    "वाक्यों में जवाब दें, बिना सूची, लिंक या कोड के। आज {today} है।"
)


@dataclass
class Answer:
    text: str
    route: str
    language: str = "en"
    sources: list[str] = field(default_factory=list)
    used_web: bool = False


# ── models ─────────────────────────────────────────────────────────────


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)  # emoji sound silly read aloud
    return re.sub(r"\s+", " ", text).strip().strip('"')


async def _ask(messages: list[dict], role: str, max_tokens: int = 400) -> str:
    """Chat with a role's model; fall back to the brain model when that one isn't pulled."""
    from friday.models import router as model_router

    try:
        reply = await model_router.chat(messages=messages, role=role, max_tokens=max_tokens)
    except Exception as exc:
        if role == "brain":
            raise
        log.info("%s model unavailable (%s); using the brain model", role, exc)
        reply = await model_router.chat(messages=messages, role="brain", max_tokens=max_tokens)
    return _clean(reply.get("content", ""))


async def translate(text: str, to: str) -> str:
    target = "natural, simple spoken Hindi in Devanagari script" if to == "hi" else "clear English"
    prompt = (f"Translate into {target}. Keep names, numbers, times and app names as they are. "
              f"Reply with only the translation.\n\n{text}")
    return await _ask([{"role": "user", "content": prompt}], role="hindi", max_tokens=600) or text


# ── deciding ───────────────────────────────────────────────────────────


def needs_web(question: str) -> bool:
    return bool(_FRESH_RE.search(question))


def is_hard(question: str) -> bool:
    words = len(question.split())
    return bool(_HARD_RE.search(question)) or words > 25 or question.count("?") > 1


def model_unsure(answer: str) -> bool:
    return not answer.strip() or bool(_DONT_KNOW_RE.search(answer))


def choose_route(question_en: str, lang: str) -> str:
    """direct-en | direct-hi | translate-hi (Hindi asked, solved in English)."""
    if lang != "hi":
        return "direct-en"
    route = "translate-hi" if is_hard(question_en) else "direct-hi"
    # Learning from feedback: a route marked wrong too often hands over to the other one.
    stats = _load_stats().get(route, {})
    good, bad = stats.get("good", 0), stats.get("bad", 0)
    if bad >= 3 and bad > 1.5 * good:
        route = "translate-hi" if route == "direct-hi" else "direct-hi"
    return route


# ── the internet ───────────────────────────────────────────────────────


async def web_context(question: str, max_pages: int = 3, budget: int = 6000) -> tuple[str, list[str]]:
    """Text from the top search results (read-only), and their URLs."""
    from friday.web.extract import relevant_passages
    from friday.web.research import fetch_pages
    from friday.web.search import search

    results = await search(question, limit=6)
    urls = [r.url for r in results[:max_pages + 2]]
    pages = await fetch_pages(urls, use_browser=False) if urls else {}
    blocks, used = [], []
    for r in results:
        page = pages.get(r.url)
        text = " ".join(relevant_passages(page.text, question, limit=4)) if page else ""
        text = text or (r.snippet if getattr(r, "snippet", "") else "")
        if not text:
            continue
        blocks.append(f"[{len(blocks) + 1}] {r.title}: {text}")
        used.append(r.url)
        if len(blocks) >= max_pages:
            break
    context = "\n".join(blocks)
    return context[:budget], used


# ── memory that grows ──────────────────────────────────────────────────


def remember(question: str, answer: str, sources: list[str]) -> None:
    """Keep a web-backed answer in the shared memory, so a similar question later starts from it."""
    from friday.brain import context as ctx

    ctx.add("web", f"Q: {question} A: {answer}", source=" ".join(sources[:3]))


def _load_stats() -> dict:
    try:
        return json.loads(STATS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _bump(route: str, key: str) -> None:
    with _lock:
        stats = _load_stats()
        stats.setdefault(route, {}).setdefault(key, 0)
        stats[route][key] += 1
        STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATS_PATH.write_text(json.dumps(stats, indent=2), encoding="utf-8")


def feedback(good: bool, correction: str = "") -> str:
    """Rate Friday's last answer ("that's wrong, it's ..." / "good answer")."""
    from friday.brain import context as ctx

    route = _last.get("route")
    if not route:
        return "There's no recent answer to rate."
    _bump(route, "good" if good else "bad")
    if good:
        return "Thanks, I'll remember that."
    # Forget a saved web answer that was wrong, so it isn't repeated.
    wrong = [m.id for m in ctx.all_memories("web") if _last["answer"] and _last["answer"] in m.text]
    ctx.forget(wrong)
    if correction:
        ctx.add("correction", f"About '{_last['question']}': {correction}", source="user")
        return "Got it, thanks for correcting me. I'll remember that."
    return "Sorry about that. Tell me the right answer and I'll remember it."


# ── answering ──────────────────────────────────────────────────────────


async def answer(question_en: str, lang: str = "en", original: str = "", web: bool | None = None) -> Answer:
    """Answer a free-form question.

    ``question_en`` is the question in English; ``original`` is what was
    actually said (Hindi, when ``lang`` is "hi").
    """
    today = f"{datetime.now():%A %d %B %Y, %H:%M}"
    from friday.brain import context as ctx

    name = ctx.call_me()
    if name:
        today += f". Address the user as '{name}' now and then"
    route = choose_route(question_en, lang)
    use_web = needs_web(question_en) if web is None else web
    sources: list[str] = []
    context = ""

    try:
        context = ctx.build(question_en if lang != "hi" else f"{question_en} {original}")
        context = context + "\n" if context else ""
    except Exception as exc:  # memory is a bonus; never fail an answer over it
        log.info("No context for this answer: %s", exc)

    async def solve(with_web: bool) -> str:
        nonlocal context, sources
        if with_web:
            try:
                found, sources = await web_context(question_en)
            except Exception as exc:
                log.info("Web search failed: %s", exc)
                found = ""
            if found:
                context += ("Fresh results from the web (prefer these over what you remember; don't read out "
                            "numbers in brackets):\n" + found + "\n")
        extra = f"\n\n{context}" if context else ""
        if route == "direct-hi":
            asked = original or question_en
            return await _ask([{"role": "system", "content": _SYSTEM_HI.format(today=today) + extra},
                               {"role": "user", "content": asked}], role="hindi")
        return await _ask([{"role": "system", "content": _SYSTEM.format(today=today) + extra},
                           {"role": "user", "content": question_en}], role="brain")

    started = time.monotonic()
    text = await solve(use_web)
    if not use_web and model_unsure(text):
        use_web = True
        text = await solve(True)
    if route == "translate-hi" and text:
        text = await translate(text, "hi")
    if not text:
        raise ValueError("empty answer")
    log.info("Answered via %s (web=%s) in %.1fs", route, use_web, time.monotonic() - started)
    if use_web and sources:
        remember(question_en, text, sources)
    try:
        ctx.add_turn(original or question_en, text)
    except Exception as exc:
        log.debug("Couldn't save the turn: %s", exc)
    _last.update(route=route, question=question_en, answer=text)
    _bump(route, "asked")
    return Answer(text=text, route=route, language="hi" if lang == "hi" else "en", sources=sources,
                  used_web=bool(use_web and sources))


def answer_sync(question_en: str, lang: str = "en", original: str = "", web: bool | None = None) -> Answer:
    return asyncio.run(answer(question_en, lang=lang, original=original, web=web))


def models_summary() -> dict:
    m = config.get("models", {}) or {}
    return {role: (m.get(role, {}) or {}).get("ollama", "") for role in ("brain", "fast", "hindi")}
