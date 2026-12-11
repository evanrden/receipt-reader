from receipt_reader.checks import check
from receipt_reader.schema import Item, Receipt


def receipt(**kw):
    base: dict = dict(items=[Item(name="Kopi Susu", quantity=2, unit_price=18000, total_price=36000),
                       Item(name="Roti Bakar", quantity=1, unit_price=14000, total_price=14000)],
                subtotal=50000, tax=5000, total=55000, paid=100000, change=45000)
    base.update(kw)
    return Receipt(**base)


def fields(issues):
    return [i.field for i in issues]


def test_a_receipt_that_adds_up_has_no_issues():
    assert check(receipt()) == []


def test_a_misread_line_total_is_caught():
    r = receipt(items=[Item(name="Kopi Susu", quantity=2, unit_price=18000, total_price=38000),
                       Item(name="Roti Bakar", quantity=1, unit_price=14000, total_price=14000)])
    issues = check(r)
    assert "item 1" in fields(issues)
    assert "Kopi Susu: 2 x Rp 18.000 = Rp 36.000, but the line says Rp 38.000" in issues[0].message


def test_items_that_dont_add_up_to_the_subtotal():
    assert fields(check(receipt(subtotal=60000, total=65000, change=35000))) == ["items"]


def test_a_total_that_doesnt_match_subtotal_and_tax():
    issues = check(receipt(total=58000, change=42000))
    assert fields(issues) == ["total"]
    assert "Rp 55.000, but the total says Rp 58.000" in issues[0].message


def test_discount_and_service_are_part_of_the_total():
    r = receipt(subtotal=50000, discount=10000, service_charge=2000, tax=4200, total=46200, change=53800)
    assert check(r) == []


def test_wrong_change_is_caught():
    assert fields(check(receipt(change=40000))) == ["change"]


def test_rounding_to_the_nearest_hundred_is_allowed():
    assert check(receipt(total=55100, change=44900)) == []
    assert fields(check(receipt(total=55200, change=44800))) == ["total"]


def test_without_a_subtotal_the_items_are_compared_with_the_total_minus_tax():
    r = receipt(subtotal=None)
    assert check(r) == []
    assert fields(check(receipt(subtotal=None, total=70000, change=30000))) == ["items"]


def test_missing_total_and_missing_items_are_reported():
    r = Receipt(items=[], total=None)
    assert fields(check(r)) == ["total", "items"]


def test_an_item_without_any_price_is_flagged_and_not_summed():
    r = receipt(items=[Item(name="Kopi Susu", quantity=2), Item(name="Roti Bakar", total_price=14000)])
    issues = check(r)
    assert fields(issues) == ["item 1"]
    assert issues[0].message == "Kopi Susu: no price found"


def test_a_line_without_total_uses_quantity_times_unit_price():
    r = receipt(items=[Item(name="Kopi Susu", quantity=2, unit_price=18000),
                       Item(name="Roti Bakar", unit_price=14000)])
    assert check(r) == []


def test_optional_fields_dont_trigger_checks():
    assert check(Receipt(items=[Item(name="Teh", total_price=8000)], total=8000)) == []


def test_prices_that_include_tax():
    # S-Ovaltine 20.000 / Subtotal 18.181 / PB1 1.818 / Total 20.000
    r = Receipt(items=[Item(name="S-Ovaltine", quantity=1, unit_price=20000, total_price=20000)],
                subtotal=18181, tax=1818, total=20000, paid=100000, change=80000)
    assert check(r) == []


def test_an_item_discount_printed_above_the_subtotal():
    # TALAM UNGU 3 x 6.500 = 19.500 / DISC ITEM -7.800 / SUBTOTAL 11.700 / TOTAL 11.700
    r = Receipt(items=[Item(name="TALAM UNGU", quantity=3, unit_price=6500, total_price=19500)],
                discount=7800, subtotal=11700, total=11700, paid=20000, change=8300)
    assert check(r) == []
