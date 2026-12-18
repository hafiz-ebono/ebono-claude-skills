from datetime import date, datetime
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font

from export import tax_rate
from rules import _r2

RESULT_COLS = [
    "Site ID", "Partner", "Vendor Category", "Origin", "Reference", "Invoice/Bill Date",
    "Invoice PDF URL", "Untaxed Amount Signed", "Tax", "Total",
]
HEAD = ["Origin", "Reference", "Invoice/Bill Date", "Invoice PDF URL"]
DATE_FMT = "DD-MM-YYYY"
_FORMULA = ("=", "+", "-", "@")
DISC_HEADERS = HEAD + [
    "Invoice lines/Product", "Invoice lines/Quantity", "Vendor Invoice Quantity",
    "Quantity Difference", "Invoice lines/Unit Price", "Vendor Invoice Unit Price",
    "Unit Price Difference", "Invoice lines/Taxes", "Vendor Invoice Taxes", "Taxes Difference",
    "Invoice lines/CGST", "Invoice lines/SGST", "Invoice lines/Subtotal",
    "Vendor Invoice Subtotal", "Subtotal Difference", "Invoice lines/Total",
    "Vendor Invoice Total", "Total Difference",
]


def _round(v, nd):
    return None if v is None else round(v, nd)


def _unit(v):
    return None if v is None else _r2(v)


def _diff(inv, bill, nd):
    return None if inv is None or bill is None else round(inv - bill, nd)


def _g(x: float) -> str:
    return f"{x:g}"


def _taxes_diff(inv, bill):
    if inv is None or bill is None:
        return None
    ri, rb = tax_rate(inv), tax_rate(bill)
    return f"{_g(ri)}% vs {_g(rb)}%" if abs(ri - rb) > 0.01 else None


def _put(ws, row, values):
    for c, v in enumerate(values, start=1):
        cell = ws.cell(row, c, v)
        if isinstance(v, str) and v.startswith(_FORMULA):
            cell.data_type = "s"
        if isinstance(v, (datetime, date)):
            cell.number_format = DATE_FMT


def _finish(ws):
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions


def write_output(input_path: Path, bills: list[dict], results: list[dict], out_path: Path,
                 subject: str | None = None) -> None:
    src = openpyxl.load_workbook(input_path).active
    col = {str(c.value).strip(): c.column for c in src[1] if c.value is not None}

    wb = openpyxl.Workbook()
    wb.properties.subject = subject
    inp = wb.active
    inp.title = "Input"
    for row in src.iter_rows():
        for c in row:
            n = inp.cell(c.row, c.column, c.value)
            if c.data_type == "s":
                n.data_type = "s"
            n.number_format = c.number_format
    for letter, dim in src.column_dimensions.items():
        if dim.width:
            inp.column_dimensions[letter].width = dim.width
    inp.freeze_panes = "A2"

    def original(bill, names):
        return [src.cell(bill["row"], col[n]).value for n in names]

    res = wb.create_sheet("Results")
    _put(res, 1, [*RESULT_COLS, "Result", "Remarks"])
    disc = wb.create_sheet("line items discrepencies")
    _put(disc, 1, DISC_HEADERS)

    for bill, r in zip(bills, results):
        _put(res, res.max_row + 1, [*original(bill, RESULT_COLS), r["result"], "; ".join(r["remarks"])])
        res.cell(res.max_row, 12).alignment = Alignment(wrap_text=True, vertical="top")
        head = original(bill, HEAD)
        for l in r["line_rows"]:
            _put(disc, disc.max_row + 1, [
                *head, l["product"],
                l["bill_qty"], l["inv_qty"], _diff(l["inv_qty"], l["bill_qty"], 4),
                _unit(l["bill_unit"]), _unit(l["inv_unit"]),
                _diff(_unit(l["inv_unit"]), _unit(l["bill_unit"]), 2),
                l["bill_taxes"], l["inv_taxes"], _taxes_diff(l["inv_taxes"], l["bill_taxes"]),
                _round(l["cgst"], 2), _round(l["sgst"], 2),
                _round(l["bill_subtotal"], 2), _round(l["inv_subtotal"], 2),
                _diff(l["inv_subtotal"], l["bill_subtotal"], 2),
                _round(l["bill_total"], 2), _round(l["inv_total"], 2),
                _diff(l["inv_total"], l["bill_total"], 2),
            ])
    _finish(res)
    _finish(disc)
    wb.save(out_path)
