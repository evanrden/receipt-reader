"""What the AI must return for one receipt or invoice.

Amounts are whole Rupiah (integers). The model reads "45,500" or "Rp 45.500"
and returns 45500, so nothing downstream has to guess at separators.
"""

from pydantic import BaseModel, Field


class Item(BaseModel):
    name: str = Field(description="Item name exactly as printed")
    quantity: float | None = Field(None, description="Quantity, e.g. 1 or 2.5; null if not printed")
    unit_price: int | None = Field(None, description="Price per unit in Rupiah, if printed")
    total_price: int | None = Field(None, description="Line total in Rupiah (quantity x unit price)")


class SummaryLine(BaseModel):
    label: str = Field(description="The line's label exactly as printed, e.g. 'PB1 10%', 'TOTAL', 'CASH', 'Kembali'")
    amount: int | None = Field(None, description="The amount on that line in Rupiah")


class ReceiptLines(BaseModel):
    """What the AI fills in: it copies, it doesn't interpret (see interpret.py)."""
    merchant: str | None = Field(None, description="Store or supplier name")
    date: str | None = Field(None, description="Transaction date as YYYY-MM-DD, if printed")
    invoice_number: str | None = Field(None, description="Receipt, bill or invoice number, if printed")
    items: list[Item] = Field(default_factory=list, description="Purchased items, in printed order")
    summary_lines: list[SummaryLine] = Field(
        default_factory=list,
        description="Every line with an amount below the items, top to bottom: subtotal, discounts, "
                    "service, tax, total, payment, change, and any others",
    )


class Receipt(BaseModel):
    """The finished reading, with named totals."""
    merchant: str | None = Field(None, description="Store or supplier name")
    date: str | None = Field(None, description="Transaction date as YYYY-MM-DD, if printed")
    invoice_number: str | None = Field(None, description="Receipt, bill or invoice number, if printed")
    items: list[Item] = Field(default_factory=list, description="Purchased items, in printed order")
    subtotal: int | None = Field(None, description="Subtotal before tax/service, in Rupiah")
    discount: int | None = Field(None, description="Total discount as a positive number, in Rupiah")
    service_charge: int | None = Field(None, description="Service charge, in Rupiah")
    tax: int | None = Field(None, description="Tax (PPN/PB1), in Rupiah")
    total: int | None = Field(None, description="Grand total to pay, in Rupiah")
    paid: int | None = Field(None, description="Amount paid (cash or card), in Rupiah")
    change: int | None = Field(None, description="Change given back, in Rupiah")
    summary_lines: list[SummaryLine] = Field(default_factory=list, description="As printed, for checking")


def json_schema() -> dict:
    """JSON schema handed to the model as its required output format."""
    return ReceiptLines.model_json_schema()
