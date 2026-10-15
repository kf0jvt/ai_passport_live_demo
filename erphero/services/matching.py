"""Line-level three-way match arithmetic (spec 2.2).

Pure Python so the agents' calculator tool does the sums and the model does the judgment.
There are no tolerances: any variance at all is reported as a positive delta.
"""
from erphero.repositories import invoices, purchase_orders


def compare_invoice_to_po_and_receipts(conn, invoice_id: int) -> list[dict]:
    """Per invoice line: ordered, received, invoiced, prices and the computed deltas.

    quantity_over_received > 0 means more was billed than received; quantity_over_ordered > 0
    means more was billed than ordered; price_delta_cents > 0 means billed above the PO price.
    A line with no PO line is reported with `po_line_id` None and no deltas.
    """
    inv = invoices.get_invoice(conn, invoice_id)
    if inv is None:
        raise ValueError(f"Invoice {invoice_id} not found")
    po_lines = {pl["id"]: pl for pl in purchase_orders.get_po_lines(conn, inv["purchase_order_id"])}
    result = []
    for line in invoices.get_invoice_lines(conn, invoice_id):
        po_line = po_lines.get(line["po_line_id"])
        row = {
            "line_number": line["line_number"],
            "description": line["description"],
            "po_line_id": line["po_line_id"],
            "quantity_invoiced": line["quantity"],
            "invoiced_unit_price_cents": line["unit_price_cents"],
        }
        if po_line is None:
            row["finding"] = "Invoice line does not correspond to any purchase order line."
        else:
            row.update(
                quantity_ordered=po_line["quantity_ordered"],
                quantity_received=po_line["quantity_received"],
                po_unit_price_cents=po_line["unit_price_cents"],
                quantity_over_ordered=max(0.0, line["quantity"] - po_line["quantity_ordered"]),
                quantity_over_received=max(0.0, line["quantity"] - po_line["quantity_received"]),
                price_delta_cents=line["unit_price_cents"] - po_line["unit_price_cents"],
            )
        result.append(row)
    return result
