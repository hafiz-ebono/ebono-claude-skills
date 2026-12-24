import difflib
import re
from decimal import ROUND_HALF_UP, Decimal

TOL = 1.0
MAJOR_PCT = 2.0
# invoice qty in packs: a whole-number qty ratio with the amount this close to the bill is
# a unit difference; a real short supply at ratio >= 2 is always >= 50% off
PACK_BAND_PCT = 25.0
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


def _expand_ind(a: str, b: str) -> str:
    # "IND." is India or Industries: take whichever the other name spells out
    full = next((w for w in b.split() if w in ("india", "industries")), "ind")
    return " ".join(full if w == "ind" else w for w in a.split())


def _seller_ok(a: str, b: str) -> bool:
    a, b = _seller(a), _seller(b)
    if not a or not b:
        return False
    short, long_ = sorted((a.split(), b.split()), key=len)
    subset = len(short) >= 2 and set(short) <= set(long_)
    shorter = min(a, b, key=len)
    sub = (len(shorter.split()) >= 2 or len(shorter) >= 6) and (a in b or b in a)
    if sub or subset or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8:
        return True
    # an expanded "IND." is a generic word, so it only counts inside a whole-name match
    s, l = sorted((_expand_ind(a, b), _expand_ind(b, a)), key=len)
    return len(s.split()) >= 2 and f" {s} " in f" {l} "


def _buyer_ok(name) -> bool:
    flat = re.sub(r"[^a-z0-9]", "", name.lower())
    return any(n in flat for n in BUYER_NAMES)


def _po(s) -> str:
    return re.sub(r"^(P[O0](NO|NUMBER)?)+", "", re.sub(r"[^A-Z0-9]", "", _str(s).upper()))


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
        po = _po(ext["po_no"])
        if re.match(r"SO(NO)?\d", po) and _po(origin) not in po:  # vendor's own sales order no
            fails.append("PO not mentioned on invoice")
        else:
            fails.append(f"PO {ext['po_no']} vs bill {origin}")
    return notes, fails


def _taxable(l: dict):
    if l.get("taxable") is not None:
        return float(l["taxable"])
    if l.get("total") is not None and l.get("tax_amount") is not None:
        return float(l["total"]) - float(l["tax_amount"])
    # some invoices print only GST % and total incl. GST per line
    if l.get("total") is not None and l.get("tax_rate_pct") is not None:
        return float(l["total"]) / (1 + float(l["tax_rate_pct"]) / 100)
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


def _r2(x: float) -> float:
    # finance compares unit prices after rounding to 2 decimals, half up like Excel
    return float(Decimal(f"{x:.6f}").quantize(Decimal("0.01"), ROUND_HALF_UP))


def _packs(iq: float, bq: float, inv_sub: float, bill_sub: float) -> bool:
    ratio = max(iq, bq) / min(iq, bq) if min(iq, bq) > 0 else 0
    whole = ratio >= 2 and abs(ratio - round(ratio)) < 1e-6
    return whole and bill_sub > 0 and abs(inv_sub - bill_sub) <= bill_sub * PACK_BAND_PCT / 100


def _lines(n: int) -> str:
    return f"{n} line" + ("s" if n != 1 else "")


