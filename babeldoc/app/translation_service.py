"""Application service that adapts the BabelDOC core for interactive clients."""

import asyncio
import logging
import threading
from asyncio import CancelledError
from collections.abc import AsyncIterator
from collections.abc import Callable
from pathlib import Path
from typing import Any

from babeldoc.app.models import OcrMode
from babeldoc.app.models import PdfOutputMode
from babeldoc.app.models import ProviderKind
from babeldoc.app.models import ProviderSettings
from babeldoc.app.models import StageSummary
from babeldoc.app.models import TranslationEvent
from babeldoc.app.models import TranslationEventType
from babeldoc.app.models import TranslationOutcome
from babeldoc.app.models import TranslationRequest
from babeldoc.format.pdf.high_level import async_translate
from babeldoc.format.pdf.translation_config import TranslationConfig
from babeldoc.format.pdf.translation_config import WatermarkOutputMode
from babeldoc.translator.translator import AnthropicTranslator
from babeldoc.translator.translator import OpenAITranslator
from babeldoc.translator.translator import set_translate_rate_limiter

logger = logging.getLogger(__name__)

TranslatorFactory = Callable[[TranslationRequest], tuple[Any, Any]]
ModelFactory = Callable[[], Any]
TranslateStreamFactory = Callable[
    [TranslationConfig],
    AsyncIterator[dict[str, Any]],
]


class InvalidTranslationRequestError(ValueError):
    """Raised before a job starts when its request cannot be executed."""


class TranslationServiceBusyError(RuntimeError):
    """Raised when the same service is asked to run two jobs concurrently."""


