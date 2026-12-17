import pytest

from tools.slack.threads import Message
from tools.slack.watch.replay import first_unprompted_reply

from .shared import ME, at, message, thread

_QUESTION = message(at("09:05"))
_MENTION = message(at("09:06"), mentions=frozenset({ME}))
_REPLY = message(at("09:20"), user_id=ME)


@pytest.mark.parametrize(
    "messages, expected",
    [
        ([_QUESTION, _REPLY], _REPLY),
        ([_QUESTION, _MENTION, _REPLY], None),
        ([_REPLY, message(at("09:30"))], None),
        ([_QUESTION], None),
    ],
    ids=["joined unasked", "mentioned first", "started it", "never joined"],
)
def test_first_unprompted_reply(messages: list[Message], expected: Message | None) -> None:
    assert first_unprompted_reply(thread(*messages), ME) == expected
