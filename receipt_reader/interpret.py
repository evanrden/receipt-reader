"""
Turn the summary lines the AI copied off a receipt ("PB1 10%  1,500") into
named fields (tax = 1500).

The AI is good at reading text and bad at knowing that PB1 is a tax or that
"Kembali" is change: asked to fill tax/total/paid directly, it left tax empty
and put the total under "paid" on a quarter of the test receipts. So the model
only transcribes label + amount, and these rules decide what a label means.
"""

import re

from .schema import Item, Receipt, ReceiptLines

# Checked in this order; the first rule that matches wins.
# "SUBTOTAL" must be tested before "TOTAL", counts ("Total Item") before totals.
# Labels added after reading the mistakes on CORD validation receipts: P.Rest/P.Resto
# (restaurant tax), Servi Charge, Discounts, Tendered, DISC ITEM, Tax Included.
# Second round, scored on fresh receipts from CORD's training set: TL/Totals/DU,
# category totals ("Ttl Minuman"), and anything in brackets ("TOTAL (2 item)").
# Third round (subtotal): NET SALES / DPP / HARGA JUAL / SUB. TOTAL, a "TOTAL" printed before
# the tax and a "GRAND TOTAL", and "ITEMS: 1 ... 41,000" where the amount is the subtotal.
RULES: list[tuple[str, re.Pattern]] = [
    # tax already inside the prices ("Total Tax Included", "PPN termasuk"): not added on top
    ("included_tax", re.compile(r"\b(incl|included|including|inclusive|termasuk)\b")),
    ("subtotal", re.compile(
        r"sub\W*total|\bsubttl\b|\bsub\s*ttl\b|\bnet\w*\s+(sales|amt|amount|total)\b|\bdpp\b|\bharga\s+jual\b")),
    # before "count": "DISC ITEM" is a discount, not a number of items
    ("discount", re.compile(r"\b(disc\w*|diskon|potongan|promo|hemat|voucher)\b")),
    ("count", re.compile(r"\b(item|items|qty|quantity|pcs|jumlah item|jml item|menu)\b")),
    # a total per category, printed next to the real total: "Ttl Makanan", "Total Food"
    ("category", re.compile(r"\b(total|ttl|tl)\s+(makanan|minuman|food|foods|beverages?|drinks?|bev)\b")),
    ("change", re.compile(r"\b(change|kembali|kembalian|kembalian tunai)\b")),
    ("rounding", re.compile(r"\b(round|rounding|pembulatan)\b")),
    ("tax", re.compile(r"\b(tax|pajak|ppn|pb\s*1|pbi|vat|pph)\b|\b[pf]\.\s*rest\w*")),   # F.Rest: P.Rest misread
    ("service_charge", re.compile(r"\b(service|svc|srv|s/c|sc|servi|servis|layanan)\b")),
    # "Total Bayar" is the amount to pay, not the payment
    ("total", re.compile(r"\btotal\s+(bayar|pembayaran|tagihan)\b")),
    ("paid", re.compile(
        r"\b(cash|tunai|debit|debet|credit|kredit|card|kartu|bayar|dibayar|payment|pembayaran|edc|qris|"
        r"ovo|gopay|go-pay|dana|shopeepay|linkaja|e-?money|flazz|bca|mandiri|bni|bri|visa|master|mastercard|"
        r"gift\w*|gv|tender\w*)\b")),
    ("total", re.compile(r"\b(totals?|ttl|tl|grand total|jumlah|amount|tagihan|netto|due|du)\b")),
]



def classify(label: str) -> str:
    """'PB1 10%' -> 'tax', 'Kembali' -> 'change', 'Ongkir' -> 'other'."""
    text = re.sub(r"\(.*?\)", " ", str(label).lower())     # "TOTAL (2 item)": the bracket is a note
    text = " ".join(text.split())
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
    subtotal, tax, service = first("subtotal"), first("tax"), first("service_charge")
    # "TOTAL" then "GRAND TOTAL", or a total before and after rounding: the last one is what's paid
    total = last("total")
    if subtotal is None:
        subtotal = _unlabelled_subtotal(found, total, tax, service)
    if total is None and subtotal is not None and tax is None and service is None and not discount:
        total = subtotal          # small shops print only "Sub Total": nothing is added, so that is the total
    change = first("change")
    return Receipt(
        merchant=lines.merchant,
        date=lines.date,
        invoice_number=lines.invoice_number,
        items=[_with_line_total(i) for i in lines.items],
        subtotal=subtotal,
        discount=abs(sum(discount)) if discount else None,
        service_charge=service,
        tax=tax,
        total=total,
        paid=sum(found["paid"]) if "paid" in found else None,   # split payments add up
        change=abs(change) if change is not None else None,     # some printers show it as -4,500
        summary_lines=lines.summary_lines,
    )


# "2 TEH MANIS", "2x KOPI", "1Prs Sop Sui Jiao": a count the model left at the front of the name.
# A number followed by another digit or % ("50% CHICKEN", "1 x 20,000") is not a count.
QTY_IN_NAME = re.compile(r"^\s*(\d{1,3})\s*(?:x|pcs|prs|porsi)?\s+(?=[^\d\s%])(?!x\s*\d)", re.IGNORECASE)


def _unlabelled_subtotal(found: dict[str, list[int]], total, tax, service) -> int | None:
    """A subtotal printed without the word "subtotal".

    - "TOTAL 43,636 / TAX 4,364 / GRAND TOTAL 48,000": an earlier total that tax or service
      is added to is the subtotal.
    - "ITEMS: 1  41,000": the amount on an item-count line is the sum of the items
      (a count is never in the thousands of Rupiah).
    """
    totals = found.get("total", [])
    if len(totals) >= 2 and (tax or service) and totals[0] < totals[-1]:
        return totals[0]
    big_counts = [a for a in found.get("count", []) if a >= 1000]
    return big_counts[0] if big_counts else None


def _with_line_total(item: Item) -> Item:
    """Tidy one item: take a count out of the name, and fill the line total from quantity x unit price."""
    update = {}
    m = QTY_IN_NAME.match(item.name)
    if m and item.quantity is None:
        update.update(quantity=float(m.group(1)), name=item.name[m.end():].strip())
    quantity = update.get("quantity", item.quantity)
    if item.total_price is None and item.unit_price is not None:
        # The model often puts a one-off price under unit price only
        update["total_price"] = round((quantity or 1) * item.unit_price)
    return item.model_copy(update=update) if update else item
