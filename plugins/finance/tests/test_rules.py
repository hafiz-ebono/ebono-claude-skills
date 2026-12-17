import pytest

from rules import reconcile


def bl(product="Widget", qty=100, price=100.0, rate=18, cgst=True):
    sub = qty * price
    tax = sub * rate / 100
    return {
        "product": product, "qty": qty, "unit_price": price, "taxes": f"{rate}% GST",
        "tax_rate_pct": float(rate), "cgst": tax / 2 if cgst else None,
        "sgst": tax / 2 if cgst else None, "subtotal": sub, "total": sub + tax,
    }


def mk_bill(lines=None, **header):
    lines = [bl()] if lines is None else lines
    for i, ln in enumerate(lines):
        ln["idx"] = i
    untaxed = sum(x["subtotal"] for x in lines)
    total = sum(x["total"] or 0 for x in lines)
    h = {
        "site_id": "S1", "partner": "[MRC99001] Acme Traders", "vendor_category": "",
        "origin": "PO100", "reference": "ACME/001", "bill_date": "2026-12-01",
        "pdf_url": "http://x", "untaxed": untaxed, "tax": total - untaxed, "total": total,
    }
    h.update(header)
    return {"idx": 1, "row": 2, "header": h, "lines": lines}


def il(desc="Widget", qty=100, price=100.0, rate=18, bill_line=0, tax=None):
    taxable = qty * price
    tax = taxable * rate / 100 if tax is None else tax
    return {
        "desc": desc, "qty_pcs": qty, "qty_as_printed": str(qty), "pack_size_note": None,
        "tax_rate_pct": float(rate), "taxable": taxable, "tax_amount": tax,
        "total": taxable + tax, "bill_line": bill_line,
    }


def mk_ext(lines=None, **fields):
    lines = [il()] if lines is None else lines
    e = {
        "readable": True, "unreadable_reason": None, "invoice_no": "ACME/001",
        "invoice_date": "2026-12-01", "seller_name": "Acme Traders",
        "buyer_name": "SAVO MART / EBONO PVT LTD",
        "po_no": "PO100", "po_source": "printed", "lines": lines,
        "subtotal": sum(x["taxable"] or 0 for x in lines),
        "tax_total": sum(x["tax_amount"] or 0 for x in lines),
        "round_off": 0, "grand_total": sum(x["total"] or 0 for x in lines), "notes": [],
    }
    e.update(fields)
    return e


def run(bill=None, ext=None):
    return reconcile(bill or mk_bill(), ext or mk_ext())


def test_all_pass_within_rounding():
    ln = il()
    ln["taxable"] += 0.40
    ext = mk_ext([ln], grand_total=11800.28)
    assert run(ext=ext)["result"] == "All Pass"


def test_unreadable_short_circuits():
    ext = mk_ext(readable=False, unreadable_reason="invoice page 2 missing from PDF",
                 invoice_no="WRONG")
    r = reconcile(mk_bill(), ext)
    assert r["result"] == "Invoice PDF Non readable"
    assert r["remarks"] == ["invoice page 2 missing from PDF"]
    assert r["line_rows"] == []


def test_download_error():
    r = reconcile(mk_bill(), None, download_error="HTTP 404 fetching pdf")
    assert r["result"] == "Invoice PDF Non readable"
    assert "404" in r["remarks"][0]


def test_inv_no_lookalike_passes_with_remark():
    r = reconcile(mk_bill(reference="ACME0516"), mk_ext(invoice_no="ACMEO516"))
    assert "Precheck Failed" not in r["result"]
    assert any("verify" in x for x in r["remarks"])


@pytest.mark.parametrize("inv,ref", [("ACME5H4815162", "ACMESH4815162"),
                                     (",ABC/RP/1920/731", "ABC/RP/1920/731")])
def test_inv_no_typo_fails(inv, ref):
    r = reconcile(mk_bill(reference=ref), mk_ext(invoice_no=inv))
    assert r["result"] == "Precheck Failed"
    assert f"Invoice no {inv} vs bill {ref}" in r["remarks"]


