from types import SimpleNamespace

import pytest
from babeldoc.babeldoc_exception.BabelDOCException import ContentFilterError
from babeldoc.babeldoc_exception.BabelDOCException import NothingTranslatedError
from babeldoc.format.pdf.document_il.midend.il_translator import ILTranslator
from babeldoc.format.pdf.translation_config import SharedContextCrossSplitPart


def _translate(shared, engine_translate):
    """Run the per-paragraph fallback translation with a stubbed engine."""
    translator = ILTranslator.__new__(ILTranslator)
    translator.translation_config = SimpleNamespace(
        raise_if_cancelled=lambda: None,
        shared_context_cross_split_part=shared,
    )
    translator.use_as_fallback = False
    translator.support_llm_translate = False
    translator.translate_engine = SimpleNamespace(translate=engine_translate)
    translator.pre_translate_paragraph = lambda *_: ("text", None)
    translator.post_translate_paragraph = lambda *_: None
    translator.add_content_filter_hint = lambda *_: None
    tracker = SimpleNamespace(new_llm_translate_tracker=lambda: None)
    pbar = SimpleNamespace(advance=lambda: None)
    paragraph = SimpleNamespace(debug_id="p", unicode="text")
    translator.translate_paragraph(paragraph, None, pbar=pbar, tracker=tracker)


def _unauthorized(*_args, **_kwargs):
    raise RuntimeError("Error code: 401")


def test_job_fails_with_the_cause_when_every_paragraph_failed():
    shared = SharedContextCrossSplitPart()
    _translate(shared, _unauthorized)
    _translate(shared, _unauthorized)

    with pytest.raises(NothingTranslatedError, match=r"2 failed.*401"):
        shared.raise_if_nothing_translated()


def test_job_fails_when_every_paragraph_was_filtered():
    def filtered(*_args, **_kwargs):
        raise ContentFilterError("content blocked")

    shared = SharedContextCrossSplitPart()
    _translate(shared, filtered)

    with pytest.raises(NothingTranslatedError, match=r"1 failed.*content blocked"):
        shared.raise_if_nothing_translated()


def test_partial_failure_still_produces_a_document():
    shared = SharedContextCrossSplitPart()
    _translate(shared, _unauthorized)
    _translate(shared, lambda *_args, **_kwargs: "译文")

    shared.raise_if_nothing_translated()


def test_document_without_translatable_text_is_not_a_failure():
    SharedContextCrossSplitPart().raise_if_nothing_translated()
