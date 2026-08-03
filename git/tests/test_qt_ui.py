import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image
from PySide6.QtWidgets import QApplication

from format_converter.domain import OperationId
from format_converter.qt_ui import MainWindow, TOOL_SPECS


class QtUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.window = MainWindow()
        self.window.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()
        self.temp.cleanup()

    def test_home_exposes_six_conversion_tools(self) -> None:
        self.assertEqual(len(TOOL_SPECS), 6)
        self.assertEqual(self.window.stack.count(), 4)

    def test_workspace_builds_image_conversion_request(self) -> None:
        source = self.folder / "sample.png"
        image = Image.new("RGB", (16, 12), "red")
        image.save(source)
        image.close()
        captured = []
        self.window.workspace.requestReady.disconnect(self.window.enqueue_request)
        self.window.workspace.requestReady.connect(captured.append)
        self.window.workspace.set_operation(OperationId.IMAGE_CONVERT)
        self.window.workspace.add_files([str(source)])

        self.window.workspace.create_request()

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].operation, OperationId.IMAGE_CONVERT)
        self.assertEqual(captured[0].inputs, (source.resolve(),))


if __name__ == "__main__":
    unittest.main()
