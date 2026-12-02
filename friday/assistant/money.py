"""
A spoken expense diary: "I spent 450 on groceries", "paid 1200 for electricity",
"how much did I spend this week", "how much did I spend on food this month",
"undo my last expense". Stored locally in data/expenses.jsonl; nothing is sent anywhere.
"""

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from friday.config import ROOT_DIR

EXPENSES_PATH = ROOT_DIR / "data" / "expenses.jsonl"

# Spoken words -> a small set of categories, so "lunch" and "groceries" both count as food.
_CATEGORIES = {
    "food": "lunch dinner breakfast snacks snack groceries grocery food restaurant swiggy zomato coffee tea chai pizza "
            "vegetables fruits milk",
    "travel": "uber ola cab taxi auto petrol fuel diesel bus train metro flight travel parking toll",
    "bills": "electricity water gas internet wifi broadband phone mobile recharge rent bill bills emi insurance",
    "shopping": "shopping clothes shoes amazon flipkart myntra gadget gift gifts",
    "health": "medicine medicines doctor pharmacy gym hospital health",
    "fun": "movie movies netflix spotify games game party outing concert",
}
_WORD_TO_CATEGORY = {w: c for c, words in _CATEGORIES.items() for w in words.split()}


@dataclass
class Expense:
    amount: float
    what: str
    category: str
    created: str


def categorize(what: str) -> str:
    for word in re.findall(r"[a-z]+", what.lower()):
        if word in _CATEGORIES:
            return word
        if word in _WORD_TO_CATEGORY:
            return _WORD_TO_CATEGORY[word]
        if word.rstrip("s") in _WORD_TO_CATEGORY:
            return _WORD_TO_CATEGORY[word.rstrip("s")]
    return "other"


def add_expense(amount: float, what: str, path: Path | None = None, now: datetime | None = None) -> Expense:
    path = path or EXPENSES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    expense = Expense(round(float(amount), 2), what.strip() or "something", categorize(what),
                      (now or datetime.now()).isoformat(timespec="seconds"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(asdict(expense), ensure_ascii=False) + "\n")
    return expense


def all_expenses(path: Path | None = None) -> list[Expense]:
    path = path or EXPENSES_PATH
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(Expense(**json.loads(line)))
        except (ValueError, TypeError):
            continue
    return out


def undo_last(path: Path | None = None) -> Expense | None:
    path = path or EXPENSES_PATH
    items = all_expenses(path)
    if not items:
        return None
    last = items.pop()
    path.write_text("".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in items), encoding="utf-8")
    return last


def period_start(period: str, now: datetime) -> datetime:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return {"today": today, "yesterday": today - timedelta(days=1), "week": today - timedelta(days=today.weekday()),
            "month": today.replace(day=1), "year": today.replace(month=1, day=1)}.get(period, today.replace(day=1))


def spent(period: str = "month", category: str = "", path: Path | None = None,
          now: datetime | None = None) -> tuple[float, dict[str, float]]:
    """(total, per category) for a period: today, yesterday, week, month or year."""
    now = now or datetime.now()
    start = period_start(period, now)
    end = start + timedelta(days=1) if period == "yesterday" else now + timedelta(seconds=1)
    total, by = 0.0, {}
    for e in all_expenses(path):
        when = datetime.fromisoformat(e.created)
        if not start <= when < end:
            continue
        wanted = categorize(category) if category else ""
        if category and (wanted == "other" or e.category != wanted) and category.lower() not in e.what.lower():
            continue
        total += e.amount
        by[e.category] = by.get(e.category, 0) + e.amount
    return total, by


def money(amount: float) -> str:
    from friday.config import config

    symbol = str((config.get("assistant") or {}).get("currency") or "₹")
    return f"{symbol}{amount:,.0f}" if amount == int(amount) else f"{symbol}{amount:,.2f}"


_PERIOD_WORDS = {"today": "today", "yesterday": "yesterday", "this week": "week", "week": "week",
                 "this month": "month", "month": "month", "this year": "year", "year": "year"}

_ADD_RE = re.compile(
    r"^(?:i\s+)?(?:spent|paid|spend|pay|add (?:an )?expense(?: of)?|log (?:an )?expense(?: of)?)\s+"
    r"(?:rs\.?\s*|₹\s*|inr\s*|\$\s*)?(?P<amount>\d[\d,]*(?:\.\d+)?)\s*(?:rupees|rs|bucks|dollars|inr)?\s+"
    r"(?:on|for|at)\s+(?P<what>.+?)(?:\s+today)?$", re.I)
_ASK_RE = re.compile(
    r"^(?:how much (?:did|have) i (?:spent|spend|spent so far)|what(?:'s| is| did i)? (?:my )?(?:spending|spend|"
    r"spent|expenses?|total spending))(?:\s+on\s+(?P<cat>[a-z ]+?))?(?:\s+(?:so far\s+)?(?P<period>today|yesterday|"
    r"this week|this month|this year))?(?:\s+so far)?$|^(?:show|list)(?: me)? my (?:expenses|spending)"
    r"(?:\s+(?P<period2>today|yesterday|this week|this month|this year))?$", re.I)


def parse_money(text: str) -> tuple[str, dict] | None:
    raw = " ".join(text.split()).strip().rstrip("?.!")
    m = _ADD_RE.match(raw)
    if m:
        return "add", {"amount": float(m.group("amount").replace(",", "")), "what": m.group("what").strip()}
    if re.match(r"^(?:undo|delete|remove|cancel) (?:my |the )?last expense$", raw, re.I):
        return "undo", {}
    m = _ASK_RE.match(raw)
    if m:
        period = _PERIOD_WORDS.get((m.group("period") or m.group("period2") or "this month").lower(), "month")
        return "ask", {"period": period, "category": (m.group("cat") or "").strip()}
    return None


def report(period: str, category: str = "", path: Path | None = None, now: datetime | None = None) -> str:
    total, by = spent(period, category, path, now)
    label = {"today": "today", "yesterday": "yesterday", "week": "this week", "month": "this month",
             "year": "this year"}[period]
    on = f" on {category}" if category else ""
    if not total:
        return f"You haven't logged any spending{on} {label}."
    text = f"You spent {money(total)}{on} {label}."
    if not category and len(by) > 1:
        top = sorted(by.items(), key=lambda kv: -kv[1])[:3]
        text += " Most on " + ", ".join(f"{c} {money(v)}" for c, v in top) + "."
    return text
