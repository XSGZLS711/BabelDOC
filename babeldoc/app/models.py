"""Stable request and event models exposed to interactive applications."""

from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from pathlib import Path
from typing import Any


class ProviderKind(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class PdfOutputMode(str, Enum):
    DUAL = "dual"
    MONO = "mono"
    BOTH = "both"


class WatermarkMode(str, Enum):
    WATERMARKED = "watermarked"
    NO_WATERMARK = "no_watermark"
    BOTH = "both"


class OcrMode(str, Enum):
    OFF = "off"
    AUTO = "auto"
    FORCE = "force"


class TranslationEventType(str, Enum):
    PREPARING = "preparing"
    STAGE_SUMMARY = "stage_summary"
    PROGRESS_START = "progress_start"
    PROGRESS_UPDATE = "progress_update"
    PROGRESS_END = "progress_end"
    FINISH = "finish"
    ERROR = "error"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class FallbackProviderSettings:
    """An optional OpenAI-compatible fallback endpoint."""

    api_key: str = field(repr=False)
    base_url: str | None = None
    model: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderSettings:
    """Credentials and behavior for one translation provider."""

    kind: ProviderKind
    model: str
    api_key: str = field(repr=False)
    base_url: str | None = None
    fallback: FallbackProviderSettings | None = field(default=None, repr=False)
    max_tokens: int = 2048
    reasoning: str | None = None
    enable_json_mode_if_requested: bool = False
    send_dashscope_header: bool = False
    send_temperature: bool = True


@dataclass(frozen=True, slots=True)
class TranslationRequest:
    """A single local PDF translation job."""

    input_file: str | Path
    provider: ProviderSettings
    output_dir: str | Path | None = None
    term_extraction_provider: ProviderSettings | None = None
    lang_in: str = "en"
    lang_out: str = "zh"
    pages: str | None = None
    output_mode: PdfOutputMode = PdfOutputMode.DUAL
    watermark_mode: WatermarkMode = WatermarkMode.NO_WATERMARK
    ocr_mode: OcrMode = OcrMode.OFF
    qps: int = 4
    max_pages_per_part: int | None = 15
    min_text_length: int = 5
    ignore_cache: bool = False
    auto_extract_glossary: bool = False
    translate_table_text: bool = False
    skip_scanned_detection: bool = False
    use_alternating_pages_dual: bool = False
    enhance_compatibility: bool = False
    skip_clean: bool = False
    dual_translate_first: bool = False
    disable_rich_text_translate: bool = False
    primary_font_family: str | None = None
    only_include_translated_page: bool = False
    merge_alternating_line_numbers: bool = True
    enable_graphic_element_process: bool = True
    disable_same_text_fallback: bool = False
    custom_system_prompt: str | None = None
    report_interval: float = 0.1

    @property
    def input_path(self) -> Path:
        return Path(self.input_file).expanduser()

    @property
    def output_path(self) -> Path | None:
        if self.output_dir is None:
            return None
        return Path(self.output_dir).expanduser()


@dataclass(frozen=True, slots=True)
class StageSummary:
    name: str
    weight: float


@dataclass(frozen=True, slots=True)
class TranslationOutcome:
    input_file: Path
    mono_pdf_path: Path | None = None
    dual_pdf_path: Path | None = None
    no_watermark_mono_pdf_path: Path | None = None
    no_watermark_dual_pdf_path: Path | None = None
    auto_extracted_glossary_path: Path | None = None
    total_seconds: float | None = None
    peak_memory_usage: float | None = None

    @staticmethod
    def _optional_path(value: Any) -> Path | None:
        return Path(value) if value else None

    @classmethod
    def from_core_result(
        cls,
        result: Any,
        fallback_input_file: Path,
    ) -> "TranslationOutcome":
        original_pdf = getattr(result, "original_pdf_path", None)
        return cls(
            input_file=cls._optional_path(original_pdf) or fallback_input_file,
            mono_pdf_path=cls._optional_path(getattr(result, "mono_pdf_path", None)),
            dual_pdf_path=cls._optional_path(getattr(result, "dual_pdf_path", None)),
            no_watermark_mono_pdf_path=cls._optional_path(
                getattr(result, "no_watermark_mono_pdf_path", None)
            ),
            no_watermark_dual_pdf_path=cls._optional_path(
                getattr(result, "no_watermark_dual_pdf_path", None)
            ),
            auto_extracted_glossary_path=cls._optional_path(
                getattr(result, "auto_extracted_glossary_path", None)
            ),
            total_seconds=getattr(result, "total_seconds", None),
            peak_memory_usage=getattr(result, "peak_memory_usage", None),
        )

    @property
    def output_paths(self) -> tuple[Path, ...]:
        candidates = (
            self.mono_pdf_path,
            self.dual_pdf_path,
            self.no_watermark_mono_pdf_path,
            self.no_watermark_dual_pdf_path,
        )
        unique_paths: list[Path] = []
        for path in candidates:
            if path is not None and path not in unique_paths:
                unique_paths.append(path)
        return tuple(unique_paths)


@dataclass(frozen=True, slots=True)
class TranslationEvent:
    kind: TranslationEventType
    stage: str | None = None
    stage_current: float | None = None
    stage_total: float | None = None
    stage_progress: float | None = None
    overall_progress: float | None = None
    part_index: int | None = None
    total_parts: int | None = None
    stages: tuple[StageSummary, ...] = ()
    result: TranslationOutcome | None = None
    error: str | None = None
