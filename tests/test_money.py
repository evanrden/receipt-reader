import pytest

from receipt_reader.money import format_rupiah, parse_amount, parse_quantity


@pytest.mark.parametrize("text, expected", [
    ("45,500", 45500),
    ("23.000", 23000),
    ("Rp 36.000", 36000),
    ("Rp 20,446", 20446),
    ("7 700", 7700),
    ("123,000", 123000),
    ("1,234,567", 1234567),
    ("1.234.567", 1234567),
    ("45,500.00", 45500),
    ("45.500,00", 45500),
    ("0.00", 0),
    ("0", 0),
    ("@28,000", 28000),
    ("@ 12.000", 12000),
    ("-9,545", -9545),
    ("-60.000", -60000),
    ("(2,000)", -2000),
    ("(0)", 0),
    ("6500", 6500),
    ("Discount(0%)", 0),
    ("Rp. 35.000", 35000),
    ("Rp.118.000", 118000),
    ("Rp. 0", 0),
    ("Rp 5272.73", 5273),
    ("48982.68", 48983),
    ("1.5", 2),
    ("-", None),
    ("", None),
    ("abc", None),
    (None, None),
    (45500, 45500),
])
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("1", 1.0), ("1X", 1.0), ("1.00", 1.0), ("2 x", 2.0), (".5", 0.5), ("1,5", 1.5),
    ("", None), (None, None), (3, 3.0),
])
def test_parse_quantity(text, expected):
    assert parse_quantity(text) == expected


def test_format_rupiah():
    assert format_rupiah(45500) == "Rp 45.500"
    assert format_rupiah(1234567) == "Rp 1.234.567"
    assert format_rupiah(-2000) == "-Rp 2.000"
    assert format_rupiah(0) == "Rp 0"
    assert format_rupiah(None) == ""
