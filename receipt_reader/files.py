"""
Uploaded files: check what they really are, and turn them into images.

The file name and the browser's content type are only claims, so the type is
read from the first bytes. Photos (JPEG, PNG, WebP, and HEIC from iPhones) give
one image; a PDF gives one image per page, up to MAX_PAGES, and the AI reads
the pages together as one document (an invoice's items can run over a page).
"""

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps

try:   # iPhone photos (HEIC); optional so the rest works without it
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIC = True
except ImportError:
    HEIC = False

MAX_BYTES = 20 * 1024 * 1024      # 20 MB per file
MAX_PIXELS = 50_000_000           # a 50-megapixel photo; bigger is refused (decompression bombs)
MAX_PAGES = 5                     # PDF pages sent to the AI; more would overflow its context
PREVIEW_SIDE = 1600
PDF_DPI = 200

HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


class UploadError(ValueError):
    """The file can't be used; the message is shown to the user."""


@dataclass
class Prepared:
    kind: str             # "jpeg", "png", "webp", "heic", "pdf"
    images: list[bytes]   # JPEG per page, for the AI and the preview
    pages: int            # pages in the file (a PDF may have more than len(images))
    sha256: str


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp" and data[8:12] in HEIC_BRANDS:
        return "heic"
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
        raise UploadError("Not a photo or PDF (use JPG, PNG, WebP, HEIC or PDF)")
    if kind == "heic" and not HEIC:
        raise UploadError("iPhone photos (HEIC) need the pillow-heif package")

    if kind == "pdf":
        images, pages = _render_pdf(data)
    else:
        images, pages = [_normalise(data)], 1
    return Prepared(kind, images, pages, hashlib.sha256(data).hexdigest())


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


def _render_pdf(data: bytes) -> tuple[list[bytes], int]:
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
        images = []
        for page in list(doc)[:MAX_PAGES]:
            zoom = PDF_DPI / 72
            if page.rect.width * zoom * page.rect.height * zoom > MAX_PIXELS:
                zoom = (MAX_PIXELS / (page.rect.width * page.rect.height)) ** 0.5
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            images.append(_normalise(pix.tobytes("png")))
        return images, doc.page_count
