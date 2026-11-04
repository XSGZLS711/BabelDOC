import asyncio
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from babeldoc.app import PdfOutputMode
from babeldoc.app import ProviderKind
from babeldoc.app import TranslationEvent
from babeldoc.app import TranslationEventType
from babeldoc.app import TranslationOutcome
from babeldoc.gui.main_window import MainWindow
from babeldoc.gui.translation_worker import TranslationWorker
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeService:
    def __init__(self, events=()):
        self.events = events
        self.cancelled = False

    async def translate(self, _request):
        for event in self.events:
            await asyncio.sleep(0)
            yield event

    def cancel(self):
        self.cancelled = True
        return True


def test_window_builds_translation_request(qapp, tmp_path):
    pdf_path = tmp_path / "lecture.pdf"
    pdf_path.write_bytes(b"%PDF-1.7\n")
    window = MainWindow(service=FakeService())
    window.set_input_file(pdf_path)
    window.api_key_edit.setText("test-key")

    request = window.build_request()

    assert request.input_path == pdf_path
    assert request.output_path == tmp_path
    assert request.provider.kind is ProviderKind.OPENAI
    assert request.provider.model == "deepseek-chat"
    assert request.output_mode is PdfOutputMode.DUAL
    assert "test-key" not in repr(request)
    qapp.processEvents()
    window.close()


def test_window_reflects_progress_and_result(qapp, tmp_path):
    window = MainWindow(service=FakeService())
    window._handle_translation_event(
        TranslationEvent(
            kind=TranslationEventType.PROGRESS_UPDATE,
            stage="Translate Paragraphs",
            overall_progress=42.4,
            part_index=1,
            total_parts=3,
        )
    )

    assert window.progress_bar.value() == 42
    assert "正在翻译段落" in window.status_label.text()
    assert "1/3" in window.status_label.text()

    outcome = TranslationOutcome(
        input_file=tmp_path / "lecture.pdf",
        dual_pdf_path=tmp_path / "lecture-dual.pdf",
    )
    window._handle_translation_event(
        TranslationEvent(
            kind=TranslationEventType.FINISH,
            result=outcome,
        )
    )

    assert window.progress_bar.value() == 100
    assert window.open_file_button.isEnabled()
    assert window.status_label.text() == "翻译完成"
    qapp.processEvents()
    window.close()


def test_worker_forwards_service_events():
    request = object()
    expected = TranslationEvent(
        kind=TranslationEventType.PROGRESS_UPDATE,
        overall_progress=20,
    )
    service = FakeService([expected])
    worker = TranslationWorker(service, request)
    received = []
    completed = []
    worker.event_received.connect(received.append)
    worker.finished.connect(lambda: completed.append(True))

    worker.run()

    assert received == [expected]
    assert completed == [True]
    assert worker.request_cancel() is True
    assert service.cancelled is True
