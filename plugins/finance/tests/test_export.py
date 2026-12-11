from datetime import datetime

import openpyxl

import export

HEADERS = [
    "Site ID", "Partner", "Vendor Category", "Origin", "Reference", "Invoice/Bill Date",
    "Invoice PDF URL", "Invoice lines/Product", "Invoice lines/Quantity",
    "Invoice lines/Unit Price", "Invoice lines/Taxes", "Invoice lines/CGST",
    "Invoice lines/SGST", "Invoice lines/Subtotal", "Invoice lines/Total",
    "Untaxed Amount Signed", "Tax", "Total",
]


def make(tmp_path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEADERS)
    for r in rows:
        ws.append(r)
    p = tmp_path / "bills.xlsx"
    wb.save(p)
    return p


def head(ref, date=datetime(2026, 12, 10)):
    return ["S1", "[MRC99001] ACME TRADERS", "Rent", "PO1", ref, date,
            "https://example.com/a.pdf"]


def line(product, taxes="5% GST P", cgst=1.0, sgst=1.0):
    return [product, 2, 10.0, taxes, cgst, sgst, 20.0, 22.0]


def two_bills(tmp_path, tax=500.0):
    rows = [
        head("INV-1") + line("A") + [-55529.76, tax, 56029.76],
        [None] * 7 + line("B") + [None] * 3,
        [None] * 7 + line("C") + [None] * 3,
        [None] * 18,
        head("INV-2") + line("D", "18% IGST Purchase", None, None) + [-10.0, 1.8, 11.8],
    ]
    return make(tmp_path, rows)


def test_groups_lines_into_bills(tmp_path):
    bills = export.parse_export(two_bills(tmp_path))
    assert len(bills) == 2
    assert [len(b["lines"]) for b in bills] == [3, 1]
    assert bills[0]["header"]["untaxed"] == 55529.76
    assert [b["idx"] for b in bills] == [1, 2]
    assert [l["idx"] for l in bills[0]["lines"]] == [0, 1, 2]
    assert bills[0]["lines"][0]["tax_rate_pct"] == 5
    assert bills[0]["header"]["site_id"] == "S1"


def test_rows(tmp_path):
    bills = export.parse_export(two_bills(tmp_path))
    assert [b["row"] for b in bills] == [2, 6]


def test_igst_line_keeps_none(tmp_path):
    ln = export.parse_export(two_bills(tmp_path))[1]["lines"][0]
    assert ln["cgst"] is None and ln["sgst"] is None
    assert ln["tax_rate_pct"] == 18


def test_blank_tax_is_zero(tmp_path):
    bills = export.parse_export(two_bills(tmp_path, tax=None))
    assert bills[0]["header"]["tax"] == 0.0


def test_tax_rate():
    assert export.tax_rate("5% GST P") == 5
    assert export.tax_rate("18% IGST Purchase") == 18
    assert export.tax_rate(None) == 0


def test_list_inputs_skips_lock_files(tmp_path):
    for n in ["a.xlsx", "~$a.xlsx", ".~a.xlsx", "b.csv"]:
        (tmp_path / n).write_bytes(b"")
    assert [p.name for p in export.list_inputs(tmp_path)] == ["a.xlsx"]


def test_bill_date_iso(tmp_path):
    assert export.parse_export(two_bills(tmp_path))[0]["header"]["bill_date"] == "2026-12-10"


def test_blank_reference_starts_new_bill(tmp_path):
    rows = [
        head("INV-1") + line("A") + [-20.0, 2.0, 22.0],
        head(None) + line("B") + [-20.0, 2.0, 22.0],
        [None] * 7 + line("C") + [None] * 3,
        [None, None, None, None, None, None, "https://example.com/b.pdf"] + line("D") + [None] * 3,
    ]
    bills = export.parse_export(make(tmp_path, rows))
    assert [len(b["lines"]) for b in bills] == [1, 2, 1]
    assert bills[1]["header"]["reference"] is None


def test_list_inputs_case_insensitive(tmp_path):
    for n in ["a.xlsx", "B.XLSX", "~$C.XLSX", "d.xls"]:
        (tmp_path / n).write_bytes(b"")
    assert [p.name for p in export.list_inputs(tmp_path)] == ["B.XLSX", "a.xlsx"]


def test_empty_sheet_no_header_row(tmp_path):
    p = tmp_path / "empty.xlsx"
    openpyxl.Workbook().save(p)
    import pytest
    with pytest.raises(ValueError, match="empty.xlsx: no header row"):
        export.parse_export(p)
