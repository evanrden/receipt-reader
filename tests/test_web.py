"""The web app, with a fake AI: upload, read, review, export."""

import io
import time
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image

from receipt_reader.engines import Reading
from receipt_reader.schema import Item, Receipt
from receipt_reader.web import create_app


def photo(color="white", size=(300, 500)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG")
    return out.getvalue()


def pdf(pages=1) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for n in range(pages):
        doc.new_page(width=300, height=500).insert_text((40, 60), f"INVOICE page {n + 1}")
    return doc.tobytes()


COFFEE = Receipt(merchant="Kopi Kenangan", date="2026-12-11",
                 items=[Item(name="Kopi Susu", quantity=2, unit_price=18000, total_price=36000)],
                 subtotal=36000, tax=3600, total=39600, paid=50000, change=10400)


class FakeAI:
    def __init__(self):
        self.answers = []      # Receipts (or exceptions) to return, in order
        self.seen = []         # first page of each reading
        self.pages = []        # number of pages in each reading
        self.rechecks = []     # the problems given to each second look
        self.last = COFFEE

    def read(self, image, previous=None, problems=None) -> Reading:
        if previous is not None:   # a second look: the next queued answer, or the same reading again
            self.rechecks.append(problems)
            answer = self.answers.pop(0) if self.answers else self.last
            return Reading(answer, "fake:ai", 0.1, "{}")
        pages = [image] if isinstance(image, bytes) else list(image)
        self.pages.append(len(pages))
        self.seen.append(pages[0])
        answer = self.answers.pop(0) if self.answers else COFFEE
        if isinstance(answer, Exception):
            raise answer
        self.last = answer
        return Reading(answer, "fake:ai", 0.1, "{}")


@pytest.fixture
def ai():
    return FakeAI()


@pytest.fixture
def client(tmp_path, ai):
    app = create_app(tmp_path, engine_for=lambda: ai, start_worker=False)
    with TestClient(app) as c:
        c.app = app
        yield c


def upload(client, *files, read=True):
    response = client.post("/api/receipts", files=[("files", f) for f in files])
    assert response.status_code == 200
    body = response.json()
    if read:   # what the background thread does, done here so the test is deterministic
        for r in body["added"]:
            client.app.state.worker.process(r["id"])
    return body


def test_upload_a_photo_and_it_is_read(client, ai):
    body = upload(client, ("struk.jpg", photo(), "image/jpeg"))
    assert [r["filename"] for r in body["added"]] == ["struk.jpg"] and body["rejected"] == []
    assert body["added"][0]["state"] == "waiting"

    r = client.get("/api/receipts").json()["receipts"][0]
    assert r["state"] == "ok" and r["receipt"]["total"] == 39600 and r["issues"] == []
    assert len(ai.seen) == 1 and ai.seen[0].startswith(b"\xff\xd8")   # the AI gets a JPEG


def test_a_reading_that_doesnt_add_up_needs_checking(client, ai):
    ai.answers = [COFFEE.model_copy(update={"total": 49600})]
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    r = client.get("/api/receipts/1").json()
    assert r["state"] == "check"
    assert "Subtotal - discount + service + tax = Rp 39.600, but the total says Rp 49.600" in r["issues"][0]["message"]


def test_every_page_of_a_pdf_is_read_together(client, ai):
    body = upload(client, ("invoice.pdf", pdf(pages=3), "application/pdf"))
    added = body["added"][0]
    assert (added["kind"], added["pages"], added["pages_read"]) == ("pdf", 3, 3)
    assert ai.pages == [3] and ai.seen[0].startswith(b"\xff\xd8")     # one reading, three images
    for page in (1, 2, 3):
        image = client.get(f"/api/receipts/1/image?page={page}")
        assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert client.get("/api/receipts/1/image?page=4").status_code == 404
    assert client.get("/api/receipts/1/image?page=0").status_code == 404


def test_a_long_pdf_reads_only_the_first_five_pages(client, ai):
    added = upload(client, ("long.pdf", pdf(pages=7), "application/pdf"))["added"][0]
    assert (added["pages"], added["pages_read"]) == (7, 5)
    assert ai.pages == [5]


def test_an_iphone_photo_is_accepted(client, ai):
    import pillow_heif  # noqa: F401  (registers the HEIC format with Pillow)

    out = io.BytesIO()
    Image.new("RGB", (300, 500), "white").save(out, format="HEIF")
    body = upload(client, ("IMG_0001.HEIC", out.getvalue(), "image/heic"))
    assert body["added"][0]["kind"] == "heic"
    assert ai.seen[0].startswith(b"\xff\xd8")      # turned into a JPEG for the AI


def test_files_that_are_not_receipts_are_refused(client):
    body = upload(client, ("notes.txt", b"hello", "text/plain"),
                  ("fake.jpg", b"MZ\x90\x00 not really a jpeg", "image/jpeg"),
                  ("empty.png", b"", "image/png"), read=False)
    assert body["added"] == []
    assert [r["reason"] for r in body["rejected"]] == [
        "Not a photo or PDF (use JPG, PNG, WebP, HEIC or PDF)",
        "Not a photo or PDF (use JPG, PNG, WebP, HEIC or PDF)",
        "The file is empty",
    ]


def test_a_broken_image_is_refused(client):
    body = upload(client, ("broken.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 100, "image/jpeg"), read=False)
    assert body["rejected"][0]["reason"] == "The image can't be opened (damaged or unsupported)"


def test_the_same_file_twice_is_refused(client):
    upload(client, ("a.jpg", photo(), "image/jpeg"))
    body = upload(client, ("copy of a.jpg", photo(), "image/jpeg"), read=False)
    assert body["rejected"] == [{"filename": "copy of a.jpg", "reason": "Already uploaded as #1 (a.jpg)"}]


def test_a_different_photo_of_the_same_receipt_is_flagged(client, ai):
    upload(client, ("a.jpg", photo("white"), "image/jpeg"), ("b.jpg", photo("gray"), "image/jpeg"))
    receipts = client.get("/api/receipts").json()["receipts"]
    assert receipts[0]["issues"] == []
    assert receipts[1]["state"] == "check"
    assert receipts[1]["issues"][-1]["message"] == "Same date and total as #1 (a.jpg): uploaded twice?"


def test_the_file_name_is_only_a_label(client):
    body = upload(client, ("../../evil<script>.jpg", photo(), "image/jpeg"), read=False)
    assert body["added"][0]["filename"] == "evil<script>.jpg"         # no folders
    assert list((client.app.state.images).iterdir())[0].name == "1.jpg"  # stored under its number


def test_review_saves_the_corrected_reading(client, ai):
    ai.answers = [COFFEE.model_copy(update={"total": 49600})]
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    fixed = COFFEE.model_dump()
    saved = client.put("/api/receipts/1", json=fixed).json()
    assert saved["state"] == "reviewed" and saved["receipt"]["total"] == 39600 and saved["issues"] == []


def test_the_live_check_does_not_save(client):
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    draft = COFFEE.model_copy(update={"change": 1}).model_dump()
    issues = client.post("/api/receipts/1/check", json=draft).json()["issues"]
    assert [i["field"] for i in issues] == ["change"]
    assert client.get("/api/receipts/1").json()["receipt"]["change"] == 10400


def test_a_failed_reading_can_be_tried_again(client, ai):
    ai.answers = [ConnectionError("Connection refused")]
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    r = client.get("/api/receipts/1").json()
    assert r["state"] == "failed" and r["error"] == "Can't reach the local AI. Is Ollama running?"

    assert client.post("/api/receipts/1/retry").json()["state"] == "waiting"
    client.app.state.worker.process(1)
    assert client.get("/api/receipts/1").json()["state"] == "ok"


def test_saving_before_the_reading_is_done_is_refused(client):
    upload(client, ("struk.jpg", photo(), "image/jpeg"), read=False)
    assert client.put("/api/receipts/1", json=COFFEE.model_dump()).status_code == 409


def test_delete_removes_the_receipt_and_its_images(client):
    upload(client, ("invoice.pdf", pdf(pages=2), "application/pdf"))
    assert client.delete("/api/receipts/1").status_code == 200
    assert client.get("/api/receipts/1").status_code == 404
    assert list(client.app.state.images.iterdir()) == []


def test_excel_download_has_every_read_receipt(client, ai):
    ai.answers = [COFFEE, COFFEE.model_copy(update={"date": "2026-12-12", "total": 1})]
    upload(client, ("a.jpg", photo("white"), "image/jpeg"), ("b.jpg", photo("gray"), "image/jpeg"))
    upload(client, ("c.jpg", photo("black"), "image/jpeg"), read=False)     # still waiting: left out
    response = client.get("/export.xlsx")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    sheet = load_workbook(BytesIO(response.content))["Receipts"]
    assert [sheet.cell(r, 2).value for r in (2, 3)] == ["#1 a.jpg", "#2 b.jpg"]
    assert sheet.cell(3, 14).value.startswith("Subtotal - discount")      # the check travels with it
    assert sheet.cell(4, 2).value == "Total"


def test_pages_render(client):
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    assert "Receipt Reader" in client.get("/").text
    page = client.get("/receipts/1").text
    assert 'data-receipt-id="1"' in page
    assert client.get("/receipts/99").status_code == 404
    assert client.get("/static/app.css").status_code == 200


def test_settings_refuse_an_engine_that_isnt_available(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = client.put("/api/settings", json={"engine": "gemini:gemini-2.5-flash"})
    assert r.status_code == 400 and "GEMINI_API_KEY" in r.json()["detail"]
    assert client.put("/api/settings", json={"engine": "made-up"}).status_code == 400


def test_waiting_receipts_are_picked_up_again_after_a_restart(tmp_path, ai):
    app = create_app(tmp_path, engine_for=lambda: ai, start_worker=False)
    with TestClient(app) as c:
        c.post("/api/receipts", files=[("files", ("a.jpg", photo(), "image/jpeg"))])
    # the app stopped before reading it; a new start finds it again
    app2 = create_app(tmp_path, engine_for=lambda: ai, start_worker=False)
    worker = app2.state.worker
    assert [r.id for r in app2.state.store.with_status("queued", "reading")] == [1]
    worker.start()
    for _ in range(50):
        if app2.state.store.get(1).status == "done":
            break
        time.sleep(0.05)
    assert app2.state.store.get(1).status == "done"


def test_two_uploads_of_the_same_file_at_once_add_it_once(client):
    from concurrent.futures import ThreadPoolExecutor

    data = photo("navy")
    with ThreadPoolExecutor(4) as pool:
        bodies = list(pool.map(lambda n: upload(client, (f"copy{n}.jpg", data, "image/jpeg"), read=False), range(4)))
    assert sum(len(b["added"]) for b in bodies) == 1
    assert sum(len(b["rejected"]) for b in bodies) == 3
    assert len(client.get("/api/receipts").json()["receipts"]) == 1


def test_a_reading_that_does_not_add_up_gets_a_second_look(client, ai, monkeypatch):
    monkeypatch.setenv("RECEIPT_SECOND_LOOK", "1")
    misread = COFFEE.model_copy(update={"total": 36900})      # one digit wrong
    ai.answers = [misread, COFFEE]
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    assert "the total says Rp 36.900" in " ".join(ai.rechecks[0])     # the model is told what's wrong
    r = client.get("/api/receipts/1").json()
    assert r["receipt"]["total"] == 39600 and r["issues"] == []
    assert r["engine"].endswith("(second look)")


def test_a_second_look_that_is_no_better_is_dropped(client, ai, monkeypatch):
    monkeypatch.setenv("RECEIPT_SECOND_LOOK", "1")
    misread = COFFEE.model_copy(update={"total": 36900})
    ai.answers = [misread]           # the second look returns the same reading
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    r = client.get("/api/receipts/1").json()
    assert r["receipt"]["total"] == 36900 and r["issues"]
    assert not r["engine"].endswith("(second look)")


def test_a_reading_that_adds_up_is_not_read_twice(client, ai):
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    assert ai.rechecks == []


def test_the_second_look_is_off_unless_switched_on(client, ai, monkeypatch):
    monkeypatch.delenv("RECEIPT_SECOND_LOOK", raising=False)
    ai.answers = [COFFEE.model_copy(update={"total": 36900})]
    upload(client, ("struk.jpg", photo(), "image/jpeg"))
    assert ai.rechecks == []
