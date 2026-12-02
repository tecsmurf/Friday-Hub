"""Finding files, computer status and looking at the screen."""

import asyncio
import os
import time

import pytest

from friday import desktop
from friday.assistant.intent import parse_rules


def test_find_files_by_words_and_kind(tmp_path):
    docs = tmp_path / "Documents"
    (docs / "old").mkdir(parents=True)
    (tmp_path / "node_modules").mkdir()
    old = docs / "old" / "Resume_2024.pdf"
    new = docs / "resume-final.pdf"
    old.write_text("x")
    new.write_text("x")
    os.utime(old, (time.time() - 1000, time.time() - 1000))
    (docs / "resume notes.docx").write_text("x")
    (tmp_path / "node_modules" / "resume.pdf").write_text("x")
    assert desktop.find_files("my resume pdf", roots=[tmp_path]) == [new, old]
    assert desktop.find_files("resume", roots=[tmp_path])[0].name in ("resume notes.docx", "resume-final.pdf")
    assert desktop.find_files("the file", roots=[tmp_path]) == []


def test_computer_status_mentions_disk():
    assert "gigabytes free" in desktop.computer_status()


def test_describe_screen_sends_the_image_to_local_ollama():
    sent = []

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": "A Python error: list index out of range."}}

    class Client:
        async def post(self, url, json):
            sent.append((url, json))
            return Response()

    answer = asyncio.run(desktop.describe_screen("What does this error say?", png=b"PNG", client=Client()))
    assert answer == "A Python error: list index out of range."
    url, payload = sent[0]
    assert url.endswith("/api/chat") and payload["messages"][0]["images"] == ["UE5H"]
    assert payload["model"] == desktop.vision_model()


def test_missing_vision_model_is_explained():
    class Response:
        status_code = 404

    class Client:
        async def post(self, url, json):
            return Response()

    with pytest.raises(desktop.DesktopError, match="ollama pull"):
        asyncio.run(desktop.describe_screen("hi", png=b"x", client=Client()))


@pytest.mark.parametrize("said,kind,title", [
    ("find my resume pdf", "find_file", "resume pdf"), ("where is my passport scan", "find_file", "passport scan"),
    ("how's my battery", "pc_status", ""), ("how much disk space do I have", "pc_status", ""),
    ("what's on my screen", "screen", "what's on my screen"), ("explain this error", "screen", "explain this error"),
    ("find me a free slot for 2 hours", "free", ""), ("find out about solar panels", "research", "solar panels"),
])
def test_pc_requests(said, kind, title):
    intent = parse_rules(said)
    assert (intent.kind, intent.title) == (kind, title)


def test_open_falls_back_to_a_file(monkeypatch, tmp_path):
    from friday.assistant import cli as assistant_cli

    pdf = tmp_path / "resume.pdf"
    pdf.write_text("x")
    launched = []
    monkeypatch.setattr(desktop, "resolve", lambda name: (_ for _ in ()).throw(desktop.DesktopError("no app")))
    monkeypatch.setattr(desktop, "search_roots", lambda: [tmp_path])
    monkeypatch.setattr(desktop, "_launch", launched.append)
    assistant_cli.do_open_app("resume pdf")
    assert launched == [str(pdf)]