def test_reference_whitespace_trimmed():
    r = reconcile(mk_bill(reference="XY/0001/26-27\t"), mk_ext(invoice_no="XY/0001/26-27"))
    assert r["result"] == "All Pass"


@pytest.mark.parametrize("po,origin", [("4410552", "PO4410552"), ("PO-4410387", "PO4410387")])
def test_po_variants_match(po, origin):
    r = reconcile(mk_bill(origin=origin), mk_ext(po_no=po))
    assert r["result"] == "All Pass"


def test_po_absent_and_illegible():
    r = reconcile(mk_bill(), mk_ext(po_no=None, po_source="absent"))
    assert "PO not mentioned on invoice" in r["remarks"]
    r = reconcile(mk_bill(), mk_ext(po_no=None, po_source="illegible"))
    assert "PO not legible" in r["remarks"]


def test_po_mismatch_fails():
    assert run(ext=mk_ext(po_no="PO999"))["result"] == "Precheck Failed"


@pytest.mark.parametrize("name,ok", [
    ("SAVO MART / EBONO PVT LTD", True),
    ("EBONO PRIVATE LIMITED", True),
    ("Ebono Pvt. Ltd.", True),
    ("SAVO MART", True),
    ("SAVOMART", True),
    ("BLUE FRESH", False),
    (None, False),
])
def test_buyer_rules(name, ok):
    r = run(ext=mk_ext(buyer_name=name))
    assert (r["result"] == "All Pass") is ok


@pytest.mark.parametrize("seller,partner,ok", [
    ("ACME TRADERS", "[MRC99001] ACME TRADER", True),
    ("Blue Farm Fresh", "[MRC99002] Blue Fresh", True),
    ("Acme Traders", "[MRC99003] Sri Lotus Distributors", False),
])
def test_seller_fuzzy(seller, partner, ok):
    r = reconcile(mk_bill(partner=partner), mk_ext(seller_name=seller))
    assert (r["result"] == "All Pass") is ok


@pytest.mark.parametrize("field,remark", [
    ("invoice_date", "Invoice date not legible on invoice"),
    ("seller_name", "Seller name not legible on invoice"),
    ("invoice_no", "Invoice no not legible on invoice"),
])
def test_null_precheck_field_fails(field, remark):
    r = run(ext=mk_ext(**{field: None}))
    assert r["result"] == "Precheck Failed"
    assert remark in r["remarks"]


def test_date_mismatch_fails():
    assert run(ext=mk_ext(invoice_date="2026-11-30"))["result"] == "Precheck Failed"


def test_qty_only_no_price_label():
    bill = mk_bill([bl(qty=1000)])
    ext = mk_ext([il(qty=880)])
    r = reconcile(bill, ext)
    assert r["result"] == "Quantity Issue"
    assert "Qty 880 vs 1000 on Widget (value impact ₹-12,000.00)" in r["remarks"]
    assert len(r["line_rows"]) == 1


def test_missing_and_extra_lines_are_qty_issue():
    bill = mk_bill([bl("A"), bl("B")])
    ext = mk_ext([il("A", bill_line=0), il("C", bill_line=None)])
    r = reconcile(bill, ext)
    assert r["result"] == "Quantity Issue"
    assert "B not on invoice" in r["remarks"]
    assert "Extra invoice line: C" in r["remarks"]
    rows = {x["product"]: x for x in r["line_rows"]}
    assert rows["B"]["inv_qty"] is None and rows["C"]["bill_qty"] is None


def test_zero_qty_invoice_lines_ignored():
    ext = mk_ext([il(), il("Free sample", qty=0, price=0, bill_line=None)])
    assert run(ext=ext)["result"] == "All Pass"


def test_all_zero_qty_mapped_means_unmatched():
    r = run(ext=mk_ext([il(qty=0, price=0)]))
    assert r["result"] == "Quantity Issue"
    assert "Widget not on invoice" in r["remarks"]


