"""Friday's local agent team: picking an agent, the tool loop, and safety."""

import asyncio

import pytest

from friday.agents import team


@pytest.mark.parametrize("task,agent", [
    ("update yourself like take charge on the internet and learn from that", "research"),
    ("fix the bug in my friday hub project readme", "coding"),
    ("open spotify and set the volume to 30", "desktop"),
    ("what follow ups do I owe on email", "mail"),
    ("remind me to call mom at 6pm and add buy milk to my todos", "planner"),
])
def test_pick_agent_by_keywords(task, agent):
    assert team.pick_agent(task) == agent


def test_unclear_requests_go_to_general(monkeypatch):
    from friday.models import router

    async def broken(**kwargs):
        raise RuntimeError("no model")

    monkeypatch.setattr(router, "chat", broken)
    assert team.pick_agent("tell me a joke") == "general"


def test_tool_loop_runs_tools_then_answers(monkeypatch):
    replies = iter([
        {"content": "", "tool_calls": [{"function": {"name": "recall", "arguments": {"query": "wifi"}}}]},
        {"content": "<think>x</think>Your wifi is **hunter2**."},
    ])
    seen = []

    async def fake_chat(messages, tools):
        seen.append(messages[-1])
        return next(replies)

    monkeypatch.setattr(team, "_chat_tools", fake_chat)
    monkeypatch.setitem(team.TOOLS, "recall", team.Tool("recall", "", {"query": ("string", "")},
                                                        lambda query: f"wifi password is hunter2 ({query})"))
    result = asyncio.run(team.run_agent("what's my wifi password", "general"))
    assert result.answer == "Your wifi is hunter2."
    assert result.steps == ["recall(query=wifi)"]
    assert seen[-1]["role"] == "tool" and "hunter2" in seen[-1]["content"]


def test_agent_cannot_use_another_agents_tools(monkeypatch):
    replies = iter([
        {"content": "", "tool_calls": [{"function": {"name": "write_file", "arguments": {"path": "x", "content": "y"}}}]},
        {"content": "Okay."},
    ])

    async def fake_chat(messages, tools):
        return next(replies)

    monkeypatch.setattr(team, "_chat_tools", fake_chat)
    result = asyncio.run(team.run_agent("write a file", "general"))
    assert result.steps == []  # the general agent has no write_file


def test_clean_drops_leaked_reasoning():
    assert team._clean("thinking about it...</think> Hello boss!") == "Hello boss!"


def test_secret_files_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(team, "_roots", lambda: [tmp_path])
    (tmp_path / ".env").write_text("KEY=1")
    with pytest.raises(PermissionError):
        team._safe_path(str(tmp_path / ".env"))
    with pytest.raises(PermissionError):
        team._safe_path("C:/Windows/System32/drivers/etc/hosts")


def test_write_file_asks_first(tmp_path, monkeypatch):
    from friday.web import safety

    monkeypatch.setattr(team, "_roots", lambda: [tmp_path])
    monkeypatch.setattr(safety, "ask_user", lambda q: False)
    out = team.write_file(str(tmp_path / "a.txt"), "hi")
    assert "said no" in out and not (tmp_path / "a.txt").exists()
    monkeypatch.setattr(safety, "ask_user", lambda q: True)
    team.write_file(str(tmp_path / "a.txt"), "hi")
    assert (tmp_path / "a.txt").read_text() == "hi"


def test_cli_hints_are_not_mistaken_for_results():
    assert team._drop_cli_hints('  No todos. Add one with: friday todo add "buy milk" --due friday') == "No todos."
    assert team._drop_cli_hints("  You have 2 todos: buy milk; call mom.") == "You have 2 todos: buy milk; call mom."


def test_untrusted_model_guesses_are_dropped():
    from friday.assistant.intent import Intent, _plausible

    assert not _plausible(Intent("note_add", "about myself"), "make a notepad file on desktop and write about yourself")
    assert not _plausible(Intent("web_search", "wwe champion"), "can you tell me who is the current wwe champion")
    assert _plausible(Intent("web_search", "laptops"), "google the best laptop under 60000")
    assert _plausible(Intent("note_add", "wifi is abc"), "remember that the wifi is abc")


def test_questions_get_answers_not_links():
    from friday.assistant.cli import wants_answer

    assert wants_answer("Can you tell me who is the current world heavyweight champion in WWE")
    assert not wants_answer("search for cheap flights to goa")


def test_create_file_never_overwrites_without_asking(tmp_path, monkeypatch):
    from friday.web import safety

    monkeypatch.setattr(team, "special_folder", lambda folder: tmp_path)
    assert "Saved" in team.create_file("About Friday", "I am Friday.")
    assert (tmp_path / "About Friday.txt").read_text() == "I am Friday."
    monkeypatch.setattr(safety, "ask_user", lambda q: False)
    assert "said no" in team.create_file("About Friday.txt", "new")
    assert (tmp_path / "About Friday.txt").read_text() == "I am Friday."
