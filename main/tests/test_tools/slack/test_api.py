import io
import subprocess
import time
import typing as ty

import pytest
import requests

from tools.slack import api


def _session(*, api_url: str = "https://acme.slack.com/") -> api.Session:
    return api.Session(api_url=api_url, user_id="U1", token="xoxc-1", cookie="xoxd-1")


def test_call_refuses_a_method_that_writes() -> None:
    with pytest.raises(ValueError, match="chat.postMessage"):
        api.call(_session(), ty.cast(api.ReadMethod, "chat.postMessage"), channel="C1", text="hi")


def test_a_session_does_not_show_its_secrets() -> None:
    assert "xox" not in repr(_session())


@pytest.mark.parametrize(
    "api_url",
    [
        "",
        "http://acme.slack.com/",
        "https://slack.com.evil.test/",
        "https://evilslack.com/",
        "https://acme.slack.com/api/chat.postMessage?x=",
        "https://acme.slack.com/?x=",
        "https://acme.slack.com/#",
        "https://me@acme.slack.com/",
        "https://acme.slack.com:8443/",
    ],
)
def test_the_session_goes_only_to_slack_over_https(api_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _answer_in_turn(monkeypatch)

    with pytest.raises(ValueError, match="slack.com"):
        api.call(_session(api_url=api_url), "users.info", user="U1")

    assert requested == []


def _answer(
    status_code: int, *, body: bytes = b"{}", headers: dict[str, str] | None = None
) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response.raw = io.BytesIO(body)
    response.headers.update(headers or {})
    return response


def _answer_in_turn(monkeypatch: pytest.MonkeyPatch, *answers: requests.Response) -> list[str]:
    """Stands in for the network, below `requests`' own handling of redirects; the URLs asked for."""
    requested: list[str] = []
    remaining = iter(answers)

    def send(
        _adapter: requests.adapters.HTTPAdapter, request: requests.PreparedRequest, **_kwargs: ty.Any
    ) -> requests.Response:
        requested.append(str(request.url))
        answer = next(remaining)
        answer.request, answer.url = request, str(request.url)
        return answer

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return requested


def test_a_redirect_is_refused_without_a_second_request(monkeypatch: pytest.MonkeyPatch) -> None:
    requested = _answer_in_turn(
        monkeypatch,
        _answer(302, headers={"Location": "https://elsewhere.test/"}),
        _answer(200, body=b'{"ok": true}'),
    )

    with pytest.raises(api.SlackError, match="HTTP 302"):
        api.call(_session(), "users.info", user="U1")

    assert requested == ["https://acme.slack.com/api/users.info"]


def test_waits_as_long_as_slack_asks_then_tries_again(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)
    _answer_in_turn(
        monkeypatch, _answer(429, headers={"Retry-After": "7"}), _answer(200, body=b'{"ok": true}')
    )

    body = api.call(_session(), "users.info", user="U1")

    assert body == {"ok": True}
    assert waits == [7.0]


def test_an_unfamiliar_error_from_slack_is_not_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    _answer_in_turn(monkeypatch, _answer(200, body=b'{"ok": false, "error": "bad token xoxc-1"}'))

    with pytest.raises(api.SlackError) as raised:
        api.call(_session(), "users.info", user="U1")

    assert str(raised.value) == "users.info: unknown error"


@pytest.mark.parametrize("returncode, stdout", [(1, ""), (0, "xoxc-1 is not json"), (0, "{}")])
def test_a_failed_export_does_not_repeat_its_output(
    returncode: int, stdout: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    done = subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="oops xoxc-1")
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: done)

    with pytest.raises(api.SlackError) as raised:
        api.load_session()

    assert "xoxc" not in str(raised.value)
    assert raised.value.__suppress_context__ or raised.value.__context__ is None
