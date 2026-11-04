from types import SimpleNamespace

import anthropic
import httpx
from babeldoc.translator.translator import AnthropicTranslator


def _anthropic_status_error(status_code: int, message: str) -> anthropic.APIStatusError:
    body = {
        "error": {
            "type": "invalid_request_error",
            "message": message,
        },
        "type": "error",
    }
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status_code, request=request)
    return anthropic.APIStatusError(
        f"Error code: {status_code} - {body}",
        response=response,
        body=body,
    )


def _openai_compatible_response(content: str):
    return SimpleNamespace(
        usage=SimpleNamespace(
            total_tokens=3,
            prompt_tokens=2,
            completion_tokens=1,
        ),
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
            )
        ],
    )


def test_anthropic_402_membership_error_uses_fallback(monkeypatch):
    anthropic_calls = []
    fallback_calls = []

    def create_anthropic_message(**kwargs):
        anthropic_calls.append(kwargs)
        raise _anthropic_status_error(
            402,
            "We're unable to verify your membership benefits at this time. "
            "Please ensure your membership is active.",
        )

    def create_fallback_completion(**kwargs):
        fallback_calls.append(kwargs)
        return _openai_compatible_response("fallback result")

    monkeypatch.setattr(
        "babeldoc.translator.translator.anthropic.Anthropic",
        lambda **_kwargs: SimpleNamespace(
            messages=SimpleNamespace(create=create_anthropic_message)
        ),
    )
    monkeypatch.setattr(
        "babeldoc.translator.translator.openai.OpenAI",
        lambda **_kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_fallback_completion)
            )
        ),
    )

    translator = AnthropicTranslator(
        lang_in="en",
        lang_out="zh",
        model="claude-3-5-sonnet-20241022",
        api_key="primary-key",
        ignore_cache=True,
        fallback_base_url="https://api.deepseek.com/v1",
        fallback_api_key="fallback-key",
        fallback_model="deepseek-chat",
    )

    assert translator.do_llm_translate("hello") == "fallback result"
    assert translator.use_fallback is True
    assert len(anthropic_calls) == 1
    assert fallback_calls[0]["model"] == "deepseek-chat"

    assert translator.do_llm_translate("again") == "fallback result"
    assert len(anthropic_calls) == 1
    assert len(fallback_calls) == 2