def test_split_sku_lines_summed():
    bill = mk_bill([bl(qty=200)])
    ext = mk_ext([il(qty=81), il(qty=119)])
    assert reconcile(bill, ext)["result"] == "All Pass"


def test_netting_lines_still_minor():
    bill = mk_bill([bl("A", qty=68, price=100), bl("B", qty=190, price=100)])
    a, b = il("A", qty=68, bill_line=0), il("B", qty=190, bill_line=1)
    a["taxable"] += 6
    b["taxable"] -= 6
    r = reconcile(bill, mk_ext([a, b]))
    assert r["result"] == "Minor Price Issue"


def test_one_line_over_2pct_is_major():
    bill = mk_bill([bl("Big", qty=1000, price=100), bl("Small", qty=100, price=32.46)])
    ext = mk_ext([il("Big", qty=1000, bill_line=0), il("Small", qty=100, price=44.23, bill_line=1)])
    r = reconcile(bill, ext)
    assert r["result"] == "Major Price Issue"
    assert any(x.startswith("Price on Small: ₹44.23 vs ₹32.46 per unit") for x in r["remarks"])


def test_gst_rate_mismatch_is_major():
    bill = mk_bill([bl(rate=5)])
    r = reconcile(bill, mk_ext([il(rate=18, tax=503)]))
    assert r["result"] == "Major Price Issue"
    assert "GST 18% vs 5% on Widget" in r["remarks"]


def test_multi_label_order():
    bill = mk_bill([bl("A", qty=1000), bl("B", qty=100, price=32.46)])
    ext = mk_ext([il("A", qty=880, bill_line=0), il("B", qty=100, price=44.23, bill_line=1)],
                 invoice_date="2026-11-30")
    r = reconcile(bill, ext)
    assert r["result"] == "Precheck Failed; Quantity Issue; Major Price Issue"


def test_exempt_bill_no_false_gst():
    bill = mk_bill([bl(rate=0, cgst=False)])
    bill["lines"][0]["taxes"] = "0% GST P"
    r = reconcile(bill, mk_ext([il(rate=0, tax=0)]))
    assert r["result"] == "All Pass"


def test_zero_total_line_no_crash():
    bill = mk_bill([bl(), bl("Free", qty=0, price=0)])
    ext = mk_ext([il(), il("Free", qty=5, price=3, bill_line=1)])
    assert "Quantity Issue" in reconcile(bill, ext)["result"]
    bill = mk_bill([bl(), bl("Free", qty=5, price=0)])
    assert "Price Issue" in reconcile(bill, ext)["result"]


def test_tds_remark_and_notes():
    bill = mk_bill(total=11800 - 10)
    r = reconcile(bill, mk_ext(notes=["stamp smudged"]))
    assert r["result"] == "All Pass"
    assert any("TDS ₹10.00" in x for x in r["remarks"])
    assert "Note: stamp smudged" in r["remarks"]


def test_numeric_reference_and_po_do_not_crash():
    bill = mk_bill(reference=12345, origin=4410552)
    r = reconcile(bill, mk_ext(invoice_no=12345, po_no=4410552))
    assert r["result"] == "All Pass"
    r = reconcile(mk_bill(reference=12345.0), mk_ext(invoice_no="12345"))
    assert r["result"] == "All Pass"


def test_null_taxable_not_false_major():
    ln = il()
    ln["taxable"] = None
    r = run(ext=mk_ext([ln], subtotal=10000))
    assert r["result"] == "All Pass"
    ln["total"] = None
    r = run(ext=mk_ext([ln], subtotal=None, grand_total=None))
    assert r["result"] == "All Pass"
    assert "Taxable not legible for Widget, price not checked" in r["remarks"]


@pytest.mark.parametrize("src", [None, "bogus"])
def test_unknown_po_source_is_illegible(src):
    r = run(ext=mk_ext(po_source=src))
    assert r["result"] == "Precheck Failed"
    assert "PO not legible" in r["remarks"]


def test_empty_normalised_seller_fails():
    r = run(ext=mk_ext(seller_name="Pvt Ltd"))
    assert "Seller name not legible on invoice" in r["remarks"]
    r = reconcile(mk_bill(partner="[MRC1] Pvt Ltd"), mk_ext())
    assert r["result"] == "Precheck Failed"