def reconcile(bill: dict, ext: dict | None, download_error: str | None = None) -> dict:
    if download_error or ext is None or ext.get("readable") is False:
        reason = download_error or (ext or {}).get("unreadable_reason") or "Invoice PDF not available"
        return {"result": "Invoice PDF Non readable", "remarks": [reason], "line_rows": []}

    h = bill["header"]
    rows = []
    notes, pre_fails = _prechecks(h, ext)
    remarks = notes + pre_fails

    groups = {i: [] for i in range(len(bill["lines"]))}
    extras = []
    returned = set()  # bill lines whose goods the invoice marks as returned in full
    returned_unbilled = 0  # returned goods the bill rightly leaves out: remark only, no label
    for l in ext["lines"]:
        if _n(l.get("qty_pcs")) == 0:
            continue
        bi = l.get("bill_line")
        if l.get("returned") is True:
            if bi in groups:
                returned.add(bi)
            else:
                returned_unbilled += 1
            continue
        (groups[bi] if bi in groups else extras).append(l)

    tax_unknown = False
    missing = units_lines = pack_lines = rate_lines = unread_lines = returned_lines = 0
    qty_impact = []
    price_gaps = []
    price_major = price_minor = False
    for i, b in enumerate(bill["lines"]):
        ls = groups[i]
        bq = b["qty"]
        bu = b["subtotal"] / bq if bq else _n(b["unit_price"])
        iq = sum(_n(l["qty_pcs"]) for l in ls)
        if not ls or iq <= 0:
            if i in returned:
                returned_lines += 1
            else:
                missing += 1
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
        # tax worked out from GST % alone is not printed tax: still check the printed tax total
        rate_only = any(l.get("taxable") is None and l.get("tax_amount") is None for l in ls)
        tax_unknown = tax_unknown or rate_unknown or not tax_known or rate_only
        differs = False
        qty_differs = abs(iq - bq) > 0.001
        units = qty_differs and known and abs(sum(takes) - b["subtotal"]) <= TOL
        # packs: priced per bill unit below, since the amount may hide a real price gap
        packs = qty_differs and known and not units and _packs(iq, bq, sum(takes), b["subtotal"])
        if packs:
            iq, iu = bq, sum(takes) / bq

        if units:
            units_lines += 1
            differs = True
        elif packs:
            pack_lines += 1
            differs = True
        elif qty_differs:
            qty_impact.append((iq - bq) * bu)
            differs = True
        if bq > 0 and not units and not known:
            unread_lines += 1
        elif rate_unknown:
            unread_lines += 1
        if bq > 0 and not units and known:
            btax = _bill_tax(b)
            gap = abs(_r2(iu) - _r2(bu)) * bq
            if tax_known:
                gap += _r2(abs(itax / iq - btax / bq)) * bq
            if gap > TOL:
                differs = True
                pct = gap / b["total"] * 100 if b["total"] else 100.0
                if pct > MAJOR_PCT:
                    price_major = True
                else:
                    price_minor = True
                price_gaps.append((pct, gap))
        if irate is not None and abs(float(irate) - b["tax_rate_pct"]) > 0.01:
            differs = True
            rate_lines += 1
            price_major = price_major or not units
        if differs:
            rows.append(_row(
                b["product"], bq, iq, bu, iu, b["taxes"],
                None if irate is None else f"{float(irate):g}%", b, ls,
            ))

    for l in extras:
        q = _n(l["qty_pcs"])
        rate = l.get("tax_rate_pct")
        rows.append(_row(
            l.get("desc"), None, q, None, None if _taxable(l) is None else _taxable(l) / q, None,
            None if rate is None else f"{float(rate):g}%", None, [l],
        ))

    qty_issue = bool(missing or returned_lines or units_lines or pack_lines or qty_impact or extras)
    if qty_impact:
        remarks.append(f"Qty differs on {_lines(len(qty_impact))} (value ₹{sum(qty_impact):+,.2f})")
    if units_lines or pack_lines:
        # amounts match, or a whole pack ratio: both are the invoice counting in other units
        remarks.append(f"Qty in different units on {_lines(units_lines + pack_lines)} (check)")
    if returned_lines:
        remarks.append(f"{_lines(returned_lines)} of the bill marked returned on invoice")
    if returned_unbilled:
        remarks.append(f"{_lines(returned_unbilled)} on invoice marked returned, not billed")
    if missing:
        remarks.append(f"{_lines(missing)} of the bill not on invoice")
    if extras:
        remarks.append(f"{_lines(len(extras))} on invoice not on bill")
    if price_gaps:
        remarks.append(
            f"Price differs on {_lines(len(price_gaps))} (gap ₹{sum(g for _, g in price_gaps):,.2f}, "
            f"up to {max(p for p, _ in price_gaps):.2f}%)"
        )
    if rate_lines:
        remarks.append(f"GST rate differs on {_lines(rate_lines)}")
    if unread_lines:
        remarks.append(f"{_lines(unread_lines)} not legible, not fully checked")

    bill_total = h["untaxed"] + h["tax"]
    if tax_unknown:
        tt = ext.get("tax_total")
        if tt is None:
            remarks.append("Invoice tax total not legible, tax not checked")
        elif abs(float(tt) - h["tax"]) > TOL:
            diff = float(tt) - h["tax"]
            pct = abs(diff) / bill_total * 100 if bill_total else 100.0
            if not qty_issue:
                price_major, price_minor = price_major or pct > MAJOR_PCT, price_minor or pct <= MAJOR_PCT
            remarks.append(f"Tax total ₹{diff:+,.2f} vs bill ({pct:.2f}%)")
    if ext.get("grand_total") is not None:
        diff = float(ext["grand_total"]) - bill_total
        if abs(diff) > TOL:
            pct = diff / bill_total * 100 if bill_total else 0.0
            remarks.append(f"Invoice total ₹{diff:+,.2f} vs bill ({pct:+.2f}%)")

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
