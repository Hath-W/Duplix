from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from .scanner import DuplicateGroup, DuplicateScanner, FileRecord, FileSide


@dataclass(frozen=True, slots=True)
class RecycleFailure:
    path: Path
    message: str


@dataclass(frozen=True, slots=True)
class RecycleResult:
    recycled: tuple[Path, ...]
    failures: tuple[RecycleFailure, ...]


RecycleOperation = Callable[[str], None]


def recycle_selected(
    groups: Iterable[DuplicateGroup],
    selected_paths: Iterable[Path],
    *,
    recycle_operation: RecycleOperation | None = None,
) -> RecycleResult:
    group_list = tuple(groups)
    selected = {Path(path) for path in selected_paths}
    records = {
        file.path: file for group in group_list for file in group.files
    }

    unknown_paths = selected - records.keys()
    if unknown_paths:
        raise ValueError("Selection contains a file that is not in the scan results")

    for group in group_list:
        group_paths = {file.path for file in group.files}
        if group_paths and group_paths <= selected:
            raise ValueError("At least one copy in every duplicate group must be kept")

    if any(records[path].side is FileSide.FIRST for path in selected):
        raise ValueError("Files in folder A are protected during comparison")

    recycled: list[Path] = []
    failures: list[RecycleFailure] = []
    operation = recycle_operation or _send_to_recycle_bin
    for path in sorted(selected, key=lambda item: str(item).casefold()):
        record = records[path]
        failure = _validate_snapshot(record)
        if failure is not None:
            failures.append(failure)
            continue
        try:
            operation(str(path))
        except (OSError, RuntimeError) as error:
            failures.append(RecycleFailure(path, str(error)))
        else:
            recycled.append(path)

    return RecycleResult(tuple(recycled), tuple(failures))


def _send_to_recycle_bin(path: str) -> None:
    try:
        from send2trash import send2trash
    except ModuleNotFoundError as error:
        raise RuntimeError("Send2Trash is not installed") from error
    send2trash(path)


def _validate_snapshot(file: FileRecord) -> RecycleFailure | None:
    try:
        current_stat = file.path.lstat()
    except OSError as error:
        return RecycleFailure(file.path, str(error))
    if not DuplicateScanner.matches_snapshot(file, current_stat):
        return RecycleFailure(file.path, "File changed after the scan; scan again")
    return None