from __future__ import annotations

import os
import shutil
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator


def _remove_staging_directory(path: Path, attempts: int = 4) -> None:
    last_error: OSError | None = None
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            last_error = exc
            if attempt + 1 < attempts:
                time.sleep(0.05 * (attempt + 1))
    raise OSError(f"无法清理 OfficeFlow 临时目录：{path}") from last_error


def unique_file_path(path: Path) -> Path:
    if not path.exists():
        return path
    index = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def unique_directory_path(path: Path) -> Path:
    if not path.exists():
        return path
    index = 1
    while True:
        candidate = path.with_name(f"{path.name} ({index})")
        if not candidate.exists():
            return candidate
        index += 1


@dataclass
class OutputTransaction:
    final_directory: Path
    staging_directory: Path
    _committed: bool = field(default=False, init=False)

    def commit(
        self, outputs: Iterable[Path], *, auto_rename: bool = True
    ) -> tuple[Path, ...]:
        if self._committed:
            raise RuntimeError("输出事务已经提交")

        staging_root = self.staging_directory.resolve()
        output_paths = tuple(Path(path).resolve() for path in outputs)
        relative_outputs: list[Path] = []
        for output in output_paths:
            try:
                relative = output.relative_to(staging_root)
            except ValueError as exc:
                raise OSError(f"转换器输出超出暂存目录：{output}") from exc
            if not relative.parts or not output.is_file() or output.stat().st_size == 0:
                raise OSError(f"转换器未生成有效输出文件：{output}")
            relative_outputs.append(relative)

        staged_items = sorted(
            self.staging_directory.iterdir(), key=lambda path: path.name.casefold()
        )
        if not staged_items:
            raise OSError("转换器未生成任何输出文件")

        destinations: dict[str, Path] = {}
        reserved_names: set[str] = set()
        for staged_item in staged_items:
            proposed = self.final_directory / staged_item.name
            if not auto_rename and proposed.exists():
                raise FileExistsError(f"输出已存在：{proposed}")
            destination = proposed
            counter = 1
            while destination.exists() or destination.name.casefold() in reserved_names:
                if not auto_rename:
                    raise FileExistsError(f"输出已存在：{destination}")
                if staged_item.is_dir():
                    destination = proposed.with_name(f"{proposed.name} ({counter})")
                else:
                    destination = proposed.with_name(
                        f"{proposed.stem} ({counter}){proposed.suffix}"
                    )
                counter += 1
            destinations[staged_item.name] = destination
            reserved_names.add(destination.name.casefold())

        moved: list[tuple[Path, Path]] = []
        try:
            for staged_item in staged_items:
                destination = destinations[staged_item.name]
                while True:
                    try:
                        os.rename(staged_item, destination)
                        break
                    except FileExistsError:
                        if not auto_rename:
                            raise
                        proposed = self.final_directory / staged_item.name
                        counter = 1
                        while True:
                            if staged_item.is_dir():
                                candidate = proposed.with_name(
                                    f"{proposed.name} ({counter})"
                                )
                            else:
                                candidate = proposed.with_name(
                                    f"{proposed.stem} ({counter}){proposed.suffix}"
                                )
                            if (
                                not candidate.exists()
                                and candidate.name.casefold() not in reserved_names
                            ):
                                destination = candidate
                                destinations[staged_item.name] = destination
                                reserved_names.add(destination.name.casefold())
                                break
                            counter += 1
                moved.append((staged_item, destination))
        except BaseException:
            for staged_item, destination in reversed(moved):
                if destination.exists() and not staged_item.exists():
                    os.rename(destination, staged_item)
            raise

        self._committed = True
        committed_outputs = []
        for relative in relative_outputs:
            committed_root = destinations[relative.parts[0]]
            committed_outputs.append(committed_root.joinpath(*relative.parts[1:]))
        return tuple(committed_outputs)


@contextmanager
def atomic_output_transaction(final_directory: Path) -> Iterator[OutputTransaction]:
    final_directory = final_directory.expanduser().resolve()
    final_directory.mkdir(parents=True, exist_ok=True)
    staging = final_directory / f".officeflow-task-{uuid.uuid4().hex}"
    staging.mkdir(parents=False)
    transaction = OutputTransaction(final_directory, staging)
    try:
        yield transaction
    finally:
        if staging.exists() and staging.name.startswith(".officeflow-task-"):
            _remove_staging_directory(staging)


@contextmanager
def atomic_output_file(final_path: Path) -> Iterator[tuple[Path, Path]]:
    final_path.parent.mkdir(parents=True, exist_ok=True)
    final_path = unique_file_path(final_path)
    temporary = final_path.with_name(
        f".officeflow-{uuid.uuid4().hex}-{final_path.stem}.tmp{final_path.suffix}"
    )
    try:
        yield temporary, final_path
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise OSError("转换器未生成有效输出文件")
        os.rename(temporary, final_path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


@contextmanager
def atomic_output_directory(final_path: Path) -> Iterator[tuple[Path, Path]]:
    final_path.parent.mkdir(parents=True, exist_ok=True)
    final_path = unique_directory_path(final_path)
    temporary = final_path.parent / f".officeflow-{uuid.uuid4().hex}-{final_path.name}"
    temporary.mkdir(parents=False)
    try:
        yield temporary, final_path
        if not any(temporary.iterdir()):
            raise OSError("转换器未生成任何输出文件")
        os.rename(temporary, final_path)
    except BaseException:
        if temporary.exists() and temporary.name.startswith(".officeflow-"):
            _remove_staging_directory(temporary)
        raise
