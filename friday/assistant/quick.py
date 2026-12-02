"""
Quick answers that need no AI model: maths, unit and currency conversion,
date questions, coin flips and dice, and focus (pomodoro) sessions.

"what's 15% of 2400", "convert 5 km to miles", "100 dollars in rupees",
"how many days until christmas", "what day is 26 january", "flip a coin",
"focus for 25 minutes", "start a pomodoro".
"""

import ast
import math
import operator
import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime

# ── Maths ──────────────────────────────────────────────────────────────

_WORDS = [
    (r"\bmultiplied by\b|\btimes\b|\binto\b|\bx\b", "*"), (r"\bdivided by\b|\bover\b|\bby\b", "/"),
    (r"\bplus\b|\badd\b", "+"), (r"\bminus\b|\bless\b", "-"), (r"\bto the power of\b|\bpower\b", "**"),
    (r"\bsquared\b", "**2"), (r"\bcubed\b", "**3"), (r"×", "*"), (r"÷", "/"), (r"\^", "**"),
]
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
_FUNCS = {"sqrt": math.sqrt, "sin": lambda d: math.sin(math.radians(d)), "cos": lambda d: math.cos(math.radians(d)),
          "tan": lambda d: math.tan(math.radians(d)), "log": math.log10, "ln": math.log, "abs": abs}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("too big")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _eval(node.operand)
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and len(node.args) == 1:
        return _FUNCS[node.func.id](_eval(node.args[0]))
    raise ValueError("not arithmetic")


def calculate(expression: str) -> float:
    """Safely evaluate spoken or typed arithmetic. Raises ValueError if it isn't maths."""
    text = expression.lower().replace(",", "").strip(" ?=.")
    m = re.match(r"^([\d.]+)\s*(?:%|percent)\s+of\s+([\d.]+)$", text)
    if m:
        return float(m.group(1)) * float(m.group(2)) / 100
    text = re.sub(r"(?:the\s+)?square root of\s+([\d.]+)", r"sqrt(\1)", text)
    for pattern, repl in _WORDS:
        text = re.sub(pattern, repl, text)
    text = re.sub(r"([\d.]+)\s*%", r"(\1/100)", text)
    if not re.search(r"\d", text) or re.search(r"[a-z]", re.sub(r"sqrt|sin|cos|tan|log|ln|abs", "", text)):
        raise ValueError("not arithmetic")
    if not re.search(r"[-+*/%(]", text):
        raise ValueError("no operation")
    try:
        return float(_eval(ast.parse(text, mode="eval")))
    except (SyntaxError, ZeroDivisionError, OverflowError, TypeError) as exc:
        raise ValueError(str(exc)) from exc


def say_number(value: float) -> str:
    if value == int(value) and abs(value) < 1e15:
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


# ── Units ──────────────────────────────────────────────────────────────

# name -> (dimension, factor to the base unit)
_UNITS: dict[str, tuple[str, float]] = {}


def _add(dim: str, factor: float, *names: str) -> None:
    for n in names:
        _UNITS[n] = (dim, factor)


_add("length", 1, "m", "meter", "meters", "metre", "metres")
_add("length", 1000, "km", "kilometer", "kilometers", "kilometre", "kilometres", "kms")
_add("length", 0.01, "cm", "centimeter", "centimeters", "centimetre", "centimetres")
_add("length", 0.001, "mm", "millimeter", "millimeters", "millimetre", "millimetres")
_add("length", 1609.344, "mile", "miles", "mi")
_add("length", 0.9144, "yard", "yards", "yd")
_add("length", 0.3048, "foot", "feet", "ft")
_add("length", 0.0254, "inch", "inches", "in")
_add("mass", 1, "kg", "kilogram", "kilograms", "kilo", "kilos", "kgs")
_add("mass", 0.001, "g", "gram", "grams", "gm")
_add("mass", 0.45359237, "pound", "pounds", "lb", "lbs")
_add("mass", 0.028349523125, "ounce", "ounces", "oz")
_add("mass", 1000, "tonne", "tonnes", "ton", "tons")
_add("volume", 1, "l", "liter", "liters", "litre", "litres")
_add("volume", 0.001, "ml", "milliliter", "milliliters", "millilitre", "millilitres")
_add("volume", 3.785411784, "gallon", "gallons", "gal")
_add("volume", 0.2365882365, "cup", "cups")
_add("speed", 1, "kmph", "km/h", "kph", "kilometers per hour", "kilometres per hour")
_add("speed", 1.609344, "mph", "miles per hour")
_add("speed", 3.6, "m/s", "meters per second", "metres per second")
_add("time", 1, "second", "seconds", "sec", "secs", "s")
_add("time", 60, "minute", "minutes", "min", "mins")
_add("time", 3600, "hour", "hours", "hr", "hrs")
_add("time", 86400, "day", "days")
_add("time", 604800, "week", "weeks")
_add("data", 1, "byte", "bytes", "b")
_add("data", 1024, "kb", "kilobyte", "kilobytes")
_add("data", 1024 ** 2, "mb", "megabyte", "megabytes")
_add("data", 1024 ** 3, "gb", "gigabyte", "gigabytes")
_add("data", 1024 ** 4, "tb", "terabyte", "terabytes")
_add("area", 1, "square meter", "square meters", "sq m", "square metre", "square metres")
_add("area", 0.09290304, "square foot", "square feet", "sq ft", "sqft")
_add("area", 4046.8564224, "acre", "acres")
_add("area", 10000, "hectare", "hectares")
_TEMPS = {"c": "C", "celsius": "C", "centigrade": "C", "degrees celsius": "C", "f": "F", "fahrenheit": "F",
          "degrees fahrenheit": "F", "k": "K", "kelvin": "K"}


