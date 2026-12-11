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
  "45,500", "45.500" and "Rp 45.500" all mean 45500.
- total_price of an item is the amount printed on its line.
- summary_lines: copy every line below the items that has an amount (subtotal,
  discount, service, tax such as PB1 or PPN, total, cash or card payment,
  change), top to bottom, with its label exactly as printed.
- Use null for anything that is not printed. Do not calculate missing values.
"""

MAX_SIDE = 1600  # px; larger photos are scaled down before sending


def image_bytes_for_model(data: bytes) -> bytes:
    """Upright (EXIF), RGB, at most MAX_SIDE px, as JPEG."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=92)
    return out.getvalue()


@dataclass
class Reading:
    receipt: Receipt
    engine: str
    seconds: float
    raw: str


class OllamaEngine:
    def __init__(self, model: str = "qwen3-vl:8b-instruct", host: str | None = None, timeout: float = 300):
        self.model = model
        self.host = (host or os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout

    @property
    def name(self) -> str:
        return f"ollama:{self.model}"

    def read(self, image: bytes) -> Reading:
        start = time.perf_counter()
        response = httpx.post(
            f"{self.host}/api/chat",
            json={
                "model": self.model,
                "messages": [{
                    "role": "user",
                    "content": PROMPT,
                    "images": [base64.b64encode(image_bytes_for_model(image)).decode()],
                }],
                "format": json_schema(),   # structured output: the reply must match the schema
                "stream": False,
                "think": False,
                "options": {"temperature": 0, "num_ctx": 8192},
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

    def read(self, image: bytes) -> Reading:
        from google.genai import types

        start = time.perf_counter()
        response = self._client.models.generate_content(
            model=self.model,
            contents=[types.Part.from_bytes(data=image_bytes_for_model(image), mime_type="image/jpeg"), PROMPT],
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
    """'ollama:qwen3-vl:8b-instruct' or 'gemini:gemini-2.5-flash'."""
    kind, _, model = spec.partition(":")
    if kind == "ollama":
        return OllamaEngine(model or "qwen3-vl:8b-instruct")
    if kind == "gemini":
        return GeminiEngine(model or "gemini-2.5-flash")
    raise ValueError(f"unknown engine {spec!r}; use ollama:<model> or gemini:<model>")
