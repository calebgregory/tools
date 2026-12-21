import contextlib
import datetime as dt
import http.client
import http.server
import json
import threading
import typing as ty
from pathlib import Path

import pytest
from tools.morning_brief import server

from .shared import MADE_AT

_TOKEN: ty.Final = "the-token"
_PAGE: ty.Final = f"<html>{server.TOKEN_SLOT}</html>"


class _Checks:
    def __init__(self, refusal: str = "") -> None:
        self.calls: list[tuple[dt.datetime, int, bool]] = []
        self.refusal = refusal

    def __call__(self, *, made_at: dt.datetime, number: int, checked: bool) -> None:
        if self.refusal:
            raise server.Refused(self.refusal)
        self.calls.append((made_at, number, checked))


class _Running(ty.NamedTuple):
    port: int
    checks: _Checks

    def request(
        self,
        method: str,
        path: str,
        *,
        host: str = "",
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> tuple[int, str, http.client.HTTPMessage]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest(method, path, skip_host=True)
        connection.putheader("Host", host or f"127.0.0.1:{self.port}")
        for name, value in (headers or {}).items():
            connection.putheader(name, value)
        connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body)
        response = connection.getresponse()
        return response.status, response.read().decode(), response.headers

    def check(
        self, *, origin: str = "", token: str = _TOKEN, body: dict[str, ty.Any] | None = None
    ) -> tuple[int, str, http.client.HTTPMessage]:
        payload = body if body is not None else {"made_at": MADE_AT.isoformat(), "checked": True}
        headers = {
            "Origin": origin or f"http://127.0.0.1:{self.port}",
            "X-Brief-Token": token,
            "Content-Type": "application/json",
        }
        return self.request("POST", "/items/3", headers=headers, body=json.dumps(payload).encode())


@contextlib.contextmanager
def _running(tmp_path: Path, checks: _Checks) -> ty.Iterator[_Running]:
    latest = tmp_path / "latest.html"
    latest.write_text(_PAGE)
    httpd = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    port = httpd.server_address[1]
    httpd.RequestHandlerClass = server._handler(latest, port, _TOKEN, checks)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield _Running(port, checks)
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_the_page_it_shows_carries_the_token(tmp_path: Path) -> None:
    with _running(tmp_path, _Checks()) as running:
        status, page, headers = running.request("GET", "/")

    assert status == 200
    assert f'<meta name="brief-token" content="{_TOKEN}">' in page
    assert headers["Content-Security-Policy"] == "frame-ancestors 'none'"
    assert headers["X-Frame-Options"] == "DENY"


def test_a_check_from_the_page_is_made(tmp_path: Path) -> None:
    with _running(tmp_path, _Checks()) as running:
        status, _, _ = running.check()

    assert status == 200
    assert running.checks.calls == [(MADE_AT, 3, True)]


@pytest.mark.parametrize(
    ("origin", "token"),
    [("https://example.com", _TOKEN), ("", "a-guess")],
    ids=["another website", "a page from before a restart"],
)
def test_a_check_from_elsewhere_is_refused(origin: str, token: str, tmp_path: Path) -> None:
    with _running(tmp_path, _Checks()) as running:
        status, _, _ = running.check(origin=origin, token=token)

    assert status == 403
    assert running.checks.calls == []


def test_a_request_under_another_hosts_name_gets_neither_page_nor_check(tmp_path: Path) -> None:
    """A website that points its own name at 127.0.0.1 (DNS rebinding) would send its own name as the host."""
    with _running(tmp_path, _Checks()) as running:
        rebound = f"attacker.example:{running.port}"
        page_status, page, _ = running.request("GET", "/", host=rebound)
        check_status, _, _ = running.request(
            "POST",
            "/items/3",
            host=rebound,
            headers={"Origin": f"http://{rebound}", "X-Brief-Token": _TOKEN},
            body=json.dumps({"made_at": MADE_AT.isoformat(), "checked": True}).encode(),
        )

    assert (page_status, check_status) == (421, 421)
    assert _TOKEN not in page
    assert running.checks.calls == []


def test_a_refusal_is_shown_on_the_page(tmp_path: Path) -> None:
    with _running(tmp_path, _Checks(refusal="a newer brief has been made; reload the page")) as running:
        status, body, _ = running.check()

    assert (status, json.loads(body)) == (409, {"error": "a newer brief has been made; reload the page"})


@pytest.mark.parametrize(
    "body",
    [{"made_at": "yesterday", "checked": True}, {"made_at": MADE_AT.isoformat(), "checked": "yes"}, {}],
    ids=["a time that isn't one", "checked isn't true or false", "nothing"],
)
def test_a_check_that_cannot_be_read_is_refused(body: dict[str, ty.Any], tmp_path: Path) -> None:
    with _running(tmp_path, _Checks()) as running:
        status, _, _ = running.check(body=body)

    assert status == 400
    assert running.checks.calls == []


def test_answers_only_while_it_listens(tmp_path: Path) -> None:
    with _running(tmp_path, _Checks()) as running:
        while_running = server.answers(running.port)

    assert while_running
    assert not server.answers(running.port)


def test_another_program_on_the_port_is_not_taken_for_it() -> None:
    other = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    thread = threading.Thread(target=other.serve_forever, daemon=True)
    thread.start()
    try:
        answered = server.answers(other.server_address[1])
    finally:
        other.shutdown()
        other.server_close()

    assert not answered