def _no_tax_line(**kw):
    ln = il(**kw)
    ln["tax_amount"] = None
    ln["total"] = None
    return ln


def test_null_line_tax_not_compared():
    ext = mk_ext([_no_tax_line()], tax_total=1800, grand_total=11800)
    r = run(ext=ext)
    assert r["result"] == "All Pass"
    assert "Line tax not printed on invoice for 1 line(s); line tax not compared" in r["remarks"]


def test_null_line_tax_price_still_checked():
    ext = mk_ext([_no_tax_line(price=105.0)], tax_total=1800, grand_total=11800)
    r = run(ext=ext)
    assert r["result"] == "Major Price Issue"
    assert r["line_rows"][0]["inv_total"] is None


def test_null_line_tax_rate_mismatch_major():
    ext = mk_ext([_no_tax_line(rate=5)], tax_total=1800, grand_total=11800)
    r = run(ext=ext)
    assert r["result"] == "Major Price Issue"
    assert "GST 5% vs 18% on Widget" in r["remarks"]


def test_seller_token_subset_passes():
    for seller, partner, ok in [
        ("Blue Farm Fresh Private Limited", "[MRC99002] Blue Fresh", True),
        ("Acme Traders", "[MRC99003] Sri Lotus Distributors", False),
    ]:
        r = reconcile(mk_bill(partner=partner), mk_ext(seller_name=seller))
        assert (r["result"] == "All Pass") is ok, (seller, partner)


def test_tax_not_printed_remark_once_per_bill():
    bill = mk_bill([bl("A"), bl("B")])
    ext = mk_ext([_no_tax_line(desc="A", bill_line=0), _no_tax_line(desc="B", bill_line=1)],
                 tax_total=3600, grand_total=23600)
    rem = reconcile(bill, ext)["remarks"]
    assert [x for x in rem if "Line tax not printed" in x] == [
        "Line tax not printed on invoice for 2 line(s); line tax not compared"]


def test_price_remark_uses_4dp_when_equal_at_2dp():
    bill = mk_bill([bl(qty=1000, price=4.18)])
    ext = mk_ext([il(qty=1000, price=4.1849, bill_line=0)])
    rem = [x for x in reconcile(bill, ext)["remarks"] if x.startswith("Price on")]
    assert rem and "₹4.1849 vs ₹4.1800" in rem[0]


def test_totals_remark_format():
    ext = mk_ext(grand_total=11799.72)
    assert "Invoice total ₹11,799.72 vs bill ₹11,800.00 (₹-0.28, -0.00%)" in run(ext=ext)["remarks"]


def test_mapped_qty_sum_not_positive_is_unmatched():
    r = run(ext=mk_ext([il(qty=5), il(qty=-5)]))
    assert r["result"] == "Quantity Issue"
    assert "Widget not on invoice" in r["remarks"]


@pytest.mark.parametrize("ref", [None, "", "  "])
def test_blank_bill_reference_precheck_fails(ref):
    r = reconcile(mk_bill(reference=ref), mk_ext())
    assert r["result"] == "Precheck Failed"
    assert "Bill reference blank in export" in r["remarks"]
    assert not any(x.startswith("Invoice no") for x in r["remarks"])


def test_qty_differs_amounts_match_is_units_not_price():
    bill = mk_bill([bl(qty=120, price=18)])
    r = reconcile(bill, mk_ext([il(qty=5, price=432)]))
    assert r["result"] == "Quantity Issue"
    assert ("Qty 5 vs 120 on Widget but amounts match — units likely differ "
            "(e.g. cases vs pieces), check") in r["remarks"]
    assert not any(x.startswith("Price on") for x in r["remarks"])


def _unknown_rate_tax_line():
    ln = il()
    ln["tax_rate_pct"] = ln["tax_amount"] = ln["total"] = None
    return ln


