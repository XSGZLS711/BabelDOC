import json
from types import SimpleNamespace

from babeldoc.main import create_json_progress_handler
from babeldoc.main import create_parser


def _emit(capsys, event):
    _, handler = create_json_progress_handler()
    handler(event)
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


def test_progress_json_flag_defaults_to_off():
    parser = create_parser()

    assert parser.parse_args([]).progress_json is False
    assert parser.parse_args(["--progress-json"]).progress_json is True


def test_progress_event_is_one_versioned_json_line(capsys):
    lines = _emit(
        capsys,
        {
            "type": "progress_update",
            "stage": "Typesetting",
            "stage_progress": 50,
            "overall_progress": 37.5,
            "part_index": 1,
            "total_parts": 2,
        },
    )

    assert lines == [
        {
            "babeldoc_progress": 1,
            "type": "progress_update",
            "stage": "Typesetting",
            "overall_progress": 37.5,
            "part_index": 1,
            "total_parts": 2,
        }
    ]


def test_finish_reports_generated_files_only(capsys):
    result = SimpleNamespace(
        mono_pdf_path=None,
        dual_pdf_path="/out/论文.zh.dual.pdf",
        no_watermark_mono_pdf_path=None,
        no_watermark_dual_pdf_path="/out/论文.no_watermark.zh.dual.pdf",
    )

    lines = _emit(capsys, {"type": "finish", "translate_result": result})

    assert lines == [
        {
            "babeldoc_progress": 1,
            "type": "finish",
            "outputs": {
                "dual": "/out/论文.zh.dual.pdf",
                "no_watermark_dual": "/out/论文.no_watermark.zh.dual.pdf",
            },
        }
    ]


def test_error_with_line_breaks_stays_on_one_line(capsys):
    lines = _emit(capsys, {"type": "error", "error": ValueError("bad\npage")})

    assert lines == [{"babeldoc_progress": 1, "type": "error", "error": "bad\npage"}]


def test_unknown_events_are_not_printed(capsys):
    assert _emit(capsys, {"type": "stage_summary", "stages": []}) == []
