"""
Excel export: one sheet with a row per receipt, one with a row per item.

Amounts are written as numbers (so SUM, filters and pivot tables work) with the
format "Rp #,##0"; Excel shows the thousands separator of the computer's
region, so an Indonesian Windows shows Rp 45.500. Receipts the maths check
flagged are highlighted, with the reason in the "Check" column.

Text on a receipt is written by whoever printed it, so it is never allowed to
become a formula: a line like "=HYPERLINK(...)" is stored as plain text.
"""

from dataclasses import dataclass, field
from datetime import date
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .checks import Issue
from .schema import Receipt

RUPIAH = '"Rp" #,##0'
DATE = "dd/mm/yyyy"
FLAGGED = PatternFill("solid", fgColor="FFF2CC")   # light yellow
HEADER = PatternFill("solid", fgColor="DDEBF7")    # light blue


@dataclass
class Entry:
    """One receipt as it goes into the spreadsheet."""
    source: str                     # file name of the photo or PDF
    receipt: Receipt
    issues: list[Issue] = field(default_factory=list)


RECEIPT_COLUMNS = [
    # header, width, number format, value
    ("No", 5, None, lambda n, e: n),
    ("File", 24, None, lambda n, e: e.source),
    ("Store / supplier", 28, None, lambda n, e: e.receipt.merchant),
    ("Date", 12, DATE, lambda n, e: _date(e.receipt.date)),
    ("Receipt no.", 16, None, lambda n, e: e.receipt.invoice_number),
    ("Items", 7, None, lambda n, e: len(e.receipt.items)),
    ("Subtotal", 14, RUPIAH, lambda n, e: e.receipt.subtotal),
    ("Discount", 13, RUPIAH, lambda n, e: e.receipt.discount),
    ("Service", 13, RUPIAH, lambda n, e: e.receipt.service_charge),
    ("Tax", 13, RUPIAH, lambda n, e: e.receipt.tax),
    ("Total", 15, RUPIAH, lambda n, e: e.receipt.total),
    ("Paid", 14, RUPIAH, lambda n, e: e.receipt.paid),
    ("Change", 13, RUPIAH, lambda n, e: e.receipt.change),
    ("Check", 50, None, lambda n, e: "; ".join(i.message for i in e.issues) or "OK"),
]

ITEM_COLUMNS = [
    ("Receipt no", 10, None),
    ("Store / supplier", 28, None),
    ("Date", 12, DATE),
    ("Item", 34, None),
    ("Qty", 7, "0.##"),
    ("Unit price", 14, RUPIAH),
    ("Line total", 15, RUPIAH),
]

SUMMED = {"Subtotal", "Discount", "Service", "Tax", "Total"}


def to_excel(entries: list[Entry], target: str | Path | BytesIO | None = None) -> bytes:
    """Write the workbook to target (a path or buffer) and return its bytes."""
    wb = Workbook()
    receipts = wb.active
    receipts.title = "Receipts"
    items = wb.create_sheet("Items")

    _header(receipts, [(h, w) for h, w, _, _ in RECEIPT_COLUMNS])
    for n, entry in enumerate(entries, start=1):
        row = n + 1
        for col, (_, _, fmt, get) in enumerate(RECEIPT_COLUMNS, start=1):
            cell = _put(receipts.cell(row, col), get(n, entry))
            if fmt:
                cell.number_format = fmt
            if entry.issues:
                cell.fill = FLAGGED

    if entries:   # totals under the amount columns
        last = len(entries) + 1
        total_row = last + 1
        receipts.cell(total_row, 2, "Total").font = Font(bold=True)
        for col, (name, _, _, _) in enumerate(RECEIPT_COLUMNS, start=1):
            if name in SUMMED:
                letter = get_column_letter(col)
                cell = receipts.cell(total_row, col, f"=SUM({letter}2:{letter}{last})")
                cell.number_format = RUPIAH
                cell.font = Font(bold=True)

    _header(items, [(h, w) for h, w, _ in ITEM_COLUMNS])
    row = 2
    for n, entry in enumerate(entries, start=1):
        r = entry.receipt
        for item in r.items:
            values = [n, r.merchant, _date(r.date), item.name, item.quantity, item.unit_price, item.total_price]
            for col, (value, (_, _, fmt)) in enumerate(zip(values, ITEM_COLUMNS, strict=True), start=1):
                cell = _put(items.cell(row, col), value)
                if fmt:
                    cell.number_format = fmt
            row += 1

    for sheet in (receipts, items):
        sheet.freeze_panes = "A2"
        if sheet.max_row > 1:
            sheet.auto_filter.ref = f"A1:{get_column_letter(sheet.max_column)}{max(sheet.max_row, 2)}"

    buffer = BytesIO()
    wb.save(buffer)
    data = buffer.getvalue()
    if isinstance(target, BytesIO):
        target.write(data)
    elif target is not None:
        Path(target).write_bytes(data)
    return data


def _put(cell: Cell, value) -> Cell:
    """Set a value; text is always text, never a formula (receipt text is untrusted)."""
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"
    return cell


def _header(sheet, columns):
    for col, (title, width) in enumerate(columns, start=1):
        cell = sheet.cell(1, col, title)
        cell.font = Font(bold=True)
        cell.fill = HEADER
        cell.alignment = Alignment(vertical="center")
        sheet.column_dimensions[get_column_letter(col)].width = width


def _date(text: str | None):
    """'2026-12-11' -> a real date (sortable in Excel); anything else stays as printed."""
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return text
