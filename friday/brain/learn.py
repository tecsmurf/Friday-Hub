"""
"Friday, go on the internet and learn about X."

Friday searches the web, reads the best pages, writes a short summary and a
list of key facts, and keeps them in her memory (``learned`` memories never
expire). Later questions about X find those facts first, so she answers from
what she learned even offline. A readable copy is saved in data/knowledge/.
"""

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime

from friday.config import ROOT_DIR

KNOWLEDGE_DIR = ROOT_DIR / "data" / "knowledge"


@dataclass
class Lesson:
    topic: str
    summary: str
    facts: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    path: str = ""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "topic"


def _parse(reply: str) -> tuple[str, list[str]]:
    match = re.search(r"\{.*\}", reply or "", re.S)
    if match:
        try:
            data = json.loads(match.group(0))
            facts = [re.sub(r"^\s*\d+[.)]\s*", "", str(f)).strip() for f in data.get("facts", []) if str(f).strip()]
            return str(data.get("summary", "")).strip(), facts
        except ValueError:
            pass
    lines = [re.sub(r"^[-*\d.)\s]+", "", line).strip() for line in (reply or "").splitlines()]
    lines = [line for line in lines if len(line) > 20]
    return (lines[0] if lines else ""), lines[1:]


async def learn(topic: str, pages: int = 5) -> Lesson:
    """Research ``topic`` on the web and remember what was found."""
    from friday.brain import context as ctx
    from friday.brain.smart import _ask, _clean, web_context

    text, sources = await web_context(topic, max_pages=pages, budget=9000)
    if not text:
        raise RuntimeError(f"I couldn't find anything readable about {topic} online.")
    prompt = (f"Today is {datetime.now():%d %B %Y}. From these web sources about \"{topic}\", write what a "
              f"personal assistant should remember.\n\n{text}\n\nReply only as JSON: "
              '{"summary": "three plain sentences", "facts": ["8 to 12 short standalone facts, each naming '
              'the subject, with numbers and dates where the sources give them"]}. Use only the sources.')
    reply = await _ask([{"role": "user", "content": prompt}], role="brain", max_tokens=1200)
    summary, facts = _parse(_clean(reply))
    if not summary and not facts:
        raise RuntimeError("The model couldn't summarise what I read.")
    summary = summary or " ".join(facts[:3])
    ctx.add("learned", f"{topic}: {summary}", source=" ".join(sources[:3]))
    for fact in facts[:15]:
        ctx.add("learned", fact if topic.lower() in fact.lower() else f"{topic}: {fact}", source=sources[0] if sources else "")

    KNOWLEDGE_DIR.mkdir(parents=True, exist_ok=True)
    path = KNOWLEDGE_DIR / f"{_slug(topic)}.md"
    body = [f"# {topic}", f"_Learned {datetime.now():%d %b %Y %H:%M}_", "", summary, "", "## Key facts"]
    body += [f"- {f}" for f in facts] + ["", "## Sources"] + [f"- {u}" for u in sources]
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    return Lesson(topic, summary, facts, sources, str(path))


def learn_sync(topic: str) -> Lesson:
    return asyncio.run(learn(topic))


def known_topics() -> list[str]:
    if not KNOWLEDGE_DIR.is_dir():
        return []
    return sorted(p.stem.replace("-", " ") for p in KNOWLEDGE_DIR.glob("*.md"))
