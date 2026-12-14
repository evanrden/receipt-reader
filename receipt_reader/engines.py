"""
The AI that reads a receipt image: a local model through Ollama (default),
or Google Gemini. Both return a Receipt, so the rest of the app doesn't care.
"""

import base64
import io
import json
import os
import time
from dataclasses import dataclass

import httpx
from PIL import Image, ImageOps

from .interpret import interpret
from .schema import Receipt, ReceiptLines, json_schema

PROMPT = """\
Read this receipt or invoice and return its contents as JSON.

Rules:
- Copy item names exactly as printed. Skip lines that are not purchased items
  (headers, addresses, thank-you notes). Modifiers like "Less Ice" or "+Hot"
  printed under an item are not separate items.
- Amounts are Indonesian Rupiah. Return whole numbers without separators:
  "45,500", "45.500" and "Rp 45.500" all mean 45500. Two digits after the last
  separator are cents: "365,000.00" and "365.000,00" mean 365000.
- quantity: the count printed on the item's line, often before the name ("2 TEH MANIS")
  or in its own column ("2 x 4,000"). Put it in quantity, not in the name; null if none.
- total_price of an item is the amount printed on its line.
- summary_lines: copy every line below the items that has an amount (subtotal,
  discount, service, tax such as PB1 or PPN, total, cash or card payment,
  change), top to bottom, with its label exactly as printed.
- Use null for anything that is not printed. Do not calculate missing values.
- Several images are consecutive pages of one document: read them as one.
"""

RECHECK = """\
Your reading does not add up:
{problems}
Look at the receipt again, especially those numbers, the quantities and any item you may have
missed or read twice. Copy exactly what is printed and return the whole JSON again. If the
receipt itself really doesn't add up, keep the numbers as printed.
"""

MAX_SIDE = 1600  # px; larger photos are scaled down before sending


def image_bytes_for_model(data: bytes) -> bytes:
    """Upright (EXIF), RGB, at most MAX_SIDE px, as JPEG."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=92)
    return out.getvalue()


def _pages(image: bytes | list[bytes]) -> list[bytes]:
    return [image] if isinstance(image, bytes) else list(image)


@dataclass
class Reading:
    receipt: Receipt
    engine: str
    seconds: float
    raw: str
    first: Receipt | None = None   # set when a second look replaced the first reading


def read_checked(engine, image: bytes | list[bytes]) -> Reading:
    """Read, check the arithmetic, and if it fails, ask the model to look again.

    The second reading is kept only if it has fewer problems than the first, so a second look
    can't make a receipt worse by the check's measure. (It could still invent numbers that add
    up; the CORD scores in the README measure whether it does.)
    """
    from .checks import check

    first = engine.read(image)
    problems = check(first.receipt)
    if not problems:
        return first
    try:
        second = engine.read(image, previous=first.raw, problems=[p.message for p in problems])
    except Exception:   # the first reading is still usable
        return first
    seconds = first.seconds + second.seconds
    if len(check(second.receipt)) < len(problems):
        return Reading(second.receipt, second.engine, seconds, second.raw, first=first.receipt)
    return Reading(first.receipt, first.engine, seconds, first.raw)


def _recheck(problems: list[str]) -> str:
    return RECHECK.format(problems="\n".join(f"- {p}" for p in problems))


class OllamaEngine:
    def __init__(self, model: str = "qwen2.5vl:7b", host: str | None = None, timeout: float = 300):
        self.model = model
        self.host = (host or os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout

    @property
    def name(self) -> str:
        return f"ollama:{self.model}"

    def read(self, image: bytes | list[bytes], previous: str | None = None,
             problems: list[str] | None = None) -> Reading:
        """One photo, or the pages of one document. With previous + problems: a second look."""
        pages = _pages(image)
        start = time.perf_counter()
        messages = [{
            "role": "user",
            "content": PROMPT,
            "images": [base64.b64encode(image_bytes_for_model(p)).decode() for p in pages],
        }]
        if previous is not None:
            messages += [{"role": "assistant", "content": previous},
                         {"role": "user", "content": _recheck(problems or [])}]
        response = httpx.post(
            f"{self.host}/api/chat",
            json={
                "model": self.model,
                "messages": messages,
                "format": json_schema(),   # structured output: the reply must match the schema
                "stream": False,
                "think": False,
                # each page is ~1,600 tokens of image; leave room for the answer
                "options": {"temperature": 0, "num_ctx": 8192 if len(pages) == 1 else 4096 + 3072 * len(pages)},
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        raw = response.json()["message"]["content"]
        receipt = interpret(ReceiptLines.model_validate_json(raw))
        return Reading(receipt, self.name, time.perf_counter() - start, raw)


class GeminiEngine:
    def __init__(self, model: str = "gemini-2.5-flash", api_key: str | None = None):
        from google import genai  # imported here so the local engine works without it

        self.model = model
        self._client = genai.Client(api_key=api_key or os.getenv("GEMINI_API_KEY"))

    @property
    def name(self) -> str:
        return f"gemini:{self.model}"

    def read(self, image: bytes | list[bytes], previous: str | None = None,
             problems: list[str] | None = None) -> Reading:
        from google.genai import types

        start = time.perf_counter()
        parts = [types.Part.from_bytes(data=image_bytes_for_model(p), mime_type="image/jpeg") for p in _pages(image)]
        contents = [*parts, PROMPT]
        if previous is not None:
            contents += [f"Your first reading:\n{previous}", _recheck(problems or [])]
        response = self._client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0,
                response_mime_type="application/json",
                response_schema=ReceiptLines,
            ),
        )
        raw = response.text or "{}"
        receipt = interpret(ReceiptLines.model_validate(json.loads(raw)))
        return Reading(receipt, self.name, time.perf_counter() - start, raw)


def make_engine(spec: str):
    """'ollama:qwen2.5vl:7b' or 'gemini:gemini-2.5-flash'."""
    kind, _, model = spec.partition(":")
    if kind == "ollama":
        return OllamaEngine(model or "qwen2.5vl:7b")
    if kind == "gemini":
        return GeminiEngine(model or "gemini-2.5-flash")
    raise ValueError(f"unknown engine {spec!r}; use ollama:<model> or gemini:<model>")
