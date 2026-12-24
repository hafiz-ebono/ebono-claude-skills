# Finance skills

| Skill | Use it to |
|-------|-----------|
| **mrc-bill-reco** | Check Odoo MRC vendor bills against the vendor's invoice PDF before approving them |

## mrc-bill-reco

```mermaid
flowchart LR
    A[Odoo export .xlsx] --> B[input folder] --> C[Run in Claude] --> D[Claude reads each invoice] --> E[Excel report in output]
```

### Set up once (Claude Desktop)
1. **Install** — sidebar **Plugins** → **Add → Add marketplace** → `hafiz-ebono/ebono-claude-skills` → install **finance**.
2. **Allow downloads** — **Settings → Capabilities** → turn on *Use the internet while making files* → **Allowed websites → Manage** → add `services.ebono.com`, then quit and reopen Claude.
3. **Folder** — create `MRC Bill Reco` with an `input` folder inside (e.g. on Desktop). `output` is created on the first run.
4. **Task** — **Your library → Scheduled → New**:
   - **Name:** `MRC Bill Reco`
   - **Instructions:** `Use the mrc-bill-reco skill to reconcile every export in input/.`
   - **Trigger:** Schedule → **Monthly** (there is no manual option; you run it yourself below)
   - **Advanced settings:** turn on **Require this computer** and pick the `MRC Bill Reco` folder
   - **Create**

### Use
1. Drop the Odoo export(s) into `MRC Bill Reco/input`. Large exports (100+ bills) are fine: Claude reads up to 10 invoices at a time, then re-reads any invoice whose figures don't add up (line taxable + tax vs total, lines vs grand total) once before writing the report.
2. Open the task → **New run**. Keep the computer awake and Claude open until it finishes.
3. Open the report in `output`.

Exports stay in `input`. **An export with a report in `output` is done** and is skipped next time (unless its content changed). Delete finished exports from `input` whenever you like; delete a report to have that export redone.

### Results

| Result | Meaning | Action |
|--------|---------|--------|
| **All Pass** | Invoice matches the bill | Approve |
| **Minor Price Issue** | Price gaps, every line within 2% | Round off, approve |
| **Major Price Issue** | A line off by more than 2%, or GST rate differs | Check with stakeholder |
| **Quantity Issue** | Quantity differs, or a line missing / extra | Check with stakeholder |
| **Precheck Failed** | Invoice no, date, vendor, billed-to (Ebono / Savomart; a misspelt name fails) or PO doesn't match. A vendor's own sales order no (SO-...) counts as PO not mentioned | Check with stakeholder |
| **Invoice PDF Non readable** | Page missing, blurry or download failed | Get a clear PDF, run again |

A bill can have several results. **Remarks** is a short summary (e.g. "Qty differs on 1 line"); each differing line is on the **line items discrepencies** sheet. Unit prices are compared after rounding to 2 decimals, and gaps of ₹1 or less are ignored. If an invoice prints only GST % and the total incl. GST per line (no taxable amount), the taxable amount is worked out as total ÷ (1 + GST %), so those lines are still price-checked.

Invoices that bill in boxes or strips (e.g. 60 boxes where the bill has 1,200 pcs) show as **Qty in different units (check)**, a Quantity Issue to confirm, when the amounts match or the bill qty is a whole multiple of the invoice qty and the amount is within 25% of the bill. Whole-multiple lines are still price-checked per piece. Lines where only the amounts match are not, so confirm the quantity: it could also be a short supply at a higher price. A genuine short supply (e.g. half delivered) still shows as "Qty differs".

Lines the warehouse marks by hand as returned / not received: if the bill still charges for them, the remark says **"N lines of the bill marked returned on invoice"** (Quantity Issue). If the bill already leaves them out, the remark **"N lines on invoice marked returned, not billed"** explains the invoice-total gap, with no label. Free items on the invoice that aren't on the bill show as "on invoice not on bill".

### Limits
- Supports the review, doesn't replace it: it never approves bills or changes anything in Odoo.
- Compares the invoice with the Odoo bill only, not with the quantity physically received.
- Invoices with missing pages or blurred photos can't be checked; get a clear, complete PDF and run again.
- Handwriting and unclear photos can occasionally be misread. Check flagged bills against the invoice before acting, and spot-check a few All Pass bills.
- Vendors with very similar names may not always be told apart.
- Covers Non-F&V MRC vendor bills only. Every invoice is read by Claude, so usage grows with the number of bills.

### Updates
Automatic with auto-sync. Otherwise **Check for updates** on the plugin.

### Problems
- **"Skill isn't on this account"** → the finance plugin isn't installed in Claude Desktop (installing it in Claude Code doesn't count). Do step 1 of *Set up once*.
- **Can't download PDFs** → add `services.ebono.com` in *Allowed websites* (step 2), quit and reopen Claude, run again.
- **Stopped half-way** → run again; it continues.
- **"No exports in input/"** → put the `.xlsx` in `input`.
