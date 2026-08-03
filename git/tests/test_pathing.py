import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from format_converter.pathing import atomic_output_transaction


class OutputTransactionTests(unittest.TestCase):
    def test_commit_failure_rolls_back_already_moved_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "output"
            with self.assertRaisesRegex(PermissionError, "simulated commit failure"):
                with atomic_output_transaction(output) as transaction:
                    first = transaction.staging_directory / "first.txt"
                    second = transaction.staging_directory / "second.txt"
                    first.write_text("first", encoding="utf-8")
                    second.write_text("second", encoding="utf-8")
                    real_rename = os.rename
                    move_count = 0

                    def flaky_rename(source, destination):
                        nonlocal move_count
                        source_path = Path(source)
                        if source_path.parent == transaction.staging_directory:
                            move_count += 1
                            if move_count == 2:
                                raise PermissionError("simulated commit failure")
                        return real_rename(source, destination)

                    with patch(
                        "format_converter.pathing.os.rename",
                        side_effect=flaky_rename,
                    ):
                        transaction.commit((first, second))

            self.assertEqual(list(output.glob("*")), [])

    def test_commit_maps_nested_outputs_and_renames_existing_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "output"
            existing = output / "pages"
            existing.mkdir(parents=True)
            (existing / "keep.txt").write_text("keep", encoding="utf-8")

            with atomic_output_transaction(output) as transaction:
                staged_directory = transaction.staging_directory / "pages"
                staged_directory.mkdir()
                staged_output = staged_directory / "page-1.png"
                staged_output.write_bytes(b"png")
                committed = transaction.commit((staged_output,))

            self.assertEqual(committed, (output / "pages (1)" / "page-1.png",))
            self.assertEqual((existing / "keep.txt").read_text(encoding="utf-8"), "keep")
            self.assertTrue(committed[0].is_file())

    def test_racing_destination_is_preserved_and_output_is_renamed(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "output"
            real_rename = os.rename
            with atomic_output_transaction(output) as transaction:
                staged = transaction.staging_directory / "result.txt"
                staged.write_text("converted", encoding="utf-8")
                raced = False

                def racing_rename(source, destination):
                    nonlocal raced
                    if not raced and Path(source) == staged:
                        raced = True
                        Path(destination).write_text("other process", encoding="utf-8")
                        raise FileExistsError(destination)
                    return real_rename(source, destination)

                with patch(
                    "format_converter.pathing.os.rename",
                    side_effect=racing_rename,
                ):
                    committed = transaction.commit((staged,))

            self.assertEqual(
                (output / "result.txt").read_text(encoding="utf-8"),
                "other process",
            )
            self.assertEqual(committed, (output / "result (1).txt",))
            self.assertEqual(committed[0].read_text(encoding="utf-8"), "converted")

    def test_locked_staging_cleanup_is_retried(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "output"
            real_rmtree = shutil.rmtree
            attempts = 0

            def temporarily_locked(path):
                nonlocal attempts
                attempts += 1
                if attempts < 3:
                    raise PermissionError("simulated file lock")
                return real_rmtree(path)

            with patch(
                "format_converter.pathing.shutil.rmtree",
                side_effect=temporarily_locked,
            ):
                with atomic_output_transaction(output) as transaction:
                    (transaction.staging_directory / "partial.tmp").write_bytes(b"x")

            self.assertEqual(attempts, 3)
            self.assertEqual(list(output.glob("*")), [])


if __name__ == "__main__":
    unittest.main()
