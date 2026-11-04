import copy
from types import SimpleNamespace

import pymupdf
from babeldoc.format.pdf.document_il import Box
from babeldoc.format.pdf.document_il import Cropbox
from babeldoc.format.pdf.document_il import Document
from babeldoc.format.pdf.document_il import Page
from babeldoc.format.pdf.document_il import PdfCharacter
from babeldoc.format.pdf.document_il import PdfCurve
from babeldoc.format.pdf.document_il import PdfParagraph
from babeldoc.format.pdf.document_il import PdfStyle
from babeldoc.format.pdf.document_il.midend.typesetting import Typesetting
from babeldoc.format.pdf.document_il.midend.typesetting import TypesettingUnit


def engine():
    result = Typesetting.__new__(Typesetting)
    result.is_cjk = True
    result.font_mapper = SimpleNamespace(
        base_font=pymupdf.Font("china-s"), fontid2font={}
    )
    result.translation_config = SimpleNamespace(raise_if_cancelled=lambda: None)
    return result


def units(text):
    font = pymupdf.Font("china-s")
    style = PdfStyle(font_id="base", font_size=10)
    return [
        TypesettingUnit(unicode=char, font=font, font_size=10, style=style, xobj_id=-1)
        for char in text
    ]


def page_with(paragraph, *curves):
    return Page(
        page_number=0,
        cropbox=Cropbox(box=Box(0, 0, 300, 300)),
        pdf_paragraph=[paragraph],
        pdf_curve=list(curves),
    )


def paragraph(box):
    return PdfParagraph(
        box=box,
        debug_id="body",
        layout_label="plain text",
        pdf_style=PdfStyle(font_id="base", font_size=10),
    )


def test_translated_body_preserves_original_column_width():
    text = paragraph(Box(20, 40, 120, 140))
    _, placed = engine()._find_optimal_scale_and_layout(
        text, page_with(text), units("正文翻译" * 15), apply_layout=True
    )
    assert placed
    assert text.box.x == 20
    assert text.box.x2 == 120
    assert max(unit.box.x2 for unit in placed) <= 120.01


def test_dense_callout_stays_inside_unchanged_background():
    text = paragraph(Box(20, 100, 120, 125))
    background = PdfCurve(box=Box(10, 90, 130, 135), fill_background=True)
    before = copy.deepcopy(background)
    scale, placed = engine()._find_optimal_scale_and_layout(
        text, page_with(text, background), units("框内文字" * 50), apply_layout=True
    )
    assert placed
    assert 0 < scale < 1
    assert min(unit.box.y for unit in placed) >= 92
    assert max(unit.box.x2 for unit in placed) <= 120.01
    assert background == before


def test_punctuation_wraps_instead_of_hanging_outside_box():
    text = paragraph(Box(0, 0, 25, 80))
    placed, fits = engine()._layout_typesetting_units(
        units("测试，"), text.box, 1.0, 1.5, text
    )
    assert fits
    assert "".join(unit.try_get_unicode() for unit in placed) == "测试，"
    assert max(unit.box.x2 for unit in placed) <= 25.01
    assert placed[-1].box.y == placed[-2].box.y


def test_short_citation_can_use_its_original_panel_column():
    citation = paragraph(Box(20, 10, 45, 25))
    body = paragraph(Box(20, 40, 120, 75))
    background = PdfCurve(box=Box(10, 0, 130, 100), fill_background=True)
    page = page_with(citation, background)
    page.pdf_paragraph.append(body)
    scale, placed = engine()._find_optimal_scale_and_layout(
        citation, page, units("2017。）"), apply_layout=True
    )
    assert placed
    assert scale == 1.0
    assert citation.box.x2 == body.box.x2
    assert max(unit.box.x2 for unit in placed) <= body.box.x2


def test_oversized_unit_after_line_wrap_is_not_reported_as_fitting():
    text = paragraph(Box(0, 0, 30, 80))
    wide = TypesettingUnit(
        char=PdfCharacter(
            box=Box(0, 0, 50, 10),
            pdf_style=PdfStyle(font_id="base", font_size=10),
            char_unicode="W",
        )
    )
    _, fits = engine()._layout_typesetting_units(
        [*units("测试"), wide],
        text.box,
        1.0,
        1.5,
        text,
        use_english_line_break=False,
    )
    assert not fits


def rendered_text(paragraph):
    return "".join(
        composition.pdf_character.char_unicode
        for composition in paragraph.pdf_paragraph_composition
        if composition.pdf_character
    )


def test_unfittable_content_overflows_with_warning_instead_of_aborting(caplog):
    text = paragraph(Box(0, 0, 30, 80))
    wide = TypesettingUnit(
        char=PdfCharacter(
            box=Box(0, 0, 5000, 10),
            pdf_style=PdfStyle(font_id="base", font_size=10),
            char_unicode="W",
        )
    )
    # The scale search bottoms out at 0.1 for content that fits nowhere.
    engine().retypeset_with_precomputed_scale(text, page_with(text), [wide], 0.1)
    assert rendered_text(text) == "W"
    assert text.scale >= 0.5
    assert "body" in caplog.text
    assert "cannot fit" in caplog.text


def test_collapsed_debug_label_renders_quietly(caplog):
    # --debug layout labels have no debug_id and may be squeezed to ~0 height.
    label = paragraph(Box(69, 604.95, 525, 605))
    label.debug_id = None
    page = Page(
        page_number=0,
        cropbox=Cropbox(box=Box(0, 0, 600, 800)),
        pdf_paragraph=[label],
    )
    engine().retypeset_with_precomputed_scale(label, page, units("plain"), 1.0)
    assert rendered_text(label) == "plain"
    assert not [r for r in caplog.records if r.levelname == "WARNING"]


def test_dense_box_does_not_shrink_unrelated_body_text(monkeypatch):
    typesetter = engine()
    boxed = paragraph(Box(20, 100, 120, 125))
    plain = paragraph(Box(20, 200, 120, 230))
    plain.debug_id = "outside"
    background = PdfCurve(box=Box(10, 90, 130, 135), fill_background=True)
    page = page_with(boxed, background)
    page.pdf_paragraph.append(plain)
    monkeypatch.setattr(
        typesetter,
        "create_typesetting_units",
        lambda p, _fonts: units("测试" * (10 if p is boxed else 1)),
    )
    monkeypatch.setattr(
        typesetter,
        "_get_optimal_scale",
        lambda p, _page, _units: 0.6 if p is boxed else 1.0,
    )
    typesetter.preprocess_document(
        Document(page=[page]), SimpleNamespace(advance=lambda: None)
    )
    assert boxed.optimal_scale == 0.6
    assert plain.optimal_scale == 1.0
