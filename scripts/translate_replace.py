"""Translate PDFs selected in Finder, then replace them with verified output.

Run with this project's .venv/bin/python. Originals are retained in the
selected file's parent directory under .babeldoc-backups/<run ID>/.
"""

import fcntl
import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import pymupdf

TPDF = Path.home() / ".opencode" / "bin" / "tpdf"


def fingerprint(path: Path) -> tuple:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"文件不是普通文件（或已变为符号链接）：{path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size, digest.digest()


def pdf_pages(path: Path) -> int:
    with pymupdf.open(path) as document:
        if not document.is_pdf or document.needs_pass or document.is_repaired:
            raise ValueError(f"PDF 加密或格式不完整，未替换源文件：{path}")
        if document.page_count == 0:
            raise ValueError(f"PDF 没有页面：{path}")
        return document.page_count


def selected_file(value: str) -> Path:
    path = Path(value).expanduser().absolute()
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"请选择实际的 PDF 文件：{path}")
    if path.suffix.lower() != ".pdf":
        raise ValueError(f"目前仅支持 PDF 文件：{path.name}")
    # Normalize the parent so two Finder paths to the same directory share a lock.
    return path.parent.resolve() / path.name


def sync_file(path: Path) -> None:
    with path.open("rb") as stream:
        os.fsync(stream.fileno())


def run_translation(snapshot: Path, output: Path) -> str:
    env = os.environ.copy()
    env["PATH"] = (
        "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:"
        + env.get("PATH", "")
    )
    result = subprocess.run(  # noqa: S603
        [
            str(TPDF),
            str(snapshot),
            "--output",
            str(output),
            "--watermark-output-mode",
            "no_watermark",
        ],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        check=False,
    )
    if result.returncode != 0 or "✅ Translation complete" not in result.stdout:
        raise RuntimeError(f"翻译未成功完成，源文件未替换。\n{result.stdout[-4000:]}")
    return result.stdout


def translate_replace(source: Path) -> Path:
    backups = source.parent / ".babeldoc-backups"
    if backups.is_symlink():
        raise ValueError(f"备份目录不能是符号链接：{backups}")
    backups.mkdir(mode=0o700, exist_ok=True)
    lock_name = hashlib.sha256(os.fsencode(source.name)).hexdigest()
    with (backups / f".{lock_name}.lock").open("a") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"此文件正在翻译，请勿重复运行：{source.name}") from exc

        before = fingerprint(source)
        original_mode = stat.S_IMODE(source.stat().st_mode)
        # Keep output on the source volume so replacement is an atomic rename.
        with tempfile.TemporaryDirectory(prefix=".babeldoc-", dir=source.parent) as tmp:
            work = Path(tmp)
            snapshot = work / source.name
            shutil.copy2(source, snapshot)
            if fingerprint(snapshot)[-1] != before[-1] or fingerprint(source) != before:
                raise RuntimeError("源文件在准备期间发生变化，已停止。")
            page_count = pdf_pages(snapshot)
            output = work / "output"
            output.mkdir()
            run_translation(snapshot, output)
            candidates = list(output.glob("*.dual.pdf"))
            if len(candidates) != 1:
                raise RuntimeError("未找到唯一的双语 PDF，源文件未替换。")
            translated = candidates[0]
            if translated.is_symlink() or not translated.is_file():
                raise RuntimeError("翻译输出不是普通文件，源文件未替换。")
            if pdf_pages(translated) < page_count:
                raise RuntimeError("翻译输出缺少页面，源文件未替换。")
            if fingerprint(translated)[-1] == before[-1]:
                raise RuntimeError("输出与源文件完全相同，源文件未替换。")
            if fingerprint(source) != before:
                raise RuntimeError("源文件在翻译期间发生变化，已保留你的修改。")

            run_id = (
                datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
            )
            backup_dir = backups / run_id
            backup_dir.mkdir(mode=0o700)
            backup = backup_dir / source.name
            shutil.copy2(snapshot, backup)
            if fingerprint(backup)[-1] != before[-1]:
                raise RuntimeError("原件备份验证失败，源文件未替换。")
            sync_file(backup)
            translated.chmod(original_mode)
            sync_file(translated)
            if fingerprint(source) != before:
                raise RuntimeError("源文件在备份期间发生变化，已保留你的修改。")
            translated.replace(source)
    return backup


def main(argv: list[str] | None = None) -> int:
    values = sys.argv[1:] if argv is None else argv
    if not values:
        print("请从访达选择一个或多个 PDF 文件。", file=sys.stderr)
        return 1
    try:
        sources = list(dict.fromkeys(selected_file(value) for value in values))
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    failures = 0
    for source in sources:
        try:
            backup = translate_replace(source)
            print(f"已翻译并替换：{source}\n原件备份：{backup}", flush=True)
        except (OSError, RuntimeError, ValueError) as exc:
            failures += 1
            print(f"{source.name}：{exc}", file=sys.stderr, flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
