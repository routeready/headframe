"""FakeAnthropic — recorded-response client for offline tests (§20)."""
import json
from dataclasses import dataclass, field


@dataclass
class FakeTextBlock:
    text: str
    type: str = "text"


@dataclass
class FakeUsage:
    input_tokens: int = 1000
    output_tokens: int = 200


@dataclass
class FakeResponse:
    content: list
    usage: FakeUsage = field(default_factory=FakeUsage)


class FakeMessages:
    def __init__(self, responder):
        self._responder = responder
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        text = self._responder(kwargs)
        return FakeResponse(content=[FakeTextBlock(text=text)])


class FakeAnthropic:
    """`responder` is either a list of response strings (popped in order) or a
    callable(kwargs) -> str."""

    def __init__(self, responder):
        if isinstance(responder, list):
            queue = list(responder)

            def responder_fn(kwargs):
                if not queue:
                    raise AssertionError("FakeAnthropic queue exhausted")
                return queue.pop(0)

            self.messages = FakeMessages(responder_fn)
        else:
            self.messages = FakeMessages(responder)

    @property
    def calls(self):
        return self.messages.calls


def json_response(payload: dict) -> str:
    return json.dumps(payload)


def fenced_json_response(payload: dict) -> str:
    return f"```json\n{json.dumps(payload)}\n```"
