import pytest

from english_cli import llm_helper


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.content


@pytest.mark.parametrize("body", [b"{malformed", b"[]", b'{"choices": []}'])
def test_malformed_provider_responses_return_none(body, monkeypatch):
    monkeypatch.setenv("FLA_KEY", "test-key")
    monkeypatch.setattr(
        llm_helper.urllib.request,
        "urlopen",
        lambda *args, **kwargs: FakeResponse(body),
    )

    assert llm_helper.ask_llm("test prompt") is None


def test_missing_api_key_does_not_make_a_request(monkeypatch):
    monkeypatch.delenv("FLA_KEY", raising=False)
    monkeypatch.setattr(
        llm_helper.urllib.request,
        "urlopen",
        lambda *args, **kwargs: pytest.fail("No network request is expected"),
    )

    assert llm_helper.ask_llm("test prompt") is None
