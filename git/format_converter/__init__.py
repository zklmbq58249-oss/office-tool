"""OfficeFlow local document conversion package."""

from .converter import (
    ConversionError,
    ConversionResult as LegacyConversionResult,
    FileKind,
    OfficeConverter,
    detect_file_kind,
    unique_pdf_path,
)
from .domain import (
    ConversionRequest,
    ConversionResult,
    OperationId,
    TaskStatus,
)
from .operations import ConverterRegistry

__all__ = [
    "ConversionRequest",
    "ConversionError",
    "ConversionResult",
    "ConverterRegistry",
    "FileKind",
    "LegacyConversionResult",
    "OfficeConverter",
    "OperationId",
    "TaskStatus",
    "detect_file_kind",
    "unique_pdf_path",
]
