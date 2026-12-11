import re
from datetime import date, datetime
from pathlib import Path

import openpyxl

HEADER_COLS = {
    "site_id": "Site ID", "partner": "Partner", "vendor_category": "Vendor Category",
    "origin": "Origin", "reference": "Reference", "bill_date": "Invoice/Bill Date",
    "pdf_url": "Invoice PDF URL", "untaxed": "Untaxed Amount Signed", "tax": "Tax",
    "total": "Total",
}
LINE_COLS = {
    "product": "Invoice lines/Product", "qty": "Invoice lines/Quantity",
    "unit_price": "Invoice lines/Unit Price", "taxes": "Invoice lines/Taxes",
    "cgst": "Invoice lines/CGST", "sgst": "Invoice lines/SGST",
    "subtotal": "Invoice lines/Subtotal", "total": "Invoice lines/Total",
}
_RATE = re.compile(r"(\d+(?:\.\d+)?)%")


def list_inputs(input_dir: Path) -> list[Path]:
    return sorted(
        p for p in Path(input_dir).glob("*")
        if p.suffix.lower() == ".xlsx" and not p.name.startswith(("~$", "."))
    )


def tax_rate(taxes) -> float:
    m = _RATE.search(taxes or "")
    return float(m.group(1)) if m else 0.0


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _num(v) -> float:
    return 0.0 if _blank(v) else float(v)


def _opt(v):
    return None if _blank(v) else float(v)


def _iso(v) -> str:
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    return "" if v is None else str(v)


def parse_export(path: Path) -> list[dict]:
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = wb.active.iter_rows(values_only=True)
        first = next(rows, None)
        if first is None:
            raise ValueError(f"{Path(path).name}: no header row")
        names = [str(h).strip() if h is not None else "" for h in first]
        col = {n: i for i, n in enumerate(names)}
        missing = [n for n in [*HEADER_COLS.values(), *LINE_COLS.values()] if n not in col]
        if missing:
            raise ValueError(f"{Path(path).name}: missing columns {missing}")

        bills, cur = [], None
        for rownum, r in enumerate(rows, start=2):
            def get(name):
                i = col[name]
                return r[i] if i < len(r) else None

            if not all(_blank(get(n)) for n in ("Reference", "Partner", "Origin", "Invoice PDF URL")):
                h = {k: get(v) for k, v in HEADER_COLS.items()}
                h["bill_date"] = _iso(h["bill_date"])
                h["untaxed"] = abs(_num(h["untaxed"]))
                h["tax"] = _num(h["tax"])
                h["total"] = _num(h["total"])
                cur = {"idx": len(bills) + 1, "row": rownum, "header": h, "lines": []}
                bills.append(cur)
            elif cur is None or _blank(get("Invoice lines/Product")):
                continue
            if _blank(get("Invoice lines/Product")):
                continue
            ln = {k: get(v) for k, v in LINE_COLS.items()}
            for k in ("qty", "unit_price", "subtotal", "total"):
                ln[k] = _num(ln[k])
            ln["cgst"], ln["sgst"] = _opt(ln["cgst"]), _opt(ln["sgst"])
            ln["taxes"] = ln["taxes"] or ""
            ln["tax_rate_pct"] = tax_rate(ln["taxes"])
            ln["idx"] = len(cur["lines"])
            cur["lines"].append(ln)
        return bills
    finally:
        wb.close()
