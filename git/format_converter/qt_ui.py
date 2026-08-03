from __future__ import annotations

import os
import sys
import uuid
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QPropertyAnimation,
    QThread,
    QTimer,
    Qt,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .converter import FileKind, office_executable_exists
from .domain import (
    CancellationToken,
    CancelledError,
    ConversionRequest,
    ConversionResult,
    ImageConvertOptions,
    ImagesToPdfOptions,
    OfficePdfOptions,
    OperationId,
    OutputTarget,
    PdfMergeOptions,
    PdfSplitOptions,
    PdfToImagesOptions,
    ProgressUpdate,
    StructuredConversionError,
    TaskRecord,
    TaskStatus,
)
from .operations import ConverterRegistry, IMAGE_EXTENSIONS, OFFICE_EXTENSIONS
from .qt_theme import COLORS, STYLESHEET


@dataclass(frozen=True)
class ToolSpec:
    operation: OperationId
    badge: str
    title: str
    description: str
    hint: str
    extensions: frozenset[str]
    file_filter: str
    minimum_files: int = 1
    maximum_files: int | None = None


TOOL_SPECS = {
    OperationId.IMAGE_CONVERT: ToolSpec(
        OperationId.IMAGE_CONVERT,
        "IMG",
        "图片格式转换",
        "JPG、PNG、WebP、BMP、TIFF 相互转换",
        "拖入一张或多张图片",
        frozenset(IMAGE_EXTENSIONS),
        "图片文件 (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff)",
    ),
    OperationId.IMAGES_TO_PDF: ToolSpec(
        OperationId.IMAGES_TO_PDF,
        "PDF",
        "图片转 PDF",
        "多张图片合并，或逐张生成 PDF",
        "拖入图片，可拖动调整顺序",
        frozenset(IMAGE_EXTENSIONS),
        "图片文件 (*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff)",
    ),
    OperationId.PDF_TO_IMAGES: ToolSpec(
        OperationId.PDF_TO_IMAGES,
        "PNG",
        "PDF 转图片",
        "按页导出清晰的 PNG 或 JPEG",
        "拖入一个 PDF 文件",
        frozenset({".pdf"}),
        "PDF 文件 (*.pdf)",
        maximum_files=1,
    ),
    OperationId.PDF_MERGE: ToolSpec(
        OperationId.PDF_MERGE,
        "M",
        "PDF 合并",
        "按当前顺序合并多个 PDF",
        "至少拖入两个 PDF，可拖动调整顺序",
        frozenset({".pdf"}),
        "PDF 文件 (*.pdf)",
        minimum_files=2,
    ),
    OperationId.PDF_SPLIT: ToolSpec(
        OperationId.PDF_SPLIT,
        "S",
        "PDF 拆分",
        "逐页拆分，或按自定义范围分组",
        "拖入一个 PDF 文件",
        frozenset({".pdf"}),
        "PDF 文件 (*.pdf)",
        maximum_files=1,
    ),
    OperationId.OFFICE_TO_PDF: ToolSpec(
        OperationId.OFFICE_TO_PDF,
        "OF",
        "Office 转 PDF",
        "PowerPoint、Word、Excel 批量导出",
        "拖入 Office 文档",
        frozenset(OFFICE_EXTENSIONS),
        "Office 文件 (*.ppt *.pptx *.pps *.ppsx *.doc *.docx *.rtf *.xls *.xlsx *.xlsm)",
    ),
}


