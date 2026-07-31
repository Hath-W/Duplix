from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from duplix.recycle import recycle_selected
from duplix.scanner import DuplicateScanner, FileSide


class DuplicateScannerTests(TestCase):
    def setUp(self) -> None:
        self.scanner = DuplicateScanner(hash_chunk_size=3)

    def test_scan_folder_groups_only_exact_content_matches(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "original.txt").write_text("same data", encoding="utf-8")
            (root / "copy.txt").write_text("same data", encoding="utf-8")
            (root / "same-size.txt").write_text("different", encoding="utf-8")

            result = self.scanner.scan_folder(root)

            self.assertEqual(len(result.groups), 1)
            self.assertEqual(
                {file.path.name for file in result.groups[0].files},
                {"copy.txt", "original.txt"},
            )
            self.assertEqual(len(result.groups[0].suggested_deletions), 1)
            self.assertEqual(result.reclaimable_bytes, len("same data"))

    def test_compare_folders_requires_a_match_on_each_side(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            first = root / "first"
            second = root / "second"
            first.mkdir()
            second.mkdir()
            (first / "reference.bin").write_bytes(b"shared")
            (second / "duplicate.bin").write_bytes(b"shared")
            (first / "local-one.bin").write_bytes(b"private")
            (first / "local-two.bin").write_bytes(b"private")

            result = self.scanner.compare_folders(first, second)

            self.assertEqual(len(result.groups), 1)
            group = result.groups[0]
            self.assertEqual(
                {file.side for file in group.files},
                {FileSide.FIRST, FileSide.SECOND},
            )
            self.assertEqual(
                [file.path.name for file in group.suggested_deletions],
                ["duplicate.bin"],
            )

    def test_compare_folders_rejects_overlapping_roots(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            first = Path(temporary_directory)
            nested = first / "nested"
            nested.mkdir()

            with self.assertRaisesRegex(ValueError, "must not overlap"):
                self.scanner.compare_folders(first, nested)

    def test_recycle_selected_rechecks_the_file_snapshot(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "keep.txt").write_text("duplicate", encoding="utf-8")
            changed = root / "changed.txt"
            changed.write_text("duplicate", encoding="utf-8")
            group = self.scanner.scan_folder(root).groups[0]
            changed.write_text("now different", encoding="utf-8")
            recycle_calls: list[str] = []

            result = recycle_selected(
                (group,),
                (changed,),
                recycle_operation=recycle_calls.append,
            )

            self.assertEqual(recycle_calls, [])
            self.assertEqual(result.recycled, ())
            self.assertEqual(result.failures[0].path, changed)

    def test_recycle_selected_never_removes_every_copy(self) -> None:
        with TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "one.txt").write_text("duplicate", encoding="utf-8")
            (root / "two.txt").write_text("duplicate", encoding="utf-8")
            group = self.scanner.scan_folder(root).groups[0]

            with self.assertRaisesRegex(ValueError, "must be kept"):
                recycle_selected(
                    (group,),
                    (file.path for file in group.files),
                    recycle_operation=lambda path: None,
                )