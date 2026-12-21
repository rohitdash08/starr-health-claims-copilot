from io import BytesIO

import pytest
from PIL import Image, UnidentifiedImageError
from pypdf import PdfWriter

from document_service.receive import inspect_file


def test_multipage_pdf() -> None:
    output = BytesIO()
    writer = PdfWriter()
    for _ in range(2):
        writer.add_blank_page(width=20, height=20)
    writer.write(output)
    assert inspect_file(output.getvalue()) == ("pdf", 2)


def test_photo() -> None:
    output = BytesIO()
    Image.new("RGB", (4, 4)).save(output, "JPEG")
    assert inspect_file(output.getvalue()) == ("jpeg", 1)


def test_invalid_content() -> None:
    with pytest.raises(UnidentifiedImageError):
        inspect_file(b"<html>Access denied</html>")
