"""Qt worker that owns the asyncio translation loop."""

import asyncio

from PySide6.QtCore import QObject
from PySide6.QtCore import Signal
from PySide6.QtCore import Slot

from babeldoc.app import TranslationRequest
from babeldoc.app import TranslationService


class TranslationWorker(QObject):
    """Consume TranslationService events without blocking the GUI thread."""

    event_received = Signal(object)
    fatal_error = Signal(str)
    finished = Signal()

    def __init__(
        self,
        service: TranslationService,
        request: TranslationRequest,
    ) -> None:
        super().__init__()
        self._service = service
        self._request = request

    @Slot()
    def run(self) -> None:
        try:
            asyncio.run(self._consume_events())
        except Exception as exc:
            self.fatal_error.emit(str(exc) or exc.__class__.__name__)
        finally:
            self.finished.emit()

    def request_cancel(self) -> bool:
        """Thread-safe direct call used while the worker event loop is busy."""
        return self._service.cancel()

    async def _consume_events(self) -> None:
        async for event in self._service.translate(self._request):
            self.event_received.emit(event)
