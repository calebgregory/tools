import json
import subprocess
import typing as ty

import pytest
from tools import claude


def _claude_answers(monkeypatch: pytest.MonkeyPatch, *stdouts: str) -> list[list[str]]:
    """Stands in for the `claude` command; the command lines it was run with."""
    commands: list[list[str]] = []
    remaining = iter(stdouts)

    def run(command: list[str], **_kwargs: ty.Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=next(remaining), stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return commands


def _stdout(structured_output: ty.Any = None, **overrides: ty.Any) -> str:
    result = {"type": "result", "structured_output": structured_output, "total_cost_usd": 0.5, **overrides}
    return json.dumps(result)


def _number(answer: dict[str, ty.Any]) -> int:
    if answer["n"] < 0:
        raise claude.IncompleteAnswer("negative")
    return int(answer["n"])


def test_claude_gets_no_tools_or_settings_unless_the_caller_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands = _claude_answers(monkeypatch, _stdout({"n": 1}))

    claude.ask("p", system_prompt="s", schema={}, model="m", parse=_number)

    assert "--tools||--setting-sources||--strict-mcp-config" in "|".join(commands[0])


@pytest.mark.parametrize(
    "unusable",
    ["not json", _stdout(None), _stdout({"n": 1}, is_error=True), _stdout({"n": -1})],
    ids=["not json", "no answer", "error", "refused by parse"],
)
def test_asks_again_after_an_unusable_answer(unusable: str, monkeypatch: pytest.MonkeyPatch) -> None:
    commands = _claude_answers(monkeypatch, unusable, _stdout({"n": 7}))

    answer = claude.ask("p", system_prompt="s", schema={}, model="m", parse=_number)

    assert answer.value == 7
    assert len(commands) == 2


def test_the_cost_covers_every_attempt(monkeypatch: pytest.MonkeyPatch) -> None:
    _claude_answers(monkeypatch, _stdout({"n": -1}), _stdout({"n": 7}))

    answer = claude.ask("p", system_prompt="s", schema={}, model="m", parse=_number)

    assert answer == claude.Answer(7, cost_usd=1.0)


def test_giving_up_does_not_repeat_the_prompt_or_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _claude_answers(monkeypatch, *[_stdout(None, result="you said secret")] * 3)

    with pytest.raises(RuntimeError) as raised:
        claude.ask("secret", system_prompt="s", schema={}, model="m", parse=_number)

    assert "secret" not in str(raised.value)


def _message(role: str, *blocks: dict[str, ty.Any]) -> str:
    return json.dumps({"type": role, "message": {"role": role, "content": list(blocks)}})


def test_tool_calls_come_with_what_each_tool_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    stdout = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init"}),
            _message(
                "assistant",
                {"type": "text", "text": "Looking."},
                {"type": "tool_use", "id": "a", "name": "search", "input": {"q": "x"}},
                {"type": "tool_use", "id": "b", "name": "send", "input": {}},
            ),
            _message(
                "user",
                {"type": "tool_result", "tool_use_id": "b", "content": "not granted", "is_error": True},
                {"type": "tool_result", "tool_use_id": "a", "content": [{"type": "text", "text": "hit"}]},
            ),
            _stdout({"n": 1}),
        ]
    )
    _claude_answers(monkeypatch, stdout)

    answer = claude.ask("p", system_prompt="s", schema={}, model="m", parse=_number)

    assert answer.tool_calls == (
        claude.ToolCall("search", {"q": "x"}, ("hit",), failed=False),
        claude.ToolCall("send", {}, ("not granted",), failed=True),
    )


def test_a_tool_call_nothing_answered_is_kept_as_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    use = {"type": "tool_use", "id": "a", "name": "search", "input": {"q": "x"}}
    _claude_answers(monkeypatch, "\n".join([_message("assistant", use), _stdout({"n": 1})]))

    answer = claude.ask("p", system_prompt="s", schema={}, model="m", parse=_number)

    assert answer.tool_calls == (claude.ToolCall("search", {"q": "x"}, (), failed=True),)


def test_an_answer_from_a_run_that_failed_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:
    failed = subprocess.CompletedProcess([], 3, stdout=_stdout({"n": 1}), stderr="secret")
    monkeypatch.setattr(subprocess, "run", lambda *_args, **_kwargs: failed)

    with pytest.raises(RuntimeError, match="exited with status 3") as raised:
        claude.ask("p", system_prompt="s", schema={}, model="m", parse=_number)

    assert "secret" not in str(raised.value)
