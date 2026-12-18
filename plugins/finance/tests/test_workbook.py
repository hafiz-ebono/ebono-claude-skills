from datetime import datetime

import openpyxl

import export
import workbook
from test_export import head, line, make


def test_three_sheets_and_rows(tmp_path):
    src = make(tmp_path, [
        head("INV-1") + line("A", taxes="5% GST P") + [-100.0, 5.0, 105.0],
        [None] * 7 + line("B") + [None] * 3,
        head("INV-2") + line("C") + [-50.0, 2.0, 52.0],
    ])
    bills = export.parse_export(src)
    lr = {
        "product": "A", "bill_qty": 2.0, "inv_qty": 5.0, "bill_unit": 10.0, "inv_unit": 10.123456,
        "bill_taxes": "5% GST P", "inv_taxes": "18%", "cgst": 860.8000000000001, "sgst": 1.0,
        "bill_subtotal": 20.0, "inv_subtotal": None, "bill_total": 22.0, "inv_total": 25.0,
    }
    results = [
        {"result": "All Pass", "remarks": [], "line_rows": []},
        {"result": "Quantity Issue", "remarks": ["r1", "r2"], "line_rows": [lr]},
    ]
    out = tmp_path / "out.xlsx"
    workbook.write_output(src, bills, results, out)

    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["Input", "Results", "line items discrepencies"]
    assert wb["Input"].max_row == 4

    r = wb["Results"]
    assert r.max_row == 3
    assert [c.value for c in r[1]][:3] == ["Site ID", "Partner", "Vendor Category"]
    assert r["K2"].value == "All Pass"
    assert r["K3"].value == "Quantity Issue"
    assert r["L3"].value == "r1; r2"
    assert r["H2"].value == -100.0
    assert r["F2"].value == datetime(2026, 12, 10)
    assert r["F2"].number_format == "DD-MM-YYYY"
    assert r.freeze_panes == "A2" and r.auto_filter.ref
    assert r["A1"].font.bold

    d = wb["line items discrepencies"]
    assert d.max_row == 2
    h = {c.value: c.column for c in d[1]}
    assert d.cell(2, h["Reference"]).value == "INV-2"
    assert d.cell(2, h["Quantity Difference"]).value == 3
    assert d.cell(2, h["Vendor Invoice Unit Price"]).value == 10.12
    assert d.cell(2, h["Unit Price Difference"]).value == 0.12
    assert not {"Site ID", "Partner", "Vendor Category"} & set(h)
    assert d.cell(2, h["Vendor Invoice Subtotal"]).value is None
    assert d.cell(2, h["Subtotal Difference"]).value is None
    assert d.cell(2, h["Vendor Invoice Taxes"]).value == "18%"
    assert d.cell(2, h["Taxes Difference"]).value == "18% vs 5%"
    assert d.cell(2, h["Total Difference"]).value == 3


def test_formula_like_text_written_as_text(tmp_path):
    src = make(tmp_path, [head("=CMD()") + line("A") + [-20.0, 2.0, 22.0]])
    wb = openpyxl.load_workbook(src)
    wb.active["E2"].data_type = "s"
    wb.save(src)
    bills = export.parse_export(src)
    lr = {
        "product": "+SUM(A1)", "bill_qty": 2.0, "inv_qty": 5.0, "bill_unit": 10.0, "inv_unit": 10.0,
        "bill_taxes": "5% GST P", "inv_taxes": "5%", "cgst": 1.0, "sgst": 1.0,
        "bill_subtotal": 20.0, "inv_subtotal": 50.0, "bill_total": 22.0, "inv_total": 52.5,
    }
    res = [{"result": "Quantity Issue", "remarks": ["=HYPERLINK(\"http://x\")", "@x"], "line_rows": [lr]}]
    out = tmp_path / "out.xlsx"
    workbook.write_output(src, bills, res, out)
    wb = openpyxl.load_workbook(out)
    r = wb["Results"]
    assert r["L2"].data_type == "s" and r["L2"].value.startswith("=HYPERLINK")
    assert r["E2"].data_type == "s" and r["E2"].value == "=CMD()"
    d = wb["line items discrepencies"]
    h = {c.value: c.column for c in d[1]}
    cell = d.cell(2, h["Invoice lines/Product"])
    assert cell.data_type == "s" and cell.value == "+SUM(A1)"
    assert wb["Input"]["E2"].data_type == "s"


def test_cgst_rounded(tmp_path):
    test_three_sheets_and_rows(tmp_path)
    d = openpyxl.load_workbook(tmp_path / "out.xlsx")["line items discrepencies"]
    h = {c.value: c.column for c in d[1]}
    assert d.cell(2, h["Invoice lines/CGST"]).value == 860.8