class TranslationService:
    """Run one translation at a time and expose UI-friendly typed events."""

    def __init__(
        self,
        *,
        translator_factory: TranslatorFactory | None = None,
        doc_layout_model_factory: ModelFactory | None = None,
        table_model_factory: ModelFactory | None = None,
        translate_stream_factory: TranslateStreamFactory | None = None,
    ) -> None:
        self._translator_factory = translator_factory or self._create_translators
        self._doc_layout_model_factory = (
            doc_layout_model_factory or self._load_doc_layout_model
        )
        self._table_model_factory = table_model_factory or self._load_table_model
        self._translate_stream_factory = translate_stream_factory or async_translate

        self._doc_layout_model = None
        self._table_model = None
        self._model_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._running_task: asyncio.Task[Any] | None = None
        self._running_loop: asyncio.AbstractEventLoop | None = None
        self._cancel_requested = threading.Event()

    @property
    def is_running(self) -> bool:
        with self._state_lock:
            return self._running_task is not None and not self._running_task.done()

    def cancel(self) -> bool:
        """Request cancellation from either the UI thread or the asyncio loop."""
        with self._state_lock:
            task = self._running_task
            loop = self._running_loop
            if task is None or task.done() or loop is None or loop.is_closed():
                return False
            self._cancel_requested.set()
            loop.call_soon_threadsafe(task.cancel)
            return True

    async def translate(
        self,
        request: TranslationRequest,
    ) -> AsyncIterator[TranslationEvent]:
        """Translate one PDF and yield typed lifecycle and progress events."""
        self._validate_request(request)
        self._prepare_output_directory(request)
        running_task = self._begin_run()
        terminal_event: TranslationEvent | None = None

        try:
            yield TranslationEvent(
                kind=TranslationEventType.PREPARING,
                stage="Preparing translation resources",
                overall_progress=0,
            )

            translator, term_translator = self._translator_factory(request)
            doc_layout_model = await asyncio.to_thread(self._get_doc_layout_model)
            table_model = None
            if request.translate_table_text:
                table_model = await asyncio.to_thread(self._get_table_model)

            set_translate_rate_limiter(request.qps)
            config = self._build_translation_config(
                request,
                translator,
                term_translator,
                doc_layout_model,
                table_model,
            )

            async for core_event in self._translate_stream_factory(config):
                event = self._convert_event(core_event, request.input_path)
                if event.kind in {
                    TranslationEventType.FINISH,
                    TranslationEventType.ERROR,
                }:
                    terminal_event = event
                else:
                    yield event
        except CancelledError:
            if not self._cancel_requested.is_set():
                raise
            terminal_event = TranslationEvent(
                kind=TranslationEventType.CANCELLED,
                error="Translation cancelled by user.",
            )
        except Exception as exc:
            logger.exception("Desktop translation job failed")
            terminal_event = TranslationEvent(
                kind=TranslationEventType.ERROR,
                error=str(exc) or exc.__class__.__name__,
            )
        finally:
            cancelled = self._cancel_requested.is_set()
            self._finish_run(running_task)

        if cancelled:
            terminal_event = TranslationEvent(
                kind=TranslationEventType.CANCELLED,
                error="Translation cancelled by user.",
            )
        if terminal_event is not None:
            yield terminal_event

    def _begin_run(self) -> asyncio.Task[Any]:
        running_task = asyncio.current_task()
        if running_task is None:
            raise RuntimeError("TranslationService requires an asyncio task")
        with self._state_lock:
            if self._running_task is not None and not self._running_task.done():
                raise TranslationServiceBusyError(
                    "This TranslationService is already running a job."
                )
            self._cancel_requested.clear()
            self._running_task = running_task
            self._running_loop = asyncio.get_running_loop()
        return running_task

    def _finish_run(self, running_task: asyncio.Task[Any]) -> None:
        with self._state_lock:
            if self._running_task is running_task:
                self._running_task = None
                self._running_loop = None
                self._cancel_requested.clear()

    @staticmethod
    def _validate_provider(provider: ProviderSettings, label: str) -> None:
        if not isinstance(provider.kind, ProviderKind):
            raise InvalidTranslationRequestError(f"{label} provider is invalid.")
        if not provider.model.strip():
            raise InvalidTranslationRequestError(f"{label} model is required.")
        if not provider.api_key.strip():
            raise InvalidTranslationRequestError(f"{label} API key is required.")
        if provider.max_tokens <= 0:
            raise InvalidTranslationRequestError(
                f"{label} max_tokens must be greater than zero."
            )
        if provider.fallback is not None and not provider.fallback.api_key.strip():
            raise InvalidTranslationRequestError(
                f"{label} fallback API key is required."
            )

    @classmethod
    def _validate_request(cls, request: TranslationRequest) -> None:
        input_path = request.input_path
        if not input_path.exists():
            raise InvalidTranslationRequestError(f"PDF file not found: {input_path}")
        if not input_path.is_file() or input_path.suffix.lower() != ".pdf":
            raise InvalidTranslationRequestError(f"Not a PDF file: {input_path}")
        if not request.lang_in.strip() or not request.lang_out.strip():
            raise InvalidTranslationRequestError(
                "Source and target languages are required."
            )
        if request.qps <= 0:
            raise InvalidTranslationRequestError("QPS must be greater than zero.")
        if request.max_pages_per_part is not None and request.max_pages_per_part <= 0:
            raise InvalidTranslationRequestError(
                "max_pages_per_part must be greater than zero."
            )
        if request.min_text_length < 0:
            raise InvalidTranslationRequestError("min_text_length cannot be negative.")
        if request.report_interval <= 0:
            raise InvalidTranslationRequestError(
                "report_interval must be greater than zero."
            )
        cls._validate_provider(request.provider, "Primary")
        if request.auto_extract_glossary and request.term_extraction_provider:
            cls._validate_provider(
                request.term_extraction_provider,
                "Term extraction",
            )

    @staticmethod
    def _prepare_output_directory(request: TranslationRequest) -> None:
        output_path = request.output_path
        if output_path is None:
            return
        if output_path.exists() and not output_path.is_dir():
            raise InvalidTranslationRequestError(
                f"Output path is not a directory: {output_path}"
            )
        output_path.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _provider_fallback_kwargs(provider: ProviderSettings) -> dict[str, Any]:
        if provider.fallback is None:
            return {}
        return {
            "fallback_base_url": provider.fallback.base_url,
            "fallback_api_key": provider.fallback.api_key,
            "fallback_model": provider.fallback.model or provider.model,
        }

    @classmethod
    def _create_translator(
        cls,
        provider: ProviderSettings,
        request: TranslationRequest,
    ) -> Any:
        fallback_kwargs = cls._provider_fallback_kwargs(provider)
        if provider.kind is ProviderKind.OPENAI:
            return OpenAITranslator(
                lang_in=request.lang_in,
                lang_out=request.lang_out,
                model=provider.model,
                base_url=provider.base_url,
                api_key=provider.api_key,
                ignore_cache=request.ignore_cache,
                enable_json_mode_if_requested=(provider.enable_json_mode_if_requested),
                send_dashscope_header=provider.send_dashscope_header,
                send_temperature=provider.send_temperature,
                reasoning=provider.reasoning,
                **fallback_kwargs,
            )
        if provider.kind is ProviderKind.ANTHROPIC:
            return AnthropicTranslator(
                lang_in=request.lang_in,
                lang_out=request.lang_out,
                model=provider.model,
                base_url=provider.base_url,
                api_key=provider.api_key,
                ignore_cache=request.ignore_cache,
                max_tokens=provider.max_tokens,
                **fallback_kwargs,
            )
        raise InvalidTranslationRequestError(f"Unsupported provider: {provider.kind}")

    @classmethod
    def _create_translators(
        cls,
        request: TranslationRequest,
    ) -> tuple[Any, Any]:
        translator = cls._create_translator(request.provider, request)
        term_translator = translator
        if request.auto_extract_glossary and request.term_extraction_provider:
            term_translator = cls._create_translator(
                request.term_extraction_provider,
                request,
            )
        return translator, term_translator

    @staticmethod
    def _load_doc_layout_model() -> Any:
        from babeldoc.docvision.doclayout import DocLayoutModel

        return DocLayoutModel.load_onnx()

    @staticmethod
    def _load_table_model() -> Any:
        from babeldoc.docvision.table_detection.rapidocr import RapidOCRModel

        return RapidOCRModel()

    def _get_doc_layout_model(self) -> Any:
        with self._model_lock:
            if self._doc_layout_model is None:
                self._doc_layout_model = self._doc_layout_model_factory()
            return self._doc_layout_model

    def _get_table_model(self) -> Any:
        with self._model_lock:
            if self._table_model is None:
                self._table_model = self._table_model_factory()
            return self._table_model

    @staticmethod
    def _build_translation_config(
        request: TranslationRequest,
        translator: Any,
        term_translator: Any,
        doc_layout_model: Any,
        table_model: Any,
    ) -> TranslationConfig:
        split_strategy = None
        if request.max_pages_per_part is not None:
            split_strategy = TranslationConfig.create_max_pages_per_part_split_strategy(
                request.max_pages_per_part
            )

        return TranslationConfig(
            input_file=request.input_path,
            output_dir=request.output_path,
            translator=translator,
            term_extraction_translator=term_translator,
            lang_in=request.lang_in,
            lang_out=request.lang_out,
            doc_layout_model=doc_layout_model,
            table_model=table_model,
            pages=request.pages,
            no_dual=request.output_mode is PdfOutputMode.MONO,
            no_mono=request.output_mode is PdfOutputMode.DUAL,
            qps=request.qps,
            split_strategy=split_strategy,
            min_text_length=request.min_text_length,
            watermark_output_mode=WatermarkOutputMode(request.watermark_mode.value),
            ocr_workaround=request.ocr_mode is OcrMode.FORCE,
            auto_enable_ocr_workaround=request.ocr_mode is OcrMode.AUTO,
            skip_scanned_detection=request.skip_scanned_detection,
            auto_extract_glossary=request.auto_extract_glossary,
            save_auto_extracted_glossary=request.auto_extract_glossary,
            use_alternating_pages_dual=request.use_alternating_pages_dual,
            enhance_compatibility=request.enhance_compatibility,
            skip_clean=request.skip_clean,
            dual_translate_first=request.dual_translate_first,
            disable_rich_text_translate=request.disable_rich_text_translate,
            primary_font_family=request.primary_font_family,
            only_include_translated_page=request.only_include_translated_page,
            merge_alternating_line_numbers=request.merge_alternating_line_numbers,
            enable_graphic_element_process=request.enable_graphic_element_process,
            disable_same_text_fallback=request.disable_same_text_fallback,
            custom_system_prompt=request.custom_system_prompt,
            report_interval=request.report_interval,
        )

    @staticmethod
    def _convert_event(
        core_event: dict[str, Any],
        input_file: Path,
    ) -> TranslationEvent:
        raw_type = str(core_event.get("type", "unknown"))
        try:
            event_type = TranslationEventType(raw_type)
        except ValueError:
            event_type = TranslationEventType.UNKNOWN

        stages = tuple(
            StageSummary(
                name=str(stage.get("name", "")),
                weight=float(stage.get("percent", 0)),
            )
            for stage in core_event.get("stages", ())
        )
        result = None
        if event_type is TranslationEventType.FINISH:
            result = TranslationOutcome.from_core_result(
                core_event.get("translate_result"),
                input_file,
            )

        error = core_event.get("error")
        return TranslationEvent(
            kind=event_type,
            stage=core_event.get("stage"),
            stage_current=core_event.get("stage_current"),
            stage_total=core_event.get("stage_total"),
            stage_progress=core_event.get("stage_progress"),
            overall_progress=core_event.get("overall_progress"),
            part_index=core_event.get("part_index"),
            total_parts=core_event.get("total_parts"),
            stages=stages,
            result=result,
            error=str(error) if error is not None else None,
        )
