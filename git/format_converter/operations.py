from __future__ import annotations

import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Iterable

import pypdfium2 as pdfium
from PIL import Image, ImageColor, ImageOps
from pypdf import PdfReader, PdfWriter

from .converter import ConversionCancelled as LegacyConversionCancelled
from .converter import ConversionError as LegacyConversionError
from .converter import OfficeConverter
from .domain import (
    CancellationToken,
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
    ProgressReporter,
    ProgressUpdate,
    StructuredConversionError,
)
from .pathing import (
    atomic_output_directory,
    atomic_output_file,
    atomic_output_transaction,
    unique_file_path,
)


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
OFFICE_EXTENSIONS = {".ppt", ".pptx", ".pps", ".ppsx", ".doc", ".docx", ".rtf", ".xls", ".xlsx", ".xlsm"}
FORMAT_EXTENSIONS = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
    "BMP": ".bmp",
    "TIFF": ".tiff",
}


def parse_page_ranges(expression: str, page_count: int) -> list[list[int]]:
    if page_count <= 0:
        raise StructuredConversionError("pdf_empty", "PDF 没有可处理的页面", stage="validate")
    text = expression.strip().replace("，", ",")
    if not text:
        return [list(range(page_count))]

    groups: list[list[int]] = []
    for raw_group in text.split(","):
        group = raw_group.strip()
        if not group:
            raise StructuredConversionError(
                "invalid_page_range", "页码范围中存在空白项", stage="validate"
            )
        match = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", group)
        if not match:
            raise StructuredConversionError(
                "invalid_page_range",
                f"无法识别页码范围：{group}",
                stage="validate",
                suggested_actions=("使用 1-3,4-6,8 这样的格式",),
            )
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if start < 1 or end < start or end > page_count:
            raise StructuredConversionError(
                "page_range_out_of_bounds",
                f"页码范围 {group} 超出 1-{page_count}",
                stage="validate",
            )
        groups.append(list(range(start - 1, end)))
    return groups


class BaseConverter:
    expected_operation: OperationId
    allowed_extensions: set[str]

    def validate(self, request: ConversionRequest) -> None:
        if request.operation is not self.expected_operation:
            raise StructuredConversionError(
                "operation_mismatch", "转换器与任务类型不匹配", stage="validate"
            )
        if not request.inputs:
            raise StructuredConversionError("no_input", "请先添加文件", stage="validate")
        for source in request.inputs:
            if not source.is_file():
                raise StructuredConversionError(
                    "input_missing", f"找不到文件：{source}", stage="validate"
                )
            if source.suffix.lower() not in self.allowed_extensions:
                raise StructuredConversionError(
                    "unsupported_format",
                    f"当前功能不支持 {source.suffix or '无扩展名'} 文件",
                    stage="validate",
                )

    @staticmethod
    def _output_directory(request: ConversionRequest) -> Path:
        return (request.output.directory or request.inputs[0].parent).expanduser().resolve()

    @staticmethod
    def _result(
        request: ConversionRequest,
        outputs: Iterable[Path],
        started: float,
        warnings: Iterable[str] = (),
    ) -> ConversionResult:
        return ConversionResult(
            request_id=request.id,
            outputs=tuple(outputs),
            warnings=tuple(warnings),
            elapsed_seconds=time.perf_counter() - started,
        )


def _normalise_format(value: str) -> str:
    normalised = value.strip().upper()
    if normalised == "JPG":
        normalised = "JPEG"
    if normalised not in FORMAT_EXTENSIONS:
        raise StructuredConversionError(
            "unsupported_output_format", f"不支持输出为 {value}", stage="validate"
        )
    return normalised


def _flatten_rgb(image: Image.Image, background: str = "#FFFFFF") -> Image.Image:
    image = ImageOps.exif_transpose(image)
    if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        canvas = Image.new("RGBA", rgba.size, ImageColor.getrgb(background) + (255,))
        canvas.alpha_composite(rgba)
        return canvas.convert("RGB")
    return image.convert("RGB")


