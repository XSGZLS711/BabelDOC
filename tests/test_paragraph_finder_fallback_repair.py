from babeldoc.format.pdf.document_il import Box
from babeldoc.format.pdf.document_il import Page
from babeldoc.format.pdf.document_il import PageLayout
from babeldoc.format.pdf.document_il import PdfCharacter
from babeldoc.format.pdf.document_il import PdfStyle
from babeldoc.format.pdf.document_il import VisualBbox
from babeldoc.format.pdf.document_il.midend.paragraph_finder import ParagraphFinder
from babeldoc.format.pdf.document_il.utils.layout_helper import build_layout_index


def _character(text: str, x: float, y: float = 10, xobj_id: int = 0):
    box = Box(x=x, y=y, x2=x + 10, y2=y + 10)
    return PdfCharacter(
        pdf_style=PdfStyle(font_id="test", font_size=10),
        box=box,
        visual_bbox=VisualBbox(box=box),
        vertical=False,
        scale=1,
        pdf_character_id=ord(text),
        char_unicode=text,
        advance=10,
        xobj_id=xobj_id,
    )


def _group(page: Page):
    layout_index, layout_map = build_layout_index(page)
    finder = ParagraphFinder.__new__(ParagraphFinder)
    return finder._group_characters_into_paragraphs(
        page,
        layout_index,
        layout_map,
    )


def _paragraph_text(paragraph):
    return "".join(
        composition.pdf_character.char_unicode
        for composition in paragraph.pdf_paragraph_composition
    )


def test_right_edge_fallback_suffix_inherits_text_layout():
    page = Page(
        page_number=0,
        pdf_character=[
            _character(character, index * 10)
            for index, character in enumerate("evidence")
        ],
        page_layout=[
            PageLayout(
                id=1,
                box=Box(x=0, y=5, x2=60, y2=25),
                conf=0.9,
                class_name="plain text",
            ),
            PageLayout(
                id=2,
                box=Box(x=0, y=10, x2=80, y2=20),
                conf=1,
                class_name="fallback_line",
            ),
        ],
    )

    paragraphs = _group(page)

    assert [
        (paragraph.layout_id, _paragraph_text(paragraph)) for paragraph in paragraphs
    ] == [(1, "evidence")]


def test_left_edge_fallback_prefix_inherits_text_layout():
    page = Page(
        page_number=0,
        pdf_character=[
            _character(character, index * 10)
            for index, character in enumerate("evidence")
        ],
        page_layout=[
            PageLayout(
                id=1,
                box=Box(x=20, y=5, x2=80, y2=25),
                conf=0.9,
                class_name="plain text",
            ),
            PageLayout(
                id=2,
                box=Box(x=0, y=10, x2=80, y2=20),
                conf=1,
                class_name="fallback_line",
            ),
        ],
    )

    paragraphs = _group(page)

    assert [
        (paragraph.layout_id, _paragraph_text(paragraph)) for paragraph in paragraphs
    ] == [(1, "evidence")]


def test_fallback_characters_use_nearest_text_region_on_shared_line():
    page = Page(
        page_number=0,
        pdf_character=[
            _character(character, index * 10)
            for index, character in enumerate("AAAxyBBB")
        ],
        page_layout=[
            PageLayout(
                id=1,
                box=Box(x=0, y=5, x2=30, y2=25),
                conf=0.9,
                class_name="plain text",
            ),
            PageLayout(
                id=2,
                box=Box(x=50, y=5, x2=80, y2=25),
                conf=0.9,
                class_name="plain text",
            ),
            PageLayout(
                id=3,
                box=Box(x=0, y=10, x2=80, y2=20),
                conf=1,
                class_name="fallback_line",
            ),
        ],
    )

    paragraphs = _group(page)

    assert [
        (paragraph.layout_id, _paragraph_text(paragraph)) for paragraph in paragraphs
    ] == [
        (1, "AAAx"),
        (2, "yBBB"),
    ]


def test_right_edge_short_run_from_overlapping_text_layout_is_merged():
    page = Page(
        page_number=0,
        pdf_character=[
            _character(character, index * 10)
            for index, character in enumerate("samplingand")
        ],
        page_layout=[
            PageLayout(
                id=1,
                box=Box(x=0, y=5, x2=90, y2=25),
                conf=0.9,
                class_name="plain text",
            ),
            PageLayout(
                id=2,
                box=Box(x=10, y=5, x2=110, y2=25),
                conf=0.7,
                class_name="plain text",
            ),
            PageLayout(
                id=3,
                box=Box(x=0, y=10, x2=110, y2=20),
                conf=1,
                class_name="fallback_line",
            ),
        ],
    )

    paragraphs = _group(page)

    assert [
        (paragraph.layout_id, _paragraph_text(paragraph)) for paragraph in paragraphs
    ] == [(1, "samplingand")]


def test_left_edge_short_run_from_overlapping_text_layout_is_merged():
    page = Page(
        page_number=0,
        pdf_character=[
            _character(character, index * 10)
            for index, character in enumerate("samplingand")
        ],
        page_layout=[
            PageLayout(
                id=1,
                box=Box(x=20, y=5, x2=110, y2=25),
                conf=0.9,
                class_name="plain text",
            ),
            PageLayout(
                id=2,
                box=Box(x=0, y=5, x2=100, y2=25),
                conf=0.7,
                class_name="plain text",
            ),
            PageLayout(
                id=3,
                box=Box(x=0, y=10, x2=110, y2=20),
                conf=1,
                class_name="fallback_line",
            ),
        ],
    )

    paragraphs = _group(page)

    assert [
        (paragraph.layout_id, _paragraph_text(paragraph)) for paragraph in paragraphs
    ] == [(1, "samplingand")]
