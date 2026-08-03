import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
from pypdf import PdfReader, PdfWriter

from format_converter.converter import ConversionError as LegacyConversionError
from format_converter.domain import (
    CancellationToken,
    CancelledError,
    ConversionRequest,
    ImageConvertOptions,
    ImagesToPdfOptions,
    OfficePdfOptions,
    OperationId,
    OutputTarget,
    PdfMergeOptions,
    PdfSplitOptions,
    PdfToImagesOptions,
    StructuredConversionError,
)
from format_converter.operations import (
    ConverterRegistry,
    OfficeToPdfAdapter,
    parse_page_ranges,
)


def make_pdf(path: Path, page_sizes: list[tuple[int, int]]) -> None:
    writer = PdfWriter()
    for width, height in page_sizes:
        writer.add_blank_page(width=width, height=height)
    with path.open("wb") as output:
        writer.write(output)
    writer.close()


class PageRangeTests(unittest.TestCase):
    def test_parses_grouped_ranges_as_zero_based_pages(self) -> None:
        self.assertEqual(
            parse_page_ranges("1-3, 5，7-8", 8),
            [[0, 1, 2], [4], [6, 7]],
        )

    def test_empty_range_means_all_pages(self) -> None:
        self.assertEqual(parse_page_ranges("", 3), [[0, 1, 2]])

    def test_rejects_reversed_or_out_of_bounds_ranges(self) -> None:
        for expression in ("0", "3-2", "1-4", "a-b", "1,,2"):
            with self.subTest(expression=expression):
                with self.assertRaises(StructuredConversionError):
                    parse_page_ranges(expression, 3)


class ImageConversionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.registry = ConverterRegistry()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_converts_transparent_png_to_jpeg_with_background(self) -> None:
        source = self.folder / "透明图片.png"
        image = Image.new("RGBA", (24, 16), (255, 0, 0, 128))
        image.save(source)
        image.close()
        request = ConversionRequest(
            operation=OperationId.IMAGE_CONVERT,
            inputs=(source,),
            output=OutputTarget(self.folder),
            options=ImageConvertOptions(
                target_format="JPG", quality=88, background="#FFFFFF"
            ),
        )

        result = self.registry.execute(request)

        self.assertEqual(len(result.outputs), 1)
        with Image.open(result.outputs[0]) as converted:
            self.assertEqual(converted.mode, "RGB")
            self.assertEqual(converted.size, (24, 16))

    def test_merges_images_into_ordered_multipage_pdf(self) -> None:
        sources = []
        for index, size in enumerate(((20, 30), (40, 25)), start=1):
            path = self.folder / f"image-{index}.png"
            image = Image.new("RGB", size, (index * 80, 40, 50))
            image.save(path)
            image.close()
            sources.append(path)
        request = ConversionRequest(
            operation=OperationId.IMAGES_TO_PDF,
            inputs=tuple(sources),
            output=OutputTarget(self.folder),
            options=ImagesToPdfOptions(mode="merge", page_size="original", margin_mm=0),
        )

        result = self.registry.execute(request)

        self.assertEqual(len(result.outputs), 1)
        reader = PdfReader(result.outputs[0])
        self.assertEqual(len(reader.pages), 2)

    def test_batch_failure_leaves_no_completed_outputs_or_staging_files(self) -> None:
        output = self.folder / "output"
        valid = self.folder / "valid.png"
        broken = self.folder / "broken.png"
        image = Image.new("RGB", (12, 10), "green")
        image.save(valid)
        image.close()
        broken.write_bytes(b"not an image")
        request = ConversionRequest(
            operation=OperationId.IMAGE_CONVERT,
            inputs=(valid, broken),
            output=OutputTarget(output),
            options=ImageConvertOptions(target_format="JPEG"),
        )

        with self.assertRaises(StructuredConversionError):
            self.registry.execute(request)

        self.assertEqual(list(output.glob("*")), [])

    def test_cancellation_rolls_back_the_whole_batch(self) -> None:
        output = self.folder / "output"
        sources = []
        for index in range(2):
            source = self.folder / f"source-{index}.png"
            image = Image.new("RGB", (12, 10), (index * 100, 30, 40))
            image.save(source)
            image.close()
            sources.append(source)
        token = CancellationToken()
        request = ConversionRequest(
            operation=OperationId.IMAGE_CONVERT,
            inputs=tuple(sources),
            output=OutputTarget(output),
            options=ImageConvertOptions(target_format="JPEG"),
        )

        def cancel_after_first(update) -> None:
            if update.current == 1:
                token.cancel()

        with self.assertRaises(CancelledError):
            self.registry.execute(request, progress=cancel_after_first, cancellation=token)

        self.assertEqual(list(output.glob("*")), [])

    def test_cancellation_after_last_item_still_prevents_commit(self) -> None:
        output = self.folder / "output"
        source = self.folder / "source.png"
        image = Image.new("RGB", (12, 10), "purple")
        image.save(source)
        image.close()
        token = CancellationToken()
        request = ConversionRequest(
            operation=OperationId.IMAGE_CONVERT,
            inputs=(source,),
            output=OutputTarget(output),
            options=ImageConvertOptions(target_format="JPEG"),
        )

        def cancel_at_completion(update) -> None:
            if update.current == update.total:
                token.cancel()

        with self.assertRaises(CancelledError):
            self.registry.execute(request, progress=cancel_at_completion, cancellation=token)

        self.assertEqual(list(output.glob("*")), [])

    def test_separate_pdfs_keep_duplicate_source_stems(self) -> None:
        output = self.folder / "output"
        sources = []
        for index, color in enumerate(("red", "blue")):
            source_dir = self.folder / f"source-{index}"
            source_dir.mkdir()
            source = source_dir / "同名.png"
            image = Image.new("RGB", (12, 10), color)
            image.save(source)
            image.close()
            sources.append(source)
        request = ConversionRequest(
            operation=OperationId.IMAGES_TO_PDF,
            inputs=tuple(sources),
            output=OutputTarget(output),
            options=ImagesToPdfOptions(mode="separate"),
        )

        result = self.registry.execute(request)

        self.assertEqual(len(result.outputs), 2)
        self.assertEqual(len(set(result.outputs)), 2)
        self.assertTrue(all(path.is_file() for path in result.outputs))


class PdfConversionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.registry = ConverterRegistry()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_merges_pdfs_in_input_order(self) -> None:
        first = self.folder / "first.pdf"
        second = self.folder / "second.pdf"
        make_pdf(first, [(100, 200)])
        make_pdf(second, [(300, 400), (500, 600)])
        request = ConversionRequest(
            operation=OperationId.PDF_MERGE,
            inputs=(first, second),
            output=OutputTarget(self.folder),
            options=PdfMergeOptions(output_name="结果.pdf"),
        )

        result = self.registry.execute(request)

        reader = PdfReader(result.outputs[0])
        self.assertEqual(len(reader.pages), 3)
        self.assertEqual(float(reader.pages[0].mediabox.width), 100)
        self.assertEqual(float(reader.pages[1].mediabox.width), 300)

    def test_splits_pdf_by_ranges(self) -> None:
        source = self.folder / "报告.pdf"
        make_pdf(source, [(100, 100)] * 5)
        request = ConversionRequest(
            operation=OperationId.PDF_SPLIT,
            inputs=(source,),
            output=OutputTarget(self.folder),
            options=PdfSplitOptions(mode="ranges", ranges="1-2,4-5"),
        )

        result = self.registry.execute(request)

        self.assertEqual(len(result.outputs), 2)
        self.assertEqual([len(PdfReader(path).pages) for path in result.outputs], [2, 2])

    def test_renders_selected_pdf_pages_to_png(self) -> None:
        source = self.folder / "slides.pdf"
        make_pdf(source, [(144, 72), (72, 144)])
        request = ConversionRequest(
            operation=OperationId.PDF_TO_IMAGES,
            inputs=(source,),
            output=OutputTarget(self.folder),
            options=PdfToImagesOptions(
                target_format="PNG", dpi=144, page_ranges="2"
            ),
        )

        result = self.registry.execute(request)

        self.assertEqual(len(result.outputs), 1)
        with Image.open(result.outputs[0]) as rendered:
            self.assertEqual(rendered.size, (144, 288))

    def test_rejects_merge_with_only_one_pdf(self) -> None:
        source = self.folder / "single.pdf"
        make_pdf(source, [(100, 100)])
        request = ConversionRequest(
            operation=OperationId.PDF_MERGE,
            inputs=(source,),
            output=OutputTarget(self.folder),
            options=PdfMergeOptions(),
        )
        with self.assertRaisesRegex(StructuredConversionError, "至少需要两个"):
            self.registry.execute(request)

    def test_duplicate_split_ranges_get_unique_output_names(self) -> None:
        source = self.folder / "重复范围.pdf"
        make_pdf(source, [(100, 100)] * 2)
        request = ConversionRequest(
            operation=OperationId.PDF_SPLIT,
            inputs=(source,),
            output=OutputTarget(self.folder),
            options=PdfSplitOptions(mode="ranges", ranges="1,1"),
        )

        result = self.registry.execute(request)

        self.assertEqual(len(result.outputs), 2)
        self.assertEqual(len(set(result.outputs)), 2)
        self.assertTrue(all(path.is_file() for path in result.outputs))

    def test_corrupt_pdf_is_rejected_without_temporary_outputs(self) -> None:
        output = self.folder / "output"
        output.mkdir()
        source = self.folder / "损坏.pdf"
        source.write_bytes(b"this is not a pdf")
        request = ConversionRequest(
            operation=OperationId.PDF_TO_IMAGES,
            inputs=(source,),
            output=OutputTarget(output),
            options=PdfToImagesOptions(),
        )

        with self.assertRaisesRegex(StructuredConversionError, "无法读取 PDF"):
            self.registry.execute(request)

        self.assertEqual(list(output.glob("*")), [])


class OfficeBatchTransactionTests(unittest.TestCase):
    def test_second_office_failure_rolls_back_first_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            output = folder / "output"
            sources = (folder / "first.docx", folder / "second.docx")
            for source in sources:
                source.write_bytes(b"office input")

            class FailingOfficeConverter:
                def convert(self, source, output_directory, **_kwargs):
                    source_path = Path(source)
                    if source_path.name == "second.docx":
                        raise LegacyConversionError("second document failed")
                    destination = Path(output_directory) / f"{source_path.stem}.pdf"
                    destination.write_bytes(b"%PDF-1.7\n")
                    return SimpleNamespace(output=destination)

            registry = ConverterRegistry()
            registry._converters[OperationId.OFFICE_TO_PDF] = OfficeToPdfAdapter(
                FailingOfficeConverter()
            )
            request = ConversionRequest(
                operation=OperationId.OFFICE_TO_PDF,
                inputs=sources,
                output=OutputTarget(output),
                options=OfficePdfOptions(),
            )

            with self.assertRaisesRegex(StructuredConversionError, "second document failed"):
                registry.execute(request)

            self.assertEqual(list(output.glob("*")), [])


if __name__ == "__main__":
    unittest.main()
