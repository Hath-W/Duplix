from __future__ import annotations

import os
import stat as stat_module
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path
from threading import Event
from typing import Callable, Literal


class FileSide(Enum):
    SINGLE = "single"
    FIRST = "first"
    SECOND = "second"


class ScanCancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class FileRecord:
    path: Path
    root: Path
    side: FileSide
    size: int
    modified_ns: int
    device: int
    inode: int


@dataclass(frozen=True, slots=True)
class DuplicateGroup:
    digest: str
    size: int
    files: tuple[FileRecord, ...]

    @property
    def suggested_deletions(self) -> tuple[FileRecord, ...]:
        if self.files[0].side is FileSide.SINGLE:
            return self.files[1:]
        return tuple(file for file in self.files if file.side is FileSide.SECOND)

    @property
    def reclaimable_bytes(self) -> int:
        return self.size * len(self.suggested_deletions)


@dataclass(frozen=True, slots=True)
class ScanIssue:
    path: Path
    message: str


@dataclass(frozen=True, slots=True)
class ScanProgress:
    phase: Literal["discovering", "hashing", "done"]
    files_discovered: int
    files_hashed: int
    candidate_files: int
    current_path: Path | None = None


@dataclass(frozen=True, slots=True)
class ScanResult:
    groups: tuple[DuplicateGroup, ...]
    files_discovered: int
    files_hashed: int
    issues: tuple[ScanIssue, ...]

    @property
    def duplicate_files(self) -> int:
        return sum(len(group.files) for group in self.groups)

    @property
    def reclaimable_bytes(self) -> int:
        return sum(group.reclaimable_bytes for group in self.groups)


ProgressCallback = Callable[[ScanProgress], None]


