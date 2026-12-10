"""Provider chain: fallback order, dead/cooldown handling, empty-reply retry, format conversion (no network)."""
import pytest

import app.agent.llm as L
from app.agent.llm import ChainLLM, LLMResult, ProviderError, _messages_to_openai


class Fake:
    def __init__(self, name, outcomes):
        self.provider, self.model = name.split(":")
        self.name, self.outcomes, self.calls = name, list(outcomes), 0

    async def stream(self, system, tools, messages, on_text):
        self.calls += 1
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        if o:
            await on_text(o)
        return LLMResult([{"type": "text", "text": o}] if o else [], "end_turn", {}, 1)


@pytest.fixture(autouse=True)
def clean_state():
    L._DEAD.clear(); L._COOLDOWN.clear()
    yield
    L._DEAD.clear(); L._COOLDOWN.clear()


async def _noop(t):
    pass


async def test_no_credits_skips_provider_for_later_calls():
    a, b = Fake("sarvam:m", [ProviderError("sarvam", 402, "No credits")]), Fake("gemini:g", ["ji", "haan"])
    chain = ChainLLM([a, b])
    assert (await chain.stream([], [], [], _noop)).content[0]["text"] == "ji"
    await chain.stream([], [], [], _noop)
    assert a.calls == 1 and b.calls == 2 and chain.last_used == "gemini:g"


async def test_overloaded_model_cools_down():
    a, b = Fake("gemini:big", [ProviderError("gemini", 503, "busy")]), Fake("gemini:lite", ["ok", "ok"])
    chain = ChainLLM([a, b])
    await chain.stream([], [], [], _noop)
    await chain.stream([], [], [], _noop)
    assert a.calls == 1 and "gemini:big" in L._COOLDOWN


async def test_empty_reply_retried_then_falls_back():
    a, b = Fake("sarvam:m", ["", ""]), Fake("gemini:g", ["namaste"])
    chain = ChainLLM([a, b])
    res = await chain.stream([], [], [], _noop)
    assert a.calls == 2 and res.content[0]["text"] == "namaste" and chain.empty_replies == 1


async def test_error_after_speaking_is_not_retried_elsewhere():
    class Half(Fake):
        async def stream(self, system, tools, messages, on_text):
            await on_text("Ji, ")
            raise ProviderError("sarvam", 503, "dropped")
    b = Fake("gemini:g", ["x"])
    with pytest.raises(ProviderError):
        await ChainLLM([Half("sarvam:m", []), b]).stream([], [], [], _noop)
    assert b.calls == 0


def test_history_conversion_keeps_tool_pairs_and_gemini_signature():
    msgs = [{"role": "user", "content": "[CALL_CONNECTED]"}, {"role": "assistant", "content": "Namaste"},
            {"role": "user", "content": "haan"},
            {"role": "assistant", "content": [{"type": "text", "text": "Ek second."},
                                              {"type": "tool_use", "id": "t1", "name": "verify_identity", "input": {"speaker_role": "owner", "note": ""}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{\"verified\": true}"}]}]
    g = _messages_to_openai([{"type": "text", "text": "SYS"}], msgs, "gemini")
    assert g[0] == {"role": "system", "content": "SYS"}
    call = g[4]["tool_calls"][0]
    assert call["function"]["name"] == "verify_identity" and call["extra_content"] == L.GEMINI_SKIP_SIGNATURE
    assert g[5] == {"role": "tool", "tool_call_id": "t1", "content": "{\"verified\": true}"}
    s = _messages_to_openai("SYS", msgs, "sarvam")
    assert "extra_content" not in s[4]["tool_calls"][0]
