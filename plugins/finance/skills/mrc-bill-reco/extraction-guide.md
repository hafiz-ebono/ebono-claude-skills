# Invoice extraction guide

You get one Odoo bill (header + lines), its invoice PDF, and the PDF's page images.
Read the vendor's invoice and write one JSON file. A script compares it with the bill,
so the JSON must say what the invoice prints, not what the bill says.

## 1. Find the invoice page(s)

- Use the vendor's **Tax Invoice** / **Bill of Supply** page(s) only.
- Skip Ebono's own **PURCHASE ORDER** page (its PO number does not count as "PO on
  invoice"), delivery challans, gate passes, receipts, cover photos.
- Check "Page x of y". If the page with the grand total is not in the PDF, stop:
  `readable: false`, `unreadable_reason: "invoice page N missing from PDF"`.
- No invoice page at all: `readable: false`, `unreadable_reason: "no vendor invoice in PDF"`.
- A page with no embedded image (see the warnings you were given): read the PDF file directly.

## 2. Make the digits big before reading them

Images are phone photos, often rotated. Never read digits from a thumbnail or a
full-page view. For each part you read (header, line table, totals), crop it:

```
python3 <skill folder>/scripts/reco.py crop <image> --out <image folder>/crop_p1_table.png \
    --rotate 90 --box 0.05,0.30,0.95,0.75 --width 2000
```

- `--rotate` 0/90/180/270 degrees clockwise, applied first, to make text upright.
- `--box l,t,r,b` fractions (0-1) of the rotated image.
- `--width 2000` resizes to ~2000 px wide.
- Wide tables: crop left and right halves separately. Recrop until every digit is sharp.

## 3. Copy, never compute or guess

- Copy numbers exactly as printed. Do not recompute a total, a tax or a rate × qty.
- A field you cannot read with confidence is `null`. Never fill it from the Odoo bill.
- If `invoice_no`, `grand_total` or the line table can't be read: `readable: false` with
  a short `unreadable_reason` (e.g. "line table illegible, photo blurred").
- Dates: write `YYYY-MM-DD`. Indian invoices print day first (DD/MM/YYYY, DD-MM-YY,
  DD.MM.YYYY): convert accordingly, never read them as MM/DD. Amounts: numbers, no commas, no ₹.
- `invoice_no`: exactly as printed, including `/` and `-`. Characters that look alike
  (O/0, I/1/l, S/5, B/8): write what you see and add a note.

## 4. Header fields

- `seller_name`: the vendor's name at the top (the "from" party).
- `buyer_name`: the "Bill to" party name. Not the ship-to.
- `po_no` and `po_source`:
  - `printed`: PO number printed in the invoice body. `po_no` = as printed.
  - `handwritten`: written in pen or stamped on the invoice page, and legible.
  - `absent`: no PO number on the invoice page (one only on our PO page = absent). `po_no: null`.
  - `illegible`: a PO number is there but can't be read with confidence. `po_no: null`.
- Totals: `subtotal` (taxable total), `tax_total` (all GST), `round_off`, `grand_total`
  (the final payable figure). Null any you can't see.
- `other_adjustments`: invoice-level amounts printed below the line table that change the payable
  (rebates, schemes, credit notes, TCS, freight), as one signed number: deductions negative.
  Copy and add the printed figures only; `null` if there are none.

## 5. Lines

One entry per printed invoice line, in printed order. Free items and qty-0 rows too.
A free item keeps its printed qty (it is goods received); only rows printed with qty 0 get `qty_pcs: 0`.

- `desc`: product text as printed.
- `qty_as_printed`: qty with its unit as printed, e.g. `"5 CS"`, `"2 BAG"`, `"1.5 QTL"`.
- `qty_pcs`: qty in the **bill line's unit** (compare with the Odoo line's qty).
  - Cases/bags/quintals/dozens: convert only with a pack size printed on the invoice line
    or in its product name (`"24x200g"`, `"CS of 12"`, `"25 KG"`). Say how in
    `pack_size_note`, e.g. `"5 CS x 24 = 120 pcs"`.
  - No printed pack size, or the bill's unit can't be reached: put the printed qty in
    `qty_pcs` and say so in `pack_size_note` (e.g. `"no pack size printed, qty is cases"`).
  - Qty-0 rows (template rows, scheme rows): `qty_pcs: 0`. They are ignored.
  - Never `null` for a real line. A line whose qty you can't read makes the table
    unreadable (`readable: false`).
- `tax_rate_pct`: total GST rate of the line (CGST 2.5 + SGST 2.5 = `5`; IGST 18 = `18`).
- `taxable`: the line's pre-tax amount **after discounts**, as printed. Not rate × qty.
- `tax_amount`: the line's GST amount: printed IGST, or printed CGST + printed SGST. Adding
  those two printed amounts is the one sum you may do. Neither printed: `null`.
