"""
The background reader: takes uploaded receipts one at a time and runs the AI.

One at a time on purpose: a local model uses the whole GPU, and the free
Gemini tier allows only a few requests a minute. The web page polls for
progress, so an upload returns at once.
"""

import logging
import os
import queue
import threading
from collections.abc import Callable
from pathlib import Path

from .engines import read_checked
from .store import FAILED, QUEUED, READING, Store

log = logging.getLogger("receipt_reader.worker")


def second_look_on() -> bool:
    """RECEIPT_SECOND_LOOK=1: re-ask the model when the maths check fails (see README)."""
    return os.getenv("RECEIPT_SECOND_LOOK", "") == "1"


def page_file(images: Path, receipt_id: int, page: int = 1) -> Path:
    """Page 1 is <id>.jpg, page 2 <id>-2.jpg, ..."""
    return images / (f"{receipt_id}.jpg" if page == 1 else f"{receipt_id}-{page}.jpg")


def page_files(images: Path, receipt_id: int) -> list[Path]:
    files, page = [], 1
    while page_file(images, receipt_id, page).exists():
        files.append(page_file(images, receipt_id, page))
        page += 1
    return files


class Worker:
    def __init__(self, store: Store, images: Path, engine_for: Callable[[], object]):
        self.store = store
        self.images = images
        self.engine_for = engine_for          # returns the engine chosen in the settings
        self._queue: queue.Queue[int] = queue.Queue()
        self._thread: threading.Thread | None = None

    def start(self):
        # Receipts that were waiting or half-read when the app last stopped
        for row in self.store.with_status(QUEUED, READING):
            self.store.set_status(row.id, QUEUED)
            self._queue.put(row.id)
        self._thread = threading.Thread(target=self._run, name="receipt-reader", daemon=True)
        self._thread.start()

    def submit(self, receipt_id: int):
        self.store.set_status(receipt_id, QUEUED)
        self._queue.put(receipt_id)

    def waiting(self) -> int:
        return self._queue.qsize()

    def _run(self):
        while True:
            self.process(self._queue.get())

    def process(self, receipt_id: int):
        """Read one receipt now (the thread calls this; tests call it directly)."""
        row = self.store.get(receipt_id)
        if row is None:          # deleted while waiting
            return
        self.store.set_status(receipt_id, READING)
        try:
            engine = self.engine_for()
            pages = [p.read_bytes() for p in page_files(self.images, receipt_id)]
            # Off by default: on 100 CORD receipts Qwen2.5-VL returned the same reading every time
            reading = read_checked(engine, pages) if second_look_on() else engine.read(pages)
            name = reading.engine + (" (second look)" if reading.first is not None else "")
            self.store.save_reading(receipt_id, reading.receipt, name, reading.seconds)
        except Exception as e:
            log.exception("Reading receipt %s failed", receipt_id)
            self.store.set_status(receipt_id, FAILED, _plain(e))


def _plain(e: Exception) -> str:
    """An error message a user can act on."""
    text = f"{type(e).__name__}: {e}"
    if "ConnectError" in text or "Connection refused" in text:
        return "Can't reach the local AI. Is Ollama running?"
    if "ReadTimeout" in text or "timed out" in text:
        return "The AI took too long. Try again (is a game using the GPU?)"
    if "429" in text or "RESOURCE_EXHAUSTED" in text:
        return "Gemini's free limit was reached. Wait a minute and try again"
    if "API key" in text or "API_KEY" in text or "401" in text or "403" in text:
        return "Gemini refused the API key. Check GEMINI_API_KEY in .env"
    return text[:300]