def _temp(value: float, src: str, dst: str) -> float:
    c = value if src == "C" else (value - 32) * 5 / 9 if src == "F" else value - 273.15
    return c if dst == "C" else c * 9 / 5 + 32 if dst == "F" else c + 273.15


def convert_units(value: float, src: str, dst: str) -> float | None:
    src, dst = src.lower().strip(), dst.lower().strip()
    if src in _TEMPS and dst in _TEMPS:
        return _temp(value, _TEMPS[src], _TEMPS[dst])
    a, b = _UNITS.get(src), _UNITS.get(dst)
    if not a or not b or a[0] != b[0]:
        return None
    return value * a[1] / b[1]


# ── Currency (free, no key: open.er-api.com) ───────────────────────────

_CURRENCIES = {
    "usd": "USD", "dollar": "USD", "dollars": "USD", "$": "USD", "us dollars": "USD", "bucks": "USD",
    "inr": "INR", "rupee": "INR", "rupees": "INR", "rs": "INR", "₹": "INR", "indian rupees": "INR",
    "eur": "EUR", "euro": "EUR", "euros": "EUR", "€": "EUR", "gbp": "GBP", "pound sterling": "GBP",
    "pounds sterling": "GBP", "british pounds": "GBP", "£": "GBP", "jpy": "JPY", "yen": "JPY", "aed": "AED",
    "dirham": "AED", "dirhams": "AED", "cad": "CAD", "canadian dollars": "CAD", "aud": "AUD",
    "australian dollars": "AUD", "sgd": "SGD", "singapore dollars": "SGD", "cny": "CNY", "yuan": "CNY",
    "chf": "CHF", "swiss francs": "CHF",
}


def currency_code(word: str) -> str | None:
    word = word.lower().strip()
    if word in _CURRENCIES:
        return _CURRENCIES[word]
    return word.upper() if re.fullmatch(r"[a-z]{3}", word) and word.upper() in _CURRENCIES.values() else None


def convert_currency(amount: float, src: str, dst: str, client=None) -> float:
    from friday.assistant.extras import _get

    data = _get(f"https://open.er-api.com/v6/latest/{src}", client).json()
    rate = (data.get("rates") or {}).get(dst)
    if not rate:
        from friday.assistant.extras import ExtrasError

        raise ExtrasError(f"I couldn't get the {src} to {dst} rate.")
    return amount * float(rate)


# ── Dates ──────────────────────────────────────────────────────────────

_HOLIDAYS = {"christmas": (12, 25), "new year": (1, 1), "new years": (1, 1), "new year's": (1, 1),
             "valentine's day": (2, 14), "valentines day": (2, 14), "halloween": (10, 31),
             "independence day": (8, 15), "republic day": (1, 26), "gandhi jayanti": (10, 2)}
_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}
_MONTHS.update({m[:3]: i for m, i in list(_MONTHS.items())})


def parse_day(text: str, today: date) -> date | None:
    """'christmas', '26 january', 'january 26', 'my birthday' is not known."""
    text = re.sub(r"^(?:the\s+)?", "", text.lower().strip(" ?.")).replace("'s", "s") if text else ""
    for name, (month, day) in _HOLIDAYS.items():
        if text == name.replace("'s", "s"):
            target = date(today.year, month, day)
            return target if target >= today else date(today.year + 1, month, day)
    m = re.match(r"^(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)(?:\s+(\d{4}))?$|"
                 r"^([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?$", text)
    if not m:
        return None
    day, month, year = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(5), m.group(4), m.group(6))
    if month not in _MONTHS:
        return None
    try:
        target = date(int(year) if year else today.year, _MONTHS[month], int(day))
    except ValueError:
        return None
    if not year and target < today:
        target = target.replace(year=today.year + 1)
    return target


# ── Parsing ────────────────────────────────────────────────────────────


@dataclass
class Quick:
    kind: str                     # math | units | currency | days_until | weekday | coin | dice | focus
    args: dict = field(default_factory=dict)


_NUM = r"(-?[\d,]*\.?\d+)"