- `total`: the line's amount including tax if printed, else `null`.
- **Row check, every line:** printed qty × printed rate must equal the line's printed amount
  (before any discount/scheme column), to the paisa or rupee. If it doesn't, you have read part of
  the row from the row above or below (product names often print half a row off the numbers):
  re-crop that band of rows and pair each name with the qty, rate and amount on the same row.
  Still not equal after re-reading: copy what is printed and add a note.
- **Row pairing:** pair names with numbers by counting, not by eye: list the product names top
  to bottom and the number rows (qty, rate, amount) top to bottom; the Nth name goes with the Nth
  number row, and both lists must be the same length. Use the printed S.No if there is one.
  If two or more neighbouring lines disagree with their bill lines in a way that looks like a
  swap, recount the pairing on a fresh crop before writing. The bill is only a reason to recount;
  never take values from it.
- `bill_line`: the `idx` of the Odoo bill line this invoice line is, or `null` if none.
  - Pair by meaning (short codes, brand abbreviations, pack size), confirmed by qty/price.
  - One SKU split over two invoice lines: both get the same `bill_line`.
  - Never force a pair. An invoice line with no matching bill line gets `null`.
- `returned`: `true` only when a hand note or stamp on the invoice says the whole line was
  returned, rejected or not received (e.g. "5 case return to vendor", "not received"). Still
  pair it with its bill line. Otherwise `false`. Part returns (e.g. "4 packs returned"): `false`,
  copy the printed qty, add a note.

## 6. Notes

`notes` is a list of short strings for review in `work/`; they are not copied into the report. Add one for each of:
- pack size differs from the Odoo product name (`"pack 450g on invoice vs 400g in Odoo"`);
- ship-to address differs from the bill's site (`"ship-to Sampleville Warehouse, bill site SITE-01"`);
- a stamp, fold or glare hides a cell (`"stamp covers line 3 rate"`);
- invoice no. characters that look alike (`"invoice no 6th char O or 0"`);
- anything else a reviewer must check. No notes: `[]`.

## 7. Schema

Write exactly these keys. `readable: false` needs only `readable` and
`unreadable_reason`; write the rest as `null` / `[]` if you have them.

```
{
  "readable": true | false,
  "unreadable_reason": string | null,
  "invoice_no": string | null,
  "invoice_date": "YYYY-MM-DD" | null,
  "seller_name": string | null,
  "buyer_name": string | null,
  "po_no": string | null,
  "po_source": "printed" | "handwritten" | "absent" | "illegible",
  "lines": [
    {
      "desc": string,
      "qty_pcs": number,
      "qty_as_printed": string | null,
      "pack_size_note": string | null,
      "tax_rate_pct": number | null,
      "taxable": number | null,
      "tax_amount": number | null,
      "total": number | null,
      "bill_line": integer | null,
      "returned": true | false
    }
  ],
  "subtotal": number | null,
  "tax_total": number | null,
  "round_off": number | null,
  "other_adjustments": number | null,
  "grand_total": number | null,
  "notes": [string]
}
```

## 8. Example (made-up vendor)

Bill lines: `idx 0` "Acme Glucose Biscuits 200g" qty 120; `idx 1` "Acme Cream
Wafers 75g" qty 200. The invoice prints the wafers on two lines (81 + 119) and a free
display stand at qty 0.

```json
{
  "readable": true,
  "unreadable_reason": null,
  "invoice_no": "AFD/1920/0458",
  "invoice_date": "2026-12-02",
  "seller_name": "Acme Foods Distributors",
  "buyer_name": "EBONO PRIVATE LIMITED",
  "po_no": "PO1234567",
  "po_source": "handwritten",
  "lines": [
    {"desc": "ACM GLU BISC 200G 24X", "qty_pcs": 120, "qty_as_printed": "5 CS",
     "pack_size_note": "5 CS x 24 = 120 pcs", "tax_rate_pct": 18, "taxable": 2160.00,
     "tax_amount": 388.80, "total": 2548.80, "bill_line": 0},
    {"desc": "ACM CRM WAFER 75G", "qty_pcs": 81, "qty_as_printed": "81 PCS",
     "pack_size_note": null, "tax_rate_pct": 18, "taxable": 1215.00,
     "tax_amount": 218.70, "total": 1433.70, "bill_line": 1},
    {"desc": "ACM CRM WAFER 75G", "qty_pcs": 119, "qty_as_printed": "119 PCS",
     "pack_size_note": null, "tax_rate_pct": 18, "taxable": 1785.00,
     "tax_amount": 321.30, "total": 2106.30, "bill_line": 1},
    {"desc": "DISPLAY STAND (FREE)", "qty_pcs": 0, "qty_as_printed": "0",
     "pack_size_note": null, "tax_rate_pct": null, "taxable": null,
     "tax_amount": null, "total": null, "bill_line": null}
  ],
  "subtotal": 5160.00,
  "tax_total": 928.80,
  "round_off": 0.20,
  "grand_total": 6089.00,
  "notes": ["PO number written in pen next to invoice no", "ship-to Sampleville Warehouse, bill site SITE-01"]
}
```
