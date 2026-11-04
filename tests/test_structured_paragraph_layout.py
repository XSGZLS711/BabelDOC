from babeldoc.format.pdf.document_il import Box
from babeldoc.format.pdf.document_il import Page
from babeldoc.format.pdf.document_il import PdfCharacter
from babeldoc.format.pdf.document_il import PdfForm
from babeldoc.format.pdf.document_il import PdfParagraph
from babeldoc.format.pdf.document_il import PdfStyle
from babeldoc.format.pdf.document_il import VisualBbox
from babeldoc.format.pdf.document_il.midend.paragraph_finder import ParagraphFinder


def _character(text: str, x: float, y: float) -> PdfCharacter:
    box = Box(x=x, y=y, x2=x + 5, y2=y + 8)
    return PdfCharacter(
        pdf_style=PdfStyle(font_id="test", font_size=10),
        box=box,
        visual_bbox=VisualBbox(box=box),
        vertical=False,
        scale=1,
        pdf_character_id=ord(text),
        char_unicode=text,
        advance=5,
        xobj_id=0,
    )


def _line(finder: ParagraphFinder, text: str, x: float, y: float):
    return finder.create_line(
        [
            _character(character, x + index * 5, y)
            for index, character in enumerate(text)
        ]
    )


def _paragraph(finder: ParagraphFinder, *lines) -> PdfParagraph:
    paragraph = PdfParagraph(
        pdf_style=PdfStyle(font_id="test", font_size=10),
        pdf_paragraph_composition=list(lines),
        debug_id="source",
        layout_label="plain text",
        layout_id=1,
    )
    finder.update_paragraph_data(paragraph, update_unicode=True)
    return paragraph


def _line_texts(paragraph: PdfParagraph) -> list[str]:
    return [
        "".join(
            character.char_unicode for character in composition.pdf_line.pdf_character
        )
        for composition in paragraph.pdf_paragraph_composition
        if composition.pdf_line
    ]


def test_coordinate_rewind_recovers_merged_physical_lines():
    finder = ParagraphFinder.__new__(ParagraphFinder)
    merged = finder.create_line(
        [
            *[
                _character(character, 20 + index * 5, 30)
                for index, character in enumerate("first")
            ],
            *[
                _character(character, 20 + index * 5, 10)
                for index, character in enumerate("second")
            ],
        ]
    )
    paragraph = _paragraph(finder, merged)

    finder._split_merged_physical_lines(paragraph)

    assert _line_texts(paragraph) == ["first", "second"]


def test_external_bullets_split_items_and_preserve_list_levels():
    finder = ParagraphFinder.__new__(ParagraphFinder)
    paragraph = _paragraph(
        finder,
        _line(finder, "parent item", 20, 50),
        _line(finder, "second parent", 20, 30),
        _line(finder, "child item", 40, 10),
    )
    page = Page(
        page_number=0,
        pdf_form=[
            PdfForm(box=Box(x=10, y=51, x2=14, y2=55)),
            PdfForm(box=Box(x=10, y=31, x2=14, y2=35)),
            PdfForm(box=Box(x=30, y=11, x2=34, y2=15)),
        ],
    )
    paragraphs = [paragraph]

    finder._split_structural_paragraphs(page, paragraphs)

    assert [item.unicode for item in paragraphs] == [
        "parent item",
        "second parent",
        "child item",
    ]
    assert [item.list_item for item in paragraphs] == [True, True, True]
    assert [item.list_level for item in paragraphs] == [0, 0, 1]
    assert [item.list_marker for item in paragraphs] == ["• ", "• ", "• "]
    assert [item.continuation_indent for item in paragraphs] == [10, 10, 10]


def test_numbered_item_keeps_soft_wrap_and_uses_hanging_indent():
    finder = ParagraphFinder.__new__(ParagraphFinder)
    paragraph = _paragraph(
        finder,
        _line(finder, "(2) Construct a model", 20, 30),
        _line(finder, "for inference", 40, 10),
    )
    paragraphs = [paragraph]

    finder._split_structural_paragraphs(Page(page_number=0), paragraphs)

    assert len(paragraphs) == 1
    assert _line_texts(paragraphs[0]) == ["(2) Construct a model", "for inference"]
    assert paragraphs[0].list_item is True
    assert paragraphs[0].list_marker is None
    assert paragraphs[0].continuation_indent == 20


def test_hypothesis_display_block_is_split_into_anchored_rows():
    finder = ParagraphFinder.__new__(ParagraphFinder)
    paragraph = _paragraph(
        finder,
        _line(finder, "H0 : Null hypothesis", 40, 50),
        _line(finder, "vs", 55, 30),
        _line(finder, "HA : Alternative hypothesis", 40, 10),
    )
    paragraphs = [paragraph]

    finder._split_structural_paragraphs(Page(page_number=0), paragraphs)

    assert [item.unicode for item in paragraphs] == [
        "H0 : Null hypothesis",
        "vs",
        "HA : Alternative hypothesis",
    ]
    assert all(item.force_translate for item in paragraphs)
    assert all(item.preserve_source_alignment for item in paragraphs)
