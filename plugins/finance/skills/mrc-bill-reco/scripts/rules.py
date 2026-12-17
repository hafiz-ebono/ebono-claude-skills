import difflib
import re

TOL = 1.0
ROUNDING_PCT = 0.1
MAJOR_PCT = 2.0
BUYER_NAMES = ("ebonoprivatelimited", "ebonopvtltd", "savomart")

_STOP = {"pvt", "private", "ltd", "limited", "llp", "the"}
_LOOKALIKE = str.maketrans("OIL", "011")


def _n(v) -> float:
    return 0.0 if v is None else float(v)


def _str(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "" if v is None else str(v)


def _inv_no(s) -> str:
    return re.sub(r"\s+", "", _str(s)).upper()


def _seller(s: str) -> str:
    s = re.sub(r"^\s*\[[^\]]*\]", "", s).lower()
    words = re.sub(r"[^a-z0-9]+", " ", s).split()
    return " ".join(w for w in words if w not in _STOP)


def _seller_ok(a: str, b: str) -> bool:
    a, b = _seller(a), _seller(b)
    if not a or not b:
        return False
    short, long_ = sorted((a.split(), b.split()), key=len)
    subset = len(short) >= 2 and set(short) <= set(long_)
    shorter = min(a, b, key=len)
    sub = (len(shorter.split()) >= 2 or len(shorter) >= 6) and (a in b or b in a)
    return sub or subset or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _buyer_ok(name) -> bool:
    flat = re.sub(r"[^a-z0-9]", "", name.lower())
    return any(n in flat for n in BUYER_NAMES)


def _po(s) -> str:
    return re.sub(r"^P[O0]", "", re.sub(r"[^A-Z0-9]", "", _str(s).upper()))


def _prechecks(h: dict, ext: dict) -> tuple[list[str], list[str]]:
    out = []
    ref = _inv_no(h["reference"])
    inv = ext.get("invoice_no")
    if not ref:
        out.append("Bill reference blank in export")
    elif inv is None:
        out.append("Invoice no not legible on invoice")
    else:
        inv_n = _inv_no(inv)
        if inv_n != ref:
            if inv_n.translate(_LOOKALIKE) == ref.translate(_LOOKALIKE):
                out.append(f"Invoice no read as {inv_n} vs {ref}, verify")
            else:
                out.append(f"Invoice no {inv} vs bill {_str(h['reference']).strip()}")
    notes = [x for x in out if "verify" in x]
    fails = [x for x in out if "verify" not in x]

    if ext.get("invoice_date") is None:
        fails.append("Invoice date not legible on invoice")
    elif ext["invoice_date"] != h["bill_date"]:
        fails.append(f"Invoice date {ext['invoice_date']} vs bill {h['bill_date']}")

    if ext.get("seller_name") is None:
        fails.append("Seller name not legible on invoice")
    elif not _seller(ext["seller_name"]):
        fails.append("Seller name not legible on invoice")
    elif not _seller_ok(ext["seller_name"], h["partner"] or ""):
        fails.append(f"Seller {ext['seller_name']} vs vendor {h['partner']}")

    name = ext.get("buyer_name")
    if not name:
        fails.append("Buyer not legible on invoice")
    elif not _buyer_ok(name):
        fails.append(f"Buyer {name} is not Ebono / Savomart")

    src = ext.get("po_source")
    origin = h.get("origin")
    if src not in ("printed", "handwritten", "absent", "illegible"):
        src = "illegible"
    if src == "absent":
        fails.append("PO not mentioned on invoice")
    elif src == "illegible" or (src in ("printed", "handwritten") and not ext.get("po_no")):
        fails.append("PO not legible")
    elif origin and src in ("printed", "handwritten") and _po(ext["po_no"]) != _po(origin):
        fails.append(f"PO {ext['po_no']} vs bill {origin}")
    return notes, fails


def _taxable(l: dict):
    if l.get("taxable") is not None:
        return float(l["taxable"])
    if l.get("total") is not None and l.get("tax_amount") is not None:
        return float(l["total"]) - float(l["tax_amount"])
    return None


def _tax_amt(l: dict):
    if l.get("tax_amount") is not None:
        return float(l["tax_amount"])
    t = _taxable(l)
    return float(l["total"]) - t if l.get("total") is not None and t is not None else None


def _inv_total(ls: list[dict]):
    parts = [
        float(l["total"]) if l.get("total") is not None
        else None if _taxable(l) is None or _tax_amt(l) is None else _taxable(l) + _tax_amt(l)
        for l in ls
    ]
    return None if None in parts else sum(parts)


def _bill_tax(b: dict) -> float:
    # IGST lines export CGST/SGST as 0 (not blank), so 0 also falls back to total - subtotal
    return (_n(b["cgst"]) + _n(b["sgst"])) or b["total"] - b["subtotal"]


def _row(product, bq, iq, bu, iu, btax, itax, b, ls):
    return {
        "product": product, "bill_qty": bq, "inv_qty": iq, "bill_unit": bu, "inv_unit": iu,
        "bill_taxes": btax, "inv_taxes": itax,
        "cgst": b["cgst"] if b else None, "sgst": b["sgst"] if b else None,
        "bill_subtotal": b["subtotal"] if b else None,
        "inv_subtotal": sum(_n(_taxable(l)) for l in ls) if ls else None,
        "bill_total": b["total"] if b else None,
        "inv_total": _inv_total(ls) if ls else None,
    }


def reconcile(bill: dict, ext: dict | None, download_error: str | None = None) -> dict:
    if download_error or ext is None or ext.get("readable") is False:
        reason = download_error or (ext or {}).get("unreadable_reason") or "Invoice PDF not available"
        return {"result": "Invoice PDF Non readable", "remarks": [reason], "line_rows": []}

    h = bill["header"]
    remarks, rows = [], []
    notes, pre_fails = _prechecks(h, ext)
    remarks += notes + pre_fails

    groups = {i: [] for i in range(len(bill["lines"]))}
    extras = []
    for l in ext["lines"]:
        if _n(l.get("qty_pcs")) == 0:
            continue
        bi = l.get("bill_line")
        (groups[bi] if bi in groups else extras).append(l)

    qty_issue = tax_unknown = False
    no_tax_lines = 0
    price_notes = []
    price_major = price_minor = False
    for i, b in enumerate(bill["lines"]):
        ls = groups[i]
        bq = b["qty"]
        bu = b["subtotal"] / bq if bq else _n(b["unit_price"])
        iq = sum(_n(l["qty_pcs"]) for l in ls)
        if not ls or iq <= 0:
            qty_issue = True
            remarks.append(f"{b['product']} not on invoice")
            rows.append(_row(b["product"], bq, None, bu, None, b["taxes"], None, b, []))
            continue
        takes = [_taxable(l) for l in ls]
        known = None not in takes
        taxes = [_tax_amt(l) for l in ls]
        tax_known = None not in taxes
        itax = sum(taxes) if tax_known else None
        iu = sum(takes) / iq if known else None
        irate = ls[0].get("tax_rate_pct")
        rate_unknown = any(l.get("tax_rate_pct") is None for l in ls)
        if rate_unknown:
            remarks.append(f"GST rate not legible for {b['product']}, not checked")
        tax_unknown = tax_unknown or rate_unknown or not tax_known
        differs = False
        qty_differs = abs(iq - bq) > 0.001
        units = qty_differs and known and abs(sum(takes) - b["subtotal"]) <= TOL

        if units:
            qty_issue = differs = True
            remarks.append(
                f"Qty {iq:g} vs {bq:g} on {b['product']} but amounts match — units likely "
                "differ (e.g. cases vs pieces), check"
            )
        elif qty_differs:
            qty_issue = differs = True
            remarks.append(
                f"Qty {iq:g} vs {bq:g} on {b['product']} (value impact ₹{(iq - bq) * bu:,.2f})"
            )
        if bq > 0 and not units and not known:
            remarks.append(f"Taxable not legible for {b['product']}, price not checked")
        elif bq > 0 and not units:
            btax = _bill_tax(b)
            gap = abs(iu - bu) * bq
            if tax_known:
                gap += abs(itax / iq - btax / bq) * bq
            else:
                no_tax_lines += 1
            if gap > TOL:
                differs = True
                pct = gap / b["total"] * 100 if b["total"] else 100.0
                if pct > MAJOR_PCT:
                    price_major = True
                else:
                    price_minor = True
                dp = 4 if f"{iu:.2f}" == f"{bu:.2f}" else 2
                price_notes.append((pct, gap,
                    f"Price on {b['product']}: ₹{iu:.{dp}f} vs ₹{bu:.{dp}f} per unit "
                    f"(gap ₹{gap:,.2f}, {pct:.2f}%)"))
        if irate is not None and abs(float(irate) - b["tax_rate_pct"]) > 0.01:
            differs = True
            price_major = price_major or not units
            remarks.append(f"GST {float(irate):g}% vs {b['tax_rate_pct']:g}% on {b['product']}")
        if differs:
            rows.append(_row(
                b["product"], bq, iq, bu, iu, b["taxes"],
                None if irate is None else f"{float(irate):g}%", b, ls,
            ))

    price_notes.sort(key=lambda x: -x[0])
    remarks += [t for p, _, t in price_notes if p > ROUNDING_PCT]
    tiny = [g for p, g, _ in price_notes if p <= ROUNDING_PCT]
    if tiny:
        remarks.append(
            f"{len(tiny)} line(s) differ by rounding only (≤{ROUNDING_PCT:g}% each, ₹{sum(tiny):,.2f} total)"
        )

    for l in extras:
        qty_issue = True
        remarks.append(f"Extra invoice line: {l.get('desc')}")
        q = _n(l["qty_pcs"])
        rate = l.get("tax_rate_pct")
        rows.append(_row(
            l.get("desc"), None, q, None, None if _taxable(l) is None else _taxable(l) / q, None,
            None if rate is None else f"{float(rate):g}%", None, [l],
        ))

    bill_total = h["untaxed"] + h["tax"]
    if tax_unknown:
        tt = ext.get("tax_total")
        if tt is None:
            remarks.append("Invoice tax total not legible, tax not checked")
        elif abs(float(tt) - h["tax"]) > TOL:
            gap = abs(float(tt) - h["tax"])
            pct = gap / bill_total * 100 if bill_total else 100.0
            if not qty_issue:
                price_major, price_minor = price_major or pct > MAJOR_PCT, price_minor or pct <= MAJOR_PCT
            remarks.append(
                f"Invoice tax total ₹{float(tt):,.2f} vs bill ₹{h['tax']:,.2f} "
                f"(gap ₹{gap:,.2f}, {pct:.2f}%)"
            )
    if ext.get("grand_total") is not None:
        diff = float(ext["grand_total"]) - bill_total
        pct = diff / bill_total * 100 if bill_total else 0.0
        remarks.append(
            f"Invoice total ₹{float(ext['grand_total']):,.2f} vs bill ₹{bill_total:,.2f} "
            f"(₹{diff:+,.2f}, {pct:+.2f}%)"
        )
    if abs(h["total"] - bill_total) > TOL:
        remarks.append(f"TDS ₹{bill_total - h['total']:,.2f} deducted in Odoo Total")
    if no_tax_lines:
        remarks.append(
            f"Line tax not printed on invoice for {no_tax_lines} line(s); line tax not compared"
        )
    remarks += [f"Note: {x}" for x in ext.get("notes") or []]

    labels = []
    if pre_fails:
        labels.append("Precheck Failed")
    if qty_issue:
        labels.append("Quantity Issue")
    if price_major:
        labels.append("Major Price Issue")
    elif price_minor:
        labels.append("Minor Price Issue")
    return {"result": "; ".join(labels) or "All Pass", "remarks": remarks, "line_rows": rows}
