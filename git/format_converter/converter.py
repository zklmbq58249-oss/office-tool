from __future__ import annotations

import csv
import os
import subprocess
import time
import uuid
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable


class FileKind(str, Enum):
    POWERPOINT = "powerpoint"
    WORD = "word"
    EXCEL = "excel"

    @property
    def display_name(self) -> str:
        return {
            FileKind.POWERPOINT: "PowerPoint",
            FileKind.WORD: "Word",
            FileKind.EXCEL: "Excel",
        }[self]


SUPPORTED_EXTENSIONS: dict[str, FileKind] = {
    ".ppt": FileKind.POWERPOINT,
    ".pptx": FileKind.POWERPOINT,
    ".pps": FileKind.POWERPOINT,
    ".ppsx": FileKind.POWERPOINT,
    ".doc": FileKind.WORD,
    ".docx": FileKind.WORD,
    ".rtf": FileKind.WORD,
    ".xls": FileKind.EXCEL,
    ".xlsx": FileKind.EXCEL,
    ".xlsm": FileKind.EXCEL,
}


class ConversionError(RuntimeError):
    """Raised when a document cannot be converted."""


class ConversionCancelled(ConversionError):
    """Raised when an active Office conversion is cancelled."""


@dataclass(frozen=True)
class ConversionResult:
    source: Path
    output: Path
    kind: FileKind
    elapsed_seconds: float


def detect_file_kind(path: str | Path) -> FileKind:
    suffix = Path(path).suffix.lower()
    try:
        return SUPPORTED_EXTENSIONS[suffix]
    except KeyError as exc:
        supported = "、".join(sorted(SUPPORTED_EXTENSIONS))
        raise ConversionError(f"不支持 {suffix or '无扩展名'} 文件。支持：{supported}") from exc


def unique_pdf_path(source: str | Path, output_directory: str | Path) -> Path:
    source_path = Path(source)
    output_dir = Path(output_directory)
    candidate = output_dir / f"{source_path.stem}.pdf"
    counter = 1
    while candidate.exists():
        candidate = output_dir / f"{source_path.stem} ({counter}).pdf"
        counter += 1
    return candidate


def office_executable_exists(kind: FileKind) -> bool:
    executable = {
        FileKind.POWERPOINT: "POWERPNT.EXE",
        FileKind.WORD: "WINWORD.EXE",
        FileKind.EXCEL: "EXCEL.EXE",
    }[kind]
    roots = (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
    )
    relative_paths = (
        Path("Microsoft Office/root/Office16") / executable,
        Path("Microsoft Office/Office16") / executable,
        Path("Microsoft Office/root/Office15") / executable,
    )
    return any((root / relative).exists() for root in roots for relative in relative_paths)


ProgressCallback = Callable[[str], None]
CancellationCallback = Callable[[], bool]


def _running_office_process_ids(kind: FileKind) -> set[int] | None:
    executable = {
        FileKind.POWERPOINT: "POWERPNT.EXE",
        FileKind.WORD: "WINWORD.EXE",
        FileKind.EXCEL: "EXCEL.EXE",
    }[kind]
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            ["tasklist.exe", "/FI", f"IMAGENAME eq {executable}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation_flags,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None

    process_ids: set[int] = set()
    for row in csv.reader(completed.stdout.splitlines()):
        if len(row) < 2 or row[0].upper() != executable:
            continue
        try:
            process_ids.add(int(row[1]))
        except ValueError:
            continue
    return process_ids


def _terminate_process_id(process_id: int) -> None:
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.run(
            ["taskkill.exe", "/PID", str(process_id), "/T", "/F"],
            capture_output=True,
            text=True,
            creationflags=creation_flags,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return


def _terminate_process_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        _terminate_process_id(process.pid)
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _terminate_recorded_office_process(
    process_id_path: Path, baseline_process_ids: set[int] | None
) -> None:
    try:
        process_id = int(process_id_path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return
    if baseline_process_ids is not None and process_id not in baseline_process_ids:
        _terminate_process_id(process_id)


class OfficeConverter:
    """Convert Office documents to PDF through the installed Microsoft Office."""

    def __init__(self, script_path: str | Path | None = None) -> None:
        default_script = Path(__file__).resolve().parent.parent / "scripts" / "office_to_pdf.ps1"
        self.script_path = Path(script_path) if script_path else default_script

    def convert(
        self,
        source: str | Path,
        output_directory: str | Path | None = None,
        on_progress: ProgressCallback | None = None,
        timeout_seconds: int = 300,
        should_cancel: CancellationCallback | None = None,
    ) -> ConversionResult:
        source_path = Path(source).expanduser().resolve()
        if not source_path.is_file():
            raise ConversionError(f"找不到源文件：{source_path}")

        kind = detect_file_kind(source_path)
        output_dir = (
            Path(output_directory).expanduser().resolve()
            if output_directory
            else source_path.parent
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = unique_pdf_path(source_path, output_dir)
        process_id_path = output_dir / f".officeflow-office-{uuid.uuid4().hex}.pid"

        if not self.script_path.is_file():
            raise ConversionError(f"转换组件缺失：{self.script_path}")

        if on_progress:
            on_progress(f"正在调用 {kind.display_name} 导出 PDF")

        command = [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script_path),
            "-InputPath",
            str(source_path),
            "-OutputPath",
            str(output_path),
            "-Kind",
            kind.value,
            "-ProcessIdPath",
            str(process_id_path),
        ]
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        started_at = time.perf_counter()
        timeout = max(1, int(timeout_seconds))
        baseline_process_ids = _running_office_process_ids(kind)
        process: subprocess.Popen[str] | None = None
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creation_flags,
            )
            deadline = time.monotonic() + timeout
            while True:
                if should_cancel and should_cancel():
                    _terminate_recorded_office_process(
                        process_id_path, baseline_process_ids
                    )
                    _terminate_process_tree(process)
                    raise ConversionCancelled("任务已取消")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _terminate_recorded_office_process(
                        process_id_path, baseline_process_ids
                    )
                    _terminate_process_tree(process)
                    raise ConversionError(
                        f"转换超时（超过 {timeout} 秒），"
                        "请检查文档是否弹出了确认窗口。"
                    )
                try:
                    stdout, stderr = process.communicate(timeout=min(0.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except ConversionCancelled:
            output_path.unlink(missing_ok=True)
            raise
        except ConversionError:
            output_path.unlink(missing_ok=True)
            raise
        except OSError as exc:
            output_path.unlink(missing_ok=True)
            raise ConversionError(f"无法启动 PowerShell 转换组件：{exc}") from exc
        finally:
            process_id_path.unlink(missing_ok=True)

        if process.returncode != 0:
            message = _extract_error_message(stderr, stdout)
            if output_path.exists():
                output_path.unlink(missing_ok=True)
            raise ConversionError(message)

        if not output_path.is_file() or output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
            raise ConversionError("Office 未生成有效的 PDF 文件。")

        return ConversionResult(
            source=source_path,
            output=output_path,
            kind=kind,
            elapsed_seconds=time.perf_counter() - started_at,
        )


def _extract_error_message(stderr: str, stdout: str) -> str:
    combined = "\n".join(part.strip() for part in (stderr, stdout) if part.strip())
    if not combined:
        return "Office 转换失败，但未返回详细错误。"

    clean_lines = []
    for line in combined.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("At ", "+ CategoryInfo", "+ FullyQualifiedErrorId")):
            continue
        clean_lines.append(stripped)
    detail = " ".join(clean_lines)[:500]
    return f"转换失败：{detail}"
