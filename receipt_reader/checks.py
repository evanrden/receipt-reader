"""
The maths check: the AI reads, the code verifies.

A vision model can misread one digit and still sound sure of itself, so every
reading is checked against the arithmetic printed on the receipt itself:

    each item:   quantity x unit price = line total
    items:       sum of line totals    = subtotal (or total, if there is no subtotal); also
                 accepted: prices that include tax (items = total) and item discounts
                 printed above the subtotal (items - discount = subtotal)
    totals:      subtotal - discount + service + tax = total (or without the discount,
                 when it was already taken off above the subtotal)
    payment:     paid - total = change

A receipt that fails any of these is marked "check" for a person to look at.
Small differences up to ROUNDING are allowed, because Indonesian receipts often
round the total to the nearest 100 Rupiah ("Pembulatan").
"""

from dataclasses import dataclass

from .schema import Receipt

ROUNDING = 100   # Rupiah


@dataclass(frozen=True)
class Issue:
    field: str      # what to look at: "total", "items", "item 3", "change", ...
    message: str    # plain English, shown in the review table


def check(receipt: Receipt) -> list[Issue]:
    """Every arithmetic problem in a reading; an empty list means it adds up."""
    issues: list[Issue] = []

    if receipt.total is None:
        issues.append(Issue("total", "No total found"))
    if not receipt.items:
        issues.append(Issue("items", "No items found"))

    for n, item in enumerate(receipt.items, start=1):
        if item.unit_price is None and item.total_price is None:
            issues.append(Issue(f"item {n}", f"{item.name}: no price found"))
        if item.quantity and item.unit_price is not None and item.total_price is not None:
            expected = round(item.quantity * item.unit_price)
            if abs(expected - item.total_price) > ROUNDING:
                issues.append(Issue(
                    f"item {n}",
                    f"{item.name}: {_qty(item.quantity)} x {_rp(item.unit_price)} = {_rp(expected)}, "
                    f"but the line says {_rp(item.total_price)}",
                ))

    lines = [_line_total(i) for i in receipt.items]
    known = [v for v in lines if v is not None]
    if lines and len(known) == len(lines):
        items_sum = sum(known)
        disc, extras = receipt.discount or 0, (receipt.tax or 0) + (receipt.service_charge or 0)
        if receipt.subtotal is not None:
            name, target = "subtotal", receipt.subtotal
            accepted = {target, target + disc}
        elif receipt.total is not None:
            name, target = "total", receipt.total - extras + disc
            accepted = {target, receipt.total - extras}
        else:
            name, target, accepted = "", None, set()
        if receipt.total is not None:
            accepted |= {receipt.total, receipt.total + disc}     # prices that already include tax
        if target is not None and not any(abs(items_sum - a) <= ROUNDING for a in accepted):
            issues.append(Issue("items", f"Items add up to {_rp(items_sum)}, but the {name} implies {_rp(target)}"))

    if receipt.subtotal is not None and receipt.total is not None:
        extras = (receipt.service_charge or 0) + (receipt.tax or 0)
        expected = receipt.subtotal - (receipt.discount or 0) + extras
        undiscounted = receipt.subtotal + extras
        if abs(expected - receipt.total) > ROUNDING and abs(undiscounted - receipt.total) > ROUNDING:
            issues.append(Issue(
                "total",
                f"Subtotal - discount + service + tax = {_rp(expected)}, but the total says {_rp(receipt.total)}",
            ))

    if receipt.paid is not None and receipt.total is not None and receipt.change is not None:
        expected = receipt.paid - receipt.total
        if abs(expected - receipt.change) > ROUNDING:
            issues.append(Issue(
                "change",
                f"Paid {_rp(receipt.paid)} - total {_rp(receipt.total)} = {_rp(expected)}, "
                f"but the change says {_rp(receipt.change)}",
            ))

    return issues


def _line_total(item) -> int | None:
    if item.total_price is not None:
        return item.total_price
    if item.unit_price is not None:
        return round((item.quantity or 1) * item.unit_price)
    return None


def _rp(value: int) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}Rp {abs(value):,}".replace(",", ".")


def _qty(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)
