"""
Turn the summary lines the AI copied off a receipt ("PB1 10%  1,500") into
named fields (tax = 1500).

The AI is good at reading text and bad at knowing that PB1 is a tax or that
"Kembali" is change: asked to fill tax/total/paid directly, it left tax empty
and put the total under "paid" on a quarter of the test receipts. So the model
only transcribes label + amount, and these rules decide what a label means.
"""

import re

from .schema import Receipt, ReceiptLines

# Checked in this order; the first rule that matches wins.
# "SUBTOTAL" must be tested before "TOTAL", counts ("Total Item") before totals.
RULES: list[tuple[str, re.Pattern]] = [
    ("count", re.compile(r"\b(item|items|qty|quantity|pcs|jumlah item|jml item|menu)\b")),
    ("subtotal", re.compile(r"sub\s*-?\s*total|\bsubttl\b|\bsub\s*ttl\b")),
    ("change", re.compile(r"\b(change|kembali|kembalian|kembalian tunai)\b")),
    ("rounding", re.compile(r"\b(round|rounding|pembulatan)\b")),
    ("tax", re.compile(r"\b(tax|pajak|ppn|pb\s*1|pbi|vat|pph)\b")),
    ("service_charge", re.compile(r"\b(service|svc|srv|s/c|sc|servis|layanan)\b")),
    ("discount", re.compile(r"\b(disc|discount|diskon|potongan|promo|hemat|voucher)\b")),
    ("paid", re.compile(
        r"\b(cash|tunai|debit|debet|credit|kredit|card|kartu|bayar|dibayar|payment|pembayaran|edc|qris|"
        r"ovo|gopay|go-pay|dana|shopeepay|linkaja|e-?money|flazz|bca|mandiri|bni|bri|visa|master|mastercard)\b")),
    ("total", re.compile(r"\b(total|ttl|grand total|jumlah|amount|tagihan|netto|due)\b")),
]


def classify(label: str) -> str:
    """'PB1 10%' -> 'tax', 'Kembali' -> 'change', 'Ongkir' -> 'other'."""
    text = " ".join(str(label).lower().split())
    for field, pattern in RULES:
        if pattern.search(text):
            return field
    return "other"


def interpret(lines: ReceiptLines) -> Receipt:
    """The model's transcription -> a Receipt with named totals."""
    found: dict[str, list[int]] = {}
    for line in lines.summary_lines:
        if line.amount is None:
            continue
        found.setdefault(classify(line.label), []).append(line.amount)

    def first(field):
        return found.get(field, [None])[0]

    def last(field):
        return found.get(field, [None])[-1]

    discount = found.get("discount")
    return Receipt(
        merchant=lines.merchant,
        date=lines.date,
        invoice_number=lines.invoice_number,
        items=lines.items,
        subtotal=first("subtotal"),
        discount=abs(sum(discount)) if discount else None,
        service_charge=first("service_charge"),
        tax=first("tax"),
        # "TOTAL" then "GRAND TOTAL", or a total before and after rounding: the last one is what's paid
        total=last("total"),
        paid=sum(found["paid"]) if "paid" in found else None,   # split payments add up
        change=first("change"),
        summary_lines=lines.summary_lines,
    )
