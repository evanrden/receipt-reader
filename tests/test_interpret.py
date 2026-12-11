import pytest

from receipt_reader.interpret import classify, interpret
from receipt_reader.schema import ReceiptLines


@pytest.mark.parametrize("label, field", [
    ("SUBTOTAL", "subtotal"), ("Sub Total", "subtotal"), ("SUB-TOTAL", "subtotal"),
    ("PB1 10%", "tax"), ("PB 1", "tax"), ("PPN 11%", "tax"), ("Tax", "tax"), ("Pajak Resto", "tax"),
    ("Service 5%", "service_charge"), ("SVC CHG", "service_charge"), ("S/C", "service_charge"),
    ("Discount 10%", "discount"), ("DISKON", "discount"), ("Potongan", "discount"),
    ("TOTAL", "total"), ("Grand Total", "total"), ("Jumlah", "total"), ("TOTAL TAGIHAN", "total"),
    ("CASH", "paid"), ("Tunai", "paid"), ("DEBIT BCA", "paid"), ("OVO", "paid"), ("QRIS", "paid"),
    ("Change", "change"), ("Kembali", "change"), ("KEMBALIAN", "change"),
    ("Total Item", "count"), ("Total Qty", "count"), ("Jumlah Item", "count"),
    ("Pembulatan", "rounding"), ("Rounding", "rounding"),
    ("Ongkir", "other"),
])
def test_classify(label, field):
    assert classify(label) == field


def lines(*pairs, **kw):
    return ReceiptLines(summary_lines=[{"label": a, "amount": b} for a, b in pairs], **kw)


def test_the_receipt_the_ai_got_wrong():
    # SUBTOTAL 15,000 / PB1 10% 1,500 / TOTAL 16,500 / CASH 20,000 / Change 3,500
    r = interpret(lines(("SUBTOTAL", 15000), ("PB1 10%", 1500), ("TOTAL", 16500), ("CASH", 20000), ("Change", 3500)))
    assert (r.subtotal, r.tax, r.total, r.paid, r.change) == (15000, 1500, 16500, 20000, 3500)


def test_the_last_total_wins_and_counts_are_ignored():
    r = interpret(lines(("Total Item", 3), ("TOTAL", 40000), ("Pembulatan", -100), ("GRAND TOTAL", 39900)))
    assert r.total == 39900


def test_discounts_add_up_as_a_positive_amount_and_split_payments_add_up():
    r = interpret(lines(("Disc 10%", -5000), ("Promo", -2000), ("OVO", 30000), ("CASH", 10000)))
    assert r.discount == 7000
    assert r.paid == 40000


def test_lines_without_an_amount_are_skipped_and_fields_without_lines_stay_empty():
    r = interpret(lines(("TOTAL", None), ("Thank you", None)))
    assert r.total is None and r.tax is None and r.paid is None


def test_items_and_header_fields_are_kept():
    r = interpret(lines(merchant="Toko A", date="2026-12-11", items=[{"name": "TEH", "total_price": 5000}]))
    assert r.merchant == "Toko A" and r.items[0].name == "TEH"
