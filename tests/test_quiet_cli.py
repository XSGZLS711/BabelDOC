from types import SimpleNamespace

from babeldoc.main import create_parser
from babeldoc.main import create_progress_handler


def test_quiet_flag_is_available():
    args = create_parser().parse_args(["--quiet"])

    assert args.quiet is True


def test_compact_progress_reuses_one_task():
    progress, handler = create_progress_handler(
        SimpleNamespace(use_rich_pbar=True),
        compact=True,
    )

    handler(
        {
            "type": "progress_start",
            "stage": "Parse PDF",
            "overall_progress": 0,
            "part_index": 1,
            "total_parts": 2,
        }
    )
    handler(
        {
            "type": "progress_update",
            "stage": "Translate Paragraphs",
            "overall_progress": 37,
            "part_index": 1,
            "total_parts": 2,
        }
    )

    assert len(progress.tasks) == 1
    assert progress.tasks[0].completed == 37
    assert progress.tasks[0].description == "Translate Paragraphs (1/2)"

    handler(
        {
            "type": "progress_end",
            "stage": "Translate Paragraphs",
            "overall_progress": 40,
            "part_index": 1,
            "total_parts": 2,
        }
    )
    handler({"type": "finish"})

    assert len(progress.tasks) == 1
    assert progress.tasks[0].completed == 100
    assert progress.tasks[0].description == "Complete"