class ToolCard(QFrame):
    clicked = Signal(object)

    def __init__(self, spec: ToolSpec) -> None:
        super().__init__()
        self.spec = spec
        self.setObjectName("ToolCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(142)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 17, 18, 16)
        layout.setSpacing(8)

        badge = QLabel(spec.badge)
        badge.setObjectName("ToolBadge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(48, 42)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignLeft)
        title = QLabel(spec.title)
        title.setObjectName("ToolTitle")
        layout.addWidget(title)
        description = QLabel(spec.description)
        description.setObjectName("ToolDescription")
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addStretch()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.spec.operation)
        super().mousePressEvent(event)


class HomePage(QWidget):
    toolSelected = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(20)

        title = QLabel("今天想处理什么文件？")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        subtitle = QLabel("选择一个工具开始，所有文件只在本机处理")
        subtitle.setObjectName("PageSubtitle")
        layout.addWidget(subtitle)

        recent = QFrame()
        recent.setObjectName("Card")
        recent_layout = QHBoxLayout(recent)
        recent_layout.setContentsMargins(18, 14, 18, 14)
        badge = QLabel("●")
        badge.setStyleSheet(f"color:{COLORS['success']};font-size:14px;")
        recent_layout.addWidget(badge)
        text_box = QVBoxLayout()
        recent_title = QLabel("本地转换引擎已就绪")
        recent_title.setStyleSheet("font-weight:700;")
        recent_text = QLabel("无需登录，不上传文档；Office 功能按本机安装状态启用")
        recent_text.setObjectName("Muted")
        text_box.addWidget(recent_title)
        text_box.addWidget(recent_text)
        recent_layout.addLayout(text_box)
        recent_layout.addStretch()
        privacy = QLabel("隐私模式")
        privacy.setObjectName("PillSuccess")
        recent_layout.addWidget(privacy)
        layout.addWidget(recent)

        section = QLabel("常用工具")
        section.setObjectName("SectionTitle")
        layout.addWidget(section)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        for index, spec in enumerate(TOOL_SPECS.values()):
            card = ToolCard(spec)
            card.clicked.connect(self.toolSelected)
            grid.addWidget(card, index // 3, index % 3)
        layout.addLayout(grid)
        layout.addStretch()


class DropZone(QFrame):
    filesAdded = Signal(list)
    chooseRequested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("DropZone")
        self.setProperty("dragActive", False)
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(7)
        self.badge = QLabel("＋")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setStyleSheet(
            f"color:{COLORS['primary']};background:{COLORS['primary_soft']};"
            "border-radius:20px;font-size:26px;font-weight:400;"
        )
        self.badge.setFixedSize(52, 52)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignHCenter)
        self.title = QLabel("拖放文件到这里")
        self.title.setStyleSheet("font-size:16px;font-weight:700;")
        layout.addWidget(self.title, 0, Qt.AlignmentFlag.AlignHCenter)
        self.hint = QLabel()
        self.hint.setObjectName("Muted")
        layout.addWidget(self.hint, 0, Qt.AlignmentFlag.AlignHCenter)
        choose = QPushButton("选择文件")
        choose.clicked.connect(self.chooseRequested)
        choose.setFixedWidth(108)
        layout.addWidget(choose, 0, Qt.AlignmentFlag.AlignHCenter)

    def set_hint(self, text: str) -> None:
        self.hint.setText(text)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)

    def dragLeaveEvent(self, event) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        self.filesAdded.emit(paths)
        event.acceptProposedAction()


