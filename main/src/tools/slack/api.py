"""Slack's Web API, read-only, with the session `lemonaid slack signin` saved.

That session can do anything the user can do in Slack, so `call` refuses every method that isn't in
`ReadMethod`, sends the session only to slack.com over HTTPS, and follows no redirect. Nothing here writes
the session anywhere, and errors carry only text of our own or one of Slack's error codes.
"""

import json
import logging
import re
import subprocess
import time
import typing as ty
from dataclasses import dataclass, field

import requests

logger = logging.getLogger(__name__)

ReadMethod = ty.Literal[
    "conversations.history",
    "conversations.info",
    "conversations.replies",
    "search.messages",
    "users.info",
]
_READ_METHODS: ty.Final = frozenset(ty.get_args(ReadMethod))
_TIMEOUT_SECONDS: ty.Final = 30
_MAX_ATTEMPTS: ty.Final = 8
_WORKSPACE_URL: ty.Final = re.compile(r"https://(?P<host>[a-z0-9-]+(?:\.[a-z0-9-]+)*\.slack\.com)/?")
_ERROR_CODE: ty.Final = re.compile(r"[a-z_]{1,60}")


class SlackError(RuntimeError):
    def __init__(self, method: str, code: str) -> None:
        super().__init__(f"{method}: {code}")
        self.code = code


@dataclass(frozen=True)
class Session:
    api_url: str
    user_id: str
    token: str = field(repr=False)
    cookie: str = field(repr=False)


def _endpoint(api_url: str, method: ReadMethod) -> str:
    """Built from the workspace's host alone, so nothing else in the saved address can choose the method."""
    workspace = _WORKSPACE_URL.fullmatch(api_url)
    if workspace is None:
        raise ValueError("the saved session's address isn't https://<workspace>.slack.com/")
    return f"https://{workspace['host']}/api/{method}"


def load_session() -> Session:
    exported = subprocess.run(["lemonaid", "slack", "export"], capture_output=True, text=True)
    if exported.returncode:
        raise SlackError("lemonaid slack export", "failed; `lemonaid slack status` says why")

    try:
        saved = json.loads(exported.stdout)
        return Session(
            api_url=saved["api_url"], user_id=saved["user_id"], token=saved["token"], cookie=saved["cookie"]
        )
    except (ValueError, KeyError):
        raise SlackError("lemonaid slack export", "printed a session this tool can't read") from None


def call(session: Session, method: ReadMethod, **params: str) -> dict[str, ty.Any]:
    """Waits and retries when Slack says to slow down or can't be reached."""
    if method not in _READ_METHODS:
        raise ValueError(f"{method} is not one of the Slack methods this tool may call")

    url = _endpoint(session.api_url, method)
    for attempt in range(_MAX_ATTEMPTS):
        wait_seconds = min(2.0**attempt, 60.0)
        try:
            response = requests.post(
                url,
                data={"token": session.token, **params},
                headers={"Cookie": f"d={session.cookie}"},
                timeout=_TIMEOUT_SECONDS,
                allow_redirects=False,  # a redirect would carry the cookie along
            )
        except (requests.ConnectionError, requests.Timeout):
            pass
        else:
            if response.status_code == 200:
                body: dict[str, ty.Any] = response.json()
                if body.get("ok"):
                    return body
                if body.get("error") != "ratelimited":
                    code = str(body.get("error"))
                    raise SlackError(method, code if _ERROR_CODE.fullmatch(code) else "unknown error")
            elif response.status_code != 429 and response.status_code < 500:
                raise SlackError(method, f"HTTP {response.status_code}")
            wait_seconds = float(response.headers.get("Retry-After") or wait_seconds)
        logger.info("%s: waiting %.0fs before trying again", method, wait_seconds)
        time.sleep(wait_seconds)
    raise SlackError(method, f"no answer after {_MAX_ATTEMPTS} attempts")
