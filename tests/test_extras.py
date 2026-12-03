"""Weather, news, notes, timers, alarms and media (no network: HTTP is faked)."""

from datetime import datetime

import pytest

from friday.assistant import extras
from friday.assistant.intent import parse_rules

NOW = datetime(2026, 12, 2, 22, 0)


class FakeResponse:
    def __init__(self, data=None, content=b""):
        self._data, self.content = data, content

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


class FakeClient:
    def __init__(self, routes):
        self.routes, self.urls = routes, []

    def get(self, url):
        self.urls.append(url)
        for key, response in self.routes.items():
            if key in url:
                return response
        raise AssertionError(url)


FORECAST = {
    "current": {"temperature_2m": 24.4, "apparent_temperature": 28.1, "weather_code": 2},
    "daily": {"time": ["2026-12-02", "2026-12-03"], "weather_code": [2, 61], "temperature_2m_max": [29.6, 26.0],
              "temperature_2m_min": [17.2, 18.0], "precipitation_probability_max": [10, 70]},
}


def weather_client():
    return FakeClient({"geocoding-api": FakeResponse({"results": [{"latitude": 18.5, "longitude": 73.8,
                                                                   "name": "Pune"}]}),
                       "api.open-meteo.com": FakeResponse(FORECAST)})


def test_weather_now_and_tomorrow():
    client = weather_client()
    now = extras.weather("pune", client=client, now=NOW)
    assert now == "It's 24 degrees and partly cloudy in Pune, feels like 28. Today 17 to 30."
    tomorrow = extras.weather("pune", datetime(2026, 12, 3, 9), client=weather_client(), now=NOW)
    assert tomorrow == "Tomorrow in Pune: light rain, 18 to 26 degrees, 70% chance of rain."


def test_weather_needs_a_place(monkeypatch):
    from friday.config import config

    monkeypatch.setitem(config, "assistant", {**config.get("assistant", {}), "location": ""})
    with pytest.raises(extras.ExtrasError, match="Which city"):
        extras.weather(None)
    unknown = FakeClient({"geocoding-api": FakeResponse({"results": []})})
    with pytest.raises(extras.ExtrasError, match="couldn't find"):
        extras.weather("Atlantis", client=unknown)


RSS = b"""<rss><channel><item><title>Budget passed in parliament - The Hindu</title></item>
<item><title>India win the series - ESPN</title></item><item><title>India win the series - ESPN</title></item>
</channel></rss>"""


def test_headlines():
    client = FakeClient({"news.google.com": FakeResponse(content=RSS)})
    assert extras.headlines(client=client) == ["Budget passed in parliament", "India win the series"]
    extras.headlines("cricket", client=client)
    assert "search?q=cricket" in client.urls[-1]


def test_notes_round_trip(tmp_path):
    path = tmp_path / "notes.jsonl"
    extras.add_note("my locker code is 4512", path)
    extras.add_note("I parked the car on level 3, spot B12", path)
    assert [n.text for n in extras.find_notes("my locker", path)] == ["my locker code is 4512"]
    assert "level 3" in extras.find_notes("my car", path)[0].text
    assert extras.forget_notes("locker", path) == 1
    assert [n.text for n in extras.all_notes(path)] == ["I parked the car on level 3, spot B12"]


def test_timers_and_alarms():
    assert extras.timer_label(5) == "5 minute timer"
    assert extras.timer_label(90) == "1 hour 30 minute timer"
    assert extras.alarm_time(datetime(2026, 12, 2, 7, 0), now=NOW) == datetime(2026, 12, 3, 7, 0)


def test_play_urls():
    assert extras.play_url("lofi beats") == "https://www.youtube.com/results?search_query=lofi+beats"
    assert extras.play_url("arijit singh", "spotify") == "spotify:search:arijit+singh"


@pytest.mark.parametrize("said,kind", [
    ("what's the weather", "weather"), ("what's the weather in Pune tomorrow", "weather"),
    ("will it rain tomorrow", "weather"), ("do I need an umbrella", "weather"),
    ("what's the news", "news"), ("news about cricket", "news"),
    ("remember that my locker code is 4512", "note_add"), ("where did I park my car", "note_find"),
    ("forget about the locker code", "note_forget"), ("set a timer for 10 minutes", "timer"),
    ("set a 5 minute timer", "timer"), ("wake me up at 7am", "alarm"), ("pause", "media"), ("next song", "media"),
    ("play arijit singh on spotify", "play"), ("remember to buy milk", "todo"),
    ("remind me to call mom at 6pm", "remind"),
])
def test_everyday_requests(said, kind):
    assert parse_rules(said, now=NOW).kind == kind


def test_handlers(tmp_path, monkeypatch):
    from friday.assistant import cli as assistant_cli
    from friday.assistant.service import Assistant
    from friday.assistant.store import AssistantStore
    from friday.web import safety

    monkeypatch.setattr(extras, "NOTES_PATH", tmp_path / "notes.jsonl")
    store = AssistantStore(tmp_path / "a.db")
    monkeypatch.setattr(assistant_cli, "_assistant", lambda: Assistant(store, calendar=None))
    run = assistant_cli.run_intent

    run(parse_rules("remember that the wifi password is tiger42"), "")
    run(parse_rules("set a timer for 10 minutes"), "")
    run(parse_rules("wake me up at 7am"), "")
    texts = sorted(r.text for r in store.list_reminders())
    assert texts == ["Alarm: time to wake up", "Your 10 minute timer is done"]
    previous = safety.set_confirmer(lambda q: "wifi" in q)
    try:
        run(parse_rules("forget the note about wifi"), "")
    finally:
        safety.set_confirmer(previous)
    assert extras.all_notes() == []
    launched = []
    monkeypatch.setattr("friday.desktop._launch", launched.append)
    monkeypatch.setattr(extras, "youtube_first_video", lambda q: ("https://www.youtube.com/watch?v=abcdefghijk", q))
    run(parse_rules("play lofi music"), "")
    assert launched == ["https://www.youtube.com/watch?v=abcdefghijk"]  # the video itself, so it plays
    monkeypatch.setattr(extras, "youtube_first_video", lambda q: None)
    run(parse_rules("play lofi music"), "")
    assert launched[-1] == "https://www.youtube.com/results?search_query=lofi+music"
    store.close()


def test_play_on_spotify_without_the_app(monkeypatch):
    from friday.assistant import actions

    monkeypatch.setattr(actions, "spotify_track", lambda q: None)  # no track found online
    monkeypatch.setattr(extras, "spotify_app", lambda: False)
    target, said = extras.play("blinding lights", "spotify")
    assert target == "https://open.spotify.com/search/blinding%20lights" and "Spotify's search" in said
    monkeypatch.setattr(extras, "spotify_app", lambda: True)
    assert extras.play("blinding lights", "spotify")[0] == "spotify:search:blinding+lights"
