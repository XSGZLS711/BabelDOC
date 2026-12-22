from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from babeldoc.babeldoc_exception.BabelDOCException import ExtractTextError
from babeldoc.format.pdf.document_il import Box
from babeldoc.format.pdf.document_il import Cropbox
from babeldoc.format.pdf.document_il import Document
from babeldoc.format.pdf.document_il import Page
from babeldoc.format.pdf.document_il.midend.paragraph_finder import ParagraphFinder
from babeldoc.format.pdf.translation_config import SharedContextCrossSplitPart


@contextmanager
def _stage(*_args):
    yield SimpleNamespace(advance=lambda: None)


def finder(is_split_part):
    result = ParagraphFinder.__new__(ParagraphFinder)
    result.translation_config = SimpleNamespace(
        is_split_part=is_split_part,
        shared_context_cross_split_part=SharedContextCrossSplitPart(),
        progress_monitor=SimpleNamespace(stage_start=_stage),
        raise_if_cancelled=lambda: None,
    )
    result.process_page = lambda _page: None
    return result


def drawings_only_document():
    page = Page(page_number=0, cropbox=Cropbox(box=Box(0, 0, 300, 300)))
    return Document(page=[page])


def test_whole_document_without_paragraphs_is_rejected():
    with pytest.raises(ExtractTextError, match="no paragraphs"):
        finder(is_split_part=False).process(drawings_only_document())


def test_split_part_without_paragraphs_is_passed_through():
    part_finder = finder(is_split_part=True)
    part_finder.process(drawings_only_document())
    shared = part_finder.translation_config.shared_context_cross_split_part
    assert shared.parts_without_paragraphs == 1
