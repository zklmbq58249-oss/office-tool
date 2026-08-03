import tempfile
import unittest
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import patch

from format_converter.converter import (
    ConversionCancelled,
    ConversionError,
    FileKind,
    OfficeConverter,
    _running_office_process_ids,
    _terminate_recorded_office_process,
    detect_file_kind,
    unique_pdf_path,
)


class FakeProcess:
    def __init__(
        self,
        command,
        *,
        returncode: int = 0,
        stdout: str = "",
        stderr: str = "",
        hangs: bool = False,
    ) -> None:
        self.command = command
        self.expected_returncode = returncode
        self.returncode = None
        self.stdout = stdout
        self.stderr = stderr
        self.hangs = hangs
        self.pid = 4242

    def communicate(self, timeout=None):
        if self.hangs:
            raise TimeoutExpired(self.command, timeout)
        self.returncode = self.expected_returncode
        return self.stdout, self.stderr

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = -9
        return self.returncode


class DetectFileKindTests(unittest.TestCase):
    def test_detects_supported_office_extensions_case_insensitively(self) -> None:
        cases = {
            "deck.PPTX": FileKind.POWERPOINT,
            "notes.doc": FileKind.WORD,
            "table.XLSM": FileKind.EXCEL,
        }
        for filename, expected in cases.items():
            with self.subTest(filename=filename):
                self.assertEqual(detect_file_kind(filename), expected)

    def test_rejects_unsupported_extensions(self) -> None:
        with self.assertRaisesRegex(ConversionError, "不支持"):
            detect_file_kind("archive.zip")


class UniquePdfPathTests(unittest.TestCase):
    def test_uses_source_stem_for_first_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = unique_pdf_path("季度报告.pptx", temp_dir)
            self.assertEqual(output, Path(temp_dir) / "季度报告.pdf")

    def test_adds_counter_without_overwriting_existing_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            (folder / "季度报告.pdf").touch()
            (folder / "季度报告 (1).pdf").touch()
            output = unique_pdf_path("季度报告.pptx", folder)
            self.assertEqual(output, folder / "季度报告 (2).pdf")


class OfficeConverterTests(unittest.TestCase):
    def test_tasklist_failure_keeps_office_process_baseline_unknown(self) -> None:
        with patch(
            "format_converter.converter.subprocess.run",
            side_effect=OSError("tasklist unavailable"),
        ):
            self.assertIsNone(_running_office_process_ids(FileKind.WORD))

    def test_only_terminates_recorded_office_process_with_known_new_pid(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            process_id_path = Path(temp_dir) / "office.pid"
            process_id_path.write_text("4321", encoding="ascii")

            with patch(
                "format_converter.converter._terminate_process_id"
            ) as terminate:
                _terminate_recorded_office_process(process_id_path, None)
                terminate.assert_not_called()

                _terminate_recorded_office_process(process_id_path, {4321})
                terminate.assert_not_called()

                _terminate_recorded_office_process(process_id_path, {1234})
                terminate.assert_called_once_with(4321)

    def test_runs_bridge_and_returns_generated_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            source = folder / "demo.pptx"
            script = folder / "bridge.ps1"
            source.write_bytes(b"pptx")
            script.write_text("# test bridge", encoding="ascii")

            def fake_popen(command, **_kwargs):
                output_index = command.index("-OutputPath") + 1
                Path(command[output_index]).write_bytes(b"%PDF-1.7\n")
                return FakeProcess(command)

            with (
                patch(
                    "format_converter.converter._running_office_process_ids",
                    return_value=set(),
                ),
                patch(
                    "format_converter.converter.subprocess.Popen",
                    side_effect=fake_popen,
                ) as popen,
            ):
                result = OfficeConverter(script).convert(source, folder)

            self.assertEqual(result.kind, FileKind.POWERPOINT)
            self.assertEqual(result.output, folder / "demo.pdf")
            self.assertTrue(result.output.is_file())
            command = popen.call_args.args[0]
            self.assertEqual(command[command.index("-Kind") + 1], "powerpoint")
            self.assertIn("-ProcessIdPath", command)

    def test_removes_partial_pdf_when_bridge_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            source = folder / "demo.docx"
            script = folder / "bridge.ps1"
            source.write_bytes(b"docx")
            script.write_text("# test bridge", encoding="ascii")

            def fake_popen(command, **_kwargs):
                output_index = command.index("-OutputPath") + 1
                Path(command[output_index]).write_bytes(b"partial")
                return FakeProcess(command, returncode=1, stderr="Office error")

            with (
                patch(
                    "format_converter.converter._running_office_process_ids",
                    return_value=set(),
                ),
                patch(
                    "format_converter.converter.subprocess.Popen",
                    side_effect=fake_popen,
                ),
            ):
                with self.assertRaisesRegex(ConversionError, "Office error"):
                    OfficeConverter(script).convert(source, folder)

            self.assertFalse((folder / "demo.pdf").exists())

    def test_removes_partial_pdf_when_bridge_times_out(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            source = folder / "demo.xlsx"
            script = folder / "bridge.ps1"
            source.write_bytes(b"xlsx")
            script.write_text("# test bridge", encoding="ascii")

            fake_process = None

            def fake_popen(command, **_kwargs):
                nonlocal fake_process
                output_index = command.index("-OutputPath") + 1
                Path(command[output_index]).write_bytes(b"partial")
                fake_process = FakeProcess(command, hangs=True)
                return fake_process

            with (
                patch(
                    "format_converter.converter._running_office_process_ids",
                    return_value=set(),
                ),
                patch(
                    "format_converter.converter.subprocess.Popen",
                    side_effect=fake_popen,
                ),
                patch(
                    "format_converter.converter.time.monotonic",
                    side_effect=[0.0, 3.0],
                ),
                patch("format_converter.converter._terminate_process_id"),
            ):
                with self.assertRaisesRegex(ConversionError, "超过 2 秒"):
                    OfficeConverter(script).convert(source, folder, timeout_seconds=2)

            self.assertFalse((folder / "demo.pdf").exists())
            self.assertEqual(fake_process.returncode, -9)

    def test_active_cancellation_stops_process_and_removes_partial_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            source = folder / "demo.docx"
            script = folder / "bridge.ps1"
            source.write_bytes(b"docx")
            script.write_text("# test bridge", encoding="ascii")
            fake_process = None

            def fake_popen(command, **_kwargs):
                nonlocal fake_process
                output_index = command.index("-OutputPath") + 1
                Path(command[output_index]).write_bytes(b"partial")
                fake_process = FakeProcess(command, hangs=True)
                return fake_process

            with (
                patch(
                    "format_converter.converter._running_office_process_ids",
                    return_value=set(),
                ),
                patch(
                    "format_converter.converter.subprocess.Popen",
                    side_effect=fake_popen,
                ),
                patch("format_converter.converter._terminate_process_id"),
            ):
                with self.assertRaises(ConversionCancelled):
                    OfficeConverter(script).convert(
                        source,
                        folder,
                        should_cancel=lambda: True,
                    )

            self.assertFalse((folder / "demo.pdf").exists())
            self.assertEqual(fake_process.returncode, -9)
            self.assertEqual(list(folder.glob(".officeflow-office-*.pid")), [])


if __name__ == "__main__":
    unittest.main()
