"""Printed facts only; no matching, statutory or payment determinations."""

HEADER_COLUMNS = {
    "invoice_number": "invoice_number", "invoice_date": "invoice_date",
    "currency": "currency", "subtotal": "subtotal", "tax": "tax", "total": "total",
    "vendor_name": "supplier_printed_name", "supplier_gstin": "supplier_printed_gstin",
    "buyer_name": "buyer_printed_name", "buyer_gstin": "buyer_printed_gstin",
    "document_type": "printed_document_type", "po_reference": "po_reference",
    "discount": "discount_amount", "freight": "freight_amount",
    "other_charges": "other_charges_amount", "taxable_value": "taxable_amount",
    "cgst": "cgst_amount", "sgst": "sgst_amount", "igst": "igst_amount",
    "cess": "cess_amount", "rounding": "rounding_amount",
    "payment_terms": "payment_terms", "due_date": "due_date",
    "hsn_sac": "printed_hsn_sac", "irn": "printed_irn", "place_of_supply": "place_of_supply",
}
LINE_COLUMNS = {
    "description": "description", "item_reference": "item_reference", "hsn_sac": "hsn_sac",
    "quantity": "quantity", "unit": "unit", "unit_price": "unit_price",
    "discount": "discount_amount", "taxable_value": "taxable_amount", "tax": "tax_amount",
    "total": "line_total", "tax_rate": "tax_rate", "po_reference": "po_reference",
}
PRINTED_HEADER_COLUMNS = tuple(column for name, column in HEADER_COLUMNS.items()
                               if name not in {"invoice_number", "invoice_date", "currency", "subtotal", "tax", "total"})
MONEY_FIELDS = frozenset({"subtotal", "tax", "total", "discount", "freight", "other_charges",
                          "taxable_value", "cgst", "sgst", "igst", "cess", "rounding"})
SIX_DECIMAL_FIELDS = frozenset({"quantity", "unit_price", "tax_rate"})
HEADER_LIMITS = {name: (128 if name in {"invoice_number", "supplier_gstin", "buyer_gstin"}
                       else 3 if name == "currency" else 400) for name in HEADER_COLUMNS}
LINE_LIMITS = {"description": 2000, "item_reference": 255, "hsn_sac": 32, "unit": 64, "po_reference": 400}
