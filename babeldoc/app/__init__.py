"""Application-facing API for desktop and other interactive clients."""

from babeldoc.app.models import FallbackProviderSettings
from babeldoc.app.models import OcrMode
from babeldoc.app.models import PdfOutputMode
from babeldoc.app.models import ProviderKind
from babeldoc.app.models import ProviderSettings
from babeldoc.app.models import StageSummary
from babeldoc.app.models import TranslationEvent
from babeldoc.app.models import TranslationEventType
from babeldoc.app.models import TranslationOutcome
from babeldoc.app.models import TranslationRequest
from babeldoc.app.models import WatermarkMode
from babeldoc.app.translation_service import InvalidTranslationRequestError
from babeldoc.app.translation_service import TranslationService
from babeldoc.app.translation_service import TranslationServiceBusyError

__all__ = [
    "FallbackProviderSettings",
    "InvalidTranslationRequestError",
    "OcrMode",
    "PdfOutputMode",
    "ProviderKind",
    "ProviderSettings",
    "StageSummary",
    "TranslationEvent",
    "TranslationEventType",
    "TranslationOutcome",
    "TranslationRequest",
    "TranslationService",
    "TranslationServiceBusyError",
    "WatermarkMode",
]
