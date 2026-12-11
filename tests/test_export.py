from datetime import datetime
from io import BytesIO

from openpyxl import load_workbook

from receipt_reader.checks import check
from receipt_reader.export import RUPIAH, Entry, to_excel
from receipt_reader.schema import Item, Receipt


def coffee_shop():
    r = Receipt(merchant="Kopi Kenangan", date="2026-12-11", invoice_number="INV-001",
                items=[Item(name="Kopi Susu", quantity=2, unit_price=18000, total_price=36000),
                       Item(name="Roti Bakar", quantity=1, unit_price=14000, total_price=14000)],
                subtotal=50000, tax=5000, total=55000, paid=100000, change=45000)
    return Entry("struk1.jpg", r, check(r))


def wrong_total():
    r = Receipt(merchant="Toko Budi", date="11/12/2026",
                items=[Item(name="Gula 1kg", total_price=18000)], total=19000)
    return Entry("struk2.jpg", r, check(r))


def sheets(entries):
    wb = load_workbook(BytesIO(to_excel(entries)))
    return wb["Receipts"], wb["Items"]


def rows(sheet):
    return [[c.value for c in row] for row in sheet.iter_rows()]


def test_one_row_per_receipt_with_amounts_as_numbers():
    receipts, _ = sheets([coffee_shop()])
    header, first = rows(receipts)[0], rows(receipts)[1]
    row = dict(zip(header, first, strict=True))
    assert row["Store / supplier"] == "Kopi Kenangan"
    assert row["Date"] == datetime(2026, 12, 11)          # a real date, sortable
    assert row["Total"] == 55000 and row["Tax"] == 5000   # numbers, so SUM works
    assert row["Check"] == "OK"
    total_col = header.index("Total") + 1
    assert receipts.cell(2, total_col).number_format == RUPIAH


def test_one_row_per_item_linked_to_its_receipt():
    _, items = sheets([coffee_shop(), wrong_total()])
    assert rows(items)[1:] == [
        [1, "Kopi Kenangan", datetime(2026, 12, 11), "Kopi Susu", 2, 18000, 36000],
        [1, "Kopi Kenangan", datetime(2026, 12, 11), "Roti Bakar", 1, 14000, 14000],
        [2, "Toko Budi", "11/12/2026", "Gula 1kg", None, None, 18000],   # a date it can't read stays as printed
    ]


def test_flagged_receipts_are_highlighted_with_the_reason():
    receipts, _ = sheets([coffee_shop(), wrong_total()])
    header = rows(receipts)[0]
    check_col = header.index("Check") + 1
    assert receipts.cell(3, check_col).value.startswith("Items add up to Rp 18.000")
    assert receipts.cell(3, 1).fill.fgColor.rgb.endswith("FFF2CC")
    assert receipts.cell(2, 1).fill.fgColor.rgb in (None, "00000000")


def test_a_total_row_sums_the_amounts():
    receipts, _ = sheets([coffee_shop(), wrong_total()])
    header = rows(receipts)[0]
    col = header.index("Total") + 1
    assert receipts.cell(4, 2).value == "Total"
    assert receipts.cell(4, col).value == f"=SUM({'K'}2:{'K'}3)"


def test_receipt_text_never_becomes_a_formula():
    r = Receipt(merchant='=HYPERLINK("http://evil.example","Click")',
                items=[Item(name="=1+1", total_price=5000), Item(name="+62 812", total_price=0)], total=5000)
    receipts, items = sheets([Entry("x.jpg", r, [])])
    assert receipts.cell(2, 3).data_type == "s"
    assert receipts.cell(2, 3).value == '=HYPERLINK("http://evil.example","Click")'
    assert items.cell(2, 4).data_type == "s" and items.cell(3, 4).data_type == "s"


def test_an_empty_export_still_opens():
    receipts, items = sheets([])
    assert rows(receipts) == [[h for h in rows(receipts)[0]]]
    assert items.max_row == 1


def test_writes_to_a_file(tmp_path):
    path = tmp_path / "receipts.xlsx"
    to_excel([coffee_shop()], path)
    assert load_workbook(path)["Receipts"].cell(2, 3).value == "Kopi Kenangan"
