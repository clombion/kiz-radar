"""What the tests stand in for: Claude's Messages API, as a client (ask.Client) answering each request with the next of
its replies, as a real message of the SDK, or failing with the next error (Cut: mid-stream, once the message is billed),
and keeping what it was asked, and counting a request's tokens; and a database, as the type of the memory
fixture (conftest.py); time.sleep, without the wait; and the claims, the tests' own."""

import datetime as dt
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from types import TracebackType
from typing import Self

import anthropic
import httpx2
from anthropic.types import Message, MessageParam, MessageTokensCount, StopReason, TextBlock, ToolUseBlock, Usage

from pipeline.claims import SiteClaim
from pipeline.db import Db
from pipeline.enums import Waiting

INPUT_TOKENS, OUTPUT_TOKENS = 6000, 2000  # what each request costs
AT = dt.datetime(2026, 10, 1, 5, tzinfo=dt.UTC)  # when a page was read, or an answer given


# the claims every test finds in its data folder (conftest.py): two sites no recipe can read
SITE_CLAIMS = tuple(
    SiteClaim(
        field='site',
        host=f'{site}.example',
        instead_of=Waiting.RECIPE,
        then=Waiting.NOTHING,
        made_at=AT,
        note='no recipe can read it',
    )
    for site in ('held', 'also-held')
)


def no_wait(_: float) -> None:
    """time.sleep, without the wait."""


# what the memory fixture gives: an in-memory database, closed when the test ends (conftest.py)
type Memory = Callable[[], Db]


def message(text: str, stop_reason: StopReason = 'end_turn') -> Message:
    return said(TextBlock(type='text', text=text, citations=None), stop_reason)


def calling(name: str, given: dict[str, object], written: int = 0, read: int = 0) -> Message:
    """A reply that calls a tool with this input, its request writing and reading these tokens of the prompt cache."""
    m = said(ToolUseBlock(type='tool_use', id='toolu_test', name=name, input=given), 'tool_use')
    m.usage.cache_creation_input_tokens, m.usage.cache_read_input_tokens = written, read
    return m


def said(block: TextBlock | ToolUseBlock, stop_reason: StopReason) -> Message:
    return Message(
        id='msg_test',
        type='message',
        role='assistant',
        model='claude-haiku-5-5',
        content=[block],
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=Usage(input_tokens=INPUT_TOKENS, output_tokens=OUTPUT_TOKENS),
    )


@dataclass(frozen=True)
class Cut:
    """A reply the stream breaks off with this error, once the message started (so its tokens so far are billed) or
    before."""

    error: Exception
    started: bool = True


def status_error(status: int) -> anthropic.APIStatusError:
    """What the SDK raises for an HTTP error status."""
    request = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
    return anthropic.APIStatusError('refused', response=httpx2.Response(status, request=request), body=None)


class Stream:
    def __init__(self, reply: Message | Cut) -> None:
        self.reply = reply

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        return None

    def get_final_message(self) -> Message:
        if isinstance(self.reply, Cut):
            raise self.reply.error
        return self.reply

    @property
    def current_message_snapshot(self) -> Message:
        if isinstance(self.reply, Cut):
            if not self.reply.started:
                raise AssertionError('no message yet')  # as the SDK's stream does
            return message('')
        return self.reply


class Messages:
    def __init__(self, replies: Sequence[Message | Cut]) -> None:
        self.replies = list(replies)
        self.asked: list[list[MessageParam]] = []  # each request's messages, as sent
        self.requests: list[dict[str, object]] = []  # the rest of each request: its model, system text, schema or tool
        self.count: int | Exception = INPUT_TOKENS  # what counting a request's tokens says
        self.counted: list[dict[str, object]] = []  # each request counted, whole

    def stream(self, *, messages: list[MessageParam], **request: object) -> Stream:
        self.asked.append(list(messages))
        self.requests.append(request)
        return Stream(self.replies.pop(0))

    def count_tokens(self, **request: object) -> MessageTokensCount:
        self.counted.append(request)
        if isinstance(self.count, Exception):
            raise self.count
        return MessageTokensCount(input_tokens=self.count)


class Client:
    def __init__(self, *replies: str | Message | Cut) -> None:
        self.messages = Messages([message(r) if isinstance(r, str) else r for r in replies])