class DuplicateScanner:
    def __init__(self, hash_chunk_size: int = 1024 * 1024) -> None:
        if hash_chunk_size <= 0:
            raise ValueError("hash_chunk_size must be positive")
        self._hash_chunk_size = hash_chunk_size

    def scan_folder(
        self,
        folder: Path | str,
        *,
        cancelled: Event | None = None,
        progress: ProgressCallback | None = None,
    ) -> ScanResult:
        root = self._prepare_root(folder)
        issues: list[ScanIssue] = []
        files = self._discover_files(
            root, FileSide.SINGLE, issues, cancelled, progress
        )
        candidates = self._same_folder_candidates(files)
        groups, files_hashed = self._hash_and_group(
            candidates, False, issues, cancelled, progress, len(files)
        )
        self._emit_progress(
            progress, "done", len(files), files_hashed, len(candidates), None
        )
        return ScanResult(groups, len(files), files_hashed, tuple(issues))

    def compare_folders(
        self,
        first_folder: Path | str,
        second_folder: Path | str,
        *,
        cancelled: Event | None = None,
        progress: ProgressCallback | None = None,
    ) -> ScanResult:
        first_root = self._prepare_root(first_folder)
        second_root = self._prepare_root(second_folder)
        self._validate_distinct_roots(first_root, second_root)

        issues: list[ScanIssue] = []
        first_files = self._discover_files(
            first_root, FileSide.FIRST, issues, cancelled, progress
        )
        second_files = self._discover_files(
            second_root, FileSide.SECOND, issues, cancelled, progress
        )
        all_files = first_files + second_files
        candidates = self._cross_folder_candidates(first_files, second_files)
        groups, files_hashed = self._hash_and_group(
            candidates, True, issues, cancelled, progress, len(all_files)
        )
        self._emit_progress(
            progress, "done", len(all_files), files_hashed, len(candidates), None
        )
        return ScanResult(groups, len(all_files), files_hashed, tuple(issues))

    @staticmethod
    def _prepare_root(folder: Path | str) -> Path:
        try:
            root = Path(folder).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise ValueError(f"Folder is not accessible: {folder}") from error
        if not root.is_dir():
            raise ValueError(f"Not a folder: {root}")
        return root

    @staticmethod
    def _validate_distinct_roots(first_root: Path, second_root: Path) -> None:
        if (
            first_root == second_root
            or first_root in second_root.parents
            or second_root in first_root.parents
        ):
            raise ValueError("Comparison folders must not overlap")

    def _discover_files(
        self,
        root: Path,
        side: FileSide,
        issues: list[ScanIssue],
        cancelled: Event | None,
        progress: ProgressCallback | None,
    ) -> list[FileRecord]:
        files: list[FileRecord] = []
        pending = [root]

        while pending:
            self._raise_if_cancelled(cancelled)
            directory = pending.pop()
            try:
                with os.scandir(directory) as entries:
                    ordered_entries = sorted(entries, key=lambda entry: entry.name.casefold())
            except OSError as error:
                issues.append(ScanIssue(directory, str(error)))
                continue

            for entry in ordered_entries:
                self._raise_if_cancelled(cancelled)
                path = Path(entry.path)
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(path)
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    stat = path.lstat()
                except OSError as error:
                    issues.append(ScanIssue(path, str(error)))
                    continue

                files.append(
                    FileRecord(
                        path=path,
                        root=root,
                        side=side,
                        size=stat.st_size,
                        modified_ns=stat.st_mtime_ns,
                        device=stat.st_dev,
                        inode=stat.st_ino,
                    )
                )
                self._emit_progress(
                    progress,
                    "discovering",
                    len(files),
                    0,
                    0,
                    path,
                )

        return files

    @staticmethod
    def _same_folder_candidates(files: list[FileRecord]) -> list[FileRecord]:
        by_size: dict[int, list[FileRecord]] = defaultdict(list)
        for file in files:
            by_size[file.size].append(file)
        return [
            file
            for same_size_files in by_size.values()
            if len(same_size_files) > 1
            for file in same_size_files
        ]

    @staticmethod
    def _cross_folder_candidates(
        first_files: list[FileRecord], second_files: list[FileRecord]
    ) -> list[FileRecord]:
        first_sizes = {file.size for file in first_files}
        second_sizes = {file.size for file in second_files}
        shared_sizes = first_sizes & second_sizes
        return [
            file for file in first_files + second_files if file.size in shared_sizes
        ]

    def _hash_and_group(
        self,
        candidates: list[FileRecord],
        require_both_sides: bool,
        issues: list[ScanIssue],
        cancelled: Event | None,
        progress: ProgressCallback | None,
        files_discovered: int,
    ) -> tuple[tuple[DuplicateGroup, ...], int]:
        by_content: dict[tuple[int, str], list[FileRecord]] = defaultdict(list)
        files_hashed = 0

        for file in candidates:
            self._raise_if_cancelled(cancelled)
            digest = self._hash_file(file, issues, cancelled)
            if digest is not None:
                by_content[(file.size, digest)].append(file)
            files_hashed += 1
            self._emit_progress(
                progress,
                "hashing",
                files_discovered,
                files_hashed,
                len(candidates),
                file.path,
            )

        groups: list[DuplicateGroup] = []
        for (size, digest), matching_files in by_content.items():
            if len(matching_files) < 2:
                continue
            sides = {file.side for file in matching_files}
            if require_both_sides and not {
                FileSide.FIRST,
                FileSide.SECOND,
            }.issubset(sides):
                continue
            ordered_files = tuple(
                sorted(
                    matching_files,
                    key=lambda file: (
                        self._side_order(file.side),
                        str(file.path).casefold(),
                    ),
                )
            )
            groups.append(DuplicateGroup(digest, size, ordered_files))

        groups.sort(
            key=lambda group: (
                -group.reclaimable_bytes,
                -group.size,
                str(group.files[0].path).casefold(),
            )
        )
        return tuple(groups), files_hashed

    def _hash_file(
        self,
        file: FileRecord,
        issues: list[ScanIssue],
        cancelled: Event | None,
    ) -> str | None:
        try:
            initial_stat = file.path.lstat()
            if not self.matches_snapshot(file, initial_stat):
                issues.append(ScanIssue(file.path, "File changed before it was hashed"))
                return None

            digest = sha256()
            with file.path.open("rb") as stream:
                while chunk := stream.read(self._hash_chunk_size):
                    self._raise_if_cancelled(cancelled)
                    digest.update(chunk)

            final_stat = file.path.lstat()
            if (
                final_stat.st_size != initial_stat.st_size
                or final_stat.st_mtime_ns != initial_stat.st_mtime_ns
                or final_stat.st_dev != initial_stat.st_dev
                or final_stat.st_ino != initial_stat.st_ino
            ):
                issues.append(ScanIssue(file.path, "File changed while it was hashed"))
                return None
            return digest.hexdigest()
        except OSError as error:
            issues.append(ScanIssue(file.path, str(error)))
            return None

    @staticmethod
    def matches_snapshot(file: FileRecord, current_stat: os.stat_result) -> bool:
        return (
            stat_module.S_ISREG(current_stat.st_mode)
            and current_stat.st_size == file.size
            and current_stat.st_mtime_ns == file.modified_ns
            and current_stat.st_dev == file.device
            and current_stat.st_ino == file.inode
        )

    @staticmethod
    def _raise_if_cancelled(cancelled: Event | None) -> None:
        if cancelled is not None and cancelled.is_set():
            raise ScanCancelled

    @staticmethod
    def _side_order(side: FileSide) -> int:
        return {
            FileSide.SINGLE: 0,
            FileSide.FIRST: 0,
            FileSide.SECOND: 1,
        }[side]

    @staticmethod
    def _emit_progress(
        progress: ProgressCallback | None,
        phase: Literal["discovering", "hashing", "done"],
        files_discovered: int,
        files_hashed: int,
        candidate_files: int,
        current_path: Path | None,
    ) -> None:
        if progress is not None:
            progress(
                ScanProgress(
                    phase,
                    files_discovered,
                    files_hashed,
                    candidate_files,
                    current_path,
                )
            )