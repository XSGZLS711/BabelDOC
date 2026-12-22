from pathlib import Path

from babeldoc.docvision import doclayout
from babeldoc.docvision.doclayout import OnnxModel


def test_prune_keeps_only_the_current_entry(monkeypatch, tmp_path):
    monkeypatch.setattr(doclayout, "COREML_CACHE_FOLDER", tmp_path)
    (tmp_path / "current").mkdir()
    (tmp_path / "stale").mkdir()

    OnnxModel._prune_coreml_cache(keep="current")

    assert [entry.name for entry in tmp_path.iterdir()] == ["current"]


def test_unreadable_cache_does_not_stop_the_model_load(monkeypatch, tmp_path):
    def denied(_self):
        raise PermissionError("denied")

    monkeypatch.setattr(doclayout, "COREML_CACHE_FOLDER", tmp_path)
    monkeypatch.setattr(Path, "iterdir", denied)

    OnnxModel._prune_coreml_cache(keep="current")
