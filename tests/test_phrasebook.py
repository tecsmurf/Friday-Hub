"""One phrase per feature, so a new rule can't quietly steal another feature's phrasing.

None means the rules should stay out of it and let the AI model decide.
"""

from datetime import datetime

import pytest

from friday.assistant.intent import parse_rules

PHRASES = {
 "remind me to call mom at 6pm": "remind", "book dentist tomorrow at 3pm": "schedule", "add todo buy milk": "todo",
 "what's on tomorrow": "agenda", "good morning": "briefing", "what time is it": "clock",
 "cancel my dentist appointment": "cancel", "mark buy milk as done": "done", "when am i free tomorrow": "free",
 "what's the weather in pune": "weather", "what's the news": "news", "remember that my locker code is 4512": "note_add",
 "set a 10 minute timer": "timer", "wake me up at 7am": "alarm", "play lofi music": "play", "pause": "media",
 "open spotify": "open_app", "lock my computer": "system", "volume up": "system",
 "send a whatsapp to mom saying i'll be late": "message", "check my email": "message",
 "summarize my clipboard": "clipboard", "plan my day": "plan_day", "find my resume pdf": "find_file",
 "how's my battery": "pc_status", "what's on my screen": "screen", "what can you do": "help",
 "show my reminders": "list_reminders", "what's my next meeting": "next_event",
 "add eggs to my shopping list": "list_add", "call mom": "dial", "close chrome": "close_app",
 "what's 12 times 8": "quick", "100 euros in rupees": "quick", "i spent 200 on lunch": "expense",
 "mom's birthday is on 5 march": "occasion", "how was my day": "recap", "snooze": "snooze",
 "start a stopwatch": "stopwatch", "log my workout": "habit", "research best budget monitors": "research",
 "book 2 tickets for dune tonight": "ticket", "thank you": "smalltalk", "who wrote hamlet?": None,
 "what's the price of gold": "web_search", "in my website project, fix the header": "agent_task",
 "every weekday at 8am brief me": "automate", "turn on dark mode": "system", "take a screenshot": "system",
 "how many days until diwali": "quick", "remind me every day at 9pm to take pills": "remind",
 "what is love": None, "close the deal with acme": None,
 "open my downloads": "open_app", "what's my todo list": "list_todos", "set volume to 30": "set_volume",
 "shut down": "power", "read me the article on bbc.com": "web_task", "how was my week": "recap",
 "what's my workout streak": "habit", "how much did i spend this week": "expense",
 "i finished the report": "done", "log out of gmail": None, "track my order on amazon": None,
}


@pytest.mark.parametrize("text, kind", list(PHRASES.items()))
def test_phrasebook(text, kind):
    intent = parse_rules(text, now=datetime(2026, 12, 2, 10))
    assert (intent.kind if intent else None) == kind