def test_null_rate_and_tax_total_at_5pct_vs_18pct_bill_is_major():
    r = run(ext=mk_ext([_unknown_rate_tax_line()], tax_total=500, grand_total=10500))
    assert r["result"] == "Major Price Issue"
    assert "GST rate not legible for Widget, not checked" in r["remarks"]
    assert "Invoice tax total ₹500.00 vs bill ₹1,800.00 (gap ₹1,300.00, 11.02%)" in r["remarks"]


def test_null_rate_and_tax_total_matches_no_label():
    r = run(ext=mk_ext([_unknown_rate_tax_line()], tax_total=1800, grand_total=11800))
    assert r["result"] == "All Pass"
    assert "GST rate not legible for Widget, not checked" in r["remarks"]


def test_null_rate_and_null_tax_total_remark():
    r = run(ext=mk_ext([_unknown_rate_tax_line()], tax_total=None, grand_total=11800))
    assert r["result"] == "All Pass"
    assert "Invoice tax total not legible, tax not checked" in r["remarks"]


def test_small_tax_total_gap_is_minor():
    ext = mk_ext([_no_tax_line()], tax_total=1780, grand_total=11780)
    r = run(ext=ext)
    assert r["result"] == "Minor Price Issue"


def test_short_seller_substring_not_enough():
    r = reconcile(mk_bill(partner="[MRC99004] Rajesh Traders"), mk_ext(seller_name="Raj"))
    assert r["result"] == "Precheck Failed"


def test_unit_mismatch_gst_diff_remark_only():
    bill = mk_bill([bl(qty=120, price=18, rate=5)])
    r = reconcile(bill, mk_ext([il(qty=5, price=432, rate=18)]))
    assert r["result"] == "Quantity Issue"
    assert "GST 18% vs 5% on Widget" in r["remarks"]


def _null_rate_line(desc, bill_line):
    ln = il(desc, bill_line=bill_line)
    ln["tax_rate_pct"] = None
    return ln


def test_tax_total_gap_no_label_when_bill_line_missing():
    bill = mk_bill([bl("A"), bl("B")])
    r = reconcile(bill, mk_ext([_null_rate_line("A", 0)]))
    assert r["result"] == "Quantity Issue"
    assert any(x.startswith("Invoice tax total ₹") for x in r["remarks"])


def test_tax_total_gap_no_label_with_extra_line():
    r = run(ext=mk_ext([_null_rate_line("Widget", 0), il("Extra", bill_line=None)]))
    assert r["result"] == "Quantity Issue"
    assert any(x.startswith("Invoice tax total ₹") for x in r["remarks"])


def test_tax_total_gap_no_label_when_qty_differs():
    bill = mk_bill([bl("A", qty=100)])
    ln = _null_rate_line("A", 0)
    ln.update(qty_pcs=120, taxable=12000.0, tax_amount=None, total=None)
    r = reconcile(bill, mk_ext([ln], tax_total=2160.0))
    assert r["result"] == "Quantity Issue"
    assert any(x.startswith("Invoice tax total ₹") for x in r["remarks"])


def test_price_remarks_biggest_first_and_rounding_folded():
    lines = [bl(f"L{i}", qty=1000, price=10.0) for i in range(3)] + [bl("Big", qty=100, price=30.0)]
    bill = mk_bill(lines)
    ext = mk_ext([il(f"L{i}", qty=1000, price=10.005, bill_line=i) for i in range(3)]
                 + [il("Big", qty=100, price=40.0, bill_line=3)])
    r = reconcile(bill, ext)
    assert r["result"] == "Major Price Issue"
    price = [x for x in r["remarks"] if x.startswith(("Price on", "3 line"))]
    assert price[0].startswith("Price on Big:")
    assert "3 line(s) differ by rounding only (≤0.1% each, ₹" in price[1]
    assert not any(x.startswith("Price on L") for x in r["remarks"])


def test_igst_line_exported_with_zero_cgst_sgst_uses_total_minus_subtotal():
    b = bl()
    b["cgst"] = b["sgst"] = 0.0
    assert run(bill=mk_bill([b]))["result"] == "All Pass"
