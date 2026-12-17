"""Ask headless Claude Code for one structured answer, on the user's own login."""

import json
import subprocess
import tempfile
import typing as ty

NO_ACCESS: ty.Final = ("--tools", "", "--setting-sources", "", "--strict-mcp-config")
"""Claude can use nothing and reads none of the user's settings, so text in the prompt can't make it act."""

_TIMEOUT_SECONDS: ty.Final = 300
_MAX_ATTEMPTS: ty.Final = 3


class ToolCall(ty.NamedTuple):
    name: str
    input: dict[str, ty.Any]
    texts: tuple[str, ...]
    """What the tool returned, a text per block."""
    failed: bool
    """The tool reported an error, Claude wasn't allowed to call it, or nothing says what came of it."""


class Answer[T](ty.NamedTuple):
    value: T
    cost_usd: float
    """Of every attempt, at API prices; a Claude plan is not billed this."""
    tool_calls: tuple[ToolCall, ...] = ()
    """In the order Claude made them, from the attempt that gave `value`."""


class IncompleteAnswer(RuntimeError):
    """Raised by a `parse` function to have Claude asked again. Its text is shown, so keep the prompt out."""


def _texts(content: ty.Any) -> tuple[str, ...]:
    blocks = [content] if isinstance(content, str) else content or []
    return tuple(b if isinstance(b, str) else b.get("text", "") for b in blocks)


def _tool_calls(events: ty.Sequence[dict[str, ty.Any]]) -> tuple[ToolCall, ...]:
    blocks = [
        block
        for event in events
        if event.get("type") in ("assistant", "user")
        and isinstance(content := event["message"]["content"], list)
        for block in content
    ]
    result_by_id = {b["tool_use_id"]: b for b in blocks if b.get("type") == "tool_result"}
    return tuple(
        ToolCall(
            use["name"],
            use["input"],
            _texts(result.get("content")),
            failed=not result or bool(result.get("is_error")),
        )
        for use in blocks
        if use.get("type") == "tool_use"
        for result in [result_by_id.get(use["id"], {})]
    )


def ask[T](
    prompt: str,
    *,
    system_prompt: str,
    schema: dict[str, ty.Any],
    model: str,
    parse: ty.Callable[[dict[str, ty.Any]], T],
    access: ty.Sequence[str] = NO_ACCESS,
    timeout_seconds: float = _TIMEOUT_SECONDS,
    max_attempts: int = _MAX_ATTEMPTS,
) -> Answer[T]:
    """`parse` turns an answer that fits `schema` into the value. `access` is the command-line flags that
    say which tools, settings and MCP servers Claude gets."""
    command = [
        *("claude", "--print", "--model", model, *access, "--no-session-persistence"),
        *("--system-prompt", system_prompt, "--json-schema", json.dumps(schema)),
        *("--output-format", "stream-json", "--verbose"),  # the only format that has the tool results
    ]
    cost_usd, failure = 0.0, ""
    for _ in range(max_attempts):
        try:
            done = subprocess.run(
                command,
                check=False,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=tempfile.gettempdir(),
            )
            events = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
            answer: dict[str, ty.Any] = next((e for e in events if e.get("type") == "result"), {})
            cost_usd += float(answer.get("total_cost_usd") or 0)
            if done.returncode:
                raise IncompleteAnswer(f"claude exited with status {done.returncode}")
            structured = answer.get("structured_output")
            if answer.get("is_error") or not isinstance(structured, dict):
                raise IncompleteAnswer("no structured answer")  # its text could repeat the prompt
            return Answer(parse(structured), cost_usd, _tool_calls(events))
        except IncompleteAnswer as error:
            failure = str(error)
        except (json.JSONDecodeError, subprocess.TimeoutExpired) as error:
            failure = type(error).__name__  # these carry the prompt or the output
    raise RuntimeError(f"Claude gave no usable answer after {max_attempts} attempts: {failure}")
