"""Saying "Friday" while she talks or works interrupts her."""

import threading
import time

from friday.voice.cli import _is_echo
from friday.voice.session import Conversation
from friday.voice.speech import STOP


class Recorder:
    name = "test"

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def test_echo_of_her_own_voice_is_ignored():
    assert _is_echo("Friday the current champion is Roman Reigns", "Boss, the current champion is Roman Reigns.")
    assert not _is_echo("Friday stop and play some music", "Boss, the current champion is Roman Reigns.")


def test_interrupt_drops_the_running_request():
    speaker = Recorder()
    started = threading.Event()

    def slow(command, say):
        started.set()
        time.sleep(1.5)
        return "the old answer"

    convo = Conversation(speaker, handler=slow)
    threading.Timer(0.3, convo.interrupt.set).start()
    t0 = time.monotonic()
    assert convo.take("tell me a long story")
    assert time.monotonic() - t0 < 1.2  # came back without waiting for the old request
    assert "the old answer" not in speaker.said


def test_stop_silences_replies_until_the_next_request():
    speaker = Recorder()
    convo = Conversation(speaker, handler=lambda c, say: "new answer")
    STOP.set()
    convo.reply("should not be heard")
    assert speaker.said == []
    convo.take("what time is it")  # a new request clears it
    assert speaker.said == ["new answer"]
