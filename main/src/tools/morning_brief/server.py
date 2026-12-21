"""A server on this Mac that shows the latest page with a checkbox on each item, and takes each check.

It answers only on 127.0.0.1, and takes a check only from its own page. Any website open in the browser can
send a request to a local port, so a check must carry the page's origin and a token that only a page the
server showed holds. The token is made when the server starts and is never written to disk, so a page opened
as a file has none and shows no checkboxes. A request that names another host is refused, so a website
can't reach the server under a name of its own (DNS rebinding) and read the token from the page.
"""

import datetime as dt
import hmac
import http.client
import http.server
import json
import logging
import re
import secrets
import typing as ty
from pathlib import Path

from tools import launchd

logger = logging.getLogger(__name__)

AGENT: ty.Final = launchd.Agent(
    "morning-brief", ("serve",), starts={"RunAtLoad": True, "KeepAlive": True}, name="morning-brief-server"
)

TOKEN_SLOT: ty.Final = '<meta name="brief-token" content="">'
"""Where the page takes the token; the page template writes it empty."""
_ITEM_PATH: ty.Final = re.compile(r"/items/(\d+)")
_MAX_BODY: ty.Final = 1000


class Refused(Exception):
    """A check that can't be made. Its message is shown on the page."""


class SetChecked(ty.Protocol):
    def __call__(self, *, made_at: dt.datetime, number: int, checked: bool) -> None:
        """`made_at` names the brief that the page showing the item is of."""


def url(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


_SIGNATURE: ty.Final = ("X-Morning-Brief", "1")
"""A header on every response, so that another program on the port isn't taken for this server."""


def answers(port: int) -> bool:
    """Whether this server, and not some other program, answers on the port."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/ping")
        response = connection.getresponse()  # reads the headers only; the body is left unread
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()
    name, value = _SIGNATURE
    return response.getheader(name) == value


class _Check(ty.NamedTuple):
    made_at: dt.datetime
    number: int
    checked: bool


def _check(path: str, body: bytes) -> _Check | None:
    """None for a request that doesn't name an item or isn't the page's."""
    item_path = _ITEM_PATH.fullmatch(path)
    try:
        data = json.loads(body)
        made_at, checked = dt.datetime.fromisoformat(data["made_at"]), data["checked"]
    except (ValueError, KeyError, TypeError):
        return None
    if item_path is None or not isinstance(checked, bool):
        return None
    return _Check(made_at, int(item_path[1]), checked)


def _handler(
    latest_page: Path, port: int, token: str, set_checked: SetChecked
) -> type[http.server.BaseHTTPRequestHandler]:
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class _Handler(http.server.BaseHTTPRequestHandler):
        timeout = 10  # one request at a time, so a client that stops sending can't hold the others for long

        def _reply(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(*_SIGNATURE)
            # Another site could frame the page, and a click there would check an item with the page's own token.
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _reply_json(self, status: int, data: dict[str, str]) -> None:
            self._reply(status, json.dumps(data).encode(), "application/json")

        def _names_this_server(self) -> bool:
            host = self.headers.get("Host", "")
            if host in hosts:
                return True
            self._reply_json(421, {"error": "this server answers only as 127.0.0.1"})
            return False

        def do_GET(self) -> None:
            if not self._names_this_server():
                return
            if self.path != "/":
                self._reply_json(404, {"error": "the page is at /"})
            elif not latest_page.exists():
                self._reply(404, b"No page yet; run morning-brief.", "text/plain; charset=utf-8")
            else:
                html = latest_page.read_text().replace(
                    TOKEN_SLOT, f'<meta name="brief-token" content="{token}">', 1
                )
                self._reply(200, html.encode(), "text/html; charset=utf-8")

        def do_POST(self) -> None:
            if not self._names_this_server():
                return
            if self.headers.get("Origin") != f"http://{self.headers['Host']}":
                self._reply_json(403, {"error": "only the page this server shows can check items off"})
                return
            if not hmac.compare_digest(self.headers.get("X-Brief-Token", ""), token):
                self._reply_json(
                    403, {"error": "the server has restarted since this page was shown; reload it"}
                )
                return
            length = self.headers.get("Content-Length", "")
            is_small = length.isdigit() and 0 < int(length) <= _MAX_BODY
            check = _check(self.path, self.rfile.read(int(length))) if is_small else None
            if check is None:
                self._reply_json(400, {"error": "the server can't read this check"})
                return
            try:
                set_checked(made_at=check.made_at, number=check.number, checked=check.checked)
            except Refused as refusal:
                self._reply_json(409, {"error": str(refusal)})
            except Exception:
                logger.exception(
                    "item %d couldn't be %s", check.number, "checked" if check.checked else "unchecked"
                )
                self._reply_json(500, {"error": f"something failed; {AGENT.log_path} says what"})
            else:
                self._reply_json(200, {})

    return _Handler


def run(latest_page: Path, port: int, set_checked: SetChecked) -> None:
    token = secrets.token_urlsafe(32)
    server = http.server.HTTPServer(("127.0.0.1", port), _handler(latest_page, port, token, set_checked))
    logger.info("showing the page at %s", url(port))
    server.serve_forever()