def _save_image(
    image: Image.Image,
    destination: Path,
    format_name: str,
    quality: int,
    background: str,
    preserve_metadata: bool,
) -> None:
    source_info = dict(image.info)
    prepared = ImageOps.exif_transpose(image)
    if format_name in {"JPEG", "BMP"}:
        prepared = _flatten_rgb(prepared, background)
    elif format_name == "PNG" and prepared.mode == "P":
        prepared = prepared.convert("RGBA")

    save_args: dict[str, object] = {}
    if format_name in {"JPEG", "WEBP"}:
        save_args["quality"] = max(1, min(100, quality))
    if format_name == "JPEG":
        save_args.update(optimize=True, progressive=True)
    if preserve_metadata:
        icc = source_info.get("icc_profile")
        if icc:
            save_args["icc_profile"] = icc
        if format_name in {"JPEG", "PNG", "WEBP", "TIFF"}:
            exif = image.getexif()
            if exif:
                exif[274] = 1
                save_args["exif"] = exif.tobytes()
    prepared.save(destination, format=format_name, **save_args)


class ImageFormatConverter(BaseConverter):
    expected_operation = OperationId.IMAGE_CONVERT
    allowed_extensions = IMAGE_EXTENSIONS

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult:
        self.validate(request)
        if not isinstance(request.options, ImageConvertOptions):
            raise StructuredConversionError("invalid_options", "图片转换参数无效")
        started = time.perf_counter()
        output_dir = self._output_directory(request)
        format_name = _normalise_format(request.options.target_format)
        suffix = FORMAT_EXTENSIONS[format_name]
        outputs: list[Path] = []

        for index, source in enumerate(request.inputs, start=1):
            cancellation.raise_if_cancelled()
            target = output_dir / f"{source.stem}{suffix}"
            progress(ProgressUpdate(index - 1, len(request.inputs), f"正在转换 {source.name}"))
            try:
                with Image.open(source) as image, atomic_output_file(target) as (
                    temporary,
                    committed,
                ):
                    _save_image(
                        image,
                        temporary,
                        format_name,
                        request.options.quality,
                        request.options.background,
                        request.options.preserve_metadata,
                    )
            except StructuredConversionError:
                raise
            except Exception as exc:
                raise StructuredConversionError(
                    "image_convert_failed",
                    f"图片转换失败：{source.name}",
                    technical_detail=str(exc),
                    retryable=True,
                ) from exc
            outputs.append(committed)
            progress(ProgressUpdate(index, len(request.inputs), f"已完成 {source.name}"))
        return self._result(request, outputs, started)


def _page_dimensions(page_size: str, resolution: int, landscape: bool) -> tuple[int, int] | None:
    sizes_mm = {"A4": (210, 297), "A3": (297, 420)}
    if page_size.lower() == "original":
        return None
    if page_size.upper() not in sizes_mm:
        raise StructuredConversionError("invalid_page_size", f"不支持页面大小：{page_size}")
    width_mm, height_mm = sizes_mm[page_size.upper()]
    if landscape:
        width_mm, height_mm = height_mm, width_mm
    scale = resolution / 25.4
    return round(width_mm * scale), round(height_mm * scale)