def parse_quick(text: str) -> Quick | None:
    raw = " ".join(text.split()).strip().rstrip("?.!")
    low = raw.lower()
    if re.match(r"^(?:flip|toss)\s+a\s+coin$|^heads or tails$", low):
        return Quick("coin")
    m = re.match(r"^(?:roll|throw)\s+(?:a\s+|an?\s+|the\s+)?(?:(\d+)\s+)?(?:dice|die)$|^roll\s+(?:a\s+)?d(\d+)$", low)
    if m:
        return Quick("dice", {"count": int(m.group(1) or 1), "sides": int(m.group(2) or 6)})
    m = re.match(r"^(?:start\s+)?(?:a\s+)?pomodoro(?:\s+session)?$|^(?:start\s+a\s+)?focus(?:\s+session)?"
                 r"(?:\s+for\s+(\d+)\s*(?:minutes?|mins?|hours?))?$|^(?:help me\s+)?focus\s+for\s+(\d+)\s*(minutes?|mins?|"
                 r"hours?)$", low)
    if m:
        minutes = int(m.group(1) or m.group(2) or 25)
        if m.group(3) and m.group(3).startswith("hour") or re.search(r"\d+\s*hours?$", low):
            minutes *= 60
        return Quick("focus", {"minutes": min(minutes, 240)})
    m = re.match(r"^how many (?:days|weeks) (?:until|till|to|before|left (?:until|till|for))\s+(.+)$|"
                 r"^how (?:long|far) (?:until|till|is it (?:until|till|to))\s+(.+)$", low)
    if m:
        return Quick("days_until", {"what": (m.group(1) or m.group(2)).strip()})
    m = re.match(r"^what day (?:of the week )?(?:is|was|will be|will it be on|is it on)\s+(.+)$", low)
    if m and m.group(1) not in ("it", "it today", "today", "tomorrow"):
        return Quick("weekday", {"what": m.group(1).strip()})
    m = re.match(rf"^(?:convert\s+|how much is\s+|what(?:'s| is)\s+)?{_NUM}\s*([^\d]+?)\s+(?:in|to|into|in terms of)\s+"
                 r"([^\d]+?)$", low)
    if m:
        amount = float(m.group(1).replace(",", ""))
        src, dst = m.group(2).strip(), m.group(3).strip()
        if currency_code(src) and currency_code(dst):
            return Quick("currency", {"amount": amount, "from": currency_code(src), "to": currency_code(dst)})
        if convert_units(amount, src, dst) is not None:
            return Quick("units", {"amount": amount, "from": src, "to": dst})
    m = re.match(r"^(?:what(?:'s| is)|calculate|compute|how much is|whats)\s+(.+)$", low)
    expression = m.group(1) if m else low
    if re.search(r"\d", expression):
        try:
            return Quick("math", {"expression": expression, "value": calculate(expression)})
        except ValueError:
            return None
    return None


def answer(q: Quick, today: date | None = None, client=None, rng: random.Random | None = None) -> str:
    """The spoken answer. Currency needs the network; everything else is local."""
    today = today or date.today()
    rng = rng or random.Random()
    a = q.args
    if q.kind == "coin":
        return rng.choice(["Heads.", "Tails."])
    if q.kind == "dice":
        rolls = [rng.randint(1, max(2, a["sides"])) for _ in range(max(1, min(a["count"], 10)))]
        return f"You rolled {rolls[0]}." if len(rolls) == 1 else \
            f"You rolled {', '.join(map(str, rolls))}: {sum(rolls)} in total."
    if q.kind == "math":
        return f"That's {say_number(a['value'])}."
    if q.kind == "units":
        value = convert_units(a["amount"], a["from"], a["to"])
        return f"{say_number(a['amount'])} {a['from']} is {say_number(round(value, 4))} {a['to']}."
    if q.kind == "currency":
        value = convert_currency(a["amount"], a["from"], a["to"], client)
        return f"{say_number(a['amount'])} {a['from']} is about {say_number(round(value, 2))} {a['to']}."
    if q.kind in ("days_until", "weekday"):
        target = parse_day(a["what"], today)
        if not target:
            raise ValueError(f"I don't know when {a['what']} is.")
        if q.kind == "weekday":
            return f"{target:%d %B %Y} is a {target:%A}."
        days = (target - today).days
        return "That's today!" if days == 0 else f"{days} day{'s' if days != 1 else ''} until {a['what']}, " \
                                                 f"on {target:%A %d %B}."
    if q.kind == "focus":
        return f"Focus for {a['minutes']} minutes. I'll tell you when to take a break."
    raise ValueError(q.kind)


def focus_plan(minutes: int, now: datetime) -> list[tuple[datetime, str]]:
    """Reminders for a focus block: halfway (if long) and the end with a break suggestion."""
    from datetime import timedelta

    plan = []
    if minutes >= 50:
        plan.append((now + timedelta(minutes=minutes // 2), "Halfway through your focus session. Keep going."))
    rest = 5 if minutes <= 30 else 10 if minutes <= 60 else 15
    plan.append((now + timedelta(minutes=minutes), f"Focus session done. Take a {rest} minute break."))
    return plan
