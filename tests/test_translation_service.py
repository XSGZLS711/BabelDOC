import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from babeldoc.app import InvalidTranslationRequestError
from babeldoc.app import PdfOutputMode
from babeldoc.app import ProviderKind
from babeldoc.app import ProviderSettings
from babeldoc.app import TranslationEventType
from babeldoc.app import TranslationRequest
from babeldoc.app import TranslationService


def _provider() -> ProviderSettings:
    return ProviderSettings(
        kind=ProviderKind.OPENAI,
        model="test-model",
        api_key="secret-api-key",
        base_url="https://example.invalid/v1",
    )


def _request(tmp_path: Path, **changes) -> TranslationRequest:
    input_file = tmp_path / "input.pdf"
    input_file.write_bytes(b"%PDF-1.7\n")
    values = {
        "input_file": input_file,
        "provider": _provider(),
        "output_dir": tmp_path / "output",
    }
    values.update(changes)
    return TranslationRequest(**values)


def test_provider_repr_does_not_expose_api_key():
    provider = _provider()

    assert "secret-api-key" not in repr(provider)


def test_invalid_request_is_rejected_before_model_loading(tmp_path):
    model_was_loaded = False

    def load_model():
        nonlocal model_was_loaded
        model_was_loaded = True
        return object()

    service = TranslationService(doc_layout_model_factory=load_model)
    request = TranslationRequest(
        input_file=tmp_path / "missing.pdf",
        provider=_provider(),
    )

    async def collect():
        return [event async for event in service.translate(request)]

    with pytest.raises(InvalidTranslationRequestError, match="PDF file not found"):
        asyncio.run(collect())
    assert model_was_loaded is False


def test_service_maps_core_events_and_builds_config(tmp_path):
    captured_configs = []
    core_result = SimpleNamespace(
        original_pdf_path=str(tmp_path / "input.pdf"),
        mono_pdf_path=None,
        dual_pdf_path=tmp_path / "output" / "translated-dual.pdf",
        no_watermark_mono_pdf_path=None,
        no_watermark_dual_pdf_path=tmp_path / "output" / "translated-dual.pdf",
        auto_extracted_glossary_path=None,
        total_seconds=2.5,
        peak_memory_usage=128,
    )

    async def translate_stream(config):
        captured_configs.append(config)
        yield {
            "type": "stage_summary",
            "stages": [{"name": "Translate Paragraphs", "percent": 0.5}],
            "part_index": 0,
            "total_parts": 1,
        }
        yield {
            "type": "progress_update",
            "stage": "Translate Paragraphs",
            "stage_current": 4,
            "stage_total": 10,
            "stage_progress": 40,
            "overall_progress": 35,
            "part_index": 1,
            "total_parts": 1,
        }
        yield {"type": "finish", "translate_result": core_result}

    dummy_translator = object()
    dummy_model = object()
    service = TranslationService(
        translator_factory=lambda _request: (
            dummy_translator,
            dummy_translator,
        ),
        doc_layout_model_factory=lambda: dummy_model,
        translate_stream_factory=translate_stream,
    )
    request = _request(tmp_path, output_mode=PdfOutputMode.DUAL)

    async def collect():
        return [event async for event in service.translate(request)]

    events = asyncio.run(collect())

    assert [event.kind for event in events] == [
        TranslationEventType.PREPARING,
        TranslationEventType.STAGE_SUMMARY,
        TranslationEventType.PROGRESS_UPDATE,
        TranslationEventType.FINISH,
    ]
    assert events[1].stages[0].name == "Translate Paragraphs"
    assert events[2].overall_progress == 35
    assert events[-1].result is not None
    assert events[-1].result.output_paths == (
        tmp_path / "output" / "translated-dual.pdf",
    )
    assert events[-1].result.total_seconds == 2.5

    config = captured_configs[0]
    assert config.translator is dummy_translator
    assert config.doc_layout_model is dummy_model
    assert config.no_mono is True
    assert config.no_dual is False
    assert config.auto_extract_glossary is False
    assert request.output_path is not None and request.output_path.is_dir()
    assert service.is_running is False


def test_service_can_cancel_an_active_job(tmp_path):
    waiting = asyncio.Event()
    blocker = asyncio.Event()

    async def translate_stream(_config):
        yield {
            "type": "progress_start",
            "stage": "Translate Paragraphs",
            "overall_progress": 1,
        }
        waiting.set()
        await blocker.wait()

    service = TranslationService(
        translator_factory=lambda _request: (object(), object()),
        doc_layout_model_factory=object,
        translate_stream_factory=translate_stream,
    )
    request = _request(tmp_path)

    async def run_and_cancel():
        async def collect():
            return [event async for event in service.translate(request)]

        task = asyncio.create_task(collect())
        await waiting.wait()
        assert service.cancel() is True
        return await task

    events = asyncio.run(run_and_cancel())

    assert events[-1].kind is TranslationEventType.CANCELLED
    assert service.is_running is False
    assert service.cancel() is False