def _prepare_pdf_page(
    image: Image.Image, options: ImagesToPdfOptions
) -> Image.Image:
    source = _flatten_rgb(image)
    dimensions = _page_dimensions(
        options.page_size, options.resolution, source.width > source.height
    )
    if dimensions is None:
        return source.copy()
    page_width, page_height = dimensions
    margin = round(options.margin_mm * options.resolution / 25.4)
    usable = (max(1, page_width - margin * 2), max(1, page_height - margin * 2))
    source.thumbnail(usable, Image.Resampling.LANCZOS)
    page = Image.new("RGB", (page_width, page_height), "white")
    page.paste(source, ((page_width - source.width) // 2, (page_height - source.height) // 2))
    return page


class ImagesToPdfConverter(BaseConverter):
    expected_operation = OperationId.IMAGES_TO_PDF
    allowed_extensions = IMAGE_EXTENSIONS

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult:
        self.validate(request)
        if not isinstance(request.options, ImagesToPdfOptions):
            raise StructuredConversionError("invalid_options", "图片转 PDF 参数无效")
        if request.options.mode not in {"merge", "separate"}:
            raise StructuredConversionError("invalid_mode", "图片转 PDF 输出方式无效")
        started = time.perf_counter()
        output_dir = self._output_directory(request)
        prepared_pages: list[Image.Image] = []
        try:
            for index, source in enumerate(request.inputs, start=1):
                cancellation.raise_if_cancelled()
                progress(ProgressUpdate(index - 1, len(request.inputs), f"正在读取 {source.name}"))
                with Image.open(source) as image:
                    prepared_pages.append(_prepare_pdf_page(image, request.options))

            if request.options.mode == "merge":
                target = output_dir / f"{request.inputs[0].stem}_合并.pdf"
                with atomic_output_file(target) as (temporary, committed):
                    prepared_pages[0].save(
                        temporary,
                        "PDF",
                        save_all=True,
                        append_images=prepared_pages[1:],
                        resolution=request.options.resolution,
                    )
                outputs = [committed]
            else:
                final_dir = output_dir / f"{request.inputs[0].stem}_pdfs"
                with atomic_output_directory(final_dir) as (staging, committed):
                    names: list[str] = []
                    for source, page in zip(request.inputs, prepared_pages):
                        path = unique_file_path(staging / f"{source.stem}.pdf")
                        page.save(path, "PDF", resolution=request.options.resolution)
                        names.append(path.name)
                    outputs = [committed / name for name in names]
            progress(ProgressUpdate(len(request.inputs), len(request.inputs), "PDF 已生成"))
            return self._result(request, outputs, started)
        except StructuredConversionError:
            raise
        except Exception as exc:
            raise StructuredConversionError(
                "images_to_pdf_failed",
                "图片生成 PDF 失败",
                technical_detail=str(exc),
                retryable=True,
            ) from exc
        finally:
            for page in prepared_pages:
                page.close()


def _pdf_reader(source: Path) -> PdfReader:
    try:
        reader = PdfReader(source)
        if reader.is_encrypted:
            raise StructuredConversionError(
                "encrypted_pdf",
                f"暂不支持加密 PDF：{source.name}",
                stage="validate",
                suggested_actions=("请先在可信的 PDF 工具中解除密码保护",),
            )
        return reader
    except StructuredConversionError:
        raise
    except Exception as exc:
        raise StructuredConversionError(
            "invalid_pdf",
            f"无法读取 PDF：{source.name}",
            stage="validate",
            technical_detail=str(exc),
        ) from exc


class PdfToImagesConverter(BaseConverter):
    expected_operation = OperationId.PDF_TO_IMAGES
    allowed_extensions = {".pdf"}

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult:
        self.validate(request)
        if len(request.inputs) != 1 or not isinstance(request.options, PdfToImagesOptions):
            raise StructuredConversionError("invalid_request", "PDF 转图片一次只能处理一个 PDF")
        started = time.perf_counter()
        source = request.inputs[0]
        reader = _pdf_reader(source)
        groups = parse_page_ranges(request.options.page_ranges, len(reader.pages))
        page_indexes = list(dict.fromkeys(index for group in groups for index in group))
        format_name = _normalise_format(request.options.target_format)
        if format_name not in {"PNG", "JPEG"}:
            raise StructuredConversionError("invalid_format", "PDF 页面只能输出 PNG 或 JPEG")
        suffix = FORMAT_EXTENSIONS[format_name]
        final_dir = self._output_directory(request) / f"{source.stem}_pages"
        try:
            document = pdfium.PdfDocument(str(source))
            with atomic_output_directory(final_dir) as (staging, committed):
                for current, page_index in enumerate(page_indexes, start=1):
                    cancellation.raise_if_cancelled()
                    progress(
                        ProgressUpdate(
                            current - 1,
                            len(page_indexes),
                            f"正在渲染第 {page_index + 1} 页",
                        )
                    )
                    page = document[page_index]
                    bitmap = page.render(scale=request.options.dpi / 72)
                    image = bitmap.to_pil()
                    destination = staging / f"{source.stem}_{page_index + 1:03d}{suffix}"
                    save_args = (
                        {"quality": request.options.quality, "optimize": True}
                        if format_name == "JPEG"
                        else {}
                    )
                    if format_name == "JPEG":
                        image = _flatten_rgb(image)
                    image.save(destination, format=format_name, **save_args)
                    image.close()
                    bitmap.close()
                    page.close()
                outputs = tuple(
                    committed / f"{source.stem}_{page_index + 1:03d}{suffix}"
                    for page_index in page_indexes
                )
            document.close()
            progress(ProgressUpdate(len(page_indexes), len(page_indexes), "页面导出完成"))
            return self._result(request, outputs, started)
        except StructuredConversionError:
            raise
        except Exception as exc:
            raise StructuredConversionError(
                "pdf_render_failed",
                "PDF 页面渲染失败",
                technical_detail=str(exc),
                retryable=True,
            ) from exc


def _pdf_structure_warning(reader: PdfReader) -> bool:
    root = reader.trailer.get("/Root", {})
    return bool(root.get("/AcroForm") or root.get("/Perms"))


class PdfMergeConverter(BaseConverter):
    expected_operation = OperationId.PDF_MERGE
    allowed_extensions = {".pdf"}

    def validate(self, request: ConversionRequest) -> None:
        super().validate(request)
        if len(request.inputs) < 2:
            raise StructuredConversionError(
                "merge_requires_two", "PDF 合并至少需要两个文件", stage="validate"
            )

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult:
        self.validate(request)
        if not isinstance(request.options, PdfMergeOptions):
            raise StructuredConversionError("invalid_options", "PDF 合并参数无效")
        started = time.perf_counter()
        output_name = request.options.output_name.strip() or "合并文档.pdf"
        if not output_name.lower().endswith(".pdf"):
            output_name += ".pdf"
        target = self._output_directory(request) / Path(output_name).name
        writer = PdfWriter()
        signature_warning = False
        try:
            for current, source in enumerate(request.inputs, start=1):
                cancellation.raise_if_cancelled()
                progress(
                    ProgressUpdate(current - 1, len(request.inputs), f"正在合并 {source.name}")
                )
                reader = _pdf_reader(source)
                signature_warning = signature_warning or _pdf_structure_warning(reader)
                for page in reader.pages:
                    writer.add_page(page)
            with atomic_output_file(target) as (temporary, committed):
                with temporary.open("wb") as output:
                    writer.write(output)
            warnings = (
                ("原 PDF 包含表单或数字签名，合并后相关交互信息可能失效",)
                if signature_warning
                else ()
            )
            progress(ProgressUpdate(len(request.inputs), len(request.inputs), "PDF 合并完成"))
            return self._result(request, [committed], started, warnings)
        except StructuredConversionError:
            raise
        except Exception as exc:
            raise StructuredConversionError(
                "pdf_merge_failed",
                "PDF 合并失败",
                technical_detail=str(exc),
                retryable=True,
            ) from exc
        finally:
            writer.close()


class PdfSplitConverter(BaseConverter):
    expected_operation = OperationId.PDF_SPLIT
    allowed_extensions = {".pdf"}

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult:
        self.validate(request)
        if len(request.inputs) != 1 or not isinstance(request.options, PdfSplitOptions):
            raise StructuredConversionError("invalid_request", "PDF 拆分一次只能处理一个 PDF")
        source = request.inputs[0]
        reader = _pdf_reader(source)
        page_count = len(reader.pages)
        if request.options.mode == "each":
            groups = [[index] for index in range(page_count)]
        elif request.options.mode == "ranges":
            groups = parse_page_ranges(request.options.ranges, page_count)
        else:
            raise StructuredConversionError("invalid_mode", "PDF 拆分方式无效")

        started = time.perf_counter()
        final_dir = self._output_directory(request) / f"{source.stem}_split"
        try:
            with atomic_output_directory(final_dir) as (staging, committed):
                names: list[str] = []
                for current, group in enumerate(groups, start=1):
                    cancellation.raise_if_cancelled()
                    progress(
                        ProgressUpdate(current - 1, len(groups), f"正在生成第 {current} 个文件")
                    )
                    writer = PdfWriter()
                    for page_index in group:
                        writer.add_page(reader.pages[page_index])
                    label = (
                        f"{group[0] + 1:03d}"
                        if len(group) == 1
                        else f"{group[0] + 1}-{group[-1] + 1}"
                    )
                    path = unique_file_path(staging / f"{source.stem}_{label}.pdf")
                    with path.open("wb") as output:
                        writer.write(output)
                    writer.close()
                    names.append(path.name)
                outputs = tuple(committed / name for name in names)
            progress(ProgressUpdate(len(groups), len(groups), "PDF 拆分完成"))
            return self._result(request, outputs, started)
        except StructuredConversionError:
            raise
        except Exception as exc:
            raise StructuredConversionError(
                "pdf_split_failed",
                "PDF 拆分失败",
                technical_detail=str(exc),
                retryable=True,
            ) from exc


class OfficeToPdfAdapter(BaseConverter):
    expected_operation = OperationId.OFFICE_TO_PDF
    allowed_extensions = OFFICE_EXTENSIONS

    def __init__(self, legacy: OfficeConverter | None = None) -> None:
        self.legacy = legacy or OfficeConverter()

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter,
        cancellation: CancellationToken,
    ) -> ConversionResult:
        self.validate(request)
        if not isinstance(request.options, OfficePdfOptions):
            raise StructuredConversionError("invalid_options", "Office 转 PDF 参数无效")
        started = time.perf_counter()
        output_dir = self._output_directory(request)
        outputs: list[Path] = []
        for current, source in enumerate(request.inputs, start=1):
            cancellation.raise_if_cancelled()
            progress(
                ProgressUpdate(
                    current - 1, len(request.inputs), f"正在调用 Office：{source.name}"
                )
            )
            try:
                result = self.legacy.convert(
                    source,
                    output_dir,
                    timeout_seconds=request.options.timeout_seconds,
                    should_cancel=lambda: cancellation.cancelled,
                )
            except LegacyConversionCancelled as exc:
                raise CancelledError() from exc
            except LegacyConversionError as exc:
                raise StructuredConversionError(
                    "office_export_failed",
                    str(exc),
                    technical_detail=repr(exc),
                    retryable=True,
                    suggested_actions=("确认对应 Office 程序可以正常打开该文件",),
                ) from exc
            outputs.append(result.output)
            progress(ProgressUpdate(current, len(request.inputs), f"已完成 {source.name}"))
        return self._result(request, outputs, started)


class ConverterRegistry:
    def __init__(self) -> None:
        self._converters = {
            OperationId.IMAGE_CONVERT: ImageFormatConverter(),
            OperationId.IMAGES_TO_PDF: ImagesToPdfConverter(),
            OperationId.PDF_TO_IMAGES: PdfToImagesConverter(),
            OperationId.PDF_MERGE: PdfMergeConverter(),
            OperationId.PDF_SPLIT: PdfSplitConverter(),
            OperationId.OFFICE_TO_PDF: OfficeToPdfAdapter(),
        }

    def get(self, operation: OperationId) -> BaseConverter:
        try:
            return self._converters[operation]
        except KeyError as exc:
            raise StructuredConversionError(
                "operation_unavailable", f"转换功能不可用：{operation}", stage="validate"
            ) from exc

    def execute(
        self,
        request: ConversionRequest,
        progress: ProgressReporter | None = None,
        cancellation: CancellationToken | None = None,
    ) -> ConversionResult:
        reporter = progress or (lambda _update: None)
        token = cancellation or CancellationToken()
        converter = self.get(request.operation)
        converter.validate(request)
        output_directory = BaseConverter._output_directory(request)
        with atomic_output_transaction(output_directory) as transaction:
            staged_request = replace(
                request,
                output=OutputTarget(
                    directory=transaction.staging_directory,
                    auto_rename=request.output.auto_rename,
                ),
            )
            staged_result = converter.execute(staged_request, reporter, token)
            token.raise_if_cancelled()
            committed_outputs = transaction.commit(
                staged_result.outputs, auto_rename=request.output.auto_rename
            )
        return replace(staged_result, outputs=committed_outputs)
