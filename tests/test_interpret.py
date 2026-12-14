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
    ("GIFT50", "paid"),
    ("Change", "change"), ("Kembali", "change"), ("KEMBALIAN", "change"),
    ("Total Item", "count"), ("Total Qty", "count"), ("Jumlah Item", "count"),
    ("Pembulatan", "rounding"), ("Rounding", "rounding"),
    ("Ongkir", "other"),
    ("P.Rest 10%", "tax"), ("P.Resto 10%", "tax"), ("Servi Charge 5%", "service_charge"),
    ("Discounts", "discount"), ("DISC ITEM", "discount"), ("Tendered", "paid"),
    ("Total Tax Included:", "included_tax"), ("PPN termasuk", "included_tax"),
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


def test_a_receipt_with_only_a_subtotal_line_has_that_as_its_total():
    assert interpret(lines(("Sub Total", 30000), ("Tunai", 50000), ("Kembalian", 20000))).total == 30000


def test_a_subtotal_is_not_the_total_when_tax_is_added():
    assert interpret(lines(("Sub Total", 30000), ("PPN", 3300))).total is None


def test_change_printed_as_negative_is_positive():
    assert interpret(lines(("TOTAL", 45500), ("CASH", 50000), ("CHANGE", -4500))).change == 4500


def test_a_line_with_only_a_unit_price_gets_its_line_total():
    r = interpret(lines(items=[{"name": "SAYUR", "quantity": 2, "unit_price": 4000},
                               {"name": "TEH", "unit_price": 5000},
                               {"name": "KOPI", "quantity": 2, "unit_price": 9000, "total_price": 18000}]))
    assert [i.total_price for i in r.items] == [8000, 5000, 18000]


@pytest.mark.parametrize("name, quantity, rest", [
    ("2 KOL GORENG", 2, "KOL GORENG"), ("2x Kopi Susu", 2, "Kopi Susu"), ("1Prs Sop Sui Jiao", 1, "Sop Sui Jiao"),
    ("12 PCS Donat", 12, "Donat"),
    ("50% CHICKEN ROYAL", None, "50% CHICKEN ROYAL"), ("1 x 20,000", None, "1 x 20,000"),
    ("KENTHIR 2", None, "KENTHIR 2"), ("7UP", None, "7UP"),
])
def test_a_count_at_the_front_of_the_name_becomes_the_quantity(name, quantity, rest):
    item = interpret(lines(items=[{"name": name, "total_price": 6000}])).items[0]
    assert (item.quantity, item.name) == (quantity, rest)


def test_a_quantity_the_model_already_gave_is_kept():
    item = interpret(lines(items=[{"name": "2 TEH", "quantity": 3, "total_price": 9000}])).items[0]
    assert (item.quantity, item.name) == (3, "2 TEH")


@pytest.mark.parametrize("label, field", [
    ("TL", "total"), ("Totals", "total"), ("DU", "total"), ("TOTAL (2 item)", "total"),
    ("TOTAL (Qty 2.00 60.000)", "total"), ("Total Item", "count"), ("Total Kembalian", "change"),
    ("Ttl Makanan", "category"), ("Ttl Minuman", "category"), ("Total Food", "category"),
    ("Discount (0 %)", "discount"),
])
def test_second_round_labels(label, field):
    assert classify(label) == field


def test_a_category_total_after_the_real_total_is_not_the_total():
    r = interpret(lines(("Subtotal", 179500), ("Pajak Rest. 10%", 17950), ("Total", 197450),
                        ("Ttl Makanan", 159500), ("Ttl Minuman", 20000)))
    assert r.total == 197450


@pytest.mark.parametrize("label", ["NET SALES", "NETI AMT", "Net Total:", "DPP", "HARGA JUAL", "SUB. TOTAL"])
def test_subtotals_printed_under_other_names(label):
    assert classify(label) == "subtotal"


def test_f_rest_is_a_misread_p_rest_and_total_bayar_is_the_total():
    assert classify("F.Rest 10%") == "tax"
    assert classify("Total Bayar") == "total"
    assert classify("Bayar") == "paid"


def test_a_total_before_tax_and_a_grand_total_is_the_subtotal():
    r = interpret(lines(("TOTAL", 43636), ("TAX 10.00%", 4364), ("GRAND TOTAL", 48000), ("TUNAI", 50000)))
    assert (r.subtotal, r.tax, r.total) == (43636, 4364, 48000)


def test_two_totals_without_tax_are_not_a_subtotal():
    r = interpret(lines(("Total", 41000), ("Total", 41000)))
    assert r.subtotal is None and r.total == 41000


def test_the_amount_on_an_item_count_line_is_the_subtotal():
    assert interpret(lines(("ITEMS", 41000), ("Total", 41000))).subtotal == 41000
    assert interpret(lines(("ITEMS", 1), ("Total", 41000))).subtotal is None
