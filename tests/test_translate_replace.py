import fcntl
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from scripts import translate_replace as shortcut


def write_pdf(path: Path, text: str = "Original document", pages: int = 1):
    with pymupdf.open() as doc:
        for _ in range(pages):
            doc.new_page().insert_text((72, 72), text)
        doc.save(path)


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "My notes 中文.PDF"
    write_pdf(path)
    return path


def successful_translation(_snapshot, output):
    write_pdf(output / "result.zh.dual.pdf", "Translated document")


def test_success_preserves_name_permissions_and_exact_backup(source, monkeypatch):
    original = source.read_bytes()
    source.chmod(0o640)
    monkeypatch.setattr(shortcut, "run_translation", successful_translation)

    backup = shortcut.translate_replace(source)

    assert source.name == "My notes 中文.PDF"
    assert source.read_bytes() != original
    assert backup.read_bytes() == original
    assert backup.is_relative_to(source.parent / ".babeldoc-backups")
    assert source.stat().st_mode & 0o777 == 0o640
    assert "Translated document" in pymupdf.open(source)[0].get_text()
    assert set(source.parent.iterdir()) == {source, source.parent / ".babeldoc-backups"}


@pytest.mark.parametrize(
    "failure", ["api", "missing", "invalid", "ambiguous", "unchanged"]
)
def test_unsuccessful_output_never_replaces_original(source, monkeypatch, failure):
    original = source.read_bytes()

    def translate(snapshot, output):
        if failure == "api":
            raise RuntimeError("API unavailable")
        if failure == "invalid":
            (output / "result.dual.pdf").write_text("not a PDF")
        elif failure == "ambiguous":
            successful_translation(snapshot, output)
            write_pdf(output / "second.dual.pdf")
        elif failure == "unchanged":
            (output / "result.dual.pdf").write_bytes(snapshot.read_bytes())

    monkeypatch.setattr(shortcut, "run_translation", translate)
    with pytest.raises((RuntimeError, ValueError)):
        shortcut.translate_replace(source)
    assert source.read_bytes() == original
    assert not list((source.parent / ".babeldoc-backups").glob("*/*.PDF"))


def test_missing_pages_never_replaces_original(source, monkeypatch):
    source.unlink()
    write_pdf(source, pages=2)
    original = source.read_bytes()
    monkeypatch.setattr(shortcut, "run_translation", successful_translation)
    with pytest.raises(RuntimeError, match="缺少页面"):
        shortcut.translate_replace(source)
    assert source.read_bytes() == original


def test_edits_during_translation_are_preserved(source, monkeypatch):
    def translate(snapshot, output):
        successful_translation(snapshot, output)
        source.unlink()
        write_pdf(source, "User changed the file while translation ran")

    monkeypatch.setattr(shortcut, "run_translation", translate)
    with pytest.raises(RuntimeError, match="发生变化"):
        shortcut.translate_replace(source)
    assert "User changed" in pymupdf.open(source)[0].get_text()


def test_backup_failure_leaves_original_intact(source, monkeypatch):
    original = source.read_bytes()
    copy = shortcut.shutil.copy2

    def fail_backup(src, dst):
        if ".babeldoc-backups" in Path(dst).parts:
            raise OSError("disk full")
        return copy(src, dst)

    monkeypatch.setattr(shortcut, "run_translation", successful_translation)
    monkeypatch.setattr(shortcut.shutil, "copy2", fail_backup)
    with pytest.raises(OSError, match="disk full"):
        shortcut.translate_replace(source)
    assert source.read_bytes() == original


def test_preflight_rejects_non_pdf_before_translating_anything(source, monkeypatch):
    other = source.with_suffix(".txt")
    other.write_text("not a PDF")
    calls = []
    monkeypatch.setattr(shortcut, "translate_replace", lambda path: calls.append(path))
    assert shortcut.main([str(source), str(other)]) == 1
    assert calls == []


def test_symlinks_are_not_replaced(source):
    link = source.parent / "link.pdf"
    link.symlink_to(source)
    with pytest.raises(ValueError, match="实际的 PDF"):
        shortcut.selected_file(str(link))
    assert link.is_symlink()


def test_second_run_on_busy_file_is_rejected(source, monkeypatch):
    backups = source.parent / ".babeldoc-backups"
    backups.mkdir()
    key = hashlib.sha256(os.fsencode(source.name)).hexdigest()
    monkeypatch.setattr(shortcut, "run_translation", successful_translation)
    with (backups / f".{key}.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        with pytest.raises(RuntimeError, match="正在翻译"):
            shortcut.translate_replace(source)


def test_zero_exit_without_completion_is_rejected(source, tmp_path, monkeypatch):
    monkeypatch.setattr(
        shortcut.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0, stdout="translation error"
        ),
    )
    with pytest.raises(RuntimeError, match="未成功完成"):
        shortcut.run_translation(source, tmp_path / "output")


def test_shell_metacharacters_are_passed_as_literal_arguments(tmp_path, monkeypatch):
    source = tmp_path / "notes $(touch unexpected); 中文.pdf"
    captured = {}

    def run(args, **kwargs):
        captured["args"] = args
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout="✅ Translation complete")

    monkeypatch.setattr(shortcut.subprocess, "run", run)
    shortcut.run_translation(source, tmp_path / "output")
    assert captured["args"][1] == str(source)
    assert not captured.get("shell", False)
    assert captured["env"]["PATH"].startswith("/opt/homebrew/bin:")