class WorkspacePage(QWidget):
    requestReady = Signal(object)
    toastRequested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.spec = TOOL_SPECS[OperationId.IMAGE_CONVERT]
        self.option_widgets: dict[str, QWidget] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        header = QHBoxLayout()
        header_text = QVBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("PageTitle")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("PageSubtitle")
        header_text.addWidget(self.title)
        header_text.addWidget(self.subtitle)
        header.addLayout(header_text)
        header.addStretch()
        self.engine_pill = QLabel("●  本地引擎")
        self.engine_pill.setObjectName("PillSuccess")
        header.addWidget(self.engine_pill)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(14)
        input_card = QFrame()
        input_card.setObjectName("Card")
        input_layout = QVBoxLayout(input_card)
        input_layout.setContentsMargins(16, 16, 16, 16)
        input_layout.setSpacing(12)
        row = QHBoxLayout()
        label = QLabel("输入文件")
        label.setObjectName("SectionTitle")
        row.addWidget(label)
        row.addStretch()
        remove = QToolButton()
        remove.setText("移除选中")
        remove.clicked.connect(self._remove_selected)
        row.addWidget(remove)
        clear = QToolButton()
        clear.setText("清空")
        clear.clicked.connect(self._clear_files)
        row.addWidget(clear)
        input_layout.addLayout(row)
        self.drop_zone = DropZone()
        self.drop_zone.filesAdded.connect(self.add_files)
        self.drop_zone.chooseRequested.connect(self.choose_files)
        input_layout.addWidget(self.drop_zone)
        self.file_list = QListWidget()
        self.file_list.setObjectName("FileList")
        self.file_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.file_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.file_list.setMinimumHeight(150)
        input_layout.addWidget(self.file_list, 1)
        body.addWidget(input_card, 3)

        options = QFrame()
        options.setObjectName("OptionsCard")
        options.setMinimumWidth(300)
        options.setMaximumWidth(350)
        options_layout = QVBoxLayout(options)
        options_layout.setContentsMargins(18, 18, 18, 18)
        options_layout.setSpacing(14)
        options_title = QLabel("转换设置")
        options_title.setObjectName("SectionTitle")
        options_layout.addWidget(options_title)
        self.form = QFormLayout()
        self.form.setHorizontalSpacing(12)
        self.form.setVerticalSpacing(12)
        self.form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        options_layout.addLayout(self.form)
        options_layout.addStretch()
        output_label = QLabel("保存位置")
        output_label.setStyleSheet("font-weight:600;")
        options_layout.addWidget(output_label)
        output_row = QHBoxLayout()
        self.output_path = QLineEdit()
        self.output_path.setPlaceholderText("与源文件相同")
        output_row.addWidget(self.output_path)
        browse = QPushButton("浏览")
        browse.setFixedWidth(64)
        browse.clicked.connect(self.choose_output)
        output_row.addWidget(browse)
        options_layout.addLayout(output_row)
        self.start_button = QPushButton("加入转换任务")
        self.start_button.setObjectName("PrimaryButton")
        self.start_button.clicked.connect(self.create_request)
        options_layout.addWidget(self.start_button)
        body.addWidget(options, 2)
        root.addLayout(body, 1)
        self.set_operation(OperationId.IMAGE_CONVERT)

    def set_operation(self, operation: OperationId) -> None:
        self.spec = TOOL_SPECS[operation]
        self.title.setText(self.spec.title)
        self.subtitle.setText(self.spec.description)
        self.drop_zone.set_hint(self.spec.hint)
        self._clear_files()
        self._rebuild_options()
        if operation is OperationId.OFFICE_TO_PDF:
            ready = any(office_executable_exists(kind) for kind in FileKind)
            self.engine_pill.setText("●  Office 已检测到" if ready else "●  未检测到 Office")
            self.engine_pill.setObjectName("PillSuccess" if ready else "PillNeutral")
            self.engine_pill.style().unpolish(self.engine_pill)
            self.engine_pill.style().polish(self.engine_pill)
        else:
            self.engine_pill.setText("●  本地引擎已就绪")
            self.engine_pill.setObjectName("PillSuccess")

    def _clear_form(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self.option_widgets.clear()

    def _combo(self, values: list[tuple[str, str]], current: int = 0) -> QComboBox:
        combo = QComboBox()
        for label, value in values:
            combo.addItem(label, value)
        combo.setCurrentIndex(current)
        return combo

    def _spin(self, minimum: int, maximum: int, value: int, suffix: str = "") -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(suffix)
        return spin

    def _add_option(self, key: str, label: str, widget: QWidget) -> None:
        self.option_widgets[key] = widget
        self.form.addRow(label, widget)

    def _rebuild_options(self) -> None:
        self._clear_form()
        operation = self.spec.operation
        if operation is OperationId.IMAGE_CONVERT:
            self._add_option(
                "format",
                "目标格式",
                self._combo([("PNG", "PNG"), ("JPG", "JPEG"), ("WebP", "WEBP"), ("BMP", "BMP"), ("TIFF", "TIFF")]),
            )
            self._add_option("quality", "图片品质", self._spin(1, 100, 90, "%"))
            background = QLineEdit("#FFFFFF")
            self._add_option("background", "透明背景", background)
        elif operation is OperationId.IMAGES_TO_PDF:
            self._add_option(
                "mode",
                "输出方式",
                self._combo([("合并成一个 PDF", "merge"), ("逐个输出", "separate")]),
            )
            self._add_option(
                "page_size",
                "页面大小",
                self._combo([("跟随原图", "original"), ("A4", "A4"), ("A3", "A3")]),
            )
            self._add_option(
                "margin", "页面边距", self._combo([("无边距", "0"), ("10 mm", "10"), ("20 mm", "20")], 1)
            )
        elif operation is OperationId.PDF_TO_IMAGES:
            self._add_option("format", "图片格式", self._combo([("PNG", "PNG"), ("JPG", "JPEG")]))
            self._add_option(
                "dpi",
                "清晰度",
                self._combo([("150 DPI", "150"), ("200 DPI", "200"), ("300 DPI", "300")], 1),
            )
            ranges = QLineEdit()
            ranges.setPlaceholderText("留空表示全部，例如 1-3,5")
            self._add_option("ranges", "页面范围", ranges)
            self._add_option("quality", "JPG 品质", self._spin(1, 100, 90, "%"))
        elif operation is OperationId.PDF_MERGE:
            name = QLineEdit("合并文档.pdf")
            self._add_option("output_name", "输出文件名", name)
            warning = QLabel("合并可能使数字签名或交互表单失效")
            warning.setWordWrap(True)
            warning.setStyleSheet(
                f"color:{COLORS['warning']};background:{COLORS['warning_soft']};"
                "border-radius:8px;padding:8px;"
            )
            self.form.addRow(warning)
        elif operation is OperationId.PDF_SPLIT:
            mode = self._combo([("每页一个 PDF", "each"), ("按范围分组", "ranges")])
            ranges = QLineEdit()
            ranges.setPlaceholderText("例如 1-3,4-6,8")
            ranges.setEnabled(False)
            mode.currentIndexChanged.connect(
                lambda: ranges.setEnabled(mode.currentData() == "ranges")
            )
            self._add_option("mode", "拆分方式", mode)
            self._add_option("ranges", "页面范围", ranges)
        elif operation is OperationId.OFFICE_TO_PDF:
            note = QLabel("输出效果由本机 Microsoft Office 决定。转换期间请勿关闭对应 Office 程序。")
            note.setWordWrap(True)
            note.setObjectName("Muted")
            self.form.addRow(note)

    def choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "选择文件", "", self.spec.file_filter)
        self.add_files(paths)

    def add_files(self, paths: list[str]) -> None:
        existing = {
            Path(self.file_list.item(index).data(Qt.ItemDataRole.UserRole)).resolve()
            for index in range(self.file_list.count())
        }
        accepted: list[Path] = []
        rejected = 0
        for raw in paths:
            path = Path(raw).expanduser().resolve()
            if not path.is_file() or path in existing:
                continue
            if path.suffix.lower() not in self.spec.extensions:
                rejected += 1
                continue
            accepted.append(path)
            existing.add(path)
        if self.spec.maximum_files == 1 and accepted:
            self._clear_files()
            accepted = accepted[:1]
        for path in accepted:
            size = path.stat().st_size
            size_text = f"{size / 1024 / 1024:.1f} MB" if size >= 1024 * 1024 else f"{max(1, round(size / 1024))} KB"
            item = QListWidgetItem(f"{path.name}\n{path.suffix.upper()[1:]}  ·  {size_text}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.file_list.addItem(item)
        if rejected:
            self.toastRequested.emit(f"已忽略 {rejected} 个不支持的文件")

    def _remove_selected(self) -> None:
        for item in self.file_list.selectedItems():
            self.file_list.takeItem(self.file_list.row(item))

    def _clear_files(self) -> None:
        self.file_list.clear()

    def choose_output(self) -> None:
        directory = QFileDialog.getExistingDirectory(self, "选择保存文件夹")
        if directory:
            self.output_path.setText(directory)

    def _inputs(self) -> tuple[Path, ...]:
        return tuple(
            Path(self.file_list.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.file_list.count())
        )

    @staticmethod
    def _combo_value(widget: QWidget) -> str:
        assert isinstance(widget, QComboBox)
        return str(widget.currentData())

    def _build_options(self):
        operation = self.spec.operation
        if operation is OperationId.IMAGE_CONVERT:
            return ImageConvertOptions(
                target_format=self._combo_value(self.option_widgets["format"]),
                quality=self.option_widgets["quality"].value(),
                background=self.option_widgets["background"].text().strip() or "#FFFFFF",
            )
        if operation is OperationId.IMAGES_TO_PDF:
            return ImagesToPdfOptions(
                mode=self._combo_value(self.option_widgets["mode"]),
                page_size=self._combo_value(self.option_widgets["page_size"]),
                margin_mm=int(self._combo_value(self.option_widgets["margin"])),
            )
        if operation is OperationId.PDF_TO_IMAGES:
            return PdfToImagesOptions(
                target_format=self._combo_value(self.option_widgets["format"]),
                dpi=int(self._combo_value(self.option_widgets["dpi"])),
                page_ranges=self.option_widgets["ranges"].text().strip(),
                quality=self.option_widgets["quality"].value(),
            )
        if operation is OperationId.PDF_MERGE:
            return PdfMergeOptions(
                output_name=self.option_widgets["output_name"].text().strip() or "合并文档.pdf"
            )
        if operation is OperationId.PDF_SPLIT:
            return PdfSplitOptions(
                mode=self._combo_value(self.option_widgets["mode"]),
                ranges=self.option_widgets["ranges"].text().strip(),
            )
        return OfficePdfOptions()

    def create_request(self) -> None:
        inputs = self._inputs()
        if len(inputs) < self.spec.minimum_files:
            self.toastRequested.emit(f"{self.spec.title}至少需要 {self.spec.minimum_files} 个文件")
            return
        output_text = self.output_path.text().strip()
        output = OutputTarget(Path(output_text) if output_text else None)
        request = ConversionRequest(
            operation=self.spec.operation,
            inputs=inputs,
            output=output,
            options=self._build_options(),
        )
        self.requestReady.emit(request)
        self._clear_files()


class ConversionWorker(QObject):
    progress = Signal(str, int, str)
    succeeded = Signal(str, object)
    failed = Signal(str, object)
    finished = Signal(str)

    def __init__(
        self,
        request: ConversionRequest,
        registry: ConverterRegistry,
        cancellation: CancellationToken,
    ) -> None:
        super().__init__()
        self.request = request
        self.registry = registry
        self.cancellation = cancellation

    @Slot()
    def run(self) -> None:
        try:
            result = self.registry.execute(
                self.request,
                lambda update: self.progress.emit(
                    self.request.id, update.percent, update.message
                ),
                self.cancellation,
            )
        except CancelledError as exc:
            self.failed.emit(self.request.id, exc)
        except StructuredConversionError as exc:
            self.failed.emit(self.request.id, exc)
        except Exception as exc:
            self.failed.emit(
                self.request.id,
                StructuredConversionError(
                    "unexpected_error",
                    "发生未预期的内部错误",
                    technical_detail=repr(exc),
                ),
            )
        else:
            self.succeeded.emit(self.request.id, result)
        finally:
            self.finished.emit(self.request.id)


class TaskRow(QFrame):
    cancelRequested = Signal(str)
    retryRequested = Signal(str)
    openRequested = Signal(str)
    copyRequested = Signal(str)
    removeRequested = Signal(str)

    def __init__(self, record: TaskRecord) -> None:
        super().__init__()
        self.record = record
        self.setObjectName("Card")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 10, 13, 10)
        layout.setSpacing(12)
        badge = QLabel(TOOL_SPECS[record.request.operation].badge)
        badge.setObjectName("ToolBadge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(42, 36)
        layout.addWidget(badge)
        text = QVBoxLayout()
        self.title = QLabel(record.request.operation.display_name)
        self.title.setStyleSheet("font-weight:700;")
        self.message = QLabel()
        self.message.setObjectName("Muted")
        self.message.setMaximumWidth(440)
        text.addWidget(self.title)
        text.addWidget(self.message)
        layout.addLayout(text, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(130)
        layout.addWidget(self.progress)
        self.status = QLabel()
        self.status.setMinimumWidth(66)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status)
        self.primary_action = QToolButton()
        self.primary_action.clicked.connect(self._primary_clicked)
        layout.addWidget(self.primary_action)
        self.more_action = QToolButton()
        self.more_action.setText("详情")
        self.more_action.clicked.connect(lambda: self.copyRequested.emit(self.record.request.id))
        layout.addWidget(self.more_action)
        self.remove_action = QToolButton()
        self.remove_action.setText("移除")
        self.remove_action.clicked.connect(
            lambda: self.removeRequested.emit(self.record.request.id)
        )
        layout.addWidget(self.remove_action)
        self.refresh()

    def _primary_clicked(self) -> None:
        status = self.record.status
        if status in {TaskStatus.QUEUED, TaskStatus.VALIDATING, TaskStatus.RUNNING}:
            self.cancelRequested.emit(self.record.request.id)
        elif status is TaskStatus.SUCCEEDED:
            self.openRequested.emit(self.record.request.id)
        elif status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
            self.retryRequested.emit(self.record.request.id)

    def refresh(self) -> None:
        self.progress.setValue(self.record.progress)
        self.message.setText(self.record.message)
        mapping = {
            TaskStatus.QUEUED: ("等待", COLORS["muted"], "取消"),
            TaskStatus.VALIDATING: ("检查中", COLORS["primary"], "取消"),
            TaskStatus.RUNNING: ("转换中", COLORS["primary"], "取消"),
            TaskStatus.SUCCEEDED: ("已完成", COLORS["success"], "打开"),
            TaskStatus.FAILED: ("失败", COLORS["danger"], "重试"),
            TaskStatus.CANCELLED: ("已取消", COLORS["muted"], "重试"),
        }
        label, color, action = mapping[self.record.status]
        self.status.setText(label)
        self.status.setStyleSheet(f"color:{color};font-weight:700;")
        self.primary_action.setText(action)
        self.more_action.setVisible(
            self.record.status in {TaskStatus.SUCCEEDED, TaskStatus.FAILED}
        )
        self.remove_action.setVisible(
            self.record.status
            not in {TaskStatus.QUEUED, TaskStatus.VALIDATING, TaskStatus.RUNNING}
        )


class TaskPanel(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("TaskPanel")
        self.setMinimumHeight(178)
        self.setMaximumHeight(220)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel("任务中心")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        self.summary = QLabel("暂无任务")
        self.summary.setObjectName("Muted")
        header.addWidget(self.summary)
        header.addStretch()
        root.addLayout(header)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setStyleSheet("background:white;")
        container = QWidget()
        container.setStyleSheet("background:white;")
        self.rows_layout = QVBoxLayout(container)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(7)
        self.rows_layout.addStretch()
        scroll.setWidget(container)
        root.addWidget(scroll, 1)

    def add_row(self, row: TaskRow) -> None:
        self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)

    def update_summary(self, records: list[TaskRecord]) -> None:
        if not records:
            self.summary.setText("暂无任务")
            return
        completed = sum(record.status is TaskStatus.SUCCEEDED for record in records)
        failed = sum(record.status is TaskStatus.FAILED for record in records)
        running = sum(
            record.status in {TaskStatus.QUEUED, TaskStatus.VALIDATING, TaskStatus.RUNNING}
            for record in records
        )
        parts = [f"共 {len(records)} 项"]
        if running:
            parts.append(f"进行中 {running}")
        if completed:
            parts.append(f"完成 {completed}")
        if failed:
            parts.append(f"失败 {failed}")
        self.summary.setText(" · ".join(parts))


class InfoPage(QWidget):
    def __init__(self, title_text: str, subtitle_text: str, body: str) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        title = QLabel(title_text)
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        subtitle = QLabel(subtitle_text)
        subtitle.setObjectName("PageSubtitle")
        layout.addWidget(subtitle)
        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(24, 22, 24, 22)
        text = QLabel(body)
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setStyleSheet("font-size:14px;line-height:1.6;")
        card_layout.addWidget(text)
        layout.addWidget(card)
        layout.addStretch()


class MainWindow(QMainWindow):
    def __init__(self, initial_files: list[str] | None = None) -> None:
        super().__init__()
        self.setWindowTitle("OfficeFlow 2.0 · 本地办公格式转换")
        icon = Path(__file__).resolve().parent.parent / "assets" / "officeflow.ico"
        if icon.is_file():
            self.setWindowIcon(QIcon(str(icon)))
        self.resize(1240, 820)
        self.setMinimumSize(1060, 700)
        self.registry = ConverterRegistry()
        self.records: dict[str, TaskRecord] = {}
        self.rows: dict[str, TaskRow] = {}
        self.queue: deque[str] = deque()
        self.active_task_id: str | None = None
        self.active_token: CancellationToken | None = None
        self.worker_thread: QThread | None = None
        self.worker: ConversionWorker | None = None
        self.nav_buttons: list[QPushButton] = []
        self._animation: QPropertyAnimation | None = None
        self._close_when_idle = False

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(30, 24, 30, 22)
        content_layout.setSpacing(14)
        topbar = QHBoxLayout()
        topbar.addStretch()
        local = QLabel("●  本地处理 · 文件不上传")
        local.setObjectName("PillSuccess")
        topbar.addWidget(local)
        content_layout.addLayout(topbar)
        self.stack = QStackedWidget()
        self.home = HomePage()
        self.home.toolSelected.connect(self.open_tool)
        self.workspace = WorkspacePage()
        self.workspace.requestReady.connect(self.enqueue_request)
        self.workspace.toastRequested.connect(self.show_toast)
        self.help_page = InfoPage(
            "帮助与说明",
            "OfficeFlow 2.0 使用指南",
            "<b>使用步骤</b><br><br>"
            "1. 从左侧或首页选择转换功能。<br>"
            "2. 拖入文件，合并类任务可拖动调整顺序。<br>"
            "3. 设置输出格式、品质、页码或保存位置。<br>"
            "4. 加入任务后可继续添加其他转换，任务将按顺序处理。<br><br>"
            "<b>隐私说明</b><br><br>"
            "所有转换均在本机完成，不需要登录，不会上传文件。"
        )
        self.settings_page = InfoPage(
            "设置",
            "本地运行信息",
            f"<b>数据目录</b><br>{self._data_directory()}<br><br>"
            "<b>默认规则</b><br>同名文件自动追加编号，不覆盖原文件。"
        )
        self.stack.addWidget(self.home)
        self.stack.addWidget(self.workspace)
        self.stack.addWidget(self.help_page)
        self.stack.addWidget(self.settings_page)
        content_layout.addWidget(self.stack, 1)
        self.task_panel = TaskPanel()
        content_layout.addWidget(self.task_panel)
        outer.addWidget(content, 1)
        self._build_toast(root)

        if initial_files:
            office_paths = [
                path for path in initial_files if Path(path).suffix.lower() in OFFICE_EXTENSIONS
            ]
            if office_paths:
                self.open_tool(OperationId.OFFICE_TO_PDF)
                self.workspace.add_files(office_paths)

    @staticmethod
    def _data_directory() -> str:
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "OfficeFlow"
        return str(root)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 24, 14, 14)
        layout.setSpacing(5)
        brand = QHBoxLayout()
        logo = QLabel("OF")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setFixedSize(48, 48)
        logo.setStyleSheet(
            f"color:white;background:{COLORS['primary']};border-radius:12px;"
            "font-size:16px;font-weight:800;"
        )
        brand.addWidget(logo)
        brand_text = QVBoxLayout()
        name = QLabel("OfficeFlow")
        name.setObjectName("BrandName")
        caption = QLabel("本地格式转换")
        caption.setObjectName("BrandCaption")
        brand_text.addWidget(name)
        brand_text.addWidget(caption)
        brand.addLayout(brand_text)
        layout.addLayout(brand)
        layout.addSpacing(22)
        self._add_nav_section(layout, "工作台")
        home = self._nav_button("首页", lambda: self.show_page(self.home), True)
        layout.addWidget(home)
        self._add_nav_section(layout, "图片工具")
        layout.addWidget(self._nav_button("图片格式转换", lambda: self.open_tool(OperationId.IMAGE_CONVERT)))
        layout.addWidget(self._nav_button("图片转 PDF", lambda: self.open_tool(OperationId.IMAGES_TO_PDF)))
        self._add_nav_section(layout, "PDF 工具")
        layout.addWidget(self._nav_button("PDF 转图片", lambda: self.open_tool(OperationId.PDF_TO_IMAGES)))
        layout.addWidget(self._nav_button("PDF 合并", lambda: self.open_tool(OperationId.PDF_MERGE)))
        layout.addWidget(self._nav_button("PDF 拆分", lambda: self.open_tool(OperationId.PDF_SPLIT)))
        self._add_nav_section(layout, "Office")
        layout.addWidget(self._nav_button("Office 转 PDF", lambda: self.open_tool(OperationId.OFFICE_TO_PDF)))
        layout.addStretch()
        layout.addWidget(self._nav_button("帮助", lambda: self.show_page(self.help_page)))
        layout.addWidget(self._nav_button("设置", lambda: self.show_page(self.settings_page)))
        privacy = QFrame()
        privacy.setObjectName("PrivacyCard")
        privacy_layout = QVBoxLayout(privacy)
        privacy_layout.setContentsMargins(13, 12, 13, 12)
        privacy_title = QLabel("本地处理 · 文件不上传")
        privacy_title.setObjectName("PrivacyTitle")
        privacy_text = QLabel("转换仅使用本机引擎")
        privacy_text.setObjectName("PrivacyText")
        privacy_layout.addWidget(privacy_title)
        privacy_layout.addWidget(privacy_text)
        layout.addWidget(privacy)
        return sidebar

    @staticmethod
    def _add_nav_section(layout: QVBoxLayout, text: str) -> None:
        label = QLabel(text)
        label.setObjectName("NavSection")
        layout.addWidget(label)

    def _nav_button(self, text: str, callback, checked: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("NavButton")
        button.setCheckable(True)
        button.setAutoExclusive(True)
        button.setChecked(checked)
        button.clicked.connect(callback)
        self.nav_buttons.append(button)
        return button

    def _build_toast(self, parent: QWidget) -> None:
        self.toast = QFrame(parent)
        self.toast.setObjectName("Toast")
        toast_layout = QHBoxLayout(self.toast)
        toast_layout.setContentsMargins(0, 0, 0, 0)
        self.toast_label = QLabel()
        self.toast_label.setObjectName("ToastText")
        toast_layout.addWidget(self.toast_label)
        self.toast.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_toast()

    def _position_toast(self) -> None:
        if not hasattr(self, "toast"):
            return
        size = self.toast.sizeHint()
        self.toast.setGeometry(
            self.centralWidget().width() - size.width() - 28,
            20,
            size.width(),
            size.height(),
        )

    def show_toast(self, text: str) -> None:
        self.toast_label.setText(text)
        self.toast.adjustSize()
        self._position_toast()
        self.toast.show()
        self.toast.raise_()
        QTimer.singleShot(3200, self.toast.hide)

    def show_page(self, page: QWidget) -> None:
        self.stack.setCurrentWidget(page)
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(180)
        animation.setStartValue(0.25)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: page.setGraphicsEffect(None))
        self._animation = animation
        animation.start()

    @Slot(object)
    def open_tool(self, operation: OperationId) -> None:
        self.workspace.set_operation(operation)
        self.show_page(self.workspace)

    @Slot(object)
    def enqueue_request(self, request: ConversionRequest) -> None:
        record = TaskRecord(request=request)
        row = TaskRow(record)
        row.cancelRequested.connect(self.cancel_task)
        row.retryRequested.connect(self.retry_task)
        row.openRequested.connect(self.open_task_output)
        row.copyRequested.connect(self.copy_task_details)
        row.removeRequested.connect(self.remove_task)
        self.records[request.id] = record
        self.rows[request.id] = row
        self.queue.append(request.id)
        self.task_panel.add_row(row)
        self.task_panel.update_summary(list(self.records.values()))
        self.show_toast("任务已加入队列")
        self._start_next()

    def _start_next(self) -> None:
        if self.active_task_id or not self.queue:
            return
        task_id = self.queue.popleft()
        record = self.records.get(task_id)
        if not record or record.status is TaskStatus.CANCELLED:
            QTimer.singleShot(0, self._start_next)
            return
        self.active_task_id = task_id
        self.active_token = CancellationToken()
        record.status = TaskStatus.VALIDATING
        record.message = "正在检查输入和输出设置"
        self.rows[task_id].refresh()
        self.task_panel.update_summary(list(self.records.values()))

        thread = QThread(self)
        worker = ConversionWorker(record.request, self.registry, self.active_token)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_success)
        worker.failed.connect(self._on_failure)
        worker.finished.connect(thread.quit)
        worker.finished.connect(self._worker_finished)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self.worker_thread = thread
        self.worker = worker
        thread.start()

    @Slot(str, int, str)
    def _on_progress(self, task_id: str, percent: int, message: str) -> None:
        record = self.records.get(task_id)
        if not record:
            return
        record.status = TaskStatus.RUNNING
        record.progress = percent
        record.message = message
        self.rows[task_id].refresh()

    @Slot(str, object)
    def _on_success(self, task_id: str, result: ConversionResult) -> None:
        record = self.records.get(task_id)
        if not record:
            return
        record.status = TaskStatus.SUCCEEDED
        record.progress = 100
        record.result = result
        count = len(result.outputs)
        record.message = f"已生成 {count} 个文件 · {result.elapsed_seconds:.1f} 秒"
        if result.warnings:
            record.message += " · 有提示"
        self.rows[task_id].refresh()
        self.show_toast(f"{record.request.operation.display_name}完成")

    @Slot(str, object)
    def _on_failure(self, task_id: str, error: StructuredConversionError) -> None:
        record = self.records.get(task_id)
        if not record:
            return
        record.error = error
        if isinstance(error, CancelledError):
            record.status = TaskStatus.CANCELLED
            record.message = "任务已取消，临时文件已清理"
        else:
            record.status = TaskStatus.FAILED
            record.message = error.user_message
            self.show_toast(f"任务失败：{error.user_message}")
        self.rows[task_id].refresh()

    @Slot(str)
    def _worker_finished(self, task_id: str) -> None:
        if self.active_task_id == task_id:
            self.active_task_id = None
            self.active_token = None
            self.worker = None
            self.worker_thread = None
        self.task_panel.update_summary(list(self.records.values()))
        if self._close_when_idle:
            QTimer.singleShot(0, self.close)
        else:
            QTimer.singleShot(0, self._start_next)

    @Slot(str)
    def cancel_task(self, task_id: str) -> None:
        record = self.records.get(task_id)
        if not record:
            return
        if task_id == self.active_task_id and self.active_token:
            record.message = (
                "将在当前 Office 文件完成后停止"
                if record.request.operation is OperationId.OFFICE_TO_PDF
                else "正在安全取消…"
            )
            self.active_token.cancel()
            self.rows[task_id].refresh()
        elif task_id in self.queue:
            try:
                self.queue.remove(task_id)
            except ValueError:
                pass
            record.status = TaskStatus.CANCELLED
            record.message = "已从队列移除"
            self.rows[task_id].refresh()
            self.task_panel.update_summary(list(self.records.values()))

    @Slot(str)
    def retry_task(self, task_id: str) -> None:
        record = self.records.get(task_id)
        if not record:
            return
        request = replace(record.request, id=uuid.uuid4().hex)
        self.enqueue_request(request)

    @Slot(str)
    def open_task_output(self, task_id: str) -> None:
        record = self.records.get(task_id)
        if not record or not record.result or not record.result.outputs:
            return
        first = record.result.outputs[0]
        target = first.parent if len(record.result.outputs) > 1 else first
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    @Slot(str)
    def copy_task_details(self, task_id: str) -> None:
        record = self.records.get(task_id)
        if not record:
            return
        if record.error:
            text = record.error.diagnostic_text()
        elif record.result:
            outputs = "\n".join(str(path) for path in record.result.outputs)
            warnings = "\n".join(record.result.warnings)
            text = f"状态：成功\n输出：\n{outputs}"
            if warnings:
                text += f"\n提示：\n{warnings}"
        else:
            text = f"状态：{record.status.value}\n说明：{record.message}"
        QApplication.clipboard().setText(text)
        self.show_toast("任务详情已复制")

    @Slot(str)
    def remove_task(self, task_id: str) -> None:
        if task_id == self.active_task_id:
            return
        record = self.records.pop(task_id, None)
        row = self.rows.pop(task_id, None)
        if task_id in self.queue:
            self.queue.remove(task_id)
        if row:
            row.deleteLater()
        if record:
            self.task_panel.update_summary(list(self.records.values()))

    def closeEvent(self, event) -> None:
        if self.active_task_id:
            answer = QMessageBox.question(
                self,
                "任务正在进行",
                "当前转换尚未结束。退出会请求取消任务，确定继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer is QMessageBox.StandardButton.No:
                event.ignore()
                return
            self._close_when_idle = True
            for task_id in tuple(self.queue):
                self.cancel_task(task_id)
            if self.active_token:
                self.active_token.cancel()
            self.show_toast("正在安全结束当前任务，完成后退出")
            event.ignore()
            return
        event.accept()


def run(initial_files: list[str] | None = None) -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("OfficeFlow")
    app.setApplicationDisplayName("OfficeFlow 2.0")
    app.setOrganizationName("OfficeFlow")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(STYLESHEET)
    window = MainWindow(initial_files)
    window.show()
    raise SystemExit(app.exec())
