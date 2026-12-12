"""
Uploaded files: check what they really are, and turn them into an image.

The file name and the browser's content type are only claims, so the type is
read from the first bytes. Photos (JPEG, PNG, WebP) are used as they are; a
PDF's first page is rendered to an image (an invoice's first page carries the
items and the total; later pages are counted and reported).
"""

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps

MAX_BYTES = 20 * 1024 * 1024      # 20 MB per file
MAX_PIXELS = 50_000_000           # a 50-megapixel photo; bigger is refused (decompression bombs)
PREVIEW_SIDE = 1600
PDF_DPI = 200


class UploadError(ValueError):
    """The file can't be used; the message is shown to the user."""


@dataclass
class Prepared:
    kind: str           # "jpeg", "png", "webp", "pdf"
    image: bytes        # JPEG of the receipt (first page for a PDF), for the AI and the preview
    pages: int
    sha256: str


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith(b"%PDF-"):
        return "pdf"
    return None


def prepare(data: bytes) -> Prepared:
    if not data:
        raise UploadError("The file is empty")
    if len(data) > MAX_BYTES:
        raise UploadError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB")
    kind = sniff(data)
    if kind is None:
        raise UploadError("Not a photo or PDF (use JPG, PNG, WebP or PDF)")

    pages = 1
    if kind == "pdf":
        image, pages = _render_pdf(data)
    else:
        image = _normalise(data)
    return Prepared(kind, image, pages, hashlib.sha256(data).hexdigest())


def _normalise(data: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > MAX_PIXELS:
            raise UploadError("The photo is too large (over 50 megapixels)")
        img = ImageOps.exif_transpose(img).convert("RGB")   # phones store "rotate me" in EXIF
    except UploadError:
        raise
    except Exception as e:
        raise UploadError("The image can't be opened (damaged or unsupported)") from e
    img.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90)
    return out.getvalue()


def _render_pdf(data: bytes) -> tuple[bytes, int]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:
        raise UploadError("The PDF can't be opened (damaged or password-protected)") from e
    with doc:
        if doc.needs_pass:
            raise UploadError("The PDF is password-protected")
        if doc.page_count == 0:
            raise UploadError("The PDF has no pages")
        page = doc[0]
        zoom = PDF_DPI / 72
        if page.rect.width * zoom * page.rect.height * zoom > MAX_PIXELS:
            zoom = (MAX_PIXELS / (page.rect.width * page.rect.height)) ** 0.5
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
        return _normalise(pix.tobytes("png")), doc.page_count
