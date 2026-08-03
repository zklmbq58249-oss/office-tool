from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Protocol, TypeAlias


class OperationId(str, Enum):
    IMAGE_CONVERT = "image_convert"
    IMAGES_TO_PDF = "images_to_pdf"
    PDF_TO_IMAGES = "pdf_to_images"
    PDF_MERGE = "pdf_merge"
    PDF_SPLIT = "pdf_split"
    OFFICE_TO_PDF = "office_to_pdf"

    @property
    def display_name(self) -> str:
        return {
            OperationId.IMAGE_CONVERT: "图片格式转换",
            OperationId.IMAGES_TO_PDF: "图片转 PDF",
            OperationId.PDF_TO_IMAGES: "PDF 转图片",
            OperationId.PDF_MERGE: "PDF 合并",
            OperationId.PDF_SPLIT: "PDF 拆分",
            OperationId.OFFICE_TO_PDF: "Office 转 PDF",
        }[self]


class TaskStatus(str, Enum):
    QUEUED = "queued"
    VALIDATING = "validating"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class OutputTarget:
    directory: Path | None = None
    auto_rename: bool = True


@dataclass(frozen=True)
class ImageConvertOptions:
    target_format: str = "PNG"
    quality: int = 90
    background: str = "#FFFFFF"
    preserve_metadata: bool = True


@dataclass(frozen=True)
class ImagesToPdfOptions:
    mode: str = "merge"
    page_size: str = "original"
    margin_mm: int = 10
    resolution: int = 150


@dataclass(frozen=True)
class PdfToImagesOptions:
    target_format: str = "PNG"
    dpi: int = 200
    page_ranges: str = ""
    quality: int = 90


@dataclass(frozen=True)
class PdfMergeOptions:
    output_name: str = "合并文档.pdf"


@dataclass(frozen=True)
class PdfSplitOptions:
    mode: str = "each"
    ranges: str = ""


@dataclass(frozen=True)
class OfficePdfOptions:
    timeout_seconds: int = 300


OperationOptions: TypeAlias = (
    ImageConvertOptions
    | ImagesToPdfOptions
    | PdfToImagesOptions
    | PdfMergeOptions
    | PdfSplitOptions
    | OfficePdfOptions
)


@dataclass(frozen=True)
class ConversionRequest:
    operation: OperationId
    inputs: tuple[Path, ...]
    output: OutputTarget
    options: OperationOptions
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass(frozen=True)
class ConversionResult:
    request_id: str
    outputs: tuple[Path, ...]
    warnings: tuple[str, ...] = ()
    elapsed_seconds: float = 0.0


@dataclass(frozen=True)
class ProgressUpdate:
    current: int
    total: int
    message: str

    @property
    def percent(self) -> int:
        if self.total <= 0:
            return 0
        return max(0, min(100, round(self.current / self.total * 100)))


class StructuredConversionError(RuntimeError):
    def __init__(
        self,
        code: str,
        user_message: str,
        *,
        stage: str = "execute",
        technical_detail: str = "",
        retryable: bool = False,
        suggested_actions: tuple[str, ...] = (),
    ) -> None:
        super().__init__(user_message)
        self.code = code
        self.user_message = user_message
        self.stage = stage
        self.technical_detail = technical_detail
        self.retryable = retryable
        self.suggested_actions = suggested_actions

    def diagnostic_text(self) -> str:
        lines = [
            f"错误代码：{self.code}",
            f"阶段：{self.stage}",
            f"说明：{self.user_message}",
        ]
        if self.technical_detail:
            lines.append(f"技术详情：{self.technical_detail}")
        if self.suggested_actions:
            lines.append("建议：" + "；".join(self.suggested_actions))
        return "\n".join(lines)


class CancelledError(StructuredConversionError):
    def __init__(self) -> None:
        super().__init__("cancelled", "任务已取消", stage="execute")


class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise CancelledError()


class ProgressReporter(Protocol):
    def __call__(self, update: ProgressUpdate) -> None: ...


class Converter(Protocol):
    def validate(self, request: ConversionRequest) -> None: ...

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult: ...


@dataclass
class TaskRecord:
    request: ConversionRequest
    status: TaskStatus = TaskStatus.QUEUED
    progress: int = 0
    message: str = "等待处理"
    result: ConversionResult | None = None
    error: StructuredConversionError | None = None
