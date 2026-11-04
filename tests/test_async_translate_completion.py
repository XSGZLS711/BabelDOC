import asyncio
from types import SimpleNamespace

from babeldoc.format.pdf import high_level


def _translation_config():
    return SimpleNamespace(
        only_parse_generate_pdf=False,
        table_model=None,
        skip_scanned_detection=False,
        auto_extract_glossary=False,
        skip_translation=False,
        report_interval=0.01,
    )


async def _collect_events(config):
    return [event async for event in high_level.async_translate(config)]


def test_worker_completion_recovers_missing_finish_callback(monkeypatch):
    expected_result = object()

    def return_without_callback(_progress_monitor, _config):
        return expected_result

    monkeypatch.setattr(high_level, "do_translate", return_without_callback)

    events = asyncio.run(
        asyncio.wait_for(
            _collect_events(_translation_config()),
            timeout=1,
        )
    )

    assert events[-1]["type"] == "finish"
    assert events[-1]["translate_result"] is expected_result


def test_worker_failure_recovers_missing_error_callback(monkeypatch):
    expected_error = RuntimeError("worker failed after saving")

    def raise_without_callback(_progress_monitor, _config):
        raise expected_error

    monkeypatch.setattr(high_level, "do_translate", raise_without_callback)

    events = asyncio.run(
        asyncio.wait_for(
            _collect_events(_translation_config()),
            timeout=1,
        )
    )

    assert events[-1]["type"] == "error"
    assert events[-1]["error"] is expected_error
